# -*- coding: utf-8 -*-
"""
ApeLock 猿锁 · 加壳与加载器生成模块（v0.3.0）
==============================================
编码方向：

    源码 ──compile──▶ code ──marshal──▶ 字节流 ──zlib──▶ payload
        ──cipher──▶ 密文 (+认证标签) ──Base64──▶ 内嵌载荷

cipher 两种：
- prf（默认，纯标准库）：SHA-256 计数器模式伪随机流加密
    keystream = SHA256(key ‖ nonce ‖ counter) 逐块拼接
    tag = HMAC-SHA256(key, ct) —— encrypt-then-MAC，防篡改
    相比 v0.2.0 的循环 XOR：密钥流不重复、与位置相关，
    消除 zlib/marshal 头部已知明文导致的密钥泄露风险
- aes（可选，需 cryptography）：AES-256-GCM 认证加密，与规划一致

运行门禁（加载器明文部分，防君子级别；硬保护按规划在阶段二 C 运行时）：
- --expiry YYYY-MM-DD   有效期
- --bind <指纹>          机器绑定
- --license pub.pem      Ed25519 许可证（公钥嵌入，私钥侧签发 .lic）
"""

import base64
import hashlib
import hmac as _hmac_mod
import random
from typing import Any, List, Tuple

from .compat import randbytes
from .fingerprint import runtime_source as _fingerprint_runtime_source
from .layers_codec import decoder_source, encode_layers
from .timecheck import runtime_source as _time_runtime_source
from .transforms import rand_name

# v1.11.29 构建期占位符：loader 骨架里的待回填位。运行端把真实值还原为
# 这些 token 后重哈希——基线与内层密钥材料都锚定在"骨架态"的字节上。
SELF_SHA_TOKEN = "APELOCK_SELF_SHA_PLACEHOLDER"
OUTER_B64_TOKEN = "APELOCK_OUTER_B64_PLACEHOLDER"
LAYERS_TOKEN = "APELOCK_LAYERS_PLACEHOLDER"

VERSION = "1.11.92"

_CHUNK = 96          # Base64 分行宽度
_NONCE = 16          # PRF nonce 字节数
_AES_NONCE = 12      # GCM nonce 字节数

# RFC 8032 标准基点（Ed25519），压缩编码 = 0x58 + 0x66*31
_B_COMPRESSED_HEX = "58" + "66" * 31


# ================================================================ PRF 流加密

def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    """SHA-256 计数器模式密钥流。"""
    out = bytearray()
    counter = 0
    while len(out) < length:
        out += hashlib.sha256(key + nonce + counter.to_bytes(8, "big")).digest()
        counter += 1
    return bytes(out[:length])


def _stream_xor(data: bytes, key: bytes, nonce: bytes) -> bytes:
    ks = _keystream(key, nonce, len(data))
    return bytes(a ^ b for a, b in zip(data, ks))


def _derive_key(seed: bytes, nonce: bytes, ctx: bytes) -> bytes:
    """【加固项 2】载荷层密钥派生（构建端与加载器严格对偶）。

        real_key = SHA256(seed ‖ nonce ‖ ctx)

    v0.4.0 把 32 字节密钥**明文**写进 layers 元组 —— 攻击者静态读文件
    就能拿到完整密钥离线解密，根本不需要运行程序。现在文件里只存
    seed，real_key 由加载器在运行时派生；ctx 为空表示不绑机器，
    传入机器指纹十六进制串则表示密钥与主机绑定（产物拷贝到别机即废）。
    """
    return hashlib.sha256(seed + nonce + ctx).digest()


def pack_payload(payload: bytes, rounds: int, cipher: str, rng: random.Random,
                 bind_ctx: bytes = b"", outer_key: bytes = b"",
                 inner_encode: bool = True, enc: str = "b64"
                 ) -> Tuple[bytes, List[Any]]:
    """加壳。返回 (final_b64: bytes, layers: list)。

    prf 模式 layers = [("prf", seed, nonce, tag), ...]（编码顺序）
    aes 模式 layers = [("aes", seed, nonce, None)]
    —— 注意第一项是 seed 而不是密钥本身（见 _derive_key）。

    bind_ctx : 机器指纹（--keybind）
    outer_key: 外部密钥（--outer-key），构建端/运行端都必须提供
    inner_encode: True（旧行为）= 每轮后 b64 转码（文本膨胀 33%/轮）；
                  False（v1.11.30 紧凑）= 轮间保持原始密文，仅终层编码
    enc: 终层编码 "b64"（默认）/ "b85"（RFC1924，膨胀 25% 更小）
    """
    layers = []
    data = payload
    if outer_key:
        bind_ctx = bind_ctx + b"|outer|" + outer_key
    if cipher == "aes":
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        seed, nonce = randbytes(rng, 32), randbytes(rng, _AES_NONCE)
        key = _derive_key(seed, nonce, bind_ctx)
        ct = AESGCM(key).encrypt(nonce, data, None)   # ct ‖ 16B tag
        layers.append(("aes", seed, nonce, None))
        if inner_encode or enc != "b85":
            return base64.b64encode(ct), layers
        return base64.b85encode(ct), layers

    for _ in range(max(1, rounds)):
        seed, nonce = randbytes(rng, 32), randbytes(rng, _NONCE)
        key = _derive_key(seed, nonce, bind_ctx)
        ct = _stream_xor(data, key, nonce)
        tag = _hmac_mod.new(key, ct, hashlib.sha256).digest()
        layers.append(("prf", seed, nonce, tag))
        data = base64.b64encode(ct) if inner_encode else ct
    if not inner_encode:
        data = base64.b85encode(data) if enc == "b85" \
            else base64.b64encode(data)
    return data, layers


# ================================================================ 载荷内嵌格式

def _bytes_literal(data: bytes) -> str:
    # 单一字面量（repr）：避免大文件把 base64 拆成成千上万个相邻字符串字面量
    # 拼接——那种写法在超大 payload 下逼近单模块常量数上限、解析器递归更深。
    # payload_b64 本就是 base64，decode 步骤仍走 b64decode，行为不变；常量数降为 1。
    return repr(data)


def _layers_literal(layers, rng, dec_fn: str) -> str:
    """v1.11.57 P1-2：层表不再以明文元组写入存根。

    编码后只留下一个 hex 串 + 32B XOR 掩码，运行端用 ``dec_fn`` 还原。
    这不是密码学保护（掩码与数据同处存根），只抬高静态分析成本。
    """
    blob_hex, key_hex = encode_layers(layers, rng)
    return f"{dec_fn}('{blob_hex}', '{key_hex}')"


def license_bind_bytes(pubkey, expiry: str, bind_fp: str,
                       lic_name: str) -> bytes:
    """许可证配置的密钥派生因子（v1.11.31）。

    把 ``pubkey/expiry/bind_fp/lic_name`` 绑定进载荷密钥派生：只改存根
    里的 ``"pubkey": None`` 会让派生密钥变化 → 载荷 HMAC 失败（exit 4），
    不再是一行改配置就能跳过许可证门禁。**不是签名**：攻击者若已提取
    盐/密钥，仍可重加密伪造；真正的外部机密请用 ``--outer-key``。
    """
    if not pubkey:
        return b""
    return (b"|liccfg|" + bytes(pubkey)
            + b"|" + (expiry or "").encode("utf-8")
            + b"|" + (bind_fp or "").encode("utf-8")
            + b"|" + (lic_name or "").encode("utf-8"))



def gate_cfg_bytes(expiry: str, bind_fp: str, lic_name: str,
                   product: str, revoked, time_source: str,
                   time_fallback: str, anti_vm: bool,
                   private: bool) -> bytes:
    """门禁字段绑定因子（v1.11.34 P1-1）。

    把 rt c 存根 cfg 里**可被明文改值**的门禁字段（bind_fp/expiry/
    revoked/product/time_source/time_fallback/anti_vm/private）
    规范化后绑定进载荷密钥派生：改任何一项 → HMAC 失败（exit 4）。
    与 v1.11.31 的 liccfg 同理——不是签名，是抬高门槛；规范序：
    anti_vm|bind_fp|expiry|private|product|revoked|time_fallback|
    time_source（字母序），值内 '|' 与换行在构建端剥除。
    """
    def _s(v):
        out = str(v or "")
        for bad in ("|", chr(10), chr(13)):
            out = out.replace(bad, "")
        return out
    items = [
        ("anti_vm", "1" if anti_vm else "0"),
        ("bind_fp", _s(bind_fp)),
        ("expiry", _s(expiry)),
        ("private", "1" if private else "0"),
        ("product", _s(product)),
        ("revoked", _s(",".join(str(x) for x in (revoked or ())))),
        ("time_fallback", _s(time_fallback)),
        ("time_source", _s(time_source)),
    ]
    items.sort(key=lambda kv: kv[0])
    return (
            "|".join("%s=%s" % kv for kv in items).encode("utf-8"))


# ================================================================ 运行时代码片段

def _fingerprint_runtime_src(fp_fn: str, h_n: str) -> str:
    """机器指纹运行时片段（与 license.machine_fingerprint 同算法）。"""
    return (
        f"def {fp_fn}():\n"
        f"    _node = {fp_fn}_u.getnode()\n"
        f"    _mac = None if (_node >> 40) & 1 else '{{:012x}}'.format(_node)\n"
        f"    _parts = [{fp_fn}_p.system(), {fp_fn}_p.node(), {fp_fn}_p.machine() or '']\n"
        f"    if _mac:\n"
        f"        _parts.append(_mac)\n"          # MAC 无效时省略该段，与构建端一致
        f"    _guid = ''\n"
        f"    try:\n"
        f"        import winreg as _w\n"
        f"        _gk = _w.OpenKey(_w.HKEY_LOCAL_MACHINE, 'SOFTWARE\\\\Microsoft\\\\Cryptography')\n"
        f"        _guid = _w.QueryValueEx(_gk, 'MachineGuid')[0].strip()\n"
        f"        _w.CloseKey(_gk)\n"
        f"    except Exception:\n"
        f"        _guid = ''\n"
        f"    if _guid:\n"
        f"        _parts.append('guid:' + _guid)\n"
        f"    return {h_n}.sha256('|'.join(_parts).encode('utf-8')).hexdigest()[:32]\n\n"
    )


def _ed25519_funcs_src() -> str:
    """模块级纯 Python Ed25519 实现（RFC 8032，与 cryptography 交叉验证）。"""
    return '''_apel_P = 2 ** 255 - 19


def _apel_inv(n):
    return pow(n, _apel_P - 2, _apel_P)


_apel_D = -121665 * _apel_inv(121666) % _apel_P
_apel_I = pow(2, (_apel_P - 1) // 4, _apel_P)


def _apel_add(P, Q):
    x1, y1, z1, t1 = P[0], P[1], P[2], P[3]
    x2, y2, z2, t2 = Q[0], Q[1], Q[2], Q[3]
    a = (y1 - x1) * (y2 - x2) % _apel_P
    b = (y1 + x1) * (y2 + x2) % _apel_P
    c = 2 * t1 * t2 * _apel_D % _apel_P
    dd = 2 * z1 * z2 % _apel_P
    e, f, g, h = b - a, dd - c, dd + c, b + a
    return (e * f % _apel_P, g * h % _apel_P, f * g % _apel_P,
            e * h % _apel_P)


def _apel_mul(s, P):
    Q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            Q = _apel_add(Q, P)
        P = _apel_add(P, P)
        s >>= 1
    return Q


def _apel_compress(P):
    x, y, z = P[0], P[1], P[2]
    zi = _apel_inv(z)
    x = x * zi % _apel_P
    y = y * zi % _apel_P
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _apel_decompress(b):
    y = int.from_bytes(b, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    if y >= _apel_P:
        return None
    x2 = (y * y - 1) * _apel_inv(_apel_D * y * y + 1) % _apel_P
    if x2 == 0:
        return None if sign else (0, y, 1, 0)
    x = pow(x2, (_apel_P + 3) // 8, _apel_P)
    if (x * x - x2) % _apel_P != 0:
        x = x * _apel_I % _apel_P
    if (x * x - x2) % _apel_P != 0:
        return None
    if x % 2 != sign:
        x = _apel_P - x
    return (x, y, 1, x * y % _apel_P)


def _apel_ed25519_verify(pub32, msg, sig64):
    """纯 Python Ed25519 验签：[S]B == R + [k]A。"""
    if len(pub32) != 32 or len(sig64) != 64:
        return False
    A = _apel_decompress(pub32)
    if A is None:
        return False
    R = _apel_decompress(sig64[:32])          # R 是点，不是标量
    if R is None:
        return False
    s = int.from_bytes(sig64[32:], "little")
    if s >= 2 ** 252:
        return False
    k = int.from_bytes(_apel_sha512(sig64[:32] + pub32 + msg).digest(), "little")
    L = 2 ** 252 + 27742317777372353535851937790883648493
    return _apel_compress(_apel_mul(s, _apel_B)) == _apel_compress(
        _apel_add(R, _apel_mul(k % L, A)))

'''


def _ed25519_runtime_src(h_n: str) -> str:
    """嵌入加载器的 Ed25519 验签源码 + 基点初始化。

    h_n 是加载器里 hashlib 的随机别名 —— 嵌入源码必须通过它引用
    sha512，否则在 import hashlib as xxx 的命名空间里会 NameError。
    """
    return (
        "\n# ---- 纯 Python Ed25519 验签（cryptography 缺失时的兜底）----\n"
        + f"_apel_sha512 = {h_n}.sha512\n"
        + _ed25519_funcs_src()
        + "_apel_B = _apel_decompress(bytes.fromhex("
        + repr(_B_COMPRESSED_HEX) + "))\n"
    )




# ================================================================ 门禁消息表
# v1.11 L16 国际化：加载器门禁 refuse 消息双语（zh 默认 / en 可选）。
# 值为 format 模板；错误码随消息不变（classify_error 同步覆盖 en 模式）。

_GATE_MSGS = {
    "time_unavailable": {
        "zh": "外部时间源不可用: {e}",
        "en": "External time source unavailable: {e}",
    },
    "clock_rollback": {
        "zh": "系统时钟回拨（时间地板校验失败），禁止运行",
        "en": "System clock rolled back (time-floor check failed); "
              "execution denied",
    },
    "expired": {
        "zh": "已超过授权有效期({expiry})，请联系供应商",
        "en": "Authorization period expired ({expiry}); "
              "please contact the vendor",
    },
    "fp_mismatch": {
        "zh": "与本机不匹配(机器指纹不符)，禁止运行",
        "en": "Machine fingerprint mismatch; execution denied",
    },
    "vm_detected": {
        "zh": "检测到虚拟机/沙箱环境，禁止运行",
        "en": "Virtual machine/sandbox detected; execution denied",
    },
    "lic_missing": {
        "zh": "缺少许可证文件（应为 {name}）",
        "en": "License file missing (expected {name})",
    },
    "lic_parse": {
        "zh": "许可证文件无法解析",
        "en": "License file cannot be parsed",
    },
    "lic_bad_sig": {
        "zh": "许可证签名无效",
        "en": "Invalid license signature",
    },
    "lic_kid": {
        "zh": "许可证 v4 kid 字段必须为 32 位小写十六进制",
        "en": "License v4 kid must be 32 lowercase hex characters",
    },
    "lic_kid_mismatch": {
        "zh": "许可证 v4 kid 与验证公钥不匹配",
        "en": "License v4 kid does not match the verification public key",
    },
    "lic_min_abx": {
        "zh": "许可证 v4 min_abx_version 必须为非负整数",
        "en": "License v4 min_abx_version must be a non-negative integer",
    },
    "lic_binding": {
        "zh": "许可证 v4 container_binding 格式非法",
        "en": "Invalid license v4 container_binding format",
    },
    "lic_not_yet": {
        "zh": "许可证尚未生效({d})",
        "en": "License not yet valid ({d})",
    },
    "lic_nb_fmt": {
        "zh": "许可证生效日期格式错误",
        "en": "Invalid license not_before date format",
    },
    "lic_expired": {
        "zh": "许可证已过期({d})",
        "en": "License expired ({d})",
    },
    "lic_exp_fmt": {
        "zh": "许可证日期格式错误",
        "en": "Invalid license expiry date format",
    },
    "lic_product": {
        "zh": "许可证产品名不匹配",
        "en": "License product mismatch",
    },
    "lic_revoked": {
        "zh": "许可证已被吊销({d})",
        "en": "License revoked ({d})",
    },
    "lic_fp": {
        "zh": "许可证与本机不匹配",
        "en": "License not issued for this machine",
    },
    "lic_wrap_missing": {
        "zh": "许可证缺少授权信封（wrap）——请用 ops issue --salt --bind 重新签发",
        "en": "License missing authorization envelope (wrap) — reissue with ops issue --salt --bind",
    },
    "lic_wrap_bad": {
        "zh": "授权信封校验失败（许可证与本机不匹配）",
        "en": "Authorization envelope check failed (license not for this machine)",
    },
    "debugger": {
        "zh": "检测到调试器",
        "en": "Debugger detected",
    },
    "watch_lic_replaced": {
        "zh": "许可证文件在运行中被更换",
        "en": "License file was replaced while running",
    },
    "watch_self_replaced": {
        "zh": "产物文件在运行中被替换",
        "en": "Artifact file was replaced while running",
    },
    "watch_check_failed": {
        "zh": "周期验权失败: {e}",
        "en": "Periodic license check failed: {e}",
    },
    "lic_missing_native": {
        "zh": "缺少许可证文件（运行端需与产物同目录放置 .lic）",
        "en": "License file missing (place the .lic next to the artifact)",
    },
    "key_missing": {
        "zh": "缺少或损坏外部密钥（32 字节；环境变量 {env} 或 .key 文件）",
        "en": "External key missing or corrupt "
              "(32 bytes; env {env} or .key file)",
    },
    "outer_key_fetch_failed": {
        "zh": "外部密钥在线拉取失败（--outer-key-url；离线环境不可运行）",
        "en": "Outer key fetch failed (--outer-key-url; offline is not allowed)",
    },
}


def _gate_msgs(lang: str) -> dict:
    """取门禁消息模板表（未知语言回退 zh）。"""
    lang = (lang or "zh").lower()
    if lang not in ("zh", "en"):
        lang = "zh"
    return {k: v[lang] for k, v in _GATE_MSGS.items()}

# ================================================================ 加载器生成

def build_trace_sanitizer_source(sys_n: str, os_n: str) -> str:
    """生成 --wrap-mode 的未捕获异常栈净化源码（v1.11.18）。

    诚实边界：只处理未捕获异常的显示层（sys.excepthook / 线程钩子 /
    linecache），不阻止调试器附着自己读取字节码/内存；不是 anti-debug。
    """
    return (
        "# ---- --wrap-mode：未捕获异常栈净化（加载器/<apelock-*> 帧不显示）----\n"
        f"_ap_wrap_self = globals().get('__file__', '') or ''\n"
        f"_ap_wrap_self_abs = {os_n}.path.abspath(_ap_wrap_self) if _ap_wrap_self else ''\n"
        "def _ap_wrap_drop(_fn):\n"
        "    if _fn.startswith('<apelock-'):\n"
        "        return True\n"
        "    if not _ap_wrap_self_abs:\n"
        "        return False\n"
        "    try:\n"
        f"        return {os_n}.path.abspath(_fn) == _ap_wrap_self_abs\n"
        "    except Exception:\n"
        "        return False\n"
        "def _ap_wrap_hook(_tp, _val, _tb):\n"
        "    try:\n"
        "        import traceback as _tw\n"
        "        import linecache as _lc\n"
        "        for _k in list(_lc.cache):\n"
        "            _ks = str(_k)\n"
        "            if _ks.startswith('<apelock') or _ap_wrap_drop(_ks):\n"
        "                _lc.cache.pop(_k, None)\n"
        "        def _fix(_te):\n"
        "            _keep = []\n"
        "            for _fr in _te.stack:\n"
        "                _fn = getattr(_fr, 'filename', '') or ''\n"
        "                if _ap_wrap_drop(_fn):\n"
        "                    continue\n"
        "                if _fn.startswith('<apelock'):\n"
        "                    try:\n"
        "                        _fr.filename = '<protected>'\n"
        "                        _fr._line = ''\n"
        "                    except Exception:\n"
        "                        pass\n"
        "                _keep.append(_fr)\n"
        "            _te.stack = _tw.StackSummary.from_list(_keep)\n"
        "            if getattr(_te, '__cause__', None) is not None:\n"
        "                _fix(_te.__cause__)\n"
        "            if getattr(_te, '__context__', None) is not None:\n"
        "                _fix(_te.__context__)\n"
        "            return _te\n"
        "        _te = _fix(_tw.TracebackException(_tp, _val, _tb))\n"
        f"        {sys_n}.stderr.write(''.join(_te.format()))\n"
        "    except Exception:\n"
        "        import traceback as _tw2\n"
        "        _tw2.print_exception(_tp, _val, _tb)\n"
        f"{sys_n}.excepthook = _ap_wrap_hook\n"
        "try:\n"
        "    import threading as _ap_wrap_th\n"
        "    if hasattr(_ap_wrap_th, 'excepthook'):\n"
        "        def _ap_wrap_th_hook(_a):\n"
        "            _ap_wrap_hook(_a.exc_type, _a.exc_value, _a.exc_traceback)\n"
        "        _ap_wrap_th.excepthook = _ap_wrap_th_hook\n"
        "except Exception:\n"
        "    pass\n\n")


def build_loader(
        payload_b64: bytes = b"", layers: List[Any] = None, cipher: str = "prf",
        src_name: str = "", imports_block: str = "",
        anti_debug: bool = False, expiry: str = "",
        bind_fp: str = "", license_pub: bytes = b"",
        lic_name: str = "", rng: random.Random = None,
        keybind: bool = False, anti_hook: bool = True,
        fp_components: str = "base",
        time_source: str = "system", time_url: str = "",
        time_server: str = "", time_fallback: str = "fail",
        revoked_ids=(), product: str = "",
        outer_key_env: str = "APELOCK_OUTER_KEY",
        outer_key_file: str = "", outer_key_present: bool = False,
        private: bool = False, anti_dump: bool = False,
        anti_vm: bool = False, dyn_runtime: bool = False,
        proc_mitigation: bool = False,
        bind_data_path: str = "",
        lic_check_interval: int = 0,
        lic_wrap: bool = False,
        wrap_mode: bool = False,
        customer: str = "",
        msg_lang: str = "zh",
        hook_check_interval: int = 0,
        outer_key_url: str = "",
        high_security: bool = False, ticket_pub_hex: str = "",
        ticket_product: str = "",
        raw_payload: bytes = b"",
        pack_rounds: int = 1,
        bind_ctx: bytes = b"",
        outer_key: bytes = b"",
        zfmt: str = "zlib", enc: str = "b64",
        inner_encode: bool = True,
        file_binding: bool = True) -> str:
    """生成混淆产物（加载器）完整源码。

    keybind   : 载荷密钥与机器指纹绑定（须同时给出 bind_fp）
    lic_wrap  : v1.11.15 授权信封——载荷密钥含 X（构建端盐派生，不进
                产物）；运行端从 .lic wrap 行 + 本机指纹还原 X。
                编译后的一机一码加密级绑定（逐机签发 .lic 即可）。
    anti_hook : 运行环境完整性检测（marshal/exec/eval 是否被 hook）
    private   : 清理加载器内部变量，并给模块加 __dir__ 隐藏私有名
    anti_dump : 解密后擦除中间缓冲（bytearray）
    wrap_mode : v1.11.18 反 trace 包裹层——净化未捕获异常栈，隐藏
                加载器路径与 <apelock*> 内部帧；不是 anti-debug。
    """
    sys_n, os_n, b64_n = rand_name(rng), rand_name(rng), rand_name(rng)
    z_n, m_n, h_n = rand_name(rng), rand_name(rng), rand_name(rng)
    hm_n, gc_n = rand_name(rng), rand_name(rng)
    if raw_payload and (payload_b64 or layers):
        raise ValueError("raw_payload 与 payload_b64/layers 互斥")
    data_c = rand_name(rng)
    layers_c = rand_name(rng)
    ks_f = rand_name(rng)
    refuse_f = rand_name(rng)
    t_n = rand_name(rng)
    fp_fn = rand_name(rng)
    dk_f = rand_name(rng)      # 载荷密钥派生
    gd_f = rand_name(rng)      # 环境完整性检测
    ctx_f = rand_name(rng)     # 密钥上下文
    now_f = rand_name(rng)     # 外部时间源
    outer_f = rand_name(rng)   # 外部密钥
    vm_f = rand_name(rng)      # 虚拟机检测
    wipe_f = rand_name(rng)    # 缓冲擦除

    M = _gate_msgs(msg_lang)               # v1.11 L16 门禁消息双语
    keybind = bool(keybind and bind_fp)   # 无指纹则无法对齐，退化为不绑定
    needs_fp = bool(bind_fp) or bool(license_pub) or keybind
    needs_time = bool(expiry or license_pub)

    # ---- 按需的额外 import ----
    extra_imports = []
    if cipher == "prf":
        extra_imports.append(f"import hmac as {hm_n}")
    if needs_time:
        extra_imports.append(f"import time as {t_n}")
    if private or anti_dump:
        extra_imports.append(f"import gc as {gc_n}")

    # ---- 门禁：有效期 / 外部时间 ----
    gates = ""
    if needs_time:
        gates += (
            "try:\n"
            f"    _apel_now = {now_f}()\n"
            "except Exception as _e:\n"
            f"    {refuse_f}({M['time_unavailable'].replace('{e}', '%s')!r} % str(_e), 8)\n")
        # v1.8 时钟防回拨：持久化"见过的最大时间"（时间地板）。
        # now < floor - 48h 容差 → 判定回拨拒绝；文件被删/无写权限
        # → 软降级（首次运行无地板）。仅本机对抗，非密码学边界。
        gates += (
            "_apel_floor_p = " + os_n + ".path.join(" + os_n +
            ".environ.get('APELOCK_HOME', " + os_n +
            ".path.join(" + os_n + ".path.expanduser('~'), '.apelock')), "
            "'tsfloor_' + " + os_n + ".path.basename(__file__) + '.bin')\n"
            "try:\n"
            "    _apel_floor = int(open(_apel_floor_p).read())\n"
            "except Exception:\n"
            "    _apel_floor = 0\n"
            "if _apel_now + 172800 < _apel_floor:\n"
            f"    {refuse_f}({M['clock_rollback']!r}, 8)\n"
            "try:\n"
            f"    {os_n}.makedirs({os_n}.path.dirname(_apel_floor_p), exist_ok=True)\n"
            "    if _apel_now > _apel_floor:\n"
            "        open(_apel_floor_p, 'w').write(str(int(_apel_now)))\n"
            "except Exception:\n"
            "    pass\n")
    if expiry:
        gates += (
            f"if _apel_now > {t_n}.mktime({t_n}.strptime({repr(expiry)}, '%Y-%m-%d')):\n"
            f"    {refuse_f}({M['expired'].format(expiry=expiry)!r}, 8)\n")

    # ---- 门禁：机器绑定（无许可证模式下的直连绑定）----
    if bind_fp and not license_pub:
        gates += (
            f"if not __import__('hmac').compare_digest({fp_fn}(), "
            f"{repr(bind_fp)}):\n"
            f"    {refuse_f}({M['fp_mismatch']!r}, 7)\n")

    # ---- 门禁：虚拟机 ----
    if anti_vm:
        gates += (
            f"if {vm_f}():\n"
            f"    {refuse_f}({M['vm_detected']!r}, 10)\n")

    # ---- 门禁：Ed25519 许可证（INI v2 / v3，签名在原生/明文门禁内验证）----
    license_block = ""
    if license_pub:
        name_expr = (repr(lic_name) if lic_name
                     else f"{os_n}.path.basename(__file__) + '.lic'")
        revoked = tuple(str(x) for x in (revoked_ids or ()))
        # v1.11.49：许可证查找目录扩到「可执行文件所在目录」。
        # Nuitka/PyInstaller 冻结交付时 __file__ 指向构建期路径（运行期
        # 不存在），.lic 实际放在 exe 旁边——按 __file__ → argv[0] →
        # sys.executable 顺序逐目录探测。
        license_block = (
            f"\n# ---- Ed25519 许可证校验（公钥嵌入，私钥侧签发）----\n"
            f"_lic_name = {name_expr}\n"
            f"_lic_dirs = []\n"
            f"for _cand in (__file__, {sys_n}.argv[0], {sys_n}.executable):\n"
            f"    try:\n"
            f"        _d = {os_n}.path.dirname({os_n}.path.abspath(_cand))\n"
            f"        if _d not in _lic_dirs:\n"
            f"            _lic_dirs.append(_d)\n"
            f"    except Exception:\n"
            f"        pass\n"
            f"_lic_path = ''\n"
            f"for _d in _lic_dirs:\n"
            f"    if {os_n}.path.exists({os_n}.path.join(_d, _lic_name)):\n"
            f"        _lic_path = {os_n}.path.join(_d, _lic_name)\n"
            f"        break\n"
            f"if not _lic_path:\n"
            f"    _lic_path = {os_n}.path.join(_lic_dirs[0], _lic_name)\n"
            f"if not {os_n}.path.exists(_lic_path):\n"
            f"    {refuse_f}({M['lic_missing'].split('{name}')[0]!r} + "
            f"{os_n}.path.basename(__file__) + '.lic' + "
            f"{M['lic_missing'].split('{name}')[1]!r}, 3)\n"
            f"_lic = {{}}\n"
            f"_sig = b''\n"
            f"try:\n"
            f"    with open(_lic_path, encoding='utf-8') as _lf:\n"
            f"        for _line in _lf:\n"
            f"            _line = _line.strip()\n"
            f"            if not _line or _line.startswith('#') or '=' not in _line:\n"
            f"                continue\n"
            f"            _k, _v = _line.split('=', 1)\n"
            f"            if _k == 'signature':\n"
            f"                _sig = {b64_n}.b64decode(_v)\n"
            f"            else:\n"
            f"                _lic[_k] = _v\n"
            f"except Exception:\n"
            f"    {refuse_f}({M['lic_parse']!r}, 3)\n"
            f"_fmt = _lic.get('format', '2')\n"
            f"if _fmt == '4':\n"
            f"    _keys = ('format', 'product', 'license_id', 'not_before',\n"
            f"             'expiry', 'machine_fp', 'features', 'notes', 'issued',\n"
            f"             'kid', 'min_abx_version', 'container_binding')\n"
            f"    _head = b'APELOCK-LIC4\\n'\n"
            f"elif _fmt == '3':\n"
            f"    _keys = ('format', 'product', 'license_id', 'not_before',\n"
            f"             'expiry', 'machine_fp', 'features', 'notes', 'issued')\n"
            f"    _head = b'APELOCK-LIC3\\n'\n"
            f"else:\n"
            f"    _keys = ('product', 'expiry', 'machine_fp', 'notes', 'issued')\n"
            f"    _head = b'APELOCK-LIC2\\n'\n"
            f"_msg = _head + b''.join((_k + '=' + _lic.get(_k, '') + '\\n').encode()\n"
            f"                         for _k in _keys)\n"
            f"if _fmt in ('3', '4') and _lic.get('wrap_sig') == '1':\n"
            f"    _msg += ('wrap_sig=1\\nwrap=' + _lic.get('wrap', '') + '\\n').encode()\n"
            f"_ok = False\n"
            f"try:\n"
            f"    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey as _EPK\n"
            f"    _EPK.from_public_bytes({repr(license_pub)}).verify(_sig, _msg)\n"
            f"    _ok = True\n"
            f"except Exception:\n"
            f"    _ok = _apel_ed25519_verify({repr(license_pub)}, _msg, _sig)\n"
            f"if not _ok:\n"
            f"    {refuse_f}({M['lic_bad_sig']!r}, 3)\n"
            f"if _fmt == '4':\n"
            f"    _kid = _lic.get('kid', '')\n"
            f"    _exp_kid = __import__('hashlib').sha256({repr(license_pub)}).hexdigest()[:32]\n"
            f"    if len(_kid) != 32 or _kid != _kid.lower() or "
            f"any(_c not in '0123456789abcdef' for _c in _kid):\n"
            f"        {refuse_f}({M['lic_kid']!r}, 3)\n"
            f"    if _kid != _exp_kid:\n"
            f"        {refuse_f}({M['lic_kid_mismatch']!r}, 3)\n"
            f"    _ma = _lic.get('min_abx_version', '')\n"
            f"    if _ma and not _ma.isdigit():\n"
            f"        {refuse_f}({M['lic_min_abx']!r}, 3)\n"
            f"    _cb = _lic.get('container_binding', '')\n"
            f"    if _cb:\n"
            f"        _cbs = _cb.split(':')\n"
            f"        if len(_cbs) != 2 or not (_cbs[0] or _cbs[1]):\n"
            f"            {refuse_f}({M['lic_binding']!r}, 3)\n"
            f"        for _seg in _cbs:\n"
            f"            _seg = _seg.lower()\n"
            f"            if _seg and (len(_seg) != 32 or "
            f"any(_c not in '0123456789abcdef' for _c in _seg)):\n"
            f"                {refuse_f}({M['lic_binding']!r}, 3)\n"
            f"if _lic.get('not_before'):\n"
            f"    try:\n"
            f"        if _apel_now < {t_n}.mktime({t_n}.strptime(_lic['not_before'], '%Y-%m-%d')):\n"
            f"            {refuse_f}({M['lic_not_yet'].replace('{d}', '%s')!r} % _lic['not_before'], 3)\n"
            f"    except ValueError:\n"
            f"        {refuse_f}({M['lic_nb_fmt']!r}, 3)\n"
            f"if _lic.get('expiry'):\n"
            f"    try:\n"
            f"        if _apel_now > {t_n}.mktime({t_n}.strptime(_lic['expiry'], '%Y-%m-%d')):\n"
            f"            {refuse_f}({M['lic_expired'].replace('{d}', '%s')!r} % _lic['expiry'], 3)\n"
            f"    except ValueError:\n"
            f"        {refuse_f}({M['lic_exp_fmt']!r}, 3)\n"
            f"if {repr(product)} and _lic.get('product') != {repr(product)}:\n"
            f"    {refuse_f}({M['lic_product']!r}, 3)\n"
            f"_lic_id = _lic.get('license_id', '')\n"
            f"if _lic_id and _lic_id in {revoked!r}:\n"
            f"    {refuse_f}({M['lic_revoked'].replace('{d}', '%s')!r} % _lic_id, 3)\n"
            f"_bind = _lic.get('machine_fp') or ''\n"
            f"if _bind and not any(__import__('hmac').compare_digest("
            f"{fp_fn}(), x.strip()) for x in _bind.split(',')):\n"
            f"    {refuse_f}({M['lic_fp']!r}, 7)\n")

    # ---- v1.11.15 授权信封（lic-wrap）：X 由 .lic wrap 行 + 本机指纹还原 ----
    # X 不在产物内；指纹不对 → X 错 → 载荷解密失败（加密级绑定，非门禁级）
    lic_wrap_expr = ""
    if lic_wrap and license_pub:
        lw_f = rand_name(rng)
        license_block += (
            f"\n# ---- 授权信封（lic-wrap）----\n"
            f"def {lw_f}():\n"
            f"    _w = _lic.get('wrap', '')\n"
            f"    if not _w:\n"
            f"        {refuse_f}({M['lic_wrap_missing']!r}, 3)\n"
            f"    try:\n"
            f"        _raw = {b64_n}.b64decode(_w)\n"
            f"    except Exception:\n"
            f"        {refuse_f}({M['lic_wrap_bad']!r}, 4)\n"
            f"    if len(_raw) != 32:\n"
            f"        {refuse_f}({M['lic_wrap_bad']!r}, 4)\n"
            f"    _kek = {h_n}.sha256(b'apelock.wrap|' + "
            f"{fp_fn}().encode('utf-8')).digest()\n"
            f"    _ks = bytearray()\n"
            f"    _c = 0\n"
            f"    while len(_ks) < 32:\n"
            f"        _ks += {h_n}.sha256(_kek + b'APELOCK-WRAP\\x00\\x00\\x00\\x00'"
            f" + _c.to_bytes(8, 'big')).digest()\n"
            f"        _c += 1\n"
            f"    return bytes(a ^ b for a, b in zip(_raw, bytes(_ks[:32])))\n"
            f"_ap_lwx = {lw_f}()\n")
        lic_wrap_expr = " + b'|licwrap|' + _ap_lwx"

    # ---- v1.1 周期验权：运行中重校验有效期/生效日期/绑定 + 许可证文件一致性 ----
    license_watch = ""
    if license_pub and lic_check_interval > 0:
        watch_f = rand_name(rng)
        # v1.11.53 P4：文件级自校验只在有磁盘源文件（file_binding=True）
        # 时嵌入——Nuitka/PyInstaller 冻结交付时 __file__ 指向构建期路径，
        # 运行期 open(__file__) 必然失败：下面的模块级基线会让 exe 启动
        # 即崩（FileNotFoundError），周期自检也永远读不到自身文件。冻结
        # 交付（--no-self-bind）下保留许可证替换/有效期/绑定周期校验，
        # 仅去掉自身文件哈希——完整性由外层归档签名/哈希承担（见
        # core.py 冻结分支与 docs/COMPATIBILITY.md 诚实边界）。
        if file_binding:
            self_sha_init = (
                f"with open(__file__, 'rb') as _swf2:\n"
                f"    _ap_self_sha = {h_n}.sha256(_swf2.read()).hexdigest()\n")
            self_sha_check = (
                f"            try:\n"
                f"                with open(__file__, 'rb') as _ssf:\n"
                f"                    if {h_n}.sha256(_ssf.read()).hexdigest() != _ap_self_sha:\n"
                f"                        {sys_n}.stderr.write('ApeLock: '"
                f" + {M['watch_self_replaced']!r} + '\\n')\n"
                f"                        {os_n}._exit(9)\n"
                f"            except OSError:\n"
                f"                pass\n")
        else:
            self_sha_init = "_ap_self_sha = ''\n"
            self_sha_check = ""
        license_watch = (
            f"\n# ---- 周期验权（--lic-check-interval {lic_check_interval}s）----\n"
            f"with open(_lic_path, 'rb') as _swf:\n"
            f"    _ap_lic_sha = {h_n}.sha256(_swf.read()).hexdigest()\n"
            + self_sha_init +
            f"_ap_bind0 = _bind\n"
            f"_ap_nb0 = _lic.get('not_before', '')\n"
            f"_ap_fp0 = {fp_fn}\n"          # --private 会清理 fp_fn/now_f，先捕获引用
            f"_ap_now0 = {now_f}\n"
            f"_ap_t0 = {t_n}\n"
            f"import threading as {watch_f}t\n\n"
            f"def {watch_f}_loop():\n"
            f"    import time as {watch_f}s\n"
            f"    while True:\n"
            f"        {watch_f}s.sleep({int(lic_check_interval)})\n"
            f"        try:\n"
            f"            with open(_lic_path, 'rb') as _swf:\n"
            f"                _swb = _swf.read()\n"
            f"            if {h_n}.sha256(_swb).hexdigest() != _ap_lic_sha:\n"
            f"                {sys_n}.stderr.write('ApeLock: '"
            f" + {M['watch_lic_replaced']!r} + '\\n')\n"
            f"                {os_n}._exit(9)\n"
            + self_sha_check +
            f"            _wnow = _ap_now0()\n"
            f"            if {repr(expiry)} and _wnow > _ap_t0.mktime(_ap_t0.strptime({repr(expiry)}, '%Y-%m-%d')):\n"
            f"                {sys_n}.stderr.write('ApeLock: '"
            f" + {M['expired'].format(expiry=expiry)!r} + '\\n')\n"
            f"                {os_n}._exit(9)\n"
            f"            if _ap_nb0 and _wnow < _ap_t0.mktime(_ap_t0.strptime(_ap_nb0, '%Y-%m-%d')):\n"
            f"                {sys_n}.stderr.write('ApeLock: '"
            f" + {M['lic_not_yet'].split('{d}')[0]!r} + '\\n')\n"
            f"                {os_n}._exit(9)\n"
            f"            if _ap_bind0 and not any(__import__('hmac').compare_digest(_ap_fp0(), x.strip()) for x in _ap_bind0.split(',')):\n"
            f"                {sys_n}.stderr.write('ApeLock: '"
            f" + {M['lic_fp']!r} + '\\n')\n"
            f"                {os_n}._exit(9)\n"
            f"        except SystemExit:\n"
            f"            raise\n"
            f"        except Exception as _we:\n"
            f"            {sys_n}.stderr.write('ApeLock: '"
            f" + ({M['watch_check_failed'].replace('{e}', '%s')!r}"
            f" % str(_we)) + '\\n')\n"
            f"            {os_n}._exit(9)\n\n"
            f"{watch_f}t.Thread(target={watch_f}_loop, daemon=True).start()\n")

    # ---- 外部密钥（不写进产物；运行时从环境变量或独立 key 文件读取）----
    outer_block = ""
    if outer_key_present and outer_key_url:
        if high_security:
            # v1.11.55 反破解 P0-1：短期票据（Ed25519 + 机器指纹 + TTL）。
            # 验签源码自包含；票据端点按运行端实时指纹签发，拷走产物无效。
            from .keyticket import stub_verifier_source
            outer_block = (
                stub_verifier_source(fp_components)
                + f"def {outer_f}():\n"
                + f"    return _ap_ticket_key({outer_key_url!r}, "
                f"{ticket_pub_hex!r}, {ticket_product!r}, {outer_key_env!r})\n\n")
        else:
            # v1.11.28 P1：外部密钥在线下发（--outer-key-url）。运行端每次启动
            # HTTPS 拉取，离线/失败即拒绝（exit 11）——授权机器无法离线重推导
            # 密钥。TLS 证书校验沿用 urllib 默认（不可关闭）。
            outer_block = (
                f"def {outer_f}():\n"
                f"    import urllib.request as _uq\n"
                f"    try:\n"
                f"        _resp = _uq.urlopen({outer_key_url!r}, timeout=15)\n"
                f"        _r = _resp.read(4096)\n"
                f"    except Exception:\n"
                f"        {refuse_f}({M['outer_key_fetch_failed']!r}, 11)\n"
                f"    try:\n"
                f"        _b = bytes.fromhex(_r.decode('ascii').strip())\n"
                f"    except Exception:\n"
                f"        _b = _r.strip()\n"
                f"    if len(_b) != 32:\n"
                f"        {refuse_f}({M['key_missing'].format(env=outer_key_env)!r}, 11)\n"
                f"    return _b\n\n")
        ctx_expr = (f"{fp_fn}().encode('utf-8') + b'|outer|' + {outer_f}()"
                    if keybind else f"b'|outer|' + {outer_f}()")
    elif outer_key_present:
        default_key_file = (repr(outer_key_file) if outer_key_file
                            else f"{os_n}.path.basename(__file__) + '.key'")
        outer_block = (
            f"def {outer_f}():\n"
            f"    _v = {os_n}.environ.get({repr(outer_key_env)}, '')\n"
            f"    _b = b''\n"
            f"    if _v:\n"
            f"        try:\n"
            f"            _b = bytes.fromhex(_v)\n"
            f"        except Exception:\n"
            f"            try:\n"
            f"                _b = {b64_n}.b64decode(_v)\n"
            f"            except Exception:\n"
            f"                _b = b''\n"
            f"    else:\n"
            f"        _p = {default_key_file}\n"
            f"        if not {os_n}.path.isabs(_p):\n"
            f"            _p = {os_n}.path.join({os_n}.path.dirname({os_n}.path.abspath(__file__)), _p)\n"
            f"        try:\n"
            f"            with open(_p, 'rb') as _kf:\n"
            f"                _b = _kf.read()\n"
            f"        except Exception:\n"
            f"            _b = b''\n"
            f"    if len(_b) != 32:\n"
            f"        {refuse_f}({M['key_missing'].format(env=outer_key_env)!r}, 11)\n"
            f"    return _b\n\n")
        ctx_expr = (f"{fp_fn}().encode('utf-8') + b'|outer|' + {outer_f}()"
                    if keybind else f"b'|outer|' + {outer_f}()")
    else:
        ctx_expr = f"{fp_fn}().encode('utf-8')" if keybind else "b''"

    # v1.11.9 bind-data：文件内容哈希参与密钥派生
    if bind_data_path:
        ctx_expr += (f" + b'|binddata|' + {h_n}.sha256("
                     f"open({bind_data_path!r}, 'rb').read()).digest()")
    # v1.11.15 授权信封：X 在许可证门禁段还原（lic-wrap → license_pub 必开）
    ctx_expr += lic_wrap_expr
    # v1.11.31 许可证配置绑定：改 pubkey/expiry/bind_fp/lic_name 会改变
    # 派生密钥（载荷 HMAC 失败），而不是只改一个明文门禁开关。
    if license_pub:
        ctx_expr += " + " + repr(license_bind_bytes(
            license_pub, expiry, bind_fp, lic_name))
    # v1.11.21 按客户派生：customer 明文内嵌（非机密——每客户产物本就
    # 独立构建；作用是不同客户的产物密钥空间隔离 + 授权运营按客户归组）
    if customer:
        ctx_expr += " + b'|customer|' + " + repr(customer.encode("utf-8"))
    vm_block = ""
    if anti_vm:
        vm_block = (
            f"def {vm_f}():\n"
            f"    try:\n"
            f"        _s = ''\n"
            f"        if {os_n}.name == 'nt':\n"
            f"            import winreg as _wr\n"
            f"            try:\n"
            f"                _k = _wr.OpenKey(_wr.HKEY_LOCAL_MACHINE,\n"
            f"                                 r'HARDWARE\\\\DESCRIPTION\\\\System\\\\BIOS')\n"
            f"                for _n in ('SystemManufacturer', 'SystemProductName',\n"
            f"                           'BIOSVendor', 'BIOSVersion'):\n"
            f"                    try:\n"
            f"                        _s += ' ' + str(_wr.QueryValueEx(_k, _n)[0])\n"
            f"                    except Exception:\n"
            f"                        pass\n"
            f"            except Exception:\n"
            f"                pass\n"
            f"        else:\n"
            f"            for _p in ('/sys/class/dmi/id/product_name',\n"
            f"                       '/sys/class/dmi/id/sys_vendor',\n"
            f"                       '/sys/class/dmi/id/board_vendor'):\n"
            f"                try:\n"
            f"                    with open(_p, 'r', encoding='utf-8', errors='ignore') as _f:\n"
            f"                        _s += ' ' + _f.read()\n"
            f"                except Exception:\n"
            f"                    pass\n"
            f"            try:\n"
            f"                with open('/proc/cpuinfo', 'r', encoding='utf-8', errors='ignore') as _f:\n"
            f"                    if 'hypervisor' in _f.read().lower():\n"
            f"                        return True\n"
            f"            except Exception:\n"
            f"                pass\n"
            f"        _s = _s.lower()\n"
            f"        for _x in ('vmware', 'virtualbox', 'vbox', 'qemu', 'xen',\n"
            f"                   'hyper-v', 'kvm', 'parallels', 'bochs'):\n"
            f"            if _x in _s:\n"
            f"                return True\n"
            f"    except Exception:\n"
            f"        return False\n"
            f"    return False\n\n")

    # ---- v1.8/v1.10.3 进程缓解策略（跨平台；运行端按 OS 分支）----
    # Windows：禁传统扩展点 DLL 注入面（SetProcessMitigationPolicy）
    # Linux：PR_SET_DUMPABLE=0（/proc/self/mem 与 ptrace 附着被拒；
    #        yama ptrace_scope 环境下非父进程本就不可附着）
    # macOS：无公开等价 API（SIP 已提供系统级基线），跳过
    mitigation_block = ""
    if proc_mitigation:
        mitigation_block = (
            f"if {os_n}.name == 'nt':\n"
            f"    try:\n"
            f"        import ctypes as _ap_pm\n"
            f"        _ap_pol = _ap_pm.c_ulong(1)\n"
            f"        _ap_pm.windll.kernel32.SetProcessMitigationPolicy("
            f"_ap_pm.c_ulong(7), _ap_pm.byref(_ap_pol), "
            f"_ap_pm.sizeof(_ap_pol))\n"
            f"    except Exception:\n"
            f"        pass\n"
            f"elif {os_n}.name == 'linux' or {os_n}.name.startswith('linux'):\n"
            f"    try:\n"
            f"        import ctypes as _ap_pm\n"
            f"        _ap_libc = _ap_pm.CDLL(None)\n"
            f"        _ap_libc.prctl(4, 0, 0, 0, 0)  "
            f"# PR_SET_DUMPABLE=0\n"
            f"    except Exception:\n"
            f"        pass\n"
            f"# macOS: 无等价 API（SIP 基线），跳过\n")
    # ---- AES 运行时依赖 ----
    aes_block = ""
    if cipher == "aes":
        aes_block = (
            f"try:\n"
            f"    from cryptography.hazmat.primitives.ciphers.aead import AESGCM as _AG\n"
            f"except Exception:\n"
            f"    _AG = None\n"
            f"if _AG is None:\n"
            f"    {sys_n}.stderr.write('ApeLock: 本产物为 AES-256-GCM 加密，运行端需 pip install cryptography\\n')\n"
            f"    {sys_n}.exit(1)\n")

    # ---- 解码循环（密钥由 seed 派生，文件内不出现明文密钥）----
    # v1.11.30：zfmt/enc/inner_encode 支持紧凑格式（lzma + 轮间免 b64 +
    # 终层 b85）；默认值与旧产物逐字节兼容。
    _final_dec = "b85decode" if enc == "b85" else "b64decode"
    if cipher == "aes":
        decode = (
            f"_x = {b64_n}.{_final_dec}({data_c})\n"
            f"for _mode, _s, _n, _t in {layers_c}:\n"
            f"    _x = bytearray(_AG({dk_f}(_s, _n)).decrypt(_n, _x, None))\n")
    else:
        decode = (
            f"_x = {data_c}\n"
            f"_ap_first = True\n"
            f"for _mode, _s, _n, _t in reversed({layers_c}):\n"
            f"    if _ap_first:\n"
            f"        _x = bytearray({b64_n}.{_final_dec}(_x))\n"
            f"        _ap_first = False\n"
            + (f"    else:\n"
               f"        _x = bytearray({b64_n}.b64decode(_x))\n"
               if inner_encode else "")
            + f"    _k = {dk_f}(_s, _n)\n"
            f"    if not {hm_n}.compare_digest({hm_n}.new(_k, _x, {h_n}.sha256).digest(), _t):\n"
            f"        {sys_n}.stderr.write('ApeLock: integrity check failed\\n')\n"
            f"        {sys_n}.exit(4)\n"
            f"    _x = _apel_stream_xor(_x, _k, _n)\n")

    # ---- v1.11.29 raw_payload：两层加壳 ----
    # 外层 ctx0 解出 (内层b64, 内层layers)；内层密钥派生含 _ap_H（文件
    # 自哈希）。盲改 loader 任一字节都会使内层 HMAC 失败（exit 4）。
    # v1.11.31：dyn 模式也启用（此前排除导致 dyn 产物只有逻辑门禁）。
    # 诚实边界：H 可由产物公开重算，攻击者可重加密伪造——这是提高
    # 成本，不是不可伪造签名。
    dk2_f = ""
    if raw_payload:
        dk2_f = rand_name(rng)
        if cipher == "aes":
            decode = (
                f"_x = {b64_n}.b64decode({data_c})\n"
                f"for _mode, _s, _n, _t in {layers_c}:\n"
                f"    _x = bytearray(_AG({dk_f}(_s, _n)).decrypt(_n, _x, None))\n"
                f"_inner = {m_n}.loads({z_n}.decompress(bytes(_x)))\n"
                f"_x = bytearray({b64_n}.b64decode(_inner[0]))\n"
                f"for _mode, _s, _n, _t in _inner[1]:\n"
                f"    _x = bytearray(_AG({dk2_f}(_s, _n)).decrypt(_n, _x, None))\n")
        else:
            decode = (
                f"_x = {data_c}\n"
                f"for _mode, _s, _n, _t in reversed({layers_c}):\n"
                f"    _x = bytearray({b64_n}.b64decode(_x))\n"
                f"    _k = {dk_f}(_s, _n)\n"
                f"    if not {hm_n}.compare_digest({hm_n}.new(_k, _x, {h_n}.sha256).digest(), _t):\n"
                f"        {sys_n}.stderr.write('ApeLock: integrity check failed\\n')\n"
                f"        {sys_n}.exit(4)\n"
                f"    _x = _apel_stream_xor(_x, _k, _n)\n"
                f"_inner = {m_n}.loads({z_n}.decompress(bytes(_x)))\n"
                f"_x = _inner[0]\n"
                f"for _mode, _s, _n, _t in reversed(_inner[1]):\n"
                f"    _x = bytearray({b64_n}.b64decode(_x))\n"
                f"    _k = {dk2_f}(_s, _n)\n"
                f"    if not {hm_n}.compare_digest({hm_n}.new(_k, _x, {h_n}.sha256).digest(), _t):\n"
                f"        {sys_n}.stderr.write('ApeLock: integrity check failed\\n')\n"
                f"        {sys_n}.exit(4)\n"
                f"    _x = _apel_stream_xor(_x, _k, _n)\n")

    # ---- 组装 ----
    parts = [
        f"# ============================================================\n"
        f"#  ApeLock v{VERSION} · payload loader (auto-generated)\n"
        f"#  source : {src_name}   cipher : {cipher}\n"
        f"#  DO NOT EDIT — 篡改将无法通过完整性/许可证校验\n"
        f"# ============================================================\n"
        f"import sys as {sys_n}, os as {os_n}, base64 as {b64_n}, "
        f"{'lzma' if zfmt == 'lzma' else 'zlib'} as {z_n}, "
        f"marshal as {m_n}, hashlib as {h_n}\n",
        ("\n".join(dict.fromkeys(extra_imports)) + "\n" if extra_imports else ""),
        imports_block or "",
        f"\ndef {refuse_f}(_msg, _code=3):\n"
        f"    try:\n"
        f"        {sys_n}.stderr.write('ApeLock: ' + _msg + '\\n')\n"
        f"    except Exception:\n"
        f"        pass\n"
        f"    try:\n"
        f"        import time as _rt\n"
        f"        _rd = {os_n}.path.join({os_n}.environ.get(\n"
        f"            'LOCALAPPDATA', {os_n}.path.expanduser('~')), 'ApeLock')\n"
        f"        {os_n}.makedirs(_rd, exist_ok=True)\n"
        f"        with open({os_n}.path.join(_rd, 'refuse.log'), 'a',\n"
        f"                  encoding='utf-8') as _rf:\n"
        f"            _rf.write(_rt.strftime('%Y-%m-%d %H:%M:%S ') + _msg\n"
        f"                      + ' (code=' + str(_code) + ')\\n')\n"
        f"    except Exception:\n"
        f"        pass\n"
        f"    {sys_n}.exit(_code)\n\n",
    ]
    # v1.11.18 P1：--wrap-mode 反 trace 包裹层（尽早安装，后续运行期
    # 异常也走净化钩子）
    if wrap_mode:
        parts.append(build_trace_sanitizer_source(sys_n, os_n))
    # ---- 【加固项 2】载荷密钥派生：文件里只有 seed，real_key 运行时生成 ----
    if needs_fp:
        parts.append(_fingerprint_runtime_source(fp_components, fp_fn))
    if needs_time:
        parts.append(_time_runtime_source(
            time_source, time_url, time_server, now_f, time_fallback))
    if license_pub:
        parts.append(_ed25519_runtime_src(h_n))
    if outer_key_present:
        parts.append(outer_block)
    if anti_vm:
        parts.append(vm_block)
    parts.append(
        f"def {ctx_f}():\n"
        f"    return {ctx_expr}\n\n"
        f"def {dk_f}(_s, _n):\n"
        f"    return {h_n}.sha256(_s + _n + {ctx_f}()).digest()\n\n")
    if cipher == "prf":
        parts.append(
            f"def {ks_f}(_key, _n, _ln):\n"
            f"    _out = bytearray()\n"
            f"    _c = 0\n"
            f"    while len(_out) < _ln:\n"
            f"        _out += {h_n}.sha256(_key + _n + _c.to_bytes(8, 'big')).digest()\n"
            f"        _c += 1\n"
            f"    return bytes(_out[:_ln])\n\n"
            f"def _apel_stream_xor(_d, _key, _n):\n"
            f"    return bytearray(a ^ b for a, b in zip(_d, {ks_f}(_key, _n, len(_d))))\n\n")
    parts.append(mitigation_block + gates + license_block + license_watch + aes_block)

    # ---- v1.11.31 H8/H7：anti-debug 移到 marshal.loads **之前** ----
    # 旧版先 marshal.loads 再查 gettrace/DR——code object 已物化，检测
    # 失去意义。现在与 anti-hook 同位：先验环境再解密。DR 检查同时修正
    # x64 布局（ContextFlags=CONTEXT_DEBUG_REGISTERS；Dr0 在 0x48，旧版
    # 误用 x86 偏移 0x04 且未设标志位，x64 上恒读 0）。
    anti_debug_pre = ""
    if anti_debug:
        anti_debug_pre = (
            f"if {sys_n}.gettrace() is not None or "
            f"{sys_n}.getprofile() is not None:\n"
            f"    {sys_n}.stderr.write('ApeLock: debugger detected\\n')\n"
            f"    {sys_n}.exit(5)\n"
            f"if {os_n}.name == 'nt':\n"
            f"    try:\n"
            f"        import ctypes as _ap_ct, struct as _ap_st\n"
            f"        _ap_is64 = _ap_st.calcsize('P') == 8\n"
            f"        _ap_buf = _ap_ct.create_string_buffer("
            f"0x4D8 if _ap_is64 else 0x2CC)\n"
            f"        _ap_st.pack_into('<I', _ap_buf, 0x30 if _ap_is64 else 0x0,\n"
            f"                         0x100010 if _ap_is64 else 0x10010)\n"
            f"        if _ap_ct.windll.kernel32.GetThreadContext(\n"
            f"                _ap_ct.windll.kernel32.GetCurrentThread(),\n"
            f"                _ap_buf):\n"
            f"            _ap_do = 0x48 if _ap_is64 else 0x04\n"
            f"            _ap_ws = 8 if _ap_is64 else 4\n"
            f"            for _ap_i in range(4):\n"
            f"                _ap_o = _ap_do + _ap_ws * _ap_i\n"
            f"                if int.from_bytes(\n"
            f"                        _ap_buf.raw[_ap_o:_ap_o + _ap_ws],\n"
            f"                        'little'):\n"
            f"                    {sys_n}.stderr.write("
            f"'ApeLock: hardware breakpoint (DR0-3)\\n')\n"
            f"                    {sys_n}.exit(5)\n"
            f"    except Exception:\n"
            f"        pass\n"
            f"elif {os_n}.name == 'posix':\n"
            f"    try:\n"
            f"        for _ap_ln in open('/proc/self/status'):\n"
            f"            if _ap_ln.startswith('TracerPid:'):\n"
            f"                if int(_ap_ln.split(':')[1]) != 0:\n"
            f"                    {sys_n}.stderr.write("
            f"'ApeLock: tracer attached\\n')\n"
            f"                    {sys_n}.exit(5)\n"
            f"                break\n"
            f"    except Exception:\n"
            f"        pass\n")

    # ---- 【加固项 4】运行环境完整性检测（反 hook / 反 dump）----
    if anti_hook:
        parts.append(
            f"def {gd_f}():\n"
            f"    _b = {sys_n}.modules.get('builtins')\n"
            f"    if hasattr({m_n}.loads, '__code__'):\n"
            f"        return False\n"
            f"    if type({m_n}.loads) is not type(len):\n"
            f"        return False\n"
            f"    if not hasattr({m_n}.loads, '__self__'):\n"
            f"        return False\n"
            f"    if getattr({m_n}.loads, '__module__', None) != 'marshal':\n"
            f"        return False\n"
            f"    if {sys_n}.modules.get('marshal') is not {m_n}:\n"
            f"        return False\n"
            f"    for _f in (getattr(_b, 'exec', None), getattr(_b, 'eval', None),\n"
            f"               getattr(_b, 'compile', None),\n"
            f"               getattr(_b, '__import__', None)):\n"
            f"        if _f is None or hasattr(_f, '__code__'):\n"
            f"            return False\n"
            f"        if type(_f) is not type(len):\n"
            f"            return False\n"
            f"    if hasattr({sys_n}.modules.get('types'), 'FunctionType'):\n"
            f"        if type({sys_n}.modules['types'].FunctionType) is not type(int):\n"
            f"            return False\n"
            f"    if {sys_n}.gettrace() is not None or {sys_n}.getprofile() is not None:\n"
            f"        return False\n"
            f"    _aa = getattr({sys_n}, 'addaudithook', None)\n"
            f"    if _aa is not None and (hasattr(_aa, '__code__')\n"
            f"            or type(_aa) is not type(len)):\n"
            f"        return False\n"
            f"    _ap_th = {sys_n}.modules.get('threading')\n"
            f"    if _ap_th is not None:\n"
            f"        _ap_t = getattr(_ap_th, 'Thread', None)\n"
            f"        # v1.11.31 M1：看门狗依赖 threading.Thread——函数桩替换\n"
            f"        # （lambda/def 有 __code__）时环境视为被篡改。类桩无法\n"
            f"        # 与真 Thread 区分（threading.Thread 本身是 Python 类），\n"
            f"        # 该残余风险由 rt c 兜底。\n"
            f"        if _ap_t is None or hasattr(_ap_t, '__code__'):\n"
            f"            return False\n"
            f"    return True\n\n")
    # 注：PEP 578 无审计 hook 枚举 API——预置的被动 audit hook（观察
    # 'exec' 事件直接拿 code object）在纯 Python 层原理上不可检测，
    # 上述检查只能覆盖 addaudithook 本身被替换的情形。该威胁的实质
    # 缓解是 rt c（解密不经 Python 层 exec 事件）。
    # ---- v0.7-1：函数级动态解密别名（骨架内 _apDyn 引用固定私有名，
    #      此处把加载器随机名的真实实现绑定过去；必须在骨架 exec 前定义）----
    if dyn_runtime:
        if cipher != "prf":
            raise ValueError("dyn_runtime 需要 cipher=prf（条目加密基于 PRF 层）")
        parts.append(
            f"def _apRf(_m, _c=13):\n"
            f"    {refuse_f}(_m, _c)\n\n"
            f"_apDk = {dk_f}\n\n"
            f"_apCtx = {ctx_f}\n\n"
            f"def _apKs(_d, _key, _n):\n"
            f"    return _apel_stream_xor(_d, _key, _n)\n\n"
            + (f"_apGd = {gd_f}\n\n" if anti_hook else
               f"def _apGd():\n"
               f"    return True\n\n"))
    cleanup_names = []
    if private or anti_dump:
        parts.append(
            f"def {wipe_f}(_b):\n"
            f"    if isinstance(_b, bytearray):\n"
            f"        for _i in range(len(_b)):\n"
            f"            _b[_i] = 0\n\n")
        cleanup_names = [data_c, layers_c, ks_f, dk_f, ctx_f, fp_fn,
                         now_f, outer_f, gd_f, refuse_f]
        if private:
            cleanup_names += ["_lic", "_sig", "_msg", "_lic_id", "_bind",
                              "_apel_now", "_raw", "_code", "_x", "_k",
                              "_apel_stream_xor", "_inner"]
    # ---- v1.11.28 P0：周期反 hook 复检 ----
    # gd_f 启动时只静态查一次；运行中挂上的 hook / trace 绕过静态检查。
    # 周期默认复用 lic_check_interval 节奏，或由 --hook-check-interval 单独
    # 指定。看门狗线程经默认参数绑定 gd_f 函数对象（private 模式清理
    # globals 后仍可复检）；失败 os._exit(6)——线程里 sys.exit 只杀线程。
    hook_watch = ""
    _hw_iv = int(hook_check_interval or 0) or int(lic_check_interval or 0)
    if anti_hook and _hw_iv > 0:
        hwt_f, hs_f = rand_name(rng), rand_name(rng)
        hook_watch = (
            f"\n# ---- 周期反 hook 复检（{_hw_iv}s）----\n"
            f"import threading as {hwt_f}t\n"
            f"def {hwt_f}_loop(_gd={gd_f}):\n"
            f"    import time as {hs_f}\n"
            f"    while True:\n"
            f"        {hs_f}.sleep({_hw_iv})\n"
            f"        try:\n"
            f"            _ok = _gd()\n"
            f"        except Exception:\n"
            f"            _ok = False\n"
            f"        if not _ok:\n"
            f"            {sys_n}.stderr.write("
            f"'ApeLock: environment integrity check failed (periodic)\\n')\n"
            f"            {os_n}._exit(6)\n"
            f"{hwt_f}t.Thread(target={hwt_f}_loop, daemon=True).start()\n\n")
    # ---- v1.11.29 构建期自完整性基线（防运行前篡改，无 license 也生效）----
    # 旧看门狗的自哈希基线在启动时对"当前文件"计算——攻击者先改文件再
    # 运行，基线即含篡改内容。此处改为：构建端对完整 loader 文本（基线
    # 行为占位符态）取 sha256 并回填；运行端读自身文件、把基线行还原为
    # 占位符后重哈希比对。CRLF 归一化，绕不过删行/改行。
    #
    # v1.11.31：非冻结产物（file_binding=True）在读取自身文件失败时
    # **fail-closed**（exit 9）——此前 `except: return True` 让
    # `exec(compile(art))`（无 __file__）直接绕过基线。冻结/归档产物
    # （file_binding=False）没有磁盘源文件可读，才允许跳过基线。
    #
    # raw_payload 模式（两层加壳）另外把内层密钥绑定到 _ap_H（骨架态
    # 文件哈希）：盲改任何字节都会使内层 HMAC 失败（exit 4）。注意
    # 这不是不可伪造的签名——H 可由产物公开重算，攻击者仍可重加密；
    # 它只把"改一行门禁"的成本抬高到"重做整条打包流程"。
    rv_fn, rv_var, rv_re = rand_name(rng), rand_name(rng), rand_name(rng)
    rv_fd = rand_name(rng)
    rv_t1, rv_t2, rv_H, rv_ok = (rand_name(rng), rand_name(rng),
                                 rand_name(rng), rand_name(rng))
    selfverify_block = (
        f"\n# ---- 构建期自完整性基线 ----\n"
        f"import re as {rv_re}\n"
        + (f"{rv_H} = None\n" if raw_payload else "")
        + f"{rv_var} = '{SELF_SHA_TOKEN}'\n\n"
        f"def {rv_fn}():\n"
        f"    global {rv_H}\n"
        f"    try:\n"
        f"        with open(__file__, 'rb') as {rv_fd}:\n"
        f"            {rv_t1} = {rv_fd}.read().replace(b'\\r\\n', b'\\n')\n"
        f"        {rv_t1} = {rv_re}.compile(\n"
        f"            rb\"(?m)^{rv_var} = '[0-9a-f]{{64}}'$\").sub(\n"
        f"            b\"{rv_var} = '{SELF_SHA_TOKEN}'\",\n"
        f"            {rv_t1}, count=1)\n"
        f"        {rv_ok} = ({h_n}.sha256({rv_t1}).hexdigest() == {rv_var})\n")
    if raw_payload:
        # t2 = t1 再把外层密文/层表行归位为占位符（行首锚定，不会误伤
        # 本函数内的模板字符串）——其哈希即骨架态 H，参与内层密钥派生。
        # 注意基线比对用 t1（外层密文/层表保持真实值），两者不可混用。
        selfverify_block += (
            f"        {rv_t2} = {rv_re}.compile(\n"
            f"            rb\"(?m)^{data_c} = b'[A-Za-z0-9+/=]+'$\").sub(\n"
            f"            b\"{data_c} = '{OUTER_B64_TOKEN}'\",\n"
            f"            {rv_t1}, count=1)\n"
            f"        {rv_t2} = {rv_re}.compile(\n"
            f"            rb\"(?m)^{layers_c} = .*$\").sub(\n"
            f"            b\"{layers_c} = '{LAYERS_TOKEN}'\",\n"
            f"            {rv_t2}, count=1)\n"
            f"        {rv_H} = {h_n}.sha256({rv_t2}).digest()\n"
            f"        return {rv_ok}\n")
    else:
        selfverify_block += f"        return {rv_ok}\n"
    selfverify_block += (
        f"    except (OSError, NameError):\n"
        f"        return {not file_binding!r}\n"
        f"if not {rv_fn}():\n"
        f"    {sys_n}.stderr.write('ApeLock: loader integrity check failed\\n')\n"
        f"    {sys_n}.exit(9)\n\n")
    cleanup_names += [rv_fn, rv_var, rv_re]
    parts.append(selfverify_block)
    # v1.11.57 P1-2：层表编码器（随机名，定义在层表赋值之前）
    ld_fn = rand_name(rng)
    layers_dec = decoder_source(ld_fn)
    if raw_payload:
        data_line = f"{data_c} = '{OUTER_B64_TOKEN}'\n"
        layers_line = f"{layers_c} = '{LAYERS_TOKEN}'\n"
        dk2_def = (f"\ndef {dk2_f}(_s, _n):\n"
                   f"    if not {rv_H}:\n"
                   f"        {sys_n}.stderr.write('ApeLock: integrity check failed\\n')\n"
                   f"        {sys_n}.exit(4)\n"
                   f"    return {h_n}.sha256(_s + _n + {ctx_f}() + b'|self|'"
                   f" + {rv_H}).digest()\n\n")
    else:
        data_line = f"{data_c} = " + _bytes_literal(payload_b64) + "\n"
        layers_line = f"{layers_c} = " + _layers_literal(layers, rng, ld_fn) + "\n"
        dk2_def = ""
    parts.append(
        layers_dec + "\n"
        + data_line
        + layers_line + "\n"
        + (f"if not {gd_f}():\n"
           f"    {sys_n}.stderr.write('ApeLock: environment integrity check failed\\n')\n"
           f"    {sys_n}.exit(6)\n" if anti_hook else "")
        + anti_debug_pre
        + hook_watch
        + dk2_def
        + decode
        + (f"_raw = bytearray({z_n}.decompress(_x))\n"
           f"{wipe_f}(_x)\n"
           f"_code = {m_n}.loads(_raw)\n"
           f"{wipe_f}(_raw)\n" if (private or anti_dump)
           else f"_raw = {z_n}.decompress(_x)\n_code = {m_n}.loads(_raw)\n")
        # v1.11.31：anti-debug 已前置（anti_debug_pre，在解密之前执行）——
        # 旧版此处 marshal.loads 之后的 gettrace/DR 检查形同虚设。
        + f"_g = globals()\n"
        + f"# 载荷 exec 进加载器命名空间：脚本/__main__ 与 import 两种语义都正确\n"
        + f"if {os_n}.environ.get(\"APELOCK_NO_MAIN\"):\n"
        + f"    _g[\"__name__\"] = \"_aplock\"  # 构建自验证：跳过主流程\n"
        + f"exec(_code, _g)\n")
    if private:
        parts.append(
            f"if '__dir__' not in _g:\n"
            f"    _apel_public = [k for k in _g if not k.startswith('_')]\n"
            f"    def _apel_dir():\n"
            f"        return sorted(_apel_public)\n"
            f"    _g['__dir__'] = _apel_dir\n")
    if private or anti_dump:
        names = repr(tuple(dict.fromkeys(cleanup_names)))
        parts.append(
            f"if {private!r}:\n"
            f"    for _n in {names}:\n"
            f"        _g.pop(_n, None)\n"
            f"    _g.pop('_code', None)\n"
            f"    _g.pop('_g', None)\n"
            f"    {gc_n}.collect()\n"
            f"else:\n"
            f"    for _n in ({data_c!r}, {layers_c!r}, '_x', '_raw', '_code',\n"
            f"             '_k', '_inner', {rv_fn!r}, {rv_var!r}, {rv_re!r}):\n"
            f"        _g.pop(_n, None)\n"
            f"    {gc_n}.collect()\n"
            f"{sys_n}.dont_write_bytecode = True\n")
    src = "".join(parts)

    def _sub_line(text: str, varname: str, repl: str) -> str:
        # 行首锚定整行替换：占位符赋值行只会命中一次（模板字符串都在
        # 行中，不与 ^ 锚定冲突）
        import re as _re
        return _re.compile(rf"(?m)^{_re.escape(varname)} = .*$").sub(
            lambda _m: repl, text, count=1)

    if raw_payload:
        # 两层加壳：H = 骨架态（外层密文/层表/基线均为占位符）整文件哈希
        # → 内层密钥绑定 H；外层常规打包（ctx0）。内层 blob 外层不可见。
        import marshal as _marshal
        import zlib as _zlib
        # v1.11.30 合并：compact 模式下业务 payload 由 core 用 lzma 压缩，
        # loader 里 z_n 也按 zfmt 指向 lzma。此处两层之间的 blob 必须用
        # 同一个算法压缩，否则运行端 z_n.decompress 解不开外层。
        # 两层的轮间/终层编码固定 b64（pack_payload 默认），与 raw_payload
        # 分支生成的解码循环严格对偶，不受 enc/inner_encode 影响。
        if zfmt == "lzma":
            import lzma as _lzma_blob
            _blob_compress = _lzma_blob.compress
        else:
            _blob_compress = _zlib.compress
        skel = src
        import os as _os_dbg
        if _os_dbg.environ.get("APELOCK_DEBUG_SKEL"):
            with open(_os_dbg.environ["APELOCK_DEBUG_SKEL"], "wb") as _df:
                _df.write(skel.encode("utf-8"))
        H = hashlib.sha256(skel.encode("utf-8")).digest()
        # 内层 ctx 与运行端 dk2 严格对偶：ctx() 已含 |outer| 段（仅当
        # outer_key 非空），故此处空 outer_key 不得拼接 |outer|
        inner_ctx = (bind_ctx + (b"|outer|" + outer_key if outer_key else b"")
                     + b"|self|" + H)
        inner_b64, layers2 = pack_payload(
            raw_payload, pack_rounds, cipher, rng, inner_ctx, outer_key=b"")
        blob = _blob_compress(_marshal.dumps((inner_b64, layers2)))
        outer_b64, layers1 = pack_payload(
            blob, pack_rounds, cipher, rng, bind_ctx, outer_key=outer_key)
        src = _sub_line(src, layers_c,
                        # 单行编码：运行端行首锚定还原要求层表赋值单行
                        f"{layers_c} = "
                        + _layers_literal(layers1, rng, ld_fn))
        src = _sub_line(src, data_c,
                        f"{data_c} = " + _bytes_literal(outer_b64))
    # 构建期自哈希基线：对"基线行为占位符"的完整文本取 sha256 后回填。
    # 运行端把回填值还原为占位符重哈希，实现对运行前篡改的零容忍。
    _self_sha = hashlib.sha256(src.encode("utf-8")).hexdigest()
    return _sub_line(src, rv_var, f"{rv_var} = '{_self_sha}'")
