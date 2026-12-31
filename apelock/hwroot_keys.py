# -*- coding: utf-8 -*-
"""硬件根派生的密钥层级（v1.11.81）
=====================================
单一硬件根 seed → 每产品子密钥 → 每租户子密钥 → 每会话密钥。
所有推导都是确定性的 HMAC-SHA256 链 + 计数器扩展，便于跨语言复现与审计。

    root_seed（由 ``license hwroot seal`` 保护）
        └─ product key   = HMAC(root, "apelock/hwroot/v1/product:" + product)
            └─ tenant key = HMAC(product, "apelock/hwroot/v1/tenant:" + tenant)
                └─ session = expand(tenant, "session:" + nonce, length)

**边界**：派生不是认证加密，也不是密钥托管。root seed 一旦从 seal 解出，
同机 root/admin 仍可复现所有子密钥；salt/seed 轮换后旧会话密钥立即失效，
但已发出的许可证要按 docs/SALT_ROTATION.md §5 重新签发。
"""

import hashlib
import hmac

DOMAIN = b"apelock/hwroot/v1/"


class KeyHierarchyError(Exception):
    """密钥层级输入不合法。"""


def _label(kind: str, value: str) -> bytes:
    if not isinstance(value, str) or not value:
        raise KeyHierarchyError("%s 不能为空" % kind)
    if "\x00" in value or len(value) > 256:
        raise KeyHierarchyError("%s 含 NUL 或超过 256 字符" % kind)
    return DOMAIN + kind.encode("ascii") + b":" + value.encode("utf-8")


def root_from_seed(seed: bytes) -> bytes:
    """把任意长度 root seed 归一成 32 字节根密钥。"""
    if not isinstance(seed, (bytes, bytearray)) or not seed:
        raise KeyHierarchyError("root seed 不能为空")
    return hmac.new(bytes(seed), DOMAIN + b"root", hashlib.sha256).digest()


def product_key(root: bytes, product: str) -> bytes:
    return hmac.new(root, _label("product", product), hashlib.sha256).digest()


def tenant_key(prod_key: bytes, tenant: str = "default") -> bytes:
    return hmac.new(prod_key, _label("tenant", tenant), hashlib.sha256).digest()


def expand(secret: bytes, nonce: bytes = b"", length: int = 32) -> bytes:
    """HKDF-like 计数器扩展；nonce 参与标签，保证会话隔离。"""
    if not isinstance(secret, (bytes, bytearray)) or not secret:
        raise KeyHierarchyError("派生密钥不能为空")
    if not isinstance(length, int) or not 1 <= length <= 128:
        raise KeyHierarchyError("派生长度须在 1..128")
    if not isinstance(nonce, (bytes, bytearray)):
        raise KeyHierarchyError("nonce 必须是 bytes")
    label = DOMAIN + b"session:" + bytes(nonce).hex().encode("ascii")
    out = b""
    counter = 1
    while len(out) < length:
        out += hmac.new(bytes(secret), label + bytes([counter]),
                        hashlib.sha256).digest()
        counter += 1
    return out[:length]


def derive_session(seed: bytes, product: str, tenant: str = "default",
                   nonce: bytes = b"", length: int = 32) -> dict:
    """一步派生，返回 {"key", "path", "fingerprint"}（不含 root 明文）。"""
    root = root_from_seed(seed)
    prod = product_key(root, product)
    tenant_k = tenant_key(prod, tenant)
    key = expand(tenant_k, nonce, length)
    return {
        "key": key,
        "path": "root/product:%s/tenant:%s/nonce:%s" % (
            product, tenant, bytes(nonce).hex()[:16] or "-"),
        "fingerprint": hashlib.sha256(key).hexdigest()[:16],
    }


def fingerprint(key: bytes) -> str:
    """短指纹，只用于日志/审计，不作为授权依据。"""
    return hashlib.sha256(bytes(key or b"")).hexdigest()[:16]
