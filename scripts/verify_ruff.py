#!/usr/bin/env python3
"""对指定文件（默认整个 apelock/ 包）跑 ruff，并把结果汇总成人类可读输出。

替代原先仓库根目录的 verify_ruff.py：那份脚本写死了 `H:\\work\\...`
绝对路径和 6 个文件名，换机器/换目录即失效。

用法：
    python scripts/verify_ruff.py                # 默认检查 apelock/
    python scripts/verify_ruff.py apelock tests  # 指定目录或文件
    python scripts/verify_ruff.py --fix          # 透传 --fix 给 ruff

退出码：0=全通过，1=有告警/错误（或 ruff 未安装）。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main(argv):
    fix = "--fix" in argv
    targets = [a for a in argv if not a.startswith("--")] or ["apelock"]
    cmd = [sys.executable, "-m", "ruff", "check"] + targets
    if fix:
        cmd.append("--fix")

    print("=" * 60)
    print("RUFF CHECK  " + " ".join(targets))
    print("=" * 60)
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    if out:
        print(out)
    if err:
        print("STDERR: " + err)
    if r.returncode == 0:
        print("\n通过：无 ruff 问题")
        return 0
    if "No module named ruff" in err:
        print("\nruff 未安装：python -m pip install ruff")
    else:
        print("\n失败（returncode=%d）：请修复上述问题" % r.returncode)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
