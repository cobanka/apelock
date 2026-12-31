# -*- coding: utf-8 -*-
"""C 运行时验收（复盘报告 §7 的可执行版本）。

覆盖 v1.11.54 ~ v1.11.57 的 C 路径加固：

1. 多分享盐：重建后的二进制里没有等于真盐的连续 32B 窗口；
2. 授权信封签名（v1.11.56 wrap_sig）：正确证运行、篡改/降级被拒；
3. 存根自完整性：篡改 payload 触发 exit 9；
4. 普通 --rt c 产物可运行。

默认用当前解释器 `build_runtime()` 重建到临时目录（要求本机有编译器），
也可用 ``--rt-dir`` 复用已构建的运行时（需与本解释器 ABI 匹配）。

用法::

    python scripts/accept_c_runtime_round47.py
    python scripts/accept_c_runtime_round47.py --rt-dir apelock_runtime

退出码 0 = 全部通过；1 = 有失败；2 = 环境不满足（缺 cryptography/编译器）。
"""
from __future__ import annotations

import argparse
import base64
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _run(p):
    return subprocess.run([sys.executable, p], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=180)


def _scan_salt(pyd_path, salt):
    data = open(pyd_path, "rb").read()
    hits = sum(1 for i in range(len(data) - len(salt) + 1)
               if data[i:i + len(salt)] == salt)
    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rt-dir", default="",
                    help="复用已构建运行时目录（默认临时重建）")
    ap.add_argument("--salt", default=os.path.join(
        ROOT, "apelock_runtime", "salt.bin"))
    args = ap.parse_args()

    try:
        import cryptography  # noqa: F401
    except ImportError:
        print("SKIP: 需要 cryptography 才能签发许可证")
        return 2
    if not os.path.isfile(args.salt):
        print("SKIP: 找不到 salt.bin: %s" % args.salt)
        return 2

    from apelock.core import Options, obfuscate_source
    from apelock.license import (
        generate_keypair, lic_wrap_encode, lic_wrap_secret, load_private_key,
        load_public_key_raw, machine_fingerprint, sign_license)
    from apelock.rt import build_runtime, load_salt

    salt = load_salt(args.salt)
    tmp = tempfile.mkdtemp(prefix="accept_c_")
    results = {}
    try:
        if args.rt_dir:
            rt_dir = os.path.abspath(args.rt_dir)
        else:
            try:
                info = build_runtime(outdir=os.path.join(tmp, "rt"),
                                     salt=args.salt)
                rt_dir = info["dir"]
            except Exception as e:  # noqa: BLE001
                print("SKIP: 本机无法构建 C 运行时: %s" % e)
                return 2

        pyd = os.path.join(rt_dir, "apelockrt" +
                           (sysconfig.get_config_var("EXT_SUFFIX") or ""))
        if not os.path.isfile(pyd):
            cands = [n for n in os.listdir(rt_dir)
                     if n.startswith("apelockrt.") and n.endswith(".pyd")]
            if not cands:
                print("SKIP: 运行时目录无当前 ABI 的 .pyd: %s" % rt_dir)
                return 2
            pyd = os.path.join(rt_dir, sorted(cands)[-1])
        results["salt_window_hits"] = _scan_salt(pyd, salt) == 0

        keys = os.path.join(tmp, "keys")
        _, pub_path, _ = generate_keypair(keys)
        priv = load_private_key(pub_path.replace("public", "private"))
        pub = load_public_key_raw(pub_path)
        fp = machine_fingerprint("base")

        opts = Options(rt="c", license_pub=pub, lic_wrap=True, seed=1,
                       verify=False, salt=salt, product="APP",
                       rt_dir=rt_dir, allow_unsigned_runtime=True)
        res = obfuscate_source("print('ACCEPT-OK')\n", "a.py", opts)
        out_dir = os.path.join(tmp, "out")
        os.makedirs(out_dir)
        art = os.path.join(out_dir, "a_locked.py")
        with open(art, "w", encoding="utf-8", newline="\n") as f:
            f.write(res.output)
        rt_dst = os.path.join(out_dir, "apelock_runtime")
        os.makedirs(rt_dst)
        for n in os.listdir(rt_dir):
            if n.endswith((".pyd", ".so")) or n == "__init__.py":
                shutil.copy(os.path.join(rt_dir, n),
                            os.path.join(rt_dst, n))

        lic = sign_license(
            priv, product="APP", expiry="2030-12-31", machine_fp=fp,
            wrap=lic_wrap_encode(lic_wrap_secret(salt), fp))
        lic_path = art + ".lic"

        def _write_lic(text):
            with open(lic_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)

        _write_lic(lic)
        r = _run(art)
        results["correct_lic_runs"] = (r.returncode == 0
                                       and "ACCEPT-OK" in r.stdout)

        bad = []
        for ln in lic.splitlines():
            if ln.startswith("wrap="):
                raw = bytearray(base64.b64decode(ln[5:]))
                raw[0] ^= 0xFF
                ln = "wrap=" + base64.b64encode(bytes(raw)).decode()
            bad.append(ln)
        _write_lic("\n".join(bad) + "\n")
        r = _run(art)
        results["tampered_wrap_rejected"] = (r.returncode != 0
                                             and "ACCEPT-OK" not in r.stdout)

        _write_lic("\n".join(ln for ln in lic.splitlines()
                             if not ln.startswith("wrap_sig=")) + "\n")
        r = _run(art)
        results["wrap_sig_downgrade_rejected"] = (
            r.returncode != 0 and "ACCEPT-OK" not in r.stdout)

        _write_lic(lic)
        text = open(art, encoding="utf-8").read()

        def _flip(m):
            return m.group(1) + ("A" if m.group(2) != "A" else "B")

        patched, n = re.subn(r"(?m)^(\s*\"payload\": b')(.)", _flip, text,
                             count=1)
        with open(art, "w", encoding="utf-8", newline="\n") as f:
            f.write(patched)
        r = _run(art)
        results["payload_tamper_exit9"] = (n == 1 and r.returncode == 9
                                           and "ACCEPT-OK" not in r.stdout)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("C 运行时验收（v1.11.54 ~ v1.11.57）")
    for k, v in results.items():
        print("  [%s] %s" % ("PASS" if v else "FAIL", k))
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
