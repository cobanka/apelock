# -*- coding: utf-8 -*-
"""trace → HTML 报告（兼容入口）。

实现已迁到 ``apelock.tracehtml``；安装后可直接用：

    apelock trace-html apelock.trace.log -o report.html

本脚本保留旧用法：

    python scripts/trace_html.py apelock.trace.log -o report.html
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apelock.tracehtml import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
