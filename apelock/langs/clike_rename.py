# -*- coding: utf-8 -*-
"""Java / C# 局部标识符重命名（保守版）。

默认只处理方法体（含嵌套块）里的局部变量；显式开启 rename_params 时
才处理方法/构造器的参数。

安全约束：
- 全文件只声明一次（避免同名遮蔽）
- 所有出现位置都必须落在声明的作用域内
- 与成员名/类型名/方法名/字符串内容冲突的一律放弃
- 字符串插值、`obj.name`、`name:`、`name(` 等出现形式直接放弃
"""

import re

from .clike import _pairs


_CONTROL = ("if", "for", "while", "switch", "catch", "synchronized",
            "using", "lock", "foreach", "fixed", "try")
_ANON_STOP = (";", "{", "}", "=")

# 可以作为类型出现在声明开头的关键字
_TYPE_KEYWORDS = frozenset("""
boolean byte char double float int long short void
bool sbyte ushort uint ulong decimal string object dynamic nint nuint
""".split())


def _classify_braces(sig, cfg):
    n = len(sig)
    paren = _pairs(sig, "(", ")")
    bracket = _pairs(sig, "[", "]")
    brace = _pairs(sig, "{", "}")
    kind = [""] * n
    stack = []

    def nearest():
        for _, k in reversed(stack):
            if k in ("class", "method", "namespace"):
                return k
        return ""

    for i, t in enumerate(sig):
        if t.text == "{":
            k = _classify(i, sig, cfg, paren, bracket, stack, nearest)
            kind[i] = k
            stack.append((i, k))
        elif t.text == "}" and stack:
            stack.pop()
    return kind, paren, bracket, brace


def _classify(i, sig, cfg, paren, bracket, stack, nearest):
    j = i - 1
    while j >= 0:
        text = sig[j].text
        if text in (";", "{", "}"):
            break
        if text == ")" and j in paren:
            j = paren[j] - 1
            continue
        if text == "]" and j in bracket:
            j = bracket[j] - 1
            continue
        if text in ("class", "interface", "enum", "struct", "record"):
            # C# 泛型约束 `where T : class` 里的 class 不是类型声明
            if text == "class" and j > 0 and sig[j - 1].text == ":":
                j -= 1
                continue
            return "class"
        if text == "namespace":
            return "namespace"
        if text == "switch":
            return "switch"
        j -= 1

    prev = sig[i - 1].text if i > 0 else ""
    if prev in ("=>", "->"):
        return "method"
    if prev == "static" and nearest() == "class":
        return "method"
    if prev in ("else", "try", "finally", "do", "synchronized", "unsafe", "fixed"):
        return "block" if nearest() == "method" else "method"
    if prev in ("{", "}", ";") and nearest() == "class":
        return "method"
    if prev in ("get", "set", "init", "add", "remove") and nearest() == "class":
        return "method"

    # 方法体可能带 throws / where 子句：向前找同一语句里的 )，
    # 它才是「方法参数表」的结束，而不是紧挨 { 的那个 token。
    j = i - 1
    while j >= 0:
        text = sig[j].text
        if text in (";", "{", "}"):
            break
        if text == ")" and j in paren:
            op = paren[j]
            before = sig[op - 1].text if op > 0 else ""
            if before in _CONTROL:
                return "block"
            k = op - 1
            while k >= 0 and sig[k].text not in _ANON_STOP:
                if sig[k].text == "new":
                    return "class"
                k -= 1
            if nearest() == "class":
                return "method"
            return "block"
        j -= 1
    return "block"


def _scope_info(sig, kind):
    n = len(sig)
    chain = [()] * n
    stmt = [False] * n
    brace_at = [()] * n
    stack = []
    prev = ""
    for i, t in enumerate(sig):
        chain[i] = tuple(k for _, k in stack)
        brace_at[i] = tuple(x for x, _ in stack)
        if i == 0 or prev in (";", "{", "}"):
            stmt[i] = True
        if t.text == "{":
            stack.append((i, kind[i]))
        elif t.text == "}" and stack:
            stack.pop()
        prev = t.text
    return chain, stmt, brace_at


def _nearest(chain):
    for k in reversed(chain):
        if k in ("class", "method", "namespace"):
            return k
    return ""


def _skip_annotations(sig, a, b, cfg):
    """跳过参数前的 Java 注解 / C# 特性。"""
    while a < b:
        t = sig[a].text
        if cfg.name == "java" and t == "@":
            a += 1
            while a < b and (sig[a].kind == "ident" or sig[a].text == "."):
                a += 1
            if a < b and sig[a].text == "(":
                depth = 0
                while a < b:
                    if sig[a].text == "(":
                        depth += 1
                    elif sig[a].text == ")":
                        depth -= 1
                        if depth == 0:
                            a += 1
                            break
                    a += 1
            continue
        if cfg.name == "csharp" and t == "[":
            depth = 0
            while a < b:
                if sig[a].text == "[":
                    depth += 1
                elif sig[a].text == "]":
                    depth -= 1
                    if depth == 0:
                        a += 1
                        break
                a += 1
            continue
        break
    return a


def _skip_modifiers(sig, a, b, cfg):
    while a < b and (sig[a].text in cfg.modifiers
                     or (sig[a].text == "await" and a + 1 < b
                         and sig[a + 1].text in ("using", "var", "final"))):
        a += 1
    return a


def _parse_type(sig, a, b, cfg):
    """解析 [修饰符] 类型 名字，返回 (name_idx, type_tokens, end_idx) 或 None。"""
    a = _skip_annotations(sig, a, b, cfg)
    a = _skip_modifiers(sig, a, b, cfg)
    if a >= b or sig[a].kind != "ident":
        return None
    if sig[a].text in cfg.statement_keywords or sig[a].text == "(":
        return None
    if sig[a].text in cfg.keywords and sig[a].text not in _TYPE_KEYWORDS \
            and sig[a].text not in ("var", "dynamic"):
        return None

    type_tokens = [sig[a].text]
    i = a + 1
    while i + 1 < b and sig[i].text == "." and sig[i + 1].kind == "ident":
        type_tokens.append(sig[i + 1].text)
        i += 2
    if i < b and sig[i].text == "<":
        depth = 0
        closed = False
        while i < b:
            tok = sig[i].text
            if depth == 0 and tok in (";", "=", ")", "{", "}", "]"):
                return None
            type_tokens.append(tok)
            if tok == "<":
                depth += 1
            elif tok == ">":
                depth -= 1
                if depth == 0:
                    i += 1
                    closed = True
                    break
            i += 1
        if not closed:
            return None
    while i < b:
        if sig[i].text == "[" and i + 1 < b and sig[i + 1].text == "]":
            type_tokens.extend(("[", "]"))
            i += 2
        elif sig[i].text in ("?", "*", "..."):
            type_tokens.append(sig[i].text)
            i += 1
        else:
            break

    if i >= b or sig[i].kind != "ident":
        return None
    if sig[i].text in cfg.keywords or sig[i].text.startswith("@"):
        return None
    name_idx = i
    i += 1
    while i + 1 < b and sig[i].text == "[" and sig[i + 1].text == "]":
        i += 2
    return name_idx, type_tokens, i


def _terminator(text):
    return text in ("=", ";", ",", ")", ":", "{", "=>", "in")


def _body_after(sig, close, brace, n):
    """参数表/控制头之后的主体区间。返回 (start, end) 或 None。"""
    j = close + 1
    while j < n and sig[j].text in ("throws", "where", "when"):
        j += 1
        while j < n and sig[j].text not in ("{", ";", "=>"):
            j += 1
    # C# 构造器初始化：public Foo(int x) : base(x) { ... }
    if j < n and sig[j].text == ":" and j + 2 < n \
            and sig[j + 1].text in ("base", "this") \
            and sig[j + 2].text == "(":
        depth = 0
        k = j + 2
        while k < n:
            if sig[k].text == "(":
                depth += 1
            elif sig[k].text == ")":
                depth -= 1
                if depth == 0:
                    j = k + 1
                    break
            k += 1
    if j < n and sig[j].text == "=>":
        k = j + 1
        while k < n and sig[k].text != ";":
            k += 1
        return j + 1, min(k, n - 1)
    if j < n and sig[j].text == "{" and j in brace:
        return j + 1, brace[j]
    if j < n and sig[j].text == ";":
        return None
    return None


def _is_generic_open(sig, i, b):
    """区分 Map<String, Integer> 的 < 和 i < n 的比较。"""
    depth = 0
    for j in range(i, b):
        t = sig[j].text
        if t == "<":
            depth += 1
        elif t == ">":
            depth -= 1
            if depth == 0:
                return True
        elif t in (";", "=", ")", "{", "}", "&&", "||"):
            return False
    return False


def _split_top(sig, a, b, sep):
    """按顶层分隔符切分，跟踪 () [] {} 与泛型 <> 深度。"""
    out = []
    start = a
    depth = 0
    for i in range(a, b):
        t = sig[i].text
        if t in ("(", "[", "{"):
            depth += 1
        elif t in (")", "]", "}"):
            depth = max(0, depth - 1)
        elif t == "<" and _is_generic_open(sig, i, b):
            depth += 1
        elif t == ">" and depth > 0:
            depth = max(0, depth - 1)
        elif t == sep and depth == 0:
            out.append((start, i))
            start = i + 1
    if start < b:
        out.append((start, b))
    return out


def _extra_comma_names(sig, name_idx, end, cfg):
    """int a = 1, b = 2; 里 , 后面的名字。"""
    out = []
    depth = 0
    for i in range(name_idx + 1, end):
        t = sig[i].text
        if t in ("(", "[", "{", "<"):
            depth += 1
        elif t in (")", "]", "}", ">"):
            depth = max(0, depth - 1)
        elif t == "," and depth == 0:
            j = i + 1
            if j < end and sig[j].kind == "ident" and sig[j].text not in cfg.keywords:
                k = j + 1
                while k < end and sig[k].text == "[" and k + 1 < end \
                        and sig[k + 1].text == "]":
                    k += 2
                if k < end and sig[k].text in ("=", ",", ";", ")", ":"):
                    out.append(j)
    return out


def _is_method_paren(sig, i, paren, chain, cfg):
    cl = paren.get(i)
    if cl is None or i == 0:
        return False
    prev = sig[i - 1]
    if prev.kind != "ident" and prev.text not in (">", "]", "?"):
        return False
    if prev.text in cfg.control_keywords or prev.text in (
            "new", "typeof", "sizeof", "nameof", "default", "return"):
        return False
    # 主构造器/record 组件（C# 12 / Java 16）：参数名会变成属性/访问器，
    # 改名会改变公开 API 与序列化结果，直接放弃。
    k = i - 2
    while k >= 0 and sig[k].text not in (";", "{", "}", "]"):
        if sig[k].text in ("class", "interface", "enum", "struct",
                           "record", "delegate"):
            return False
        k -= 1
    nxt = sig[cl + 1].text if cl + 1 < len(sig) else ""
    if nxt not in ("{", ":", "=>", "throws", "where", ";", ""):
        return False
    return _nearest(chain[i]) == "class"


def _decl_ok(name, cfg):
    return (name and name not in cfg.keywords and name != "_"
            and not name.startswith("@"))


def _parse_segment(sig, a, b, cfg):
    got = _parse_type(sig, a, b, cfg)
    if not got:
        return None
    name_idx, type_tokens, end = got
    if end > b:
        return None
    if end < b and not _terminator(sig[end].text):
        return None
    if not _decl_ok(sig[name_idx].text, cfg):
        return None
    return name_idx, type_tokens, end


def collect(sig, cfg, rename_params=False):
    """收集所有局部声明、成员名、类型名与字符串证据。"""
    n = len(sig)
    kind, paren, bracket, brace = _classify_braces(sig, cfg)
    chain, stmt, brace_at = _scope_info(sig, kind)

    decls = []                 # (name, name_idx, scope_start, scope_end)
    member_names = set()
    type_names = set()
    used = {t.text for t in sig if t.kind == "ident"}

    # ---- 文件级证据：成员访问、调用名、标签/命名参数、类型名 ----
    for i, t in enumerate(sig):
        if t.kind != "ident":
            continue
        if t.text in cfg.keywords:
            continue
        prev = sig[i - 1].text if i > 0 else ""
        nxt = sig[i + 1].text if i + 1 < n else ""
        if prev in (".", "?.", "::") or (
                prev == "->" and cfg.name == "csharp"):
            member_names.add(t.text)
        if nxt == "(":
            member_names.add(t.text)
        if nxt == "<":
            depth, j = 0, i + 1
            while j < n:
                if sig[j].text == "<":
                    depth += 1
                elif sig[j].text == ">":
                    depth -= 1
                    if depth == 0:
                        break
                elif sig[j].text in (";", "{", "}"):
                    break
                j += 1
            if j + 1 < n and sig[j + 1].text == "(":
                member_names.add(t.text)
        if prev in ("class", "interface", "enum", "struct", "record",
                    "namespace", "package"):
            member_names.add(t.text)
        if prev in ("new", "extends", "implements", "where", "as", "is",
                    "using", "import", "delegate", "event", "operator",
                    "instanceof", "throws", "typeof", "sizeof", "default"):
            type_names.add(t.text)

    # import/using/package 指令里的全部标识符
    for i, t in enumerate(sig):
        if t.text in ("import", "package") or (
                t.text == "using" and i + 1 < n and sig[i + 1].text != "("):
            j = i + 1
            while j < n and sig[j].text != ";":
                if sig[j].kind == "ident" and sig[j].text not in cfg.keywords:
                    type_names.add(sig[j].text)
                j += 1

    # C# nameof(x) 的结果是标识符原文，改名会改变运行结果
    if cfg.name == "csharp":
        for i, t in enumerate(sig):
            if t.text != "nameof" or i + 1 >= n or sig[i + 1].text != "(":
                continue
            cl = paren.get(i + 1)
            if cl is None:
                continue
            for k in range(i + 2, cl):
                if sig[k].kind == "ident":
                    member_names.add(sig[k].text)

    # ---- 方法/构造器参数 ----
    for i in range(1, n):
        if sig[i].text != "(" or not _is_method_paren(sig, i, paren, chain, cfg):
            continue
        cl = paren[i]
        member_names.add(sig[i - 1].text)
        body = _body_after(sig, cl, brace, n)
        if body:
            for a, b in _split_top(sig, i + 1, cl, ","):
                got = _parse_segment(sig, a, b, cfg)
                if not got:
                    continue
                name_idx, toks, _end = got
                type_names.update(toks)
                if rename_params:
                    decls.append((sig[name_idx].text, name_idx,
                                  name_idx, body[1]))

    # ---- for / foreach / catch / using / try / fixed 头 ----
    for i in range(1, n):
        if sig[i].text != "(":
            continue
        prev = sig[i - 1].text
        if prev not in ("for", "foreach", "catch", "using", "try", "fixed"):
            continue
        cl = paren.get(i)
        if cl is None:
            continue
        body = _body_after(sig, cl, brace, n)
        if not body:
            continue
        if prev == "for":
            segs = _split_top(sig, i + 1, cl, ";")
            seg = segs[0] if segs else (i + 1, cl)
            got = _parse_segment(sig, seg[0], seg[1], cfg)
            if got:
                name_idx, toks, end = got
                type_names.update(toks)
                for ni in [name_idx] + _extra_comma_names(sig, name_idx, end, cfg):
                    decls.append((sig[ni].text, ni, ni, body[1]))
        elif prev == "foreach":
            segs = _split_top(sig, i + 1, cl, "in")
            if segs:
                got = _parse_segment(sig, segs[0][0], segs[0][1], cfg)
                if got:
                    name_idx, toks, _end = got
                    type_names.update(toks)
                    decls.append((sig[name_idx].text, name_idx,
                                  name_idx, body[1]))
        elif prev in ("catch", "using", "fixed"):
            for a, b in _split_top(sig, i + 1, cl, ","):
                got = _parse_segment(sig, a, b, cfg)
                if got:
                    name_idx, toks, _end = got
                    type_names.update(toks)
                    decls.append((sig[name_idx].text, name_idx,
                                  name_idx, body[1]))
        elif prev == "try":
            for sa, sb in _split_top(sig, i + 1, cl, ";"):
                got = _parse_segment(sig, sa, sb, cfg)
                if got:
                    name_idx, toks, _end = got
                    type_names.update(toks)
                    decls.append((sig[name_idx].text, name_idx,
                                  name_idx, body[1]))

    # ---- 类成员 / 局部声明 ----
    for i, t in enumerate(sig):
        if not stmt[i]:
            continue
        scope = _nearest(chain[i])
        if scope not in ("class", "method"):
            continue
        got = _parse_type(sig, i, n, cfg)
        if not got:
            continue
        name_idx, toks, end = got
        if end >= n or not _terminator(sig[end].text):
            continue
        type_names.update(toks)
        if not _decl_ok(sig[name_idx].text, cfg):
            continue
        if scope == "class":
            for ni in [name_idx] + _extra_comma_names(sig, name_idx, end, cfg):
                if _decl_ok(sig[ni].text, cfg):
                    member_names.add(sig[ni].text)
            continue
        open_brace = brace_at[i][-1] if brace_at[i] else -1
        if open_brace >= 0 and open_brace in brace:
            start, stop = open_brace + 1, brace[open_brace]
        else:
            start, stop = i, n - 1
        start = max(start, name_idx)
        for ni in [name_idx] + _extra_comma_names(sig, name_idx, end, cfg):
            if _decl_ok(sig[ni].text, cfg):
                decls.append((sig[ni].text, ni, ni, stop))

    return decls, member_names, type_names, used


def _has_word(text, name):
    return re.search(r"(?<![A-Za-z0-9_$])" + re.escape(name)
                     + r"(?![A-Za-z0-9_$])", text) is not None


def rename_tokens(tokens, sig, cfg, rng, reserved, warnings,
                  rename_params=False):
    """原地修改 sig 中 token 的 text，返回改名出现次数。"""
    from .clike_strings import _fresh_name

    decls, member_names, type_names, used = collect(
        sig, cfg, rename_params=rename_params)
    used |= set(reserved) | member_names | type_names
    counts = {}
    for name, _idx, _a, _b in decls:
        counts[name] = counts.get(name, 0) + 1

    interp_text = "\n".join(
        t.text for t in sig
        if t.kind == "string" and "interpolated" in t.flavor)
    preproc_text = "\n".join(t.text for t in tokens if t.kind == "preproc")
    annotated = {sig[i + 1].text for i, t in enumerate(sig)
                 if t.text == "@" and i + 1 < len(sig)}
    annotated |= {t.text[1:] for t in sig
                  if t.kind == "ident" and t.text.startswith("@")}
    all_occ = {}
    for i, t in enumerate(sig):
        if t.kind == "ident":
            all_occ.setdefault(t.text, []).append(i)

    total = 0
    blocked = set()
    for name, decl_idx, scope_start, scope_end in decls:
        if name in blocked or counts.get(name) != 1:
            continue
        if (name in member_names or name in type_names or name in reserved
                or name in cfg.keywords):
            continue
        if _has_word(interp_text, name) or _has_word(preproc_text, name):
            continue
        occ = all_occ.get(name, [])
        if not occ:
            continue
        if any(k < scope_start or k > scope_end for k in occ):
            continue
        if name in annotated:
            continue
        # 出现形式不安全（成员访问 / 调用 / 命名参数）由 member_names 拦截；
        # 这里再兜底检查一次
        bad = False
        for k in occ:
            prev = sig[k - 1].text if k > 0 else ""
            nxt = sig[k + 1].text if k + 1 < len(sig) else ""
            member = prev in (".", "?.", "::") or (
                prev == "->" and cfg.name == "csharp")
            # 声明位置允许 `for (String item : items)` 的冒号；
            # 其他位置的 `name:`（标签/命名参数/case）一律放弃。
            colon = nxt == ":" and k != decl_idx
            if member or nxt == "(" or colon:
                bad = True
                break
        if bad:
            continue
        new = _fresh_name(rng, used | blocked)
        used.add(new)
        for k in occ:
            sig[k].text = new
        total += len(occ)
        blocked.add(name)
    if total == 0 and decls:
        warnings.append("未找到可安全重命名的局部变量（保守策略）")
    return total
