# -*- coding: utf-8 -*-
"""apelock deliver：一键交付向导（v1.11.12）。

把新用户 L4 交付的 7 步（fingerprint → genkeys → ops issue → lock →
拷 .lic → 组装 runtime → smoke）串成一条命令，并把两个最易出错的
手工步骤（拷 .lic、组 runtime 目录——salt.bin 泄露高发点）自动化：

    apelock deliver app.py --customer 客户A -o dist/ \\
        --level L4 --product OEC --expiry 2027-12-31

产出（--out 目录）：
    dist/app_locked.py          加载器产物
    dist/app_locked.py.lic      许可证
    dist/apelock_runtime/       运行包（自动剔除 salt.bin）
    dist/DELIVERY_MANIFEST.json SHA256 清单（客户可核对）

--dry-run 只打印将执行的步骤；--non-interactive 供 CI。
"""

import hashlib
import json
import os
import shutil


def _sha256(path_or_bytes):
    h = hashlib.sha256()
    if isinstance(path_or_bytes, bytes):
        h.update(path_or_bytes)
    else:
        with open(path_or_bytes, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
    return h.hexdigest()


def _manifest_canonical(manifest):
    """清单签名/验签的规范化字节（排序键、紧凑分隔符）。"""
    return json.dumps(manifest, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def sign_delivery_manifest(out_dir, manifest, priv_path):
    """用签发私钥对交付清单做 Ed25519 签名，写 detached 的 .sig。

    v1.11.40 安全修复：此前 DELIVERY_MANIFEST.json 只有 SHA256 清单，
    没有任何签名——中间人可同时替换产物与清单，客户核对不出问题。
    """
    import base64
    from .license import load_private_key
    priv = load_private_key(priv_path)
    msg = _manifest_canonical(manifest)
    meta = {
        "alg": "Ed25519",
        "sha256": hashlib.sha256(msg).hexdigest(),
        "signature": base64.b64encode(priv.sign(msg)).decode("ascii"),
    }
    path = os.path.join(out_dir, "DELIVERY_MANIFEST.sig")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return path


def verify_delivery_manifest(out_dir, pub_path):
    """校验交付清单 detached 签名。返回 (ok, msg)。"""
    import base64
    from .license import _ed25519_verify_raw, load_public_key_raw
    mp = os.path.join(out_dir, "DELIVERY_MANIFEST.json")
    sp = os.path.join(out_dir, "DELIVERY_MANIFEST.sig")
    if not (os.path.isfile(mp) and os.path.isfile(sp)):
        return False, "缺少 DELIVERY_MANIFEST.json 或 .sig"
    try:
        with open(mp, encoding="utf-8") as f:
            manifest = json.load(f)
        with open(sp, encoding="utf-8") as f:
            meta = json.load(f)
        msg = _manifest_canonical(manifest)
        if meta.get("sha256") != hashlib.sha256(msg).hexdigest():
            return False, "清单摘要与签名记录不符"
        pub = load_public_key_raw(pub_path)
        if len(pub) != 32:
            return False, "公钥格式错误"
        sig = base64.b64decode(meta.get("signature", ""))
        if len(sig) != 64 or not _ed25519_verify_raw(pub, msg, sig):
            return False, "Ed25519 验签失败"
    except Exception as e:                           # noqa: BLE001
        return False, "验签异常: %s" % e
    return True, "ok"


# v1.11.34：签发私钥/盐等构建端机密绝不进入交付目录。
_SECRET_FILES = {"private.pem", "salt.bin", "apelock_salt.h"}
_SECRET_DIRS = {"keys", "issued", ".apelock_keys"}


def _default_keys_dir(out_dir):
    """默认密钥目录放在交付目录的**兄弟**位置，而不是里面。"""
    return os.path.join(os.path.dirname(os.path.abspath(out_dir)),
                        ".apelock_keys")


def _is_secret_rel(rel):
    rel = rel.replace("\\", "/")
    parts = rel.split("/")
    if any(p in _SECRET_DIRS for p in parts[:-1]):
        return True
    name = parts[-1]
    if name in _SECRET_FILES:
        return True
    if name.endswith(".key"):
        return True
    if name.endswith(".pem") and name != "public.pem":
        return True
    return False


def _secret_entries(root):
    """列出交付目录里不应存在的机密（用于硬失败）。"""
    out = []
    if not os.path.isdir(root):
        return out
    for base, dirs, files in os.walk(root):
        for d in list(dirs):
            if d in _SECRET_DIRS:
                out.append(os.path.relpath(os.path.join(base, d), root))
        for fn in files:
            rel = os.path.relpath(os.path.join(base, fn), root)
            if _is_secret_rel(rel):
                out.append(rel)
    return out


def _secret_error(bad):
    return ("交付目录包含构建端机密，已中止：%s\n"
            "请把密钥/签发目录移到交付目录之外（例如 --keys-dir "
            "%s）后重试。" % (", ".join(bad[:8]),
                              os.path.join("~", ".apelock_keys")))


def _is_inside(path, root):
    path = os.path.normcase(os.path.abspath(path))
    root = os.path.normcase(os.path.abspath(root))
    return path == root or path.startswith(root + os.sep)


def _guard_out_dir(out_dir, keys_dir, lic_dir, steps):
    """v1.11.34：交付目录不得包含/包含密钥。返回 (error, keys_dir)。"""
    if _is_inside(keys_dir, out_dir):
        return ("密钥目录不能位于交付目录内：%s\n请用 --keys-dir 指向"
                "交付目录之外（默认 %s）"
                % (keys_dir, _default_keys_dir(out_dir))), keys_dir
    if _is_inside(lic_dir, out_dir):
        return ("签发目录不能位于交付目录内：%s\n请用 --lic-dir 指向"
                "交付目录之外" % lic_dir), keys_dir
    bad = _secret_entries(out_dir)
    if bad:
        return _secret_error(bad), keys_dir
    return None, keys_dir


def deliver(src: str, out_dir: str, product: str, customer: str = "",
            level: str = "L4", expiry: str = "2030-12-31",
            bind: str = "", keys_dir: str = "", lic_dir: str = "",
            license_id: str = "", features: str = "",
            assets_bundle: str = "", msg_lang: str = "zh",
            smoke_sec: float = 0, dry_run: bool = False,
            config_path: str = "", log=None,
            lang: str = "", runtime_name: str = "apelock_runtime",
            lic_version: int = 4) -> dict:
    """config_path 非空时先读 apelock.yaml，未显式传的参数用配置值补。"""
    if config_path:
        from .project_config import load_config
        cfg = load_config(config_path)
        product = product or cfg.get("product") or "APP"
        customer = customer or cfg.get("customer") or ""
        level = level if level != "L4" else cfg.get("level", level)
        expiry = expiry if expiry != "2030-12-31" else cfg.get(
            "expiry", expiry)
        bind = bind or cfg.get("bind") or ""
        license_id = license_id or cfg.get("license_id") or ""
        features = features or cfg.get("features") or ""
        msg_lang = msg_lang or cfg.get("msg_lang") or "zh"
        lang = lang or cfg.get("lang") or ""
        d = cfg.get("deliver") or {}
        if not smoke_sec:
            smoke_sec = float(d.get("smoke") or 0)
        if out_dir == "dist" and d.get("out"):
            out_dir = d["out"]
        a = cfg.get("assets") or {}
        if not assets_bundle and a.get("out") and os.path.isfile(a["out"]):
            assets_bundle = a["out"]
    """执行一键交付。返回 {ok, steps, out_dir, manifest_path}。"""
    steps = []

    def note(msg):
        steps.append(msg)
        if log:
            log(msg)

    from .cli import _read_bind_data  # noqa: F401  (一致性校验用)
    from .fingerprint import machine_fingerprint

    # v1.11.26：多语言目标分派
    if lang in ("java", "csharp"):
        return _deliver_clike(
            src, out_dir, lang, product=product, customer=customer,
            expiry=expiry, keys_dir=keys_dir, lic_dir=lic_dir,
            license_id=license_id, features=features,
            dry_run=dry_run, log=log, steps=steps, note=note,
            lic_version=lic_version)

    # v1.11.34：先规范化交付目录并硬失败——任何密钥/盐/签名目录都不许
    # 出现在交付目录中（原实现默认把 private.pem 写进 dist/keys）。
    out_dir = os.path.abspath(out_dir)
    keys_dir = os.path.abspath(keys_dir or _default_keys_dir(out_dir))
    lic_dir = os.path.abspath(lic_dir or os.path.join(keys_dir, "issued"))
    _err, keys_dir = _guard_out_dir(out_dir, keys_dir, lic_dir, steps)
    if _err:
        return {"ok": False, "error": _err, "steps": steps}

    fp = bind or machine_fingerprint("base")
    # v1.11.15 授权信封：未显式给 --bind 时，构建不绑定机器（lic-wrap），
    # 交付后对每台客户机 ops issue --bind FP --salt salt.bin 逐机签发。
    # 冒烟用 .lic 以本机指纹签发（wrap 指向构建机）。
    lic_wrap_mode = not bind
    note("指纹: %s（%s）" % (fp, bind or "本机 base（仅用于冒烟 .lic；"
                             "客户机逐机签发）"))

    priv_path = os.path.join(keys_dir, "private.pem")
    pub_path = os.path.join(keys_dir, "public.pem")

    lic_id = license_id or ("%s-%s" % (product, customer or "C1"))

    def run_cli(*argv):
        from .cli import main as cli_main
        import io as _io
        import contextlib as _cl
        buf = _io.StringIO()
        with _cl.redirect_stdout(buf):
            rc = cli_main(list(argv))
        return rc, buf.getvalue()

    if dry_run:
        note("[dry-run] genkeys -d %s（若缺）" % keys_dir)
        note("[dry-run] ops issue --product %s --bind %s%s" %
             (product, fp, " --salt <salt.bin>" if lic_wrap_mode else ""))
        note("[dry-run] lock %s --level %s %s" %
             (src, level, ("--bind %s" % fp) if bind else "--lic-wrap"))
        note("[dry-run] 组装交付目录 %s（自动剔除 salt.bin）" % out_dir)
        if smoke_sec:
            note("[dry-run] smoke %s 秒" % smoke_sec)
        return {"ok": True, "steps": steps, "dry_run": True,
                "out_dir": out_dir, "manifest_path": None}

    # 1) genkeys（幂等）
    if not (os.path.isfile(priv_path) and os.path.isfile(pub_path)):
        rc, out = run_cli("genkeys", "-d", keys_dir)
        if rc != 0:
            return {"ok": False, "error": "genkeys 失败: " + out[-300:],
                    "steps": steps}
        note("genkeys → %s" % keys_dir)
    else:
        note("密钥已存在（复用）: %s" % keys_dir)

    # 2) ops issue（lic-wrap 模式：嵌授权信封 wrap，指向冒烟机指纹）
    issue_argv = ["ops", "issue", "--key", priv_path,
                  "--product", product, "--bind", fp,
                  "--expiry", expiry, "--id", lic_id,
                  "--features", features or "",
                  "--lic-dir", lic_dir]
    if lic_wrap_mode:
        from .rt import find_salt
        _salt_path = find_salt()
        if _salt_path:
            issue_argv += ["--salt", _salt_path]
        else:
            return {"ok": False, "error": "lic-wrap 模式需要 salt.bin"
                    "（找不到 apelock_runtime/salt.bin）", "steps": steps}
    rc, out = run_cli(*issue_argv)
    if rc != 0:
        return {"ok": False, "error": "ops issue 失败: " + out[-300:],
                "steps": steps}
    lic_src = os.path.join(lic_dir, lic_id + ".lic")
    note("ops issue → %s" % lic_src)

    # 3) lock（rt py——deliver 产物是可执行 .py + runtime；rt c 走 package）
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    prod_name = os.path.splitext(os.path.basename(src))[0] + "_locked.py"
    prod_path = os.path.join(out_dir, prod_name)
    argv = ["lock", src, "-o", prod_path, "--level", level,
            "--license", pub_path,
            "--product", product, "--expiry", expiry,
            "--msg-lang", msg_lang, "--quiet"]
    if bind:
        argv += ["--bind", fp]
    else:
        argv.append("--lic-wrap")
    # 注意：lock 阶段不加 --smoke——此时 .lic 还没拷到产物旁，必然 rc=3。
    # 冒烟在步骤 7（lic/runtime 就位后）执行。
    rc, out = run_cli(*argv)
    if rc != 0:
        return {"ok": False, "error": "lock 失败: " + out[-300:],
                "steps": steps}
    note("lock → %s" % prod_path)

    # 4) 拷贝 .lic（改名为 <产物名>.lic）
    #    v1.11.34：lic-wrap 模式下的 .lic 只是构建机冒烟用的临时凭证——
    #    没有冒烟就不落地，有冒烟则冒烟后删除；绝不交付构建机凭证。
    lic_dst = ""
    if bind or smoke_sec:
        lic_dst = prod_path + ".lic"
        shutil.copyfile(lic_src, lic_dst)
        note(".lic → %s" % lic_dst)
    else:
        note("lic-wrap：不复制 .lic（客户机逐机签发）")

    # 5) 组装运行包（自动剔除 salt.bin）。v1.11.69：目录名跟随
    # --runtime-name，否则改了名的产物在这里会缺运行包。
    rt_src = os.path.join(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))), "apelock_runtime")
    rt_dst = os.path.join(out_dir, runtime_name or "apelock_runtime")
    if os.path.isdir(rt_src):
        os.makedirs(rt_dst, exist_ok=True)
        copied = 0
        for n in os.listdir(rt_src):
            if n == "salt.bin":
                continue                      # 构建端机密，绝不入交付包
            if n.endswith((".pyd", ".so")) or n == "__init__.py":
                shutil.copy(os.path.join(rt_src, n), rt_dst)
                copied += 1
        note("%s → %s（%d 文件，salt.bin 已剔除）"
             % (runtime_name or "apelock_runtime", rt_dst, copied))
    else:
        note("⚠️  apelock_runtime 不存在（rt c 产物才需要；本次跳过）")

    # 6) 资源容器（可选）
    if assets_bundle:
        assets_dst = os.path.join(out_dir, os.path.basename(assets_bundle))
        shutil.copyfile(assets_bundle, assets_dst)
        note("assets → %s" % assets_dst)

    # 7) smoke
    smoke_ok = None
    if smoke_sec:
        from .smoke import post_build_smoke
        smoke_ok, sdetail = post_build_smoke(prod_path, seconds=smoke_sec)
        note("smoke: %s %s" % ("✅" if smoke_ok else "❌", sdetail))
    if lic_dst and lic_wrap_mode:
        try:
            os.remove(lic_dst)
            note("已删除冒烟用 .lic（lic-wrap 不交付构建机凭证）")
        except OSError:
            pass
        lic_dst = ""

    # 8) DELIVERY_MANIFEST.json（SHA256 清单）
    bad = _secret_entries(out_dir)
    if bad:
        return {"ok": False, "error": _secret_error(bad), "steps": steps}
    manifest_files = {}
    for root, _dirs, files in os.walk(out_dir):
        for fn in sorted(files):
            if fn in ("DELIVERY_MANIFEST.json", "DELIVERY_MANIFEST.sig"):
                continue
            p = os.path.join(root, fn)
            rel = os.path.relpath(p, out_dir).replace(os.sep, "/")
            if _is_secret_rel(rel):
                continue
            manifest_files[rel] = _sha256(p)
    manifest = {
        "product": product,
        "customer": customer,
        "license_id": lic_id,
        "level": level,
        "expiry": expiry,
        "fingerprint": fp,
        "files": manifest_files,
    }
    manifest_path = os.path.join(out_dir, "DELIVERY_MANIFEST.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    sig_path = sign_delivery_manifest(out_dir, manifest, priv_path)
    _okv, _vmsg = verify_delivery_manifest(out_dir, pub_path)
    if not _okv:
        return {"ok": False, "error": "交付清单签名自检失败: %s" % _vmsg,
                "steps": steps}
    note("manifest → %s（%d 文件）+ Ed25519 签名 %s"
         % (manifest_path, len(manifest_files), sig_path))

    ok = smoke_ok is not False
    if lic_wrap_mode and ok and log:
        log("\n✉️  授权信封模式：本产物未绑定任何客户机（当前 .lic 仅指向"
            "构建机，供冒烟）。对每台客户机：\n"
            "    1. 客户机执行 apelock fingerprint（发回指纹）\n"
            "    2. 构建端 ops issue --key %s --bind <客户机指纹> "
            "--salt <salt.bin> --product %s\n"
            "    3. 把新 .lic 发给客户替换 %s\n"
            "    （加密级机器绑定：wrap 由客户机指纹派生，错误的指纹拆不出"
            "正确的载荷密钥）" % (priv_path, product,
                                  os.path.basename(prod_path) + ".lic"))
    return {"ok": ok, "steps": steps, "out_dir": out_dir,
            "manifest_path": manifest_path,
            "manifest_sig": sig_path,
            "product": prod_path, "license": lic_dst,
            "smoke_ok": smoke_ok}


def _deliver_clike(src, out_dir, lang, *, product, customer, expiry,
                   keys_dir, lic_dir, license_id, features,
                   dry_run, log, steps, note, lic_version=4):
    """Java/C# 交付链：pack → verify → licgate → harden → .lic → 清单。"""
    from .cli import main as cli_main
    import io as _io
    import contextlib as _cl

    def run_cli(*argv):
        buf = _io.StringIO()
        with _cl.redirect_stdout(buf):
            rc = cli_main(list(argv))
        return rc, buf.getvalue()

    out_dir = os.path.abspath(out_dir)
    keys_dir = os.path.abspath(keys_dir or _default_keys_dir(out_dir))
    lic_dir = os.path.abspath(lic_dir or os.path.join(keys_dir, "issued"))
    _err, keys_dir = _guard_out_dir(out_dir, keys_dir, lic_dir, steps)
    if _err:
        return {"ok": False, "error": _err, "steps": steps}
    os.makedirs(out_dir, exist_ok=True)
    priv_path = os.path.join(keys_dir, "private.pem")
    pub_path = os.path.join(keys_dir, "public.pem")
    stem = os.path.splitext(os.path.basename(src))[0]
    ext = ".java" if lang == "java" else ".cs"

    # 1) genkeys（幂等）
    if not (os.path.isfile(priv_path) and os.path.isfile(pub_path)):
        rc, out = run_cli("genkeys", "-d", keys_dir)
        if rc != 0:
            return {"ok": False, "error": "genkeys 失败: " + out[-300:],
                    "steps": steps}
        note("genkeys → %s" % keys_dir)
    else:
        note("密钥已存在: %s" % keys_dir)

    if dry_run:
        note("[dry-run] pack --lang %s → verify → licgate → harden" % lang)
        return {"ok": True, "steps": steps, "dry_run": True,
                "out_dir": out_dir, "manifest_path": None}

    # 2) pack（源码级混淆）
    enc_path = os.path.join(out_dir, stem + "_protected" + ext)
    argv = ["pack", src, "-o", enc_path, "--lang", lang,
            "--strings", "--rename", "--seed", "1", "--no-verify"]
    rc, out = run_cli(*argv)
    if rc != 0:
        return {"ok": False, "error": "pack 失败: " + out[-300:],
                "steps": steps}
    note("pack → %s" % enc_path)

    # 3) 编译验证（javac / Roslyn）
    from .verify import verify_clike_output
    status, detail = verify_clike_output(enc_path, lang)
    note("verify: %s %s" % (status, detail))
    if status == "FAIL":
        return {"ok": False, "error": "编译验证失败: " + detail,
                "steps": steps}

    # 4) licgate（许可证门禁源码生成）
    from .license import load_public_key_raw
    from .licgate import write_gate
    pub = load_public_key_raw(pub_path)
    gate_dir = os.path.join(out_dir, "gate")
    gw = write_gate(gate_dir, lang, pub, product=product)
    note("licgate → %s" % gw.get("path", gate_dir))

    # 5) harden（外部工具配置生成）
    tool = "proguard" if lang == "java" else "confuserex"
    from .harden import write_config
    cfg_path = os.path.join(out_dir, stem + "_" + tool + "."
                            + ("txt" if tool == "proguard" else "xml"))
    write_config(tool, enc_path, os.path.join(out_dir, "protected"), cfg_path)
    note("harden %s → %s" % (tool, cfg_path))

    # 6) .lic 签发（无 lic-wrap——Java/C# 无加密载荷，门禁靠 licgate）
    from .license import load_private_key, sign_license
    lic_id = "%s-%s" % (product, customer or "C1")
    lic_path = os.path.join(out_dir, stem + ext + ".lic")
    lic_text = sign_license(
        load_private_key(priv_path), product=product, expiry=expiry,
        license_id=lic_id,
        version=lic_version or 4)
    with open(lic_path, "w", encoding="utf-8") as f:
        f.write(lic_text)
    note(".lic → %s" % lic_path)

    # 7) DELIVERY_MANIFEST.json
    bad = _secret_entries(out_dir)
    if bad:
        return {"ok": False, "error": _secret_error(bad), "steps": steps}
    manifest_files = {}
    for root, _dirs, files in os.walk(out_dir):
        for fn in sorted(files):
            if fn in ("DELIVERY_MANIFEST.json", "DELIVERY_MANIFEST.sig"):
                continue
            p = os.path.join(root, fn)
            rel = os.path.relpath(p, out_dir).replace(os.sep, "/")
            if _is_secret_rel(rel):
                continue
            manifest_files[rel] = _sha256(p)
    manifest = {
        "product": product, "customer": customer,
        "license_id": lic_id, "lang": lang, "expiry": expiry,
        "files": manifest_files,
    }
    manifest_path = os.path.join(out_dir, "DELIVERY_MANIFEST.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        import json as _json
        _json.dump(manifest, f, ensure_ascii=False, indent=2)
    sig_path = sign_delivery_manifest(out_dir, manifest, priv_path)
    _okv, _vmsg = verify_delivery_manifest(out_dir, pub_path)
    if not _okv:
        return {"ok": False, "error": "交付清单签名自检失败: %s" % _vmsg,
                "steps": steps}
    note("manifest → %s（%d 文件）+ Ed25519 签名 %s"
         % (manifest_path, len(manifest_files), sig_path))
    note("ALL-DONE")

    return {"ok": True, "steps": steps, "out_dir": out_dir,
            "manifest_path": manifest_path,
            "manifest_sig": sig_path,
            "product": enc_path, "license": lic_path,
            "gate": gw.get("path", ""), "harden_cfg": cfg_path}
