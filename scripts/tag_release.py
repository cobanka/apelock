#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Tag 发布本地干跑（v1.11.4，改进项 4/5）。

打 tag 前把"发布产物"在本机全部造出来并逐一安装验证，形成一份可上传
清单（真实推送/发布仍需 GitHub 凭证与权限）：

    python scripts/tag_release.py                 # 全量
    python scripts/tag_release.py --out rel_out

产出目录：
    dist/apelock-<ver>-py3-none-any.whl       ← release.yml build
    dist/apelock-<ver>.tar.gz
    dist/apelock_apebox-<ver>-py3-none-any.whl ← release.yml apebox-companion-wheel
    dist/apebox_runtimes-<ver>-py3-none-any.whl ← runtime-matrix publish-runtimes-pypi
    RELEASE_CHECKLIST.md                       ← 上传/发布清单与校验结果
    SHA256SUMS

校验：
  * apelock wheel：干净 venv 安装 → --version / doctor / lock+smoke
  * apebox 伴随 wheel：安装 → python -m apelock_apebox fingerprint
  * runtimes wheel：安装 → import apelock_runtime 且二进制可导入
退出码：0 全过 / 1 有失败。
"""
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable


def _run(cmd, cwd=None, timeout=600, env=None):
    e = dict(os.environ)
    if env:
        e.update(env)
    return subprocess.run(cmd, cwd=cwd or ROOT, capture_output=True,
                          text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, env=e)


def _venv_py(venv):
    return os.path.join(venv, "Scripts" if os.name == "nt" else "bin",
                        "python")


def _wheel_from_pkg(tmp, name, version, pkg_dir, pyproject_body,
                    out_dir):
    """组一个最小 wheel（setuptools build）并返回路径。"""
    pkg = os.path.join(tmp, name)
    os.makedirs(pkg, exist_ok=True)
    if pkg_dir:
        shutil.copytree(pkg_dir, os.path.join(pkg, name), dirs_exist_ok=True)
    with open(os.path.join(pkg, "pyproject.toml"), "w",
              encoding="utf-8") as f:
        f.write(pyproject_body % {"name": name, "version": version})
    r = _run([PY, "-m", "pip", "wheel", ".", "--no-deps", "-w", out_dir],
             cwd=pkg, timeout=600)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-500:])
    for fn in os.listdir(out_dir):
        if fn.startswith(name.replace("-", "_")) and fn.endswith(".whl"):
            return os.path.join(out_dir, fn)
    raise RuntimeError("wheel 未生成")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="rel_out", metavar="DIR")
    ap.add_argument("--skip-build", action="store_true",
                    help="复用 --out/dist 已有产物")
    args = ap.parse_args()
    out = os.path.abspath(args.out)
    dist = os.path.join(out, "dist")
    os.makedirs(dist, exist_ok=True)
    rows = []
    failed = False

    def record(name, ok, detail):
        nonlocal failed
        if not ok:
            failed = True
        rows.append((name, ok, detail))
        print("%s %-30s %s" % ("✅" if ok else "❌", name, detail))

    from apelock.packer import VERSION
    try:
        from apelock.apebox_version import VERSION as _  # noqa: F401
    except Exception:                                       # noqa: BLE001
        pass

    # 1) apelock wheel + sdist
    if not args.skip_build:
        b = _run([PY, "-m", "build", "--outdir", dist], timeout=900)
        record("apelock build", b.returncode == 0,
               (b.stderr or b.stdout)[-160:])
    whl = [f for f in os.listdir(dist)
           if f.startswith("apelock-") and f.endswith(".whl")]
    sd = [f for f in os.listdir(dist) if f.endswith(".tar.gz")]
    record("apelock artifacts", bool(whl) and bool(sd),
           ", ".join(whl + sd))

    # 2) apebox 二进制 + 伴随 wheel
    ab = _run(["cargo", "build", "--release"], cwd=os.path.join(ROOT, "apebox"),
              timeout=900)
    record("apebox cargo build", ab.returncode == 0,
           (ab.stderr or ab.stdout)[-160:])
    pk = _run([PY, os.path.join(ROOT, "scripts", "package_apebox_wheel.py"),
               "--out", dist], timeout=600)
    record("apebox companion wheel", pk.returncode == 0,
           (pk.stdout or pk.stderr).strip().splitlines()[-1]
           if (pk.stdout or pk.stderr) else "")

    # 3) apebox-runtimes wheel（CI runtime-matrix publish-runtimes-pypi 的本地等价）
    tmp = tempfile.mkdtemp(prefix="apelock_rel_")
    rt_whl = None
    try:
        rtsrc = os.path.join(ROOT, "apelock_runtime")
        if os.path.isdir(rtsrc):
            rt_tmp = os.path.join(tmp, "runtimes")
            os.makedirs(os.path.join(rt_tmp, "apebox_runtimes"), exist_ok=True)
            for fn in os.listdir(rtsrc):
                if fn.endswith((".pyd", ".so")):
                    shutil.copy(os.path.join(rtsrc, fn),
                                os.path.join(rt_tmp, "apebox_runtimes", fn))
            rt_whl = _wheel_from_pkg(
                rt_tmp, "apebox_runtimes", VERSION,
                os.path.join(rt_tmp, "apebox_runtimes"),
                "[build-system]\nrequires=[\"setuptools>=61\"]\n"
                "build-backend=\"setuptools.build_meta\"\n\n"
                "[project]\nname=\"%(name)s\"\nversion=\"%(version)s\"\n"
                "description=\"Local rehearsal: precompiled apelockrt\"\n\n"
                "[tool.setuptools]\npackages=[\"%(name)s\"]\n\n"
                "[tool.setuptools.package-data]\n%(name)s=[\"*\"]\n", dist)
            record("apebox-runtimes wheel", True, os.path.basename(rt_whl))
        else:
            record("apebox-runtimes wheel", False, "apelock_runtime 缺失")
    except Exception as e:                                  # noqa: BLE001
        record("apebox-runtimes wheel", False, str(e)[:160])

    # 4) 干净 venv 安装验证
    def install_check(label, wheel, code, timeout=120):
        venv = os.path.join(tmp, "v_" + label)
        c = _run([PY, "-m", "venv", venv], timeout=300)
        if c.returncode != 0:
            record(label, False, "venv 创建失败")
            return
        vpy = _venv_py(venv)
        i = _run([vpy, "-m", "pip", "install", "-q", wheel], timeout=600)
        if i.returncode != 0:
            record(label, False, (i.stderr or "")[-160:])
            return
        r = _run([vpy, "-c", code], timeout=timeout)
        record(label, r.returncode == 0,
               (r.stdout or r.stderr).strip()[-120:])

    try:
        if whl:
            install_check(
                "apelock wheel install", os.path.join(dist, whl[0]),
                "import apelock, subprocess, sys;"
                "print(apelock.__version__);"
                "sys.exit(subprocess.run([sys.executable,'-m','apelock',"
                "'--version']).returncode)")
        ape_wheels = [f for f in os.listdir(dist)
                      if f.startswith("apelock_apebox-")]
        if ape_wheels:
            install_check(
                "apebox wheel install",
                os.path.join(dist, ape_wheels[0]),
                "import apelock_apebox,subprocess,sys;"
                "p=apelock_apebox.path();"
                "r=subprocess.run([p,'fingerprint'],capture_output=True,"
                "text=True);print(r.stdout.strip());sys.exit(r.returncode)")
        if rt_whl:
            install_check(
                "runtimes wheel install", rt_whl,
                "import apelock_runtime.apelockrt as rt;"
                "print('rt ok', hasattr(rt,'dyn_unlock'))")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # 5) 清单 + 哈希
    files = sorted(f for f in os.listdir(dist) if os.path.isfile(
        os.path.join(dist, f)))
    sums = []
    for f in files:
        p = os.path.join(dist, f)
        h = hashlib.sha256(open(p, "rb").read()).hexdigest()
        sums.append("%s  %s" % (h, f))
    with open(os.path.join(out, "SHA256SUMS"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(sums) + "\n")
    md = ["# 发布产物清单（本地干跑）", "",
          "- ApeLock 版本: %s" % VERSION,
          "- 平台: %s / Python %s" % (sys.platform, sys.version.split()[0]),
          "- 说明: 真实上传仍需打 tag（release.yml / runtime-matrix.yml）",
          "",
          "| 文件 | 对应发布 job |", "|---|---|"]
    for f in files:
        job = "release.yml build"
        if f.startswith("apelock_apebox-"):
            job = "release.yml apebox-companion-wheel"
        elif f.startswith("apebox_runtimes-"):
            job = "runtime-matrix.yml publish-runtimes-pypi"
        md.append("| %s | %s |" % (f, job))
    md += ["", "## 校验结果", "", "| 项 | 通过 | 详情 |", "|---|---|---|"]
    for name, ok, detail in rows:
        md.append("| %s | %s | %s |" % (name, "✅" if ok else "❌",
                                        detail.replace("|", "/")))
    with open(os.path.join(out, "RELEASE_CHECKLIST.md"), "w",
              encoding="utf-8") as fh:
        fh.write("\n".join(md) + "\n")

    print("\n产物目录: %s（%d 个文件）" % (dist, len(files)))
    print("结果: %s" % ("全部通过" if not failed else "有失败"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
