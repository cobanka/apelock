#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""发布链路彩排（v1.11.2，改进项 10b）。

打 tag 之前把发布链能查的都查一遍，避免"首个 tag 才发现坏"：

  1. workflow 图校验：needs 目标存在；publish job 有 tag 守卫；
     download-artifact 的 pattern 在仓库内有 upload-artifact 生产者
  2. 本地构建：python -m build 产出 wheel + sdist
  3. wheel 内容：包内必须带 runtime_src/apelockrt.c（--rt c 构建端源码）
  4. 干净 venv 安装：pip install wheel → apelock --version / doctor
  5. 安装后实跑：lock L2（rt py）+ smoke，验证入口脚本可用

用法：
    python scripts/release_rehearsal.py            # 全量
    python scripts/release_rehearsal.py --skip-build   # 只做 workflow 校验
    python scripts/release_rehearsal.py --json

退出码：0 全过 / 1 有失败。需要本机有 build/pip；workflow 校验需要 PyYAML
（缺失时该节标记 skip）。
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
WF = os.path.join(ROOT, ".github", "workflows")


class Runner:
    def __init__(self, json_out=False):
        self.rows = []
        self.failed = False
        self.json_out = json_out

    def record(self, name, ok, detail):
        if not ok:
            self.failed = True
        self.rows.append((name, ok, detail))
        if self.json_out:
            print(json.dumps({"name": name, "ok": ok, "detail": detail},
                             ensure_ascii=False))
        else:
            print("%s %-26s %s" % ("✅" if ok else "❌", name, detail))


def _workflow_graph(r: Runner):
    """workflow 依赖图 + 工件生产者/消费者校验。"""
    files = sorted(f for f in os.listdir(WF) if f.endswith((".yml", ".yaml")))
    uploads = set()
    downloads = []            # (workflow, pattern)
    try:
        import yaml
    except ImportError:
        yaml = None
    if yaml is None:
        r.record("workflow 图", True, "跳过（未安装 PyYAML）")
        return
    jobs = {}
    problems = []
    publish_missing_guard = []
    for f in files:
        path = os.path.join(WF, f)
        with open(path, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh) or {}
        wjobs = doc.get("jobs") or {}
        jobs[f] = wjobs
        trig = doc.get("on", doc.get(True))
        tag_only = False
        if isinstance(trig, dict):
            push = trig.get("push")
            if isinstance(push, dict):
                tags = push.get("tags") or []
                branches = push.get("branches") or []
                tag_only = bool(tags) and not branches
        elif isinstance(trig, list):
            tag_only = False
        for jname, job in wjobs.items():
            if not isinstance(job, dict):
                continue
            needs = job.get("needs") or []
            if isinstance(needs, str):
                needs = [needs]
            for need in needs:
                if need not in wjobs:
                    problems.append("%s/%s needs 缺失 job %s"
                                    % (f, jname, need))
            steps = job.get("steps") or []
            for step in steps:
                uses = (step.get("uses") or "")
                with_ = step.get("with") or {}
                if "upload-artifact" in uses:
                    nm = str(with_.get("name") or "")
                    if nm:
                        uploads.add(nm)
                if "download-artifact" in uses:
                    pat = str(with_.get("pattern") or with_.get("name") or "")
                    if pat:
                        downloads.append((f, jname, pat))
                if "pypi-publish" in uses or "action-gh-release" in uses:
                    guard = str(job.get("if") or "")
                    if "refs/tags/" not in guard and not tag_only:
                        publish_missing_guard.append("%s/%s" % (f, jname))
    # 工件 pattern → 生产者匹配（* 通配）
    for wf, jname, pat in downloads:
        if pat != "*" and not any(
                re.fullmatch(pat.replace("*", ".*"), up) for up in uploads):
            # 允许跨 workflow：仓库内任意 upload 名字匹配即可
            problems.append("%s/%s 下载 %r 无匹配的 upload-artifact"
                            % (wf, jname, pat))
    if problems:
        r.record("workflow 图", False, "; ".join(problems[:3]))
    else:
        r.record("workflow 图", True,
                 "%d 个 workflow / %d 个 upload 生产者" %
                 (len(files), len(uploads)))
    if publish_missing_guard:
        r.record("tag 守卫", False,
                 "发布 job 缺 tag 守卫: " + ", ".join(publish_missing_guard))
    else:
        r.record("tag 守卫", True, "发布 job 均带 refs/tags 守卫")


def _build_and_install(r: Runner):
    tmp = tempfile.mkdtemp(prefix="apelock_rel_")
    try:
        dist = os.path.join(tmp, "dist")
        b = subprocess.run([PY, "-m", "build", "--outdir", dist],
                           cwd=ROOT, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=600)
        if b.returncode != 0:
            r.record("本地构建", False, (b.stderr or b.stdout)[-300:])
            return
        whl = [f for f in os.listdir(dist) if f.endswith(".whl")]
        sd = [f for f in os.listdir(dist) if f.endswith(".tar.gz")]
        r.record("本地构建", bool(whl) and bool(sd),
                 "wheel=%s sdist=%s" % (whl[0] if whl else "-",
                                        sd[0] if sd else "-"))
        if not whl:
            return
        wheel = os.path.join(dist, whl[0])
        # wheel 内容检查
        import zipfile
        with zipfile.ZipFile(wheel) as z:
            names = z.namelist()
        need = ["apelock/packer.py", "apelock/runtime_src/apelockrt.c",
                "apelock/licgate.py",
                # v1.11.91：内置 Nuitka 4.4.1 是 README 承诺的核心能力
                # （--rt c 内置编译回退 / easy-pack / buildscript）。此前
                # wheel 实测 156 文件、vendor 命中 0，pip 装完直接失效。
                # 断言入口脚本 + 三份许可证 + SCons 后端，任一缺即发布失败。
                "apelock/_vendor/nuitka-4.4.1/bin/nuitka",
                "apelock/_vendor/nuitka-4.4.1/nuitka/__main__.py",
                "apelock/_vendor/nuitka-4.4.1/nuitka/build/Backend.scons",
                "apelock/_vendor/nuitka-4.4.1/LICENSE.txt",
                "apelock/_vendor/nuitka-4.4.1/LICENSE-RUNTIME.txt",
                "apelock/_vendor/nuitka-4.4.1/NOTICE.txt"]
        missing = [n for n in need if n not in names]
        n_vendor = sum(1 for n in names if n.startswith("apelock/_vendor/"))
        # 源文件数下限：拦住“关键文件在但源码树被部分裁剪”的隐蔽情况
        # （与 _nuitka_builtin._MIN_PY_FILES 同口径，留少量余量）。
        if n_vendor < 1500:
            missing.append("apelock/_vendor/ 仅 %d 文件（应 >= 1500）" % n_vendor)
        r.record("wheel 内容", not missing,
                 "缺 %s" % missing if missing
                 else "%d 个文件（vendor %d）" % (len(names), n_vendor))
        # 干净 venv 安装
        venv = os.path.join(tmp, "venv")
        subprocess.run([PY, "-m", "venv", venv], check=True,
                       capture_output=True, timeout=300)
        vpy = os.path.join(venv, "Scripts" if os.name == "nt" else "bin",
                           "python")
        inst = subprocess.run([vpy, "-m", "pip", "install", "-q", wheel],
                              capture_output=True, text=True,
                              encoding="utf-8", errors="replace",
                              timeout=600)
        if inst.returncode != 0:
            r.record("venv 安装", False, (inst.stderr or "")[-300:])
            return
        r.record("venv 安装", True, "pip install 成功")
        ver = subprocess.run([vpy, "-m", "apelock", "--version"],
                             capture_output=True, text=True,
                             encoding="utf-8", errors="replace")
        r.record("入口可用", ver.returncode == 0,
                 (ver.stdout or ver.stderr).strip()[:80])
        doc = subprocess.run([vpy, "-m", "apelock", "doctor", "--json"],
                             capture_output=True, text=True,
                             encoding="utf-8", errors="replace",
                             timeout=120)
        r.record("doctor", doc.returncode == 0,
                 "python %s" % (json.loads(doc.stdout)["python"]["version"]
                                if doc.returncode == 0 else "失败"))
        # 安装后实跑 lock + smoke
        src = os.path.join(tmp, "app.py")
        with open(src, "w", encoding="utf-8") as f:
            f.write("print(6 * 7)\n")
        out = os.path.join(tmp, "app_locked.py")
        lk = subprocess.run([vpy, "-m", "apelock", "lock", src, "-o", out,
                             "--level", "L2", "--quiet"],
                            capture_output=True, text=True,
                            encoding="utf-8", errors="replace",
                            timeout=300)
        ok = lk.returncode == 0 and os.path.isfile(out)
        if ok:
            sm = subprocess.run([vpy, "-m", "apelock", "smoke", out,
                                 "--expect", "exit", "--exit-code", "0",
                                 "--seconds", "20", "--no-gui"],
                                capture_output=True, text=True,
                                encoding="utf-8", errors="replace",
                                timeout=120)
            ok = sm.returncode == 0
            detail = (sm.stdout or sm.stderr).strip().splitlines()[-1] \
                if (sm.stdout or sm.stderr) else ""
        else:
            detail = (lk.stderr or lk.stdout).strip()[-200:]
        r.record("安装后实跑", ok, detail[:110])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-build", action="store_true",
                    help="只做 workflow/发布链静态校验")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    r = Runner(args.json)
    _workflow_graph(r)
    if not args.skip_build:
        _build_and_install(r)
    if not args.json:
        print("\n结果: %d 项，%s" %
              (len(r.rows), "全部通过" if not r.failed else "有失败"))
    return 1 if r.failed else 0


if __name__ == "__main__":
    sys.exit(main())
