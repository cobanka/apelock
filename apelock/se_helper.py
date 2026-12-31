# -*- coding: utf-8 -*-
"""macOS Secure Enclave 外部 helper 协议（v1.11.81）
=====================================================
ApeLock **不内置** Secure Enclave 访问，也不随包分发 CryptoKit 代码。
本模块只定义「ApeLock ↔ 用户自带签名 helper」之间的一问一答协议：

    请求（stdin，单行 JSON + \n）
      {"v":1,"op":"probe|generate|unseal|attest","context":"apelock",
       "challenge":"<hex nonce>","data":"<base64 sealed blob>"}

    响应（stdout，单行 JSON + \n）
      {"v":1,"ok":true,"op":"<同请求>","identity":"<hex>",
       "payload":"<base64>","error":""}

约定：

* helper 由用户在 macOS 上自行编译/签名并显式给出命令（``--helper``）；
  ApeLock 只要协议握手成功就认为它可用，**不核验签名**（由 macOS Gatekeeper
  与用户自身负责）；
* ``generate`` 在 helper 内生成密钥并只回密封块，明文不经过 ApeLock 进程；
  ``unseal`` 会把明文送回 ApeLock 进程用于本地解密，因此 root 仍可在同机
  读取——这不是「密钥永不出芯片」；
* 所有字段严格校验：版本、操作名回显、base64、响应上限（64 KiB），
  失败即抛 ``HelperError``，不把 helper 的 stderr 当数据。
"""

import base64
import binascii
import json
import subprocess

PROTOCOL = "APELOCK-SE-HELPER1"
VERSION = 1
OPS = ("probe", "generate", "unseal", "attest")
MAX_RESPONSE = 64 * 1024


class HelperError(Exception):
    """helper 协议不合规或调用失败。"""


def encode_request(op: str, context: str = "apelock", challenge: bytes = b"",
                   data: bytes = b"") -> bytes:
    if op not in OPS:
        raise HelperError("未知 helper 操作：%r（可选 %s）" % (op, "/".join(OPS)))
    if not isinstance(context, str) or not 1 <= len(context) <= 64 or "\n" in context:
        raise HelperError("context 必须是 1..64 字符且不含换行")
    request = {
        "v": VERSION, "proto": PROTOCOL, "op": op, "context": context,
        "challenge": bytes(challenge or b"").hex(),
        "data": base64.b64encode(bytes(data or b"")).decode("ascii"),
    }
    return (json.dumps(request, sort_keys=True, separators=(",", ":")) + "\n").encode()


def decode_response(raw: bytes, expect_op: str = "") -> dict:
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    if not raw or len(raw) > MAX_RESPONSE:
        raise HelperError("helper 响应为空或超过 %d 字节" % MAX_RESPONSE)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise HelperError("helper 响应不是合法 JSON：%s" % exc)
    if not isinstance(data, dict) or data.get("v") != VERSION:
        raise HelperError("helper 协议版本不匹配（需要 v=%d）" % VERSION)
    if data.get("proto", PROTOCOL) != PROTOCOL:
        raise HelperError("helper 协议标识不匹配")
    op = data.get("op")
    if op not in OPS or (expect_op and op != expect_op):
        raise HelperError("helper 操作回显不符：%r（期望 %r）" % (op, expect_op))
    if not isinstance(data.get("ok"), bool):
        raise HelperError("helper 响应缺少 ok 布尔值")
    if not data["ok"]:
        raise HelperError("helper 拒绝操作：%s"
                          % str(data.get("error") or "无原因")[:160])
    for key in ("payload", "data"):
        val = data.get(key)
        if val in (None, ""):
            continue
        try:
            base64.b64decode(val, validate=True)
        except (binascii.Error, TypeError, ValueError):
            raise HelperError("helper 的 %s 不是合法 base64" % key)
    return data


def decode_payload(data: dict, key: str = "payload") -> bytes:
    val = data.get(key) or ""
    try:
        return base64.b64decode(val, validate=True) if val else b""
    except (binascii.Error, TypeError, ValueError):
        raise HelperError("helper 的 %s 不是合法 base64" % key)


def _default_runner(argv: list, request: bytes):
    """执行外部 helper；密钥只经 stdin，不出现在 argv。"""
    try:
        proc = subprocess.run(
            argv, input=request, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=20, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise HelperError("启动 helper 失败：%s" % exc)
    if proc.returncode != 0:
        raise HelperError("helper 退出码 %d：%s"
                          % (proc.returncode,
                             proc.stderr.decode("utf-8", "replace")[:160]))
    return proc.stdout


def call_helper(argv, op: str, context: str = "apelock",
                challenge: bytes = b"", data: bytes = b"",
                runner=None) -> dict:
    """向外部 helper 发一次请求；``argv`` 为可调用命令的参数列表。"""
    if not argv:
        raise HelperError("必须先配置 --helper（用户自带签名 helper）")
    request = encode_request(op, context, challenge, data)
    raw = (runner or _default_runner)(list(argv), request)
    return decode_response(raw, expect_op=op)


def describe_boundary() -> str:
    """CLI 输出的固定边界说明（防止「内置 SE」误读）。"""
    return ("边界：ApeLock 不内置 Secure Enclave；helper 由用户自带并自行签名。"
            "unseal 会把明文送回本进程，root/管理员在本机仍可读取；"
            "不提供 CC/EAL 认证结论。")
