# -*- coding: utf-8 -*-
"""
ApeLock 猿锁 · AST 变换模块
============================
在源码编译前施加的纯语法树变换，全部基于标准库 ast：

1. DocstringStripper  —— 剥离模块/类/函数的文档字符串（--keep-docs 可保留）
2. StringEncryptor    —— 字符串常量 XOR+Base64 加密，运行时由注入的解码器还原

安全边界（避免改变程序语义，变换会自动跳过）：
- f-string（ast.JoinedStr）：跳过整棵子树，防止 format-spec 被破坏
- match/case 字面量模式（ast.MatchValue）：模式必须是常量，不能替换成函数调用
- 空字符串：保留原样（作为哨兵值的场景较多，加密收益为零）
"""

import ast
import base64
import hashlib
import re

from .fingerprint import runtime_source as _fingerprint_source
from .compat import ast_const as _ast_const, ast_is_str_const as _a_str_const, \
    ast_const_value as _a_const_value


# ---------------------------------------------------------------- 工具函数

def xor_bytes(data: bytes, key: bytes) -> bytes:
    """循环 XOR。编码端（加密）与解码器（还原）共用同一逻辑。"""
    if not key:
        return data
    klen = len(key)
    return bytes(b ^ key[i % klen] for i, b in enumerate(data))


def rand_name(rng) -> str:
    """生成不会与用户代码冲突的随机标识符。

    前缀必须是【单】下划线：双下划线开头的标识符出现在类体内会被
    Python 编译器名称改写（name mangling，如 __x → _Cls__x），
    导致解码器调用点 NameError。单下划线无此问题且极少撞名。
    """
    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789"
    body = "".join(rng.choice(alphabet) for _ in range(12))
    return f"_{body}"


# ---------------------------------------------------------- 文档字符串剥离

def _is_docstring(node) -> bool:
    """判断节点是否是模块/类/函数的文档字符串。"""
    return (isinstance(node, ast.Expr)
            and _a_str_const(getattr(node, "value", None)))


class DocstringStripper(ast.NodeTransformer):
    """剥离模块 / 类 / 函数（含 async）的 docstring。

    说明：compile(..., optimize=2) 本身也会剥离 docstring 与 assert，
    本类仅在 keep_docs=False（默认）时由调用方启用，保证优化等级下
    docstring 确实不进入字节码。
    """

    def _strip(self, node):
        body = getattr(node, "body", None)
        if not body:
            return node
        first = body[0]
        if _is_docstring(first):
            if len(body) > 1:
                node.body = body[1:]
            else:
                node.body = [ast.Pass()]
        return node

    def visit_Module(self, node):
        self.generic_visit(node)
        return self._strip(node)

    def visit_ClassDef(self, node):
        self.generic_visit(node)
        return self._strip(node)

    def visit_FunctionDef(self, node):
        self.generic_visit(node)
        return self._strip(node)

    def visit_AsyncFunctionDef(self, node):
        self.generic_visit(node)
        return self._strip(node)


# ------------------------------------------------------------ 字符串加密

# 注入到被混淆源码顶部的解码器。注意：此段文本在「变换之后」拼接，
# 其内部的字符串字面量不会被再次加密。
#
# 【加固项 3】v0.4.0 原实现把 XOR 密钥以 `_k=<bytes>` 明文 default 参数内嵌，
# 文件里直接 grep 到密钥即可离线还原全部字符串。现在改为**运行时派生**：
#
#     SK = SHA256(seed ‖ ctx)[:16]
#
#   - 默认模式：ctx = 构建期随机 salt（明文但不是密钥本身）
#   - --keybind 模式：ctx = 运行期机器指纹（与 --bind 一致）
#     → 产物离开目标机无法还原字符串，静态解析失效
_DECODER_TEMPLATE = """\
import base64 as {b64}, hashlib as {h}, uuid as {u}, platform as {p}
{seed_name} = {seed!r}
{fp_src}def {ctx_fn}():
    return {ctx_expr}
{sk_name} = {h}.sha256({seed_name} + {ctx_fn}()).digest()[:16]
{cache_name} = {{}}
def {func}(_s):
    _c = {cache_name}.get(_s)
    if _c is not None:
        return _c
    _r = bytearray({b64}.b64decode(_s))
    _k = {sk_name}
    for _i in range(len(_r)):
        _r[_i] ^= _k[_i % len(_k)]
    _c = _r.decode("utf-8")
    {cache_name}[_s] = _c
    return _c
"""

# 与 license.machine_fingerprint / packer._fingerprint_runtime_src 同算法
_FP_SRC = """\
def {fp_fn}():
    _node = {u}.getnode()
    _mac = None if (_node >> 40) & 1 else '{{:012x}}'.format(_node)
    _parts = [{p}.system(), {p}.node(), {p}.machine() or '']
    if _mac:
        _parts.append(_mac)
    return {h}.sha256('|'.join(_parts).encode('utf-8')).hexdigest()[:32]

"""


class StringEncryptor(ast.NodeTransformer):
    """将 str 常量替换为 `<解码器>(b"<密文>")` 调用。

    每个文件使用独立随机密钥；解密在运行时首次调用时完成，
    静态分析工具（grep/strings/AST 反编译器）无法直接读出明文。

    v0.6.0 新增：
    - include/exclude 正则过滤（--strings-include / --strings-exclude）
    - 最短长度过滤（--strings-min-len）
    - f-string 字面量片段加密（表达式与 format-spec 保持原样）
    - 跳过类型注解，避免 from __future__ import annotations 下把
      `Call` 源码写进 __annotations__
    """

    def __init__(self, key: bytes, func_name: str, include: str = "",
                 exclude: str = "", min_len: int = 1):
        self.key = key
        self.func_name = func_name
        self.include = re.compile(include) if include else None
        self.exclude = re.compile(exclude) if exclude else None
        self.min_len = max(0, int(min_len))
        self.count = 0
        # trace 用：按过滤规则统计"没加密"的数量（仅统计真正的 str 候选）
        self.skips = {"min_len": 0, "include": 0, "exclude": 0}

    # ---- 过滤 ----

    def _should_encrypt(self, value):
        if not isinstance(value, str) or not value:
            return False
        if len(value) < self.min_len:
            self.skips["min_len"] += 1
            return False
        if self.include is not None and not self.include.search(value):
            self.skips["include"] += 1
            return False
        if self.exclude is not None and self.exclude.search(value):
            self.skips["exclude"] += 1
            return False
        return True

    def _make_call(self, node):
        text = _a_const_value(node)     # 代际无关（Constant.value / Str.s）
        cipher = base64.b64encode(
            xor_bytes(text.encode("utf-8"), self.key))
        self.count += 1
        call = ast.Call(
            func=ast.Name(id=self.func_name, ctx=ast.Load()),
            args=[_ast_const(value=cipher)],
            keywords=[],
        )
        return ast.copy_location(call, node)

    # ---- 需要整棵跳过的节点（返回 node 且不 generic_visit，即不下潜）----

    def _visit_holder(self, node):
        """跳过 docstring 本身，其余 body 正常加密，保住 __doc__ 语义。"""
        body = getattr(node, "body", None)
        doc = None
        if body and _is_docstring(body[0]):
            doc = body[0]
            node.body = body[1:]
        self.generic_visit(node)
        if doc is not None:
            node.body.insert(0, doc)
        return node

    def visit_Module(self, node):
        return self._visit_holder(node)

    def visit_ClassDef(self, node):
        return self._visit_holder(node)

    def _visit_function(self, node):
        """只访问函数体与默认值；参数/返回值注解保持原样。"""
        body = node.body
        doc = None
        if body and _is_docstring(body[0]):
            doc = body[0]
            node.body = body[1:]
        for dec in node.decorator_list:
            self.visit(dec)
        for default in node.args.defaults:
            self.visit(default)
        for default in node.args.kw_defaults:
            if default is not None:
                self.visit(default)
        for stmt in node.body:
            self.visit(stmt)
        if doc is not None:
            node.body.insert(0, doc)
        return node

    def visit_FunctionDef(self, node):
        return self._visit_function(node)

    def visit_AsyncFunctionDef(self, node):
        return self._visit_function(node)

    def visit_Lambda(self, node):
        for default in node.args.defaults:
            self.visit(default)
        for default in node.args.kw_defaults:
            if default is not None:
                self.visit(default)
        self.visit(node.body)
        return node

    def visit_AnnAssign(self, node):
        # 注解表达式不能替换成调用：from __future__ import annotations 时
        # 编译器会把调用源码写进 __annotations__，语义会改变。
        self.visit(node.target)
        if node.value is not None:
            self.visit(node.value)
        return node

    def visit_arg(self, node):
        return node

    def visit_FormattedValue(self, node):
        # 只处理表达式；format-spec 里的字面量保持原样，避免破坏格式语义。
        self.visit(node.value)
        return node

    def visit_JoinedStr(self, node):
        """把 f-string 拆成「加密字面量 + 原 FormattedValue」的拼接。

        例如 f"a{x}b" -> _dec(...) + f"{x}" + _dec(...)。
        求值顺序与 str() 语义保持不变；format-spec 与嵌套表达式不加密。
        """
        parts = []
        for value in node.values:
            if _a_str_const(value):
                sval = value.value if isinstance(value, ast.Constant) \
                    else value.s              # 3.6/3.7 ast.Str
                if self._should_encrypt(sval):
                    parts.append(self._make_call(value))
                else:
                    parts.append(value)
            else:
                visited = self.visit(value)
                parts.append(ast.copy_location(
                    ast.JoinedStr(values=[visited]), value))
        if not parts:
            return node
        if len(parts) == 1:
            return ast.copy_location(parts[0], node)
        out = parts[0]
        for part in parts[1:]:
            out = ast.BinOp(left=out, op=ast.Add(), right=part)
        return ast.copy_location(out, node)

    def visit_MatchValue(self, node):
        # match/case 的字面量模式必须是常量，不能变成调用表达式
        return node

    # ---- 常量替换 ----

    def visit_Constant(self, node):
        if self._should_encrypt(node.value):
            return self._make_call(node)
        return node

    def visit_Str(self, node):
        """3.6/3.7 旧式字符串节点（3.8+ 由 visit_Constant 接管）。"""
        if self._should_encrypt(node.s):
            return self._make_call(node)
        return node


def derive_strings_key(seed: bytes, bind_fp: str = "") -> bytes:
    """构建端派生字符串密钥 —— 必须与运行时解码器逐字节一致。

    对偶关系：
        运行时  SK = SHA256(seed ‖ fp_hex)[:16]   （--keybind）
        运行时  SK = SHA256(seed ‖ b'')[:16]      （默认）
    所以构建端用 --bind 传入的同一个 fp 十六进制串即可对齐。
    """
    return hashlib.sha256(seed + (bind_fp.encode("utf-8") if bind_fp
                                  else b"")).digest()[:16]


def build_decoder_source(seed: bytes, func_name: str, rng,
                         bind_fp: str = "", fp_components: str = "base") -> str:
    """生成解码器源码文本（含随机化的模块别名）。

    【加固项 3】密钥不再以 `_k=<bytes>` 明文内嵌，改为模块级一次性派生。
    v0.6.0 起指纹组件可配置（base/disk/ip/domain），构建端 --bind 必须用
    同一组 --fp-components 计算，否则运行端派生出的密钥不一致。
    """
    b64_n, h_n, u_n, p_n = (rand_name(rng) for _ in range(4))
    seed_n = rand_name(rng)
    sk_n = rand_name(rng)
    ctx_n = rand_name(rng)
    fp_n = rand_name(rng)
    cache_n = rand_name(rng)

    if bind_fp:
        fp_src = _fingerprint_source(fp_components, fp_n)
        ctx_expr = f"{fp_n}().encode('utf-8')"
    else:
        fp_src = ""
        ctx_expr = "b''"

    return _DECODER_TEMPLATE.format(
        b64=b64_n, h=h_n, u=u_n, p=p_n,
        seed_name=seed_n, seed=seed, fp_src=fp_src,
        ctx_fn=ctx_n, ctx_expr=ctx_expr, sk_name=sk_n, func=func_name,
        cache_name=cache_n,
    )
