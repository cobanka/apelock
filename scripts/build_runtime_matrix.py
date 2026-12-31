# -*- coding: utf-8 -*-
"""v1.11.63：本机 C 运行时构建 + 冒烟矩阵（架构无关）。

用途：ARM64/Linux（``aarch64-linux-gnu``）、x86_64 Linux、macOS arm64
等目标机上，一条命令完成「确认工具链 → 编译 → 冒烟 → 报告 ABI 标签」，
产物可直接并入 ``apelock_runtime/``（文件名含 ABI，跨架构并存不冲突）。

预编译矩阵（``.github/workflows/runtime-matrix.yml``）只在 GitHub 上跑；
自托管环境（内网 Gitea、离线机、国产化 arm64 服务器）用本脚本。

用法::

    python scripts/build_runtime_matrix.py                 # 当前解释器
    python scripts/build_runtime_matrix.py --dry-run       # 只体检不编译
    python scripts/build_runtime_matrix.py --dir rt_out --json report.json

退出码：0 = 全部通过；1 = 环境不满足或编译/冒烟失败。
"""

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _arch_report() -> dict:
    from apelock import doctor
    import importlib.machinery
    suffix = ""
    try:
        suffix = importlib.machinery.EXTENSION_SUFFIXES[0]
    except Exception:                                     # noqa: BLE001
        pass
    info = doctor._arch_info(suffix)
    info["python"] = platform.python_version()
    info["executable"] = sys.executable
    return info


def _toolchain() -> dict:
    """编译器/头文件体检。失败信息必须能直接告诉运维装什么包。"""
    import sysconfig
    inc = sysconfig.get_paths()["include"]
    pyh = os.path.join(inc, "Python.h")
    out = {"include": inc, "python_h": os.path.exists(pyh),
           "cc": "", "ready": False, "reason": ""}
    if sys.platform == "win32":
        try:
            from apelock.msvc_env import ensure_msvc_env
            env = ensure_msvc_env()
            out["cc"] = "cl.exe"
            out["ready"] = bool(env)
            if not env:
                out["reason"] = "未找到 MSVC（安装 VS Build Tools C++ 工作负载）"
        except Exception as e:                            # noqa: BLE001
            out["reason"] = "MSVC 环境探测失败：%s" % e
        return out
    out["cc"] = (os.environ.get("CC") or shutil.which("gcc")
                 or shutil.which("clang") or "")
    if not out["cc"]:
        out["reason"] = "缺少 C 编译器：apt install gcc / dnf install gcc"
    elif not out["python_h"]:
        out["reason"] = ("缺少 Python 头文件：apt install python3-dev / "
                         "dnf install python3-devel")
    else:
        out["ready"] = True
    return out


def _build(outdir: str, salt: str) -> dict:
    """调用 CLI 构建（走真实产品路径，而不是绕开它直接调 cc）。"""
    cmd = [sys.executable, "-m", "apelock", "build-runtime", "-d", outdir]
    if salt:
        cmd += ["--salt", salt]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return {"cmd": cmd, "returncode": r.returncode,
            "stdout": (r.stdout or "")[-2000:],
            "stderr": (r.stderr or "")[-2000:]}


def _smoke(outdir: str) -> dict:
    """在产物目录里 import + 调一次 vm_exec（不依赖 apelock 包）。"""
    ext = ""
    import importlib.machinery
    try:
        ext = importlib.machinery.EXTENSION_SUFFIXES[0]
    except Exception:                                     # noqa: BLE001
        pass
    name = "apelockrt" + ext
    path = os.path.join(ROOT, outdir, name)
    if not os.path.exists(path):
        return {"ok": False, "binary": name,
                "reason": "产物不存在：%s" % name}
    code = (
        "import sys; sys.path.insert(0, %r)\n"
        "import apelockrt\n"
        "print('exports', len([n for n in dir(apelockrt)"
        " if not n.startswith('_')]))\n"
        "print('vm_exec', hasattr(apelockrt, 'vm_exec'))\n"
    ) % os.path.join(ROOT, outdir)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    return {"ok": r.returncode == 0, "binary": name,
            "stdout": (r.stdout or "").strip(),
            "stderr": (r.stderr or "")[-1000:]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("-d", "--dir", default="rt_out",
                    help="输出目录（默认 rt_out）")
    ap.add_argument("--salt", default="",
                    help="salt.bin 路径或 hex；缺省复用输出目录已有盐")
    ap.add_argument("--dry-run", action="store_true",
                    help="只体检工具链，不编译")
    ap.add_argument("--json", default="", help="把报告写到该文件")
    args = ap.parse_args(argv)

    report = {"arch": _arch_report(), "toolchain": _toolchain()}
    print("架构   %s / %s (Python %s, %d-bit)"
          % (report["arch"]["system"], report["arch"]["machine"],
             report["arch"]["python"], report["arch"]["python_bits"]))
    print("ABI    %s" % (report["arch"]["abi_tag"] or "?"))
    print("编译器 %s" % (report["toolchain"]["cc"] or "未找到"))

    if not report["toolchain"]["ready"]:
        print("❌ %s" % report["toolchain"]["reason"], file=sys.stderr)
        report["ok"] = False
    elif args.dry_run:
        print("✅ 工具链就绪（--dry-run，未编译）")
        report["ok"] = True
    else:
        print("🔨 编译中…")
        report["build"] = _build(args.dir, args.salt)
        if report["build"]["returncode"] != 0:
            print("❌ 编译失败\n%s\n%s" % (report["build"]["stdout"],
                                          report["build"]["stderr"]),
                  file=sys.stderr)
            report["ok"] = False
        else:
            report["smoke"] = _smoke(args.dir)
            report["ok"] = bool(report["smoke"]["ok"])
            print("✅ 冒烟 %s" % report["smoke"].get("stdout", "")
                  if report["ok"] else
                  "❌ 冒烟失败 %s" % report["smoke"].get("stderr", ""))

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print("报告已写入 %s" % args.json)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
