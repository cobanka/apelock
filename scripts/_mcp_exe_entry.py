# -*- coding: utf-8 -*-
"""Nuitka onefile 入口：把 ApeLock MCP Server 编译成独立 exe。"""
import sys

from apelock.mcp_server import main

if __name__ == "__main__":
    sys.exit(main())
