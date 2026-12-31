# -*- coding: utf-8 -*-
"""Java / C# 表达式 AST（P1）：让整数混淆按结构而非 token 顺序判定。

v1.11.24 的 clike arith 是 token 级扫描：只要 ``tok.kind == number`` 且不在
编译期常量上下文就改写。它无法区分「表达式里的整数」和「语法位置上的整数」
（数组维度、标记参数之外的语法数字等）。本模块在既有零依赖词法器之上做
一层**递归下降表达式解析**，只把真正落在表达式树里的整数字面量交给改写器。

它不是完整的 Java/C# 语法树：只解析表达式（算术/位/比较/括号/调用/下标），
语句与声明仍由现有保守规则处理。因此仍属源码级预处理，**不是 BCE/VME**。
"""

from .clike_arith import (_collect_skips, _encode, _helper_call, _parse_int)

# 边界 token：表达式在这些符号处结束（括号内由 primary 递归处理）
_BOUNDARY = {";", "{", "}", ",", "=", "=>", "?", ":", "return", "case",
             "new", "throw", "yield", "break", "continue",
             # 复合赋值也是表达式边界：否则 `total += i * 7 + 12345`
             # 会把 `total +=` 吞进解析片段，导致整个表达式判定失败。
             "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="}
_OPS_CMP = {"<", ">", "<=", ">=", "==", "!=", "instanceof"}
_OPS_ADD = {"+", "-"}
_OPS_MUL = {"*", "/", "%"}


class _P:
    """轻量递归下降解析器；只记录结构，不生成源码。"""

    def __init__(self, toks, start, end):
        self.t = toks
        self.i = start
        self.end = end
        self.ok = True
        self.numbers = set()          # 表达式树中的整数字面量 token 下标

    def text(self):
        return self.t[self.i].text if self.i < self.end else ""

    def take(self):
        tok = self.t[self.i]
        self.i += 1
        return tok

    def eat(self, s):
        if self.text() == s:
            self.i += 1
            return True
        return False

    def parse(self):
        node = self.compare()
        if self.i != self.end:        # 未能完整消费 → 不信任这段结构
            self.ok = False
        return node

    def compare(self):
        left = self.bit_or()
        while self.text() in _OPS_CMP:
            self.take()
            left = self.bit_or()
        return left

    def bit_or(self):
        left = self.bit_xor()
        while self.text() == "|":
            self.take()
            left = self.bit_xor()
        return left

    def bit_xor(self):
        left = self.bit_and()
        while self.text() == "^":
            self.take()
            left = self.bit_and()
        return left

    def bit_and(self):
        left = self.shift()
        while self.text() == "&":
            self.take()
            left = self.shift()
        return left

    def shift(self):
        left = self.additive()
        while self.text() in ("<<", ">>", ">>>"):
            self.take()
            left = self.additive()
        return left

    def additive(self):
        left = self.mult()
        while self.text() in _OPS_ADD:
            self.take()
            left = self.mult()
        return left

    def mult(self):
        left = self.unary()
        while self.text() in _OPS_MUL:
            self.take()
            left = self.unary()
        return left

    def unary(self):
        if self.text() in ("+", "-", "~", "!"):
            self.take()
            return self.unary()
        return self.primary()

    def primary(self):
        if self.i >= self.end:
            self.ok = False
            return None
        tok = self.t[self.i]
        if tok.kind == "number":
            self.i += 1
            if _parse_int(tok.text) is not None:
                self.numbers.add(self.i - 1)
            return ("num", self.i - 1)
        if self.eat("("):
            node = self.compare()
            if not self.eat(")"):
                self.ok = False
            return ("group", node)
        if tok.kind in ("ident",) or tok.text in ("this", "super"):
            self.i += 1
            while self.text() == ".":
                self.i += 1
                if self.i < self.end and self.t[self.i].kind == "ident":
                    self.i += 1
                else:
                    self.ok = False
                    break
            if self.eat("("):          # 方法调用实参也是表达式
                args = []
                while self.text() not in (")", "") and self.i < self.end:
                    args.append(self.compare())
                    if not self.eat(","):
                        break
                if not self.eat(")"):
                    self.ok = False
            while self.eat("["):       # 下标
                self.compare()
                if not self.eat("]"):
                    self.ok = False
            return ("ident", tok.text)
        # 字符串/字符/其它 token 作为不透明叶子，避免误判其中的数字
        self.i += 1
        return ("opaque", tok.text)


def _pairs(sig, opener, closer):
    out = {}
    stack = []
    for i, t in enumerate(sig):
        if t.text == opener:
            stack.append(i)
        elif t.text == closer and stack:
            o = stack.pop()
            out[o] = i
            out[i] = o
    return out


def _region(sig, idx, paren, bracket):
    """找到 idx 所在的最小表达式片段 [left, right)。

    遇到成对的 ()/[] 整体跳过；遇边界词停止。解析失败时返回 None。
    """
    n = len(sig)
    left = idx
    depth = 0
    for k in range(idx - 1, -1, -1):
        txt = sig[k].text
        if txt in (")", "]"):
            m = paren.get(k) if txt == ")" else bracket.get(k)
            if m is None:
                return None
            k = m
            continue
        if txt == "(":
            continue
        if depth == 0 and txt in _BOUNDARY:
            break
        left = k
    right = idx + 1
    k = idx + 1
    while k < n:
        txt = sig[k].text
        if txt in ("(", "["):
            m = paren.get(k) if txt == "(" else bracket.get(k)
            if m is None:
                return None
            k = m + 1
            continue
        if txt == ")":
            break
        if txt in _BOUNDARY:
            break
        right = k + 1
        k += 1
    if left >= right:
        return None
    return left, right


def eligible_literals(sig, cfg):
    """返回可安全改写的整数字面量下标集合（AST 认定 + 常量上下文跳过）。"""
    paren = _pairs(sig, "(", ")")
    bracket = _pairs(sig, "[", "]")
    skip = _collect_skips(sig, cfg, paren, bracket)
    out = set()
    for i, tok in enumerate(sig):
        if tok.kind != "number" or i in skip or _parse_int(tok.text) is None:
            continue
        region = _region(sig, i, paren, bracket)
        if region is None:
            continue
        p = _P(sig, region[0], region[1])
        p.parse()
        if p.ok and i in p.numbers:
            out.add(i)
    return out


def encrypt_ints_ast(tokens, sig, cfg, rng, namespace, warnings, used_names,
                     helper_name):
    """clike arith 的 AST 版入口，签名与旧 token 级实现一致。"""
    eligible = eligible_literals(sig, cfg)
    table = []
    index_of = {}
    count = 0
    for i in eligible:
        tok = sig[i]
        value = _parse_int(tok.text)
        if value is None or abs(value) < 2:
            continue
        if value not in index_of:
            index_of[value] = len(table)
            table.append(_encode(value, len(table) % 3))
        tok.text = _helper_call(helper_name, cfg.name, index_of[value])
        count += 1
    if count == 0 and any(t.kind == "number" for t in sig):
        warnings.append("没有可安全改写的整数常量（AST 判定为语法位置或编译期常量）")
    return count, table
