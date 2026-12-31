# -*- coding: utf-8 -*-
"""Java / C# 保守控制流平坦化（P1，源码级）。

把方法体里一条 ``if / else if / else`` 链改写成状态机 + switch 分派：

    int v = 0;
    while (v >= 0) {
        switch (v) {
            case 0: if (...) { v = 1; } else { v = 2; } break;
            case 1: ...; v = 3; break;
            case 2: ...; v = 3; break;
            case 3: ...; v = -1; break;
            default: v = -1;
        }
    }

刻意保守（宁可跳过，不产出编译不过的代码）：
- 只处理最内层一个合格块，每次调用最多平坦化一条链；
- 链和块内不得出现 return/break/continue/throw/switch/try/循环/lambda 等
  非局部控制流；分支体不得嵌套花括号，不得声明新变量（避免 switch 跨
  case 的确定性赋值问题）；
- 条件里的布尔表达式原样保留——平坦化的是**基本块调度**，不是谓词加密。

这不是 IL/DEX 级虚拟化，仍是源码级预处理，不是 BCE/VME。
"""

_FORBIDDEN = {
    "return", "break", "continue", "throw", "switch", "try", "catch",
    "finally", "while", "for", "do", "->", "=>", "yield", "goto",
    "synchronized", "volatile", "case", "default", "assert", "super",
}

_WORD = None


def _is_word(tok):
    return tok.kind in ("ident", "number") or tok.text in _FORBIDDEN


def _render(sig, a, b):
    """把 token 片段渲染成可编译源码（补回词间空白）。"""
    out = []
    prev = None
    for t in sig[a:b]:
        if prev is not None and _is_word(prev) and _is_word(t):
            out.append(" ")
        out.append(t.text)
        prev = t
    return "".join(out)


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


def _has_declaration(sig, a, b):
    """识别 `Type name =` / `Type name;` 形态（保守拒绝局部变量声明）。"""
    for i in range(a, b - 1):
        if i + 2 >= b:
            break
        if (sig[i].kind == "ident" and sig[i + 1].kind == "ident"
                and sig[i + 2].text in ("=", ";")):
            return True
    return False


def _bad_flow(sig, a, b, *, allow_return=False):
    """非局部控制流：块头/条件/尾部只要出现就放弃平坦化。

    尾部允许 ``return``：它落在最后一个 case 里，语义与原顺序一致，
    且 Java/C# 都允许 case 中 return（后面没有不可达语句）。
    """
    bad = _FORBIDDEN - {"return"} if allow_return else _FORBIDDEN
    return any(t.text in bad for t in sig[a:b])


def _bad_branch(sig, a, b):
    """分支体还额外拒绝局部变量声明（switch 跨 case 确定性赋值）。"""
    return _bad_flow(sig, a, b) or _has_declaration(sig, a, b)


def _branch(sig, i, limit, braces, end_limit=None):
    """解析 if/else 的分支体，返回 (body_start, body_end, next_index)。"""
    if i >= limit:
        return None
    if sig[i].text == "{":
        if i not in braces:
            return None
        close = braces[i]
        if close >= limit:
            return None
        return (i + 1, close, close + 1)
    m = i
    while m < limit and sig[m].text != ";":
        if sig[m].text in ("{", "}"):
            return None
        m += 1
    if m >= limit:
        return None
    return (i, m, m + 1)


def _if_chain(sig, i, limit, parens, braces):
    """解析从 i 开始的 if/else 链；返回 (branches, end) 或 None。"""
    branches = []
    cur = i
    while cur < limit:
        if sig[cur].text == "if":
            j = cur + 1
            if j >= limit or sig[j].text != "(" or j not in parens:
                return None
            cond = (j + 1, parens[j])
            if _bad_flow(sig, cond[0], cond[1]):
                return None
            br = _branch(sig, parens[j] + 1, limit, braces)
            if br is None:
                return None
            body, nxt = (br[0], br[1]), br[2]
            if _bad_branch(sig, body[0], body[1]):
                return None
            branches.append((cond, body))
            cur = nxt
            if cur < limit and sig[cur].text == "else":
                cur += 1
                continue
            return branches, cur
        # 走到这里说明是 else 后的分支（无 if 条件）
        br = _branch(sig, cur, limit, braces)
        if br is None:
            return None
        body, nxt = (br[0], br[1]), br[2]
        if _bad_branch(sig, body[0], body[1]):
            return None
        branches.append((None, body))
        return branches, nxt
    return None


def flatten_source(tokens, sig, cfg, rng, used, warnings):
    """就地改写 token，返回平坦化的链数（0/1）。"""
    parens = _pairs(sig, "(", ")")
    braces = _pairs(sig, "{", "}")
    # 内层块优先：平坦化外层会吞掉内层，先处理最内层更安全
    candidates = sorted((o, c) for o, c in braces.items() if o < c)
    for o, c in candidates:
        i = o + 1
        # 只考虑块顶层的 if（跳过嵌套块）
        while i < c:
            if sig[i].text == "{" and i in braces:
                i = braces[i] + 1
                continue
            if sig[i].text != "if":
                i += 1
                continue
            parsed = _if_chain(sig, i, c, parens, braces)
            if parsed is None:
                break
            branches, end = parsed
            if (len(branches) < 2 or end > c
                    or _bad_flow(sig, o + 1, i, allow_return=True)):
                break
            tail = (end, c)
            if _bad_flow(sig, tail[0], tail[1], allow_return=True):
                break
            # 生成状态机
            name = "_apel_s"
            n = 0
            while name in used:
                n += 1
                name = "_apel_s%d" % n
            used.add(name)
            nb = len(branches)
            final = nb + 1
            ind = "    "
            parts = ["\n%sint %s = 0;\n%swhile (%s >= 0) {\n%s  switch (%s) {\n"
                     % (ind, name, ind, name, ind, name)]
            # case 0: 谓词分派
            parts.append("%s    case 0:\n" % ind)
            for k, (cond, _body) in enumerate(branches):
                if cond is None:
                    break
                kw = "if" if k == 0 else "else if"
                parts.append("%s      %s (%s) { %s = %d; }\n"
                             % (ind, kw, _render(sig, cond[0], cond[1]),
                                name, k + 1))
            parts.append("%s      else { %s = %d; }\n" % (ind, name, nb))
            parts.append("%s      break;\n" % ind)
            for k, (_cond, body) in enumerate(branches):
                parts.append("%s    case %d:\n%s      %s\n%s      %s = %d;\n"
                             "%s      break;\n"
                             % (ind, k + 1, ind, _render(sig, body[0], body[1]),
                                ind, name, final, ind))
            if any(t.text == "return" for t in sig[tail[0]:tail[1]]):
                # return 后面再写状态赋值会触发 Java 的 unreachable statement
                parts.append("%s    case %d:\n%s      %s\n"
                             % (ind, final, ind, _render(sig, tail[0], tail[1])))
            else:
                parts.append("%s    case %d:\n%s      %s\n%s      %s = -1;\n"
                             "%s      break;\n"
                             % (ind, final, ind, _render(sig, tail[0], tail[1]),
                                ind, name, ind))
            # C# 要求 default 分支也不能落穿（CS8070），统一补 break
            parts.append("%s    default: %s = -1; break;\n%s  }\n%s}\n"
                         % (ind, name, ind, ind))
            # Java 的到达性分析不认「v 初值 0 ⇒ while 必进」：若分支里
            # return，循环后仍被要求有返回语句。补一条不可达 throw 同时
            # 满足有返回值/无返回值两种签名（Java/C# 都允许）。
            exc = ("java.lang.IllegalStateException" if cfg.name == "java"
                   else "System.InvalidOperationException")
            parts.append("%sthrow new %s(\"apelock: flatten fell through\");\n"
                         % (ind, exc))
            text = "".join(parts)
            sig[i].text = text
            for k in range(i + 1, c):
                sig[k].text = ""
            warnings.append("控制流平坦化：%d 个分支 → %d 状态（源码级，非字节码虚拟化）"
                            % (nb, final))
            return 1
    return 0
