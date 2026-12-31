# -*- coding: utf-8 -*-
"""内置编译后端的 MSVC 环境自动配置。

Nuitka 在 Windows 上依赖 MSVC 的 INCLUDE/LIB/LIBPATH。常规做法是先跑
``vcvars64.bat`` 再编译；但受限环境（沙箱/服务账号）里 ``reg.exe`` 被拦，
vcvarsall 拼不出 Windows SDK 路径，导致 cl.exe 报 C1083 缺 io.h。
这里提供三级兜底：

1. 直接沿用调用方已有的 INCLUDE/LIB/LIBPATH（CI 已配好时零改动）；
2. 跑 vcvars64.bat 抓取环境；
3. vcvars 失败/被拦时，按已知路径模式 glob 出 MSVC + Windows SDK，
   手工拼出等价环境（与本机 MSVC 安装实测一致）。

所有探测都是只读，不修改进程环境；返回 env 副本供子进程使用。
"""

import glob
import os
import re

from .compat import run_proc

__all__ = ["ensure_msvc_env", "msvc_status", "SDK_HINT"]

_SDK_HINT = (
    "安装 VS Build Tools（勾选 C++ 工作负载）与 Windows SDK；"
    "或设置 APELOCK_VCVARS=<vcvars64.bat 完整路径>。"
)
SDK_HINT = _SDK_HINT

_SDK_ROOT = r"C:\Program Files (x86)\Windows Kits\10"


def _max_version(paths):
    """取路径列表中按版本号排序最大的一个（SDK 版本号形如 10.0.26100.0）。"""
    def key(p):
        m = re.search(r"(\d+\.\d+\.\d+\.\d+)", p)
        return tuple(int(x) for x in m.group(1).split(".")) if m else (0,)

    return max(paths, key=key) if paths else ""


def _from_vcvars(vcvars):
    """通过 ``vcvars64.bat && set`` 抓取环境变量；失败返回空 dict。"""
    if not vcvars or os.name != "nt":
        return {}
    try:
        r = run_proc(["cmd", "/q", "/c", '"%s" && set' % vcvars], timeout=90)
    except Exception:                                   # noqa: BLE001
        return {}
    if r.returncode != 0:
        return {}
    out = {}
    for line in (r.stdout or "").splitlines():
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        if k.upper() in ("INCLUDE", "LIB", "LIBPATH", "PATH"):
            out[k.upper()] = v
        # v1.11.70：vcvars64.bat 会设 WindowsSDKVersion（带尾部反斜杠）。
        # 此前丢掉它，Nuitka 的 Scons 后端在 _detectWindowsSDK() 里读
        # os.environ["WindowsSDKVersion"] 读不到 → 只打一条 WARNING 后
        # 当作没有 SDK 继续，然后卡在 C 编译阶段不退出。
        elif k.upper() == "WINDOWSSDKVERSION":
            out["WindowsSDKVersion"] = v
    return out if out.get("INCLUDE") and out.get("LIB") else {}


def _manual_msvc(vcvars=""):
    """不依赖 reg.exe 的 MSVC/SDK 路径猜测。返回 env 片段或空 dict。"""
    if os.name != "nt":
        return {}
    vc_roots = []
    # 最可靠：从已找到的 vcvars64.bat 反推（可在任意盘，如 E:\Dev）
    if vcvars:
        p = os.path.abspath(vcvars)
        for _ in range(6):                  # .../VC/Auxiliary/Build/vcvars64.bat
            p = os.path.dirname(p)
            if os.path.basename(p).lower() == "msvc" and os.path.isdir(
                    os.path.join(p, "include")):
                vc_roots.append(p)
                break
    for key in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(key, "")
        if base:
            vc_roots += glob.glob(os.path.join(
                base, "Microsoft Visual Studio", "*", "*",
                "VC", "Tools", "MSVC", "*"))
    # 扫描各盘根目录的 Dev/VSBuildTools（常见自建安装布局）
    for drive in "CDEFG":
        vc_roots += glob.glob("%s:\\Dev\\VSBuildTools\\VC\\Tools\\MSVC\\*" % drive)
    if os.environ.get("APELOCK_MSVC_ROOT", ""):
        vc_roots.append(os.environ["APELOCK_MSVC_ROOT"])
    vc = _max_version([p for p in vc_roots if os.path.isdir(p)])
    sdk = os.environ.get("APELOCK_SDK_ROOT", _SDK_ROOT)
    sdk_inc = _max_version(glob.glob(os.path.join(sdk, "Include", "*")))
    sdk_lib = _max_version(glob.glob(os.path.join(sdk, "Lib", "*")))
    if not vc or not sdk_inc or not sdk_lib:
        return {}
    inc = [os.path.join(vc, "include")]
    inc += [os.path.join(sdk_inc, x) for x in ("ucrt", "shared", "um", "winrt")]
    lib = [os.path.join(vc, "lib", "x64")]
    lib += [os.path.join(sdk_lib, x, "x64") for x in ("ucrt", "um")]
    binext = [os.path.join(vc, "bin", "Hostx64", "x64"),
              os.path.join(vc, "bin", "HostX64", "x64"),
              os.path.join(sdk, "bin", os.path.basename(sdk_lib), "x64")]
    return {
        "INCLUDE": os.pathsep.join(p for p in inc if os.path.isdir(p)),
        "LIB": os.pathsep.join(p for p in lib if os.path.isdir(p)),
        "LIBPATH": os.pathsep.join(p for p in lib if os.path.isdir(p)),
        "_APELOCK_EXTRA_PATH": os.pathsep.join(
            p for p in binext if os.path.isdir(p)),
        "DISTUTILS_USE_SDK": "1",
        "MSSdk": "1",
        # v1.11.70：Nuitka-Scons 的 _detectWindowsSDK() 读这个变量；
        # 不传就会在 C 编译阶段报 "Windows SDK must be installed in
        # Visual Studio" 然后挂住。值取手工探测到的 SDK 版本号目录名。
        "WindowsSDKVersion": os.path.basename(sdk_inc) + "\\",
    }


def msvc_status():
    """只读状态：``(ready, source, detail)``。

    source 取值：``env``（调用方已配）、``vcvars``、``manual``、``missing``。
    """
    env = os.environ
    if env.get("INCLUDE") and env.get("LIB"):
        return True, "env", "继承已有 INCLUDE/LIB"
    if os.name != "nt":
        # 非 Windows 由 gcc/clang 承担，此处只报告不适用
        return True, "env", "非 Windows（使用 cc/gcc/clang）"
    try:
        from .launcher import _find_msvc_vcvars
        vcvars = _find_msvc_vcvars()
    except Exception:                                   # noqa: BLE001
        vcvars = ""
    got = _from_vcvars(vcvars)
    if got:
        return True, "vcvars", vcvars
    manual = _manual_msvc(vcvars)
    if manual:
        return True, "manual", "手工探测 MSVC/SDK"
    return False, "missing", _SDK_HINT


def ensure_msvc_env(base_env=None, *, skip_check=False):
    """返回带 MSVC 工具链环境变量的 env 副本。

    ``skip_check=True``（或 ``APELOCK_NUITKA_SKIP_MSVC_CHECK=1``）时原样返回，
    供 CI/高级用户在自己配好的环境里绕开探测。
    缺少编译器时抛 RuntimeError，避免让用户等到 Nuitka 报错才知道。
    """
    env = dict(base_env if base_env is not None else os.environ)
    skip = (skip_check or os.environ.get(
        "APELOCK_NUITKA_SKIP_MSVC_CHECK", "").strip() in
        ("1", "true", "yes", "on"))
    if skip or os.name != "nt":
        env.pop("_APELOCK_EXTRA_PATH", None)
        return env
    if env.get("INCLUDE") and env.get("LIB"):
        return env
    try:
        from .launcher import _find_msvc_vcvars
        vcvars = _find_msvc_vcvars()
    except Exception:                                   # noqa: BLE001
        vcvars = ""
    got = _from_vcvars(vcvars)
    if not got:
        got = _manual_msvc(vcvars)
    if not got:
        raise RuntimeError("未找到 MSVC 工具链：" + _SDK_HINT)
    for k, v in got.items():
        if k == "_APELOCK_EXTRA_PATH":
            continue
        env[k] = v
    extra = got.get("_APELOCK_EXTRA_PATH", "")
    if extra:
        env["PATH"] = extra + os.pathsep + env.get("PATH", "")
    return env
