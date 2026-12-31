# -*- coding: utf-8 -*-
"""无云许可：全离线（air-gapped）激活闭环
=========================================
客户机与供应商之间**不经过任何网络**，只靠三个文本文件完成签发：

    客户机   apelock license request -o req.txt
    供应商   apelock license sign-req req.txt --key private.pem \\
                 --id L-001 --expiry 2027-12-31 -o L-001.lic
    客户机   apelock license install L-001.lic --pubkey public.pem

请求文件 ``APELOCK-REQ1`` 不自签名（客户机没有私钥），但带一个
``check=<sha256 前 32 位>`` 自校验哈希，用于在邮件/微信/截图转录过程中
发现字符损坏。许可证本身仍是标准 v3 Ed25519 签名件，运行端只验签。

**重放防护**：签发的许可证在 ``notes`` 里写入 ``req=<nonce>``，
``install`` 时要求该 nonce 与本地请求一致。供应商即使把「别人的证」发给
你，因为 nonce 不同也无法安装——这堵住了「同一张证发给多个客户」和
「拿到同事的证直接复用」两类问题。

诚实边界：nonce 只防**误发/挪用**，不防供应商主动伪造（供应商本来就持有
签名私钥）。离线的本质是「信任供应商私钥」，本模块不改变这个前提。
"""

import datetime
import hashlib
import os
import secrets

from .license import (license_payload_without_sig, sign_license,
                      verify_license_text)

REQ_HEAD = "# ApeLock Activation Request v1"
REQ_MAGIC = "APELOCK-REQ1"
REQ_FORMAT = "1"
REQ_FIELDS = ("format", "product", "machine_fp", "fp_parts", "nonce",
              "created", "dongle", "dongle_volume", "note")

# 请求文件里允许出现的最大字节数（防止误把许可证当请求读入）
MAX_REQUEST_BYTES = 64 * 1024


def _canonical(fields: dict) -> bytes:
    out = (REQ_MAGIC + "\n").encode("utf-8")
    for key in REQ_FIELDS:
        out += ("%s=%s\n" % (key, fields.get(key, ""))).encode("utf-8")
    return out


def _check_of(fields: dict) -> str:
    return hashlib.sha256(_canonical(fields)).hexdigest()[:32]


def _clean(value, limit: int = 200) -> str:
    """去掉换行/回车（会破坏逐行格式），并截断超长值。"""
    text = "" if value is None else str(value)
    text = text.replace("\r", " ").replace("\n", " ").strip()
    return text[:limit]


def build_request(product: str = "APP", machine_fp: str = "",
                  fp_parts: str = "base", dongle: str = "",
                  dongle_volume: str = "",
                  note: str = "", nonce: str = "",
                  created: str = "") -> str:
    """生成激活请求文本。nonce 缺省时随机 16 字节（32 位十六进制）。"""
    if not machine_fp:
        raise ValueError("激活请求需要机器指纹（先运行 apelock fingerprint）")
    fields = {
        "format": REQ_FORMAT,
        "product": _clean(product, 64) or "APP",
        "machine_fp": _clean(machine_fp, 512),
        "fp_parts": _clean(fp_parts, 64) or "base",
        "nonce": _clean(nonce, 64) or secrets.token_hex(16),
        "created": _clean(created, 32) or datetime.date.today().isoformat(),
        "dongle": _clean(dongle, 64),
        "dongle_volume": _clean(dongle_volume, 64),
        "note": _clean(note, 200),
    }
    lines = [REQ_HEAD]
    for key in REQ_FIELDS:
        lines.append("%s=%s" % (key, fields[key]))
    lines.append("check=%s" % _check_of(fields))
    return "\n".join(lines) + "\n"


def parse_request(text: str) -> dict:
    """解析并校验激活请求。格式错误或 check 不符时抛 ValueError。"""
    if not text:
        raise ValueError("激活请求为空")
    if len(text.encode("utf-8", "replace")) > MAX_REQUEST_BYTES:
        raise ValueError("激活请求过大（>%d 字节）" % MAX_REQUEST_BYTES)
    fields = {}
    check = ""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        if key == "check":
            check = val.strip()
        elif key in REQ_FIELDS:
            fields[key] = val.strip()
    if fields.get("format") != REQ_FORMAT:
        raise ValueError("不是 APELOCK-REQ1 激活请求（format=%r）"
                         % fields.get("format"))
    for key in ("product", "machine_fp", "nonce"):
        if not fields.get(key):
            raise ValueError("激活请求缺少 %s" % key)
    expect = _check_of(fields)
    if not check:
        raise ValueError("激活请求缺少 check 校验值（可能被截断）")
    if check != expect:
        raise ValueError("激活请求校验失败（内容在传递中被改动）")
    return fields


def request_nonce(text_or_fields) -> str:
    """取请求里的 nonce（接受文本或已解析字典）。"""
    fields = (parse_request(text_or_fields)
              if isinstance(text_or_fields, str) else text_or_fields)
    return (fields or {}).get("nonce", "")


def sign_response(priv_key, request, *, license_id: str = "",
                  expiry: str = "", not_before: str = "",
                  features: str = "", notes: str = "",
                  wrap: str = "", version: int = 4) -> str:
    """供应商侧：按激活请求签发许可证文本（离线，不联网）。

    默认签发 v4=LIC4（S6.3，kid 由签名公钥自动派生）；version=3 回退旧 v3。
    """
    req = (parse_request(request) if isinstance(request, str) else request)
    if not req:
        raise ValueError("缺少激活请求")

    feats = [x.strip() for x in (features or "").split(",") if x.strip()]
    dongle = (req.get("dongle") or "").strip()
    # 请求里声明了硬件锁 → 自动写入 dongle=ID（调用方显式给出时不覆盖）
    if dongle and not any(x.startswith("dongle=") for x in feats):
        feats.append("dongle=%s" % dongle)
    # 卷序列号绑定：把客户机侧的卷号一并签入，换一根 U 盘即失效
    volume = (req.get("dongle_volume") or "").strip()
    if dongle and volume and not any(x.startswith("dvol=") for x in feats):
        feats.append("dvol=%s" % volume)

    note_parts = ["req=%s" % req.get("nonce", "")]
    if notes.strip():
        note_parts.append(_clean(notes, 200))
    merged_notes = "; ".join([p for p in note_parts if p])

    return sign_license(
        priv_key,
        product=req.get("product") or "APP",
        expiry=expiry,
        machine_fp=req.get("machine_fp") or "",
        notes=merged_notes,
        license_id=license_id,
        not_before=not_before,
        features=",".join(feats),
        wrap=wrap,
        version=version,
    )


def install(lic_text: str, request, pub32: bytes):
    """客户机侧：验签 + 校验与激活请求的 nonce 绑定。

    返回 ``(fields, None)`` 或 ``(None, 错误文本)``。
    """
    ok, payload = verify_license_text(pub32, lic_text)
    if not ok:
        return None, payload
    fields = payload if isinstance(payload, dict) else {}
    try:
        req = (parse_request(request) if isinstance(request, str)
               else (request or {}))
    except ValueError as exc:
        return None, "激活请求无效: %s" % exc

    notes = fields.get("notes") or ""
    got = ""
    for part in notes.split(";"):
        part = part.strip()
        if part.startswith("req="):
            got = part[4:].strip()
            break
    if not got:
        return None, "许可证未绑定激活请求（notes 中缺少 req=<nonce>）"
    if got != req.get("nonce"):
        return None, "许可证与本次激活请求不匹配（nonce 不符）"
    if (fields.get("product") or "") != (req.get("product") or ""):
        return None, "许可证产品名与请求不一致"
    if (fields.get("machine_fp") or "") != (req.get("machine_fp") or ""):
        return None, "许可证绑定的机器指纹与请求不一致"
    return fields, None


def write_license(path: str, lic_text: str) -> str:
    """原子写许可证文件（0600），返回最终路径。"""
    dest = os.path.abspath(path)
    parent = os.path.dirname(dest)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = dest + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(lic_text if lic_text.endswith("\n") else lic_text + "\n")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, dest)
    return dest


def read_license(path: str) -> str:
    """读许可证文本；超过 64KB 直接拒绝（防止把大文件当证读）。"""
    if os.path.getsize(path) > MAX_REQUEST_BYTES:
        raise ValueError("许可证文件过大（>%d 字节）" % MAX_REQUEST_BYTES)
    with open(path, "r", encoding="utf-8-sig") as f:
        return f.read()


def inspect(lic_text: str, pub32: bytes = b""):
    """只读解析：有公钥时验签，无公钥时仅解析字段（明确标注未验签）。"""
    fields, _msg, _sig = license_payload_without_sig(lic_text)
    if pub32:
        ok, payload = verify_license_text(pub32, lic_text)
        if not ok:
            return None, payload
        return (payload if isinstance(payload, dict) else fields), None
    fields["_verified"] = "0"
    return fields, None
