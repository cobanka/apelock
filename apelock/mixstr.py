# -*- coding: utf-8 -*-
"""Mix String：字符串常量内联拆散混淆（v1.11.7，对标 PyArmor Mix String）。

与 strings.py 的"替换 + 独立解码器"模式不同，Mix String 把字符串
常量**拆散为多个 XOR 编码的 bytes 切片**内联到表达式里：

    原始:  s = "hello world"
    变换:  s = (bytes(b ^ 0x3f for b in b'\x77\x10\x1a\x1c\x1b') +
                bytes(b ^ 0x7e for b in b'\x13\x0a\x14\x17\x14\x19')).decode()

marshal.loads 和 strings 工具提取不到任何完整明文字符串；
逆向者需要定位每段的 XOR 密钥并手动拼合。

诚实边界：
- 与 --strings 互斥（两者选其一；--mix-str 优先级更高）。
- docstring / f-string（字面量片段与 FormattedValue 插值均跳过——
  JoinedStr.values 仅允许 Constant/FormattedValue，替换为 Call 会产生
  非法 AST 使 ast.unparse/compile 崩溃）/ 极短字符串（<4 字节）跳过。
- 运行时开销：每处字符串多 1-2 次 bytes XOR 迭代（纳秒级）。
"""

import ast
import random

from .compat import ast_is_str_const as _ast_is_str_const


def _docstring_nodes(tree):
    """收集模块/类/函数 docstring 的常量节点 id（混淆必须跳过）。"""
    docs = set()
    for parent in ast.walk(tree):
        if isinstance(parent, (ast.Module, ast.FunctionDef,
                               ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(parent, "body", None)
            if body and isinstance(body[0], ast.Expr):
                docs.add(id(body[0].value))
    return docs


def _xor_bytes(data: bytes, key: int) -> bytes:
    return bytes(b ^ key for b in data)


_MIX_CACHE = {}          # (id(data), key) → decoded str；运行时 memoize
_CACHE_NEXT = [0]        # 分配缓存槽位号


def _make_xor_expr(data: bytes, key: int, rng: random.Random):
    """生成 bytes(b ^ key for b in b'...') 的 AST 表达式。"""
    encoded = _xor_bytes(data, key)
    # 生成 bytes 字面量
    lit = ast.Constant(value=encoded)
    # 生成 key 常量
    key_lit = ast.Constant(value=key)
    # 生成生成器表达式: bytes(b ^ K for b in b'...')
    gen = ast.GeneratorExp(
        elt=ast.BinOp(
            left=ast.Name(id="b", ctx=ast.Load()),
            op=ast.BitXor(),
            right=key_lit,
        ),
        generators=[ast.comprehension(
            target=ast.Name(id="b", ctx=ast.Store()),
            iter=lit,
            ifs=[],
            is_async=0,
        )],
    )
    call = ast.Call(
        func=ast.Name(id="bytes", ctx=ast.Load()),
        args=[gen],
        keywords=[],
    )
    return call


def mix_transform(tree: ast.Module, rng: random.Random,
                  stats=None, min_len: int = 4,
                  max_pieces: int = 4) -> int:
    """AST 变换：拆散字符串常量为 XOR 编码的 bytes 内联表达式。

    返回变换的字符串数。tree 原地修改。使用 NodeTransformer 遍历
    所有 ast.Constant(str) 节点（赋值/调用参数/return/比较等全覆盖）。
    """
    count = 0
    docs = _docstring_nodes(tree)

    class _MixVisitor(ast.NodeTransformer):
        def visit_JoinedStr(self, node):
            # f-string 保护（v1.11.28 P0 修复）：JoinedStr.values 按语法
            # 只允许 Constant/FormattedValue 子节点。字面量片段若被替换
            # 成 setdefault(...) Call 会产生非法 AST——ast.unparse 在
            # 3.12+ 直接 AttributeError/UnboundLocalError（_fstring_Call
            # 分发失败），compile 侧行为同样未定义。这里只递归
            # FormattedValue（插值表达式内部的字符串仍可混淆），
            # format_spec 经由 FormattedValue 的 generic 递归同样受保护。
            for v in node.values:
                if isinstance(v, ast.FormattedValue):
                    self.visit(v)
            return node

        def visit_Str(self, node):
            if id(node) in docs:
                return node
            return self.visit_Constant(ast.Constant(value=node.s))

        def visit_Constant(self, node):
            nonlocal count
            if id(node) in docs or not isinstance(node.value, str):
                return node
            raw = node.value.encode("utf-8")
            if len(raw) < max(min_len, 4):
                return node
            n_pieces = rng.randint(2, max(2, min(max_pieces,
                                                 len(raw) // 2)))
            if n_pieces < 2:
                return node
            if n_pieces == 2:
                cuts = [rng.randint(1, len(raw) - 1)]
            else:
                cuts = sorted(rng.sample(range(1, len(raw)), n_pieces - 1))
            slices = []
            prev = 0
            for c in cuts:
                slices.append(raw[prev:c])
                prev = c
            slices.append(raw[prev:])
            keys = [rng.randint(1, 255) for _ in slices]
            parts = [_make_xor_expr(sl, k, rng)
                     for sl, k in zip(slices, keys)]
            if len(parts) == 1:
                joined = parts[0]
            else:
                joined = parts[0]
                for p in parts[1:]:
                    joined = ast.BinOp(left=joined, op=ast.Add(), right=p)
            slot = _CACHE_NEXT[0]
            _CACHE_NEXT[0] += 1
            _MIX_CACHE[slot] = node.value
            # 表达式变为：
            #   (_apMixC.get(N) or _apMixC.setdefault(
            #       N, (expr).decode()))——首次解、后续 O(1)
            decode_call = ast.Call(
                func=ast.Attribute(value=joined, attr="decode",
                                   ctx=ast.Load()),
                args=[ast.Constant(value="utf-8")],
                keywords=[],
            )
            result = ast.Call(
                func=ast.Attribute(
                    value=ast.Call(
                        func=ast.Attribute(
                            value=ast.Name(id="_apMixC", ctx=ast.Load()),
                            attr="setdefault", ctx=ast.Load()),
                        args=[ast.Constant(value=slot), decode_call],
                        keywords=[],
                    ),
                    attr="__class__" if False else "get",
                    ctx=ast.Load(),
                ),
                args=[ast.Constant(value=slot)],
                keywords=[],
            )
            # 简化：直接 setdefault 即可（首次解+缓存，后续返回缓存值）
            result = ast.Call(
                func=ast.Attribute(
                    value=ast.Name(id="_apMixC", ctx=ast.Load()),
                    attr="setdefault", ctx=ast.Load()),
                args=[ast.Constant(value=slot), decode_call],
                keywords=[],
            )
            count += 1
            if hasattr(stats, "mixed"):
                stats.mixed += 1
            return result

    # 插入运行时缓存 dict（在模块顶部；docstring 之后）
    cache_init = ast.parse(
        "_apMixC = {}"
    ).body
    insert_at = 0
    if (tree.body and isinstance(tree.body[0], ast.Expr)
            and _ast_is_str_const(getattr(tree.body[0], "value", None))):
        insert_at = 1
    tree.body[insert_at:insert_at] = cache_init
    _MixVisitor().visit(tree)
    ast.fix_missing_locations(tree)
    return count


def mixstr_available() -> bool:
    return True
