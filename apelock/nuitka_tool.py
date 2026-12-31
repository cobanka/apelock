# -*- coding: utf-8 -*-
"""Nuitka 外部工具管理（v1.11.61）。

Nuitka 以 **AGPLv3+** 分发。本模块对应「外部构建工具」路线（ApeLock 自
身 MIT）；随包另有内置 vendor 路线用于 ``pack --rt c --format bin``，
其 AGPL 边界见 ``THIRD_PARTY_NOTICES.md``。本模块集中处理三件事：

1. **版本闸门**：只放行 ``>=2.4,<5.0``；``4.2.2`` 为已实测版本。范围外
   默认拒绝（fail-closed），可用 ``APELOCK_NUITKA_ALLOW_UNTESTED=1`` 或
   ``--allow-untested-nuitka`` 显式放行。
2. **构建清单**：在产物旁写 ``<product>.apelock-build.json``，记录 Nuitka
   版本、完整命令、源码/产物哈希、Python/平台信息，便于复现与审计。
3. **许可证提示**：CLI/doctor 使用同一份文案，避免各写各的。

注意：``nuitka.__version__`` 不存在（实测 4.2.2 为 ``?``），版本优先取
``importlib.metadata.version("Nuitka")``，失败再回退
``python -m nuitka --version``。
"""

import datetime
import hashlib
import json
import os
import platform
import re
import subprocess
import sys

# 支持范围（闭开区间）：2.4 <= version < 5.0
MIN_VERSION = (2, 4)
MAX_VERSION = (5, 0)
# 进入回归矩阵、实际构建验证过的版本。
TESTED_VERSIONS = ("4.2.2",)

LICENSE_ID = "AGPL-3.0-or-later"
LICENSE_SUMMARY = (
    "Nuitka 是 AGPLv3+ 外部构建工具；ApeLock 不复制其源码（保持 MIT），"
    "生成的产物受 Nuitka Runtime Library Exception 覆盖。")
MANIFEST_SCHEMA = "apelock.build-manifest/v1"

_VERSION_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")
_TRUTHY = ("1", "true", "yes", "on")


class NuitkaGateError(ValueError):
    """Nuitka 缺失或版本不在支持范围（未显式放行）。"""


def parse_version(text) -> tuple:
    """把 ``4.2.2`` / ``v4.2`` / ``Nuitka 4.2.2`` 解析为 ``(4, 2, 2)``。

    解析失败返回空元组，便于调用方区分「未知版本」与「范围外」。
    """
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


def version_in_range(version) -> bool:
    v = parse_version(version)
    if not v:
        return False
    return _pad3(MIN_VERSION) <= _pad3(v) < _pad3(MAX_VERSION)


def is_tested(version) -> bool:
    v = parse_version(version)
    if not v:
        return False
    return ".".join(str(x) for x in v) in TESTED_VERSIONS


def detect_version(python_exe: str = "") -> tuple:
    """返回 ``(version, source)``；检测不到返回 ``("", "")``。

    先查当前解释器的包元数据（最可靠），再回退子进程
    ``python -m nuitka --version``。``python_exe`` 用于指定构建解释器。
    """
    if not python_exe:
        try:
            import importlib.metadata as md
            return md.version("Nuitka"), "importlib.metadata"
        except Exception:       # noqa: BLE001
            pass
    exe = python_exe or sys.executable
    try:
        r = subprocess.run([exe, "-m", "nuitka", "--version"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, errors="replace", timeout=20)
        text = (r.stdout or "") + "\n" + (r.stderr or "")
        m = _VERSION_RE.search(text)
        if m:
            return m.group(0), "python -m nuitka --version"
    except Exception:           # noqa: BLE001
        pass
    return "", ""


def allow_untested_from_env() -> bool:
    return os.environ.get(
        "APELOCK_NUITKA_ALLOW_UNTESTED", "").strip().lower() in _TRUTHY


def evaluate(version: str, *, allow_untested: bool = False) -> dict:
    """校验版本，返回 ``{"version","status","message","tested"}``。

    ``status`` 为 ``ok`` / ``warn`` / ``blocked``。范围外且未放行时抛
    :class:`NuitkaGateError`（调用方据此 fail-closed）。
    """
    if not version:
        msg = ("未检测到 Nuitka。请先安装：pip install "
               "\"nuitka>=%d.%d,<%d\"" % (
                   MIN_VERSION[0], MIN_VERSION[1], MAX_VERSION[0]))
        if allow_untested:
            return {"version": "", "status": "warn", "tested": False,
                    "message": msg + "（已放行，但构建很可能失败）"}
        raise NuitkaGateError(msg)

    parsed = parse_version(version)
    if not parsed:
        msg = "无法解析 Nuitka 版本: %r" % (version,)
        if allow_untested:
            return {"version": str(version), "status": "warn",
                    "tested": False, "message": msg + "（已放行）"}
        raise NuitkaGateError(msg)

    lo = "%d.%d" % MIN_VERSION
    hi = "%d" % MAX_VERSION[0]
    if not version_in_range(version):
        msg = ("Nuitka %s 不在支持范围 [%s, %s)。ApeLock 只在已测试版本上"
               "验证过；请安装 \"nuitka>=%s,<%s\"，或设置 "
               "APELOCK_NUITKA_ALLOW_UNTESTED=1 强制继续。"
               % (version, lo, hi, lo, hi))
        if allow_untested:
            return {"version": str(version), "status": "warn",
                    "tested": False, "message": msg + "（已放行）"}
        raise NuitkaGateError(msg)

    if is_tested(version):
        return {"version": str(version), "status": "ok", "tested": True,
                "message": "Nuitka %s（已测试）" % version}
    return {"version": str(version), "status": "warn", "tested": False,
            "message": ("Nuitka %s 在支持范围内但未进实测矩阵（已测试: %s）；"
                        "构建可继续，建议先跑回归。"
                        % (version, ", ".join(TESTED_VERSIONS)))}


def builtin_version() -> str:
    """随包内置 Nuitka 的版本；vendor 不完整时返回空串。

    与「外部工具化」路线并存：``pack --rt c --format bin`` 始终走内置
    vendor；native 命令在外部 Nuitka 缺失时用本函数回退。
    """
    try:
        from ._nuitka_builtin import VENDOR_VERSION, check_vendor
    except Exception:                                # noqa: BLE001
        return ""
    ok, _err = check_vendor()
    return VENDOR_VERSION if ok else ""


def gate(version: str = "", *, python_exe: str = "",
         allow_untested: bool = False,
         builtin_fallback: bool = False) -> dict:
    """检测并校验 Nuitka，返回 :func:`evaluate` 的结果（失败抛异常）。

    环境变量 ``APELOCK_NUITKA_ALLOW_UNTESTED=1`` 与显式参数等价，
    便于 CI 在不改命令行的情况下放行。``builtin_fallback=True`` 时，
    未检测到外部 Nuitka 则改用随包 vendor（结果带 ``source`` 字段）。
    """
    source = ""
    if not version:
        version, source = detect_version(python_exe)
        if not version and builtin_fallback:
            version = builtin_version()
            if version:
                source = "builtin vendor"
    allow = bool(allow_untested) or allow_untested_from_env()
    info = evaluate(version, allow_untested=allow)
    if source:
        info = dict(info, source=source)
    return info


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _file_entry(path: str) -> dict:
    p = os.path.abspath(path)
    entry = {"path": p}
    try:
        entry["size"] = os.path.getsize(p)
        entry["sha256"] = _sha256_file(p)
    except OSError:
        entry["size"] = 0
        entry["sha256"] = ""
    return entry


def build_manifest(*, backend: str, version: str, command, source: str,
                   product: str = "", merged_source: str = "",
                   extra=(), apelock_version: str = "",
                   tool: dict = None) -> dict:
    """构造构建清单（纯函数，不落盘；便于单测）。

    ``tool`` 可覆盖默认的 Nuitka 描述，供 Cython 等其它外部工具复用同一
    清单 schema（v1.11.61）。
    """
    tool_info = tool if tool is not None else {
        "name": "Nuitka",
        "version": version,
        "license": LICENSE_ID,
        "license_note": LICENSE_SUMMARY,
        "tested": is_tested(version),
        "supported_range": ">=%d.%d,<%d" % (
            MIN_VERSION[0], MIN_VERSION[1], MAX_VERSION[0]),
    }
    return {
        "schema": MANIFEST_SCHEMA,
        "created_at": datetime.datetime.now(
            datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
        "apelock_version": apelock_version,
        "backend": backend,
        "tool": tool_info,
        "python": {
            "version": platform.python_version(),
            "implementation": platform.python_implementation(),
            "executable": sys.executable,
        },
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
        },
        "command": [str(x) for x in (command or ())],
        "source": _file_entry(source) if source else {},
        "merged_source": _file_entry(merged_source) if merged_source else {},
        "product": _file_entry(product) if product else {},
        "extra": [str(x) for x in (extra or ())],
        "env": {
            "APELOCK_NUITKA_ALLOW_DOWNLOADS": os.environ.get(
                "APELOCK_NUITKA_ALLOW_DOWNLOADS", ""),
            "APELOCK_NUITKA_ALLOW_UNTESTED": os.environ.get(
                "APELOCK_NUITKA_ALLOW_UNTESTED", ""),
        },
    }


def write_manifest(path: str, manifest: dict) -> str:
    """把清单写到 ``path``（UTF-8、LF、稳定排序），返回路径。"""
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    return path


def manifest_path_for(product: str = "", output_dir: str = "") -> str:
    """产物清单路径：优先 ``<product>.apelock-build.json``，否则输出目录。"""
    if product:
        return os.path.abspath(product) + ".apelock-build.json"
    base = os.path.abspath(output_dir or ".")
    return os.path.join(base, "apelock-build.json")


def license_line(version: str = "") -> str:
    """CLI/doctor 统一的许可证提示行。"""
    ver = (" %s" % version) if version else ""
    return "Nuitka%s: %s" % (ver, LICENSE_SUMMARY)
