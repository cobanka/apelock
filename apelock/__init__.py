# -*- coding: utf-8 -*-
"""
ApeLock 猿锁 — Python / Java / C# 源码混淆工具
===============================================
用法（库方式）：

    from apelock import obfuscate_source, Options
    res = obfuscate_source(src_text, "demo.py", Options(strings=True))
    open("demo_locked.py", "w", encoding="utf-8").write(res.output)

    # Java / C#（源码级混淆，保留原文件名）
    res = obfuscate_source(src_text, "Demo.java",
                           Options(lang="java", strings=True, rename=True))

用法（命令行）：

    apelock pack app.py --strings
    apelock pack src/Demo.java --strings --rename
    apelock dir  tools/ -d locked/
"""

from .core import Options, Result, obfuscate_source
from .packer import VERSION
from .project import project, Project
from .renew import renew as renew_license

__version__ = VERSION
__all__ = ["Options", "Result", "obfuscate_source", "project",
           "Project", "renew_license", "__version__"]
