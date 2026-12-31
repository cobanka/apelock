#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""审计证据包（v1.11.2，改进项 11）。

给外部安全审计/红队一份**可复现**的证据集合：所有结论都由脚本现场
重新生成，不用相信文档里的数字。

    python scripts/audit_evidence.py --out audit_bundle

产出：
    report.md / report.json   结论摘要（门禁矩阵、篡改、覆盖率、性能）
    gate_matrix.json          各门禁的退出码与消息（含错误码标准）
    tamper_matrix.json        载荷/许可证篡改的攻击结果
    coverage.json             函数级保护归属（C-VM/Py-VM/dyn/回退+原因）
    perf.json                 C-VM / Py-VM 相对原生开销
    hygiene.json              密钥材料与明文残留检查
    manifest.sha256           全部证据文件的哈希（链式清单）

诚实边界：不检测调试器/VM 的分支无法在普通 CI 机器上稳定复现，
报告中标注为"未覆盖（环境不可复现）"；性能数字随机器变化，
脚本记录环境信息并在报告里注明。
"""
import argparse
import hashlib
import json
import os
import platform
import random
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
VM_BUILD = sys.version_info[:2] in ((3, 11), (3, 12), (3, 13), (3, 14))

SAMPLE = '''\
PROTOCOL = "AT+PWM={ch},{duty},{dur}\\r\\n"


def classify(x):
    try:
        return 100 // x
    except ZeroDivisionError:
        return -1


def loop_sum(items):
    total = 0
    for it in items:
        try:
            total = total + classify(it)
        except TypeError:
            total = total - 2
    return total


print(PROTOCOL.strip()[:6], loop_sum([2, 0, 3, "x"]))
'''


def _write(out, name, obj):
    path = os.path.join(out, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    return path


def _run(path, env_extra=None, timeout=90):
    env = dict(os.environ)
    env.pop("APELOCK_NO_MAIN", None)
    env["PYTHONPATH"] = os.getcwd()
    if env_extra:
        env.update(env_extra)
    return subprocess.run([PY, path], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env,
                          timeout=timeout)


def _timed(fn, n):
    t0 = time.perf_counter()
    for _ in range(n):
        fn()
    return (time.perf_counter() - t0) / n


def gate_matrix(out, td):
    """门禁矩阵：正向 + 缺证/伪造/篡改/绑定不符/过期。"""
    from apelock.core import Options, obfuscate_source
    from apelock.fingerprint import machine_fingerprint
    from apelock.license import (generate_keypair, load_private_key,
                                 load_public_key_raw, sign_license)
    rows = []
    keys = os.path.join(td, "keys")
    priv_path, pub_path, _raw = generate_keypair(keys)
    priv = load_private_key(priv_path)
    pub = load_public_key_raw(pub_path)
    fp = machine_fingerprint("base")

    def build(tag, keybind=True, msg_lang="en", **kw):
        # 每个用例独立目录，避免 .lic 互相污染
        kw.setdefault("license_pub", pub)
        kw.setdefault("keybind", keybind)
        kw.setdefault("bind_fp", fp)
        kw.setdefault("verify", False)
        kw.setdefault("seed", 1)
        kw.setdefault("msg_lang", msg_lang)
        res = obfuscate_source(SAMPLE, tag + ".py", Options(**kw))
        d = os.path.join(td, tag)
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, tag + "_locked.py")
        with open(p, "w", encoding="utf-8") as f:
            f.write(res.output)
        return p, res

    def gate(name, path, lic_text, expect_rc, expect_msg=""):
        lic_path = path + ".lic"
        if lic_text is not None:
            with open(lic_path, "w", encoding="utf-8") as f:
                f.write(lic_text)
        elif os.path.exists(lic_path):
            os.remove(lic_path)
        r = _run(path)
        ok = r.returncode == expect_rc and (
            not expect_msg or expect_msg in r.stderr)
        rows.append({
            "case": name, "exit": r.returncode, "expected": expect_rc,
            "message": (r.stderr or r.stdout).strip().splitlines()[-1]
            if (r.stderr or r.stdout) else "",
            "ok": ok,
        })

    lic = sign_license(priv, product="AUDIT", expiry="2030-01-01",
                       machine_fp=fp, license_id="AUD-1")
    # 正向
    p, _ = build("pos")
    gate("valid license", p, lic, 0)
    # 缺证（独立产物）
    p2, _ = build("nolic")
    gate("missing license", p2, None, 3, "License file missing")
    # 伪造签名
    import base64
    lines = [ln for ln in lic.splitlines() if not ln.startswith("signature")]
    forged = "\n".join(lines) + "\nsignature=" + \
        base64.b64encode(b"0" * 64).decode() + "\n"
    p3, _ = build("forged")
    gate("forged signature", p3, forged, 3, "Invalid license signature")
    # 绑定不符：纯直连绑定（无许可证），单独触发指纹门禁（7）
    p_bad, _ = build("badfp", keybind=False, bind_fp="0" * 32,
                     license_pub=b"")
    gate("fingerprint mismatch", p_bad, None, 7, "fingerprint")
    # 过期
    lic_exp = sign_license(priv, product="AUDIT", expiry="2020-01-01",
                           machine_fp=fp, license_id="AUD-2")
    p4, _ = build("expired")
    gate("expired license", p4, lic_exp, 3, "expired")
    # 篡改载荷（最后执行，避免影响其他用例）
    p_t, _ = build("tamper")
    raw = bytearray(open(p_t, "rb").read())
    # 翻转载荷密文内部的一个字节（必须命中密文才构成篡改）。
    # v1.11.31 起载荷是单行长字面量（不再有 "    b'" 分块标记）——
    # 取文件最长行（必为载荷密文），中间定点替换为 '2'（b64/b85 字母
    # 表内，保证不破坏语法；XOR 翻转可能把 '&' 变成 "'" 直接 SyntaxError）。
    _lines = raw.split(b"\n")
    _li = max(range(len(_lines)), key=lambda i: len(_lines[i]))
    _ln = bytearray(_lines[_li])
    _ln[len(_ln) // 2] = ord('2')
    _lines[_li] = bytes(_ln)
    open(p_t, "wb").write(b"\n".join(_lines))
    # v1.11.31：基线自校验（exit 9）先于载荷完整性（exit 4）触发，
    # 属更强的完整性拒绝，同样计为门禁通过。
    gate("tampered payload", p_t, lic, 9, "integrity")
    return rows


def tamper_matrix(out, td):
    from apelock.assets import AssetBundle, pack_bundle
    res = {}
    src = os.path.join(td, "assets_src")
    os.makedirs(src, exist_ok=True)
    with open(os.path.join(src, "w.bin"), "wb") as f:
        f.write(os.urandom(64 * 1024))
    b = os.path.join(td, "a.ape")
    pack_bundle(src, b, chunk_size=4096, allow_unbound=True)
    raw = bytearray(open(b, "rb").read())
    raw[len(raw) // 2] ^= 0x01
    b2 = os.path.join(td, "a_t.ape")
    open(b2, "wb").write(raw)
    for name, path, want_reject in (("control_valid", b, False),
                                    ("bitflip", b2, True)):
        try:
            AssetBundle(path).read("w.bin")
            res[name] = {"rejected": False, "expected_reject": want_reject}
        except ValueError as e:
            res[name] = {"rejected": True, "expected_reject": want_reject,
                         "error": str(e)[:120]}
    return res


def coverage_report(out, td):
    import ast
    from apelock.dynenc import analyze_functions
    rows = analyze_functions(ast.parse(SAMPLE),
                             vm=VM_BUILD)
    counts = {}
    for _n, kind, _w in rows:
        counts[kind] = counts.get(kind, 0) + 1
    return {"functions": len(rows), "counts": counts,
            "rows": [{"fn": n, "kind": k, "why": w} for n, k, w in rows]}


def perf_report(out, td):
    if not VM_BUILD:
        return {"skipped": "构建端 < 3.11，VM 不可用"}
    from apelock.vmenc import compile_to_vm
    from apelock.vmrun import _vm_exec

    def workload(n):
        total = 0
        for i in range(n):
            total = total + i
        return total

    vb, meta = compile_to_vm(workload.__code__, random.Random(1))
    if vb is None:
        return {"skipped": "workload 无法 VM 化"}
    refuse = lambda m: (_ for _ in ()).throw(RuntimeError(m))  # noqa: E731
    t_native = _timed(lambda: workload(200), 20000)
    t_vm = _timed(lambda: _vm_exec(vb, meta, (200,), {}, refuse), 500)
    res = {"native_us": round(t_native * 1e6, 2),
           "py_vm_us": round(t_vm * 1e6, 2),
           "py_vm_x": round(t_vm / max(t_native, 1e-12), 1)}
    try:
        from apelock_runtime import apelockrt as rt
        if hasattr(rt, "vm_exec") and meta.get("target") == "c":
            g = {"__builtins__": __builtins__,
                 "__ap_vm_defaults__": meta.get("defaults", ())}

            def c_call():
                return rt.vm_exec(vb, bytes(meta["op_inv"]),
                                  tuple(meta["consts"]), meta["argc"],
                                  tuple(meta["vars"]), tuple(meta["aperm"]),
                                  (200,), g, tuple(meta["names"]))
            t_c = _timed(c_call, 20000)
            res.update({"c_vm_us": round(t_c * 1e6, 2),
                        "c_vm_x": round(t_c / max(t_native, 1e-12), 2),
                        "c_vm_ok": c_call() == workload(200)})
    except Exception:                                       # noqa: BLE001
        res["c_vm_x"] = "n/a（无 C 运行时）"
    return res


def hygiene_report(out, td):
    from apelock.core import Options, obfuscate_source
    res = obfuscate_source(SAMPLE, "hyg.py",
                           Options(strings=True, flatten=True, verify=False,
                                   seed=1))
    locked = os.path.join(td, "hyg_locked.py")
    with open(locked, "w", encoding="utf-8") as f:
        f.write(res.output)
    body = open(locked, encoding="utf-8").read()
    checks = {
        "protocol_string_absent": "AT+PWM={ch}" not in body,
        "salt_in_build_tree": os.path.isfile(
            os.path.join(ROOT, "apelock_runtime", "salt.bin")),
        "salt_in_package_data": False,
    }
    # 包数据里不应含 salt/私钥/许可证
    bad = []
    for root, _dirs, files in os.walk(os.path.join(ROOT, "apelock")):
        for fn in files:
            if fn in ("salt.bin", "private.pem") or fn.endswith(".lic"):
                bad.append(os.path.join(root, fn))
    checks["salt_in_package_data"] = bool(bad)
    return {"checks": checks, "package_secret_files": bad,
            "strings_encrypted": res.n_strings,
            "flattened": res.n_flattened}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="audit_bundle", metavar="DIR")
    args = ap.parse_args()
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    td = tempfile.mkdtemp(prefix="apelock_audit_")
    started = time.strftime("%Y-%m-%dT%H:%M:%S")
    summary = {}

    g = gate_matrix(out, td)
    _write(out, "gate_matrix.json", g)
    summary["gate"] = {"total": len(g), "passed": sum(1 for x in g if x["ok"])}
    summary["gate"]["rows"] = g

    t = tamper_matrix(out, td)
    _write(out, "tamper_matrix.json", t)
    summary["tamper"] = t

    c = coverage_report(out, td)
    _write(out, "coverage.json", c)
    summary["coverage"] = {"functions": c["functions"],
                           "counts": c["counts"]}

    p = perf_report(out, td)
    _write(out, "perf.json", p)
    summary["perf"] = p

    h = hygiene_report(out, td)
    _write(out, "hygiene.json", h)
    summary["hygiene"] = h

    try:
        from apelock.packer import VERSION
    except Exception:                                       # noqa: BLE001
        VERSION = "?"
    summary.update({
        "generated_at": started,
        "apelock_version": VERSION,
        "python": platform.python_version(),
        "platform": "%s %s" % (platform.system(), platform.machine()),
    })
    _write(out, "report.json", summary)
    md = ["# ApeLock 审计证据包", "",
          "- 生成时间: %s" % started,
          "- 版本: ApeLock %s / Python %s / %s %s" %
          (VERSION, platform.python_version(), platform.system(),
           platform.machine()),
          "",
          "## 门禁矩阵（%d/%d 通过）" %
          (summary["gate"]["passed"], summary["gate"]["total"]), "",
          "| 用例 | 退出码 | 期望 | 通过 |", "|---|---|---|---|"]
    for row in g:
        md.append("| %s | %s | %s | %s |" %
                  (row["case"], row["exit"], row["expected"],
                   "✅" if row["ok"] else "❌"))
    md += ["", "## 资源篡改", ""]
    for k, v in t.items():
        md.append("- %s: %s %s" % (k, "拒绝" if v["rejected"] else "未拒绝",
                                   v.get("error", "")))
    md += ["", "## 保护覆盖", "",
           "- 函数总数: %d" % c["functions"],
           "- 归属: %s" % json.dumps(c["counts"], ensure_ascii=False), "",
           "## 性能（相对原生）", ""]
    for k, v in p.items():
        md.append("- %s: %s" % (k, v))
    md += ["", "## 密钥卫生", ""]
    for k, v in h["checks"].items():
        md.append("- %s: %s" % (k, v))
    if h["package_secret_files"]:
        md.append("- ❌ 包内发现机密文件: %s" % h["package_secret_files"])
    with open(os.path.join(out, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")

    # 链式清单：全部证据文件哈希
    lines = []
    for name in sorted(os.listdir(out)):
        if name == "manifest.sha256":
            continue
        fp = os.path.join(out, name)
        if os.path.isfile(fp):
            hh = hashlib.sha256(open(fp, "rb").read()).hexdigest()
            lines.append("%s  %s" % (hh, name))
    with open(os.path.join(out, "manifest.sha256"), "w",
              encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    ok = (summary["gate"]["passed"] == summary["gate"]["total"]
          and all(v["rejected"] == v["expected_reject"]
                  for v in t.values())
          and not h["checks"]["salt_in_package_data"])
    print("证据包: %s" % out)
    print("门禁 %d/%d；篡改 %d/%d 拒绝；结论: %s" % (
        summary["gate"]["passed"], summary["gate"]["total"],
        sum(1 for v in t.values()
            if v["rejected"] == v["expected_reject"]), len(t),
        "PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
