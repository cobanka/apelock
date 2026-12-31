# -*- coding: utf-8 -*-
"""Java 源码级混淆的语言配置。"""

from .base import LangConfig

# Java 关键字 + 字面量（不参与重命名）
_KEYWORDS = frozenset("""
abstract assert boolean break byte case catch char class const continue default
do double else enum extends final finally float for goto if implements import
instanceof int interface long native new package private protected public return
short static strictfp super switch synchronized this throw throws transient try
void volatile while var yield record sealed permits non-sealed true false null _
""".split())

# if/for/... 括号里的内容不是参数表，而是控制表达式
_CONTROL = frozenset("if for while switch catch synchronized".split())

# 出现在语句开头时一定不是变量声明（防止 return foo; 被误判）
_STATEMENT = frozenset("""
return throw break continue yield goto case default assert if for while switch
try catch finally else do synchronized new super this package import class
interface enum record typedef
""".split())

# 可出现在局部变量声明前的修饰符
_MODIFIERS = frozenset("""
final public private protected static abstract native synchronized transient
volatile strictfp default
""".split())

_KEY_NAME = "_K"
_METHOD = "d"


def _helper_source(key: bytes, class_name: str) -> str:
    vals = ", ".join(str(b if b < 128 else b - 256) for b in key)
    return (
        "\n\n"
        "// ApeLock: string decoder\n"
        f"final class {class_name} {{\n"
        f"    private static final byte[] {_KEY_NAME} = new byte[]{{{vals}}};\n"
        f"    static String {_METHOD}(String s) {{\n"
        "        byte[] b = java.util.Base64.getDecoder().decode(s);\n"
        "        for (int i = 0; i < b.length; i++) {\n"
        f"            b[i] = (byte) (b[i] ^ {_KEY_NAME}[i % {_KEY_NAME}.length]);\n"
        "        }\n"
        "        return new String(b, java.nio.charset.StandardCharsets.UTF_8);\n"
        "    }\n"
        "}\n"
    )


def _helper_call(class_name: str, namespace: str = "") -> str:
    # Java 单文件只有一个 package；注入的类就在同一 package 内，简单名即可
    return f"{class_name}.{_METHOD}"


JAVA = LangConfig(
    name="java",
    extensions=(".java",),
    keywords=_KEYWORDS,
    control_keywords=_CONTROL,
    statement_keywords=_STATEMENT,
    modifiers=_MODIFIERS,
    preprocessor=False,
    helper_source=_helper_source,
    helper_call=_helper_call,
)
