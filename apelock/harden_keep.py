# -*- coding: utf-8 -*-
"""ApeLock 注入类 keep 规则的单一真源（P1）。

Java: 字符串解码器 / 整数解码器 / 状态机辅助类都以 ``_apel`` 开头；
      许可证门禁类为 ``ApeLicGate``。
C#:   同名规则按 ConfuserEx / Dotfuscator 的 XML 语法表达。

三个编译后工具（ProGuard/R8、ConfuserEx、Dotfuscator）从这里取规则，
避免新增注入类时只改一处、另外两处漏掉导致运行时解码失败。
"""

from xml.sax.saxutils import escape

# 注入类命名约定——新增注入类请同时更新这里
JAVA_INJECTED = ("*._apel*", "ApeLicGate", "ApeLicGate$*")
CSHARP_INJECTED = ("_apel*", "ApeLicGate")


def proguard_keep_lines():
    """ProGuard / R8 规则文本行。"""
    return ["-keep class %s { *; }" % name for name in JAVA_INJECTED]


def confuserex_keep_rules():
    """ConfuserEx .crproj 的 rule 片段。"""
    return (
        '  <rule pattern="namespace:regex(^.*\\\\._apel.*$)" '
        'inherit="none">\n'
        '    <protection id="rename" skip="true" />\n'
        '  </rule>\n'
        '  <rule pattern="type:ApeLicGate" inherit="none">\n'
        '    <protection id="rename" skip="true" />\n'
        '    <protection id="constants" skip="true" />\n'
        '  </rule>\n'
    )


def dotfuscator_keep_rules():
    """Dotfuscator 重命名排除规则（版本差异见模块 docstring）。"""
    return "\n".join(
        '      <Type name="%s" />' % escape(name)
        for name in CSHARP_INJECTED) + "\n"
