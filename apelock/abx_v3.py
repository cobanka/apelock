# -*- coding: utf-8 -*-
"""ABX v3 容器协议的黄金参考实现（S4.1，见 docs/ABX_SPEC.md §7.8）。

职责：以纯标准库实现 v3 的字节布局、TLV 编解码、kid 派生与签名摘要计算，
作为 Python / Rust 两端的互操作黄金来源。签名本身由签发侧 cryptography 完成
（本模块不接触私钥），验签范围计算为纯函数。

设计约束：
- 与 v1/v2 读取兼容（本模块只负责 v3，旧格式由 container.rs 处理）；
- 确定性：同一逻辑清单逐字节产生相同结果，供 abx_v3_vectors.json 锁定；
- Python 3.6+ 语法（不用 dataclass / walrus / f-string 之外的 3.7+ 特性）。
"""
import hashlib
import struct

MAGIC = b"APEBOX3\n"
SIG_MAGIC = b"APEXSIG2\n"
SIG_V1_MAGIC = b"APEXSIG1\n"
SIGN_DOMAIN = b"APEXSIG2|v3|"
HEADER_SIZE = 72

# flags
FL_ENCRYPTED = 0x01
FL_SIGNED = 0x02
FL_HAS_ASSETS = 0x04

# suite_id
SUITE_PLAIN = 0
SUITE_PRF_SHA256_CTR = 1

# manifest TLV tags（冻结，见 §7.8.2）
T_FORMAT_VERSION = 0x0001
T_CONTAINER_ID = 0x0002
T_BUILD_ID = 0x0003
T_CREATED_AT = 0x0004
T_ENTRY = 0x0005
T_RUNTIME = 0x0006
T_FILES = 0x0007
T_ASSETS = 0x0008
T_LICENSE = 0x0009
T_POLICY = 0x000A
T_SIGNATURE = 0x000B


class AbxV3Error(ValueError):
    """非规范或非法 v3 结构。"""


def kid_from_pubkey(pubkey_raw):
    """kid = SHA256(公钥原始32B) 的前 16 字节（= 32 位小写 hex 的原始值）。

    注：规范历史措辞 "hex(SHA256(pub))[:16]" 有歧义（[:16] 是 16 个 hex
    字符=8 字节）。S4.1 定稿统一为「前 16 字节」，与 u8[16] 字段和
    "32 位小写 hex" 表述一致；见 ABX_SPEC.md §7.8.5。
    """
    if len(pubkey_raw) != 32:
        raise AbxV3Error("pubkey must be 32 bytes")
    return hashlib.sha256(pubkey_raw).digest()[:16]


def u16(v):
    return struct.pack(">H", v)


def u32(v):
    return struct.pack(">I", v)


def u64(v):
    return struct.pack(">Q", v)


def i64(v):
    return struct.pack(">q", v)


def tlv(tag, value):
    """单个 TLV：tag:u16 BE + len:u32 BE + value。"""
    return u16(tag) + u32(len(value)) + value


def tlv_str(tag, text):
    """字符串 TLV（UTF-8）。"""
    if isinstance(text, str):
        text = text.encode("utf-8")
    return tlv(tag, text)


def tlv_str_array(tag, items):
    """字符串数组：u32 元素数 + 每个 u32 len + bytes。"""
    body = u32(len(items))
    for item in items:
        raw = item.encode("utf-8") if isinstance(item, str) else item
        body += u32(len(raw)) + raw
    return tlv(tag, body)


def read_tlvs(blob):
    """解析 TLV 序列，返回 [(tag, value), ...]；非规范编码拒绝。"""
    out = []
    pos = 0
    n = len(blob)
    while pos < n:
        if pos + 6 > n:
            raise AbxV3Error("truncated TLV header")
        tag = struct.unpack(">H", blob[pos:pos + 2])[0]
        length = struct.unpack(">I", blob[pos + 2:pos + 6])[0]
        pos += 6
        if pos + length > n:
            raise AbxV3Error("truncated TLV value")
        out.append((tag, blob[pos:pos + length]))
        pos += length
    return out


def build_header(container_id, created_at, signer_kid, flags, suite_id,
                 manifest_len, payload_len, header_ext_len=0, major=3, minor=0):
    """按 §7.8.1 生成固定 72 字节 Header。"""
    if len(container_id) != 16:
        raise AbxV3Error("container_id must be 16 bytes")
    if len(signer_kid) != 16:
        raise AbxV3Error("signer_kid must be 16 bytes")
    if header_ext_len != 0:
        raise AbxV3Error("header_ext_len must be 0 in v3.0")
    return b"".join([
        MAGIC,
        struct.pack(">BB", major, minor),
        u16(flags),
        u32(suite_id),
        u32(header_ext_len),
        container_id,
        i64(created_at),
        signer_kid,
        u32(manifest_len),
        u64(payload_len),
    ])


def parse_header(blob):
    """解析并校验 Header；返回 dict。"""
    if len(blob) < HEADER_SIZE:
        raise AbxV3Error("header too short")
    if blob[:8] != MAGIC:
        raise AbxV3Error("bad magic")
    major, minor = struct.unpack(">BB", blob[8:10])
    if major != 3 or minor != 0:
        raise AbxV3Error("unsupported version %d.%d" % (major, minor))
    flags = struct.unpack(">H", blob[10:12])[0]
    if flags & ~0x07:
        raise AbxV3Error("reserved flag bits set")
    suite_id = struct.unpack(">I", blob[12:16])[0]
    ext_len = struct.unpack(">I", blob[16:20])[0]
    if ext_len != 0:
        raise AbxV3Error("header_ext_len must be 0")
    if bool(flags & FL_ENCRYPTED) != (suite_id != SUITE_PLAIN):
        raise AbxV3Error("flags/suite_id inconsistent")
    if bool(flags & FL_SIGNED) != (blob[44:60] != b"\x00" * 16):
        raise AbxV3Error("flags/signer_kid inconsistent")
    return {
        "major": major, "minor": minor, "flags": flags,
        "suite_id": suite_id, "container_id": blob[20:36],
        "created_at": struct.unpack(">q", blob[36:44])[0],
        "signer_kid": blob[44:60],
        "manifest_len": struct.unpack(">I", blob[60:64])[0],
        "payload_len": struct.unpack(">Q", blob[64:72])[0],
    }


def build_manifest(format_version, container_id, build_id, created_at,
                   entry_path, entry_type, default_args, runtime, files,
                   assets, license_fields, policy, signature=b""):
    """构造确定性清单字节（字段顺序固定，见 §7.8.2）。

    runtime: dict(os, arch, py_abi_min, py_abi_max, runtime_pack_id, runtime_pack_sha256)
    files: list of dict(path, plain_size, plain_sha256, cipher_suite, seed,
           nonce, tag, chunk_size, compress, cipher_len)
    assets: list of dict(id, ref_path, size, sha256, profile, version, key_context_ref)
    license_fields: dict(product, license_id, bind_flags, feature_bits, min_abx_version)
    policy: dict(require_signature, allow_unsigned, min_version, epoch, protect_flags)
    signature: 可选 signature 字段 value（默认空）
    """
    parts = []
    parts.append(tlv(T_FORMAT_VERSION, u32(format_version)))
    parts.append(tlv(T_CONTAINER_ID, container_id))
    parts.append(tlv(T_BUILD_ID, build_id))
    parts.append(tlv(T_CREATED_AT, i64(created_at)))
    entry_val = tlv_str(0, entry_path) + struct.pack(">B", entry_type) \
        + tlv_str_array(0, default_args)
    parts.append(tlv(T_ENTRY, entry_val))
    rt_val = b"".join([
        struct.pack(">BB", runtime["os"], runtime["arch"]),
        u16(runtime["py_abi_min"]), u16(runtime["py_abi_max"]),
        tlv_str(0, runtime["runtime_pack_id"]),
        runtime["runtime_pack_sha256"],
    ])
    parts.append(tlv(T_RUNTIME, rt_val))
    files_val = b""
    for f in files:
        files_val += tlv(0, b"".join([
            tlv_str(0, f["path"]),
            u64(f["plain_size"]), f["plain_sha256"],
            u16(f["cipher_suite"]), f["seed"], f["nonce"], f["tag"],
            u32(f["chunk_size"]), struct.pack(">B", f["compress"]),
            u64(f["cipher_len"]),
        ]))
    parts.append(tlv(T_FILES, files_val))
    assets_val = b""
    for a in assets:
        assets_val += tlv(0, b"".join([
            tlv_str(0, a["id"]), tlv_str(0, a["ref_path"]),
            u64(a["size"]), a["sha256"],
            struct.pack(">B", a["profile"]), u16(a["version"]),
            tlv_str(0, a["key_context_ref"]),
        ]))
    parts.append(tlv(T_ASSETS, assets_val))
    lic_val = b"".join([
        tlv_str(0, license_fields["product"]),
        tlv_str(0, license_fields["license_id"]),
        struct.pack(">B", license_fields["bind_flags"]),
        u64(license_fields["feature_bits"]),
        u32(license_fields["min_abx_version"]),
    ])
    parts.append(tlv(T_LICENSE, lic_val))
    pol_val = b"".join([
        struct.pack(">BB", policy["require_signature"], policy["allow_unsigned"]),
        u32(policy["min_version"]), u32(policy["epoch"]),
        struct.pack(">B", policy["protect_flags"]),
    ])
    parts.append(tlv(T_POLICY, pol_val))
    parts.append(tlv(T_SIGNATURE, signature))
    return b"".join(parts)


def manifest_field(manifest, tag):
    """取指定 tag 的 value（重复/缺失按语义处理）。"""
    values = [v for t, v in read_tlvs(manifest) if t == tag]
    if not values:
        raise AbxV3Error("missing manifest tag 0x%04x" % tag)
    return values[0]


def signing_digest(header, manifest, kid):
    """计算 APEXSIG2 签名摘要（§7.8.4 冻结范围）。"""
    if len(header) < HEADER_SIZE:
        raise AbxV3Error("header too short")
    return hashlib.sha256(SIGN_DOMAIN + header[:60] + manifest + kid).digest()


def build_apexsig2(kid, pubkey_raw, signature, cert_chain=b""):
    """生成内嵌 APEXSIG2 块（§7.8.4）。"""
    if len(kid) != 16 or len(pubkey_raw) != 32 or len(signature) != 64:
        raise AbxV3Error("kid/pub/sig length invalid")
    return b"".join([
        SIG_MAGIC, kid, pubkey_raw, signature,
        u32(len(cert_chain)), cert_chain,
    ])


def parse_apexsig2(blob):
    """从容器尾部解析 APEXSIG2；返回 (sig_dict, body_without_sig)。

    非 APEXSIG2 结尾返回 (None, blob)；若尾部是旧 APEXSIG1 则幂等剥离并
    返回 ('v1', body)。两者同时存在视为非法。
    """
    if blob.endswith(SIG_MAGIC):
        raise AbxV3Error("truncated APEXSIG2")
    idx = blob.rfind(SIG_MAGIC)
    if idx >= 0:
        # 魔数必须位于 APEXSIG2 块起点：从魔数起算剩余长度须匹配
        rest = blob[idx:]
        if len(rest) < 9 + 16 + 32 + 64 + 4:
            raise AbxV3Error("truncated APEXSIG2 block")
        kid = rest[9:25]
        pub = rest[25:57]
        sig = rest[57:121]
        cert_len = struct.unpack(">I", rest[121:125])[0]
        if len(rest) != 125 + cert_len:
            raise AbxV3Error("APEXSIG2 trailing garbage")
        return ({"kid": kid, "pubkey": pub, "signature": sig,
                 "cert_chain": rest[125:125 + cert_len]}, blob[:idx])
    if len(blob) >= 105 and blob[-105:-96] == SIG_V1_MAGIC:
        return ("v1", blob[:-105])
    return (None, blob)


def build_container(header, manifest, payload, apexsig2=b""):
    """拼接完整 v3 容器（头部长度字段须与实参一致）。"""
    if len(header) != HEADER_SIZE:
        raise AbxV3Error("header must be 72 bytes")
    h = parse_header(header)
    if h["manifest_len"] != len(manifest):
        raise AbxV3Error("manifest_len mismatch")
    if h["payload_len"] != len(payload):
        raise AbxV3Error("payload_len mismatch")
    if bool(h["flags"] & FL_SIGNED) != bool(apexsig2):
        raise AbxV3Error("signed flag/APEXSIG2 inconsistent")
    return header + manifest + payload + apexsig2


# ---------------------------------------------------------------------------
# S4.3：Manifest/Payload 结构化读写（严格解析，非规范编码一律拒绝）
# ---------------------------------------------------------------------------

def _take(blob, pos, n, what):
    """从 blob[pos] 取 n 字节；越界拒绝。"""
    if n < 0 or pos + n > len(blob):
        raise AbxV3Error("truncated %s" % what)
    return blob[pos:pos + n], pos + n


def _u8(blob, pos, what="u8"):
    raw, pos = _take(blob, pos, 1, what)
    return raw[0], pos


def _u16(blob, pos, what="u16"):
    raw, pos = _take(blob, pos, 2, what)
    return struct.unpack(">H", raw)[0], pos


def _u32(blob, pos, what="u32"):
    raw, pos = _take(blob, pos, 4, what)
    return struct.unpack(">I", raw)[0], pos


def _u64(blob, pos, what="u64"):
    raw, pos = _take(blob, pos, 8, what)
    return struct.unpack(">Q", raw)[0], pos


def _i64(blob, pos, what="i64"):
    raw, pos = _take(blob, pos, 8, what)
    return struct.unpack(">q", raw)[0], pos


def _tlv(blob, pos, what="tlv"):
    """读一个 TLV：返回 (tag, value, newpos)。"""
    tag, pos = _u16(blob, pos, what + ".tag")
    n, pos = _u32(blob, pos, what + ".len")
    value, pos = _take(blob, pos, n, what)
    return tag, value, pos


def _tlv_str(blob, pos, what="tlv string"):
    """读 tag=0 的 TLV 字符串（build_manifest 内嵌字符串统一编码）。"""
    tag, value, pos = _tlv(blob, pos, what)
    if tag != 0:
        raise AbxV3Error("%s tag must be 0" % what)
    try:
        return value.decode("utf-8"), pos
    except UnicodeDecodeError:
        raise AbxV3Error("%s is not UTF-8" % what)


def _str(blob, pos, what="string"):
    """读裸字符串：u32 长度 + UTF-8 字节（TLV 的 value 内部使用）。"""
    n, pos = _u32(blob, pos, what + ".len")
    raw, pos = _take(blob, pos, n, what)
    try:
        return raw.decode("utf-8"), pos
    except UnicodeDecodeError:
        raise AbxV3Error("%s is not UTF-8" % what)


def _str_array(blob, pos, what="string array"):
    n, pos = _u32(blob, pos, what + ".count")
    if n > len(blob) // 4:
        raise AbxV3Error("%s count too large" % what)
    out = []
    for _ in range(n):
        item, pos = _str(blob, pos, what)
        out.append(item)
    return out, pos


def _end(blob, pos, what):
    if pos != len(blob):
        raise AbxV3Error("%s has trailing bytes" % what)


MANIFEST_TAGS = [T_FORMAT_VERSION, T_CONTAINER_ID, T_BUILD_ID, T_CREATED_AT,
                 T_ENTRY, T_RUNTIME, T_FILES, T_ASSETS, T_LICENSE, T_POLICY,
                 T_SIGNATURE]


def parse_manifest(blob, header=None):
    """按 §7.8.2 严格解析清单；返回结构化 dict。

    - 顶层 tag 必须按冻结顺序恰好出现一次；非规范/重复/缺项拒绝；
    - header 非空时交叉校验 container_id / created_at；
    - 所有嵌套结构必须无尾随字节、长度自洽。
    """
    tlvs = read_tlvs(blob)
    if [t for t, _ in tlvs] != MANIFEST_TAGS:
        raise AbxV3Error("manifest tags not canonical")
    vals = dict(tlvs)

    fmt, _ = _u32(vals[T_FORMAT_VERSION], 0, "format_version")
    if fmt != 3:
        raise AbxV3Error("format_version must be 3")
    cid = vals[T_CONTAINER_ID]
    if len(cid) != 16:
        raise AbxV3Error("container_id must be 16 bytes")
    build_id = vals[T_BUILD_ID]
    if len(build_id) != 16:
        raise AbxV3Error("build_id must be 16 bytes")
    created_at, _ = _i64(vals[T_CREATED_AT], 0, "created_at")
    if header is not None:
        if cid != header["container_id"]:
            raise AbxV3Error("manifest/header container_id mismatch")
        if created_at != header["created_at"]:
            raise AbxV3Error("manifest/header created_at mismatch")

    entry_val = vals[T_ENTRY]
    entry_path, pos = _tlv_str(entry_val, 0, "entry.path")
    entry_type, pos = _u8(entry_val, pos, "entry.type")
    arg_tag, arg_body, pos = _tlv(entry_val, pos, "entry.default_args")
    if arg_tag != 0:
        raise AbxV3Error("entry.default_args tag must be 0")
    default_args, _ = _str_array(arg_body, 0, "entry.default_args")
    _end(entry_val, pos, "entry")

    rt_val = vals[T_RUNTIME]
    os_id, pos = _u8(rt_val, 0, "runtime.os")
    arch_id, pos = _u8(rt_val, pos, "runtime.arch")
    abi_min, pos = _u16(rt_val, pos, "runtime.py_abi_min")
    abi_max, pos = _u16(rt_val, pos, "runtime.py_abi_max")
    pack_id, pos = _tlv_str(rt_val, pos, "runtime.pack_id")
    pack_sha, pos = _take(rt_val, pos, 32, "runtime.pack_sha256")
    _end(rt_val, pos, "runtime")

    files = []
    for tag, fv in read_tlvs(vals[T_FILES]):
        if tag != 0:
            raise AbxV3Error("unknown file_entry tag")
        path, p = _tlv_str(fv, 0, "file.path")
        plain_size, p = _u64(fv, p, "file.plain_size")
        plain_sha, p = _take(fv, p, 32, "file.plain_sha256")
        suite, p = _u16(fv, p, "file.cipher_suite")
        seed, p = _take(fv, p, 32, "file.seed")
        nonce, p = _take(fv, p, 16, "file.nonce")
        file_tag, p = _take(fv, p, 32, "file.tag")
        chunk, p = _u32(fv, p, "file.chunk_size")
        compress, p = _u8(fv, p, "file.compress")
        cipher_len, p = _u64(fv, p, "file.cipher_len")
        _end(fv, p, "file")
        files.append({
            "path": path, "plain_size": plain_size, "plain_sha256": plain_sha,
            "cipher_suite": suite, "seed": seed, "nonce": nonce, "tag": file_tag,
            "chunk_size": chunk, "compress": compress, "cipher_len": cipher_len,
        })

    assets = []
    for tag, av in read_tlvs(vals[T_ASSETS]):
        if tag != 0:
            raise AbxV3Error("unknown asset_entry tag")
        aid, p = _tlv_str(av, 0, "asset.id")
        ref, p = _tlv_str(av, p, "asset.ref_path")
        size, p = _u64(av, p, "asset.size")
        sha, p = _take(av, p, 32, "asset.sha256")
        profile, p = _u8(av, p, "asset.profile")
        version, p = _u16(av, p, "asset.version")
        kref, p = _tlv_str(av, p, "asset.key_context_ref")
        _end(av, p, "asset")
        assets.append({
            "id": aid, "ref_path": ref, "size": size, "sha256": sha,
            "profile": profile, "version": version, "key_context_ref": kref,
        })

    lic_val = vals[T_LICENSE]
    product, pos = _tlv_str(lic_val, 0, "license.product")
    license_id, pos = _tlv_str(lic_val, pos, "license.license_id")
    bind_flags, pos = _u8(lic_val, pos, "license.bind_flags")
    feature_bits, pos = _u64(lic_val, pos, "license.feature_bits")
    min_abx, pos = _u32(lic_val, pos, "license.min_abx_version")
    _end(lic_val, pos, "license")

    pol_val = vals[T_POLICY]
    require_sig, pos = _u8(pol_val, 0, "policy.require_signature")
    allow_unsigned, pos = _u8(pol_val, pos, "policy.allow_unsigned")
    if allow_unsigned != 0:
        raise AbxV3Error("policy.allow_unsigned must be 0")
    min_version, pos = _u32(pol_val, pos, "policy.min_version")
    epoch, pos = _u32(pol_val, pos, "policy.epoch")
    protect_flags, pos = _u8(pol_val, pos, "policy.protect_flags")
    _end(pol_val, pos, "policy")

    return {
        "format_version": fmt, "container_id": cid, "build_id": build_id,
        "created_at": created_at,
        "entry": {"path": entry_path, "type": entry_type,
                  "default_args": default_args},
        "runtime": {"os": os_id, "arch": arch_id, "py_abi_min": abi_min,
                    "py_abi_max": abi_max, "runtime_pack_id": pack_id,
                    "runtime_pack_sha256": pack_sha},
        "files": files, "assets": assets,
        "license": {"product": product, "license_id": license_id,
                    "bind_flags": bind_flags, "feature_bits": feature_bits,
                    "min_abx_version": min_abx},
        "policy": {"require_signature": require_sig, "allow_unsigned": 0,
                   "min_version": min_version, "epoch": epoch,
                   "protect_flags": protect_flags},
        "signature": vals[T_SIGNATURE],
    }


def parse_container(blob):
    """解析完整 v3 容器：边界、Header、Manifest、Payload、TailSig。

    返回 dict(header=..., manifest=..., manifest_parsed=..., payload=...,
    signature=...)。不验签（验签属 S4.4）；但强制 signed 标志与签名块一致。
    """
    sig, body = parse_apexsig2(blob)
    if sig == "v1":
        raise AbxV3Error("v3 container must not use legacy APEXSIG1")
    if len(body) < HEADER_SIZE:
        raise AbxV3Error("container shorter than header")
    header = parse_header(body[:HEADER_SIZE])
    manifest_end = HEADER_SIZE + header["manifest_len"]
    payload_end = manifest_end + header["payload_len"]
    if payload_end != len(body):
        raise AbxV3Error("container length mismatch")
    manifest = body[HEADER_SIZE:manifest_end]
    payload = body[manifest_end:payload_end]
    parsed = parse_manifest(manifest, header)
    if bool(header["flags"] & FL_SIGNED) != isinstance(sig, dict):
        raise AbxV3Error("signed flag/tail signature inconsistent")
    return {
        "header": header, "header_bytes": body[:HEADER_SIZE],
        "manifest": manifest, "manifest_parsed": parsed,
        "payload": payload, "signature": sig,
    }


# ---------------------------------------------------------------------------
# S4.4：严格验签（默认拒绝未知 kid / 证书链 / 降级策略 / 未签名）
# ---------------------------------------------------------------------------

SPEC_VERSION_NUM = 0x030000


def check_payload_integrity(parsed):
    """按清单逐文件校验 Payload（suite=0 直接比 SHA-256；suite=1 需密钥，
    在 S4.5 的解包路径中解密后校验）。"""
    payload = parsed["payload"]
    files = parsed["manifest_parsed"]["files"]
    pos = 0
    for f in files:
        n = f["cipher_len"]
        if pos + n > len(payload):
            raise AbxV3Error("payload truncated")
        blob = payload[pos:pos + n]
        pos += n
        if f["cipher_suite"] == SUITE_PLAIN \
                and hashlib.sha256(blob).digest() != f["plain_sha256"]:
            raise AbxV3Error("payload sha256 mismatch: %s" % f["path"])
    if pos != len(payload):
        raise AbxV3Error("payload has trailing bytes")


def verify_v3(blob, trusted_kids=(), trusted_pubkeys=None,
              allow_untrusted=False):
    """严格验签并返回解析结果。

    trusted_kids: 可迭代的 16B kid（信任环 active 集合）；
    trusted_pubkeys: 可迭代的 32B 公钥，自动派生 kid 加入信任集合；
    allow_untrusted: 测试/迁移开关，放行未知 kid 与证书链（生产禁用）。

    默认策略：require_signature 必须为 1，签名必须存在且 kid 与 Header 一致、
    由公钥派生一致、在信任环内、证书链为空、签名摘要验证通过。
    """
    parsed = parse_container(blob)
    header = parsed["header"]
    manifest = parsed["manifest_parsed"]
    sig = parsed["signature"]
    policy = manifest["policy"]

    if policy["min_version"] > SPEC_VERSION_NUM:
        raise AbxV3Error("policy.min_version exceeds supported version")
    if not allow_untrusted and policy["require_signature"] != 1:
        raise AbxV3Error("policy.require_signature must be 1 (downgrade)")
    if sig is None:
        if policy["require_signature"] and not allow_untrusted:
            raise AbxV3Error("signature required by policy")
        if not allow_untrusted:
            raise AbxV3Error("unsigned container rejected in strict mode")
        return parsed

    kid = sig["kid"]
    if kid != header["signer_kid"]:
        raise AbxV3Error("APEXSIG2 kid/header signer_kid mismatch")
    pub = sig["pubkey"]
    if kid_from_pubkey(pub) != kid:
        raise AbxV3Error("APEXSIG2 kid does not match public key")
    if sig["cert_chain"] and not allow_untrusted:
        raise AbxV3Error("certificate chain not supported in strict mode")
    if manifest["signature"] and manifest["signature"] != sig["signature"]:
        raise AbxV3Error("manifest signature field mismatch")

    kids = set(bytes(k) for k in trusted_kids)
    for p in (trusted_pubkeys or ()):
        kids.add(kid_from_pubkey(p))
    if kid not in kids and not allow_untrusted:
        raise AbxV3Error("unknown signer kid")

    digest = signing_digest(parsed["header_bytes"], parsed["manifest"], kid)
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PublicKey,
        )
    except ImportError:
        raise AbxV3Error("cryptography required for Ed25519 verification")
    try:
        Ed25519PublicKey.from_public_bytes(pub).verify(sig["signature"], digest)
    except Exception as exc:
        raise AbxV3Error("APEXSIG2 signature verification failed: %s" % exc)
    check_payload_integrity(parsed)
    return parsed


def pack_v3(src_dir, out_path, entry, private_key, exclude=(), build_id=None,
            created_at=None, product="", license_id="",
            runtime_pack_id="", runtime_pack_sha256=None):
    """把目录打包为带 APEXSIG2 的 v3 容器（写端在 ApeLock，Rust 只验）。

    private_key: cryptography Ed25519PrivateKey（私钥不出进程）；
    payload 采用 suite=0 PLAIN，逐文件 SHA-256 由清单覆盖。
    返回 dict(build_id, entry, files, bytes, kid)。
    """
    import os
    import time
    from cryptography.hazmat.primitives import serialization

    if not os.path.isdir(src_dir):
        raise AbxV3Error("not a directory: %s" % src_dir)
    out_abs = os.path.abspath(out_path)
    out_name = os.path.basename(out_path)
    exe_name = out_name[:-4] + ".exe" if out_name.endswith(".abx") else ""
    pats = [str(p) for p in exclude if str(p)]

    def _skip(rel):
        low = rel.replace("\\", "/").lower()
        if low == out_name.lower() or (exe_name and low == exe_name.lower()):
            return True
        if low.endswith(".abx"):
            return True
        for p in pats:
            pl = p.lower()
            if pl.startswith("*") and low.endswith(pl[1:]):
                return True
            if low == pl or low.startswith(pl.rstrip("/")):
                return True
        return False

    paths = []
    for root, dirs, files in os.walk(src_dir):
        dirs.sort()
        for fn in sorted(files):
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, src_dir).replace("\\", "/")
            if _skip(rel) or os.path.abspath(full) == out_abs:
                continue
            paths.append((rel, full))
    paths.sort()
    if not any(rel == entry for rel, _ in paths):
        raise AbxV3Error("entry not found in directory: %s" % entry)

    files = []
    payload = bytearray()
    for rel, full in paths:
        with open(full, "rb") as f:
            data = f.read()
        files.append({
            "path": rel, "plain_size": len(data),
            "plain_sha256": hashlib.sha256(data).digest(),
            "cipher_suite": SUITE_PLAIN, "seed": b"\x00" * 32,
            "nonce": b"\x00" * 16, "tag": b"\x00" * 32,
            "chunk_size": 0, "compress": 0, "cipher_len": len(data),
        })
        payload.extend(data)

    pub = private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    kid = kid_from_pubkey(pub)
    cid = os.urandom(16)
    bid = bytes.fromhex(build_id) if build_id else os.urandom(16)
    if len(bid) != 16:
        raise AbxV3Error("build_id must be 16 bytes hex")
    ts = int(time.time()) if created_at is None else int(created_at)
    sha = b"\x00" * 32 if runtime_pack_sha256 is None else runtime_pack_sha256
    if len(sha) != 32:
        raise AbxV3Error("runtime_pack_sha256 must be 32 bytes")
    manifest = build_manifest(
        3, cid, bid, ts, entry, 1, [],
        {"os": 2, "arch": 1, "py_abi_min": 0x0306, "py_abi_max": 0x030E,
         "runtime_pack_id": runtime_pack_id, "runtime_pack_sha256": sha},
        files, [],
        {"product": product, "license_id": license_id, "bind_flags": 0,
         "feature_bits": 0, "min_abx_version": SPEC_VERSION_NUM},
        {"require_signature": 1, "allow_unsigned": 0,
         "min_version": SPEC_VERSION_NUM, "epoch": 1, "protect_flags": 0})
    header = build_header(cid, ts, kid, FL_SIGNED, SUITE_PLAIN,
                          len(manifest), len(payload))
    digest = signing_digest(header, manifest, kid)
    sig = build_apexsig2(kid, pub, private_key.sign(digest))
    blob = build_container(header, manifest, bytes(payload), sig)
    with open(out_path, "wb") as f:
        f.write(blob)
    return {"build_id": bid.hex(), "entry": entry, "files": len(files),
            "bytes": len(blob), "kid": kid.hex()}
