# -*- coding: utf-8 -*-
"""TPM 2.0 远程证明（quote）与 PCR 策略校验
============================================
``hwroot.py`` 只证明「密钥在这台机器的 TPM 里」；本模块进一步回答
「这台机器启动到了什么状态」。流程对齐 tpm2-tools CLI：

    attest()       生成 AK quote（消息 + 签名 + PCR 值 + AK 公钥）
    verify_quote() 用 ``tpm2_checkquote`` 验签与 PCR 期望值

期望值承载在许可证 ``features`` 的保留键里（见 ``license_policy.py``）：

    pcr=0:<hex>|1:<hex>      启动状态期望摘要
    akhash=<hex>             AK 公钥 sha256，防攻击者自带 AK 重放

**诚实边界**：quote 只覆盖被度量的 PCR，不覆盖运行期任意代码；攻击者若
拿到构建端签发密钥或能操纵 PCR 度量链，仍可伪造「合规」状态。本模块不做
隐私 CA、不做 EK 证书链信任判定，也不声称 CC/EAL 认证。失败一律抛出异常，
不提供「证明不可用就放行」的开关。
"""

import base64
import hashlib
import hmac
import json
import os
import re
import tempfile

from apelock import hwroot

QUOTE_FORMAT = "APELOCK-QUOTE1"
_PCR_RE = re.compile(r"^(?:pcr-)?(\d+)\s*[:=]\s*(?:0x)?([0-9a-fA-F]{64})$", re.I)
_CONTEXT_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


def parse_pcr_spec(text: str) -> dict:
    """``0:<hex>|1:<hex>`` → ``{0: "<lowerhex>", ...}``（严格校验）。"""
    out = {}
    for chunk in (text or "").split("|"):
        chunk = chunk.strip()
        if not chunk:
            continue
        if ":" not in chunk:
            raise hwroot.HwRootError("PCR 期望值格式错误：%r（应 index:hex）" % chunk)
        idx, val = chunk.split(":", 1)
        try:
            number = int(idx.strip())
        except ValueError:
            raise hwroot.HwRootError("PCR 序号不是整数：%r" % idx)
        digest = val.strip().lower()
        if not 0 <= number <= 23:
            raise hwroot.HwRootError("PCR 序号超出 0..23：%d" % number)
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise hwroot.HwRootError("PCR %d 期望值必须是 64 位 hex" % number)
        if number in out:
            raise hwroot.HwRootError("PCR %d 期望值重复" % number)
        out[number] = digest
    return out


def format_pcr_spec(values: dict) -> str:
    """``{0: hex, ...}`` → 稳定排序的 features 串值。"""
    return "|".join("%d:%s" % (k, values[k].lower())
                    for k in sorted(values or {}))


def parse_checkquote(text: str) -> dict:
    """``tpm2_checkquote`` 输出 → ``{index: digest}``。

    同时接受 ``PCR-0: 0x…`` 行与 ``{"pcrs": {"0": "…"}}`` JSON，
    便于不同 tpm2-tools 版本与 swtpm 模拟器对接。
    """
    out = {}
    for line in (text or "").splitlines():
        m = _PCR_RE.match(line.strip())
        if m:
            out[int(m.group(1))] = m.group(2).lower()
    if out:
        return out
    try:
        data = json.loads(text or "")
    except (ValueError, TypeError):
        return {}
    pcrs = data.get("pcrs", data) if isinstance(data, dict) else {}
    if not isinstance(pcrs, dict):
        return {}
    for key, val in pcrs.items():
        try:
            idx = int(key)
        except (TypeError, ValueError):
            continue
        digest = val if isinstance(val, str) else (
            val.get("digest", "") if isinstance(val, dict) else "")
        digest = digest.lower()
        if digest.startswith("0x"):      # str.removeprefix 是 3.9+，3.6–3.8 手写
            digest = digest[2:]
        if 0 <= idx <= 23 and re.fullmatch(r"[0-9a-f]{64}", digest):
            out[idx] = digest
    return out


def _validate_quote_inputs(pcrs, nonce, context):
    if isinstance(pcrs, (str, bytes)) or not pcrs:
        raise hwroot.HwRootError("PCR 列表不能为空")
    try:
        nums = [int(x) for x in pcrs]
    except (TypeError, ValueError):
        raise hwroot.HwRootError("PCR 列表只能是 0..23 的整数")
    if not nums or any(not 0 <= n <= 23 for n in nums) or len(set(nums)) != len(nums):
        raise hwroot.HwRootError("PCR 列表必须是 0..23 内不重复的整数")
    if not isinstance(nonce, (bytes, bytearray)) or not 8 <= len(nonce) <= 128:
        raise hwroot.HwRootError("nonce 必须是 8..128 字节的随机数（拒绝固定值重放）")
    if not isinstance(context, str) or not _CONTEXT_RE.match(context):
        raise hwroot.HwRootError("context 只允许字母数字与 _ . : -，长度 1..64")
    return nums


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(value, name: str) -> bytes:
    if not isinstance(value, str) or not value:
        raise hwroot.HwRootError("quote 缺少 %s" % name)
    try:
        return base64.b64decode(value, validate=True)
    except Exception:
        raise hwroot.HwRootError("quote 的 %s 不是合法 base64" % name)


def attest(pcrs=(0, 1, 2, 3, 4, 5, 6, 7), nonce: bytes = b"",
           context: str = "apelock", runner=None,
           provider: str = "tpm2") -> dict:
    """生成 AK quote；nonce 由调用方提供（续期场景应来自授权中心）。"""
    if provider != "tpm2":
        raise hwroot.HwRootError("远程证明目前仅支持 tpm2（不静默改用其它 backend）")
    nums = _validate_quote_inputs(pcrs, nonce, context)
    run = hwroot._runner(runner)
    tmp = tempfile.mkdtemp(prefix="apelock-quote-")
    try:
        primary = os.path.join(tmp, "primary.ctx")
        pub = os.path.join(tmp, "ak.pub")
        priv = os.path.join(tmp, "ak.priv")
        ak = os.path.join(tmp, "ak.ctx")
        msg = os.path.join(tmp, "msg.bin")
        sig = os.path.join(tmp, "sig.bin")
        pcr = os.path.join(tmp, "pcr.bin")
        pcr_list = "sha256:" + ",".join(str(n) for n in nums)
        for argv in (
            ["tpm2_createprimary", "-C", "o", "-c", primary],
            ["tpm2_create", "-C", primary, "-u", pub, "-r", priv,
             "-p", context],
            ["tpm2_load", "-C", primary, "-u", pub, "-r", priv, "-c", ak],
            ["tpm2_quote", "-c", ak, "-l", pcr_list,
             "-q", bytes(nonce).hex(), "-m", msg, "-s", sig,
             "-p", pcr, "-P", context],
        ):
            rc, out = run(argv)
            if rc != 0:
                raise hwroot.HwRootError("TPM 证明失败（%s）：%s"
                                         % (argv[0], out.strip()[:200]))
        try:
            blobs = {}
            for key, path in (("message", msg), ("signature", sig),
                              ("pcr_values", pcr), ("ak_pub", pub)):
                with open(path, "rb") as f:
                    blobs[key] = _b64(f.read())
        except OSError as exc:
            raise hwroot.HwRootError("读取 TPM quote 输出失败：%s" % exc)
        result = {"format": QUOTE_FORMAT, "provider": "tpm2",
                  "pcrs": nums, "nonce": bytes(nonce).hex(),
                  "context": context}
        result.update(blobs)
        result["akhash"] = hashlib.sha256(
            base64.b64decode(result["ak_pub"])).hexdigest()
        return result
    finally:
        hwroot._rmtree(tmp)


def verify_quote(quote: dict, expected_pcrs: dict, akhash: str = "",
                 nonce: bytes = b"", runner=None) -> dict:
    """验 quote 签名、nonce、AK 指纹与 PCR 期望；任一不符即拒绝。"""
    if not isinstance(quote, dict) or quote.get("format") != QUOTE_FORMAT:
        raise hwroot.HwRootError("不是 %s 证明块" % QUOTE_FORMAT)
    if quote.get("provider") != "tpm2":
        raise hwroot.HwRootError("证明块 backend 不支持：%r"
                                 % quote.get("provider"))
    expected_pcrs = parse_pcr_spec(
        expected_pcrs if isinstance(expected_pcrs, str)
        else format_pcr_spec(expected_pcrs or {}))
    if not expected_pcrs:
        raise hwroot.HwRootError("许可证没有 PCR 期望值，拒绝无策略的证明")
    pcrs = quote.get("pcrs") or []
    if sorted(int(x) for x in pcrs) != sorted(expected_pcrs):
        raise hwroot.HwRootError("quote 覆盖的 PCR 与许可证策略不一致")
    if not nonce or quote.get("nonce", "").lower() != bytes(nonce).hex():
        raise hwroot.HwRootError("quote nonce 不匹配（拒绝重放）")
    ak_pub = _unb64(quote.get("ak_pub"), "ak_pub")
    if not akhash or not hmac.compare_digest(
            hashlib.sha256(ak_pub).hexdigest(), str(akhash).strip().lower()):
        raise hwroot.HwRootError("AK 公钥指纹不匹配（拒绝自带 AK 重放）")
    _unb64(quote.get("message"), "message")
    _unb64(quote.get("signature"), "signature")
    pcr_blob = _unb64(quote.get("pcr_values"), "pcr_values")

    tmp = tempfile.mkdtemp(prefix="apelock-quote-verify-")
    try:
        paths = {}
        for key in ("message", "signature", "pcr_values", "ak_pub"):
            path = os.path.join(tmp, key + ".bin")
            raw = ak_pub if key == "ak_pub" else (
                pcr_blob if key == "pcr_values" else _unb64(quote[key], key))
            with open(path, "wb") as f:
                f.write(raw)
            paths[key] = path
        rc, out = hwroot._runner(runner)(
            ["tpm2_checkquote", "-u", paths["ak_pub"],
             "-m", paths["message"], "-s", paths["signature"],
             "-p", paths["pcr_values"], "-q", bytes(nonce).hex()])
        if rc != 0:
            raise hwroot.HwRootError("tpm2_checkquote 验签失败：%s"
                                     % out.strip()[:200])
        actual = parse_checkquote(out)
        missing = sorted(set(expected_pcrs) - set(actual))
        if missing:
            raise hwroot.HwRootError("checkquote 未返回 PCR %s" % missing)
        mismatch = [n for n in sorted(expected_pcrs)
                    if not hmac.compare_digest(actual[n], expected_pcrs[n])]
        if mismatch:
            raise hwroot.HwRootError("PCR 不匹配：%s" % mismatch)
        return {"ok": True, "pcrs": actual, "akhash": akhash.lower()}
    finally:
        hwroot._rmtree(tmp)


def quote_to_json(quote: dict) -> str:
    return json.dumps(quote, ensure_ascii=False, sort_keys=True, indent=2)


def quote_from_json(text: str) -> dict:
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise hwroot.HwRootError("证明块不是合法 JSON：%s" % exc)
    if not isinstance(data, dict):
        raise hwroot.HwRootError("证明块必须是 JSON 对象")
    return data
