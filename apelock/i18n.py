# -*- coding: utf-8 -*-
"""构建端 CLI 提示双语（v1.11.4，改进项 6）。

环境变量 APELOCK_LANG=en 时，关键构建/交付提示输出英文（门禁消息
在加载器侧由 --msg-lang 控制，与此独立）。覆盖范围：构建摘要、验证
/清单/许可证提示、冒烟结果、交付检查与资源增量摘要；命令行 help 与
诊断长文仍为中文（诚实边界）。
"""
import os


def lang() -> str:
    v = (os.environ.get("APELOCK_LANG") or "").strip().lower()
    return "en" if v.startswith("en") else "zh"


def t(zh: str, en: str) -> str:
    return en if lang() == "en" else zh
