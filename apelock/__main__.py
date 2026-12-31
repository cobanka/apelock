# -*- coding: utf-8 -*-
"""python -m apelock 入口（同时供 Nuitka/PyInstaller 以脚本方式编译）。"""

import sys

from apelock.cli import main

if __name__ == "__main__":
    sys.exit(main())
