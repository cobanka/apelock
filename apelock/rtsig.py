# -*- coding: utf-8 -*-
"""C 运行时签名（v1.11.27）。

缺口背景（PTracer 审计）：``--rt c`` 的解密/门禁全部在 ``apelockrt``
原生扩展内完成，但扩展本身没有签名。攻击者可以：

1. 把 ``refuse()`` patch 成 NOP；
2. 或用同名 .pyd/.so 替换整个运行时；

产物仍会正常 import —— 保护形同虚设。本模块用 Ed25519 给运行时
二进制做外部签名，``pack --rt c`` 在产物存根内嵌公钥与每个二进制的
SHA-256，import 之前先验签/验摘要，替换或 patch 后无法启动。

文件布局（``apelock_runtime/`` 内）::

    apelockrt.cp312-win_amd64.pyd
    apelockrt.cp312-win_amd64.pyd.sig   # 文本：magic + sha256 + sig
    apelockrt.pub                       # 32 字节公钥的 64 位 hex

诚实边界：签名保护的是**运行时二进制**。存根（明文 Python）仍可被
patch；打包后的存根另有构建期自哈希基线（v1.11.33），但它同样可被
重写。攻击者若掌握运行时源码（随 pip 包分发）与盐，还可重编译二进制
并用**自己的**密钥重签——因此本机制只防“盲替换同名 .pyd”，不构成
不可伪造的信任根。真正需要离线机密性时请使用 ``--outer-key`` /
``--outer-key-url`` 或服务端验证。
"""

import base64
import hashlib
import os

SIG_SUFFIX = ".sig"
PUB_NAME = "apelockrt.pub"
SIG_MAGIC = "apelock-runtime-sig-v1"


def _require_crypto():
    """返回 (Ed25519PrivateKey, serialization)。缺 cryptography 时报错。"""
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey)
        from cryptography.hazmat.primitives import serialization
    except ImportError:                       # noqa: BLE001
        raise RuntimeError(
            "运行时签名需要 cryptography：pip install cryptography")
    return Ed25519PrivateKey, serialization


def load_private_key(path):
    """加载 Ed25519 私钥路径（PEM/PKCS8）。"""
    from .license import load_private_key as _load
    return _load(path)


def public_key_raw(priv_or_path):
    """从私钥对象/路径得到 32 字节原始公钥。"""
    _, serialization = _require_crypto()
    priv = priv_or_path
    if isinstance(priv_or_path, (str, bytes, os.PathLike)):
        priv = load_private_key(os.fspath(priv_or_path))
    return priv.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sign_file(binary_path, priv_or_path, sig_path=""):
    """给单个运行时二进制写 ``<binary>.sig``。

    返回 ``{"path", "sig", "sha256"}``。签名覆盖二进制全部字节；
    sidecar 同时记录 sha256，便于快速排障（真伪仍由 Ed25519 决定）。
    """
    priv = priv_or_path
    if isinstance(priv_or_path, (str, bytes, os.PathLike)):
        priv = load_private_key(os.fspath(priv_or_path))
    with open(binary_path, "rb") as f:
        data = f.read()
    digest = hashlib.sha256(data).hexdigest()
    sig = priv.sign(data)
    text = (
        SIG_MAGIC + "\n"
        + "sha256=" + digest + "\n"
        + "sig=" + base64.b64encode(sig).decode("ascii") + "\n")
    sig_path = sig_path or (binary_path + SIG_SUFFIX)
    with open(sig_path, "w", encoding="ascii", newline="\n") as f:
        f.write(text)
    return {"path": binary_path, "sig": sig_path,
            "sha256": digest, "pubkey": public_key_raw(priv)}


def read_sig(sig_path):
    """读取 sidecar，返回 ``(sha256_hex, sig_bytes)``。

    兼容两种格式：v1 文本（magic + sha256 + sig）与裸 64 字节 Ed25519
    签名（旧工具/手工签名）。裸格式的 digest 返回空串。
    """
    with open(sig_path, "rb") as f:
        raw = f.read()
    if raw[:len(SIG_MAGIC)] != SIG_MAGIC.encode("ascii"):
        if len(raw) == 64:
            return "", raw
        raise ValueError("无法识别的运行时签名格式: %s" % sig_path)
    digest = ""
    sig = b""
    for line in raw.decode("ascii", "replace").splitlines()[1:]:
        if line.startswith("sha256="):
            digest = line[len("sha256="):].strip().lower()
        elif line.startswith("sig="):
            sig = base64.b64decode(line[len("sig="):].strip())
    if len(sig) != 64:
        raise ValueError("运行时签名长度错误（应为 64 字节）: %s" % sig_path)
    return digest, sig


def _verify_raw(pub32, msg, sig64):
    """优先 cryptography，缺失时回退 license 的纯 Python 验签。"""
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PublicKey)
    except ImportError:                       # noqa: BLE001
        from .license import _ed25519_verify_raw
        return bool(_ed25519_verify_raw(pub32, msg, sig64))
    try:
        Ed25519PublicKey.from_public_bytes(pub32).verify(sig64, msg)
        return True
    except Exception:                          # noqa: BLE001
        return False


def verify_file(binary_path, pub32, sig_path=""):
    """验签单个运行时二进制，返回 ``(ok, reason)``。"""
    sig_path = sig_path or (binary_path + SIG_SUFFIX)
    if not os.path.isfile(binary_path):
        return False, "运行时文件不存在: %s" % binary_path
    if not os.path.isfile(sig_path):
        return False, "缺少运行时签名: %s" % sig_path
    try:
        digest, sig = read_sig(sig_path)
    except (OSError, ValueError) as e:
        return False, str(e)
    with open(binary_path, "rb") as f:
        data = f.read()
    if digest:
        actual = hashlib.sha256(data).hexdigest()
        if actual != digest:
            return False, "运行时摘要不匹配（文件被修改）"
    if len(pub32) != 32:
        return False, "公钥长度错误（应为 32 字节）"
    if not _verify_raw(pub32, data, sig):
        return False, "运行时签名无效（非 vendor 签发或文件被替换）"
    return True, "ok"


def write_pubkey(directory, pub32):
    path = os.path.join(directory, PUB_NAME)
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write(pub32.hex() + "\n")
    return path


def read_pubkey(directory):
    """读取 ``apelockrt.pub``；不存在返回 b""。"""
    path = os.path.join(directory, PUB_NAME)
    if not os.path.isfile(path):
        return b""
    with open(path, "r", encoding="ascii") as f:
        text = f.read().strip()
    try:
        raw = bytes.fromhex(text)
    except ValueError:
        raise ValueError("apelockrt.pub 不是 64 位 hex: %s" % path)
    if len(raw) != 32:
        raise ValueError("apelockrt.pub 应为 32 字节，实际 %d" % len(raw))
    return raw


def runtime_binaries(directory):
    """列出目录中的运行时二进制（apelockrt.*.pyd/.so）。"""
    out = []
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return out
    for name in names:
        if not name.startswith("apelockrt."):
            continue
        if name.endswith((".pyd", ".so", ".dylib")):
            out.append(name)
    return out


def sign_runtime_dir(directory, priv_or_path):
    """给目录中所有运行时二进制签名并写公钥（CI/runtime-pack 用）。"""
    bins = runtime_binaries(directory)
    if not bins:
        raise ValueError("目录中没有 apelockrt.* 运行时: %s" % directory)
    priv = priv_or_path
    if isinstance(priv_or_path, (str, bytes, os.PathLike)):
        priv = load_private_key(os.fspath(priv_or_path))
    pub = public_key_raw(priv)
    signed = []
    for name in bins:
        signed.append(sign_file(os.path.join(directory, name), priv))
    write_pubkey(directory, pub)
    return {"ok": True, "dir": directory, "pubkey": pub.hex(),
            "signed": [os.path.basename(x["sig"]) for x in signed]}


def verify_runtime_dir(directory, pub32=None, engine=""):
    """校验目录中所有运行时二进制。

    返回 ``{"signed": bool, "pubkey": bytes, "digests": {name: sha256}}``。
    当存在 ``apelockrt.pub`` 时，**所有**二进制都必须有有效签名；缺一个
    即 fail-closed（避免同目录部分运行时被替换）。

    v1.11.61：``engine="rust"``（或环境变量 ``APELOCK_RT_ENGINE=rust``）
    改用 Rust 核心校验；默认仍走 Python/cryptography，保持兼容。
    """
    engine = (engine or os.environ.get("APELOCK_RT_ENGINE", "")
              ).strip().lower()
    if engine == "rust":
        from . import rust_rt
        if not rust_rt.available():
            raise RuntimeError(
                "APELOCK_RT_ENGINE=rust 但 apelock-rt 未构建；"
                "运行 scripts/build_rust_rt.ps1")
        report = rust_rt.verify_runtime_dir(directory, pub32)
        if not report.get("has_pub"):
            return {"signed": False, "pubkey": b"", "digests": {},
                    "sigs": {}, "engine": "rust"}
        entries = report.get("entries") or []
        if not entries:
            raise ValueError("目录中没有 apelockrt.* 运行时: %s" % directory)
        if not report.get("ok"):
            bad = [e for e in entries if not e.get("signed")]
            reason = (bad[0].get("reason") if bad
                      else "运行时目录校验失败")
            raise ValueError("运行时签名校验失败 [%s]: %s"
                             % (bad[0].get("name") if bad else "?", reason))
        digests = {e["name"]: e["sha256"] for e in entries}
        pub = (bytes.fromhex(report["pubkey"])
               if report.get("pubkey") else b"")
        sigs = {}
        for name in digests:
            _, sig = read_sig(os.path.join(directory, name) + SIG_SUFFIX)
            sigs[name] = base64.b64encode(sig).decode("ascii")
        return {"signed": True, "pubkey": pub, "digests": digests,
                "sigs": sigs, "engine": "rust"}
    pub = pub32 or read_pubkey(directory)
    bins = runtime_binaries(directory)
    if not pub:
        return {"signed": False, "pubkey": b"", "digests": {}, "sigs": {}}
    if not bins:
        raise ValueError("目录中没有 apelockrt.* 运行时: %s" % directory)
    digests = {}
    sigs = {}
    for name in bins:
        path = os.path.join(directory, name)
        ok, reason = verify_file(path, pub)
        if not ok:
            raise ValueError("运行时签名校验失败 [%s]: %s" % (name, reason))
        digests[name] = sha256_file(path)
        _, sig = read_sig(path + SIG_SUFFIX)
        sigs[name] = base64.b64encode(sig).decode("ascii")
    return {"signed": True, "pubkey": pub, "digests": digests, "sigs": sigs}


def runtime_trust(directory):
    """``verify_runtime_dir`` 的轻量包装：返回 ``(pub32, digests, signed)``。"""
    info = verify_runtime_dir(directory)
    return info["pubkey"], info["digests"], bool(info["signed"])


def _abi_suffix() -> str:
    try:
        import importlib.machinery
        return importlib.machinery.EXTENSION_SUFFIXES[0]
    except Exception:                       # noqa: BLE001
        return ""


def _tag_of(name: str) -> str:
    """apelockrt.cp39-win_amd64.pyd → cp39-win_amd64。"""
    stem = name[len("apelockrt."):] if name.startswith("apelockrt.") else name
    for ext in (".pyd", ".so", ".dylib"):
        if stem.endswith(ext):
            return stem[:-len(ext)]
    return stem


def runtime_report(directory, pub32=None):
    """非抛异常地报告目录内每个运行时的 ABI/签名状态（doctor/排障用）。

    与 ``verify_runtime_dir`` 的 fail-closed 不同，这里把每个文件的状态都
    列出来，便于区分「缺公钥」「签名无效」「ABI 不匹配」「缺少文件」，
    供 doctor 给出可执行的修复建议。
    """
    pub = pub32 if pub32 is not None else b""
    pub_error = ""
    if pub32 is None:
        try:
            pub = read_pubkey(directory)
        except (OSError, ValueError) as e:
            # doctor 依赖本函数做诊断：损坏的 pub 也要报告，而不是抛异常。
            pub_error = str(e)
    suffix = _abi_suffix()
    entries = []
    for name in runtime_binaries(directory):
        path = os.path.join(directory, name)
        entry = {
            "name": name,
            "tag": _tag_of(name),
            "abi_match": bool(suffix and name.endswith(suffix)),
            "signed": False,
            "reason": "",
        }
        if pub:
            try:
                entry["signed"], entry["reason"] = verify_file(path, pub)
            except OSError as e:
                entry["reason"] = str(e)
        elif pub_error:
            entry["reason"] = "apelockrt.pub 无效: %s" % pub_error
        else:
            entry["reason"] = "缺少 apelockrt.pub（未签名）"
        try:
            entry["sha256"] = sha256_file(path)
        except OSError:
            entry["sha256"] = ""
        entries.append(entry)
    return {
        "dir": directory,
        "pubkey": pub,
        "pub_error": pub_error,
        "has_pub": bool(pub),
        "entries": entries,
        "all_signed": bool(entries) and all(e["signed"] for e in entries),
        "consistent": bool(entries) and bool(pub) and all(
            e["signed"] for e in entries),
    }
