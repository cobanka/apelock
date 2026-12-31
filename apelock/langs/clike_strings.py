# -*- coding: utf-8 -*-
"""Java / C# 字符串加密与主流程。"""

import base64

from .clike import _Ranges, _pairs, _plain_string_value


def _fresh_name(rng, used, prefix="_apel_"):
    for _ in range(128):
        body = "".join(rng.choice("abcdefghijklmnopqrstuvwxyz0123456789")
                       for _ in range(8))
        name = prefix + body
        if name not in used:
            return name
    raise RuntimeError("无法生成不冲突的随机标识符")


def _xor(data, key):
    return bytes(b ^ key[i % len(key)] for i, b in enumerate(data))


def _depth_arrays(sig):
    """返回 (brace_depth, paren_depth, enclosing_paren_index)。"""
    n = len(sig)
    bd = [0] * n
    pd = [0] * n
    encl = [-1] * n
    cur_b = cur_p = 0
    pstack = []
    for i, t in enumerate(sig):
        bd[i] = cur_b
        pd[i] = cur_p
        encl[i] = pstack[-1] if pstack else -1
        if t.text == "{":
            cur_b += 1
        elif t.text == "}":
            cur_b = max(0, cur_b - 1)
        elif t.text == "(":
            pstack.append(i)
            cur_p += 1
        elif t.text == ")":
            if pstack:
                pstack.pop()
            cur_p = max(0, cur_p - 1)
    return bd, pd, encl


def _namespace_at_end(sig, cfg):
    """C#：判断文件末尾所处的命名空间（注入的 helper 会落在这里）。"""
    if cfg.name != "csharp":
        return ""
    bd, _, _ = _depth_arrays(sig)
    file_ns = ""
    stack = []          # (depth_after_open, full_name)
    pending = {}        # 打开大括号索引 -> 完整命名空间
    i = 0
    while i < len(sig):
        t = sig[i]
        if t.text == "namespace":
            j = i + 1
            parts = []
            while j < len(sig) and sig[j].text not in ("{", ";"):
                if sig[j].text == "." or sig[j].kind == "ident":
                    parts.append(sig[j].text)
                j += 1
            if j >= len(sig):
                break
            name = "".join(parts)
            cur = file_ns
            if stack:
                cur = stack[-1][1]
            full = (cur + "." + name) if cur and name else (name or cur)
            if sig[j].text == ";":
                file_ns = full
            else:
                pending[j] = full
            i = j
            continue
        if t.text == "{" and i in pending:
            stack.append((bd[i] + 1, pending[i]))
        elif t.text == "}":
            while stack and stack[-1][0] >= bd[i]:
                stack.pop()
        i += 1
    if stack:
        return stack[-1][1]
    return file_ns


def _encrypt_strings(tokens, sig, cfg, rng, helper_name, key, namespace,
                     warnings):
    """原地改写字符串 token，返回加密数量。"""
    n = len(sig)
    ranges = _Ranges(n)
    brace = _pairs(sig, "{", "}")
    paren = _pairs(sig, "(", ")")
    bracket = _pairs(sig, "[", "]")
    bd, pd, encl = _depth_arrays(sig)

    # ---- Java 字符串 ==/!= 是引用比较：加密会破坏 intern 语义 ----
    # 无法可靠追踪「哪个变量后来被 == 比较」，因此整文件保守放弃。
    if cfg.name == "java":
        for i, t in enumerate(sig):
            if t.text in ("==", "!=") and (
                    (i > 0 and sig[i - 1].kind == "string")
                    or (i + 1 < n and sig[i + 1].kind == "string")):
                warnings.append(
                    "检测到 Java 字符串 ==/!= 引用比较，已跳过整个文件的"
                    "字符串加密（避免改变 intern 语义）")
                return 0

    # ---- C# 特性 [Attr("...")]：参数必须是编译期常量 ----
    if cfg.name == "csharp":
        i = 0
        while i < n:
            if sig[i].text == "[":
                prev = sig[i - 1].text if i > 0 else ""
                attr = (i == 0 or sig[i].line_start
                        or prev in ("]", ";", "{", "}", "(", ",", "<",
                                    "=", "=>", "return", ":"))
                if attr and i in bracket:
                    ranges.add(i, bracket[i])
                    i = bracket[i] + 1
                    continue
            i += 1

    # ---- Java 注解 @Anno("...") / @interface 默认值 ----
    if cfg.name == "java":
        i = 0
        while i < n:
            if sig[i].text == "@":
                j = i + 1
                if j < n and sig[j].text == "interface":
                    k = j + 1
                    while k < n and sig[k].text not in ("{", ";"):
                        k += 1
                    if k < n and sig[k].text == "{" and k in brace:
                        ranges.add(k, brace[k])
                    i = k + 1
                    continue
                while j < n and (sig[j].kind == "ident"
                                 or sig[j].text == "."):
                    j += 1
                if j < n and sig[j].text == "(" and j in paren:
                    ranges.add(j, paren[j])
                i = j + 1
                continue
            i += 1

    # ---- switch：case 标签必须编译期常量 ----
    # 语句形式（switch (x) { ... }）：只跳过 case 标签到同层 : / -> 为止，
    # 函数体里的字符串可以加密（v1.1 起不再整段放弃）；
    # C# switch 表达式（x switch { "a" => ... }）：臂模式是常量，整段跳过。
    for i, t in enumerate(sig):
        if t.text != "switch":
            continue
        j = i + 1
        while j < n and sig[j].text not in ("{", ";"):
            j += 1
        if j >= n or sig[j].text != "{":
            continue
        end = brace.get(j)
        if end is None:
            continue
        head_is_paren = (i + 1 < n and sig[i + 1].text == "(")
        if cfg.name == "csharp" and not head_is_paren:
            ranges.add(j, end)
            continue
        k = j + 1
        while k < end:
            if sig[k].text == "case":
                m = k + 1
                while m < end and sig[m].text not in (":", "->"):
                    m += 1
                if m < end:
                    ranges.add(k, m)        # case 标签整段（含 : / -> 之前）
                    k = m + 1
                    continue
            k += 1

    # ---- Java final / C# const：编译期常量 ----
    for i, t in enumerate(sig):
        if t.text not in ("final", "const"):
            continue
        for j in range(i + 1, n):
            if sig[j].text in (";", "{") and bd[j] == bd[i]:
                ranges.add(i, j if sig[j].text == ";" else j - 1)
                break

    # ---- C# 可选参数默认值：方法参数表里的 = "..." ----
    if cfg.name == "csharp":
        for i, t in enumerate(sig):
            if t.text != "=" or encl[i] < 0:
                continue
            op = encl[i]
            before = sig[op - 1].text if op > 0 else ""
            if before in ("if", "while", "for", "foreach", "switch",
                          "lock", "using", "catch", "fixed"):
                continue
            # 到同层 , 或 ) 为止
            for j in range(i + 1, n):
                if sig[j].text in (",", ")") and pd[j] == pd[i]:
                    ranges.add(i, j)
                    break

    # ---- Java synchronized("...") / C# lock("...")：锁对象不能被替换 ----
    for i, t in enumerate(sig):
        if cfg.name == "java" and t.text == "synchronized" \
                and i + 1 < n and sig[i + 1].text == "(" and i + 1 in paren:
            ranges.add(i + 1, paren[i + 1])
        elif cfg.name == "csharp" and t.text == "lock" \
                and i + 1 < n and sig[i + 1].text == "(" and i + 1 in paren:
            ranges.add(i + 1, paren[i + 1])

    # ---- C# ReferenceEquals(s, "...")：引用比较 ----
    if cfg.name == "csharp":
        for i, t in enumerate(sig):
            if t.text == "ReferenceEquals" and i + 1 < n \
                    and sig[i + 1].text == "(" and i + 1 in paren:
                ranges.add(i + 1, paren[i + 1])

    skip = ranges.build()
    count = 0
    for i, tok in enumerate(sig):
        if skip[i] or tok.kind != "string":
            continue
        value = _plain_string_value(tok, cfg)
        if value is None or value == "":
            continue
        prev = sig[i - 1].text if i > 0 else ""
        nxt = sig[i + 1].text if i + 1 < n else ""
        if prev in ("==", "!=") or nxt in ("==", "!="):
            continue
        if cfg.name == "csharp" and prev in ("is", "and", "or", "not"):
            continue
        b64 = base64.b64encode(
            _xor(value.encode("utf-8"), key)).decode("ascii")
        tok.text = f'{cfg.helper_call(helper_name, namespace)}("{b64}")'
        count += 1
    if count == 0 and any(t.kind == "string" for t in sig):
        warnings.append("没有可安全加密的字符串（已跳过常量/注解/模式上下文）")
    return count


def _reconstruct(tokens, keep_comments):
    parts = []
    for t in tokens:
        if t.kind == "comment" and not keep_comments:
            newlines = t.text.count("\n")
            parts.append("\n" * newlines if newlines else " ")
        else:
            parts.append(t.text)
    return "".join(parts)
