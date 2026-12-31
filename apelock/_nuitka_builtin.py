# -*- coding: utf-8 -*-
"""内置 Nuitka 编译后端适配层。

设计原则：
1. **子进程调用**：以 ``python <vendor>/bin/nuitka`` 启动，不 import 混链、
   不与系统已安装的 nuitka 串味（同时满足 AGPL 隔离边界）。
2. **后端中立**：对外只暴露 ``vendor_root()`` / ``check_vendor()`` /
   ``nuitka_prefix()``，调用方不依赖 "nuitka" 这个具体实现名；
   将来与 Nuitka 分叉换编译器时，只替换本模块即可。
3. **不修改 vendor 源码**：完整许可证见 ``apelock/_vendor/nuitka-4.4.1/``。
"""

import os
import sys

VENDOR_VERSION = "4.4.1"

_REQUIRED = (
    "bin/nuitka",
    "nuitka/__main__.py",
    "nuitka/MainControl.py",
    "nuitka/options/Options.py",
    # P2-1：SCons 编译后端是真正产出 EXE 的部分。此前 .gitignore 的
    # `build/` 规则就误伤过这个目录（1107 文件），自检必须覆盖，
    # 否则 vendor 缺后端仍能通过 check_vendor，编译时才失败。
    "nuitka/build/Backend.scons",
    "nuitka/build/SconsInterface.py",
    "nuitka/build/inline_copy/lib/scons-2.3.2/SCons/__init__.py",
    "LICENSE.txt",
    "LICENSE-RUNTIME.txt",
    "NOTICE.txt",
)

# P2-1：require 之外的整体完整性兜底——vendor 至少应有的 .py 文件数。
# 精简 sdist 实测 1247 个 .py；取 800 作为"目录被部分删除"的警戒线，
# 既不会因为小版本文件增减误报，也能拦住 build/ 整目录缺失。
_MIN_PY_FILES = 800

__all__ = ["VENDOR_VERSION", "vendor_root", "nuitka_entry",
           "check_vendor", "nuitka_prefix", "version"]


def vendor_root() -> str:
    """内置编译器源码根目录（随包分发，相对本模块定位）。"""
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "_vendor", "nuitka-" + VENDOR_VERSION)


def nuitka_entry() -> str:
    """编译器入口脚本路径。"""
    return os.path.join(vendor_root(), "bin", "nuitka")


def check_vendor():
    """完整性自检。返回 ``(ok, error_message)``。

    P2-1：除关键文件存在性外，还校验 Python 源文件总数下限，防止
    ``nuitka/build/`` 等整目录丢失时自检仍通过（缺失到编译期才暴露）。
    """
    root = vendor_root()
    missing = [rel for rel in _REQUIRED
               if not os.path.isfile(os.path.join(root, *rel.split("/")))]
    if missing:
        return False, ("内置 Nuitka %s 不完整，缺失: %s"
                       % (VENDOR_VERSION, ", ".join(missing)))
    n_py = 0
    for _base, _dirs, files in os.walk(os.path.join(root, "nuitka")):
        n_py += sum(1 for f in files if f.endswith(".py"))
    if n_py < _MIN_PY_FILES:
        return False, ("内置 Nuitka %s 源码不完整（仅 %d 个 .py，"
                       "应 >= %d）；若手工清理过 vendor 目录请恢复"
                       % (VENDOR_VERSION, n_py, _MIN_PY_FILES))
    return True, ""


def nuitka_prefix():
    """返回子进程命令前缀（如 ``[python, .../bin/nuitka]``）。

    不在此处注入 PYTHONPATH：``bin/nuitka`` 自身会把 vendor 根目录
    ``sys.path.insert(0, ...)``，且调用方可能需要 PYTHONPATH 携带用户
    源码目录（见 ``native.build_native``）。
    """
    ok, err = check_vendor()
    if not ok:
        raise RuntimeError(err)
    return [sys.executable, nuitka_entry()]


def version() -> str:
    """探测内置编译器版本；不可用返回空串（不抛异常）。"""
    from .compat import run_proc

    ok, _ = check_vendor()
    if not ok:
        return ""
    try:
        r = run_proc(nuitka_prefix() + ["--version"], timeout=60)
    except Exception:                                   # noqa: BLE001
        return ""
    if r.returncode != 0:
        return ""
    for line in (r.stdout or "").splitlines():
        line = line.strip()
        if line.startswith(VENDOR_VERSION):
            return line.split()[0]
    return ""
