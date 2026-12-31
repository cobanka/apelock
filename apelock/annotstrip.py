# -*- coding: utf-8 -*-
"""v1.11.28 P2：函数签名类型注解剥离。

目的：dump 后的 code object 里 co_annotations / 注解常量会直接暴露
业务类型设计（DTO 结构、接口契约）。默认剥离（--keep-annotations 保留）。

诚实边界（刻意保守，不做语义破坏）：

- 只剥离函数签名：``returns`` / ``arg.annotation``（含 posonly/kwonly/
  vararg/kwarg）。
- **不动**类/模块级 ``AnnAssign``：``x: int = 5`` 的注解在运行期注册进
  ``__annotations__``，dataclass（字段发现/ClassVar/InitVar 判定）、
  pydantic、typing.get_type_hints 等运行时内省依赖它——替换成任何占位
  （None/...）都会改变语义。
- 装饰器内省签名（pydantic.validate_arguments 等）剥离后拿到空注解，
  属可接受降级：等价于"类型信息已从产物中移除"。

返回剥离的注解数量（供 trace）。
"""

import ast


def strip_annotations(tree: ast.Module) -> int:
    n = 0

    def _clean_args(args: ast.arguments) -> int:
        c = 0
        for a in (list(getattr(args, "posonlyargs", [])) + list(args.args)
                  + list(args.kwonlyargs)):
            if a.annotation is not None:
                a.annotation = None
                c += 1
        for a in (args.vararg, args.kwarg):
            if a is not None and a.annotation is not None:
                a.annotation = None
                c += 1
        return c

    class _V(ast.NodeTransformer):
        def _visit_fn(self, node):
            self.generic_visit(node)
            nonlocal n
            if node.returns is not None:
                node.returns = None
                n += 1
            n += _clean_args(node.args)
            return node

        visit_FunctionDef = _visit_fn
        visit_AsyncFunctionDef = _visit_fn

        # lambda 没有注解语法，无需处理
        # AnnAssign 一律不动（见模块 docstring 边界说明）

    _V().visit(tree)
    return n
