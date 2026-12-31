#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""交付全流程一键回归（v1.11.1，改进项 2）。

把验证记录 docs/VALIDATION_OEC_2026-10.md 的手工矩阵脚本化，用真实
产物跑一遍：

    1  doctor           环境自检
    2  fingerprint      机器指纹
    3  genkeys          临时密钥对
    4  ops issue        v3 许可证
    5  lock --level L4  锁定（含 --msg-lang en）
    6  正向运行          APELOCK_NO_MAIN=1 → rc 0
    7  冒烟启动          apelock smoke --expect exit
    8  缺证门禁          rc 3
    9  伪造签名门禁      rc 3
    10 篡改载荷门禁      rc 4
    11 资源打包/校验     assets pack + verify
    12 资源增量合并      assets delta + apply-delta + verify

用法：
    python scripts/validate_delivery.py                 # 全矩阵（约 15-30s）
    python scripts/validate_delivery.py --native        # 追加 Nuitka 原生构建
    python scripts/validate_delivery.py --sample FILE   # 换真实源码验证
    python scripts/validate_delivery.py --json          # CI 机器可读

退出码：0 全过 / 1 有失败。需要本机已 `pip install -e .`（或从仓库根运行）。
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable

SAMPLE = '''\
import sys


def compute(n):
    try:
        return 100 // n
    except ZeroDivisionError:
        return -1


def main(argv):
    vals = [int(x) for x in argv[1:]] or [2, 0, 5]
    print(sum(compute(v) for v in vals))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
'''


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
            print("%s %-22s %s" % ("✅" if ok else "❌", name, detail))

    def cli(self, *args, cwd=None, env=None):
        e = dict(os.environ)
        e["PYTHONPATH"] = ROOT + (os.pathsep + e["PYTHONPATH"]
                                  if e.get("PYTHONPATH") else "")
        if env:
            e.update(env)
        return subprocess.run([PY, "-m", "apelock"] + list(args),
                              capture_output=True, text=True,
                              encoding="utf-8", errors="replace",
                              cwd=cwd or ROOT, env=e)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", default="",
                    help="替换内置样例源码（.py）")
    ap.add_argument("--native", action="store_true",
                    help="追加 Nuitka 原生构建（耗时数分钟）")
    ap.add_argument("--json", action="store_true", help="JSON 行输出")
    ap.add_argument("--keep", action="store_true", help="保留工作目录")
    args = ap.parse_args()
    r = Runner(args.json)

    td = tempfile.mkdtemp(prefix="apelock_deliver_")
    try:
        app = os.path.join(td, "app.py")
        if args.sample:
            shutil.copy(args.sample, app)
        else:
            with open(app, "w", encoding="utf-8") as f:
                f.write(SAMPLE)
        wd = os.path.join(td, "out")
        os.makedirs(wd)

        # 1 doctor
        p = r.cli("doctor", "--no-tools", "--json")
        ok = p.returncode == 0
        try:
            info = json.loads(p.stdout)
            detail = "Python %s / C 运行时 %s" % (
                info["python"]["version"],
                "OK" if info.get("c_runtime", {}).get("installed") else "n/a")
        except Exception:                                   # noqa: BLE001
            detail = "doctor 输出非 JSON"
        r.record("doctor", ok, detail)

        # 2 fingerprint
        p = r.cli("fingerprint")
        fp = (p.stdout or "").strip().splitlines()[-1].strip() if p.stdout else ""
        r.record("fingerprint", p.returncode == 0 and len(fp) >= 16, fp[:32])

        # 3 genkeys
        keys = os.path.join(wd, "keys")
        p = r.cli("genkeys", "-d", keys)
        r.record("genkeys", p.returncode == 0
                 and os.path.isfile(os.path.join(keys, "public.pem")),
                 p.stdout.strip().splitlines()[-1] if p.stdout else "")

        # 4 ops issue
        lics = os.path.join(wd, "issued")
        p = r.cli("ops", "issue", "--key", os.path.join(keys, "private.pem"),
                  "--product", "VALIDATE", "--bind", fp,
                  "--expiry", "2030-12-31", "--id", "VAL-001",
                  "--lic-dir", lics)
        lic = os.path.join(lics, "VAL-001.lic")
        r.record("ops issue", p.returncode == 0 and os.path.isfile(lic),
                 os.path.basename(lic))

        # 5 lock L4 (en)
        out = os.path.join(wd, "app_locked.py")
        p = r.cli("lock", app, "-o", out, "--level", "L4",
                  "--license", os.path.join(keys, "public.pem"),
                  "--bind", fp, "--msg-lang", "en", "--quiet")
        size = os.path.getsize(out) if os.path.isfile(out) else 0
        r.record("lock L4", p.returncode == 0 and size > 0,
                 "%d B；%s" % (size, (p.stdout or "").strip().splitlines()[-1]
                               if p.stdout else ""))
        shutil.copy(lic, out + ".lic")
        # 运行时包（不含 salt.bin）
        rt_src = os.path.join(ROOT, "apelock_runtime")
        rt_dst = os.path.join(wd, "apelock_runtime")
        os.makedirs(rt_dst, exist_ok=True)
        for name in os.listdir(rt_src):
            if name.endswith((".pyd", ".so")) or name == "__init__.py":
                shutil.copy(os.path.join(rt_src, name), rt_dst)
        env = {"APELOCK_NO_MAIN": "1"}

        # 6 正向
        p = r.cli("smoke", out, "--expect", "exit", "--exit-code", "0",
                  "--no-gui", "--env", "APELOCK_NO_MAIN=1",
                  env={"PYTHONPATH": ROOT + os.pathsep + wd})
        r.record("正向运行", p.returncode == 0,
                 (p.stdout or "").strip().splitlines()[-1] if p.stdout else "")

        def run_product(workdir, label, expect_rc):
            p = subprocess.run([PY, os.path.join(workdir, "app_locked.py")],
                               capture_output=True, text=True,
                               encoding="utf-8", errors="replace",
                               env={**os.environ, **env,
                                    "PYTHONPATH": ROOT + os.pathsep + workdir})
            err = (p.stderr or "").strip().splitlines()
            r.record(label, p.returncode == expect_rc,
                     "rc=%d%s" % (p.returncode,
                                  "；" + err[-1][:70] if err else ""))
            return p

        # 8 缺证
        nomachine = os.path.join(td, "neg1")
        shutil.copytree(wd, nomachine, ignore=shutil.ignore_patterns("*.lic"))
        run_product(nomachine, "缺证 → rc3", 3)

        # 9 伪造签名
        forged = os.path.join(td, "neg2")
        shutil.copytree(wd, forged)
        import base64
        body = open(os.path.join(forged, "app_locked.py.lic"),
                    encoding="utf-8").read()
        lines = [ln for ln in body.splitlines()
                 if not ln.startswith("signature")]
        with open(os.path.join(forged, "app_locked.py.lic"), "w",
                  encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
            f.write("signature=" +
                    base64.b64encode(b"0" * 64).decode() + "\n")
        run_product(forged, "伪造签名 → rc3", 3)

        # 10 篡改载荷
        tampered = os.path.join(td, "neg3")
        shutil.copytree(wd, tampered)
        prod = os.path.join(tampered, "app_locked.py")
        raw = bytearray(open(prod, "rb").read())
        # 必须命中载荷 base64 字面量内部（中间字节可能落在注释/门禁代码）
        marker = raw.rfind(b"    b'")
        pos = marker + len(b"    b'") + 8 if marker > 0 else len(raw) // 2
        raw[pos] ^= 0x01
        open(prod, "wb").write(raw)
        run_product(tampered, "篡改载荷 → rc4", 4)

        # 11 资源打包/校验
        res = os.path.join(td, "res")
        os.makedirs(res, exist_ok=True)
        with open(os.path.join(res, "model.bin"), "wb") as f:
            f.write(os.urandom(200000))
        bundle = os.path.join(wd, "assets.ape")
        p = r.cli("assets", "pack", res, "-o", bundle, "--bind", fp,
                  "--chunk-size", "1")
        p2 = r.cli("assets", "verify", bundle, "--bind", fp)
        r.record("assets pack", p.returncode == 0 and p2.returncode == 0,
                 (p.stdout or "").strip().splitlines()[0] if p.stdout else "")

        # 12 增量合并
        with open(os.path.join(res, "extra.bin"), "wb") as f:
            f.write(os.urandom(5000))
        patch = os.path.join(wd, "patch.ape")
        merged = os.path.join(wd, "assets_v2.ape")
        p = r.cli("assets", "delta", res, "--base", bundle, "-o", patch,
                  "--bind", fp, "--chunk-size", "1")
        p2 = r.cli("assets", "apply-delta", bundle, "--delta", patch,
                   "-o", merged, "--bind", fp, "--chunk-size", "1")
        p3 = r.cli("assets", "verify", merged, "--bind", fp)
        r.record("assets delta", p.returncode == 0 and p2.returncode == 0
                 and p3.returncode == 0,
                 (p.stdout or "").strip().splitlines()[1]
                 if len((p.stdout or "").splitlines()) > 1 else "")

        # 可选：native
        if args.native:
            nat = os.path.join(td, "native")
            p = r.cli("native", app, "--output-dir", nat,
                      "--output-name", "app_native", "--onefile",
                      "--strings", "--flatten",
                      "--license", os.path.join(keys, "public.pem"),
                      "--bind", fp, "--keybind", "--msg-lang", "en",
                      "--quiet")
            exe = os.path.join(nat, "app_native.exe" if os.name == "nt"
                               else "app_native")
            ok = p.returncode == 0 and os.path.isfile(exe)
            if ok:
                shutil.copy(lic, exe + ".lic")
                p2 = r.cli("smoke", exe, "--expect", "exit",
                           "--exit-code", "0", "--seconds", "15")
                ok = p2.returncode == 0
            r.record("native onefile", ok,
                     "%d B" % (os.path.getsize(exe)
                               if os.path.isfile(exe) else 0))
    finally:
        if args.keep:
            print("工作目录保留: %s" % td)
        else:
            shutil.rmtree(td, ignore_errors=True)

    if not args.json:
        print("\n结果: %d 项，%s" %
              (len(r.rows), "全部通过" if not r.failed else "有失败"))
    return 1 if r.failed else 0


if __name__ == "__main__":
    sys.exit(main())
