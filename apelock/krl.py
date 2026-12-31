# -*- coding: utf-8 -*-
"""签名密钥吊销清单（KRL）与信任环校验（S6，见 docs/ABX_SPEC.md §7.10）。

KRL 行文本格式（UTF-8）：
    # ApeLock KRL v1
    epoch=<非负整数>
    issued_at=<YYYY-MM-DD>
    key=<kid32hex> effective_at=<YYYY-MM-DD> reason=<token>
    ...
    signature=<base64 Ed25519>

约束（解析即强制）：
- `key` 行必须按 kid 的 32 位小写 hex 字典序严格升序、不得重复；
- reason 仅允许 ``[A-Za-z0-9._-]+``；日期均为 ``YYYY-MM-DD``；
- 未知字段、重复字段、缺少必填字段一律拒绝；
- 规范签名消息 =
  ``"APELOCK-KRL1\\n" + "epoch=<n>\\nissued_at=<d>\\n" +
  "key=<kid> effective_at=<date> reason=<reason>\\n" ...``；
- 由离线根密钥（与许可证签名密钥分离）做 Ed25519 签名。

信任环目录（与 docs/KEY_MANAGEMENT.md §5.2 一致）：
    <trust_dir>/<kid32hex>.pub   32B 原始 Ed25519 公钥；文件名必须等于
                                 内容派生 kid（不一致即拒绝加载）
    <trust_dir>/retired.txt      可选：`<kid> <not_after YYYY-MM-DD>`
KRL 与根公钥由调用方显式传入（不放在信任目录内，避免自证）。
"""
import base64
import datetime
import os
import re

from .license import (_ed25519_verify_raw, check_license_gates,
                      kid_from_pubkey, license_payload_without_sig,
                      verify_license_text)

KRL_HEAD = "APELOCK-KRL1\n"
_KID_RE = re.compile(r"^[0-9a-f]{32}$")
_REASON_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


class KrlError(ValueError):
    """KRL 或信任环结构非法。"""


def _today():
    return datetime.date.today()


def _parse_date(text, what):
    if not isinstance(text, str) or not _DATE_RE.match(text):
        raise KrlError("%s 必须为 YYYY-MM-DD" % what)
    try:
        return datetime.date(int(text[0:4]), int(text[5:7]), int(text[8:10]))
    except ValueError:
        raise KrlError("%s 不是合法日期: %s" % (what, text))


def _normalize_entries(entries):
    """校验并按 kid 升序规范化吊销条目；返回 [(kid, eff, reason)]。"""
    out = []
    seen = set()
    for item in entries or ():
        if isinstance(item, dict):
            kid = item.get("kid", "")
            eff = item.get("effective_at", "")
            reason = item.get("reason", "")
        else:
            kid, eff, reason = item
        kid = str(kid).lower()
        if not _KID_RE.match(kid):
            raise KrlError("KRL kid 必须为 32 位小写 hex: %r" % kid)
        if kid in seen:
            raise KrlError("KRL 重复 kid: %s" % kid)
        seen.add(kid)
        _parse_date(eff, "effective_at")
        if not isinstance(reason, str) or not _REASON_RE.match(reason):
            raise KrlError("KRL reason 仅允许 [A-Za-z0-9._-]+: %r" % reason)
        out.append((kid, eff, reason))
    out.sort(key=lambda x: x[0])
    return out


def krl_canonical(epoch, issued_at, entries):
    """构造 KRL 规范签名消息（bytes）。"""
    try:
        epoch = int(epoch)
    except (TypeError, ValueError):
        raise KrlError("KRL epoch 必须为非负整数")
    if epoch < 0:
        raise KrlError("KRL epoch 必须为非负整数")
    _parse_date(issued_at, "issued_at")
    rows = _normalize_entries(entries)
    out = KRL_HEAD + "epoch=%d\nissued_at=%s\n" % (epoch, issued_at)
    for kid, eff, reason in rows:
        out += "key=%s effective_at=%s reason=%s\n" % (kid, eff, reason)
    return out.encode("utf-8")


def sign_krl(root_private_key, entries, epoch, issued_at=""):
    """用离线根私钥签发 KRL 文本。entries: [(kid, effective_at, reason)]。"""
    if not issued_at:
        issued_at = _today().isoformat()
    _parse_date(issued_at, "issued_at")
    rows = _normalize_entries(entries)
    msg = krl_canonical(epoch, issued_at, rows)
    try:
        sig = root_private_key.sign(msg)
    except Exception as exc:
        raise KrlError("根私钥签名失败: %s" % exc)
    lines = ["# ApeLock KRL v1",
             "epoch=%d" % int(epoch),
             "issued_at=%s" % issued_at]
    for kid, eff, reason in rows:
        lines.append("key=%s effective_at=%s reason=%s" % (kid, eff, reason))
    lines.append("signature=" + base64.b64encode(sig).decode("ascii"))
    return "\n".join(lines) + "\n"


def parse_krl(text):
    """严格解析 KRL 文本；返回 dict(epoch, issued_at, entries, signature,
    message)。非法抛 KrlError。"""
    if not isinstance(text, str):
        raise KrlError("KRL 必须为文本")
    epoch = None
    issued_at = None
    sig_b64 = None
    entries = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise KrlError("KRL 行缺少 '=': %s" % line[:40])
        key, _, val = line.partition("=")
        if key == "epoch":
            if epoch is not None:
                raise KrlError("KRL epoch 字段重复")
            if not val.isdigit():
                raise KrlError("KRL epoch 必须为非负整数")
            epoch = int(val)
        elif key == "issued_at":
            if issued_at is not None:
                raise KrlError("KRL issued_at 字段重复")
            _parse_date(val, "issued_at")
            issued_at = val
        elif key == "signature":
            if sig_b64 is not None:
                raise KrlError("KRL signature 字段重复")
            sig_b64 = val
        elif key == "key":
            parts = val.split(" ")
            if (len(parts) != 3
                    or not parts[1].startswith("effective_at=")
                    or not parts[2].startswith("reason=")):
                raise KrlError("KRL key 行格式错误")
            kid = parts[0].lower()
            eff = parts[1][len("effective_at="):]
            reason = parts[2][len("reason="):]
            if parts[0] != kid or not _KID_RE.match(kid):
                raise KrlError("KRL kid 必须为 32 位小写 hex")
            _parse_date(eff, "effective_at")
            if not _REASON_RE.match(reason):
                raise KrlError("KRL reason 仅允许 [A-Za-z0-9._-]+")
            entries.append((kid, eff, reason))
        else:
            raise KrlError("KRL 未知字段: %s" % key)
    if epoch is None:
        raise KrlError("KRL 缺少 epoch")
    if issued_at is None:
        raise KrlError("KRL 缺少 issued_at")
    if sig_b64 is None:
        raise KrlError("KRL 缺少 signature")
    try:
        sig = base64.b64decode(sig_b64)
    except Exception:
        raise KrlError("KRL signature base64 非法")
    if len(sig) != 64:
        raise KrlError("KRL signature 必须为 64 字节")
    kids = [e[0] for e in entries]
    if kids != sorted(kids) or len(set(kids)) != len(kids):
        raise KrlError("KRL key 行必须按 kid 升序且不重复")
    msg = krl_canonical(epoch, issued_at, entries)
    return {"epoch": epoch, "issued_at": issued_at, "entries": entries,
            "signature": sig, "message": msg}


def verify_krl(root_pub32, text):
    """校验 KRL 结构 + 根签名。返回 (ok, krl dict 或错误串)。"""
    try:
        krl = parse_krl(text)
    except KrlError as exc:
        return False, str(exc)
    if not isinstance(root_pub32, (bytes, bytearray)) or len(root_pub32) != 32:
        return False, "KRL 根公钥必须为 32 字节"
    root_pub32 = bytes(root_pub32)
    ok = False
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PublicKey)
        Ed25519PublicKey.from_public_bytes(root_pub32).verify(
            krl["signature"], krl["message"])
        ok = True
    except ImportError:
        ok = _ed25519_verify_raw(root_pub32, krl["message"], krl["signature"])
    except Exception:
        ok = _ed25519_verify_raw(root_pub32, krl["message"], krl["signature"])
    if not ok:
        return False, "KRL 根签名验证失败"
    return True, krl


def revoked_kids(krl, today=None):
    """返回已生效（effective_at <= today）的 kid 集合。"""
    day = today or _today()
    if isinstance(day, str):
        day = _parse_date(day, "today")
    out = set()
    for kid, eff, _reason in krl.get("entries", ()):
        if _parse_date(eff, "effective_at") <= day:
            out.add(kid)
    return out


def revocation_reason(krl, kid, today=None):
    """返回 kid 在 today 已生效的吊销原因；未生效/不在清单返回 None。"""
    day = today or _today()
    if isinstance(day, str):
        day = _parse_date(day, "today")
    for k, eff, reason in krl.get("entries", ()):
        if k == kid and _parse_date(eff, "effective_at") <= day:
            return reason
    return None


def _state_path(state_path=None):
    return (state_path or os.environ.get("APELOCK_KRL_STATE")
            or os.path.join(
                os.environ.get("APELOCK_HOME") or os.path.expanduser("~/.apelock"),
                "krl_epoch.state"))


def check_krl_epoch(krl, state_path=None):
    """KRL epoch 单调不回退：None=通过；返回错误串。成功后写回 epoch。"""
    path = _state_path(state_path)
    epoch = int(krl.get("epoch", 0))
    last = None
    try:
        with open(path, "r", encoding="utf-8") as f:
            txt = f.read().strip()
        if txt.isdigit():
            last = int(txt)
    except OSError:
        last = None
    if last is not None and epoch < last:
        return "KRL epoch 回退（当前 %d < 已记录 %d）" % (epoch, last)
    if last is None or epoch > last:
        try:
            d = os.path.dirname(path)
            if d:
                os.makedirs(d, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write("%d\n" % epoch)
        except OSError:
            pass
    return None


def load_keyring(trust_dir):
    """加载信任目录下 ``*.pub``（32B 原始公钥）；文件名须等于内容派生 kid。

    返回 {kid_hex: pubkey_bytes}；公钥长度/文件名不一致即抛 KrlError。
    """
    if not os.path.isdir(trust_dir):
        raise KrlError("信任目录不存在: %s" % trust_dir)
    out = {}
    for name in sorted(os.listdir(trust_dir)):
        if not name.endswith(".pub"):
            continue
        stem = name[:-4]
        full = os.path.join(trust_dir, name)
        with open(full, "rb") as f:
            raw = f.read()
        if len(raw) != 32:
            raise KrlError("信任公钥 %s 必须为 32 字节原始公钥" % name)
        derived = kid_from_pubkey(raw)
        if stem != derived:
            raise KrlError("信任公钥文件名与 kid 不一致: %s（应为 %s.pub）"
                           % (name, derived))
        out[derived] = raw
    return out


def load_retired(trust_dir):
    """读取 retired.txt：每行 ``<kid32hex> <not_after YYYY-MM-DD>``。"""
    path = os.path.join(trust_dir, "retired.txt")
    out = {}
    if not os.path.isfile(path):
        return out
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) != 2:
                raise KrlError("retired.txt 行格式错误: %s" % line[:60])
            kid = parts[0].lower()
            if parts[0] != kid or not _KID_RE.match(kid):
                raise KrlError("retired.txt kid 非法: %s" % parts[0])
            _parse_date(parts[1], "not_after")
            out[kid] = parts[1]
    return out


def verify_license_in_ring(lic_text, trust_dir, krl_text=None,
                           root_pub32=None, product="", fp="", today=None,
                           state_path=None, require_krl=False):
    """信任环 + KRL 下的 LIC4 验证；返回 (ok, payload_or_error, info)。

    规则：仅 LIC4；kid 必须命中信任环；KRL 给出则验根签名并检查 epoch
    单调，已生效吊销即拒绝；retired 仅接受 issued <= not_after 的许可证；
    通过后走 verify_license_text + check_license_gates。
    """
    info = {}
    try:
        fields, _msg, _sig = license_payload_without_sig(lic_text)
    except Exception as exc:                         # noqa: BLE001
        return False, "License 格式错误: %s" % exc, info
    fmt = fields.get("format", "")
    if fmt != "4":
        return False, "信任环校验要求 LIC4 许可证（当前 format=%s）" % fmt, info
    kid = fields.get("kid", "")
    info["kid"] = kid
    try:
        ring = load_keyring(trust_dir)
        retired = load_retired(trust_dir)
    except (KrlError, OSError) as exc:
        return False, str(exc), info
    if kid not in ring:
        return False, "未知 kid（不在信任环内）: %s" % kid, info
    if krl_text:
        if root_pub32 is None:
            return False, "校验 KRL 需提供根公钥", info
        ok, krl = verify_krl(root_pub32, krl_text)
        if not ok:
            return False, krl, info
        info["krl_epoch"] = krl["epoch"]
        err = check_krl_epoch(krl, state_path)
        if err:
            return False, err, info
        reason = revocation_reason(krl, kid, today)
        if reason is not None:
            info["state"] = "revoked"
            return False, ("签名密钥已被吊销（kid=%s reason=%s）"
                           % (kid, reason)), info
    elif require_krl:
        return False, "高安全策略要求提供 KRL", info
    if kid in retired:
        not_after = retired[kid]
        issued = fields.get("issued", "")
        info["state"] = "retired"
        info["not_after"] = not_after
        if not issued or issued > not_after:
            return False, ("签名密钥已 retired（kid=%s，not_after=%s），"
                           "许可证签发日期 %s 超期"
                           % (kid, not_after, issued or "(空)")), info
    else:
        info["state"] = "active"
    ok, payload = verify_license_text(ring[kid], lic_text)
    if not ok:
        return False, payload, info
    gate = check_license_gates(payload, current_fp=fp or "",
                               product=product or "", now_date=today)
    if gate:
        return False, gate, info
    return True, payload, info
