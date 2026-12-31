# -*- coding: utf-8 -*-
"""多语言后端的公共数据结构。"""

from ..dataclasses_compat import dataclass, field


@dataclass
class LangResult:
    """单个 Java / C# 文件的混淆结果。"""

    output: str = ""
    lang: str = ""
    n_strings: int = 0            # 加密的字符串常量数
    n_renamed: int = 0            # 重命名的标识符出现次数
    n_arith: int = 0              # v1.11.24：算术混淆的整数常量数
    n_flatten: int = 0            # P1：if/else 链平坦化的数量
    warnings: list = field(default_factory=list)


@dataclass(frozen=True)
class LangConfig:
    """Java / C# 共用的语言描述。

    helper_source(key, class_name) -> str   生成注入到文件末尾的解码器类
    helper_call(class_name, namespace) -> str  生成调用表达式
    """

    name: str
    extensions: tuple
    keywords: frozenset
    control_keywords: frozenset
    statement_keywords: frozenset
    modifiers: frozenset
    preprocessor: bool
    helper_source: object
    helper_call: object
