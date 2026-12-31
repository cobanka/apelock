# -*- coding: utf-8 -*-
"""``apelock license hwroot``：硬件密钥根 / 远程证明 / SE helper

    apelock license hwroot probe  [--provider auto] [--json]
    apelock license hwroot id     [--provider auto]
    apelock license hwroot seal   --in secret.bin -o sealed.json [--context X]
    apelock license hwroot unseal sealed.json -o secret.bin [--context X]
    apelock license hwroot attest --pcr 0,1,2 -o quote.json [--nonce HEX]
    apelock license hwroot verify quote.json --pcr-spec 0:HEX|1:HEX \
        --akhash HEX --nonce HEX
    apelock license hwroot derive --in seed.bin --product APP [--tenant T]
    apelock license hwroot helper --helper CMD --op probe|generate|unseal|attest

用途：把许可证/资源密钥绑定到本机硬件，并用 PCR quote 证明启动状态。
``verify`` 失败一律退出 1；不存在「证明不可用就放行」的模式。
"""

import json
import os
import shlex

from apelock import hwroot, hwroot_attest, hwroot_keys, se_helper
from apelock.compat import subparsers


def _out(text: str = "") -> None:
    print(text)


def _fail(message: str) -> int:
    _out("❌ " + message)
    return 1


def _hex_arg(value: str, name: str) -> bytes:
    try:
        return bytes.fromhex((value or "").strip())
    except ValueError:
        raise hwroot.HwRootError("%s 必须是 hex 字符串" % name)


def cmd_license_hwroot(args) -> int:
    action = getattr(args, "hwroot_action", "")
    provider = getattr(args, "provider", "auto")
    try:
        if action == "probe":
            rows = hwroot.probe_all()
            if getattr(args, "json", False):
                _out(json.dumps(rows, ensure_ascii=False, indent=2,
                                sort_keys=True))
            else:
                _out(hwroot.render_probe(rows))
            return 0
        if action == "id":
            _out(hwroot.identity(provider))
            return 0
        if action == "seal":
            with open(args.input, "rb") as f:
                secret = f.read()
            blob = hwroot.seal(secret, context=args.context,
                               provider=provider)
            text = hwroot.blob_to_json(blob)
            if args.output:
                _atomic_write(args.output, text)
                _out("✅ 已密封 → %s（provider=%s, hwid=%s）"
                     % (args.output, blob["provider"], blob["hwid"][:16]))
            else:
                _out(text)
            return 0
        if action == "unseal":
            with open(args.blob, "r", encoding="utf-8") as f:
                blob = hwroot.blob_from_json(f.read())
            data = hwroot.unseal(blob, context=args.context)
            if args.output:
                _atomic_write(args.output, data, binary=True)
                _out("✅ 已解封 → %s（%d 字节）" % (args.output, len(data)))
            else:
                os.write(1, data + b"\n")
            return 0
        if action == "attest":
            nonce = _hex_arg(args.nonce, "nonce") if args.nonce else os.urandom(16)
            pcrs = [x.strip() for x in args.pcrs.split(",") if x.strip()]
            quote = hwroot_attest.attest(
                pcrs=pcrs, nonce=nonce, context=args.context,
                provider=args.provider or "tpm2")
            text = hwroot_attest.quote_to_json(quote)
            if args.output:
                _atomic_write(args.output, text)
            _out("✅ quote 已生成（nonce=%s, akhash=%s%s）"
                 % (quote["nonce"], quote["akhash"][:16],
                    "，写入 %s" % args.output if args.output else ""))
            if not args.output:
                _out(text)
            return 0
        if action == "verify":
            with open(args.quote, "r", encoding="utf-8") as f:
                quote = hwroot_attest.quote_from_json(f.read())
            result = hwroot_attest.verify_quote(
                quote, args.pcr_spec, akhash=args.akhash,
                nonce=_hex_arg(args.nonce, "nonce"))
            _out("✅ quote 验签通过：PCR %s"
                 % ", ".join(str(k) for k in sorted(result["pcrs"])))
            return 0
        if action == "derive":
            with open(args.input, "rb") as f:
                seed = f.read()
            info = hwroot_keys.derive_session(
                seed, args.product, args.tenant or "default",
                _hex_arg(args.nonce, "nonce"), int(args.length))
            out = {"path": info["path"], "fingerprint": info["fingerprint"],
                   "length": int(args.length)}
            if args.show_key:
                out["key"] = info["key"].hex()
            _out(json.dumps(out, ensure_ascii=False, sort_keys=True, indent=2))
            return 0
        if action == "helper":
            data = b""
            if getattr(args, "input", ""):
                with open(args.input, "rb") as f:
                    data = f.read()
            result = se_helper.call_helper(
                shlex.split(args.helper), args.op, context=args.context,
                challenge=_hex_arg(args.nonce, "nonce"), data=data)
            _out(json.dumps(result, ensure_ascii=False, sort_keys=True,
                            indent=2))
            _out(se_helper.describe_boundary())
            return 0
        return _fail("未知 hwroot 动作：%r" % action)
    except (hwroot.HwRootError, hwroot_keys.KeyHierarchyError,
            se_helper.HelperError, OSError, ValueError) as exc:
        return _fail(str(exc))


def _atomic_write(path: str, data, binary: bool = False) -> None:
    tmp = path + ".tmp"
    mode = "wb" if binary else "w"
    kwargs = {} if binary else {"encoding": "utf-8", "newline": "\n"}
    with open(tmp, mode, **kwargs) as f:
        f.write(data)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def build_hwroot_parser(p) -> None:
    """把 hwroot 子命令组挂到 ``license`` 的 subparsers 上。"""
    sub = subparsers(p, dest="hwroot_action", required=True)

    pp = sub.add_parser("probe", help="探测可用 backend（TPM/DPAPI/Keychain）")
    pp.add_argument("--provider", default="auto")
    pp.add_argument("--json", action="store_true")
    pp.set_defaults(func=cmd_license_hwroot)

    pi = sub.add_parser("id", help="输出硬件身份（sha256）")
    pi.add_argument("--provider", default="auto")
    pi.set_defaults(func=cmd_license_hwroot)

    ps = sub.add_parser("seal", help="把密钥密封到硬件（产物仅本机可解）")
    ps.add_argument("--in", dest="input", required=True, metavar="FILE")
    ps.add_argument("-o", "--output", default="", metavar="FILE")
    ps.add_argument("--context", default="apelock")
    ps.add_argument("--provider", default="auto")
    ps.set_defaults(func=cmd_license_hwroot)

    pu = sub.add_parser("unseal", help="在本机解封")
    pu.add_argument("blob", metavar="SEALED_JSON")
    pu.add_argument("-o", "--output", default="", metavar="FILE")
    pu.add_argument("--context", default="apelock")
    pu.set_defaults(func=cmd_license_hwroot)

    pa = sub.add_parser("attest", help="生成 TPM2 PCR quote（v1.11.81）")
    pa.add_argument("--pcr", dest="pcrs", default="0,1,2,3,4,5,6,7",
                    metavar="0,1,2", help="逗号分隔的 PCR 序号")
    pa.add_argument("--nonce", default="", metavar="HEX",
                    help="挑战值；留空则现场生成随机 nonce（输出会显示）")
    pa.add_argument("--context", default="apelock")
    pa.add_argument("--provider", default="tpm2")
    pa.add_argument("-o", "--output", default="", metavar="FILE")
    pa.set_defaults(func=cmd_license_hwroot)

    pv = sub.add_parser("verify", help="按许可证 PCR/akhash 验 quote（失败即拒）")
    pv.add_argument("quote", metavar="QUOTE_JSON")
    pv.add_argument("--pcr-spec", required=True, metavar="0:HEX|1:HEX")
    pv.add_argument("--akhash", required=True, metavar="HEX")
    pv.add_argument("--nonce", required=True, metavar="HEX")
    pv.set_defaults(func=cmd_license_hwroot)

    pd = sub.add_parser("derive", help="从硬件根 seed 派生产品/租户/会话密钥")
    pd.add_argument("--in", dest="input", required=True, metavar="SEED_FILE")
    pd.add_argument("--product", required=True)
    pd.add_argument("--tenant", default="default")
    pd.add_argument("--nonce", default="", metavar="HEX")
    pd.add_argument("--length", default="32")
    pd.add_argument("--show-key", action="store_true",
                    help="输出派生密钥 hex（默认只输出指纹）")
    pd.set_defaults(func=cmd_license_hwroot)

    ph = sub.add_parser("helper", help="调用自带 Secure Enclave helper")
    ph.add_argument("--helper", required=True, metavar="CMD",
                    help="外部签名 helper 命令（密钥只经 stdin 传递）")
    ph.add_argument("--op", required=True, choices=se_helper.OPS)
    ph.add_argument("--in", dest="input", default="", metavar="FILE")
    ph.add_argument("--nonce", default="", metavar="HEX")
    ph.add_argument("--context", default="apelock")
    ph.set_defaults(func=cmd_license_hwroot)
