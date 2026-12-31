# -*- coding: utf-8 -*-
"""C# 源码级混淆的语言配置。"""

from .base import LangConfig

_KEYWORDS = frozenset("""
abstract as base bool break byte case catch char checked class const continue
decimal default delegate do double else enum event explicit extern false finally
fixed float for foreach goto if implicit in int interface internal is lock long
namespace new null object operator out override params private protected public
readonly ref return sbyte sealed short sizeof stackalloc static string struct
switch this throw true try typeof uint ulong unchecked unsafe ushort using
virtual void volatile while add and alias ascending async await by descending
dynamic equals from get global group init into join let managed nameof nint not
notnull on or orderby partial record remove required scoped select set unmanaged
value var when where with yield
""".split())

_CONTROL = frozenset("if for while switch catch using lock foreach fixed".split())

_STATEMENT = frozenset("""
return throw break continue yield goto case default assert if for while switch
try catch finally else do synchronized new this base namespace using lock fixed
foreach class interface enum struct record delegate event operator implicit
explicit
""".split())

_MODIFIERS = frozenset("""
final using scoped ref readonly unsafe fixed const public private protected
internal static abstract virtual override sealed extern partial async
out in params
""".split())

_KEY_NAME = "_K"
_METHOD = "d"


def _helper_source(key: bytes, class_name: str) -> str:
    vals = ", ".join(str(b) for b in key)
    return (
        "\n\n"
        "// ApeLock: string decoder\n"
        f"internal static class {class_name}\n{{\n"
        f"    private static readonly byte[] {_KEY_NAME} = new byte[] {{ {vals} }};\n"
        f"    internal static string {_METHOD}(string s)\n"
        "    {\n"
        "        byte[] b = System.Convert.FromBase64String(s);\n"
        "        for (int i = 0; i < b.Length; i++)\n"
        "        {\n"
        f"            b[i] = (byte)(b[i] ^ {_KEY_NAME}[i % {_KEY_NAME}.Length]);\n"
        "        }\n"
        "        return System.Text.Encoding.UTF8.GetString(b);\n"
        "    }\n"
        "}\n"
    )


def _helper_call(class_name: str, namespace: str = "") -> str:
    # global:: 前缀避免 using 别名/同名命名空间干扰
    full = f"{namespace}.{class_name}" if namespace else class_name
    return f"global::{full}.{_METHOD}"


CSHARP = LangConfig(
    name="csharp",
    extensions=(".cs",),
    keywords=_KEYWORDS,
    control_keywords=_CONTROL,
    statement_keywords=_STATEMENT,
    modifiers=_MODIFIERS,
    preprocessor=True,
    helper_source=_helper_source,
    helper_call=_helper_call,
)
