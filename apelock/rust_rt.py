# -*- coding: utf-8 -*-
"""Rust 运行时工具桥（v1.11.61）。

Rust 里程碑 1：``apelock-rt`` 用 MIT 许可的独立实现覆盖 ``--rt c`` 的
安全关键原语——PRF-XOR 流加密、密钥派生、HMAC-SHA256、Ed25519 验签，
以及运行时目录 fail-closed 校验。

迁移期策略：**不改变** ``--rt c`` 的默认 C 运行时；Python 侧按需调用
Rust 工具（doctor 探测、构建期校验、CI）。等 Rust 侧覆盖完整运行时
接口后，再通过 ``APELOCK_RT_ENGINE=rust`` 切换。

二进制查找顺序：
1. ``APELOCK_RUST_RT`` 环境变量；
2. ``<repo>/rust/target/release/apelock-rt[.exe]``；
3. ``<repo>/rust/target/debug/apelock-rt[.exe]``；
4. ``<repo>/bin/apelock-rt[.exe]``；
5. ``PATH``。
"""

import json
import os
import shutil
import subprocess

_EXE = "apelock-rt.exe" if os.name == "nt" else "apelock-rt"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD_HINT = ("apelock-rt 未构建；运行 "
              "scripts\\build_rust_rt.ps1（或 cargo build --release "
              "--manifest-path rust/Cargo.toml）")

# v1.11.61：外部二进制信任。
# 与 apelock_runtime/apelockrt.pub 相同的 vendor 公钥；官方 apelock-rt
# 由 vendor 私钥签名。本地开发可用 APELOCK_RUST_RT_PUB 指向自己的公钥，
# 或显式设置 APELOCK_RUST_RT_ALLOW_UNSIGNED=1（仅调试，不建议生产）。
# v2.0 GA 环境验证债收口：信任根统一到仓库 keys/private.pem 体系，
# 与 C 运行时 apelockrt.pub（9fc424…）同源，避免 C/Rust 双信任根漂移。
_PINNED_PUB_HEX = (
    "9fc424cbf97e6989d985fdcfd94d24632157bb456627d62f49cad4ad70f479c0")  # noqa: secret — vendor 公钥，非私钥
_TRUST_ENV = "APELOCK_RUST_RT_PUB"
_ALLOW_UNSIGNED_ENV = "APELOCK_RUST_RT_ALLOW_UNSIGNED"
_TRUST_CACHE = {}


def candidate_paths():
    out = []
    env = os.environ.get("APELOCK_RUST_RT", "").strip()
    if env:
        out.append(env)
    out += [
        os.path.join(ROOT, "rust", "target", "release", _EXE),
        os.path.join(ROOT, "rust", "target", "debug", _EXE),
        os.path.join(ROOT, "bin", _EXE),
    ]
    return out


def find_binary() -> str:
    """定位二进制；只负责找路径，信任校验由 :func:`verify_binary` 完成。"""
    for path in candidate_paths():
        if path and os.path.isfile(path):
            return path
    return shutil.which("apelock-rt") or ""


def _allow_unsigned() -> bool:
    return os.environ.get(_ALLOW_UNSIGNED_ENV, "").strip().lower() in (
        "1", "true", "yes", "on")


def trusted_pub() -> bytes:
    """返回信任根公钥（32 字节）：环境变量优先，否则 vendor 内置公钥。"""
    raw = os.environ.get(_TRUST_ENV, "").strip()
    if raw:
        try:
            pub = bytes.fromhex(raw)
        except ValueError:
            raise RuntimeError("%s 不是 hex: %r" % (_TRUST_ENV, raw))
        if len(pub) != 32:
            raise RuntimeError("%s 应为 32 字节，实际 %d"
                               % (_TRUST_ENV, len(pub)))
        return pub
    return bytes.fromhex(_PINNED_PUB_HEX)


def verify_binary(binary: str = "") -> tuple:
    """校验 ``apelock-rt`` 的 Ed25519 sidecar，返回 ``(ok, reason)``。

    结果按 ``(路径, mtime, size)`` 缓存，避免每次 ``_run`` 都重读整个
    二进制。缺少签名默认 fail-closed；仅调试可用
    ``APELOCK_RUST_RT_ALLOW_UNSIGNED=1`` 放行。
    """
    exe = binary or find_binary()
    if not exe:
        return False, BUILD_HINT
    try:
        st = os.stat(exe)
    except OSError as e:
        return False, str(e)
    cache_key = (os.path.abspath(exe), st.st_mtime_ns, st.st_size)
    if cache_key in _TRUST_CACHE:
        return _TRUST_CACHE[cache_key]
    sig_path = exe + ".sig"
    if not os.path.isfile(sig_path):
        if _allow_unsigned():
            result = (True, "%s=1（未签名调试放行）" % _ALLOW_UNSIGNED_ENV)
        else:
            result = (False, (
                "缺少签名 %s；官方构建请运行 scripts/build_rust_rt.ps1，"
                "本地开发可设置 %s=<pub hex> 或 %s=1"
                % (sig_path, _TRUST_ENV, _ALLOW_UNSIGNED_ENV)))
    else:
        from . import rtsig
        ok, reason = rtsig.verify_file(exe, trusted_pub())
        result = (ok, reason if ok else "签名校验失败: " + reason)
    _TRUST_CACHE[cache_key] = result
    return result


def is_trusted() -> bool:
    return verify_binary()[0]


def _require_trusted(exe: str) -> None:
    ok, reason = verify_binary(exe)
    if not ok:
        raise RuntimeError("apelock-rt 未通过信任校验: %s" % reason)


def available() -> bool:
    """二进制是否存在（不代表已通过签名校验）。"""
    return bool(find_binary())


def version(binary: str = "") -> str:
    exe = binary or find_binary()
    if not exe:
        return ""
    try:
        r = subprocess.run([exe, "version"], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True,
                           timeout=10)
        return (r.stdout or "").strip()
    except Exception:           # noqa: BLE001
        return ""


def status() -> dict:
    """doctor 用：只读探测，不跑 selftest（避免每次自检都起进程）。"""
    exe = find_binary()
    if not exe:
        return {"available": False, "path": "", "version": "",
                "trusted": False, "trust_reason": "",
                "hint": BUILD_HINT}
    trusted, reason = verify_binary(exe)
    return {"available": True, "path": exe, "version": version(exe),
            "trusted": trusted, "trust_reason": reason, "hint": ""}


def _run(args, data=None, timeout=120):
    exe = find_binary()
    if not exe:
        raise FileNotFoundError(BUILD_HINT)
    _require_trusted(exe)
    return subprocess.run([exe] + [str(a) for a in args], input=data,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=timeout)


def selftest() -> dict:
    r = _run(["selftest"], timeout=30)
    return {"ok": r.returncode == 0,
            "stdout": (r.stdout or b"").decode("utf-8", "replace").strip(),
            "stderr": (r.stderr or b"").decode("utf-8", "replace").strip()}


def _json_stdin(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def prf_xor(data: bytes, key: bytes, nonce: bytes) -> bytes:
    """与 ``rt._prf_xor_py`` / C 端 ``prf_xor`` 对偶的流加密。

    v1.11.61：key/nonce 不再走 argv，改为 stdin 首行 JSON，随后是原始
    数据；避免进程命令行泄漏密钥。
    """
    header = _json_stdin({"key": key.hex(), "nonce": nonce.hex()}) + b"\n"
    r = _run(["prf-xor", "--stdin"], data=header + bytes(data))
    if r.returncode != 0:
        raise RuntimeError("apelock-rt prf-xor 失败: %s"
                           % (r.stderr or b"").decode("utf-8", "replace"))
    return r.stdout


def derive_key(parts) -> bytes:
    """SHA-256(part0 || part1 || ...)，与运行时密钥派生同形。"""
    payload = _json_stdin(
        {"parts": [bytes(part).hex() for part in parts]})
    r = _run(["derive-key", "--stdin"], data=payload)
    if r.returncode != 0:
        raise RuntimeError("apelock-rt derive-key 失败: %s"
                           % (r.stderr or b"").decode("utf-8", "replace"))
    return bytes.fromhex((r.stdout or b"").decode("ascii").strip())


def verify_runtime_dir(directory: str, pub32=None) -> dict:
    """用 Rust 校验运行时目录（fail-closed），返回 CLI 的 JSON 报告。"""
    payload = {"dir": os.fspath(directory)}
    if pub32:
        payload["pub"] = bytes(pub32).hex()
    r = _run(["verify", "--stdin"], data=_json_stdin(payload))
    text = (r.stdout or b"").decode("utf-8", "replace").strip()
    try:
        report = json.loads(text)
    except ValueError:
        report = {"ok": False, "entries": [],
                  "error": (r.stderr or b"").decode("utf-8", "replace")}
    report["engine"] = "rust"
    report["exit_code"] = r.returncode
    return report


def verify_ticket(ticket: str, pub32, machine_fp: str = "",
                  product: str = "", now: int = 0,
                  ttl_skew: int = 300) -> dict:
    """用 Rust 验签短期票据，返回 ``{"ok","key","payload"}`` 或错误。

    v1.11.61：票据/公钥/指纹经 stdin JSON 传递，避免票据 payload 里的
    outer key 出现在进程命令行。
    """
    payload = {
        "ticket": str(ticket),
        "pub": bytes(pub32).hex(),
        "now": int(now or 0),
        "skew": int(ttl_skew),
    }
    if machine_fp:
        payload["fp"] = str(machine_fp)
    if product:
        payload["product"] = str(product)
    r = _run(["ticket-verify", "--stdin"], data=_json_stdin(payload))
    text = (r.stdout or b"").decode("utf-8", "replace").strip()
    try:
        report = json.loads(text)
    except ValueError:
        report = {"ok": False,
                  "error": (r.stderr or b"").decode("utf-8", "replace")}
    if report.get("ok") and not report.get("key"):
        report = {"ok": False, "error": "apelock-rt 返回缺少 key"}
    report["engine"] = "rust"
    report["exit_code"] = r.returncode
    return report
