#!/usr/bin/env python3
"""分层跑回归：默认只跑"快速层"，--all 跑全量。

背景：全量回归里有 20+ 个模块会真正调用 Nuitka / MSVC / Cargo / Cython
等外部工具链，整套跑完超过 15 分钟，本地改完一行代码基本不敢跑全量，
结果就是"改完直接提交，等 CI 才发现"。这里按 `tests/slow_modules.txt`
把重型模块摘出去，留一个 30 秒内能跑完的快速层。

用法：
    python scripts/test_fast.py            # 快速层（跳过 slow_modules.txt）
    python scripts/test_fast.py --smoke    # 冒烟层（只跑 smoke_modules.txt）
    python scripts/test_fast.py --all      # 全量（等同 unittest discover）
    python scripts/test_fast.py -v         # 透传 verbosity
    python scripts/test_fast.py test_v11   # 只跑名字含 test_v11 的模块

退出码：0=全通过，1=有失败/错误，2=快速层一个模块都没跑到（配置写错）。
"""
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join(ROOT, "tests")
SLOW_LIST = os.path.join(TESTS, "slow_modules.txt")
SMOKE_LIST = os.path.join(TESTS, "smoke_modules.txt")


def load_list(path):
    if not os.path.isfile(path):
        return set()
    names = set()
    with open(path, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if ln and not ln.startswith("#"):
                names.add(ln)
    return names


def load_slow():
    return load_list(SLOW_LIST)


def discover():
    """返回 tests/ 下所有 test_*.py 的模块名（不含扩展名）。"""
    out = []
    for fn in sorted(os.listdir(TESTS)):
        if fn.startswith("test_") and fn.endswith(".py"):
            out.append(fn[:-3])
    return out


def main(argv):
    run_all = "--all" in argv
    smoke = "--smoke" in argv
    verbose = "-v" in argv or "--verbose" in argv
    filters = [a for a in argv if not a.startswith("-")]

    slow = load_slow()
    all_mods = discover()
    if smoke:
        wanted = load_list(SMOKE_LIST)
        mods = [m for m in all_mods if m in wanted]
    else:
        mods = list(all_mods)
        if not run_all:
            mods = [m for m in mods if m not in slow]
    if filters:
        mods = [m for m in mods if any(f in m for f in filters)]
    if not mods:
        print("没有匹配的测试模块（检查 tests/*_modules.txt 或过滤词）")
        return 2

    if smoke:
        label = "冒烟层"
    elif run_all:
        label = "全量回归"
    else:
        label = "快速层"
    skipped = len(slow & set(all_mods))
    print("=" * 60)
    print("%s：%d 个模块（%s）"
          % (label, len(mods),
             "含慢测" if run_all or smoke else "已跳过 %d 个慢测" % skipped))
    print("=" * 60)

    cmd = [sys.executable, "-m", "unittest"] + (["-v"] if verbose else [])
    cmd += ["tests." + m for m in mods]
    t0 = time.time()
    r = subprocess.run(cmd, cwd=ROOT)
    dt = time.time() - t0
    print("\n耗时 %.1fs，退出码 %d" % (dt, r.returncode))
    return r.returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
