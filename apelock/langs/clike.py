# -*- coding: utf-8 -*-
"""Java / C# 源码级混淆的公共实现。

设计原则与 Python 后端一致：**宁可少改，不可改错**。
- 注释剥离：保留换行，行号不变
- 字符串加密：跳过编译期常量上下文（注解/特性/case/const/final/switch 等）
- 标识符重命名：只改方法参数与局部变量，且要求「全文件唯一 + 全部出现位置都在作用域内」
"""

from ..dataclasses_compat import dataclass


# ================================================================ 词法

@dataclass
class Token:
    kind: str                 # ws / comment / preproc / string / char / ident / number / punct
    text: str
    start: int = 0
    end: int = 0
    flavor: str = ""          # plain / verbatim / interpolated / raw / textblock
    line_start: bool = False


_ID_START = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_$")
_DIGITS = set("0123456789")
_PUNCT3 = ("...",)
_PUNCT2 = ("->", "=>", "::", "?.", "??", "&&", "||", "==", "!=",
           "++", "--", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=",
           "<=", ">=", "??=")


def _is_id_start(c):
    return c in _ID_START or (c.isalpha() and ord(c) > 127)


def _is_id_cont(c):
    return _is_id_start(c) or c in _DIGITS or (c.isdigit() and ord(c) > 127)


def _scan_quoted(src, i, quote='"'):
    """从开引号处扫描普通字符串，返回结束位置（不含）。"""
    n = len(src)
    j = i + 1
    while j < n:
        c = src[j]
        if c == "\\":
            j += 2
            continue
        if c == quote:
            return j + 1
        j += 1
    return n


def _scan_verbatim(src, i, quote='"'):
    """C# 逐字字符串 @"..."：双写引号是转义。"""
    n = len(src)
    j = i + 1
    while j < n:
        if src[j] == quote:
            if j + 1 < n and src[j + 1] == quote:
                j += 2
                continue
            return j + 1
        j += 1
    return n


def _scan_raw(src, i, quote='"'):
    """C# / Java 三引号以上的原始字符串。"""
    n = len(src)
    q = 0
    while i + q < n and src[i + q] == quote:
        q += 1
    j = i + q
    while j < n:
        if src.startswith(quote * q, j):
            return j + q
        j += 1
    return n


def _try_csharp_string(src, i):
    """识别 C# 字符串前缀，返回 (end, flavor) 或 None。"""
    n = len(src)
    j = i
    dollars = 0
    at = False
    while j < n and src[j] == "$":
        dollars += 1
        j += 1
    if j < n and src[j] == "@":
        at = True
        j += 1
        while j < n and src[j] == "$":
            dollars += 1
            j += 1
    if j >= n or src[j] != '"':
        return None
    if src.startswith('"""', j):
        end = _scan_raw(src, j)
        flavor = "raw"
    elif at:
        end = _scan_verbatim(src, j)
        flavor = "verbatim"
    else:
        end = _scan_quoted(src, j)
        flavor = "plain"
    if dollars:
        flavor = "interpolated"
    return end, flavor


def lex(src, cfg):
    """把源码切成 Token 列表（保留空白与注释，便于无损重建）。"""
    tokens = []
    n = len(src)
    i = 0
    line_start = True

    def add(kind, end, flavor=""):
        nonlocal i, line_start
        tokens.append(Token(kind, src[i:end], i, end, flavor, line_start))
        i = end
        line_start = False

    while i < n:
        c = src[i]

        # 空白
        if c in " \t\r\n\f\v":
            j = i + 1
            while j < n and src[j] in " \t\r\n\f\v":
                j += 1
            text = src[i:j]
            tokens.append(Token("ws", text, i, j, "", line_start))
            if "\n" in text:
                line_start = True
            i = j
            continue

        # C# 预处理器指令：整行保留
        if cfg.preprocessor and c == "#" and line_start:
            j = src.find("\n", i)
            if j < 0:
                j = n
            tokens.append(Token("preproc", src[i:j], i, j, "", line_start))
            i = j
            line_start = False
            continue

        # 注释
        if c == "/" and i + 1 < n and src[i + 1] == "/":
            j = src.find("\n", i)
            if j < 0:
                j = n
            tokens.append(Token("comment", src[i:j], i, j, "", line_start))
            i = j
            line_start = False
            continue
        if c == "/" and i + 1 < n and src[i + 1] == "*":
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            tokens.append(Token("comment", src[i:j], i, j, "", line_start))
            i = j
            line_start = False
            continue

        # 字符串
        if cfg.name == "csharp":
            got = None
            if c in ('"', "$", "@"):
                got = _try_csharp_string(src, i)
            if got:
                end, flavor = got
                add("string", end, flavor)
                continue
        else:
            if src.startswith('"""', i):
                end = _scan_raw(src, i)
                add("string", end, "textblock")
                continue
            if c == '"':
                end = _scan_quoted(src, i)
                add("string", end, "plain")
                continue

        # 字符字面量
        if c == "'":
            add("char", _scan_quoted(src, i, "'"), "char")
            continue

        # 标识符（C# 允许 @class 这种逐字标识符）
        if _is_id_start(c) or (cfg.name == "csharp" and c == "@"
                               and i + 1 < n and _is_id_start(src[i + 1])):
            j = i + 1 if c == "@" else i
            while j < n and _is_id_cont(src[j]):
                j += 1
            add("ident", j)
            continue

        # 数字
        if c in _DIGITS or (c == "." and i + 1 < n and src[i + 1] in _DIGITS):
            j = i + 1
            while j < n:
                ch = src[j]
                if ch.isalnum() or ch == "_":
                    j += 1
                elif ch == "." and not (j + 1 < n and src[j + 1] == "."):
                    j += 1
                elif ch in "+-" and j > i and src[j - 1] in "eE":
                    j += 1
                else:
                    break
            add("number", j)
            continue

        # 运算符 / 标点
        matched = None
        for op in _PUNCT3:
            if src.startswith(op, i):
                matched = op
                break
        if not matched:
            for op in _PUNCT2:
                if src.startswith(op, i):
                    matched = op
                    break
        end = i + (len(matched) if matched else 1)
        add("punct", end)

    return tokens


def _significant(tokens):
    return [t for t in tokens if t.kind not in ("ws", "comment", "preproc")]


# ================================================================ 字面量还原

_JAVA_ESC = {"b": "\b", "t": "\t", "n": "\n", "f": "\f", "r": "\r",
             '"': '"', "'": "'", "\\": "\\", "s": " "}
_CS_ESC = {"0": "\0", "a": "\a", "b": "\b", "f": "\f", "n": "\n",
           "r": "\r", "t": "\t", "v": "\v", "e": "\x1b", '"': '"',
           "'": "'", "\\": "\\"}


def _unescape(text, cfg):
    out = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c != "\\":
            out.append(c)
            i += 1
            continue
        i += 1
        if i >= n:
            return None
        e = text[i]
        if cfg.name == "java":
            if e in _JAVA_ESC:
                out.append(_JAVA_ESC[e])
                i += 1
            elif e == "u":
                j = i
                while j < n and text[j] == "u":
                    j += 1
                if j + 4 > n:
                    return None
                try:
                    out.append(chr(int(text[j:j + 4], 16)))
                except ValueError:
                    return None
                i = j + 4
            elif e in "01234567":
                j = i
                while j < n and j < i + 3 and text[j] in "01234567":
                    j += 1
                out.append(chr(int(text[i:j], 8)))
                i = j
            elif e == "\n":
                i += 1
            else:
                return None
        else:
            if e in _CS_ESC:
                out.append(_CS_ESC[e])
                i += 1
            elif e in ("u", "U"):
                size = 4 if e == "u" else 8
                if i + 1 + size > n:
                    return None
                try:
                    out.append(chr(int(text[i + 1:i + 1 + size], 16)))
                except ValueError:
                    return None
                i += 1 + size
            elif e == "x":
                j = i + 1
                while j < n and j < i + 5 and text[j] in "0123456789abcdefABCDEF":
                    j += 1
                if j == i + 1:
                    return None
                out.append(chr(int(text[i + 1:j], 16)))
                i = j
            else:
                return None
    return "".join(out)


def _plain_string_value(tok, cfg):
    """只接受可安全加密的普通字符串字面量。"""
    if tok.kind != "string" or tok.flavor not in ("plain", ""):
        return None
    text = tok.text
    if len(text) < 2 or not text.endswith('"'):
        return None
    return _unescape(text[1:-1], cfg)


# ================================================================ 区间工具

class _Ranges:
    """用差分数组批量标记需要跳过的 token 区间。"""

    def __init__(self, n):
        self.diff = [0] * (n + 1)

    def add(self, a, b):
        if a < 0 or b < 0 or a > b:
            return
        self.diff[a] += 1
        self.diff[b + 1] -= 1

    def build(self):
        out = [False] * (len(self.diff) - 1)
        cur = 0
        for i in range(len(out)):
            cur += self.diff[i]
            out[i] = cur > 0
        return out


def _pairs(sig, open_ch, close_ch):
    stack, pair = [], {}
    for i, t in enumerate(sig):
        if t.text == open_ch:
            stack.append(i)
        elif t.text == close_ch and stack:
            j = stack.pop()
            pair[j] = i
            pair[i] = j
    return pair
