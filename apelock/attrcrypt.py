# -*- coding: utf-8 -*-
"""--obf-code 2：属性链访问改写（对标 PyArmor obf-code 2）。

把用户代码里的 ``obj.attr`` 改写成运行时才能还原的间接访问：

    obj.attr            ->  _ap_get(obj, _dec("<密文>"))
    obj.attr = v        ->  _ap_set(v, obj, _dec("<密文>"))     # RHS 先求值
    obj.attr += v       ->  _ap_aug(_op.iadd, obj, _dec(...), v)
                           （能安全延迟求值时用 _ap_aug_t + lambda，
                             严格保持"先读属性、再算 RHS"的顺序）
    del obj.attr        ->  _ap_del(obj, _dec("<密文>"))

属性名不留在 marshal 字节码里：``_dec`` 使用与 --strings 同源的
XOR+Base64 运行时解码器，密钥由构建 seed（可选机器指纹）派生。

安全边界（这些位置保持原样，绝不改写）：
- 双下划线开头的名字：CPython 会做名称改写（self.__x -> self._C__x），
  改写后 getattr(self, \"__x\") 会直接失效；dunder 也通常有特殊语义。
- 类型注解（arg.annotation / returns / AnnAssign.annotation）：
  ``from __future__ import annotations`` 会把调用源码写进 __annotations__。
- match/case 模式：``case a.b:`` 的 dotted name 必须是字面 Attribute。
- 复杂的赋值/删除目标（多目标赋值、for/with 目标中的属性）：
  不改写，避免改变求值顺序或作用域语义。
- 生成器表达式之外出现 yield/await/walrus 的增量赋值：不套 lambda。

求值顺序说明：
- 普通赋值 ``obj.attr = v`` 在 CPython 中先算 RHS 再算 obj；
  ``_ap_set(v, obj, name)`` 的参数顺序与此一致。
- 增量赋值优先用 ``_ap_aug_t(op, obj, name, lambda: v)``：obj -> 读属性
  -> 算 v -> in-place 运算 -> 写回，与原生 ``+=`` 完全一致。无法安全
  使用 lambda（类体作用域 / yield / await / walrus / 零参 super）时
  退化为 ``_ap_aug``；后者把 v 作为实参先求值，仅在"属性读取与 RHS
  都有副作用且互相依赖"的极端写法下顺序略有差异。
"""

import ast
import base64

from .compat import ast_const as _ast_const, randbytes
from .transforms import build_decoder_source, derive_strings_key, rand_name, \
    xor_bytes

try:                                    # Python 3.8+；3.6/3.7 没有 walrus
    _NAMED_EXPR = (ast.NamedExpr,)      # type: ignore[attr-defined]
except AttributeError:                  # pragma: no cover - 3.6/3.7
    _NAMED_EXPR = ()


# ast 运算符节点 -> operator 模块中的 in-place 函数
_IOP_NAMES = {
    "Add": "iadd",
    "Sub": "isub",
    "Mult": "imul",
    "MatMult": "imatmul",
    "Div": "itruediv",
    "FloorDiv": "ifloordiv",
    "Mod": "imod",
    "Pow": "ipow",
    "LShift": "ilshift",
    "RShift": "irshift",
    "BitOr": "ior",
    "BitXor": "ixor",
    "BitAnd": "iand",
}


# 注入到被混淆源码顶部的辅助函数。用随机别名导入 builtins 与 operator，
# 避免用户代码里出现同名 getattr/setattr/operator 时被遮蔽。
_HELPER_TEMPLATE = """\
import builtins as {bi}
import operator as {op}
def {get_fn}(_o, _n):
    return {bi}.getattr(_o, _n)
def {set_fn}(_v, _o, _n):
    {bi}.setattr(_o, _n, _v)
def {aug_fn}(_op, _o, _n, _v):
    _c = {bi}.getattr(_o, _n)
    {bi}.setattr(_o, _n, _op(_c, _v))
def {augt_fn}(_op, _o, _n, _f):
    _c = {bi}.getattr(_o, _n)
    {bi}.setattr(_o, _n, _op(_c, _f()))
def {del_fn}(_o, _n):
    {bi}.delattr(_o, _n)
"""


def _empty_lambda_args():
    """构造无参 lambda 的 arguments 节点（3.6–3.14 兼容）。"""
    args = ast.arguments(
        args=[], vararg=None, kwonlyargs=[], kw_defaults=[],
        kwarg=None, defaults=[])
    if "posonlyargs" in getattr(ast.arguments, "_fields", ()):
        args.posonlyargs = []           # 3.8+ 必填字段
    return args


class AttributeObfuscator(ast.NodeTransformer):
    """把属性访问改写成 getattr/setattr/delattr 辅助调用。"""

    def __init__(self, key, decode_fn, get_fn, set_fn, aug_fn, augt_fn,
                 del_fn, op_module):
        self.key = key
        self.decode_fn = decode_fn
        self.get_fn = get_fn
        self.set_fn = set_fn
        self.aug_fn = aug_fn
        self.augt_fn = augt_fn
        self.del_fn = del_fn
        self.op_module = op_module
        self.count = 0
        self.skipped = {"dunder": 0, "target": 0, "aug": 0}
        self._class_scope = False       # 类体作用域：lambda 看不到类名

    # ---------------------------------------------------------- 工具

    @staticmethod
    def _safe_name(name):
        # 双下划线一律跳过：名称改写（name mangling）与 dunder 语义
        return bool(name) and not name.startswith("__")

    def _name_expr(self, name):
        cipher = xor_bytes(name.encode("utf-8"), self.key)
        encrypted = base64.b64encode(cipher)   # 运行时解码器负责 b64decode
        return ast.Call(
            func=ast.Name(id=self.decode_fn, ctx=ast.Load()),
            args=[_ast_const(value=encrypted)], keywords=[])

    def _get_call(self, obj, name, node):
        self.count += 1
        return ast.copy_location(
            ast.Call(func=ast.Name(id=self.get_fn, ctx=ast.Load()),
                     args=[obj, self._name_expr(name)], keywords=[]),
            node)

    def _visit_body(self, body):
        out = []
        for stmt in body:
            result = self.visit(stmt)
            if result is None:
                continue
            if isinstance(result, list):
                out.extend(result)
            else:
                out.append(result)
        return out

    def _visit_target(self, target):
        """访问赋值目标：保留 Attribute 的字面 attr，只下潜 obj 表达式。"""
        if isinstance(target, ast.Attribute):
            target.value = self.visit(target.value)
            return target
        if isinstance(target, (ast.Tuple, ast.List)):
            target.elts = [self._visit_target(e) for e in target.elts]
            return target
        if isinstance(target, ast.Starred):
            target.value = self._visit_target(target.value)
            return target
        return self.visit(target)

    def _thunk_safe(self, value):
        """value 能否放进 ``lambda: value`` 而不改变语义。"""
        if self._class_scope:
            # 类体不是闭包作用域：lambda 里看不到类名
            return False
        for node in ast.walk(value):
            if isinstance(node, (ast.Await, ast.Yield, ast.YieldFrom)):
                return False
            if _NAMED_EXPR and isinstance(node, _NAMED_EXPR):
                return False
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "super"
                    and not node.args and not node.keywords):
                # 零参 super 依赖当前帧的第一个参数，移进 lambda 会失效
                return False
        return True

    # ---------------------------------------------------------- 作用域

    def visit_Module(self, node):
        node.body = self._visit_body(node.body)
        return node

    def visit_ClassDef(self, node):
        node.decorator_list = [self.visit(d) for d in node.decorator_list]
        node.bases = [self.visit(b) for b in node.bases]
        node.keywords = [self.visit(k) for k in node.keywords]
        old = self._class_scope
        self._class_scope = True
        try:
            node.body = self._visit_body(node.body)
        finally:
            self._class_scope = old
        return node

    def _visit_function(self, node):
        # 装饰器/默认值在定义处求值，正常改写；注解保持原样
        node.decorator_list = [self.visit(d) for d in node.decorator_list]
        node.args.defaults = [self.visit(d) for d in node.args.defaults]
        node.args.kw_defaults = [
            self.visit(d) if d is not None else None
            for d in node.args.kw_defaults]
        old = self._class_scope
        self._class_scope = False       # 函数体有真正的闭包语义
        try:
            node.body = self._visit_body(node.body)
        finally:
            self._class_scope = old
        return node

    def visit_FunctionDef(self, node):
        return self._visit_function(node)

    def visit_AsyncFunctionDef(self, node):
        return self._visit_function(node)

    def visit_Lambda(self, node):
        node.args.defaults = [self.visit(d) for d in node.args.defaults]
        node.args.kw_defaults = [
            self.visit(d) if d is not None else None
            for d in node.args.kw_defaults]
        node.body = self.visit(node.body)
        return node

    def visit_arg(self, node):
        return node                     # 参数注解不改写

    def visit_AnnAssign(self, node):
        # 注解表达式保持原样（PEP 563 下会进入 __annotations__）
        if isinstance(node.target, ast.Attribute):
            node.target.value = self.visit(node.target.value)
            self.skipped["target"] += 1
        else:
            node.target = self.visit(node.target)
        if node.value is not None:
            node.value = self.visit(node.value)
        return node

    def visit_TypeAlias(self, node):    # Python 3.12+ 的 type X = ...
        return node

    def visit_Match(self, node):        # Python 3.10+
        node.subject = self.visit(node.subject)
        for case in node.cases:
            if case.guard is not None:
                case.guard = self.visit(case.guard)
            case.body = self._visit_body(case.body)
        return node                     # 模式本身（pattern）不改写

    # ---------------------------------------------------------- 属性

    def visit_Attribute(self, node):
        if not isinstance(node.ctx, ast.Load):
            # Store/Del 目标由语句级访问器负责；这里只下潜 obj 表达式
            node.value = self.visit(node.value)
            return node
        node.value = self.visit(node.value)
        if not self._safe_name(node.attr):
            self.skipped["dunder"] += 1
            return node
        return self._get_call(node.value, node.attr, node)

    def visit_Assign(self, node):
        node.value = self.visit(node.value)
        node.targets = [self._visit_target(t) for t in node.targets]
        # 单目标 obj.attr = v：改写为 _ap_set(v, obj, name)
        if len(node.targets) == 1 and isinstance(node.targets[0],
                                                 ast.Attribute):
            target = node.targets[0]
            if self._safe_name(target.attr):
                self.count += 1
                call = ast.Call(
                    func=ast.Name(id=self.set_fn, ctx=ast.Load()),
                    args=[node.value, target.value,
                          self._name_expr(target.attr)],
                    keywords=[])
                return ast.copy_location(ast.Expr(value=call), node)
            self.skipped["dunder"] += 1
        elif any(isinstance(t, ast.Attribute) for t in node.targets):
            self.skipped["target"] += 1
        return node

    def visit_AugAssign(self, node):
        node.value = self.visit(node.value)
        node.target = self._visit_target(node.target)
        if not isinstance(node.target, ast.Attribute):
            return node
        if not self._safe_name(node.target.attr):
            self.skipped["dunder"] += 1
            return node
        iop = _IOP_NAMES.get(type(node.op).__name__)
        if iop is None:
            self.skipped["aug"] += 1
            return node
        op_expr = ast.Attribute(
            value=ast.Name(id=self.op_module, ctx=ast.Load()),
            attr=iop, ctx=ast.Load())
        self.count += 1
        if self._thunk_safe(node.value):
            thunk = ast.Lambda(args=_empty_lambda_args(), body=node.value)
            ast.copy_location(thunk, node.value)
            call = ast.Call(
                func=ast.Name(id=self.augt_fn, ctx=ast.Load()),
                args=[op_expr, node.target.value,
                      self._name_expr(node.target.attr), thunk],
                keywords=[])
        else:
            call = ast.Call(
                func=ast.Name(id=self.aug_fn, ctx=ast.Load()),
                args=[op_expr, node.target.value,
                      self._name_expr(node.target.attr), node.value],
                keywords=[])
        return ast.copy_location(ast.Expr(value=call), node)

    def visit_Delete(self, node):
        # del a.b, c.d 等价于逐条 del；按原顺序展开，保持求值顺序
        out = []
        for target in node.targets:
            if isinstance(target, ast.Attribute):
                target.value = self.visit(target.value)
                if self._safe_name(target.attr):
                    self.count += 1
                    call = ast.Call(
                        func=ast.Name(id=self.del_fn, ctx=ast.Load()),
                        args=[target.value,
                              self._name_expr(target.attr)],
                        keywords=[])
                    out.append(ast.copy_location(
                        ast.Expr(value=call), target))
                    continue
                self.skipped["dunder"] += 1
                out.append(ast.copy_location(
                    ast.Delete(targets=[target]), target))
            else:
                out.append(ast.copy_location(
                    ast.Delete(targets=[self.visit(target)]), target))
        return out or node


def apply_attribute_obfuscation(tree, rng, opts, trace=None, src_name=""):
    """对 AST 施加 --obf-code 2，返回 ``(tree, prefix, rewritten)``。

    prefix 为需要注入到模块顶部的解码器 + 辅助函数源码；没有改写任何
    属性时返回空 prefix（不引入无用运行时）。
    """
    bind_fp = opts.bind_fp if getattr(opts, "keybind", False) else ""
    seed = randbytes(rng, 16)
    decode_fn = rand_name(rng)
    key = derive_strings_key(seed, bind_fp)
    get_fn, set_fn, aug_fn, augt_fn, del_fn = (rand_name(rng)
                                               for _ in range(5))
    bi_alias = rand_name(rng)
    op_alias = rand_name(rng)

    obf = AttributeObfuscator(
        key, decode_fn, get_fn, set_fn, aug_fn, augt_fn, del_fn, op_alias)
    tree = obf.visit(tree)
    ast.fix_missing_locations(tree)

    if trace is not None:
        trace.append(
            "trace.attr %s rewritten=%d skipped-dunder=%d skipped-target=%d "
            "skipped-aug=%d"
            % (src_name, obf.count, obf.skipped["dunder"],
               obf.skipped["target"], obf.skipped["aug"]))

    if not obf.count:
        return tree, "", 0

    prefix = build_decoder_source(
        seed, decode_fn, rng, bind_fp=bind_fp,
        fp_components=getattr(opts, "fp_components", "base"))
    prefix += "\n" + _HELPER_TEMPLATE.format(
        bi=bi_alias, op=op_alias, get_fn=get_fn, set_fn=set_fn,
        aug_fn=aug_fn, augt_fn=augt_fn, del_fn=del_fn) + "\n"
    return tree, prefix, obf.count
