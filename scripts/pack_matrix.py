# -*- coding: utf-8 -*-
"""打包平台矩阵回归（M7，对应需求 §5）。

默认 dry-run：只扫描 + 生成参数 + 断言期望（无 Nuitka/网络依赖，CI 可跑）。
``--compile`` 额外执行 easy-pack 真实编译（耗时，需 Nuitka 环境）。

用法::

    python scripts/pack_matrix.py                  # dry-run 6/6
    python scripts/pack_matrix.py --report m.md    # 另存 markdown 报告
    python scripts/pack_matrix.py --compile        # 真实编译（慢）
"""

import argparse
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from apelock.buildscript import render_bat  # noqa: E402
from apelock.depscan import DependencyScanner  # noqa: E402
from apelock.packmap import build_nuitka_args, project_info  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures", "packmatrix")

# 场景定义：(目录, 入口, 期望 pyqt, 期望第三方库, 期望控制台模式, 说明)
SCENARIOS = [
    ("A_gui", "pyqt_app.py", "pyqt5", set(), "disable",
     "GUI：PyQt5 界面"),
    ("B_data", "data_app.py", None, {"openpyxl"}, "keep",
     "数据处理：Excel"),
    ("C_serial_gui", "serial_gui.py", "pyqt5", {"serial"}, "disable",
     "串口 + GUI"),
    ("C2_serial_cli", "serial_cli.py", None, {"serial"}, "keep",
     "串口（无 GUI 控制台）"),
    ("D_web", "web_app.py", None, {"flask"}, "keep",
     "Web 后端：Flask"),
    ("E_mixed", "mix_app.py", "pyqt5", {"serial", "openpyxl"}, "disable",
     "多库混合"),
]


def run_one(name, entry_name, expect_pyqt, expect_third, expect_console,
            desc):
    project_dir = os.path.join(FIXTURES, name)
    entry = os.path.join(project_dir, entry_name)
    scan = DependencyScanner().scan_file(entry)
    project = project_info(scan)
    args = build_nuitka_args(scan, project)
    errors = []
    if scan["pyqt"] != expect_pyqt:
        errors.append("pyqt=%r 期望 %r" % (scan["pyqt"], expect_pyqt))
    missing = expect_third - set(scan["third_party"])
    if missing:
        errors.append("缺少第三方库: %s" % sorted(missing))
    console_arg = "--windows-console-mode=%s" % expect_console
    if console_arg not in args:
        errors.append("缺少 %s" % console_arg)
    if expect_pyqt and "--plugin-enable=%s" % expect_pyqt not in args:
        errors.append("缺少 pyqt 插件参数")
    for lib in sorted(expect_third):
        if lib == "flask":
            flag = "--include-package=flask"
        else:
            flag = "--include-package=%s" % lib
        if flag not in args:
            errors.append("缺少 %s" % flag)
    # 生成的 bat 必须可解析：errorlevel 守卫 + 入口路径
    bat = render_bat(project, args, stamp="20260101_000000")
    if "if not errorlevel 1" not in bat:
        errors.append("bat 缺少 errorlevel 守卫")
    if entry not in args:
        errors.append("参数缺少入口路径")
    return {
        "name": name, "desc": desc, "entry": entry,
        "pyqt": scan["pyqt"], "third": sorted(scan["third_party"]),
        "console": expect_console, "ok": not errors, "errors": errors,
    }


def render_report(rows):
    lines = ["| 场景 | 入口 | GUI | 第三方库 | 控制台 | 结果 |",
             "|---|---|---|---|---|---|"]
    for r in rows:
        lines.append("| %s | %s | %s | %s | %s | %s |" % (
            r["name"], r["entry"].replace("|", "/"),
            r["pyqt"] or "-", ", ".join(r["third"]) or "-",
            r["console"], "✅" if r["ok"] else "❌ " + "; ".join(r["errors"])))
    return "\n".join(lines)


def compile_one(name, entry_name):
    entry = os.path.join(FIXTURES, name, entry_name)
    cmd = [sys.executable, "-m", "apelock", "easy-pack", entry,
           "--no-smoke", "--json",
           "--outdir", os.path.join(FIXTURES, name, "dist")]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    return r.returncode == 0, (r.stdout or r.stderr or "")[-1500:]


def main(argv=None):
    ap = argparse.ArgumentParser(description="打包平台矩阵回归")
    ap.add_argument("--compile", action="store_true",
                    help="真实编译（慢，需要 Nuitka）")
    ap.add_argument("--report", default="", help="markdown 报告输出路径")
    args = ap.parse_args(argv)

    rows, failed = [], 0
    for name, entry_name, ep, et, ec, desc in SCENARIOS:
        row = run_one(name, entry_name, ep, et, ec, desc)
        if args.compile and row["ok"]:
            ok, tail = compile_one(name, entry_name)
            row["ok"] = ok
            if not ok:
                row["errors"].append("编译失败: %s" % tail.replace("\n", " "))
        rows.append(row)
        failed += 0 if row["ok"] else 1
        print("%-16s %s  %s" % (name, "PASS" if row["ok"] else "FAIL",
                                "" if row["ok"] else "; ".join(row["errors"])))

    report = render_report(rows)
    print()
    print(report)
    print()
    print("矩阵结果: %d/%d 通过%s" % (len(rows) - failed, len(rows),
                                    "（含真实编译）" if args.compile else
                                    "（dry-run）"))
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            f.write("# 打包平台矩阵回归报告\n\n")
            f.write(report + "\n")
            f.write("\n模式: %s\n" % ("compile" if args.compile else
                                     "dry-run"))
        print("报告已写入: %s" % args.report)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
