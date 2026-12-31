# -*- coding: utf-8 -*-
"""
ApeLock 猿锁 · 许可证体系（Ed25519 非对称签名）
================================================
与规划对齐的 License 方案（见设计文档「算法选型」）：

- 算法：Ed25519（签名固定 64 字节、无填充模式选择题、无 nonce 随机数风险）
- 私钥/公钥以 PEM 独立存放；构建端持私钥签发 License，运行端仅嵌入公钥验签
  —— 逆向者拿到运行时代码也无法伪造合法 License
- License 为 JSON 文件：product / expiry / machine_fp / notes + signature
- 机器指纹：stdlib 计算（系统|主机名|架构|MAC 归一化），无第三方依赖

模块内含一份纯 Python 的 Ed25519 验签实现（RFC 8032），
用于运行端未安装 cryptography 时的兜底 —— 已与 cryptography
交叉验证。签名/生成密钥等「私钥侧」操作始终走 cryptography。
"""

import base64
import datetime
import hashlib
import hmac as _hmac
import json
import os
import stat as _stat
import sys
import time
import uuid

from .fingerprint import machine_fingerprint as _fp_machine_fingerprint
from .compat import strptime_date as _compat_strptime_date

_LIC_VERSION = 4          # S6.3：默认签发 LIC4；version=3 / --lic-version 3 回退


# ================================================================ 机器指纹

def _mac_address():
    """取稳定 MAC；uuid.getnode() 随机回退（多播位置位）时返回 None。"""
    node = uuid.getnode()
    if node >> 40 & 0x01:          # 多播位=1 → 是随机数，不是真 MAC
        return None
    return f"{node:012x}"


def machine_fingerprint(components="base") -> str:
    """本机指纹（32 位十六进制）。默认与 v0.5.1 完全一致。

    components: "base" 或 "base,disk,ip,domain" 组合；构建端与运行端必须
    使用同一组组件，否则派生指纹不同。
    """
    return _fp_machine_fingerprint(components)


# ================================================================ 密钥对

def _require_cryptography():
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey, Ed25519PublicKey)
        from cryptography.hazmat.primitives import serialization
        from cryptography.exceptions import InvalidSignature
        return Ed25519PrivateKey, Ed25519PublicKey, serialization, InvalidSignature
    except ImportError:
        print("错误: 私钥侧操作需要 cryptography 库\n"
              "       pip install cryptography", file=sys.stderr)
        sys.exit(2)


def _restrict_private_key_perms(path: str) -> None:
    """把私钥文件权限收敛到「仅当前用户」：POSIX 0600，Windows 去继承。

    Windows 上 ``os.chmod`` 只改只读位，需要 icacls 断开继承并只授权
    当前用户。失败时静默降级（不阻断签发，但会记录在返回值之外）。
    """
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    if os.name != "nt":
        return
    try:
        import subprocess
        user = os.environ.get("USERNAME", "")
        if not user:
            return
        subprocess.run(
            ["icacls", path, "/inheritance:r", "/grant:r", user + ":F"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:       # noqa: BLE001  权限加固尽力而为
        pass


def generate_keypair(out_dir: str):
    """生成 Ed25519 密钥对，写入 <out_dir>/private.pem 与 public.pem。

    私钥仅构建端持有；public.pem 的 32 字节裸公钥会被嵌入混淆产物。
    """
    Ed25519PrivateKey, _, serialization, _ = _require_cryptography()
    import os
    os.makedirs(out_dir, exist_ok=True)

    priv = Ed25519PrivateKey.generate()
    priv_pem = priv.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    pub_pem = priv.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    priv_path = os.path.join(out_dir, "private.pem")
    pub_path = os.path.join(out_dir, "public.pem")
    # 先删旧文件再以 0600 独占创建：
    # - 旧文件若带宽松 ACL/权限，O_TRUNC 会原样保留（POSIX mode 参数只对
    #   新建生效；Windows icacls 也不会清掉既有显式 ACE）；
    # - 同时避免沿调用方预置的符号链接写穿。
    try:
        os.chmod(priv_path, 0o600)
    except OSError:
        pass
    try:
        os.unlink(priv_path)
    except FileNotFoundError:
        pass
    fd = os.open(priv_path,
                 os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(priv_pem)
    _restrict_private_key_perms(priv_path)
    with open(pub_path, "wb") as f:
        f.write(pub_pem)
    raw_pub = priv.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return priv_path, pub_path, raw_pub


def load_public_key_raw(pub_pem_path: str) -> bytes:
    """从 PEM/DER 读取 32 字节 Ed25519 裸公钥（用于嵌入产物）。

    优先用 cryptography；未安装时走纯标准库解析 SPKI，这样 3.8 构建端
    不装第三方库也能使用 --license（签发许可证仍需 cryptography）。
    """
    with open(pub_pem_path, "rb") as f:
        data = f.read()
    try:
        from cryptography.hazmat.primitives import serialization
    except ImportError:
        serialization = None
    if serialization is not None:
        key = serialization.load_pem_public_key(data)
        return key.public_bytes(serialization.Encoding.Raw,
                                serialization.PublicFormat.Raw)

    if data.startswith(b"-----BEGIN"):
        body = b"".join(line for line in data.splitlines()
                        if line and not line.startswith(b"-----"))
        der = base64.b64decode(body)
    else:
        der = data
    # Ed25519 SubjectPublicKeyInfo:
    #   30 2a 30 05 06 03 2b 65 70 03 21 00 || 32 字节公钥
    spki = bytes.fromhex("302a300506032b6570032100")
    if len(der) == 44 and der.startswith(spki):
        return der[12:]
    if len(der) == 32:
        return der
    raise ValueError("无法解析 Ed25519 公钥（需要 PEM/DER SPKI 或 32 字节裸公钥）")


def load_private_key(priv_pem_path: str):
    _, _, serialization, _ = _require_cryptography()
    with open(priv_pem_path, "rb") as f:
        return serialization.load_pem_private_key(f.read(), password=None)


# ================================================================ License

_LIC2_HEAD = "APELOCK-LIC2\n"
_LIC2_FIELDS = ("product", "expiry", "machine_fp", "notes", "issued")
_LIC3_HEAD = "APELOCK-LIC3\n"
_LIC3_FIELDS = ("format", "product", "license_id", "not_before", "expiry",
                "machine_fp", "features", "notes", "issued")
# S6.1 许可证 v4（见 docs/ABX_SPEC.md §7.9）：v3 的 9 个字段保持同序在前，
# 追加 kid / min_abx_version / container_binding 三个字段；wrap_sig 语义不变。
_LIC4_HEAD = "APELOCK-LIC4\n"
_LIC4_FIELDS = ("format", "product", "license_id", "not_before", "expiry",
                "machine_fp", "features", "notes", "issued",
                "kid", "min_abx_version", "container_binding")
_LIC4_MIN_ABX_DEFAULT = "196608"        # 0x030000 = ABX 3.0
# v1.11.56：wrap 纳入签名的显式标记。旧 v3 许可证没有该字段，验签时
# 继续走「9 字段」旧规范消息（向后兼容）；新签发且 wrap 非空时带
# wrap_sig=1，规范消息追加 wrap_sig + wrap 两行。标记本身参与签名，
# 因此既不能给旧证补标记（签名不匹配），也不能从新证删标记降级。
# wrap 为空时不写标记/行，保持无授权信封产物的旧格式完全不变。
_LIC3_WRAP_MARK = "wrap_sig"


def _lic2_canonical(product: str, expiry: str, machine_fp: str,
                    notes: str, issued: str) -> bytes:
    """License v2 规范签名消息（与 C 运行时 lic_canonical 逐字节对偶）。"""
    out = _LIC2_HEAD.encode()
    for key, val in zip(_LIC2_FIELDS, (product, expiry, machine_fp, notes, issued)):
        out += f"{key}={val}\n".encode()
    return out


def _lic3_canonical(fields: dict) -> bytes:
    """License v3 规范签名消息（含 format/ID/生效日期/功能位）。

    v1.11.56：若存在已签名标记 ``wrap_sig=1``，在 9 个固定字段之后
    追加 ``wrap_sig=1`` 与 ``wrap=<值>`` 两行，使授权信封不可被替换。
    旧许可证无该标记，仍按 9 字段旧规范消息验签。
    """
    out = _LIC3_HEAD.encode()
    for key in _LIC3_FIELDS:
        out += f"{key}={fields.get(key, '')}\n".encode()
    if fields.get(_LIC3_WRAP_MARK) == "1":
        out += f"{_LIC3_WRAP_MARK}=1\n".encode()
        out += f"wrap={fields.get('wrap', '')}\n".encode()
    return out


def kid_from_pubkey(pub32: bytes) -> str:
    """kid = SHA256(公钥原始 32B) 前 16 字节的 32 位小写 hex（与 abx_v3 一致）。"""
    if len(pub32) != 32:
        raise ValueError("Ed25519 公钥必须为 32 字节")
    return hashlib.sha256(pub32).digest()[:16].hex()


def parse_container_binding(text: str):
    """解析 v4 ``container_binding``：``<container_id_hex>:<build_id_hex>``。

    两段各为 32 位小写 hex，任一段可为空（至少绑定一段）；空串表示不绑定。
    返回 ``(cid_hex, bid_hex)``；非法抛 ValueError。
    """
    if not text:
        return "", ""
    parts = str(text).split(":")
    if len(parts) != 2:
        raise ValueError("container_binding 必须为 <container_id>:<build_id>")
    cid, bid = parts[0].lower(), parts[1].lower()
    for val in (cid, bid):
        if val and (len(val) != 32 or
                    any(c not in "0123456789abcdef" for c in val)):
            raise ValueError("container_binding 十六进制段必须为 32 位")
    if not cid and not bid:
        raise ValueError("container_binding 不能两段全空")
    return cid, bid


def _lic4_canonical(fields: dict) -> bytes:
    """License v4 规范签名消息（独立域分隔前缀 + 12 个固定字段）。

    若存在 ``wrap_sig=1``，在 12 个固定字段之后追加 ``wrap_sig=1`` 与
    ``wrap=<值>`` 两行（与 v3 相同的签名保护语义）。
    """
    out = _LIC4_HEAD.encode()
    for key in _LIC4_FIELDS:
        out += f"{key}={fields.get(key, '')}\n".encode()
    if fields.get(_LIC3_WRAP_MARK) == "1":
        out += f"{_LIC3_WRAP_MARK}=1\n".encode()
        out += f"wrap={fields.get('wrap', '')}\n".encode()
    return out


def check_v4_fields(pub32: bytes, fields: dict):
    """校验 v4 固定字段语义（须在签名验证通过后调用）。None=通过。"""
    kid = fields.get("kid", "") or ""
    if not kid:
        return "License v4 缺少 kid 字段"
    if len(kid) != 32 or kid != kid.lower() or \
            any(c not in "0123456789abcdef" for c in kid):
        return "License v4 kid 必须为 32 位小写 hex"
    if kid != kid_from_pubkey(pub32):
        return "License v4 kid 与验证公钥不匹配"
    ma = fields.get("min_abx_version", "") or ""
    if ma and not ma.isdigit():
        return "License v4 min_abx_version 必须为非负整数"
    cb = fields.get("container_binding", "") or ""
    if cb:
        try:
            parse_container_binding(cb)
        except ValueError as exc:
            return "License v4 container_binding 非法: %s" % exc
    return None


def check_container_binding(fields: dict, container_id_hex: str = "",
                            build_id_hex: str = ""):
    """v4 容器绑定校验：None=通过（未绑定或匹配）；返回错误串。"""
    cb = (fields or {}).get("container_binding", "") or ""
    if not cb:
        return None
    try:
        cid, bid = parse_container_binding(cb)
    except ValueError as exc:
        return "License v4 container_binding 非法: %s" % exc
    if cid and cid != (container_id_hex or "").lower():
        return "License 容器绑定不匹配（container_id）"
    if bid and bid != (build_id_hex or "").lower():
        return "License 构建绑定不匹配（build_id）"
    return None


def check_min_abx_version(fields: dict, abx_version_num=None):
    """v4 最低 ABX 版本门禁：None=通过；返回错误串。"""
    ma = (fields or {}).get("min_abx_version", "") or ""
    if not ma:
        return None
    try:
        need = int(ma)
    except ValueError:
        return "License v4 min_abx_version 必须为非负整数"
    if abx_version_num is not None and int(abx_version_num) < need:
        return ("License 要求最低 ABX 版本 0x%06x（当前 0x%06x）"
                % (need, int(abx_version_num)))
    return None


# ================================================================
# v1.11.15 授权信封（lic-wrap）：编译后的一机一码加密级绑定
#
# 构建（一次）：X = SHA256(salt ‖ "|apelock-licwrap|") 参与载荷密钥派生，
#               X 本身不落盘。边界说明：盐仍编译在产物内、可被逆向恢复
#               （见 rt.py 模块头），lic-wrap 是「显著提高离机逆向成
#               本」，并非密码学意义上的“离机不可解密”。
# 签发（逐机）：wrap = b64( X ⊕ keystream(SHA256("apelock.wrap|" + FP)) )
#               写入 .lic 的 wrap= 行。v1.11.56 起 wrap 参与签名（wrap_sig=1
#               标记 + wrap 值进入 v3 规范消息），攻击者即使从产物中提取
#               盐重算信封，也无法在未授权机器上复用同一张已签名许可证。
# 运行（每机）：本机 FP 派生 KEK → 还原 X → 参与解密；FP 不对 = 解密失败
# ================================================================

_LIC_WRAP_TAG = b"|apelock-licwrap|"
_LIC_WRAP_NONCE = b"APELOCK-WRAP\x00\x00\x00\x00"   # 16B（对偶 C 端 prf_xor）


def lic_wrap_secret(salt: bytes) -> bytes:
    """构建端：由盐派生载荷密钥混淆因子 X（盐是构建端机密，不进产物）。"""
    if not salt or len(salt) != 32:
        raise ValueError("lic-wrap 需要构建端 32 字节盐（salt.bin）")
    return hashlib.sha256(salt + _LIC_WRAP_TAG).digest()


def lic_wrap_secret_for_uid(salt: bytes, uid: str) -> bytes:
    """构建端：每机载荷密钥 X_i = HMAC-SHA256(X, "|per-device|" ‖ uid)。

    与 ``lic_wrap_secret`` 的区别：X 只与盐有关，任意一台正版设备拆出
    信封就能离线解密同 salt 的**全部**载荷；X_i 额外绑定 uid，一台设备
    泄露不影响其他设备。代价是载荷必须逐机重打包（不是逐机编译）。

    ``--per-device-key`` 构建端与签发端必须同时使用本函数，否则信封
    拆出的 X_i 与载荷派生的 X_i 不一致，设备会报完整性校验失败。
    """
    if not salt or len(salt) != 32:
        raise ValueError("lic-wrap 需要构建端 32 字节盐（salt.bin）")
    if not uid:
        raise ValueError("每机载荷密钥需要设备 uid")
    base = hashlib.sha256(salt + _LIC_WRAP_TAG).digest()
    return _hmac.new(base, b"|per-device|" + uid.encode("utf-8"),
                     hashlib.sha256).digest()


def _lic_wrap_keystream(kek: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        out += hashlib.sha256(
            kek + _LIC_WRAP_NONCE + counter.to_bytes(8, "big")).digest()
        counter += 1
    return bytes(out[:length])


def lic_wrap_encode(x: bytes, machine_fp: str) -> str:
    """签发端：把 X 装进指向 machine_fp 的信封（返回 base64 文本）。"""
    kek = hashlib.sha256(b"apelock.wrap|" + machine_fp.encode("utf-8")).digest()
    ks = _lic_wrap_keystream(kek, len(x))
    return base64.b64encode(bytes(a ^ b for a, b in zip(x, ks))).decode("ascii")


def lic_wrap_decode(wrap_b64: str, machine_fp: str) -> bytes:
    """运行端：用本机指纹拆信封。指纹不对 → 得到错误 X → 载荷解密失败。"""
    raw = base64.b64decode(wrap_b64)
    kek = hashlib.sha256(b"apelock.wrap|" + machine_fp.encode("utf-8")).digest()
    ks = _lic_wrap_keystream(kek, len(raw))
    return bytes(a ^ b for a, b in zip(raw, ks))


def sign_license(priv_key, *, product: str, expiry: str = "",
                 machine_fp: str = "", notes: str = "", license_id: str = "",
                 not_before: str = "", features: str = "",
                 wrap: str = "", version: int = _LIC_VERSION, kid: str = "",
                 min_abx_version: str = _LIC4_MIN_ABX_DEFAULT,
                 container_binding: str = "") -> str:
    """签发许可证（默认 v4=LIC4；version=3 回退旧 v3；version=2 旧格式）。

    v3 在 v2 的 product/expiry/machine_fp/notes/issued 之外增加：
        format=3
        license_id=...     （吊销/续期追踪；可空）
        not_before=...     （生效日期；空 = 立即）
        features=...       （预留功能位）
        wrap=...           （v1.11.15 授权信封；v1.11.56 起参与签名——
                            wrap_sig=1 标记与 wrap 值一并写入规范消息，
                            防止攻击者用已提取的盐重算信封后在未授权
                            机器上复用同一张已签名许可证）
    签名消息 = "APELOCK-LIC3\\n" + 固定顺序字段行；字段值不可含换行。

    v4（S6，format=4）在 v3 的 9 个固定字段之后追加：
        kid=...                （签名公钥派生；未传则自动计算，传入须一致）
        min_abx_version=...    （最低 ABX 版本号十进制，默认 196608=3.0）
        container_binding=...  （可选 <container_id_hex>:<build_id_hex>）
    签名消息 = "APELOCK-LIC4\\n" + 12 字段固定顺序行（wrap_sig 语义同 v3）。
    """
    vals = product + expiry + machine_fp + notes + license_id + not_before + features
    if "\n" in vals + wrap:
        raise ValueError("License 字段值不可包含换行")
    if version not in (2, 3, 4):
        raise ValueError("version 仅支持 2/3/4")
    # v1.11.48：空字段 = 对应门禁关闭（expiry 空=永久、machine_fp 空=不绑
    # 机器、license_id 空=不可吊销）。签名不阻止这种签发，但必须让签发者
    # 显式看到后果，避免误把「永久 + 不绑机」许可证当受限授权发出去。
    import sys as _sys
    if not expiry:
        print("[ApeLock] 警告: 许可证未设置 expiry（永久有效）",
              file=_sys.stderr)
    if not machine_fp:
        print("[ApeLock] 警告: 许可证未绑定机器（machine_fp 为空，"
              "可在任意机器使用）", file=_sys.stderr)
    if not license_id:
        print("[ApeLock] 警告: 许可证无 license_id（无法吊销/追踪）",
              file=_sys.stderr)
    issued = datetime.date.today().isoformat()
    if version == 2:
        msg = _lic2_canonical(product, expiry, machine_fp, notes, issued)
        sig = priv_key.sign(msg)
        lines = ["# ApeLock License v2",
                 f"product={product}",
                 f"expiry={expiry}",
                 f"machine_fp={machine_fp}",
                 f"notes={notes}",
                 f"issued={issued}",
                 f"signature={base64.b64encode(sig).decode('ascii')}"]
        return "\n".join(lines) + "\n"

    if version == 4:
        try:
            from cryptography.hazmat.primitives import serialization as _ser
        except ImportError:
            raise ValueError("签发 v4 许可证需要 cryptography（用于派生 kid）")
        pub_raw = priv_key.public_key().public_bytes(
            _ser.Encoding.Raw, _ser.PublicFormat.Raw)
        derived = kid_from_pubkey(pub_raw)
        if kid and kid.lower() != derived:
            raise ValueError("kid 与签名公钥不一致（kid=%s，公钥派生=%s）"
                             % (kid, derived))
        if min_abx_version is None:
            min_abx_version = ""
        min_abx_version = str(min_abx_version).strip()
        if min_abx_version and not min_abx_version.isdigit():
            raise ValueError("min_abx_version 必须为非负整数（如 196608）")
        cb = ""
        if container_binding:
            cid, bid = parse_container_binding(container_binding)
            cb = "%s:%s" % (cid, bid)
        fields = {
            "format": "4",
            "product": product,
            "license_id": license_id,
            "not_before": not_before,
            "expiry": expiry,
            "machine_fp": machine_fp,
            "features": features,
            "notes": notes,
            "issued": issued,
            "kid": derived,
            "min_abx_version": min_abx_version,
            "container_binding": cb,
        }
        if wrap:
            fields[_LIC3_WRAP_MARK] = "1"
            fields["wrap"] = wrap
        msg = _lic4_canonical(fields)
        sig = priv_key.sign(msg)
        lines = ["# ApeLock License v4"]
        for key in _LIC4_FIELDS:
            lines.append(f"{key}={fields.get(key, '')}")
        if wrap:
            lines.append(f"{_LIC3_WRAP_MARK}=1")
            lines.append(f"wrap={wrap}")
        lines.append(f"signature={base64.b64encode(sig).decode('ascii')}")
        return "\n".join(lines) + "\n"

    fields = {
        "format": "3",
        "product": product,
        "license_id": license_id,
        "not_before": not_before,
        "expiry": expiry,
        "machine_fp": machine_fp,
        "features": features,
        "notes": notes,
        "issued": issued,
    }
    # v1.11.56：wrap 非空时与 wrap_sig 一并参与签名
    # （旧证无 wrap_sig，按旧规范验签；无 wrap 产物保持旧格式不变）
    if wrap:
        fields[_LIC3_WRAP_MARK] = "1"
        fields["wrap"] = wrap
    msg = _lic3_canonical(fields)
    sig = priv_key.sign(msg)
    lines = ["# ApeLock License v3"]
    for key in _LIC3_FIELDS:
        lines.append(f"{key}={fields.get(key, '')}")
    if wrap:
        lines.append(f"{_LIC3_WRAP_MARK}=1")
        lines.append(f"wrap={wrap}")
    lines.append(f"signature={base64.b64encode(sig).decode('ascii')}")
    return "\n".join(lines) + "\n"


def license_payload_without_sig(lic_text: str):
    """解析 License v2/v3/v4 文本，返回 (字段dict, 规范消息bytes, 签名bytes)。"""
    fields = {}
    sig = b""
    for line in lic_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        if key == "signature":
            sig = base64.b64decode(val)
        else:
            fields[key] = val
    fmt = fields.get("format")
    if fmt == "4":
        msg = _lic4_canonical(fields)
    elif fmt == "3":
        msg = _lic3_canonical(fields)
    else:
        msg = _lic2_canonical(fields.get("product", ""), fields.get("expiry", ""),
                              fields.get("machine_fp", ""), fields.get("notes", ""),
                              fields.get("issued", ""))
    return fields, msg, sig


# ================================================================ 纯 Python Ed25519 验签
# RFC 8032 参考实现（仅验签路径），供运行端无 cryptography 时兜底。
# 正确性已与 cryptography 库交叉验证（见 tests）。

def _ed25519_verify_raw(pub32: bytes, msg: bytes, sig64: bytes) -> bool:
    p = 2 ** 255 - 19

    def _inv(x):
        return pow(x, p - 2, p)

    d = -121665 * _inv(121666) % p
    I = pow(2, (p - 1) // 4, p)                     # sqrt(-1) mod p

    def _xrecover(y):
        xx = (y * y - 1) * _inv(d * y * y + 1)
        x = pow(xx, (p + 3) // 8, p)
        if (x * x - xx) % p != 0:
            x = x * I % p
        if x % 2 != 0:
            x = p - x
        return x

    By = 4 * _inv(5) % p
    Bx = _xrecover(By)
    B = (Bx, By, 1, Bx * By % p)                    # 基点（扩展坐标）
    ident = (0, 1, 1, 0)

    def _add(P, Q):
        (x1, y1, z1, t1), (x2, y2, z2, t2) = P, Q
        a = (y1 - x1) * (y2 - x2) % p
        b = (y1 + x1) * (y2 + x2) % p
        c = 2 * t1 * t2 * d % p
        dd = 2 * z1 * z2 % p
        e, f, g, h = b - a, dd - c, dd + c, b + a
        return (e * f % p, g * h % p, f * g % p, e * h % p)

    def _mul(s, P):
        Q = ident
        while s > 0:
            if s & 1:
                Q = _add(Q, P)
            P = _add(P, P)
            s >>= 1
        return Q

    def _compress(P):
        (x, y, z, _) = P
        zi = _inv(z)
        x = x * zi % p
        y = y * zi % p
        return int.to_bytes(y | ((x & 1) << 255), 32, "little")

    def _decompress(s32):
        y = int.from_bytes(s32, "little")
        sign = y >> 255
        y &= (1 << 255) - 1
        if y >= p:
            return None
        xx = (y * y - 1) * _inv(d * y * y + 1) % p
        x = pow(xx, (p + 3) // 8, p)
        if (x * x - xx) % p != 0:
            x = x * I % p
        if (x * x - xx) % p != 0:
            return None
        if x % 2 != sign:
            x = p - x
        return (x, y, 1, x * y % p)

    if len(pub32) != 32 or len(sig64) != 64:
        return False
    A = _decompress(pub32)
    if A is None:
        return False
    R = _decompress(sig64[:32])                      # R 是点，不是标量
    if R is None:
        return False
    s = int.from_bytes(sig64[32:], "little")
    # 规范性检查（RFC 8032：S 必须 < L）。v1.11.48：此前用 2^252 近似，
    # 会误拒极小部分合法签名（<2^-127），改用完整 L 比较。
    if s >= 2 ** 252 + 27742317777372353535851937790883648493:
        return False
    # k = SHA512(R || A || M) —— 顺序按 RFC 8032：R 在前
    k = int.from_bytes(hashlib.sha512(sig64[:32] + pub32 + msg).digest(), "little")
    # RFC 8032: [S]B == R + [k]A
    L = 2 ** 252 + 27742317777372353535851937790883648493
    left = _mul(s, B)
    right = _add(R, _mul(k % L, A))
    return _hmac.compare_digest(_compress(left), _compress(right))


def verify_license_text(pub32: bytes, lic_text: str):
    """验证 License 文本（v2/v3/v4）。返回 (ok, 载荷dict 或 错误信息)。"""
    try:
        lic, msg, sig = license_payload_without_sig(lic_text)
    except Exception as e:
        return False, f"License 格式错误: {e}"

    ok = False
    try:  # 优先 cryptography（C 实现，快）
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PublicKey)
        Ed25519PublicKey.from_public_bytes(pub32).verify(sig, msg)
        ok = True
    except ImportError:
        ok = _ed25519_verify_raw(pub32, msg, sig)   # 纯 Python 兜底
    except Exception:
        ok = _ed25519_verify_raw(pub32, msg, sig)   # 签名不符时再兜底复核

    if not ok:
        return False, "Ed25519 验签失败"
    if lic.get("format") == "4":
        err = check_v4_fields(pub32, lic)
        if err:
            return False, err
    return True, lic


# ================================================================ 防回拨时钟

def _clock_state_paths():
    """时钟状态多副本路径：用户目录 + 系统目录。

    只依赖单一用户可写文件时，删掉它再把系统时钟回拨即可让过期
    License 复活。这里除用户副本外再写一份系统级副本（POSIX
    /var/lib/apelock、Windows %ProgramData%\\ApeLock），校验时取所有
    副本中的**最大日期**——删除单一副本不再能绕过。
    ``APELOCK_CLOCK_STATE`` 显式指定时替换用户副本（测试/部署覆盖）。
    """
    paths = []
    env = os.environ.get("APELOCK_CLOCK_STATE", "").strip()
    if env:
        paths.append(env)
    else:
        home = os.path.expanduser("~") or os.getcwd()
        paths.append(os.path.join(home, ".apelock", "clock.state"))
    if os.name == "nt":
        base = os.environ.get("ProgramData") or r"C:\ProgramData"
        paths.append(os.path.join(base, "ApeLock", "clock.state"))
    else:
        paths.append("/var/lib/apelock/clock.state")
    out = []
    for p in paths:
        if p and p not in out:
            out.append(p)
    return out


def _read_clock_date_file(path):
    """读取单个时钟状态文件；O_NOFOLLOW|O_NONBLOCK + S_ISREG——
    防止被符号链接/FIFO 替换后阻塞或投毒。损坏/可疑返回 None。"""
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_NONBLOCK", 0))
        if not _stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        with os.fdopen(fd, "r", encoding="utf-8") as f:
            fd = None
            return _compat_strptime_date(f.read().strip()[:10])
    except Exception:                                # noqa: BLE001
        return None
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def _time_source_flag_paths():
    """外部时间源失败标志文件（与时钟状态副本同目录）。"""
    out = []
    for p in _clock_state_paths():
        d = os.path.dirname(p)
        if d and d not in out:
            out.append(os.path.join(d, "time_source_failed.json"))
    return out


_time_source_failing = False   # 进程内：当前是否处于失败 episode（health 取或）


def _mark_time_source_failure(source):
    """记录外部时间源取时失败（fail-closed 要可观测，见 /api/health）。

    节流（两层）：失败 episode 内（进程内标志）直接返回；否则同一
    标志文件 60s 内只重写一次（按 mtime 判定，跨进程/重启有效）——
    否则每次 License 校验都写盘，可被放大成磁盘 I/O 消耗。写侧
    O_NOFOLLOW：标志文件被换成符号链接时，拒绝对其 O_TRUNC（任意
    可写文件被清空）。

    已知窗口：进程重启后、本进程首次失败刷新标志前，/api/health 可能
    短暂显示健康（陈旧标志已超 10 分钟被视为残留）。
    """
    global _time_source_failing
    if _time_source_failing:
        return          # 失败 episode 内：不重复写盘（删掉也不重写）
    _time_source_failing = True
    blob = json.dumps({"source": source,
                       "ts": datetime.datetime.now(
                           datetime.timezone.utc).isoformat()},
                      ensure_ascii=False).encode("utf-8")
    now = time.time()
    for p in _time_source_flag_paths():
        try:
            delta = now - os.stat(p).st_mtime
            # 仅当标志在 0..60s 的有效新鲜窗口内才跳过；时钟回拨导致
            # 的负差值视为陈旧 → 照常刷新，失败标志不会长期不更新。
            if 0 <= delta < 60:
                continue
        except OSError:
            pass
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC
                         | getattr(os, "O_NONBLOCK", 0)
                         | getattr(os, "O_NOFOLLOW", 0), 0o600)
            try:
                os.write(fd, blob)
            finally:
                os.close(fd)
        except OSError:
            continue


def _clear_time_source_failure():
    """清除失败标志（成功路径调用）。

    仅在确有失败记录（进程内 episode 或存在标志文件）时执行，避免
    每次成功校验都 unlink。删不掉（权限）时保留文件——/api/health
    会继续显示 failing，这是诚实的（无法证明已恢复）。
    """
    global _time_source_failing
    paths = _time_source_flag_paths()
    if not _time_source_failing and \
            not any(os.path.isfile(p) for p in paths):
        return
    _time_source_failing = False
    for p in paths:
        try:
            if os.path.isfile(p):
                os.remove(p)
        except OSError:
            continue


def _read_last_clock_date():
    last = None
    for p in _clock_state_paths():
        d = _read_clock_date_file(p)
        if d is not None and (last is None or d > last):
            last = d
    return last


def _write_clock_state(day):
    """把日期写入所有副本（尽最大努力；单点失败不影响其他副本）。

    O_NONBLOCK：状态文件被换成 FIFO 时，O_WRONLY 打开会阻塞等读端——
    非阻塞打开直接 ENXIO 失败，进入容错分支。
    """
    for p in _clock_state_paths():
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC
                         | getattr(os, "O_NONBLOCK", 0), 0o600)
            try:
                os.write(fd, day.isoformat().encode("ascii"))
            finally:
                os.close(fd)
        except OSError:
            continue


def trusted_today(now_date=None):
    """校验用"当前日期"，带防回拨下界（v1.11.51）。

    顺序：
      1) 显式 ``now_date`` 参数（测试/调用方指定）原样使用；
      2) 设 ``APELOCK_TIME_SOURCE=ntp|http`` 时用外部时间源；取不到
         **fail-closed**（返回 date.max，一切 License 判过期）并留下
         可观测标志（/api/health 的 time_source 字段）；
      3) 本机日期。
    并维持**日期单调下界**：日期早于历史最大日期（多副本记录于
    APELOCK_CLOCK_STATE / ~/.apelock/clock.state / 系统目录）时按历史
    最大日期计算。

    ⚠️ 诚实声明：这是**软约束**（提高回拨成本），不是密码学边界——
    状态文件都在最终用户可写的文件系统里，删掉/改写即可重置；要根治
    必须做服务端在线校验或签名时间戳。运行端另有 tsfloor 时间地板
    （packer 生成的门禁），同属软约束。
    """
    if now_date is not None:
        return now_date.date() if isinstance(now_date, datetime.datetime) \
            else now_date
    today = datetime.date.today()
    src = os.environ.get("APELOCK_TIME_SOURCE", "").strip().lower()
    if src in ("ntp", "http"):
        try:
            from .timecheck import now as _tc_now
            ts = _tc_now(source=src, fallback="fail")
            today = (datetime.datetime(1970, 1, 1)
                     + datetime.timedelta(seconds=ts)).date()
            _clear_time_source_failure()
        except Exception:                            # noqa: BLE001
            # fail-closed：date.max 使一切 License 判过期；留标志供
            # /api/health 观测，运维不会只看到"批量过期"而无所适从。
            _mark_time_source_failure(src)
            return datetime.date.max
    last = _read_last_clock_date()
    if last is not None and today < last:
        today = last
    if last is None or today > last:
        _write_clock_state(today)
    return today


def check_license_gates(lic: dict, current_fp: str = "", product: str = "",
                        revoked_ids=(), now_date=None):
    """校验 License 门禁（生效/有效期/机器/产品/吊销）。None=通过。"""
    today = trusted_today(now_date)
    not_before = lic.get("not_before") or ""
    if not_before:
        try:
            if today < _compat_strptime_date(not_before):
                return f"License 尚未生效（{not_before}）"
        except ValueError:
            return f"License 生效日期格式错误: {not_before}"
    expiry = lic.get("expiry") or ""
    if expiry:
        try:
            if today > _compat_strptime_date(expiry):
                return f"License 已于 {expiry} 过期"
        except ValueError:
            return f"License 有效期格式错误: {expiry}"
    if product and (lic.get("product") or "") != product:
        return "License 产品名不匹配"
    lid = lic.get("license_id") or ""
    if lid and lid in set(revoked_ids or ()):
        return f"License 已被吊销（{lid}）"
    bind = lic.get("machine_fp") or ""
    # v1.1 多机绑定：machine_fp 支持逗号分隔多个指纹（如 "fp1,fp2"）
    if bind and current_fp and current_fp not in [
            x.strip() for x in bind.split(",")]:
        return "License 与本机不匹配（机器指纹不符）"
    # v1.0 CI 许可：features 含 ci=N 时走本地计数限次
    feats = parse_features(lic.get("features") or "")
    if "ci" in feats:
        limit = feats["ci"] if isinstance(feats["ci"], int) else 100
        used = check_ci_usage(lic, limit)
        # 运行端可通过 APELOCK_CI_USED 环境变量读取本次序号（可选上报）
        import os as _os
        _os.environ["APELOCK_CI_USED"] = str(used)
    return None


def cross_check_self_test(times: int = 50) -> bool:
    """自检：cryptography 签名 ↔ 纯 Python 验签交叉验证。"""
    Ed25519PrivateKey, _, _, _ = _require_cryptography()
    for i in range(times):
        priv = Ed25519PrivateKey.generate()
        raw_pub = priv.public_key().public_bytes(
            __import__("cryptography.hazmat.primitives.serialization",
                       fromlist=["Encoding"]).Encoding.Raw,
            __import__("cryptography.hazmat.primitives.serialization",
                       fromlist=["PublicFormat"]).PublicFormat.Raw)
        msg = f"apelock-selftest-{i}-中文消息".encode()
        sig = priv.sign(msg)
        if not _ed25519_verify_raw(raw_pub, msg, sig):
            return False
        bad = bytearray(sig)
        bad[10] ^= 0x40
        if _ed25519_verify_raw(raw_pub, msg, bytes(bad)):
            return False
    return True


# ================================================================ v1.0 CI 许可
# features 语法：逗号分隔功能位，可带上限 "ci=500"。示例："ci=500,ai"
# CI 档语义：仅允许集成测试/冒烟场景运行，本地计数器限次；防 CI 档被当生产档分发。
# 诚实边界：计数文件可被删除（软限制）；硬约束由 expiry/machine_fp 承担。

def parse_features(features: str) -> dict:
    """features 串 → {name: limit}。无上限功能位 limit=None。"""
    out = {}
    for part in (features or "").split(","):
        part = part.strip()
        if not part:
            continue
        if "=" in part:
            k, v = part.split("=", 1)
            try:
                out[k.strip()] = int(v.strip())
            except ValueError:
                out[k.strip()] = None
        else:
            out[part] = None
    return out


CI_KEY_ENV = "APELOCK_CI_KEY"


def _ci_home() -> str:
    import os
    return os.environ.get("APELOCK_HOME") or os.path.expanduser("~/.apelock")


def ci_key_generate(path: str = "") -> tuple:
    """生成服务端下发的独立 CI 计数密钥（32 字节）。返回 (path, hex)。"""
    import os
    import secrets
    raw = secrets.token_bytes(32)
    path = path or os.path.join(_ci_home(), "ci_key.bin")
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    with open(path, "wb") as f:
        f.write(raw)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return os.path.abspath(path), raw.hex()


def _ci_key_raw() -> bytes:
    """读取独立 CI 密钥：APELOCK_CI_KEY（hex/base64）或 ~/.apelock/ci_key.bin。

    v1.11.40 安全修复：旧实现用 .lic 里的 signature 派生 MAC 密钥——而
    signature 是公开的，任何人可离线重算 MAC 把计数改成任意值。计数密钥
    必须是与 .lic/产物无关的独立秘密（由签发方线下下发给 CI 机器）。
    """
    import base64
    import os
    v = (os.environ.get(CI_KEY_ENV) or "").strip()
    if v:
        try:
            if len(v) == 64 and all(c in "0123456789abcdefABCDEF" for c in v):
                return bytes.fromhex(v)
            return base64.b64decode(v, validate=True)
        except Exception:
            raise PermissionError(
                "ApeLock: %s 格式错误（需要 32 字节 hex 或 base64）"
                % CI_KEY_ENV)
    p = os.path.join(_ci_home(), "ci_key.bin")
    if os.path.isfile(p):
        with open(p, "rb") as f:
            raw = f.read()
        if len(raw) >= 16:
            return raw
    return b""


def _ci_mac_key(license_id: str) -> bytes:
    import hashlib as _hl
    import hmac as _hm
    raw = _ci_key_raw()
    if not raw:
        raise PermissionError(
            "ApeLock: CI 许可缺少独立计数密钥。请向供应商索取 ci_key.bin，"
            "设置环境变量 %s 或放到 ~/.apelock/ci_key.bin。"
            "（旧版用 .lic 公开签名派生密钥，计数可被离线伪造，已废弃）"
            % CI_KEY_ENV)
    return _hm.new(raw, b"apelock-ci-counter|" + license_id.encode(),
                   _hl.sha256).digest()


def _ci_counter_path(license_id: str) -> str:
    import os
    import re
    base = _ci_home()
    os.makedirs(base, exist_ok=True)
    key = re.sub(r"[^A-Za-z0-9_.-]", "_", license_id or "default")[:64]
    return os.path.join(base, "ci_usage_%s.json" % key)


def check_ci_usage(lic_fields: dict, limit: int) -> int:
    """CI 档运行计数：返回本次运行序号；超限抛 PermissionError。

    计数文件 HMAC 密钥来自服务端下发的独立机密（见 ``_ci_mac_key``），
    不再由公开的 license 签名派生。计数文件被改写 → MAC 校验失败直接
    拒绝（不再静默归零）；删文件仍会重新计数——这是文档化的软限制，
    硬约束由 expiry/machine_fp 承担。
    """
    import hashlib as _hl
    import hmac as _hm
    import json as _js
    import os
    import time as _t
    lid = lic_fields.get("license_id", "")
    path = _ci_counter_path(lid)
    mac_key = _ci_mac_key(lid)
    now = int(_t.time())
    used = 0
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                rec = _js.load(f)
            want = _hm.new(mac_key, str(rec["used"]).encode(),
                           _hl.sha256).hexdigest()
            if not _hm.compare_digest(str(rec.get("mac", "")), want):
                raise PermissionError(
                    "ApeLock: CI 计数文件 MAC 校验失败（%s）。计数文件被"
                    "篡改或来自其他 CI 密钥——删除前请联系供应商确认。" % path)
            used = int(rec["used"])
        except PermissionError:
            raise
        except Exception:
            raise PermissionError(
                "ApeLock: CI 计数文件损坏（%s），拒绝继续计数" % path)
    used += 1
    if used > limit:
        raise PermissionError(
            "ApeLock: CI 许可运行次数已达上限（%d/%d）。" % (used - 1, limit) +
            "生产部署请换用正式许可（features 不含 ci）。")
    rec = {"used": used, "ts": now}
    rec["mac"] = _hm.new(mac_key, str(used).encode(), _hl.sha256).hexdigest()
    with open(path, "w", encoding="utf-8") as f:
        _js.dump(rec, f)
    return used
