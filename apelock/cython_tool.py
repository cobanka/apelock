# -*- coding: utf-8 -*-
"""Cython 模块级原生编译（v1.11.61）。

许可证：Cython 是 **Apache-2.0**，与 ApeLock 的 MIT 兼容；这里只作为
``native --module`` 的第二种引擎（默认仍是 Nuitka 外部调用）。

诚实边界：Cython 是「Python 子集 + 可选静态类型」的编译器，不是完整的
Python→机器码编译器。动态特性（``exec``、运行期改类、复杂元类）可能编译
失败或行为不同；模块级产物仍需入口加载器做门禁。
"""

import glob
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile

__all__ = ["available", "version", "build_modules", "evaluate", "gate"]

_EXT_GLOBS = ("*.pyd", "*.so", "*.dylib")

# v1.11.61：与 Nuitka 闸门同思路，Cython 也做版本闸门 + 构建清单。
MIN_VERSION = (0, 29)
MAX_VERSION = (4, 0)
TESTED_VERSIONS = ("0.29.28",)
LICENSE_ID = "Apache-2.0"
LICENSE_NOTE = ("Cython 是 Apache-2.0 外部构建工具，与 ApeLock 的 MIT 兼容；"
                "产物是模块级扩展，不是整程序机器码。")
_TRUTHY = ("1", "true", "yes", "on")
_VERSION_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")


class CythonGateError(ValueError):
    """Cython 缺失或版本不在支持范围（未显式放行）。"""


def parse_version(text) -> tuple:
    if text is None:
        return ()
    m = _VERSION_RE.search(str(text))
    if not m:
        return ()
    parts = [int(m.group(1)), int(m.group(2))]
    if m.group(3) is not None:
        parts.append(int(m.group(3)))
    return tuple(parts)


def _pad3(version) -> tuple:
    v = tuple(int(x) for x in version)
    return v + (0,) * (3 - len(v))


def version_in_range(value) -> bool:
    v = parse_version(value)
    if not v:
        return False
    return _pad3(MIN_VERSION) <= _pad3(v) < _pad3(MAX_VERSION)


def is_tested(value) -> bool:
    v = parse_version(value)
    if not v:
        return False
    return ".".join(str(x) for x in v) in TESTED_VERSIONS


def allow_untested_from_env() -> bool:
    return os.environ.get(
        "APELOCK_CYTHON_ALLOW_UNTESTED", "").strip().lower() in _TRUTHY


def evaluate(value: str, *, allow_untested: bool = False) -> dict:
    """校验 Cython 版本，返回 ``{"version","status","message","tested"}``。"""
    if not value:
        msg = ("未检测到 Cython。请先安装：pip install "
               "\"cython>=%d.%d,<%d\"" % (
                   MIN_VERSION[0], MIN_VERSION[1], MAX_VERSION[0]))
        if allow_untested:
            return {"version": "", "status": "warn", "tested": False,
                    "message": msg + "（已放行，但构建很可能失败）"}
        raise CythonGateError(msg)
    if not parse_version(value):
        msg = "无法解析 Cython 版本: %r" % (value,)
        if allow_untested:
            return {"version": str(value), "status": "warn",
                    "tested": False, "message": msg + "（已放行）"}
        raise CythonGateError(msg)
    if not version_in_range(value):
        msg = ("Cython %s 不在支持范围 [%d.%d, %d.0)。请安装 "
               "\"cython>=%d.%d,<%d\"，或设置 "
               "APELOCK_CYTHON_ALLOW_UNTESTED=1 强制继续。"
               % (value, MIN_VERSION[0], MIN_VERSION[1], MAX_VERSION[0],
                  MIN_VERSION[0], MIN_VERSION[1], MAX_VERSION[0]))
        if allow_untested:
            return {"version": str(value), "status": "warn",
                    "tested": False, "message": msg + "（已放行）"}
        raise CythonGateError(msg)
    if is_tested(value):
        return {"version": str(value), "status": "ok", "tested": True,
                "message": "Cython %s（已测试）" % value}
    return {"version": str(value), "status": "warn", "tested": False,
            "message": ("Cython %s 在支持范围内但未进实测矩阵（已测试: %s）"
                        % (value, ", ".join(TESTED_VERSIONS)))}


def gate(value: str = "", *, allow_untested: bool = False) -> dict:
    return evaluate(
        value or version(),
        allow_untested=bool(allow_untested) or allow_untested_from_env())


def available() -> bool:
    try:
        import Cython  # noqa: F401
        return True
    except Exception:       # noqa: BLE001
        return False


def version() -> str:
    try:
        import Cython
        return getattr(Cython, "__version__", "installed")
    except Exception:       # noqa: BLE001
        return ""


def _setup_py(stem: str, directives: dict) -> str:
    return (
        "from setuptools import setup, Extension\n"
        "from Cython.Build import cythonize\n"
        "setup(\n"
        "    name='apelock_cy_build',\n"
        "    ext_modules=cythonize(\n"
        "        [Extension(%r, [%r])],\n"
        "        language_level=3,\n"
        "        compiler_directives=%r,\n"
        "        quiet=True,\n"
        "    ),\n"
        ")\n" % (stem, stem + ".py", directives))


def _find_ext(directory: str, stem: str) -> str:
    candidates = []
    for pattern in _EXT_GLOBS:
        candidates += glob.glob(os.path.join(directory, stem + "." + pattern))
        candidates += glob.glob(os.path.join(
            directory, "build", "lib*", stem + "." + pattern))
    if not candidates:
        return ""
    candidates.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    return candidates[0]


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _smoke_import(final_dir: str, stem: str, timeout: int = 60) -> str:
    """导入冒烟：扩展模块能否按文件 stem 直接 import。"""
    code = ("import sys; sys.path.insert(0, %r)\n"
            "import importlib as _il\n"
            "_il.import_module(%r)\n"
            "print('ok')\n" % (final_dir, stem))
    try:
        r = subprocess.run([sys.executable, "-c", code], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True,
                           errors="replace", timeout=timeout)
    except Exception as e:                  # noqa: BLE001
        return str(e)
    if r.returncode == 0 and "ok" in (r.stdout or ""):
        return ""
    tail = ((r.stderr or "") or (r.stdout or "")).strip()[-1500:]
    return tail or "动态导入冒烟失败（无输出）"


def build_modules(jobs, *, directives=None, timeout=900,
                  smoke: bool = True, allow_untested: bool = False) -> list:
    """把 ``jobs = [(py_file, final_dir), ...]`` 编译为 Cython 扩展模块。

    返回 ``[{"src","dir","path","file","sha256","engine","cython",
    "smoke","manifest"}]``；失败抛 ``RuntimeError``。不修改默认打包路线。

    v1.11.61：编译前过版本闸门；编译后做导入冒烟并写
    ``<module>.apelock-build.json``（清单写入失败只记录，不拖垮构建）。
    """
    if not available():
        raise RuntimeError("未安装 Cython：pip install cython")
    gate_info = gate(allow_untested=allow_untested)
    directives = dict(directives or {})
    results = []
    for py_file, final_dir in jobs:
        py_file = os.path.abspath(py_file)
        if not os.path.isfile(py_file):
            raise RuntimeError("源文件不存在: %s" % py_file)
        if os.path.basename(py_file) == "__init__.py":
            raise ValueError("cython --module 不能编译 __init__.py")
        stem = os.path.splitext(os.path.basename(py_file))[0]
        final_dir = os.path.abspath(final_dir)
        os.makedirs(final_dir, exist_ok=True)
        tmp = tempfile.mkdtemp(prefix="apelock_cy_")
        try:
            shutil.copy(py_file, os.path.join(tmp, stem + ".py"))
            with open(os.path.join(tmp, "setup.py"), "w",
                      encoding="utf-8", newline="\n") as f:
                f.write(_setup_py(stem, directives))
            r = subprocess.run(
                [sys.executable, "setup.py", "build_ext", "--inplace"],
                cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                universal_newlines=True, errors="replace", timeout=timeout)
            if r.returncode != 0:
                tail = ((r.stderr or "") or (r.stdout or "")).strip()[-3000:]
                raise RuntimeError(
                    "Cython 编译失败（%s，退出码 %d）：\n%s"
                    % (py_file, r.returncode, tail))
            built = _find_ext(tmp, stem)
            if not built:
                raise RuntimeError("Cython 未产出 %s 的扩展模块" % py_file)
            fname = os.path.basename(built)
            dest = os.path.join(final_dir, fname)
            shutil.copy2(built, dest)
            digest = _sha256_file(dest)
            with open(dest + ".sha256", "w", encoding="ascii",
                      newline="\n") as f:
                f.write(digest + "\n")
            note = _smoke_import(final_dir, stem) if smoke else ""
            entry = {
                "src": py_file, "dir": final_dir, "path": dest,
                "file": fname, "sha256": dest + ".sha256",
                "engine": "cython", "cython": version(),
                "smoke": note, "gate": gate_info,
            }
            try:
                from . import nuitka_tool
                from .packer import VERSION as _APELOCK_VERSION
                tool = {
                    "name": "Cython",
                    "version": version(),
                    "license": LICENSE_ID,
                    "license_note": LICENSE_NOTE,
                    "tested": is_tested(version()),
                    "supported_range": ">=%d.%d,<%d" % (
                        MIN_VERSION[0], MIN_VERSION[1], MAX_VERSION[0]),
                }
                manifest = nuitka_tool.build_manifest(
                    backend="cython-module",
                    version=version(),
                    command=[sys.executable, "setup.py", "build_ext",
                             "--inplace"],
                    source=py_file,
                    product=dest,
                    apelock_version=_APELOCK_VERSION,
                    tool=tool)
                entry["manifest"] = nuitka_tool.write_manifest(
                    nuitka_tool.manifest_path_for(dest), manifest)
            except Exception as e:          # noqa: BLE001
                entry["manifest_error"] = str(e)
            results.append(entry)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return results
