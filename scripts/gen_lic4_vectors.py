# -*- coding: utf-8 -*-
"""生成 LIC4 / KRL 跨语言测试向量（S6.1）。

用法：python scripts/gen_lic4_vectors.py [输出路径]
默认输出 tests/fixtures/lic4_vectors.json，并同步写出 Rust 测试常量
apebox/crates/apebox-core/src/license_v4_vectors.rs。

使用 RFC 8032 test 1 / test 2 公知测试种子（非真实密钥）生成固定
Ed25519 密钥对；Python（apelock/license.py + apelock/krl.py）与 Rust
（license.rs / krl.rs）必须对向量逐字节一致。
"""
import base64
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from apelock import krl as kmod  # noqa: E402
from apelock.license import (_LIC4_FIELDS, _lic4_canonical,  # noqa: E402
                             kid_from_pubkey)

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import (  # noqa: E402
    Ed25519PrivateKey,
)

# RFC 8032 test 1 种子（许可证签名钥；公知测试向量，非机密）
SIGNER_SEED = bytes.fromhex(
    "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"  # noqa: secret
)
# RFC 8032 test 2 种子（离线根密钥，签 KRL；公知测试向量，非机密）
ROOT_SEED = bytes.fromhex(
    "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb"  # noqa: secret
)

BASE_FIELDS = {
    "format": "4", "product": "APP", "license_id": "L-1",
    "not_before": "2026-01-01", "expiry": "2030-01-01",
    "machine_fp": "", "features": "", "notes": "", "issued": "2026-12-19",
    "kid": "", "min_abx_version": "196608", "container_binding": "",
}


def hx(b):
    return b.hex()


def b64(b):
    return base64.b64encode(b).decode("ascii")


def keys(seed):
    priv = Ed25519PrivateKey.from_private_bytes(seed)
    pub = priv.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return priv, pub


def render_license(fields, sig):
    lines = ["# ApeLock License v4"]
    for k in _LIC4_FIELDS:
        lines.append("%s=%s" % (k, fields.get(k, "")))
    if fields.get("wrap_sig") == "1":
        lines.append("wrap_sig=1")
        lines.append("wrap=" + fields.get("wrap", ""))
    lines.append("signature=" + b64(sig))
    return "\n".join(lines) + "\n"


def sign_fields(priv, fields):
    raw = dict(BASE_FIELDS)
    raw.update(fields)
    msg = _lic4_canonical(raw)
    sig = priv.sign(msg)
    return {
        "fields": raw,
        "canonical": hx(msg),
        "signature": hx(sig),
        "text": render_license(raw, sig),
    }


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        ROOT, "tests", "fixtures", "lic4_vectors.json")
    priv, pub = keys(SIGNER_SEED)
    root_priv, root_pub = keys(ROOT_SEED)
    kid = kid_from_pubkey(pub)

    pos = sign_fields(priv, {"kid": kid})
    wrap_fields = {"kid": kid, "wrap_sig": "1", "wrap": "QUJDREVG"}
    pos_wrap = sign_fields(priv, wrap_fields)
    bound = sign_fields(priv, {
        "kid": kid,
        "container_binding": "00112233445566778899aabbccddeeff"
                             ":0102030405060708090a0b0c0d0e0f10",
    })
    # 负向：kid 与签名公钥不匹配（签名本身有效：kid 写成别的值后重签）
    neg_kid = sign_fields(priv, {"kid": "00" * 16})
    # 负向：非法 min_abx_version / container_binding（均有效签名）
    neg_min = sign_fields(priv, {"kid": kid, "min_abx_version": "abc"})
    neg_bind = sign_fields(priv, {"kid": kid, "container_binding": "zz"})
    # 负向：篡改文本（改 product，签名不变）
    tampered_text = pos["text"].replace("product=APP", "product=EVIL")

    # ---- KRL 向量 ----
    other_kid = "00112233445566778899aabbccddeeff"
    entries = [(kid, "2026-12-19", "compromised"),
               (other_kid, "2027-01-01", "retired")]
    krl_text = kmod.sign_krl(root_priv, entries, epoch=7,
                             issued_at="2026-12-19")
    krl_parsed = kmod.parse_krl(krl_text)
    krl_epoch1 = kmod.sign_krl(root_priv, entries, epoch=1,
                               issued_at="2026-12-19")
    krl_tampered = krl_text.replace("reason=compromised", "reason=other")
    # 乱序（把两条 key 行交换）与重复 key
    krl_lines = krl_text.splitlines()
    key_lines = [ln for ln in krl_lines if ln.startswith("key=")]
    rest = [ln for ln in krl_lines if not ln.startswith("key=")]
    # 保持 signature 在最后：把 key 行插回 issued_at 之后
    idx = rest.index([ln for ln in rest if ln.startswith("issued_at=")][0]) + 1
    krl_reordered = "\n".join(rest[:idx] + [key_lines[1], key_lines[0]]
                              + rest[idx:]) + "\n"
    krl_dup = "\n".join(rest[:idx] + [key_lines[0], key_lines[0]]
                        + rest[idx:]) + "\n"
    krl_unknown = krl_text.replace("issued_at=2026-12-19",
                                   "issued_at=2026-12-19\nextra=1")

    vectors = {
        "_comment": (
            "LIC4 / KRL cross-language vectors (S6.1). RFC 8032 test-1 "
            "signer key and test-2 root key (public, non-secret). Python "
            "golden: apelock/license.py + apelock/krl.py. Any byte change "
            "requires minor version bump per ABX_SPEC.md §7.9/§7.10."
        ),
        "spec_version": "4.0",
        "signer_key": {
            "seed": hx(SIGNER_SEED), "public_key": hx(pub), "kid": kid,
        },
        "root_key": {
            "seed": hx(ROOT_SEED), "public_key": hx(root_pub),
        },
        "kid_derivation": {
            "public_key": hx(pub),
            "kid_hex16": kid,
        },
        "positive": {
            "basic": pos,
            "with_wrap": pos_wrap,
            "container_bound": bound,
        },
        "negative": {
            "tampered_text": tampered_text,
            "kid_mismatch": neg_kid,
            "bad_min_abx_version": neg_min,
            "bad_container_binding": neg_bind,
        },
        "krl": {
            "epoch": 7,
            "text": krl_text,
            "canonical": hx(krl_parsed["message"]),
            "signature": hx(krl_parsed["signature"]),
            "entries": [[k, e, r] for k, e, r in krl_parsed["entries"]],
            "epoch1_text": krl_epoch1,
        },
        "krl_negative": {
            "tampered": krl_tampered,
            "reordered": krl_reordered,
            "duplicate": krl_dup,
            "unknown_field": krl_unknown,
            "wrong_root": "ff" * 32,
        },
    }
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(vectors, f, ensure_ascii=False, indent=2, sort_keys=True)
    print("WROTE %s" % out)

    rust_path = os.path.join(ROOT, "apebox", "crates", "apebox-core",
                             "src", "license_v4_vectors.rs")
    with open(rust_path, "w", encoding="utf-8") as f:
        f.write("// 由 scripts/gen_lic4_vectors.py 自动生成，勿手工编辑。\n")
        f.write("// 与 tests/fixtures/lic4_vectors.json 同源（S6.1 黄金向量）。\n")
        def cstr(s):
            return json.dumps(s)
        # test vector 语境（RFC 8032 公知公钥，非机密） → check_secrets 白名单
        f.write('pub const V4_PUB_KEY: &str = "%s";  // test vector\n' % hx(pub))
        f.write('pub const V4_KID: &str = "%s";\n' % kid)
        f.write("pub const V4_TEXT: &str = %s;\n" % cstr(pos["text"]))
        f.write('pub const V4_CANONICAL: &str = "%s";\n' % pos["canonical"])
        f.write('pub const V4_SIGNATURE: &str = "%s";\n' % pos["signature"])
        f.write("pub const V4_WRAP_TEXT: &str = %s;\n"
                % cstr(pos_wrap["text"]))
        f.write('pub const V4_WRAP_CANONICAL: &str = "%s";\n'
                % pos_wrap["canonical"])
        f.write('pub const V4_WRAP_SIGNATURE: &str = "%s";\n'
                % pos_wrap["signature"])
        f.write("pub const V4_BOUND_TEXT: &str = %s;\n"
                % cstr(bound["text"]))
        f.write("pub const V4_TAMPERED_TEXT: &str = %s;\n"
                % cstr(tampered_text))
        f.write("pub const V4_NEG_KID_TEXT: &str = %s;\n"
                % cstr(neg_kid["text"]))
        f.write("pub const V4_NEG_MIN_TEXT: &str = %s;\n"
                % cstr(neg_min["text"]))
        f.write("pub const V4_NEG_BIND_TEXT: &str = %s;\n"
                % cstr(neg_bind["text"]))
        f.write('pub const KRL_ROOT_PUB: &str = "%s";  // test vector\n'
                % hx(root_pub))
        f.write("pub const KRL_TEXT: &str = %s;\n" % cstr(krl_text))
        f.write('pub const KRL_CANONICAL: &str = "%s";\n'
                % hx(krl_parsed["message"]))
        f.write('pub const KRL_SIGNATURE: &str = "%s";\n'
                % hx(krl_parsed["signature"]))
        f.write("pub const KRL_TAMPERED: &str = %s;\n" % cstr(krl_tampered))
        f.write("pub const KRL_REORDERED: &str = %s;\n"
                % cstr(krl_reordered))
        f.write("pub const KRL_DUP: &str = %s;\n" % cstr(krl_dup))
        f.write("pub const KRL_EPOCH1: &str = %s;\n" % cstr(krl_epoch1))
    print("WROTE %s" % rust_path)
    print("kid=%s" % kid)


if __name__ == "__main__":
    main()
