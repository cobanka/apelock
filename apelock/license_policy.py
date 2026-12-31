# -*- coding: utf-8 -*-
"""许可证策略层（软许可语义）
============================
``license.py`` 负责「签什么、怎么验」，本模块负责「这张证授权了什么」——
把 v3 许可证里扁平的 ``features`` 串解释成结构化的许可策略：

    kind      许可种类：soft（软许可/文件绑定）| dongle（硬件锁绑定）
              | node（节点锁定，单机）| floating（浮动，需授权中心）
    seats     席位数 = 允许绑定的机器指纹个数上限
    grace     过期宽限天数（到期后仍可运行的窗口）
    interval  运行期复查间隔（秒；0=只在启动时校验）
    dongle    硬件锁 ID（kind=dongle 时必填）
    center    授权中心地址（kind=floating 时必填）
    pcr       TPM quote 的 PCR 期望值（``0:<hex>|1:<hex>``；v1.11.81）
    akhash    quote AK 公钥 sha256，防自带 AK 重放（v1.11.81）
    features  其余键值即功能授权（如 ``report=10``、``ai``、``ci=500``）

**为什么不改许可证格式**：v3 的 9 个固定字段参与 Ed25519 规范消息签名，
增删字段会让所有历史许可证验签失败，也会让 C 运行时 / Java / C# 三个
对偶实现同时失效。策略全部承载在 ``features`` 里，格式零变更，老证照旧
按「soft / 1 席位 / 无宽限」解释。

诚实边界：席位是**签发期与校验期的声明式约束**（绑定指纹个数 ≤ seats），
不是运行期分布式计数；真正的并发/浮动控制必须由授权中心承担，离线场景
无法强制。
"""

import re

# 许可种类；floating 需要中心在线，soft/dongle/node 可完全离线
LICENSE_KINDS = ("soft", "dongle", "node", "floating")

KIND_LABELS = {
    "soft": "软许可（文件绑定）",
    "dongle": "硬件锁绑定",
    "node": "节点锁定（单机）",
    "floating": "浮动许可（授权中心）",
}

# features 中承载策略语义的保留键；其余键一律视为功能授权
RESERVED_KEYS = ("kind", "seats", "grace", "interval", "dongle", "dvol",
                 "center", "pcr", "akhash")

DEFAULT_POLICY = {
    "kind": "soft",
    "seats": 1,
    "grace": 0,
    "interval": 0,
    "dongle": "",
    "center": "",
    "pcr": "",
    "akhash": "",
    "features": {},
}

_MAX_SEATS = 10000
_MAX_GRACE = 3650
_MAX_INTERVAL = 86400


# 值**必须**保持字符串的保留键：硬件锁 ID / 卷号 / 中心地址都是不透明标识，
# 一旦被整数化（"000…" → 0）就会丢前导零，进而让绑定校验被绕过。
STRING_KEYS = ("kind", "dongle", "dvol", "center", "pcr", "akhash")


def parse_entitlements(features: str) -> dict:
    """features 串 → {键: 值}；整数解析成功则存 int，否则保留原始字符串。

    与 ``license.parse_features`` 的区别：后者把非整数一律折成 None，会把
    ``dongle=ab12`` 这类**字符串值**丢掉。策略层需要原值，故单独实现。

    整数化只在不改变字面量时进行（``str(int(v)) == v``）：``"007"``、
    ``"0000…"`` 这类带前导零的值一律保留字符串，避免标识被截断。
    """
    out = {}
    for part in (features or "").split(","):
        part = part.strip()
        if not part:
            continue
        if "=" in part:
            key, _, val = part.partition("=")
            key = key.strip()
            val = val.strip()
            if not key:
                continue
            if key in STRING_KEYS:
                out[key] = val
                continue
            try:
                num = int(val)
            except ValueError:
                out[key] = val
            else:
                out[key] = num if str(num) == val else val
        else:
            out[part] = None
    return out


def _as_int(value, default: int) -> int:
    """宽松取整：字符串数字/整数都接受，其余回落默认值。"""
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return default
    return default


def binding_count(machine_fp: str) -> int:
    """machine_fp 里的指纹个数（逗号分隔多机绑定）。空 = 未绑定 = 0。"""
    return len([x for x in (machine_fp or "").split(",") if x.strip()])


def resolve_policy(fields: dict) -> dict:
    """从许可证字段解析出策略字典（永不抛异常，坏值回落默认）。"""
    fields = fields or {}
    ent = parse_entitlements(fields.get("features") or "")
    bound = binding_count(fields.get("machine_fp") or "")

    kind = ent.get("kind")
    if not isinstance(kind, str) or not kind.strip():
        # 未显式声明种类：带 dongle 键视为硬件锁，否则按软许可
        kind = "dongle" if ent.get("dongle") else "soft"
    kind = kind.strip().lower()

    seats = _as_int(ent.get("seats"), max(1, bound))
    if seats < 1:
        seats = 1

    policy = {
        "kind": kind,
        "seats": seats,
        "grace": max(0, _as_int(ent.get("grace"), 0)),
        "interval": max(0, _as_int(ent.get("interval"), 0)),
        "dongle": str(ent.get("dongle") or "").strip(),
        "volume": str(ent.get("dvol") or "").strip(),
        "center": str(ent.get("center") or "").strip(),
        "pcr": str(ent.get("pcr") or "").strip(),
        "akhash": str(ent.get("akhash") or "").strip().lower(),
        "features": {k: v for k, v in ent.items() if k not in RESERVED_KEYS},
    }
    policy["product"] = fields.get("product") or ""
    policy["license_id"] = fields.get("license_id") or ""
    policy["expiry"] = fields.get("expiry") or ""
    policy["not_before"] = fields.get("not_before") or ""
    policy["machine_fp"] = fields.get("machine_fp") or ""
    return policy


def validate_policy(policy: dict) -> list:
    """返回问题列表；空列表 = 策略自洽。"""
    errors = []
    kind = policy.get("kind")
    if kind not in LICENSE_KINDS:
        errors.append("未知许可种类 %r（应为 %s）"
                      % (kind, "/".join(LICENSE_KINDS)))
    seats = _as_int(policy.get("seats"), 0)
    if seats < 1 or seats > _MAX_SEATS:
        errors.append("席位数须在 1..%d 之间（当前 %s）" % (_MAX_SEATS, seats))
    grace = _as_int(policy.get("grace"), -1)
    if grace < 0 or grace > _MAX_GRACE:
        errors.append("宽限天数须在 0..%d 之间（当前 %s）" % (_MAX_GRACE, grace))
    interval = _as_int(policy.get("interval"), -1)
    if interval < 0 or interval > _MAX_INTERVAL:
        errors.append("复查间隔须在 0..%d 秒之间（当前 %s）"
                      % (_MAX_INTERVAL, interval))
    bound = binding_count(policy.get("machine_fp") or "")
    if bound > seats:
        errors.append("绑定 %d 个指纹超过席位上限 %d" % (bound, seats))
    if kind == "dongle" and not policy.get("dongle"):
        errors.append("硬件锁许可缺少 dongle ID（请先 apelock license dongle bind）")
    if kind == "node" and bound > 1:
        errors.append("节点锁定许可只允许绑定 1 个指纹（当前 %d）" % bound)
    if kind == "floating" and not policy.get("center"):
        errors.append("浮动许可缺少授权中心地址（features 中 center=<url>）")
    pcr = str(policy.get("pcr") or "").strip()
    akhash = str(policy.get("akhash") or "").strip().lower()
    if bool(pcr) != bool(akhash):
        errors.append("PCR 期望与 akhash 必须同时配置（拒绝半套远程证明策略）")
    if pcr or akhash:
        try:
            from apelock.hwroot_attest import parse_pcr_spec
            parse_pcr_spec(pcr)
        except Exception as exc:
            errors.append("PCR 策略格式错误：%s" % exc)
        if akhash and not re.fullmatch(r"[0-9a-f]{64}", akhash):
            errors.append("akhash 必须是 64 位 hex")
    return errors


def check_binding(policy: dict, current_fp: str = "") -> str:
    """校验本机是否落在席位内。返回错误文本，None = 通过。"""
    bound = [x.strip() for x in (policy.get("machine_fp") or "").split(",")
             if x.strip()]
    if not bound:
        return None                      # 未绑定：由签发策略决定是否允许
    if not current_fp:
        return None                      # 调用方未提供本机指纹，跳过
    if current_fp not in bound:
        return "本机指纹不在许可证绑定列表内"
    if len(bound) > _as_int(policy.get("seats"), len(bound)):
        return "许可证绑定机器数超过席位上限"
    return None


def check_attestation(policy: dict, quote: dict, nonce: bytes = b"",
                      runner=None) -> str:
    """按许可证策略校验 TPM quote。返回错误文本，None = 通过。

    未配置 pcr/akhash 的许可证直接返回 None（向后兼容）；一旦配置了
    任一字段，就必须两项齐全，且验签失败时拒绝——不存在「验证失败仍放行」。
    """
    pcr = str((policy or {}).get("pcr") or "").strip()
    akhash = str((policy or {}).get("akhash") or "").strip().lower()
    if not pcr and not akhash:
        return None
    if not pcr or not akhash:
        return "PCR 策略不完整（pcr 与 akhash 必须同时配置）"
    try:
        from apelock.hwroot_attest import verify_quote
        verify_quote(quote, pcr, akhash=akhash, nonce=nonce, runner=runner)
    except Exception as exc:                      # noqa: BLE001 - fail-closed
        return "TPM 远程证明失败：%s" % exc
    return None


def entitled(policy: dict, name: str) -> bool:
    """是否被授予某功能位（含 ``name=上限`` 形式）。"""
    return name in (policy.get("features") or {})


def limit_of(policy: dict, name: str):
    """功能位上限；无上限或无该功能返回 None。"""
    return (policy.get("features") or {}).get(name)


def policy_features(policy: dict) -> str:
    """策略 → features 串（签发时用；保留键在前，功能位按字典序）。"""
    parts = []
    kind = policy.get("kind") or "soft"
    if kind != "soft":
        parts.append("kind=%s" % kind)
    seats = _as_int(policy.get("seats"), 1)
    if seats != 1:
        parts.append("seats=%d" % seats)
    for key in ("grace", "interval"):
        val = _as_int(policy.get(key), 0)
        if val:
            parts.append("%s=%d" % (key, val))
    if policy.get("dongle"):
        parts.append("dongle=%s" % policy["dongle"])
    if policy.get("volume"):
        parts.append("dvol=%s" % policy["volume"])
    if policy.get("center"):
        parts.append("center=%s" % policy["center"])
    if policy.get("pcr"):
        parts.append("pcr=%s" % policy["pcr"])
    if policy.get("akhash"):
        parts.append("akhash=%s" % str(policy["akhash"]).lower())
    feats = policy.get("features") or {}
    for key in sorted(feats):
        val = feats[key]
        parts.append(key if val is None else "%s=%s" % (key, val))
    return ",".join(parts)


def describe(policy: dict) -> str:
    """人类可读的策略摘要（CLI/报表用）。"""
    kind = policy.get("kind") or "soft"
    lines = [
        "许可种类  : %s（%s）" % (kind, KIND_LABELS.get(kind, "未知")),
        "产品      : %s" % (policy.get("product") or "-"),
        "许可证 ID : %s" % (policy.get("license_id") or "-"),
        "生效日期  : %s" % (policy.get("not_before") or "立即"),
        "到期日期  : %s" % (policy.get("expiry") or "永久"),
        "宽限      : %d 天" % _as_int(policy.get("grace"), 0),
        "复查间隔  : %s" % (
            "%d 秒" % _as_int(policy.get("interval"), 0)
            if _as_int(policy.get("interval"), 0) else "仅启动时"),
        "席位      : %d（已绑定 %d）"
        % (_as_int(policy.get("seats"), 1),
           binding_count(policy.get("machine_fp") or "")),
    ]
    if policy.get("dongle"):
        lines.append("硬件锁    : %s%s"
                     % (policy["dongle"],
                        "（卷 %s）" % policy["volume"]
                        if policy.get("volume") else ""))
    if policy.get("center"):
        lines.append("授权中心  : %s" % policy["center"])
    if policy.get("pcr"):
        lines.append("PCR 策略   : %s" % policy["pcr"])
        lines.append("AK 指纹   : %s" % policy.get("akhash", ""))
    feats = policy.get("features") or {}
    if feats:
        lines.append("功能授权  : %s" % ", ".join(
            "%s" % k if v is None else "%s(≤%s)" % (k, v)
            for k, v in sorted(feats.items())))
    else:
        lines.append("功能授权  : 无（仅基础运行）")
    return "\n".join(lines)


def summarize(fields: dict) -> dict:
    """许可证字段 → 可直接 JSON 化的摘要（含策略与自洽检查）。"""
    policy = resolve_policy(fields)
    out = dict(policy)
    out["errors"] = validate_policy(policy)
    out["kind_label"] = KIND_LABELS.get(policy.get("kind"), "未知")
    out["bound_machines"] = binding_count(policy.get("machine_fp") or "")
    return out
