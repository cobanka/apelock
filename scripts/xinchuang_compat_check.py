#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""信创目标机兼容性自检（stdlib only，零第三方依赖）。

在麒麟 / 统信目标机的仓库副本里运行：

    python3 scripts/xinchuang_compat_check.py \
        --target kylin-v10-sp3-x86_64 --output report.json

检查项：环境识别、目标匹配、doctor、目标机 build-runtime、
pack --rt c 产物运行、关键单元测试。任一项失败退出码非 0；
报告始终落盘/打印，**未实测前不得把 support_matrix 状态改成 tested**。
"""

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from apelock.support_matrix import (  # noqa: E402
    XINCHUANG_NOT_PLANNED, xinchuang_targets,
)

ARCH_MAP = {
    "x86_64": "x86_64", "amd64": "x86_64", "x64": "x86_64",
    "aarch64": "aarch64", "arm64": "aarch64",
}


def normalize_arch(raw):
    """把 machine() 结果归一到 x86_64 / aarch64；其他返回原小写值。"""
    r = (raw or "").strip().lower()
    return ARCH_MAP.get(r, r)


def detect_os_release():
    """读 /etc/os-release；非 Linux 或无文件时返回最小信息。"""
    info = {"id": "", "version_id": "", "pretty_name": ""}
    for path in ("/etc/os-release", "/usr/lib/os-release"):
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.match(r"^([A-Z_]+)=(.*)$", line.strip())
                if not m:
                    continue
                key = m.group(1).lower()
                if key in info:
                    info[key] = m.group(2).strip().strip('"')
        break
    info["system"] = platform.system()
    info["release"] = platform.release()
    return info


def target_info(name):
    """按 target 名取矩阵定义；不存在返回 None。"""
    if not name:
        return None
    for item in xinchuang_targets():
        if item["target"] == name:
            return item
    return None


def check_target(name, os_info, arch):
    """校验 runner 标签与实际 OS/架构一致，防止错标导致假通过。"""
    t = target_info(name)
    if t is None:
        return {"ok": False, "target": name, "reason": "未知信创目标"}
    blob = ("%s %s %s" % (os_info.get("id", ""),
                          os_info.get("version_id", ""),
                          os_info.get("pretty_name", ""))).lower()
    vendor = t["vendor"].lower()
    vendor_ok = vendor in blob or (vendor == "uos" and "deepin" in blob)
    arch_ok = normalize_arch(arch) == t["arch"]
    warnings = []
    if t["os_version"] and t["os_version"] not in blob:
        warnings.append("OS 版本未在 os-release 中精确匹配（%s）"
                        % t["os_version"])
    reason = ""
    if not vendor_ok:
        reason = "OS 厂商不匹配（期望 %s）" % t["vendor"]
    elif not arch_ok:
        reason = "架构不匹配（期望 %s，实际 %s）" % (t["arch"], arch)
    return {"ok": not reason, "target": name, "reason": reason,
            "vendor_ok": vendor_ok, "arch_ok": arch_ok,
            "warnings": warnings, "definition": t}


def run_cmd(cmd, cwd=None, timeout=900, max_chars=4000):
    """返回 {ok, rc, output}；输出保留尾部 max_chars 字符。"""
    try:
        proc = subprocess.run(
            cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            universal_newlines=True, timeout=timeout)
        return {"ok": proc.returncode == 0, "rc": proc.returncode,
                "output": (proc.stdout or "")[-max_chars:]}
    except subprocess.TimeoutExpired as e:
        tail = e.output or ""
        if isinstance(tail, bytes):
            tail = tail.decode("utf-8", "replace")
        return {"ok": False, "rc": -1,
                "output": tail[-4000:] + "\n[超时]"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "rc": -1, "output": "执行失败: %s" % e}


def _finalize(report):
    """所有提前返回路径都必须带 ok 字段，避免消费方 KeyError。"""
    report["ok"] = not report["errors"]
    return report


def _record(report, name, result, detail=""):
    report["checks"][name] = {
        "ok": bool(result.get("ok")),
        "rc": result.get("rc"),
        "output": result.get("output", ""),
        "detail": detail,
    }
    if not result.get("ok"):
        report["errors"].append(name)


def build_report(args):
    """依次执行检查并返回完整报告（不抛异常）。"""
    report = {
        "tool": "apelock-xinchuang-compat",
        "target": args.target or "",
        "environment": {
            "os": detect_os_release(),
            "arch": normalize_arch(platform.machine()),
            "raw_arch": platform.machine(),
            "python": "%d.%d.%d" % sys.version_info[:3],
            "gil_enabled": getattr(sys, "_is_gil_enabled", lambda: True)(),
        },
        "checks": {}, "errors": [], "warnings": [],
        "not_planned": list(XINCHUANG_NOT_PLANNED),
    }
    if args.target:
        m = check_target(args.target, report["environment"]["os"],
                         report["environment"]["arch"])
        report["checks"]["target_match"] = {
            "ok": m["ok"], "reason": m.get("reason", ""),
            "warnings": m.get("warnings", []), "detail": m.get("definition", {}),
        }
        report["warnings"].extend(m.get("warnings", []))
        if not m["ok"]:
            report["errors"].append("target_match")
            return _finalize(report)
    else:
        report["warnings"].append("未指定 --target：结果仅代表当前环境")

    doctor = run_cmd([sys.executable, "-m", "apelock", "doctor", "--json"],
                     cwd=ROOT, timeout=180, max_chars=200000)
    _record(report, "doctor", doctor)
    if not doctor["ok"]:
        return _finalize(report)
    try:
        report["support_matrix"] = json.loads(doctor["output"])
    except Exception as e:  # noqa: BLE001
        _record(report, "doctor_json",
                {"ok": False, "output": "doctor JSON 解析失败: %s" % e})
        return _finalize(report)

    with tempfile.TemporaryDirectory(prefix="apelock_xc_") as td:
        rt_dir = os.path.join(td, "runtime")
        r = run_cmd([sys.executable, "-m", "apelock", "build-runtime",
                     "-d", rt_dir], cwd=ROOT, timeout=600)
        _record(report, "build_runtime", r)
        if not r["ok"]:
            return _finalize(report)
        demo = os.path.join(td, "demo.py")
        with open(demo, "w", encoding="utf-8") as f:
            f.write("def answer():\n    return 42\n\nprint(answer())\n")
        locked = os.path.join(td, "locked.py")
        r = run_cmd([sys.executable, "-m", "apelock", "pack", demo,
                     "-o", locked, "--rt", "c", "--format", "py",
                     "--use-runtime", rt_dir, "--allow-unsigned-runtime",
                     "--seed", "1"], cwd=ROOT, timeout=600)
        _record(report, "pack_c", r)
        if not r["ok"]:
            return _finalize(report)
        r = run_cmd([sys.executable, locked], cwd=td, timeout=120)
        r["ok"] = r["ok"] and "42" in r.get("output", "")
        _record(report, "run_locked", r)

    r = run_cmd([sys.executable, "-m", "unittest",
                 "tests.test_support_matrix", "tests.test_module_size",
                 "tests.test_cvm_whitelist_consistency",
                 "tests.test_xinchuang_compat_check"],
                cwd=ROOT, timeout=900)
    _record(report, "unittest", r)
    return _finalize(report)


def main(argv=None):
    ap = argparse.ArgumentParser(description="信创目标机兼容性自检")
    ap.add_argument("--target", default="",
                    help="support_matrix 中的信创目标名；CI 必须显式指定")
    ap.add_argument("--output", default="",
                    help="JSON 报告路径；不给则只打印 stdout")
    args = ap.parse_args(argv)
    report = build_report(args)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        out = os.path.abspath(args.output)
        parent = os.path.dirname(out)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent)
        with open(out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print("报告已写入: %s" % out)
    print("信创兼容性: %s；检查 %d 项，失败 %d 项" %
          ("PASS" if report.get("ok") else "FAIL",
           len(report["checks"]), len(report["errors"])))
    if report["errors"]:
        print("失败项: " + ", ".join(report["errors"]))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
