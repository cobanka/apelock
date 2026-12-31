# -*- coding: utf-8 -*-
"""
ApeLock 短期票据协议（v1.11.55，反破解 P0-1 落地）
=====================================================
解决复盘攻击里「拿到产物 + 同机文件即可离线还原」的问题：

- 旧 ``--outer-key-url``：从固定 URL 拉**裸 32B key** 写环境变量。
  攻击者读出存根里的 URL 即可无限重放；服务端无授权、无时效、无撤销，
  拷走产物到任意机器都能解密。
- 新票据模式（``--high-security`` / ``--level L5`` 强制）：
  key 由服务端用 Ed25519 私钥签成**短期票据**，载荷绑定机器指纹、产品、
  有效期、撤销 sid 与唯一 nonce（服务端登记防重复签发）。运行端验签后取 key 注入环境
  变量给 C 运行时。攻击者拷走产物到未授权机器 → 指纹不匹配 → 服务端拒绝
  发票据；即使抓到票据，TTL 到期即失效，服务端拉黑 sid 立即断供。

票据文本格式（ASCII，可直接放 URL 响应体）：
    v1.<b64url(payload_json)>.<b64url(ed25519_sig64)>
签名输入为 ``b"v1." + b64url(payload)``（域分离，防止跨协议重放）。

验签源码来自 ``license._ed25519_verify_raw``（单一真相源，已与 cryptography
交叉验证），通过 inspect 提取后注入运行端 stub——运行端是独立 .py，不依赖
apelock 包。
"""

import base64
import hashlib
import hmac as _hmac
import inspect
import json
import os
import secrets
import time

_TICKET_VERSION = 1
_DEFAULT_TTL = 900          # 15 分钟；够单次启动，抓包重放窗口极小
_TOKEN_PREFIX = "v1."


# ---------------------------------------------------------------- 验签源码
def _extract_verify_source() -> str:
    """从 license.py 提取纯 Python Ed25519 验签源码（单一真相源）。

    构建端有 apelock 包，inspect 可用；冻结/异常时回退到内置副本。
    """
    try:
        from .license import _ed25519_verify_raw
        return inspect.getsource(_ed25519_verify_raw)
    except Exception:
        return _ED25519_VERIFY_FALLBACK


# 与 license._ed25519_verify_raw 等价的副本（仅 inspect 失败时使用）。
_ED25519_VERIFY_FALLBACK = '''\
def _ed25519_verify_raw(pub32, msg, sig64):
    p = 2 ** 255 - 19
    def _inv(x): return pow(x, p - 2, p)
    d = -121665 * _inv(121666) % p
    I = pow(2, (p - 1) // 4, p)
    def _xrecover(y):
        xx = (y * y - 1) * _inv(d * y * y + 1)
        x = pow(xx, (p + 3) // 8, p)
        if (x * x - xx) % p != 0: x = x * I % p
        if x % 2 != 0: x = p - x
        return x
    By = 4 * _inv(5) % p
    Bx = _xrecover(By)
    B = (Bx, By, 1, Bx * By % p)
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
            if s & 1: Q = _add(Q, P)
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
        if y >= p: return None
        xx = (y * y - 1) * _inv(d * y * y + 1) % p
        x = pow(xx, (p + 3) // 8, p)
        if (x * x - xx) % p != 0: x = x * I % p
        if (x * x - xx) % p != 0: return None
        if x % 2 != sign: x = p - x
        return (x, y, 1, x * y % p)
    L = 2 ** 252 + 27742317777372353535851937790883648493
    if len(pub32) != 32 or len(sig64) != 64: return False
    A = _decompress(pub32)
    R = _decompress(sig64[:32])
    if A is None or R is None: return False
    s = int.from_bytes(sig64[32:], "little")
    if s >= L: return False
    k = int.from_bytes(hashlib.sha512(sig64[:32] + pub32 + msg).digest(), "little")
    return _hmac.compare_digest(_compress(_mul(s, B)),
                                _compress(_add(R, _mul(k % L, A))))
'''

ED25519_VERIFY_SOURCE = _extract_verify_source()

_VERIFIER = {}


def _get_verifier():
    if "f" not in _VERIFIER:
        ns = {"hashlib": hashlib, "_hmac": _hmac}
        exec(ED25519_VERIFY_SOURCE, ns)  # noqa: S102  自有可信源码
        _VERIFIER["f"] = ns["_ed25519_verify_raw"]
    return _VERIFIER["f"]


# ---------------------------------------------------------------- 编解码
def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _canonical(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _signing_message(body_b64: str) -> bytes:
    return (_TOKEN_PREFIX + body_b64).encode("ascii")


# ---------------------------------------------------------------- 签发（服务端/构建端）
def build_ticket(priv_key, key32: bytes, machine_fp: str, product: str = "",
                 ttl: int = _DEFAULT_TTL, now: int = 0, sid: str = "",
                 nonce: str = "") -> str:
    """用 Ed25519 私钥签发票据。

    priv_key: cryptography 的 Ed25519PrivateKey（或任何有 .sign(bytes) 的对象）。
    key32: 32 字节产品 outer key（payload 里以 hex 承载）。
    machine_fp: 绑定机器指纹（32 hex）；运行端必须完全匹配。
    product: 产品标识；运行端内嵌值必须匹配（空表示不校验）。
    ttl: 有效期秒；now: 签发时刻 epoch（0=当前）。
    sid: 撤销标识（默认取 key 哈希）；nonce: 唯一标识（默认 8 字节 hex，
    由服务端登记防重复签发；抓包重放仍由 TTL + sid 撤销约束）。
    """
    if len(key32) != 32:
        raise ValueError("票据 key 必须为 32 字节")
    now = int(now or time.time())
    payload = {
        "v": _TICKET_VERSION,
        "k": key32.hex(),
        "fp": str(machine_fp or ""),
        "prd": str(product or ""),
        "iat": now,
        "exp": now + max(1, int(ttl)),
        "sid": str(sid or hashlib.sha256(key32).hexdigest()[:16]),
        "n": str(nonce or secrets.token_hex(8)),
    }
    body = _b64e(_canonical(payload))
    sig = priv_key.sign(_signing_message(body))
    return _TOKEN_PREFIX + body + "." + _b64e(sig)


# ---------------------------------------------------------------- 验票（运行端/构建端）
def verify_ticket(ticket: str, pub32: bytes, machine_fp: str = "",
                  product: str = "", now: int = 0,
                  ttl_skew: int = 300, engine: str = "") -> tuple:
    """验签并解析票据，返回 (key32, payload)。失败抛 ValueError。

    ttl_skew: 允许的时钟回拨容差。票据 iat 来自签名载荷，攻击者不可改；
    校验 ``now >= iat - skew`` 可阻止「回拨系统时间让 exp 永不过期」。

    v1.11.61：``engine="rust"``（或 ``APELOCK_TICKET_ENGINE=rust``）改用
    Rust 核心验签；默认仍是纯 Python/cryptography，保持运行端自包含。
    """
    engine = (engine or os.environ.get("APELOCK_TICKET_ENGINE", "")
              ).strip().lower()
    if engine == "rust":
        from . import rust_rt
        if not rust_rt.available():
            raise RuntimeError(
                "APELOCK_TICKET_ENGINE=rust 但 apelock-rt 未构建；"
                "运行 scripts/build_rust_rt.ps1")
        report = rust_rt.verify_ticket(
            ticket, pub32, machine_fp=machine_fp, product=product,
            now=now, ttl_skew=ttl_skew)
        if not report.get("ok"):
            raise ValueError(report.get("error") or "票据验签失败")
        key_hex = report.get("key") or ""
        try:
            key32 = bytes.fromhex(key_hex)
        except ValueError:
            key32 = b""
        if len(key32) != 32:
            raise ValueError("apelock-rt 返回的票据 key 无效")
        return key32, report.get("payload") or {}
    if not isinstance(ticket, str) or not ticket.startswith(_TOKEN_PREFIX):
        raise ValueError("票据格式错误（缺少 v1. 前缀）")
    parts = ticket.strip().split(".")
    if len(parts) != 3:
        raise ValueError("票据格式错误（应为三段）")
    body, sig64 = parts[1], parts[2]
    try:
        raw = _b64d(body)
        sig = _b64d(sig64)
    except Exception as e:
        raise ValueError("票据 base64 解码失败: %s" % e)
    if not _get_verifier()(pub32, _signing_message(body), sig):
        raise ValueError("票据 Ed25519 验签失败")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except Exception as e:
        raise ValueError("票据载荷 JSON 解析失败: %s" % e)
    if payload.get("v") != _TICKET_VERSION:
        raise ValueError("票据版本不支持: %r" % payload.get("v"))
    # v1.11.91：nonce 必须存在且长度受限。它是票据唯一标识，配合服务端
    # 有界登记防止重复签发；真正的抓包重放仍由 TTL + sid 撤销限制。
    nonce = str(payload.get("n", ""))
    if not nonce or len(nonce) > 64 or any(ord(c) < 32 for c in nonce):
        raise ValueError("票据 nonce 字段损坏")
    now = int(now or time.time())
    try:
        exp, iat = int(payload["exp"]), int(payload["iat"])
    except Exception:
        raise ValueError("票据时间字段损坏")
    if now < iat - ttl_skew:
        raise ValueError("票据尚未生效或系统时间被回拨")
    if now > exp:
        raise ValueError("票据已过期")
    if machine_fp and not _hmac.compare_digest(str(payload.get("fp", "")), machine_fp):
        raise ValueError("票据机器指纹不匹配")
    if product and not _hmac.compare_digest(str(payload.get("prd", "")), product):
        raise ValueError("票据产品不匹配")
    try:
        key32 = bytes.fromhex(payload["k"])
    except Exception:
        raise ValueError("票据 key 字段损坏")
    if len(key32) != 32:
        raise ValueError("票据 key 必须 32 字节")
    return key32, payload


def ticket_pub_from_hex(text: str) -> bytes:
    """从 64 hex 字符串解析裸公钥；容错去空白/冒号。"""
    cleaned = "".join(c for c in text.strip() if c not in " \t\r\n:")
    pub = bytes.fromhex(cleaned)
    if len(pub) != 32:
        raise ValueError("票据公钥必须为 64 位 hex（32 字节）")
    return pub


# ---------------------------------------------------------------- 构建端拉取
def fetch_key(url: str, pub32: bytes = b"", machine_fp: str = "",
              product: str = "", timeout: int = 15) -> bytes:
    """构建端从 URL 取 key：优先按票据验签，回退裸 32B（兼容）。

    high-security 路径必须提供 pub32，否则拒绝裸 key（防止绕过票据）。
    """
    import urllib.request
    if not url.startswith("https://"):
        raise ValueError("--outer-key-url 仅支持 https://")
    try:
        raw = urllib.request.urlopen(url, timeout=timeout).read(8192)
    except Exception as e:
        raise RuntimeError("票据 URL 拉取失败: %s" % e)
    text = raw.decode("ascii", "replace").strip()
    if text.startswith(_TOKEN_PREFIX):
        if not pub32:
            raise ValueError("服务端返回票据但未提供 --ticket-pub（拒绝裸 key 回退）")
        key, _ = verify_ticket(text, pub32, machine_fp, product)
        return key
    if pub32:
        raise ValueError("提供了 --ticket-pub 但服务端未返回票据（拒绝无签名裸 key）")
    try:
        key = bytes.fromhex(text)
    except Exception:
        key = raw.strip()
    if len(key) != 32:
        raise ValueError("外部密钥必须为 32 字节，实际 %d" % len(key))
    return key


# ---------------------------------------------------------------- 运行端 stub 源码
def stub_verifier_source(fp_components: str = "base") -> str:
    """生成注入运行端 stub 的验签 + 取 key 源码（自包含，仅标准库）。

    注入后调用约定：``_ap_ticket_key(url, pub_hex, product, env_name)``
    返回 32B key，并把 key 的 hex 写入 env 供 C 运行时 getenv 读取。
    机器指纹由内嵌的 ``_apel_tfp()`` 实时计算（与 machine_fingerprint 逐字节
    等价），用于校验票据 fp 字段——攻击者拷走产物到别的机器指纹不符，
    即使拿到票据也无法通过。失败一律 ``sys.exit(11)``（fail-closed）。
    """
    from .fingerprint import runtime_source
    fp_src = runtime_source(fp_components, fn_name="_apel_tfp")
    return '''\
# ---- v1.11.55 短期票据验签（Ed25519，自包含；反破解 P0-1）----
import os as _ap_os, sys as _ap_sys
import base64 as _ap_b64, hashlib as _ap_hash, hmac as _ap_hmac
import json as _ap_json, time as _ap_time, urllib.request as _ap_uq
# 验签源码（inspect 提取自 license.py）使用 hashlib/_hmac 原名，此处补齐绑定
import hashlib, hmac as _hmac
__FP_SRC__
__VERIFY_SRC__
def _ap_ticket_key(url, pub_hex, product, env_name):
    def _die(msg):
        _ap_sys.stderr.write('ApeLock: ' + msg + '\\n')
        _ap_sys.exit(11)
    def _b64d(t):
        return _ap_b64.urlsafe_b64decode(t + '=' * (-len(t) % 4))
    if not str(url).startswith('https://'):
        _die('ticket url must be https')
    try:
        _pub = bytes.fromhex(''.join(c for c in pub_hex if c not in ' \\t\\r\\n:'))
        _myfp = _apel_tfp()
        # 票据端点需按请求机器指纹签发；用查询参数告知服务端本机指纹。
        _sep = '&' if '?' in url else '?'
        _req = url + _sep + 'fp=' + _myfp
        _txt = _ap_uq.urlopen(_req, timeout=15).read(8192).decode('ascii', 'replace').strip()
    except Exception:
        _die('ticket fetch failed')
    if not _txt.startswith('v1.'):
        _die('ticket format invalid (refuse unsigned key)')
    _parts = _txt.split('.')
    if len(_parts) != 3:
        _die('ticket format invalid')
    _body, _sig = _parts[1], _parts[2]
    try:
        _ok = _ed25519_verify_raw(_pub, ('v1.' + _body).encode('ascii'), _b64d(_sig))
    except Exception:
        _ok = False
    if not _ok:
        _die('ticket signature invalid')
    try:
        _p = _ap_json.loads(_b64d(_body).decode('utf-8'))
        _exp, _iat = int(_p['exp']), int(_p['iat'])
    except Exception:
        _die('ticket payload invalid')
    _now = int(_ap_time.time())
    if _now > _exp:
        _die('ticket expired')
    if _now < _iat - 300:
        _die('ticket not valid / clock rollback')
    if not _ap_hmac.compare_digest(str(_p.get('fp', '')), _myfp):
        _die('ticket machine fingerprint mismatch')
    if product and not _ap_hmac.compare_digest(str(_p.get('prd', '')), product):
        _die('ticket product mismatch')
    _nonce = str(_p.get('n', ''))
    if (not _nonce or len(_nonce) > 64
            or any(ord(c) < 32 for c in _nonce)):
        _die('ticket nonce invalid')
    try:
        _key = bytes.fromhex(_p['k'])
    except Exception:
        _die('ticket key invalid')
    if len(_key) != 32:
        _die('ticket key must be 32 bytes')
    _ap_os.environ[env_name] = _key.hex()
    return _key
'''.replace("__VERIFY_SRC__", ED25519_VERIFY_SOURCE).replace("__FP_SRC__", fp_src)
