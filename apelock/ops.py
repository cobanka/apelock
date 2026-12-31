# -*- coding: utf-8 -*-
"""授权运营台 CLI（批次 1 #3 MVP）：基于现有信任件的最小运营闭环。

    apelock ops issue --key K --product P --expiry E [--bind F] [--id L-x]
    apelock ops list    --lic-dir DIR          # 已签发清单+统计
    apelock ops revoke  --lic-dir DIR --id L-x [--out revoke.txt]
    apelock ops check   --lic FILE             # 验签+门禁只读检查

诚实边界：MVP 为文件型运营（无数据库/Web）；吊销表经 --revoke-file
在下次构建生效；统计来自 .lic 文件解析（不含运行计数）。
"""
import os
from .license import (check_license_gates, load_private_key, verify_license_text)


def cmd_issue(args) -> int:
    from .license import sign_license
    from .bcc import merge_bcc_features
    wrap = ""
    bind = getattr(args, "bind", "") or ""
    salt = getattr(args, "salt", "") or ""
    # v1.11.15 授权信封：--salt 给出且绑定了指纹时，把盐派生因子 X 装进
    # 指向该机器的信封（lic-wrap 构建的产物离此 .lic 不可解密）
    if salt and not bind:
        print("❌ --salt 需要 --bind：授权信封必须按目标机指纹封装")
        return 1
    if salt and bind:
        from .license import lic_wrap_encode, lic_wrap_secret
        from .rt import load_salt
        x = lic_wrap_secret(load_salt(salt))
        wrap = lic_wrap_encode(x, bind)
    lic = sign_license(load_private_key(args.key), product=args.product,
                       expiry=args.expiry, machine_fp=bind,
                       license_id=getattr(args, "id", "") or "",
                       not_before=getattr(args, "not_before", "") or "",
                       features=merge_bcc_features(
                           getattr(args, "features", "") or "",
                           getattr(args, "bcc_dir", "") or ""),
                       wrap=wrap,
                       version=getattr(args, "lic_version", 4) or 4)
    # v1.11.34 P1-4：不绑机许可证默认拒绝——构建端 --bind 后漏签 bind
    # 的 .lic 任意机器可跑。--any-machine 显式豁免。
    if not bind and not getattr(args, "any_machine", False):
        print("❌ 拒绝签发不绑机许可证：构建端 --bind 后漏签 bind 的 .lic"
              " 任意机器可跑。确认要签发不绑机许可证请加 --any-machine。")
        return 1
    lic_dir = getattr(args, "lic_dir", "lics") or "lics"
    os.makedirs(lic_dir, exist_ok=True)
    _lid = getattr(args, "id", "") or ""
    # v1.11.34 P2：--id 直接拼路径，"../" 可写到 lic_dir 之外
    if _lid and (".." in _lid or "/" in _lid or "\\" in _lid
                 or os.sep in _lid):
        print("❌ --id 含非法字符（路径分隔符/..）")
        return 1
    name = "%s.lic" % (_lid or
                       "license_%d" % int(time.time() * 1000))
    path = os.path.join(lic_dir, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(lic)
    print("issued:", path)
    if wrap:
        print("wrap: 授权信封已嵌入（绑定 %.16s…）；lic-wrap 产物离此 .lic 不可解密"
              % bind)
    return 0


def cmd_list(args) -> int:
    import glob
    rows = []
    for p in sorted(glob.glob(os.path.join(args.lic_dir, "*.lic"))):
        with open(p, encoding="utf-8") as f:
            text = f.read()
        fields = {}
        for line in text.splitlines():
            if "=" in line and not line.startswith(("#", "signature")):
                k, _, v = line.partition("=")
                fields[k] = v
        rows.append((os.path.basename(p), fields))
    print("%-24s %-14s %-12s %-12s %-8s %s"
          % ("文件", "产品", "ID", "到期", "绑定", "信封"))
    for name, f in rows:
        print("%-24s %-14s %-12s %-12s %-8s %s"
              % (name, f.get("product", ""), f.get("license_id", ""),
                 f.get("expiry", ""), f.get("machine_fp", "") or "-",
                 "是" if f.get("wrap") else "-"))
    print("共 %d 张" % len(rows))
    return 0


def cmd_revoke(args) -> int:
    import glob
    ids = set()
    for p in glob.glob(os.path.join(args.lic_dir, "*.lic")):
        with open(p, encoding="utf-8") as f:
            for line in f:
                if line.startswith("license_id="):
                    ids.add(line.partition("=")[2].strip())
    if args.id not in ids:
        print("❌ license_id 不存在于 lic-dir:", args.id)
        return 1
    out = args.out or "revoke.txt"
    existing = set()
    if os.path.exists(out):
        with open(out, encoding="utf-8") as f:
            existing = {l.strip() for l in f
                        if l.strip() and not l.startswith("#")}
    existing.add(args.id)
    with open(out, "w", encoding="utf-8") as f:
        f.write("# ApeLock revoke list (apelock ops revoke)\n")
        for i in sorted(existing):
            f.write(i + "\n")
    print("revoked →", out, "（构建时 --revoke-file %s 生效）" % out)
    return 0


def cmd_check(args) -> int:
    from .license import load_public_key_raw
    from .fingerprint import machine_fingerprint
    with open(args.lic, encoding="utf-8") as f:
        text = f.read()
    pub = load_public_key_raw(args.pubkey)
    ok, info = verify_license_text(pub, text)
    if not ok:
        print("❌ 验签失败:", info)
        return 1

    # v1.11.40：默认用本机真实指纹做门禁比对（旧实现默认用许可证自带
    # 指纹自证，等于只检查“证书和自己一致”，任何机器都能通过）。
    if getattr(args, "bound", False):
        fp = args.bind or info.get("machine_fp", "")
        fp_mode = "bound（仅格式检查）"
    else:
        fp = args.bind or machine_fingerprint("base")
        fp_mode = "current（本机真实指纹）"

    revoked, rev_src = _check_revoked_view(args)
    if revoked is None:
        return 2

    try:
        gate = check_license_gates(info, fp, args.product or "", revoked)
    except PermissionError as e:                 # CI 计数密钥/计数异常
        print("⚠️ 门禁: %s" % e)
        return 2
    print("✅ 有效" if gate is None else "⚠️ 门禁: %s" % gate)
    for k in ("product", "license_id", "expiry", "machine_fp", "features"):
        print("  %-12s %s" % (k, info.get(k, "")))
    print("  %-12s %s" % ("wrap", "是" if info.get("wrap") else "-"))
    print("  %-12s %s" % ("指纹模式", fp_mode))
    print("  %-12s %s" % ("吊销来源", rev_src))
    return 0 if gate is None else 2


def _check_revoked_view(args):
    """汇总吊销 ID：本地 --revoke-file + licserver /api/list。

    返回 (集合, 来源说明)；licserver 不可达且未 --offline 时返回 (None, "")。
    """
    revoked = set()
    src = []
    rf = getattr(args, "revoke_file", "") or ""
    if rf:
        if not os.path.isfile(rf):
            print("❌ 吊销清单不存在:", rf)
            return None, ""
        with open(rf, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if ln and not ln.startswith("#"):
                    revoked.add(ln.split()[0])
        src.append("file:" + rf)
    url = (getattr(args, "licserver", "") or "").rstrip("/")
    if url:
        if "://" not in url:
            url = "http://" + url
        try:
            import json as _js
            import urllib.request as _ur
            req = _ur.Request(url + "/api/list", method="GET", headers={
                "X-ApeLock-Token": getattr(args, "token", "") or ""})
            with _ur.urlopen(req, timeout=15) as r:
                data = _js.loads(r.read().decode("utf-8"))
            remote = set(data.get("revoked") or [])
            revoked |= remote
            src.append("licserver:%d" % len(remote))
        except Exception as e:                   # noqa: BLE001
            if not getattr(args, "offline", False):
                print("❌ licserver 吊销清单获取失败: %s（--offline 可降级）"
                      % e)
                return None, ""
            print("⚠️ licserver 不可达（--offline）：仅用本地吊销清单: %s" % e)
            src.append("licserver:unreachable")
    return revoked, "、".join(src) or "无"


def cmd_ci_keygen(args) -> int:
    """生成独立 CI 计数密钥（发给 CI 机器，不进 .lic/产物）。"""
    from .license import ci_key_generate
    path, hexkey = ci_key_generate(getattr(args, "out", "") or "")
    print("CI 计数密钥: %s" % path)
    print("  指纹(hex): %s" % hexkey[:16] + "…")
    print("  CI 机器设置: APELOCK_CI_KEY=<hex> 或把文件放到 ~/.apelock/ci_key.bin")
    return 0



import time  # noqa: E402  （cmd_issue 使用）


def cmd_challenge(args) -> int:
    """离线激活第一步：客户机打印挑战码（指纹 + 一次性 nonce）。"""
    import secrets
    from .fingerprint import machine_fingerprint
    nonce = secrets.token_hex(8)
    fp = machine_fingerprint("base")
    print("请把下面一行发给供应商：")
    print("APE-CHG fp=%s nonce=%s" % (fp, nonce))
    return 0


def cmd_activate(args) -> int:
    """离线激活第二步：供应商凭挑战码签发绑定许可证（nonce 记入 notes）。"""
    from .license import sign_license
    from .bcc import merge_bcc_features
    chg = args.challenge.strip()
    if not chg.startswith("APE-CHG"):
        return _activate_old(args)   # 兼容：直接给指纹
    parts = dict(kv.split("=", 1) for kv in chg.split()[1:] if "=" in kv)
    fp = parts.get("fp", "")
    wrap = ""
    salt_path = getattr(args, "salt", "") or ""
    if salt_path and fp:
        from .license import lic_wrap_encode, lic_wrap_secret
        from .rt import load_salt
        wrap = lic_wrap_encode(lic_wrap_secret(load_salt(salt_path)), fp)
    elif salt_path and not fp:
        print("❌ --salt 需要挑战码内含 fp")
        return 1
    lic = sign_license(load_private_key(args.key),
                       product=args.product or "app",
                       expiry=args.expiry or "",
                       machine_fp=fp,
                       license_id=getattr(args, "id", "") or "",
                       not_before=getattr(args, "not_before", "") or "",
                       features=merge_bcc_features(
                           getattr(args, "features", "") or "",
                           getattr(args, "bcc_dir", "") or ""),
                       notes="nonce=" + parts.get("nonce", ""),
                       wrap=wrap,
                       version=getattr(args, "lic_version", 4) or 4)
    lic_dir = getattr(args, "lic_dir", "lics") or "lics"
    os.makedirs(lic_dir, exist_ok=True)
    path = os.path.join(lic_dir,
                        (getattr(args, "id", "") or "act") + ".lic")
    with open(path, "w", encoding="utf-8") as f:
        f.write(lic)
    print("已签发激活许可证:", path)
    return 0


def _activate_old(args) -> int:
    import warnings
    warnings.warn("请使用 APE-CHG 挑战码格式（apelock ops challenge）")
    if not getattr(args, "bind", ""):
        args.bind = args.challenge.strip()
    return cmd_issue(args)
