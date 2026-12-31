# -*- coding: utf-8 -*-
"""
ApeLock 猿锁 · 保守版本地变量重命名（规划 MVP「简单变量重命名」）
==================================================================
只重命名【函数体内的局部变量】，且遵循一组从宽设防的安全规则 ——
宁可少改，不可改错：

对每个函数 F，候选名 = F 直接作用域内绑定的名字（赋值/循环目标/
walrus/except as），排除参数、self/cls、双下划线名。

满足任一条件则放弃该候选：
1. F 子树内出现 global / nonlocal 声明该名字
2. 名字出现在嵌套作用域（嵌套函数/类/lambda/推导式）—— 规避闭包与
   作用域解析的全部边界情况
3. F 子树内存在 locals()/vars()/globals()/eval()/exec()/dir() 调用
   —— 字符串反射可能按名访问局部变量
4. 新名字与模块内任何已知标识符冲突

CPython 把局部变量编译成槽位（LOAD_FAST），名字只残留在 co_varnames
元数据 —— 本变换的收益是抹掉这层可读名，属基础混淆；完整 RFT
（跨模块标识符重命名）按规划放在阶段二。
"""

import ast

_REFLECT_CALLS = {"locals", "vars", "globals", "eval", "exec", "dir"}
_RESERVED = {"self", "cls"}
_NESTED_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                  ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp,
                  ast.GeneratorExp)


def _has_reflection(func) -> bool:
    for node in ast.walk(func):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id in _REFLECT_CALLS:
            return True
    return False


def _declared_dynamic(func) -> set:
    """global/nonlocal 声明的名字（绝不能改）。"""
    dyn = set()
    for node in ast.walk(func):
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            dyn.update(node.names)
    return dyn


def _direct_local_binds(func) -> set:
    """F 直接作用域内绑定的名字（不下潜到嵌套作用域）。"""
    binds = set()

    def visit(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, _NESTED_SCOPES):
                continue  # 不下潜
            if isinstance(child, ast.Name) and isinstance(
                    child.ctx, (ast.Store, ast.Del)):
                binds.add(child.id)
            elif isinstance(child, ast.ExceptHandler) and child.name:
                binds.add(child.name)
            visit(child)

    visit(func)
    params = {a.arg for a in ast.walk(func.args)
              if isinstance(a, ast.arg)}
    return binds - params


def _module_identifiers(tree) -> set:
    """模块内全部已知标识符，用作新名字的冲突集。"""
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            ids.add(node.id)
        elif isinstance(node, ast.arg):
            ids.add(node.arg)
        elif isinstance(node, ast.alias):
            ids.add(node.asname or node.name.split(".")[0])
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                               ast.ClassDef)):
            ids.add(node.name)
        elif isinstance(node, ast.Attribute):
            ids.add(node.attr)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            ids.update(node.names)
    return ids


class _FunctionRenamer(ast.NodeTransformer):
    """对单个函数应用 {old: new} 映射；遇到嵌套作用域即停止下潜。"""

    def __init__(self, mapping: dict):
        self.mapping = mapping
        self.count = 0

    # ---- 终止下潜的节点：嵌套作用域整体保留 ----

    def visit_FunctionDef(self, node):
        return node

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node):
        return node

    def visit_Lambda(self, node):
        return node

    def visit_ListComp(self, node):
        return node

    visit_SetComp = visit_ListComp
    visit_DictComp = visit_ListComp
    visit_GeneratorExp = visit_ListComp

    # ---- 改名 ----

    def visit_Name(self, node):
        if node.id in self.mapping:
            node.id = self.mapping[node.id]
            self.count += 1
        return node

    def visit_ExceptHandler(self, node):
        if node.name and node.name in self.mapping:
            node.name = self.mapping[node.name]
            self.count += 1
        self.generic_visit(node)
        return node


def rename_locals(tree: ast.AST, rng, trace=None, src_name="", max_detail=200):
    """遍历模块全部函数做保守重命名。

    返回 (tree, 重命名次数, 处理函数数)。
    ``trace``（可选）为列表时，逐条追加载名明细（每文件最多 ``max_detail``
    条，避免大文件的 trace 无界）；传 None 时行为与旧版完全一致。
    """
    total, funcs = 0, 0
    alphabet = "abcdefghijklmnopqrstuvwxyz"
    used = _module_identifiers(tree)
    detail_pending = 0

    def _detail(line):
        nonlocal detail_pending
        if detail_pending >= max_detail:
            if detail_pending == max_detail:
                detail_pending += 1
                trace.append("trace.py %s ... rename-detail-truncated" %
                             src_name)
            return
        detail_pending += 1
        trace.append(line)

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        funcs += 1
        if _has_reflection(node):
            continue
        dyn = _declared_dynamic(node)
        mapping = {}
        for name in sorted(_direct_local_binds(node)):
            if name in _RESERVED or name in dyn or name.startswith("__"):
                continue
            # 名字若出现在任何【嵌套】作用域（不含函数自身）→ 保守放弃
            appears_in_nested = any(
                isinstance(sub, ast.Name) and sub.id == name
                for scope in ast.walk(node)
                if scope is not node and isinstance(scope, _NESTED_SCOPES)
                for sub in ast.walk(scope))
            if appears_in_nested:
                continue
            for _ in range(16):
                new = "_" + "".join(rng.choice(alphabet) for _ in range(8))
                if new not in used:
                    break
            else:
                continue
            mapping[name] = new
            used.add(new)
        if mapping:
            renamer = _FunctionRenamer(mapping)
            # 入口函数自身就是 FunctionDef，visit(node) 会命中 visit_FunctionDef
            # 的"终止下潜"分支 —— 必须从 body 各语句分别进入，
            # 嵌套作用域才会被各 visit_xxx 分支拦住
            for stmt in node.body:
                renamer.visit(stmt)
            total += renamer.count
            if trace is not None:
                for old, new in sorted(mapping.items()):
                    _detail("trace.py %s:%d:%s rename old=%s new=%s"
                            % (src_name, node.lineno, node.name, old, new))
    ast.fix_missing_locations(tree)
    return tree, total, funcs
