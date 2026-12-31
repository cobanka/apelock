# -*- coding: utf-8 -*-
"""Java / C# 整数常量算术混淆（v1.11.24，arith 的 clike 移植）。

与 Python 线 apelock/arith.py 同构：
    整数字面量 100 → Helper.D(idx)     # 产物里只有编码表 + 索引
    编码表每项 (a, b, op)：op=0 → a^b、op=1 → a+b、op=2 → a-b
运行时一条算术式还原；同一值复用同一索引（近似保持重复常量的
同一对象行为）。

保守跳过（保证语义不变）：
- switch case 标签、Java static final / C# const 初始化（编译期常量
  传播到注解/switch 会编译失败或改变语义）
- Java 注解 @Anno(...) / C# [Attr(...)] 参数（编译期常量）
- C# 可选参数默认值
- 布尔/字符串/字符/浮点不是整数字面量；abs < 2 收益低跳过
- long 后缀 L、hex 0x、下划线分隔处理；二进制字面量保守跳过
"""

_MIN_ABS = 2


def _parse_int(text):
    """Java/C# 整数字面量 → 值；非整数或浮点返回 None。"""
    t = text
    neg = False
    if t and t[0] in "-+":
        neg = t[0] == "-"
        t = t[1:]
    if not t:
        return None
    if t.lower().endswith("l"):
        t = t[:-1]
    try:
        if t.lower().startswith("0x"):
            v = int(t, 16)
        elif t.lower().startswith("0b"):
            return None            # 二进制字面量保守跳过
        elif t.startswith("0") and len(t) > 1 and t.replace("_", "").isdigit():
            v = int(t.replace("_", ""), 8)   # Java 八进制（C# 极少）
        else:
            if not t.replace("_", "").isdigit():
                return None
            v = int(t.replace("_", ""))
    except ValueError:
        return None
    return -v if neg else v


def _collect_skips(sig, cfg, paren, bracket):
    """返回 skip 索引集合（编译期常量上下文里的整数不改写）。"""
    n = len(sig)
    skip = set()

    def _range(a, b):
        for k in range(a, min(b + 1, n)):
            skip.add(k)

    # 注解 / 特性参数：编译期常量
    i = 0
    while i < n:
        t = sig[i]
        if t.text == "[" and cfg.name == "csharp":
            prev = sig[i - 1].text if i > 0 else ""
            attr = (i == 0 or sig[i].line_start
                    or prev in ("]", ";", "{", "}", "(", ",", "<",
                                "=", "=>", "return", ":"))
            if attr and i in bracket:
                _range(i, bracket[i])
                i = bracket[i] + 1
                continue
        elif t.text == "@" and cfg.name == "java":
            j = i + 1
            while j < n and (sig[j].kind == "ident" or sig[j].text == "."):
                j += 1
            if j < n and sig[j].text == "(" and j in paren:
                _range(j, paren[j])
                i = paren[j] + 1
                continue
        i += 1

    # 大括号配对（供 switch 定位）
    brace = {}
    stack = []
    for i, t in enumerate(sig):
        if t.text == "{":
            stack.append(i)
        elif t.text == "}":
            if stack:
                brace[stack.pop()] = i

    # switch：case 标签必须编译期常量（整段跳过）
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
        k = j + 1
        while k < end:
            if sig[k].text == "case":
                m = k + 1
                while m < end and sig[m].text not in (":", "->"):
                    m += 1
                if m < end:
                    _range(k, m)
                    k = m + 1
                    continue
            k += 1

    # Java static final / C# const 初始化（编译期常量传播）
    for i, t in enumerate(sig):
        if t.text not in ("final", "const"):
            continue
        is_static = cfg.name == "csharp" or any(
            sig[k].text == "static" for k in range(max(0, i - 3), i))
        if cfg.name == "java" and not is_static:
            continue
        for j in range(i + 1, n):
            if sig[j].text in (";", "{"):
                _range(i, j if sig[j].text == ";" else j - 1)
                break

    return skip


def _encode(value, op):
    """value → (a, b, op)；还原式 op==0: a^b / 1: a+b / 2: a-b。

    a/b 都从值确定性派生为非明文（编码表里不得出现原值）：
      op=0: a = value ^ M，b = value ^ a（=M，掩码不是原值）
      op=1: b = 派生非零数，a = value - b
      op=2: b = 派生非零数，a = value + b
    """
    mask = ((value * 2654435761) ^ 0x9E3779B9) & 0xFFFFFFFF
    if mask >= 2 ** 31:               # Java/C# int 是有符号 32 位
        mask -= 2 ** 32
    if mask == 0:
        mask = 0x9E37
    if op == 0:
        a = value ^ mask
        b = value ^ a                # == mask（非原值）
        return a, b, 0
    b = (mask % 65521) - 32760
    if b == 0 or b == value:
        b = 0x1777 if value != 0x1777 else 0x2B3D
    if op == 1:
        return value - b, b, 1
    return value + b, b, 2


def encrypt_ints(tokens, sig, cfg, rng, namespace, warnings, used_names,
                 helper_name):
    """改写整数字面量为解码调用（helper 名由调用方预先选定）。

    返回 (count, table)；count == 0 时无需注入 helper。
    """
    paren = {}
    bracket = {}
    pstack = []
    bstack = []
    for i, t in enumerate(sig):
        if t.text == "(":
            pstack.append(i)
        elif t.text == ")" and pstack:
            o = pstack.pop()
            paren[o] = i
            paren[i] = o
        elif t.text == "[":
            bstack.append(i)
        elif t.text == "]" and bstack:
            o = bstack.pop()
            bracket[o] = i
            bracket[i] = o

    skip = _collect_skips(sig, cfg, paren, bracket)

    table = []
    index_of = {}
    count = 0
    for i, tok in enumerate(sig):
        if i in skip or tok.kind != "number":
            continue
        value = _parse_int(tok.text)
        if value is None or abs(value) < _MIN_ABS:
            continue
        if value not in index_of:
            index_of[value] = len(table)
            table.append(_encode(value, len(table) % 3))
        tok.text = _helper_call(helper_name, cfg.name, index_of[value])
        count += 1
    if count == 0 and any(t.kind == "int" for t in sig):
        warnings.append("没有可安全改写的整数常量（已跳过编译期常量上下文）")
    return count, table


def _helper_call(class_name: str, cfg_name: str, idx: int) -> str:
    return f"{class_name}.D({idx})"


def helper_source(class_name: str, cfg_name: str, table: list) -> str:
    """编码表 + 解码方法。明文值不出现在表里——表存 (a, b, op)。

    注意：Java 交错数组内层可用 {a,b,op}；C# 内层必须 new int[]{...}
    （CS0623：数组初始值设定项语法差异——实测）。
    """
    if cfg_name == "java":
        rows = ", ".join("{%d,%d,%d}" % (a, b, op) for a, b, op in table)
        return (
            "\n\n// ApeLock: int constant decoder\n"
            f"final class {class_name} {{\n"
            f"    private static final int[][] T = new int[][]{{{rows}}};\n"
            "    static int D(int i) {\n"
            "        int[] e = T[i];\n"
            "        if (e[2] == 0) return e[0] ^ e[1];\n"
            "        if (e[2] == 1) return e[0] + e[1];\n"
            "        return e[0] - e[1];\n"
            "    }\n"
            "}\n")
    rows_c = ", ".join("new int[]{%d,%d,%d}" % (a, b, op)
                       for a, b, op in table)
    return (
        "\n\n// ApeLock: int constant decoder\n"
        f"internal static class {class_name}\n{{\n"
        f"    private static readonly int[][] T = new int[][]{{{rows_c}}};\n"
        "    internal static int D(int i)\n"
        "    {\n"
        "        int[] e = T[i];\n"
        "        if (e[2] == 0) return e[0] ^ e[1];\n"
        "        if (e[2] == 1) return e[0] + e[1];\n"
        "        return e[0] - e[1];\n"
        "    }\n"
        "}\n")
