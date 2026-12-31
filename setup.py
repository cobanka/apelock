#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""公开客户端分发的构建期过滤（v1.11.92）。

在线证书签发/验证服务、Web 管理端、Service Host 等服务端代码保留在
内部/私有服务端仓库，不随公开 wheel/sdist 分发。此处只过滤构建产物，
不改动源码树；MANIFEST.in 同步排除 sdist 中的服务端文件。
"""
from setuptools import setup
from setuptools.command.build_py import build_py as _build_py

# 相对仓库根目录的模块路径（/ 分隔）
SERVER_MODULES = frozenset((
    "apelock/licserver.py",
    "apelock/mcp_server.py",
    "apelock/mcp_buildnode_tools.py",
    "apelock/mcp_host_tools.py",
    "apelock/webui.py",
    "apelock/webui_i18n.py",
    "apelock/license_center.py",
    "apelock/rpc_client.py",
    "apelock/status_adapter.py",
    "apelock/cli_pkg/_service_cmd.py",
    "apelock/cli_pkg/_desktop_cmd.py",
))


class build_py(_build_py):
    def find_package_modules(self, package, package_dir):
        modules = super().find_package_modules(package, package_dir)
        prefix = package.replace(".", "/") + "/"
        return [(p, m, f) for (p, m, f) in modules
                if (prefix + f) not in SERVER_MODULES]


setup(cmdclass={"build_py": build_py})
