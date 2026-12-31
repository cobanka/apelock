# -*- coding: utf-8 -*-
"""TOML 子集解析/序列化（纯标准库，Python 3.6+ 回退实现）。

供低版本 Python（无 ``tomllib``）读取 ``apelock.toml``，也供 v2 配置
加载/迁移/模板生成使用。相比旧 ``_mini_toml``，补齐了 S2.1 要求的：

  * 整数（含正负号/下划线/0x/0o/0b）、浮点（小数/指数/inf/nan）；
  * 引号外的行尾注释（``target = "windows-x64" # 注释``）；
  * 嵌套表 ``[a.b]`` 与点号键 ``a.b = 1``；
  * 字符串数组（可跨行、可尾随逗号）与内联表 ``{k = v}``；
  * 解析失败抛 ``TomlError``（``ValueError`` 子类），带行号/列号。

不支持（通用 TOML 请升级到 Python 3.11+ 用 ``tomllib``）：
多行字符串 ``\"\"\"...\"\"\"``、数组表 ``[[x]]``、日期时间字面量。
"""

import json
import re


class TomlError(ValueError):
    """TOML 子集解析错误；``lineno``/``col`` 从 1 开始（0 表示未知）。"""

    def __init__(self, message, lineno=0, col=0, filename=""):
        self.lineno = lineno
        self.col = col
        self.filename = filename
        loc = []
        if filename:
            loc.append(str(filename))
        if lineno:
            loc.append("第 %d 行" % lineno)
            if col:
                loc.append("第 %d 列" % col)
        prefix = "（%s）" % "，".join(loc) if loc else ""
        ValueError.__init__(self, "%s%s" % (message, prefix))


_BARE_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_INT_RE = re.compile(r"^[+-]?\d(?:_?\d)*$")
_HEX_RE = re.compile(r"^[+-]?0[xX][0-9a-fA-F](?:_?[0-9a-fA-F])*$")
_OCT_RE = re.compile(r"^[+-]?0[oO][0-7](?:_?[0-7])*$")
_BIN_RE = re.compile(r"^[+-]?0[bB][01](?:_?[01])*$")
_FLOAT_RE = re.compile(
    r"^[+-]?(?:\d(?:_?\d)*)(?:\.(?:\d(?:_?\d)*))?"
    r"(?:[eE][+-]?\d(?:_?\d)*)?$")


def _strip_comment(line):
    """去掉引号外的 ``#`` 注释；引号内原样保留。"""
    out = []
    quote = ""
    escaped = False
    for ch in line:
        if quote:
            out.append(ch)
            if quote == '"':
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    quote = ""
            elif ch == "'":
                quote = ""
            continue
        if ch == "#":
            break
        if ch in ('"', "'"):
            quote = ch
        out.append(ch)
    return "".join(out)


def _split_top_level(text, sep=","):
    """按顶层分隔符切分（忽略括号/引号内部）。"""
    parts = []
    buf = []
    depth = 0
    quote = ""
    escaped = False
    for ch in text:
        if quote:
            buf.append(ch)
            if quote == '"':
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    quote = ""
            elif ch == "'":
                quote = ""
            continue
        if ch in ('"', "'"):
            quote = ch
            buf.append(ch)
            continue
        if ch in "[{(":
            depth += 1
        elif ch in "]})":
            depth -= 1
            if depth < 0:
                raise ValueError("括号不匹配")
        if ch == sep and depth == 0:
            parts.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    if quote:
        raise ValueError("引号未闭合")
    if depth != 0:
        raise ValueError("括号未闭合")
    parts.append("".join(buf))
    return parts


def _partition_eq(text):
    """找到引号外的第一个 ``=``。"""
    quote = ""
    escaped = False
    for i, ch in enumerate(text):
        if quote:
            if quote == '"':
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    quote = ""
            elif ch == "'":
                quote = ""
            continue
        if ch in ('"', "'"):
            quote = ch
        elif ch == "=":
            return text[:i], text[i + 1:]
    return None, None


def _parse_basic_string(text, lineno, filename):
    """解析双引号字符串，返回 (value, consumed_chars)。"""
    if not text.startswith('"'):
        raise TomlError("字符串必须以双引号开头", lineno, filename=filename)
    out = []
    i = 1
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '"':
            return "".join(out), i + 1
        if ch == "\\":
            i += 1
            if i >= n:
                raise TomlError("转义序列不完整", lineno, filename=filename)
            esc = text[i]
            mapping = {"b": "\b", "t": "\t", "n": "\n", "f": "\f",
                       "r": "\r", '"': '"', "\\": "\\"}
            if esc in mapping:
                out.append(mapping[esc])
                i += 1
                continue
            if esc in ("u", "U"):
                width = 4 if esc == "u" else 8
                hexs = text[i + 1:i + 1 + width]
                if len(hexs) != width or not re.match(
                        r"^[0-9a-fA-F]+$", hexs):
                    raise TomlError("非法的 \\%s 转义" % esc, lineno,
                                    filename=filename)
                out.append(chr(int(hexs, 16)))
                i += 1 + width
                continue
            raise TomlError("未知转义序列 \\%s" % esc, lineno,
                            filename=filename)
        out.append(ch)
        i += 1
    raise TomlError("字符串未闭合", lineno, filename=filename)


def _parse_string(text, lineno, filename):
    if text.startswith('"'):
        val, used = _parse_basic_string(text, lineno, filename)
        if text[used:].strip():
            raise TomlError("字符串后有多余字符: %r" % text[used:], lineno,
                            filename=filename)
        return val
    # 单引号字面量：不处理转义
    end = text.find("'", 1)
    if end < 0:
        raise TomlError("字符串未闭合", lineno, filename=filename)
    if text[end + 1:].strip():
        raise TomlError("字符串后有多余字符: %r" % text[end + 1:], lineno,
                        filename=filename)
    return text[1:end]


def _parse_value(text, lineno, filename):
    text = text.strip()
    if not text:
        raise TomlError("缺少值", lineno, filename=filename)
    if text.startswith('"') or text.startswith("'"):
        return _parse_string(text, lineno, filename)
    if text.startswith("["):
        if not text.endswith("]"):
            raise TomlError("数组缺少 ']'", lineno, filename=filename)
        inner = text[1:-1].strip()
        if not inner:
            return []
        try:
            pieces = _split_top_level(inner)
        except ValueError as e:
            raise TomlError("数组格式错误: %s" % e, lineno, filename=filename)
        items = []
        for piece in pieces:
            piece = piece.strip()
            if not piece:
                continue        # 允许尾随逗号
            items.append(_parse_value(piece, lineno, filename))
        return items
    if text.startswith("{"):
        if not text.endswith("}"):
            raise TomlError("内联表缺少 '}'", lineno, filename=filename)
        inner = text[1:-1].strip()
        table = {}
        if not inner:
            return table
        try:
            pieces = _split_top_level(inner)
        except ValueError as e:
            raise TomlError("内联表格式错误: %s" % e, lineno,
                            filename=filename)
        for piece in pieces:
            piece = piece.strip()
            if not piece:
                continue
            kpart, vpart = _partition_eq(piece)
            if kpart is None:
                raise TomlError("内联表条目缺少 '=': %r" % piece, lineno,
                                filename=filename)
            keys = _split_key(kpart.strip(), lineno, filename)
            val = _parse_value(vpart, lineno, filename)
            cur = table
            for k in keys[:-1]:
                nxt = cur.get(k)
                if not isinstance(nxt, dict):
                    nxt = {}
                    cur[k] = nxt
                cur = nxt
            if keys[-1] in cur:
                raise TomlError("内联表重复键: %s" % keys[-1], lineno,
                                filename=filename)
            cur[keys[-1]] = val
        return table
    if text == "true":
        return True
    if text == "false":
        return False
    if _INT_RE.match(text):
        return int(text.replace("_", ""))
    if _HEX_RE.match(text):
        return int(text.replace("_", ""), 16)
    if _OCT_RE.match(text):
        return int(text.replace("_", ""), 8)
    if _BIN_RE.match(text):
        return int(text.replace("_", ""), 2)
    if text in ("inf", "+inf", "nan", "+nan"):
        return float(text)
    if text in ("-inf", "-nan"):
        return float(text)
    if _FLOAT_RE.match(text) and ("." in text or "e" in text or "E" in text):
        return float(text.replace("_", ""))
    raise TomlError("无法解析的值: %r" % text, lineno, filename=filename)


def _split_key(text, lineno, filename):
    if not text:
        raise TomlError("缺少键名", lineno, filename=filename)
    if text.startswith('"') or text.startswith("'"):
        try:
            parts = _split_top_level(text, sep=".")
        except ValueError as e:
            raise TomlError("键名格式错误: %s" % e, lineno, filename=filename)
    else:
        parts = text.split(".")
    keys = []
    for part in parts:
        part = part.strip()
        if not part:
            raise TomlError("键名中有空段: %r" % text, lineno,
                            filename=filename)
        if part.startswith('"') or part.startswith("'"):
            keys.append(_parse_string(part, lineno, filename))
        elif _BARE_KEY_RE.match(part):
            keys.append(part)
        else:
            raise TomlError("非法键名: %r" % part, lineno, filename=filename)
    return keys


def _value_incomplete(text):
    """判断值是否跨行（数组/内联表括号未闭合）。"""
    depth = 0
    quote = ""
    escaped = False
    for ch in text:
        if quote:
            if quote == '"':
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    quote = ""
            elif ch == "'":
                quote = ""
            continue
        if ch in ('"', "'"):
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
    return depth > 0


def loads(text, filename="<string>"):
    """解析 TOML 子集文本为 dict；失败抛 ``TomlError``。"""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    if not isinstance(text, str):
        raise TypeError("loads() 需要 str，得到 %r" % type(text))
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    root = {}
    current = root
    i = 0
    n = len(lines)
    while i < n:
        lineno = i + 1
        stripped = _strip_comment(lines[i]).strip()
        i += 1
        if not stripped:
            continue
        if stripped.startswith("[["):
            raise TomlError("不支持数组表 [[...]]", lineno, filename=filename)
        if stripped.startswith("["):
            if not stripped.endswith("]"):
                raise TomlError("表头缺少 ']'", lineno, filename=filename)
            inner = stripped[1:-1].strip()
            if not inner:
                raise TomlError("表头为空", lineno, filename=filename)
            keys = _split_key(inner, lineno, filename)
            table = root
            for k in keys:
                nxt = table.get(k)
                if nxt is None:
                    nxt = {}
                    table[k] = nxt
                elif not isinstance(nxt, dict):
                    raise TomlError("键 %s 已定义为非表值，不能用作表头" % k,
                                    lineno, filename=filename)
                table = nxt
            current = table
            continue
        kpart, vpart = _partition_eq(stripped)
        if kpart is None:
            raise TomlError("缺少 '=': %r" % stripped, lineno,
                            filename=filename)
        val_text = vpart.strip()
        while _value_incomplete(val_text):
            if i >= n:
                raise TomlError("数组/内联表未闭合", lineno,
                                filename=filename)
            val_text += "\n" + _strip_comment(lines[i])
            i += 1
        keys = _split_key(kpart.strip(), lineno, filename)
        val = _parse_value(val_text, lineno, filename)
        table = current
        for k in keys[:-1]:
            nxt = table.get(k)
            if nxt is None:
                nxt = {}
                table[k] = nxt
            elif not isinstance(nxt, dict):
                raise TomlError("键 %s 已定义为非表值，不能继续展开" % k,
                                lineno, filename=filename)
            table = nxt
        if keys[-1] in table:
            raise TomlError("重复的键: %s" % keys[-1], lineno,
                            filename=filename)
        table[keys[-1]] = val
    return root


def load_file(path):
    with open(path, "r", encoding="utf-8") as f:
        return loads(f.read(), filename=path)


def format_key(key):
    """格式化 TOML 键名（非法裸键自动加引号）。"""
    key = str(key)
    if _BARE_KEY_RE.match(key):
        return key
    return json.dumps(key, ensure_ascii=False)


def format_value(val):
    """格式化 TOML 值（标量/数组/内联表）。"""
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if val != val:
            return "nan"
        if val == float("inf"):
            return "inf"
        if val == float("-inf"):
            return "-inf"
        return repr(val)
    if isinstance(val, str):
        return json.dumps(val, ensure_ascii=False)
    if isinstance(val, (list, tuple)):
        return "[" + ", ".join(format_value(x) for x in val) + "]"
    if isinstance(val, dict):
        if not val:
            return "{}"
        return "{ " + ", ".join(
            "%s = %s" % (format_key(k), format_value(v))
            for k, v in val.items()) + " }"
    if val is None:
        return '""'
    raise TypeError("无法序列化为 TOML: %r" % (val,))


def dumps(obj):
    """把嵌套 dict 序列化为 TOML 文本（顶层标量在前，再递归输出表）。"""
    if not isinstance(obj, dict):
        raise TypeError("dumps() 需要 dict")
    lines = []

    def _emit_table(path, table):
        lines.append("")
        lines.append("[" + ".".join(format_key(p) for p in path) + "]")
        scalars = [(k, v) for k, v in table.items()
                   if not isinstance(v, dict)]
        tables = [(k, v) for k, v in table.items()
                  if isinstance(v, dict)]
        for k, v in scalars:
            lines.append("%s = %s" % (format_key(k), format_value(v)))
        for k, v in tables:
            _emit_table(path + [k], v)

    top_scalars = [(k, v) for k, v in obj.items() if not isinstance(v, dict)]
    top_tables = [(k, v) for k, v in obj.items() if isinstance(v, dict)]
    for k, v in top_scalars:
        lines.append("%s = %s" % (format_key(k), format_value(v)))
    for k, v in top_tables:
        _emit_table([k], v)
    return "\n".join(lines).strip("\n") + "\n"
