# -*- coding: utf-8 -*-
"""Dotfuscator 保守配置生成（P1）。

仓库原有实现只把 dotfuscator 当作 ``--tool-cmd`` 的外接工具，配置需要用户
自己写。这里补一份**保守骨架**：默认只启用重命名排除，不替用户猜测
反射/框架/序列化规则；不同 Dotfuscator 版本 schema 有差异，生产使用前
必须人工复核并用目标版本验证。它不是混淆强度的承诺。
"""

import os
from xml.sax.saxutils import escape

from .harden_keep import dotfuscator_keep_rules


def default_config(input_path: str) -> str:
    base = os.path.abspath(input_path)
    return base + ".dotfuscator.xml"


def dotfuscator_text(input_path: str, output_path: str) -> str:
    """生成 Dotfuscator XML 骨架，含 ApeLock 注入类排除规则。"""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<!-- ApeLock P1: conservative Dotfuscator skeleton.\n'
        '     Schema varies by Dotfuscator version; review before production.\n'
        '     ApeLock hardening is SOURCE-LEVEL preprocessing, not IL virtualization. -->\n'
        '<DotfuscatorConfiguration version="1">\n'
        '  <Input>\n'
        '    <Assembly name="%s" />\n'
        '  </Input>\n'
        '  <Output directory="%s" />\n'
        '  <Renaming enabled="true">\n'
        '    <Exclude>\n'
        '%s'
        '    </Exclude>\n'
        '  </Renaming>\n'
        '</DotfuscatorConfiguration>\n'
    ) % (escape(os.path.abspath(input_path)),
         escape(os.path.abspath(output_path) if output_path else
                os.path.dirname(os.path.abspath(input_path))),
         dotfuscator_keep_rules())
