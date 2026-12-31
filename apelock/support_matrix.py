# -*- coding: utf-8 -*-
"""支持矩阵单一真源（v1.11.73，对齐 PyArmor 官方表-1/表-3）。

**不要**再在 README / doctor / 对标文档各写一份版本范围：它们都从本模块
取数。四层分开声明，避免用一个「3.6–3.14」糊住保护强度差异：

* ``source``        --rt py / --rft-only 的纯源码路线；
* ``c_runtime``     --rt c 的签名原生运行时（需目标平台本机构建）；
* ``c_vm``          --vm 的 C 解释器（3.11–3.14，其余 Py-VM 兜底）；
* ``free_threading`` 无 GIL 解释器，未过测前一律不声明支持。

状态词保持兼容既有 ``compat.python_support``：
tested / source_only / buildable / fallback / untested / unsupported。
"""

__all__ = [
    "LAYERS", "STATUS_LABELS", "status_for", "for_version", "as_dict",
    "min_max", "supported_text", "vm_build", "version_tuple", "matrix",
    "XINCHUANG_TARGETS", "XINCHUANG_NOT_PLANNED", "xinchuang_targets",
]

LAYERS = ("source", "c_runtime", "c_vm", "free_threading")

STATUS_LABELS = {
    "tested": "已测试",
    "buildable": "可构建（CI 产物）",
    "source_only": "仅源码级（未进测试矩阵）",
    "fallback": "无此层，回退 Py-VM",
    "untested": "未测试（不声明支持）",
    "unsupported": "不支持",
}

# (major, minor) 区间端点，闭区间。
_RANGES = {
    # v1.11.73 P1：3.15 实验腿转正（ci.yml / runtime-matrix.yml 均已是
    # 必需腿）。源码层与 C 运行时声明到 3.15；C-VM 仍停在 3.14，
    # 3.15 走 Py-VM 兜底——不把没对拍过的字节码说成已支持。
    "source": {"unsupported_max": (3, 5), "source_only_max": (3, 7),
               "tested_min": (3, 8), "tested_max": (3, 15)},
    "c_runtime": {"unsupported_max": (3, 8), "tested_min": (3, 9),
                  "tested_max": (3, 15)},
    "c_vm": {"fallback_max": (3, 10), "tested_min": (3, 11),
             "tested_max": (3, 14)},
    "free_threading": {"untested": True},
}

# 供 doctor 展示的短句（与 PyArmor 表-1 对齐，便于逐行核对）。
_SUMMARY = {
    "source": "源码级 3.6–3.15（3.8–3.15 已测）",
    "c_runtime": "C 运行时 3.9–3.15（CI 实编）",
    "c_vm": "C-VM 3.11–3.14（3.9/3.10/3.15 走 Py-VM 兜底）",
    "free_threading": "free-threading 未测试，不声明支持",
}

# 已知的标准平台名（PyArmor ``os.arch``）；列在这里是为了让 doctor /
# --list-platforms 与文档说同一套词，不代表本仓库已有对应二进制。
STANDARD_PLATFORMS = (
    "windows.x86_64", "windows.x86",
    "linux.x86_64", "linux.x86", "linux.aarch64", "linux.armv7",
    "darwin.x86_64", "darwin.arm64",
    "freebsd.x86_64", "alpine.x86_64", "alpine.aarch64",
    "android.x86_64", "android.x86", "android.aarch64", "android.armv7",
)

# 信创（国产 Linux）验证目标。注意：这里只是**待实测的矩阵定义**，
# 不是支持声明。每个目标必须由对应自托管 runner 跑完
# scripts/xinchuang_compat_check.py 并把报告归档后，才能把 status
# 改成 tested；未跑过一律保持 untested。
XINCHUANG_TARGETS = (
    {"target": "kylin-v10-sp3-x86_64", "vendor": "Kylin",
     "os_version": "V10 SP3", "arch": "x86_64",
     "runner": "xinchuang-kylin-x86_64", "status": "untested"},
    {"target": "kylin-v10-sp3-aarch64", "vendor": "Kylin",
     "os_version": "V10 SP3", "arch": "aarch64",
     "runner": "xinchuang-kylin-aarch64", "status": "untested"},
    {"target": "uos-20-x86_64", "vendor": "UOS",
     "os_version": "20", "arch": "x86_64",
     "runner": "xinchuang-uos-x86_64", "status": "untested"},
    {"target": "uos-20-aarch64", "vendor": "UOS",
     "os_version": "20", "arch": "aarch64",
     "runner": "xinchuang-uos-aarch64", "status": "untested"},
    {"target": "uos-23-x86_64", "vendor": "UOS",
     "os_version": "23", "arch": "x86_64",
     "runner": "xinchuang-uos-x86_64", "status": "untested"},
    {"target": "uos-23-aarch64", "vendor": "UOS",
     "os_version": "23", "arch": "aarch64",
     "runner": "xinchuang-uos-aarch64", "status": "untested"},
)

# 明确不纳入本轮：LoongArch / MIPS / RISC-V 需要独立编译器与
# CPython ABI 产物，不满足"低成本认证"的前提。
XINCHUANG_NOT_PLANNED = ("loongarch64", "mips64el", "riscv64")


def xinchuang_targets():
    """返回信创目标副本；状态词沿用 STATUS_LABELS。"""
    return [dict(t) for t in XINCHUANG_TARGETS]


def version_tuple(version_info=None):
    """与 compat.version_tuple 同语义，但保持本模块零依赖、可先于 compat 导入。"""
    v = __import__("sys").version_info if version_info is None else version_info
    return (int(v[0]), int(v[1]))


def status_for(layer, version_info=None):
    """返回某层在某解释器上的状态词。"""
    if layer not in LAYERS:
        raise KeyError("未知支持层: %s" % layer)
    ver = version_tuple(version_info)
    r = _RANGES[layer]
    if layer == "free_threading":
        return "untested"
    if "unsupported_max" in r and ver <= r["unsupported_max"]:
        return "unsupported"
    if layer == "source" and ver <= r["source_only_max"]:
        return "source_only"
    if layer == "c_vm" and ver <= r["fallback_max"]:
        return "fallback"
    if r["tested_min"] <= ver <= r["tested_max"]:
        return "tested"
    return "untested"


def for_version(version_info=None):
    """四层状态一次取齐。"""
    return {layer: status_for(layer, version_info) for layer in LAYERS}


def min_max():
    """供 compat.python_support 复用的源码层端点。"""
    r = _RANGES["source"]
    return ((3, 6), r["tested_max"], r["tested_min"], r["tested_max"])


def supported_text(layer="source"):
    return _SUMMARY.get(layer, "")


def vm_build(version_info=None):
    return status_for("c_vm", version_info) == "tested"


def matrix(versions=None):
    """Python 版本 × 四层状态矩阵（P2-7，单一真源，与 ``status_for`` 一致）。

    ``versions`` 省略时覆盖 3.6–3.15（与 ``_SUMMARY`` / CI 回归腿一致）；
    显式传入 ``(major, minor)`` 序列时只返回指定版本，用于按需查询。
    """
    if versions is None:
        versions = [(3, minor) for minor in range(6, 16)]
    out = {}
    for ver in versions:
        v = version_tuple(ver)
        out["%d.%d" % v] = for_version(v)
    return out


def as_dict(version_info=None):
    """机器可读矩阵（``doctor --json`` / 测试共用）。"""
    ver = version_tuple(version_info)
    return {
        "version": "%d.%d" % ver,
        "layers": for_version(ver),
        "summary": dict(_SUMMARY),
        "standard_platforms": list(STANDARD_PLATFORMS),
        "xinchuang_targets": xinchuang_targets(),
        "xinchuang_not_planned": list(XINCHUANG_NOT_PLANNED),
        "labels": dict(STATUS_LABELS),
        "matrix": matrix(),
    }
