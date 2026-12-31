# -*- coding: utf-8 -*-
"""生成 ABX v3 跨语言测试向量（S4.1）。

用法：python scripts/gen_abx_v3_vectors.py [输出路径]
默认输出 tests/fixtures/abx_v3_vectors.json。

使用 RFC 8032 test 1 的公知测试种子生成固定 Ed25519 密钥对（非真实密钥），
产出一组最小合法 v3 容器的逐段 hex、kid 派生、签名摘要与签名，以及负向
用例。Python（apelock/abx_v3.py）与 Rust（container_v3.rs）必须对该向量
逐字节一致。需要 cryptography 仅用于签发测试签名。
"""
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from apelock import abx_v3 as v3  # noqa: E402

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import (  # noqa: E402
    Ed25519PrivateKey,
)

# RFC 8032 test 1 种子（公知测试向量，非真实密钥）  # noqa: secret
TEST_SEED = bytes.fromhex(
    "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"  # noqa: secret
)  # RFC 8032 公知测试种子，非机密
CONTAINER_ID = bytes.fromhex("00112233445566778899aabbccddeeff")
BUILD_ID = bytes.fromhex("0102030405060708090a0b0c0d0e0f10")
CREATED_AT = 1700000000


def hx(b):
    return b.hex()


def make_keys():
    priv = Ed25519PrivateKey.from_private_bytes(TEST_SEED)
    pub = priv.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return priv, pub


def make_manifest(pub, policy_override=None, extra_field=False):
    kid = v3.kid_from_pubkey(pub)
    files = [{
        "path": "app.py",
        "plain_size": 12,
        "plain_sha256": hashlib.sha256(b"print('ok')\n").digest(),
        "cipher_suite": v3.SUITE_PLAIN,
        "seed": b"\x00" * 32,
        "nonce": b"\x00" * 16,
        "tag": b"\x00" * 32,
        "chunk_size": 0,
        "compress": 0,
        "cipher_len": 12,
    }]
    assets = []
    runtime = {
        "os": 2, "arch": 1, "py_abi_min": 0x0306, "py_abi_max": 0x030e,
        "runtime_pack_id": "rt-py-std",
        "runtime_pack_sha256": hashlib.sha256(b"runtime").digest(),
    }
    license_fields = {
        "product": "APP", "license_id": "APP-C1", "bind_flags": 0,
        "feature_bits": 1, "min_abx_version": 0x030000,
    }
    policy = {
        "require_signature": 1, "allow_unsigned": 0, "min_version": 0x030000,
        "epoch": 1, "protect_flags": 0,
    }
    if policy_override:
        policy.update(policy_override)
    sig_val = v3.tlv(0x0099, b"cert-placeholder") if extra_field else b""
    manifest = v3.build_manifest(
        3, CONTAINER_ID, BUILD_ID, CREATED_AT,
        "app.py", 1, [], runtime, files, assets, license_fields, policy,
        signature=sig_val)
    return manifest, kid


def build_one(priv, pub, tamper_policy=None, extra_field=False):
    manifest, kid = make_manifest(pub, tamper_policy, extra_field)
    payload = b"print('ok')\n"
    header = v3.build_header(
        CONTAINER_ID, CREATED_AT, kid,
        v3.FL_SIGNED, v3.SUITE_PLAIN, len(manifest), len(payload))
    digest = v3.signing_digest(header, manifest, kid)
    signature = priv.sign(digest)
    sig_block = v3.build_apexsig2(kid, pub, signature)
    container = v3.build_container(header, manifest, payload, sig_block)
    return {
        "header": hx(header),
        "manifest": hx(manifest),
        "payload": hx(payload),
        "signing_digest": hx(digest),
        "signature": hx(signature),
        "apexsig2": hx(sig_block),
        "container": hx(container),
        "kid": hx(kid),
    }


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        ROOT, "tests", "fixtures", "abx_v3_vectors.json")
    priv, pub = make_keys()
    pos = build_one(priv, pub)
    vectors = {
        "_comment": (
            "ABX v3 cross-language vectors (S4.1). RFC 8032 test-1 key "
            "(public, non-secret). Python golden: apelock/abx_v3.py. "
            "Any byte change requires minor version bump per ABX_SPEC.md §7.8.6."
        ),
        "spec_version": "3.0",
        "test_key": {
            "seed": hx(TEST_SEED),
            "public_key": hx(pub),
            "kid": hx(v3.kid_from_pubkey(pub)),
        },
        "kid_derivation": {
            "public_key": hx(pub),
            "sha256_public": hx(hashlib.sha256(pub).digest()),
            "kid_hex16": hx(v3.kid_from_pubkey(pub)),
        },
        "positive": pos,
        "negative": {
            "tampered_policy": build_one(priv, pub, tamper_policy={
                "require_signature": 0}),
            "unknown_kid": build_one(priv, pub).copy(),
            "noncanonical_extra_field": build_one(priv, pub, extra_field=True),
        },
        "legacy": {
            "apexsig1_magic": hx(v3.SIG_V1_MAGIC),
            "apexsig1_trailer_len": 105,
        },
    }
    # unknown_kid 场景：把容器中的 kid 替换成未知值（签名摘要随之改变，
    # 保持签名字节不变 → 验签必然失败且 kid 不在信任环）
    unknown = bytearray(bytes.fromhex(vectors["negative"]["unknown_kid"]["container"]))
    unknown_kid = bytes.fromhex("deadbeefdeadbeefdeadbeefdeadbeef")
    unknown[44:60] = unknown_kid  # Header.signer_kid
    sig_idx = unknown.rfind(v3.SIG_MAGIC)
    unknown[sig_idx + 9:sig_idx + 25] = unknown_kid  # APEXSIG2.kid
    vectors["negative"]["unknown_kid"]["container"] = hx(bytes(unknown))
    vectors["negative"]["unknown_kid"]["expected_kid"] = hx(unknown_kid)

    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(vectors, f, ensure_ascii=False, indent=2, sort_keys=True)
    print("WROTE %s" % out)

    # 同步产出 Rust 侧测试常量（零依赖，Rust 无 JSON 解析器），
    # 使 Python 向量成为唯一真源，两端对拍不靠手工维护常量。
    rust_path = os.path.join(ROOT, "apebox", "crates", "apebox-core",
                             "src", "container_v3_vectors.rs")
    with open(rust_path, "w", encoding="utf-8") as f:
        f.write("// 由 scripts/gen_abx_v3_vectors.py 自动生成，勿手工编辑。\n")
        f.write("// 与 tests/fixtures/abx_v3_vectors.json 同源（S4.1 黄金向量）。\n")
        # test vector 语境（RFC 8032 公知公钥，非机密）→ 命中 check_secrets 白名单
        f.write('pub const VEC_PUB: &str = "%s";  // test vector (RFC 8032public key)\n'
                % vectors["test_key"]["public_key"])
        f.write('pub const VEC_KID: &str = "%s";\n' % vectors["test_key"]["kid"])
        f.write('pub const VEC_HEADER: &str = "%s";\n' % pos["header"])
        f.write('pub const VEC_MANIFEST: &str = "%s";\n' % pos["manifest"])
        f.write('pub const VEC_PAYLOAD: &str = "%s";\n' % pos["payload"])
        f.write('pub const VEC_DIGEST: &str = "%s";\n' % pos["signing_digest"])
        f.write('pub const VEC_APEXSIG2: &str = "%s";\n' % pos["apexsig2"])
        f.write('pub const VEC_CONTAINER: &str = "%s";\n' % pos["container"])
        # S4.4：负向向量同样由 Python 真源生成，Rust 严格验签直接对拍
        f.write('pub const VEC_NEG_TAMPERED: &str = "%s";\n'
                % vectors["negative"]["tampered_policy"]["container"])
        f.write('pub const VEC_NEG_UNKNOWN_KID: &str = "%s";\n'
                % vectors["negative"]["unknown_kid"]["container"])
        f.write('pub const VEC_NEG_NONCANONICAL: &str = "%s";\n'
                % vectors["negative"]["noncanonical_extra_field"]["container"])
        f.write('pub const VEC_NEG_UNKNOWN_KID_HEX: &str = "%s";\n'
                % vectors["negative"]["unknown_kid"]["expected_kid"])
    print("WROTE %s" % rust_path)
    print("kid=%s container_bytes=%d" % (vectors["test_key"]["kid"],
                                         len(pos["container"]) // 2))


if __name__ == "__main__":
    main()
