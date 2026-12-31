# -*- coding: utf-8 -*-
"""ApeLock 猿锁 · 控制流平坦化（P0）

把普通函数的顺序/分支控制流改写成「状态机 + while True + if/elif 分派」。
这不是 PyArmor VM，也不改变字节码语义；它的目标是让反编译结果中的
基本块失去自然顺序，提高人工阅读和自动还原的成本。

保守边界（遇到即保持原函数不变）：
- async 函数、生成器（yield / yield from / await）
- for / while / try / with / match
- break / continue（没有循环时语法上也不会出现，主要防嵌套）
- 空函数 / 只有 docstring 的函数

只处理函数体顶层的语句和 if，不处理循环/异常处理。该限制是刻意的：
这些结构一旦改写错误，会直接改变异常语义或资源释放顺序。
"""

import ast

from .transforms import rand_name, _is_docstring
from .compat import ast_const as _ast_const


class _Unsupported(Exception):
    pass


class _Block(object):
    __slots__ = ("stmts", "term", "id", "loc")

    def __init__(self, stmts, term, loc=None):
        self.stmts = stmts
        self.term = term            # jump / branch / return / raise
        self.id = None
        self.loc = loc


class _Builder(object):
    def __init__(self):
        self.blocks = []

    def new(self, stmts, term, loc=None):
        b = _Block(stmts, term, loc)
        self.blocks.append(b)
        return b

    def seq(self, stmts, follow, loc=None):
        entry = follow
        for stmt in reversed(list(stmts)):
            entry = self.stmt(stmt, entry, loc or stmt)
        return entry

    def stmt(self, stmt, follow, loc=None):
        if isinstance(stmt, ast.If):
            then_entry = self.seq(stmt.body, follow, stmt)
            if stmt.orelse:
                else_entry = self.seq(stmt.orelse, follow, stmt)
            else:
                else_entry = follow
            return self.new([], ("branch", stmt.test, then_entry, else_entry),
                            stmt)
        if isinstance(stmt, ast.Return):
            return self.new([], ("return", stmt.value), stmt)
        if isinstance(stmt, ast.Raise):
            return self.new([], ("raise", stmt.exc, stmt.cause), stmt)
        if isinstance(stmt, ast.Pass):
            return follow
        if isinstance(stmt, (ast.For, ast.AsyncFor, ast.While, ast.Try,
                             ast.With, ast.AsyncWith)):
            raise _Unsupported()
        if hasattr(ast, "Match") and isinstance(stmt, ast.Match):
            raise _Unsupported()
        if hasattr(ast, "TryStar") and isinstance(stmt, ast.TryStar):
            raise _Unsupported()
        return self.new([stmt], ("jump", follow), stmt)


def _contains_unsupported(func):
    """扫描函数自身作用域；不进入嵌套函数/类/lambda。

    返回 None 表示受支持；否则返回简短原因字符串（trace/诊断用）。
    """
    stack = list(func.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef, ast.Lambda)):
            continue                        # 嵌套作用域单独处理
        if isinstance(node, ast.Yield):
            return "generator"
        if isinstance(node, ast.YieldFrom):
            return "yield-from"
        if isinstance(node, ast.Await):
            return "await"
        # v1.11.29：global/nonlocal 是「函数级声明，必须先于该名字的
        # 任何使用/赋值」。平坦化会打乱基本块顺序，声明块可能被排到
        # 使用块之后 → 构建期 SyntaxError（"used prior to ... declaration"）
        # 或运行期作用域错乱（UnboundLocalError）。直接保守跳过。
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            return "global-nonlocal"
        if isinstance(node, (ast.Break, ast.Continue)):
            return "break-continue"
        if isinstance(node, ast.For):
            return "for"
        if isinstance(node, ast.AsyncFor):
            return "async-for"
        if isinstance(node, ast.While):
            return "while"
        if isinstance(node, ast.Try):
            return "try"
        if isinstance(node, ast.With):
            return "with"
        if isinstance(node, ast.AsyncWith):
            return "async-with"
        if hasattr(ast, "Match") and isinstance(node, ast.Match):
            return "match"
        if hasattr(ast, "TryStar") and isinstance(node, ast.TryStar):
            return "try-star"
        stack.extend(ast.iter_child_nodes(node))
    return None


def _identifiers(node):
    out = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            out.add(sub.id)
        elif isinstance(sub, ast.arg):
            out.add(sub.arg)
        elif isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef,
                               ast.ClassDef)):
            out.add(sub.name)
    return out


def _flatten_one(func, rng, min_blocks=2, trace=None, src_name="",
                 qual="", lineno=0):
    body = list(func.body)
    doc = None
    if body and _is_docstring(body[0]):
        doc = body[0]
        body = body[1:]
    if not body:
        return 0
    unsup = _contains_unsupported(func)
    if unsup:
        if trace is not None:
            trace.append("trace.py %s:%d:%s flatten-skip reason=%s"
                         % (src_name, lineno, qual, unsup))
        return 0

    b = _Builder()
    end = b.new([], ("return", None), func)
    entry = b.seq(body, end, func)
    real_blocks = [x for x in b.blocks if x is not end]
    if len(real_blocks) < min_blocks:
        if trace is not None:
            trace.append("trace.py %s:%d:%s flatten-skip "
                         "reason=min-blocks blocks=%d min=%d"
                         % (src_name, lineno, qual, len(real_blocks),
                            min_blocks))
        return 0

    used = _identifiers(func)
    state = rand_name(rng)
    while state in used:
        state = rand_name(rng)

    # 随机化状态值与分派顺序，避免反编译器直接把 0/1/2 还原成源码顺序。
    ids = rng.sample(range(1, 1 << 20), len(b.blocks))
    for block, sid in zip(b.blocks, ids):
        block.id = sid
    entry_id = entry.id

    ordered = list(b.blocks)
    rng.shuffle(ordered)

    chain = [ast.Break()]
    for block in reversed(ordered):
        stmts = list(block.stmts)
        kind = block.term[0]
        if kind == "jump":
            target = block.term[1].id
            stmts.append(_assign(state, target, block.loc))
        elif kind == "branch":
            _k, test, then_b, else_b = block.term
            stmts.append(ast.If(
                test=test,
                body=[_assign(state, then_b.id, block.loc)],
                orelse=[_assign(state, else_b.id, block.loc)],
            ))
        elif kind == "return":
            stmts.append(ast.Return(value=block.term[1]))
        elif kind == "raise":
            stmts.append(ast.Raise(exc=block.term[1], cause=block.term[2]))
        node = ast.If(
            test=ast.Compare(left=ast.Name(id=state, ctx=ast.Load()),
                             ops=[ast.Eq()],
                             comparators=[_ast_const(value=block.id)]),
            body=stmts,
            orelse=chain,
        )
        chain = [node]

    loop = ast.While(test=_ast_const(value=True), body=chain, orelse=[])
    new_body = []
    if doc is not None:
        new_body.append(doc)
    new_body.append(_assign(state, entry_id, func))
    new_body.append(loop)
    func.body = new_body
    if trace is not None:
        trace.append("trace.py %s:%d:%s flatten blocks=%d"
                     % (src_name, lineno, qual, len(b.blocks)))
    return 1


def _assign(name, value, loc=None):
    node = ast.Assign(
        targets=[ast.Name(id=name, ctx=ast.Store())],
        value=_ast_const(value=value),
    )
    if loc is not None:
        ast.copy_location(node, loc)
    return node


class _Flattener(ast.NodeTransformer):
    def __init__(self, rng, min_blocks=2, trace=None, src_name="",
                 skip=None):
        self.rng = rng
        self.min_blocks = min_blocks
        self.count = 0
        self.trace = trace
        self.src_name = src_name
        self.skip = skip        # v1.4 保护清单：exclude 的函数不平坦化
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
        self.generic_visit(node)            # 先处理嵌套函数
        if self.skip is not None and self.skip(node.name):
            if self.trace is not None:
                self.trace.append("flatten.skip %s（protect 清单 exclude）"
                                  % node.name)
            return node
        if not isinstance(node, ast.AsyncFunctionDef):
            self.count += _flatten_one(
                node, self.rng, self.min_blocks, trace=self.trace,
                src_name=self.src_name, qual=qual, lineno=node.lineno)
        return node

    def visit_AsyncFunctionDef(self, node):
        self.generic_visit(node)            # 嵌套的普通函数仍可处理
        return node


def flatten_functions(tree, rng, min_blocks=2, trace=None, src_name="",
                      protect_cfg=None):
    """返回 (tree, 被平坦化的函数数)。

    ``trace``（可选）为列表时，函数级明细以 trace 行格式追加进去；
    传 None 时行为与旧版完全一致。
    """
    f = _Flattener(rng, min_blocks, trace=trace, src_name=src_name)
    tree = f.visit(tree)
    ast.fix_missing_locations(tree)
    return tree, f.count
