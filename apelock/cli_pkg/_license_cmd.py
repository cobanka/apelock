# -*- coding: utf-8 -*-
"""``apelock license`` 子命令：许可证全生命周期
=============================================
    apelock license request   -o req.txt           # 无云：客户机出激活请求
    apelock license sign-req  req.txt --key ... -o L-1.lic
    apelock license install   L-1.lic --request req.txt --pubkey public.pem
    apelock license inspect   L-1.lic [--pubkey ...] [--json]
    apelock license verify    L-1.lic --pubkey ... [--dongle file:E:\\]
    apelock license dongle    probe|provision|bind|verify
    apelock license hwroot    probe|id|seal|unseal   # 硬件密钥根
    apelock license center    init|assets|status|info|serve
    apelock license usage     record|report|flush|apm|prune

设计原则：每个子命令只做一件事，输出既能给人看也能给脚本用（``--json``）。
"""

import json
import os

from apelock.cli_pkg._common import add_lic_version_arg
from apelock.cli_pkg._hwroot_cmd import build_hwroot_parser
from apelock.compat import subparsers


def _out(text: str = "") -> None:
    print(text)


def _fail(message: str) -> int:
    _out("❌ " + message)
    return 1


def _read_text(path: str, limit: int = 64 * 1024) -> str:
    if not os.path.isfile(path):
        raise ValueError("文件不存在: %s" % path)
    if os.path.getsize(path) > limit:
        raise ValueError("文件过大: %s" % path)
    with open(path, "r", encoding="utf-8-sig") as f:
        return f.read()


def _load_pub(path: str) -> bytes:
    from apelock.license import load_public_key_raw
    return load_public_key_raw(path)


def _policy_block(fields: dict) -> str:
    from apelock.license_policy import describe, summarize
    text = describe(summarize(fields))
    errors = summarize(fields).get("errors") or []
    if errors:
        text += "\n⚠️  策略问题: " + "；".join(errors)
    return text


# ================================================================ 无云激活

def cmd_license_request(args) -> int:
    from apelock.fingerprint import machine_fingerprint
    from apelock.license_offline import build_request

    fp = getattr(args, "fp", "") or machine_fingerprint(
        getattr(args, "fp_parts", "") or "base")
    dongle_id = ""
    volume = ""
    spec = getattr(args, "dongle", "") or ""
    if spec:
        from apelock.dongle import probe
        try:
            # product 必须与签发/校验侧一致：dongle_id 把 product 算进哈希，
            # 这里漏传会让「请求里的狗 ID」和「校验时的狗 ID」对不上。
            info = probe(spec, product=getattr(args, "product", "") or "APP")
        except Exception as exc:        # noqa: BLE001
            return _fail("硬件锁探测失败: %s" % exc)
        dongle_id = info.dongle_id
        volume = info.volume
    try:
        text = build_request(
            product=getattr(args, "product", "APP") or "APP",
            machine_fp=fp,
            fp_parts=getattr(args, "fp_parts", "") or "base",
            dongle=dongle_id,
            dongle_volume=volume,
            note=getattr(args, "note", "") or "",
        )
    except ValueError as exc:
        return _fail(str(exc))
    out = getattr(args, "output", "") or ""
    if out:
        dest = os.path.abspath(out)
        parent = os.path.dirname(dest)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(dest, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        _out("✅ 激活请求已写入: %s" % dest)
        _out("   把该文件发给供应商签发；全程无需联网。")
    else:
        _out(text)
    if dongle_id:
        _out("   硬件锁: %s…（卷 %s）" % (dongle_id[:8], volume or "-"))
    return 0


def _license_krl_problem(args, pub32, fields, now_date):
    """可选 KRL 吊销门禁（--krl/--krl-pubkey/--require-krl）。None=通过。"""
    from apelock import krl as _krl
    from apelock.license import kid_from_pubkey

    path = getattr(args, "krl", "") or ""
    if not path:
        if getattr(args, "require_krl", False):
            return "指定了 --require-krl 但未提供 --krl FILE"
        return None
    root_path = getattr(args, "krl_pubkey", "") or ""
    if not root_path:
        return "--krl 需要 --krl-pubkey FILE（KRL 根公钥）"
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            ktext = f.read()
        root = _load_pub(root_path)
    except Exception as exc:            # noqa: BLE001
        return "KRL 读取失败: %s" % exc
    ok, krl_obj = _krl.verify_krl(root, ktext)
    if not ok:
        return "KRL 校验失败: %s" % krl_obj
    err = _krl.check_krl_epoch(krl_obj)
    if err:
        return "KRL 校验失败: %s" % err
    kid = fields.get("kid") or kid_from_pubkey(pub32)
    today = now_date.isoformat() if now_date else _krl._today().isoformat()
    reason = _krl.revocation_reason(krl_obj, kid, today)
    if reason:
        return "签名密钥已被吊销（kid=%s reason=%s）" % (kid, reason)
    return None


def cmd_license_sign_req(args) -> int:
    from apelock.license import load_private_key
    from apelock.license_offline import parse_request, sign_response

    try:
        req_text = _read_text(args.request)
        req = parse_request(req_text)
    except ValueError as exc:
        return _fail("激活请求无效: %s" % exc)
    _out("激活请求: 产品=%s 指纹=%s… nonce=%s"
         % (req.get("product"), (req.get("machine_fp") or "")[:12],
            (req.get("nonce") or "")[:8]))
    try:
        lic = sign_response(
            load_private_key(args.key), req,
            license_id=getattr(args, "id", "") or "",
            expiry=getattr(args, "expiry", "") or "",
            not_before=getattr(args, "not_before", "") or "",
            features=getattr(args, "features", "") or "",
            notes=getattr(args, "notes", "") or "",
            version=getattr(args, "lic_version", 4) or 4,
        )
    except Exception as exc:            # noqa: BLE001
        return _fail("签发失败: %s" % exc)
    out = getattr(args, "output", "") or ""
    if not out:
        _out(lic)
        return 0
    from apelock.license_offline import write_license
    path = write_license(out, lic)
    _out("✅ 许可证已签发: %s" % path)
    from apelock.license import license_payload_without_sig
    fields, _msg, _sig = license_payload_without_sig(lic)
    _out(_policy_block(fields))
    return 0


def cmd_license_install(args) -> int:
    from apelock.license import verify_license_text
    from apelock.license_offline import install, read_license, write_license

    try:
        pub32 = _load_pub(args.pubkey)
    except Exception as exc:            # noqa: BLE001
        return _fail("读取公钥失败: %s" % exc)
    try:
        lic_text = read_license(args.lic)
    except (OSError, ValueError) as exc:
        return _fail(str(exc))

    if getattr(args, "request", ""):
        try:
            req_text = _read_text(args.request)
        except ValueError as exc:
            return _fail(str(exc))
        fields, err = install(lic_text, req_text, pub32)
    else:
        ok, payload = verify_license_text(pub32, lic_text)
        fields, err = (payload, None) if ok else (None, payload)
        if fields is not None:
            _out("⚠️  未提供 --request：只验签，未校验激活请求 nonce 绑定")
    if err:
        return _fail("安装失败: %s" % err)

    dest = getattr(args, "dest", "") or ""
    if dest:
        path = write_license(dest, lic_text)
        _out("✅ 许可证已安装: %s" % path)
    _out(_policy_block(fields))
    return 0


def cmd_license_inspect(args) -> int:
    from apelock.license_offline import inspect, read_license
    from apelock.license_policy import summarize

    try:
        lic_text = read_license(args.lic)
    except (OSError, ValueError) as exc:
        return _fail(str(exc))
    pub32 = b""
    if getattr(args, "pubkey", ""):
        try:
            pub32 = _load_pub(args.pubkey)
        except Exception as exc:        # noqa: BLE001
            return _fail("读取公钥失败: %s" % exc)
    fields, err = inspect(lic_text, pub32)
    if err:
        return _fail("许可证无效: %s" % err)
    summary = summarize(fields)
    summary["verified"] = bool(pub32)
    if getattr(args, "json", False):
        _out(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    if not pub32:
        _out("⚠️  未提供 --pubkey：以下内容未验签，仅供查看")
    _out(_policy_block(fields))
    return 0


def cmd_license_verify(args) -> int:
    from apelock.license import check_license_gates, verify_license_text
    from apelock.license_offline import read_license
    from apelock.license_policy import (check_binding, resolve_policy,
                                        summarize, validate_policy)
    from apelock.fingerprint import machine_fingerprint

    try:
        lic_text = read_license(args.lic)
    except (OSError, ValueError) as exc:
        return _fail(str(exc))
    try:
        pub32 = _load_pub(args.pubkey)
    except Exception as exc:            # noqa: BLE001
        return _fail("读取公钥失败: %s" % exc)

    ok, payload = verify_license_text(pub32, lic_text)
    if not ok:
        return _fail("验签失败: %s" % payload)
    fields = payload if isinstance(payload, dict) else {}
    policy = resolve_policy(fields)

    problems = list(validate_policy(policy))
    fp = getattr(args, "fp", "") or machine_fingerprint("base")
    if getattr(args, "bound", False):
        fp = ""                        # 只用证内指纹做格式检查
    now_date = None
    if getattr(args, "now", ""):
        import datetime
        try:
            now_date = datetime.datetime.strptime(
                args.now.strip(), "%Y-%m-%d").date()
        except ValueError:
            return _fail("--now 格式错误（须 YYYY-MM-DD）")
    gate = check_license_gates(fields, current_fp=fp,
                              product=getattr(args, "product", "") or "",
                              now_date=now_date)
    if gate:
        problems.append(gate)
    bind = check_binding(policy, fp) if fp else None
    if bind:
        problems.append(bind)
    krl_err = _license_krl_problem(args, pub32, fields, now_date)
    if krl_err:
        problems.append(krl_err)

    spec = getattr(args, "dongle", "") or ""
    if policy.get("dongle") or spec:
        from apelock.dongle import enforce
        dongle_err = enforce(fields, spec, pub32,
                             product=fields.get("product", ""))
        if dongle_err:
            problems.append(dongle_err)

    result = {"ok": not problems, "problems": problems,
              "policy": summarize(fields)}
    if getattr(args, "json", False):
        _out(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if not problems else 1
    _out(_policy_block(fields))
    if problems:
        _out("")
        for item in problems:
            _out("❌ " + item)
        return 1
    _out("")
    _out("✅ 许可证校验通过（签名/门禁/绑定/硬件锁）")
    return 0


# ================================================================ 硬件锁

def cmd_license_dongle(args) -> int:
    from apelock.dongle import DongleError, dongle_id, probe, provision_token, read_token
    from apelock.license import load_private_key

    action = getattr(args, "dongle_action", "") or "probe"
    spec = getattr(args, "spec", "") or ""

    if action == "provision":
        try:
            priv = load_private_key(args.key)
        except Exception as exc:        # noqa: BLE001
            return _fail("读取私钥失败: %s" % exc)
        try:
            info = provision_token(
                priv, args.dest,
                serial=getattr(args, "serial", "") or "",
                product=getattr(args, "product", "APP") or "APP",
                vendor=getattr(args, "vendor", "ApeLock") or "ApeLock",
                model=getattr(args, "model", "USB-TOKEN") or "USB-TOKEN")
        except Exception as exc:        # noqa: BLE001
            return _fail("生成令牌失败: %s" % exc)
        _out("✅ 硬件锁令牌已写入: %s" % info["path"])
        _out("   serial    : %s" % info["serial"])
        _out("   dongle_id : %s" % info["dongle_id"])
        _out("   把令牌放到只读 U 盘根目录，签发时用 "
             "`license request --dongle file:<盘符>` 采集卷序列号。")
        return 0

    if action == "bind":
        try:
            info = probe(spec, _load_pub(args.pubkey) if getattr(
                args, "pubkey", "") else b"", getattr(args, "product", "") or "")
        except DongleError as exc:
            return _fail(str(exc))
        feats = "dongle=%s" % info.dongle_id
        if info.volume:
            feats += ",dvol=%s" % info.volume
        if getattr(args, "json", False):
            _out(json.dumps({"dongle_id": info.dongle_id,
                             "volume": info.volume,
                             "features": feats,
                             "info": info.as_dict()},
                            ensure_ascii=False, indent=2, sort_keys=True))
        else:
            _out("硬件锁 : %s" % info.as_dict())
            _out("features: %s" % feats)
            _out("把上面的 features 交给签发方（或直接 `license request "
                 "--dongle %s`）。" % spec)
        return 0

    if action == "verify":
        try:
            fields = read_token(spec, _load_pub(args.pubkey) if getattr(
                args, "pubkey", "") else b"")
        except DongleError as exc:
            return _fail(str(exc))
        _out("✅ 令牌验签通过: serial=%s product=%s"
             % (fields.get("serial"), fields.get("product")))
        _out("   dongle_id : %s"
             % dongle_id(fields.get("serial", ""), fields.get("product", "")))
        return 0

    # probe（默认）
    try:
        info = probe(spec, _load_pub(args.pubkey) if getattr(
            args, "pubkey", "") else b"", getattr(args, "product", "") or "")
    except DongleError as exc:
        return _fail(str(exc))
    if getattr(args, "json", False):
        _out(json.dumps(info.as_dict(), ensure_ascii=False, indent=2,
                        sort_keys=True))
        return 0
    _out("✅ 已探测到硬件锁")
    for key, val in info.as_dict().items():
        _out("   %-10s: %s" % (key, val if val else "-"))
    return 0


# ================================================================ 授权中心

def cmd_license_center(args) -> int:
    from apelock import license_center as lc

    action = getattr(args, "center_action", "") or "status"
    center_dir = getattr(args, "dir", "") or "."

    if action == "init":
        try:
            cfg = lc.init_center(
                center_dir,
                product=getattr(args, "product", "APP") or "APP",
                host=getattr(args, "host", "0.0.0.0") or "0.0.0.0",
                port=int(getattr(args, "port", 8700) or 8700),
                force=bool(getattr(args, "force", False)),
                tls=not bool(getattr(args, "no_tls", False)))
        except Exception as exc:        # noqa: BLE001
            return _fail("初始化失败: %s" % exc)
        info = lc.public_info(cfg)
        _out("✅ 授权中心已初始化: %s" % info["dir"])
        _out("   监听   : %s（TLS: %s）" % (info["listen"],
                                            "是" if info["tls"] else "否"))
        _out("   产品   : %s" % info["product"])
        _out("   admin  : %s" % cfg.get("token", ""))
        _out("   client : %s" % cfg.get("client_token", ""))
        _out("")
        _out("⚠️  admin 令牌可签发/吊销，只交给运营负责人；client 令牌只用于"
             " validate/renew/usage，可下发给客户端。")
        _out("   下一步: apelock license center assets --dir %s" % info["dir"])
        return 0

    if action == "assets":
        try:
            cfg = lc.load_config(center_dir)
            files = lc.write_deploy_assets(center_dir, cfg)
        except Exception as exc:        # noqa: BLE001
            return _fail("生成部署资产失败: %s" % exc)
        _out("✅ 已生成部署资产 %d 个:" % len(files))
        for path in files:
            _out("   %s" % path)
        return 0

    if action == "rotate-token":
        try:
            res = lc.rotate_tokens(center_dir,
                                   which=getattr(args, "which", "all"))
        except Exception as exc:            # noqa: BLE001
            return _fail(str(exc))
        _out("✅ 已轮换令牌: %s" % ", ".join(res["changed"]))
        _out("   admin: %s | client: %s"
             % (res["token"], res["client_token"]))
        if res["tenant_tokens"]:
            _out("   租户令牌: %s" % ", ".join(res["tenant_tokens"]))
        return 0

    if action in ("backup", "restore"):
        try:
            if action == "backup":
                res = lc.store_backup(center_dir,
                                      getattr(args, "out", "") or "backup")
            else:
                res = lc.store_restore(center_dir,
                                       getattr(args, "src", "") or "backup")
        except Exception as exc:            # noqa: BLE001
            return _fail(str(exc))
        _out("✅ %s完成（backend=%s）"
             % ("备份" if action == "backup" else "恢复", res["backend"]))
        _out("   路径: %s" % (res.get("path") or res.get("restored")))
        return 0

    if action == "serve":
        try:
            cfg = lc.load_config(center_dir)
        except Exception as exc:        # noqa: BLE001
            return _fail(str(exc))
        try:
            lc.serve_center(cfg)
        except KeyboardInterrupt:
            return 0
        except Exception as exc:        # noqa: BLE001
            return _fail("授权中心启动失败: %s" % exc)
        return 0

    # status / info
    try:
        cfg = lc.load_config(center_dir)
    except Exception as exc:            # noqa: BLE001
        return _fail(str(exc))
    info = lc.public_info(cfg)
    if action == "info":
        if getattr(args, "json", False):
            _out(json.dumps(info, ensure_ascii=False, indent=2,
                            sort_keys=True))
            return 0
        for key, val in info.items():
            _out("%-12s: %s" % (key, val))
        return 0
    result = lc.status(cfg, timeout=int(getattr(args, "timeout", 5) or 5),
                       verify_tls=bool(getattr(args, "verify_tls", True)))
    result["config"] = info
    if getattr(args, "json", False):
        _out(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if result.get("ok") else 1
    _out("授权中心: %s" % info["url"])
    if not result.get("ok"):
        _out("❌ %s" % (result.get("error") or "不可达"))
        return 1
    listing = result.get("list") or {}
    _out("✅ 在线；已签发 %d 张，吊销 %d 条，审计链 %s"
         % (len(listing.get("issued") or []),
            len(listing.get("revoked") or []),
            "完整" if listing.get("chain_ok") else "异常"))
    return 0


# ================================================================ APM

def cmd_license_usage(args) -> int:
    from apelock import telemetry

    action = getattr(args, "usage_action", "") or "report"
    spool = getattr(args, "spool", "") or ""

    if action == "record":
        try:
            row = telemetry.record(
                getattr(args, "event", "") or "start",
                license_id=getattr(args, "license_id", "") or "",
                product=getattr(args, "product", "") or "",
                feature=getattr(args, "feature", "") or "",
                version=getattr(args, "version", "") or "",
                machine_fp=getattr(args, "fp", "") or "",
                salt=getattr(args, "salt", "") or "",
                spool_dir=spool,
                count=int(getattr(args, "count", 1) or 1))
        except Exception as exc:        # noqa: BLE001
            return _fail("埋点记录失败: %s" % exc)
        _out("✅ 已记录: %s" % json.dumps(row, ensure_ascii=False,
                                          sort_keys=True))
        return 0

    if action == "flush":
        try:
            result = telemetry.flush(
                getattr(args, "server", "") or "",
                token=getattr(args, "token", "") or "",
                spool_dir=spool,
                timeout=int(getattr(args, "timeout", 15) or 15),
                tls_ca=getattr(args, "tls_ca", "") or "",
                insecure=bool(getattr(args, "insecure", False)))
        except Exception as exc:        # noqa: BLE001
            return _fail("上报失败: %s" % exc)
        if not result.get("ok"):
            return _fail(result.get("error") or "上报失败")
        _out("✅ 已上报 %d 条（清理 %d 个 spool 文件）"
             % (result.get("sent", 0), result.get("files", 0)))
        return 0

    if action == "prune":
        removed = telemetry.prune(
            spool, keep_days=int(getattr(args, "keep_days", 90) or 90))
        _out("✅ 已清理 %d 个过期 spool 文件" % len(removed))
        for path in removed:
            _out("   %s" % path)
        return 0

    if action == "apm":
        center_dir = getattr(args, "dir", "") or ""
        state_dir = ""
        revoke_file = ""
        if center_dir:
            # --dir 指向中心目录时自动解析 state/ 与吊销表
            if os.path.isfile(os.path.join(center_dir, "center.json")):
                from apelock import license_center as lc
                try:
                    cfg = lc.load_config(center_dir)
                except Exception as exc:    # noqa: BLE001
                    return _fail(str(exc))
                state_dir = cfg.get("state_dir") or ""
                revoke_file = cfg.get("revoke_file") or ""
            else:
                state_dir = center_dir
        report = telemetry.apm_report(
            state_dir=state_dir,
            spool_dir=spool,
            revoke_file=revoke_file,
            include_spool=not bool(getattr(args, "no_spool", False)))
        if getattr(args, "json", False):
            _out(json.dumps(report, ensure_ascii=False, indent=2,
                            sort_keys=True))
            return 0
        _out(telemetry.render_report(report))
        return 0

    # report（默认：本地 spool 聚合）
    stats = telemetry.aggregate(telemetry.iter_events(spool))
    if getattr(args, "json", False):
        _out(json.dumps(stats, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    _out("本地埋点聚合  %s" % telemetry.spool_home(spool))
    _out("=" * 46)
    _out("总量     : %d" % stats["total"])
    _out("许可证   : %d   机器: %d" % (stats["licenses"], stats["machines"]))
    _out("区间     : %s ~ %s" % (stats["first_day"] or "-",
                                  stats["last_day"] or "-"))
    for key, val in sorted(stats["by_event"].items()):
        _out("  %-12s %d" % (key, val))
    if stats["by_feature"]:
        _out("功能采用 :")
        for key, val in sorted(stats["by_feature"].items(),
                               key=lambda kv: -kv[1])[:10]:
            _out("  %-12s %d" % (key, val))
    return 0


# ================================================================ 解析器

def build_license_parser(p) -> None:
    """把 license 子命令组挂到给定 parser 上（供 _main_parser 调用）。"""
    sub = subparsers(p, dest="license_cmd", required=True)

    pr = sub.add_parser("request", help="无云激活：生成 APELOCK-REQ1 请求")
    pr.add_argument("-o", "--output", default="", metavar="FILE",
                    help="写入文件（默认打印到终端）")
    pr.add_argument("--product", default="APP")
    pr.add_argument("--fp", default="", help="手工指定机器指纹（默认自动）")
    pr.add_argument("--fp-parts", default="base", metavar="PARTS",
                    help="指纹组件 base[,disk,ip,domain,guid]")
    pr.add_argument("--dongle", default="", metavar="SPEC",
                    help="硬件锁规格（file:/media/usb / cmd:... / pkcs11:... / "
                         "hwroot[:tpm2|dpapi|keychain]），"
                         "给出时把 dongle_id 与卷序列号写进请求")
    pr.add_argument("--note", default="")
    pr.set_defaults(func=cmd_license_request)

    ps = sub.add_parser("sign-req", help="供应商：按激活请求签发许可证")
    ps.add_argument("request", metavar="REQ")
    ps.add_argument("--key", required=True, metavar="PEM")
    ps.add_argument("-o", "--output", default="", metavar="FILE")
    ps.add_argument("--id", default="", help="license_id（吊销/续期追踪）")
    ps.add_argument("--expiry", default="", metavar="YYYY-MM-DD")
    ps.add_argument("--not-before", default="", metavar="YYYY-MM-DD")
    ps.add_argument("--features", default="",
                    help="功能授权，如 kind=soft,seats=3,report=10")
    ps.add_argument("--notes", default="")
    add_lic_version_arg(ps)
    ps.set_defaults(func=cmd_license_sign_req)

    pi = sub.add_parser("install", help="客户机：验签并安装许可证")
    pi.add_argument("lic", metavar="LIC")
    pi.add_argument("--pubkey", required=True, metavar="PEM")
    pi.add_argument("--request", default="", metavar="REQ",
                    help="激活请求；给出时校验 nonce 绑定（推荐）")
    pi.add_argument("--dest", default="", metavar="FILE",
                    help="安装到指定路径（0600 原子写）")
    pi.set_defaults(func=cmd_license_install)

    pn = sub.add_parser("inspect", help="查看许可证策略（可选验签）")
    pn.add_argument("lic", metavar="LIC")
    pn.add_argument("--pubkey", default="", metavar="PEM")
    pn.add_argument("--json", action="store_true")
    pn.set_defaults(func=cmd_license_inspect)

    pv = sub.add_parser("verify", help="完整校验：签名/门禁/席位/硬件锁")
    pv.add_argument("lic", metavar="LIC")
    pv.add_argument("--pubkey", required=True, metavar="PEM")
    pv.add_argument("--product", default="")
    pv.add_argument("--fp", default="", help="覆盖本机指纹（默认自动）")
    pv.add_argument("--bound", action="store_true",
                    help="只用证内指纹做格式检查（构建机验客户证）")
    pv.add_argument("--now", default="", metavar="YYYY-MM-DD",
                    help="覆盖校验日期（测试/复现过期场景）")
    pv.add_argument("--dongle", default="", metavar="SPEC")
    pv.add_argument("--krl", default="", metavar="FILE",
                    help="KRL v1 吊销清单（需同时给 --krl-pubkey）")
    pv.add_argument("--krl-pubkey", default="", metavar="PEM",
                    dest="krl_pubkey", help="KRL 离线根公钥")
    pv.add_argument("--require-krl", action="store_true", dest="require_krl",
                    help="缺少 --krl 时直接拒绝")
    pv.add_argument("--json", action="store_true")
    pv.set_defaults(func=cmd_license_verify)

    pd = sub.add_parser("dongle", help="硬件锁：probe/provision/bind/verify")
    pd_sub = subparsers(pd, dest="dongle_action", required=True)
    dp = pd_sub.add_parser("probe", help="探测硬件锁")
    dp.add_argument("--spec", required=True, metavar="SPEC")
    dp.add_argument("--pubkey", default="", metavar="PEM",
                    help="file 令牌验签公钥")
    dp.add_argument("--product", default="")
    dp.add_argument("--json", action="store_true")
    dp.set_defaults(func=cmd_license_dongle)
    dv = pd_sub.add_parser("provision", help="供应商：生成签名令牌")
    dv.add_argument("--key", required=True, metavar="PEM")
    dv.add_argument("--dest", required=True, metavar="DIR|FILE")
    dv.add_argument("--serial", default="")
    dv.add_argument("--product", default="APP")
    dv.add_argument("--vendor", default="ApeLock")
    dv.add_argument("--model", default="USB-TOKEN")
    dv.set_defaults(func=cmd_license_dongle)
    db = pd_sub.add_parser("bind", help="输出绑定用的 features 片段")
    db.add_argument("--spec", required=True, metavar="SPEC")
    db.add_argument("--pubkey", default="", metavar="PEM")
    db.add_argument("--product", default="")
    db.add_argument("--json", action="store_true")
    db.set_defaults(func=cmd_license_dongle)
    dvv = pd_sub.add_parser("verify", help="校验签名令牌")
    dvv.add_argument("--spec", required=True, metavar="SPEC")
    dvv.add_argument("--pubkey", required=True, metavar="PEM")
    dvv.set_defaults(func=cmd_license_dongle)

    ph = sub.add_parser("hwroot", help="硬件密钥根：probe/id/seal/unseal")
    build_hwroot_parser(ph)

    pc = sub.add_parser("center", help="私有化授权中心：init/assets/status/serve")
    pc_sub = subparsers(pc, dest="center_action", required=True)
    ci = pc_sub.add_parser("init", help="初始化中心（密钥/令牌/状态/TLS）")
    ci.add_argument("--dir", default=".", metavar="DIR")
    ci.add_argument("--product", default="APP")
    ci.add_argument("--host", default="0.0.0.0")
    ci.add_argument("--port", type=int, default=8700)
    ci.add_argument("--force", action="store_true",
                    help="重写配置并轮换令牌（旧令牌立即失效）")
    ci.add_argument("--no-tls", dest="no_tls", action="store_true",
                    help="不生成 TLS 证书（仅限反代已终止 TLS 的场景）")
    ci.set_defaults(func=cmd_license_center)
    ca = pc_sub.add_parser("assets", help="生成 systemd/docker/nginx 交付资产")
    ca.add_argument("--dir", default=".", metavar="DIR")
    ca.set_defaults(func=cmd_license_center)
    cr = pc_sub.add_parser("rotate-token", help="轮换 admin/client/租户令牌")
    cr.add_argument("--dir", default=".", metavar="DIR")
    cr.add_argument("--which", default="all", choices=("all", "admin",
                                                       "client", "tenant"))
    cr.set_defaults(func=cmd_license_center)
    cb = pc_sub.add_parser("backup", help="备份授权状态")
    cb.add_argument("--dir", default=".", metavar="DIR")
    cb.add_argument("--out", required=True, metavar="PATH")
    cb.set_defaults(func=cmd_license_center)
    crs = pc_sub.add_parser("restore", help="从备份恢复授权状态")
    crs.add_argument("--dir", default=".", metavar="DIR")
    crs.add_argument("--src", required=True, metavar="PATH")
    crs.set_defaults(func=cmd_license_center)
    cs = pc_sub.add_parser("status", help="探活 + 清单摘要")
    cs.add_argument("--dir", default=".", metavar="DIR")
    cs.add_argument("--timeout", type=int, default=5)
    cs.add_argument("--verify-tls", dest="verify_tls", action="store_true",
                    default=True, help="校验证书（默认开启；旧别名）")
    cs.add_argument("--insecure", dest="verify_tls", action="store_false",
                    help="跳过 TLS 校验（仅限自签证书调试）")
    cs.add_argument("--json", action="store_true")
    cs.set_defaults(func=cmd_license_center)
    cif = pc_sub.add_parser("info", help="查看中心配置（令牌脱敏）")
    cif.add_argument("--dir", default=".", metavar="DIR")
    cif.add_argument("--json", action="store_true")
    cif.set_defaults(func=cmd_license_center)
    cse = pc_sub.add_parser("serve", help="按配置启动中心")
    cse.add_argument("--dir", default=".", metavar="DIR")
    cse.set_defaults(func=cmd_license_center)

    pu = sub.add_parser("usage", help="APM：record/report/flush/apm/prune")
    pu_sub = subparsers(pu, dest="usage_action", required=True)
    ur = pu_sub.add_parser("record", help="记录一条埋点")
    ur.add_argument("--event", default="start",
                    choices=["start", "heartbeat", "feature", "error",
                             "activate", "renew", "revoke"])
    ur.add_argument("--license-id", dest="license_id", default="")
    ur.add_argument("--product", default="")
    ur.add_argument("--feature", default="")
    ur.add_argument("--version", default="")
    ur.add_argument("--fp", default="", help="机器指纹（会加盐哈希后存储）")
    ur.add_argument("--salt", default="", help="哈希盐（部署方持有）")
    ur.add_argument("--count", type=int, default=1)
    ur.add_argument("--spool", default="", metavar="DIR")
    ur.set_defaults(func=cmd_license_usage)
    up = pu_sub.add_parser("report", help="本地 spool 聚合")
    up.add_argument("--spool", default="", metavar="DIR")
    up.add_argument("--json", action="store_true")
    up.set_defaults(func=cmd_license_usage)
    uf = pu_sub.add_parser("flush", help="上报到授权中心 /api/usage")
    uf.add_argument("--server", required=True, metavar="URL")
    uf.add_argument("--token", default="")
    uf.add_argument("--spool", default="", metavar="DIR")
    uf.add_argument("--timeout", type=int, default=15)
    uf.add_argument("--tls-ca", dest="tls_ca", default="", metavar="PEM",
                    help="授权中心 CA 证书（自签场景）")
    uf.add_argument("--insecure", action="store_true",
                    help="跳过 TLS 校验（仅内网自签、明确知晓风险时）")
    uf.set_defaults(func=cmd_license_usage)
    ua = pu_sub.add_parser("apm", help="运营闭环报表（签发/活跃/采用/流失）")
    ua.add_argument("--dir", default="", metavar="DIR",
                    help="授权中心目录（读 state/issued.jsonl 与 usage.jsonl）")
    ua.add_argument("--spool", default="", metavar="DIR")
    ua.add_argument("--no-spool", dest="no_spool", action="store_true")
    ua.add_argument("--json", action="store_true")
    ua.set_defaults(func=cmd_license_usage)
    upr = pu_sub.add_parser("prune", help="清理过期 spool 文件")
    upr.add_argument("--spool", default="", metavar="DIR")
    upr.add_argument("--keep-days", dest="keep_days", type=int, default=90)
    upr.set_defaults(func=cmd_license_usage)

    # S3.3：keygen/issue/ops/server/gate 薄封装（附录 A 映射；
    # 具体注册在 _core_routes，本文件不继续膨胀）。
    from apelock.cli_pkg._core_routes import add_license_routers
    add_license_routers(sub)
