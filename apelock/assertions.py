# -*- coding: utf-8 -*-
"""ApeLock 猿锁 · 运行时调用/导入断言（P1）

--assert-call
    给每个函数入口插入一个“代码令牌”检查：当前函数的 co_consts 必须包含
    构建期随机令牌。函数被替换/重新编译后令牌消失，调用即失败；模块
    顶层还会做一次全量校验，能发现导入期就被 monkey-patch 的函数。

--assert-import
    安装一个 import hook：项目内模块只能从锁定产物目录导入。攻击者把
    原始 .py 放到 sys.path 前面、试图导入未混淆版本时会被拒绝。

诚实边界：这些是提高动态替换/替换导入门槛的运行时检查，不是不可绕过的
密码学边界；真正的硬保护仍应使用 --rt c 或 native 原生编译。
"""

import ast

from .transforms import _is_docstring, rand_name
from .compat import ast_const as _ast_const, ast_const_value as _a_const_value


def _sys_frame_consts():
    """AST: __import__('sys')._getframe().f_code.co_consts"""
    sys_call = ast.Call(
        func=ast.Name(id="__import__", ctx=ast.Load()),
        args=[_ast_const(value="sys")],
        keywords=[])
    frame_call = ast.Call(
        func=ast.Attribute(value=sys_call, attr="_getframe", ctx=ast.Load()),
        args=[], keywords=[])
    return ast.Attribute(
        value=ast.Attribute(value=frame_call, attr="f_code", ctx=ast.Load()),
        attr="co_consts", ctx=ast.Load())


def _token_check(token):
    cond = ast.Compare(
        left=_ast_const(value=token),
        ops=[ast.NotIn()],
        comparators=[_sys_frame_consts()])
    # Nuitka 会做常量折叠，令牌可能从 co_consts 中消失；原生编译下
    # 由模块级 verifier 用函数对象属性做等价标记，入口检查自动让路。
    not_compiled = ast.Compare(
        left=_ast_const(value="__compiled__"),
        ops=[ast.NotIn()],
        comparators=[ast.Call(func=ast.Name(id="globals", ctx=ast.Load()),
                              args=[], keywords=[])])
    test = ast.BoolOp(op=ast.And(), values=[cond, not_compiled])
    return ast.If(
        test=test,
        body=[ast.Raise(
            exc=ast.Call(
                func=ast.Name(id="RuntimeError", ctx=ast.Load()),
                args=[_ast_const(
                    value="ApeLock: function integrity check failed")],
                keywords=[]),
            cause=None)],
        orelse=[])


def _insert_after_docstring(body, node):
    if body and _is_docstring(body[0]):
        body.insert(1, node)
    else:
        body.insert(0, node)


def _is_main_guard(stmt):
    if not isinstance(stmt, ast.If):
        return False
    test = stmt.test
    if not isinstance(test, ast.Compare):
        return False
    if len(test.ops) != 1 or not isinstance(test.ops[0], ast.Eq):
        return False
    left, right = test.left, test.comparators[0]
    left_val, right_val = _a_const_value(left), _a_const_value(right)
    if (isinstance(left, ast.Name) and left.id == "__name__"
            and isinstance(right_val, str) and right_val == "__main__"):
        return True
    if (isinstance(right, ast.Name) and right.id == "__name__"
            and isinstance(left_val, str) and left_val == "__main__"):
        return True
    return False


class _TokenInjector(ast.NodeTransformer):
    def __init__(self, rng):
        self.rng = rng
        self.tokens = {}
        self.lines = {}             # qual -> 源行号（trace 用）
        self.scope = []

    def _qual(self, name):
        return ".".join(self.scope + [name])

    def visit_ClassDef(self, node):
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()
        return node

    def visit_FunctionDef(self, node):
        qual = self._qual(node.name)
        token = self.rng.getrandbits(48) + 1
        self.tokens[qual] = token
        self.lines[qual] = node.lineno
        _insert_after_docstring(node.body, _token_check(token))
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()
        return node

    def visit_AsyncFunctionDef(self, node):
        return self.visit_FunctionDef(node)

    def visit_Lambda(self, node):
        return node


def _verifier_nodes(tokens, rng):
    if not tokens:
        return []
    fn = rand_name(rng)
    walk = rand_name(rng)
    check = rand_name(rng)
    obj = rand_name(rng)
    code = rand_name(rng)
    qual = rand_name(rng)
    tok = rand_name(rng)
    src = """\
def {fn}():
    _tokens = {tokens!r}
    def {check}({obj}):
        if isinstance({obj}, (staticmethod, classmethod)):
            {obj} = {obj}.__func__
        if isinstance({obj}, property):
            for _p in ({obj}.fget, {obj}.fset, {obj}.fdel):
                if _p is not None:
                    {check}(_p)
            return
        {code} = getattr({obj}, '__code__', None)
        if {code} is None:
            return
        {qual} = getattr({obj}, '__qualname__', '')
        {tok} = _tokens.get({qual})
        if {tok} is None:
            return
        if ({tok} not in getattr({code}, 'co_consts', ())
                and getattr({obj}, '__apelock_tok__', None) != {tok}):
            if '__compiled__' in globals():
                # Nuitka 会做常量折叠，构建期令牌可能从 co_consts 消失。
                # 用函数对象属性作为等价标记；替换函数对象时属性不会跟着走。
                try:
                    setattr({obj}, '__apelock_tok__', {tok})
                except Exception:
                    pass
            else:
                raise RuntimeError('ApeLock: function integrity check failed')
    def {walk}({obj}):
        {check}({obj})
        if isinstance({obj}, type):
            for _v in list(vars({obj}).values()):
                {walk}(_v)
    for _n, _v in list(globals().items()):
        {walk}(_v)
{fn}()
globals()['__apelock_verified__'] = True
del {fn}
""".format(fn=fn, walk=walk, check=check, obj=obj, code=code,
           qual=qual, tok=tok, tokens=tokens)
    try:
        return ast.parse(src).body
    except SyntaxError:
        return []


def _scope_bindings(node):
    """收集某个函数/类作用域里会遮蔽模块名的绑定（参数、赋值、import 等）。"""
    names = set()
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        a = node.args
        for arg in (list(getattr(a, "posonlyargs", [])) + list(a.args)
                    + list(a.kwonlyargs)):
            names.add(arg.arg)
        if a.vararg:
            names.add(a.vararg.arg)
        if a.kwarg:
            names.add(a.kwarg.arg)
        stack = list(node.body)
    elif isinstance(node, ast.Lambda):
        a = node.args
        for arg in (list(getattr(a, "posonlyargs", [])) + list(a.args)
                    + list(a.kwonlyargs)):
            names.add(arg.arg)
        if a.vararg:
            names.add(a.vararg.arg)
        if a.kwarg:
            names.add(a.kwarg.arg)
        stack = [node.body]
    else:                                   # ClassDef
        stack = list(node.body)
    while stack:
        n = stack.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(n.name)
            continue                        # 嵌套作用域单独处理
        if isinstance(n, ast.Lambda):
            continue
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            names.add(n.id)
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            names.update(n.names)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for alias in n.names:
                names.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(n, ast.ExceptHandler) and n.name:
            names.add(n.name)
        stack.extend(ast.iter_child_nodes(n))
    return names


class _CallGuardInjector(ast.NodeTransformer):
    """把对已知函数的直接调用改写成 guard(f, token)(...)。

    入口令牌只能证明“进入的是原函数体”；如果攻击者把整个函数对象替换成
    新 lambda，原函数体根本不会执行。调用点 guard 会检查当前对象是否仍带
    构建期令牌，能发现这种替换（代价是每个直接调用多一次轻量检查）。

    只在名字确实解析到模块级函数时才改写：若局部变量/参数/import 遮蔽了
    同名符号，则保守跳过，避免把合法的局部调用误判成篡改。
    """

    def __init__(self, tokens, guard_name, module_shadow=()):
        self.by_name = {}
        for qual, tok in (tokens or {}).items():
            name = qual.rsplit(".", 1)[-1]
            if name in self.by_name:
                self.by_name[name] = None       # 同名不唯一，保守跳过
            else:
                self.by_name[name] = tok
        self.guard_name = guard_name
        self.module_shadow = set(module_shadow or ())
        self.scopes = []

    def _push(self, node):
        self.scopes.append(_scope_bindings(node))

    def _pop(self):
        self.scopes.pop()

    def visit_FunctionDef(self, node):
        self._push(node)
        self.generic_visit(node)
        self._pop()
        return node

    def visit_AsyncFunctionDef(self, node):
        return self.visit_FunctionDef(node)

    def visit_Lambda(self, node):
        self._push(node)
        self.generic_visit(node)
        self._pop()
        return node

    def visit_ClassDef(self, node):
        self._push(node)
        self.generic_visit(node)
        self._pop()
        return node

    def visit_Call(self, node):
        self.generic_visit(node)
        if not isinstance(node.func, ast.Name):
            return node
        name = node.func.id
        tok = self.by_name.get(name)
        if tok is None or name in self.module_shadow:
            return node
        for scope in self.scopes:
            if name in scope:
                return node
        node.func = ast.Call(
            func=ast.Name(id=self.guard_name, ctx=ast.Load()),
            args=[node.func, _ast_const(value=tok)],
            keywords=[])
        return node


def _guard_node(name):
    src = """\
def {name}(_f, _t):
    _c = getattr(_f, '__code__', None)
    if _c is not None and _t in getattr(_c, 'co_consts', ()):
        return _f
    if getattr(_f, '__apelock_tok__', None) == _t:
        return _f
    if '__compiled__' in globals():
        # 原生编译下，模块级 verifier 尚未运行前不误伤；嵌套函数没有
        # 模块级对象可打标记，也保守放行（其入口检查仍在）。
        if not globals().get('__apelock_verified__'):
            return _f
        if '<locals>' in getattr(_f, '__qualname__', ''):
            return _f
    raise RuntimeError('ApeLock: function integrity check failed')
""".format(name=name)
    return ast.parse(src).body


def _module_shadow(body):
    names = set()
    for stmt in body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        for sub in ast.walk(stmt):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store):
                names.add(sub.id)
            elif isinstance(sub, (ast.Import, ast.ImportFrom)):
                for alias in sub.names:
                    names.add(alias.asname or alias.name.split(".")[0])
            elif isinstance(sub, (ast.Global, ast.Nonlocal)):
                names.update(sub.names)
    return names


def inject_assert_call(tree, rng, trace=None, src_name=""):
    """插入函数令牌检查 + 调用点 guard + 模块级校验。返回 (tree, 函数数)。

    ``trace``（可选）为列表时，逐函数追加 assert-call 明细行；
    传 None 时行为与旧版完全一致。
    """
    inj = _TokenInjector(rng)
    tree = inj.visit(tree)
    guard_name = rand_name(rng)
    tree = _CallGuardInjector(
        inj.tokens, guard_name, _module_shadow(tree.body)).visit(tree)
    body = list(tree.body)
    guard = _guard_node(guard_name) if inj.tokens else []
    if guard:
        at = 0
        if body and _is_docstring(body[0]):
            at = 1
        while (at < len(body) and isinstance(body[at], ast.ImportFrom)
               and body[at].module == "__future__"):
            at += 1
        body[at:at] = guard
    verify = _verifier_nodes(inj.tokens, rng)
    if verify:
        at = len(body)
        for idx, stmt in enumerate(body):
            if _is_main_guard(stmt):
                at = idx
                break
        body[at:at] = verify
    tree.body = body
    ast.fix_missing_locations(tree)
    if trace is not None:
        for qual in sorted(inj.tokens):
            trace.append("trace.py %s:%d:%s assert-call"
                         % (src_name, inj.lines.get(qual, 0), qual))
    return tree, len(inj.tokens)


def build_import_guard_source(project_modules, rng):
    """生成 import hook 源码；project_modules 为空时返回空串。"""
    mods = sorted(set(m for m in (project_modules or ()) if m))
    if not mods:
        return ""
    o = rand_name(rng)
    s = rand_name(rng)
    cls = rand_name(rng)
    root = rand_name(rng)
    common = rand_name(rng)
    finder = rand_name(rng)
    spec = rand_name(rng)
    origin = rand_name(rng)
    mods_n = rand_name(rng)
    guard = rand_name(rng)
    return """\
import os as {o}, sys as {s}
{mods_n} = frozenset({mods!r})
{root} = {o}.path.dirname({o}.path.abspath(__file__))
class {cls}:
    _apel_guard = True
    def find_spec(self, fullname, path=None, target=None):
        if fullname not in {mods_n}:
            return None
        from importlib.machinery import PathFinder as {finder}
        {spec} = {finder}.find_spec(fullname, path, target)
        if {spec} is None or not getattr({spec}, 'origin', None):
            return {spec}
        {origin} = {o}.path.abspath({spec}.origin)
        try:
            {common} = {o}.path.commonpath([{origin}, {root}])
        except ValueError:
            {common} = ''
        if {common} != {root}:
            raise ImportError(
                'ApeLock: 项目模块必须从锁定目录导入: ' + fullname)
        return {spec}
if not any(getattr(_f, '_apel_guard', False) for _f in {s}.meta_path):
    {guard} = {cls}()
    {s}.meta_path.insert(0, {guard})


""".format(o=o, s=s, cls=cls, root=root, common=common, finder=finder,
           spec=spec, origin=origin, mods_n=mods_n, guard=guard, mods=mods)
