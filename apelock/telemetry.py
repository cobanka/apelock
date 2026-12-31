# -*- coding: utf-8 -*-
"""APM 运营闭环（授权侧埋点与聚合）
==================================
把「签发 → 激活 → 使用 → 续期/吊销」串成可观测的闭环：

    运行端  apelock.telemetry.record("start", ...)    → 本地 spool
    上报    apelock license usage flush                → POST /api/usage
    中心    state/usage.jsonl                         （追加落盘）
    报表    apelock license usage apm                  → 签发/活跃/功能采用/流失

**隐私边界（硬约束，写死在代码里）**：只允许 8 个字段进入埋点——许可证
ID、产品、事件名、功能名、版本、机器标识（**加盐哈希后 16 位**）、日期、
计数。任何调用方传入的其它键都会被 ``sanitize`` 丢弃；不采集代码、路径、
环境变量、IP、主机名、用户名。盐由部署方持有，中心侧无法反推原始指纹。

诚实边界：埋点是**尽力而为**的异步上报，断网时留在本地 spool 等下次
flush，不做强一致；它服务的是运营决策，不参与授权判定（授权只看签名
许可证本身）。
"""

import datetime
import hashlib
import json
import os
import urllib.error
import urllib.request

from .compat import strptime_date
# 允许进入埋点的字段（白名单，其余一律丢弃）
ALLOWED_FIELDS = ("license_id", "product", "event", "feature", "version",
                  "machine", "day", "count")

EVENT_NAMES = ("start", "heartbeat", "feature", "error", "activate",
               "renew", "revoke")

SPOOL_PREFIX = "usage-"
SPOOL_SUFFIX = ".jsonl"
MAX_FILE_BYTES = 4 * 1024 * 1024
DEFAULT_KEEP_DAYS = 90


class TelemetryError(Exception):
    """埋点参数/IO 错误。"""


def spool_home(explicit: str = "") -> str:
    """spool 目录：显式指定 > APELOCK_USAGE_DIR > ~/.apelock/usage。"""
    if explicit:
        return os.path.abspath(explicit)
    env = os.environ.get("APELOCK_USAGE_DIR", "")
    if env:
        return os.path.abspath(env)
    home = os.environ.get("APELOCK_HOME") or os.path.expanduser("~/.apelock")
    return os.path.join(home, "usage")


def hash_machine(machine_fp: str, salt: str) -> str:
    """机器指纹 → 不可逆短标识。无盐时返回空（宁可不采集）。"""
    if not machine_fp or not salt:
        return ""
    raw = ("apelock.telemetry|%s|%s" % (salt, machine_fp)).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def sanitize(event: dict) -> dict:
    """按白名单裁剪字段；值统一转成短字符串/整数。"""
    out = {}
    for key in ALLOWED_FIELDS:
        if key not in (event or {}):
            continue
        val = event[key]
        if key == "count":
            try:
                out[key] = int(val)
            except (TypeError, ValueError):
                out[key] = 1
            continue
        if val is None:
            continue
        text = str(val).replace("\r", " ").replace("\n", " ").strip()
        out[key] = text[:128]
    return out


def spool_path(spool_dir: str = "", day: str = "") -> str:
    day = day or datetime.date.today().isoformat()
    return os.path.join(spool_home(spool_dir), SPOOL_PREFIX + day + SPOOL_SUFFIX)


def record(event: str, *, license_id: str = "", product: str = "",
           feature: str = "", version: str = "", machine_fp: str = "",
           salt: str = "", spool_dir: str = "", count: int = 1,
           day: str = "") -> dict:
    """记录一条事件到本地 spool，返回实际写入的记录（已裁剪）。"""
    if not event:
        raise TelemetryError("埋点事件名不能为空")
    row = sanitize({
        "license_id": license_id,
        "product": product,
        "event": event,
        "feature": feature,
        "version": version,
        "machine": hash_machine(machine_fp, salt),
        "day": day or datetime.date.today().isoformat(),
        "count": count,
    })
    path = spool_path(spool_dir, row.get("day", ""))
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    try:
        if os.path.getsize(path) > MAX_FILE_BYTES:
            os.replace(path, path + ".1")
    except OSError:
        pass
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    return row


def read_jsonl(path: str) -> list:
    """读 JSONL，坏行跳过（埋点文件可能被截断）。"""
    rows = []
    if not path or not os.path.isfile(path):
        return rows
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if isinstance(obj, dict):
                rows.append(obj)
    return rows


def iter_events(spool_dir: str = "") -> list:
    """收集 spool 里全部事件（按文件名排序 = 按日期）。"""
    home = spool_home(spool_dir)
    if not os.path.isdir(home):
        return []
    events = []
    for name in sorted(os.listdir(home)):
        if not (name.startswith(SPOOL_PREFIX)
                and name.endswith(SPOOL_SUFFIX)):
            continue
        events.extend(read_jsonl(os.path.join(home, name)))
    return events


def spool_files(spool_dir: str = "") -> list:
    home = spool_home(spool_dir)
    if not os.path.isdir(home):
        return []
    return [os.path.join(home, n) for n in sorted(os.listdir(home))
            if n.startswith(SPOOL_PREFIX) and n.endswith(SPOOL_SUFFIX)]


def _ssl_context(tls_ca: str = "", insecure: bool = False):
    """自签授权中心的内网 TLS 选项（默认走系统 CA）。"""
    import ssl
    if insecure:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    if tls_ca:
        return ssl.create_default_context(cafile=tls_ca)
    return None


def flush(server_url: str, token: str = "", spool_dir: str = "",
          timeout: int = 15, batch: int = 500, tls_ca: str = "",
          insecure: bool = False) -> dict:
    """把本地 spool 上报到授权中心；成功才删除已发送文件。

    返回 ``{ok, sent, files, error}``。失败时本地数据保留，下次再传。
    """
    if not server_url:
        raise TelemetryError("上报需要授权中心地址（--server）")
    files = spool_files(spool_dir)
    if not files:
        return {"ok": True, "sent": 0, "files": 0, "error": ""}
    events = []
    for path in files:
        events.extend(read_jsonl(path))
    if not events:
        return {"ok": True, "sent": 0, "files": 0, "error": ""}

    url = server_url.rstrip("/") + "/api/usage"
    ctx = _ssl_context(tls_ca, insecure)
    sent = 0
    for start in range(0, len(events), batch):
        chunk = events[start:start + batch]
        body = json.dumps({"events": chunk}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=body,
                                     headers={"Content-Type":
                                              "application/json"})
        if token:
            req.add_header("X-ApeLock-Token", token)
        kwargs = {"timeout": timeout}
        if ctx is not None:
            kwargs["context"] = ctx
        try:
            with urllib.request.urlopen(req, **kwargs) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, ValueError) as exc:
            return {"ok": False, "sent": sent, "files": 0,
                    "error": "上报失败（本地数据已保留）: %s" % exc}
        if not payload.get("ok"):
            return {"ok": False, "sent": sent, "files": 0,
                    "error": payload.get("error") or "服务端拒绝"}
        sent += len(chunk)

    # 全部批次成功后才清理 spool，避免半途失败丢数据
    for path in files:
        try:
            os.remove(path)
        except OSError:
            pass
    return {"ok": True, "sent": sent, "files": len(files), "error": ""}


def prune(spool_dir: str = "", keep_days: int = DEFAULT_KEEP_DAYS) -> list:
    """删除超过保留期的 spool 文件（只匹配 usage-YYYY-MM-DD.jsonl）。

    这是显式操作，**不会被 record/flush 自动调用**；返回被删文件列表。
    """
    home = spool_home(spool_dir)
    if not os.path.isdir(home):
        return []
    cutoff = datetime.date.today() - datetime.timedelta(days=max(1, keep_days))
    removed = []
    for path in spool_files(spool_dir):
        name = os.path.basename(path)
        stamp = name[len(SPOOL_PREFIX):-len(SPOOL_SUFFIX)]
        try:
            day = strptime_date(stamp)
        except ValueError:
            continue
        if day < cutoff:
            try:
                os.remove(path)
                removed.append(path)
            except OSError:
                continue
    return removed


def aggregate(events) -> dict:
    """事件列表 → 聚合统计。"""
    total = 0
    by_event = {}
    by_feature = {}
    by_license = {}
    by_day = {}
    machines = set()
    first = ""
    last = ""
    for ev in events or []:
        count = ev.get("count") or 1
        try:
            count = int(count)
        except (TypeError, ValueError):
            count = 1
        total += count
        name = ev.get("event") or "unknown"
        by_event[name] = by_event.get(name, 0) + count
        feat = ev.get("feature") or ""
        if feat:
            by_feature[feat] = by_feature.get(feat, 0) + count
        lid = ev.get("license_id") or ""
        if lid:
            by_license[lid] = by_license.get(lid, 0) + count
        day = ev.get("day") or ""
        if day:
            by_day[day] = by_day.get(day, 0) + count
            if not first or day < first:
                first = day
            if not last or day > last:
                last = day
        machine = ev.get("machine") or ""
        if machine:
            machines.add(machine)
    return {
        "total": total,
        "by_event": by_event,
        "by_feature": by_feature,
        "by_license": by_license,
        "by_day": by_day,
        "machines": len(machines),
        "licenses": len(by_license),
        "first_day": first,
        "last_day": last,
    }


def _read_revoked(path: str) -> set:
    out = set()
    if path and os.path.isfile(path):
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    out.add(line)
    return out


def apm_report(state_dir: str = "", spool_dir: str = "",
               revoke_file: str = "", usage_file: str = "",
               include_spool: bool = True) -> dict:
    """运营闭环报表：签发 / 续期 / 吊销 / 活跃 / 功能采用 / 日趋势。

    数据源可只给 ``state_dir``（中心侧），也可只给 ``spool_dir``（离线
    单机），或两者都给（合并）。中心侧统计时传 ``include_spool=False``，
    避免把服务端本机 spool 混进客户端数据。
    """
    issued_path = os.path.join(state_dir, "issued.jsonl") if state_dir else ""
    usage_path = (usage_file
                  or (os.path.join(state_dir, "usage.jsonl") if state_dir else ""))
    revoke_path = (revoke_file
                   or (os.path.join(state_dir, "revoke.txt") if state_dir else ""))

    rows = read_jsonl(issued_path)
    issued = [r for r in rows if r.get("action") == "issue"]
    renewals = [r for r in rows if r.get("action") == "renew"]
    revokes = [r for r in rows if r.get("action") == "revoke"]
    revoked_ids = _read_revoked(revoke_path)
    for r in revokes:
        rid = r.get("id") or r.get("license_id")
        if rid:
            revoked_ids.add(rid)

    issued_ids = []
    for r in issued:
        lid = r.get("license_id") or r.get("id") or ""
        if lid:
            issued_ids.append(lid)
    active_ids = [x for x in issued_ids if x not in revoked_ids]

    server_events = read_jsonl(usage_path)
    local_events = iter_events(spool_dir) if include_spool else []
    stats = aggregate(server_events + local_events)

    churn = 0
    if issued_ids:
        churn = round(100.0 * len(revoked_ids) / max(1, len(issued_ids)), 1)

    return {
        "generated": datetime.datetime.now().isoformat(timespec="seconds"),
        "issued": len(issued),
        "renewed": len(renewals),
        "revoked": len(revoked_ids),
        "active_licenses": len(active_ids),
        "churn_percent": churn,
        "usage": stats,
        "pending_spool": len(local_events),
        "audit_rows": len(rows),
        "sources": {
            "issued_jsonl": issued_path if os.path.isfile(issued_path) else "",
            "usage_jsonl": usage_path if os.path.isfile(usage_path) else "",
            "revoke_file": revoke_path if os.path.isfile(revoke_path) else "",
            "spool_dir": spool_home(spool_dir),
        },
    }


def render_report(report: dict) -> str:
    """把报表渲染成终端文本。"""
    usage = report.get("usage") or {}
    lines = [
        "ApeLock APM 运营闭环报表  %s" % report.get("generated", ""),
        "=" * 52,
        "签发总量   : %d" % report.get("issued", 0),
        "续期次数   : %d" % report.get("renewed", 0),
        "已吊销     : %d" % report.get("revoked", 0),
        "活跃许可证 : %d" % report.get("active_licenses", 0),
        "流失率     : %.1f%%" % report.get("churn_percent", 0.0),
        "-" * 52,
        "埋点总量   : %d（待上报 %d 条）"
        % (usage.get("total", 0), report.get("pending_spool", 0)),
        "活跃机器   : %d（去重）" % usage.get("machines", 0),
        "上报许可证 : %d" % usage.get("licenses", 0),
        "统计区间   : %s ~ %s"
        % (usage.get("first_day") or "-", usage.get("last_day") or "-"),
    ]
    by_event = usage.get("by_event") or {}
    if by_event:
        lines.append("事件分布   : " + ", ".join(
            "%s=%d" % (k, v) for k, v in sorted(by_event.items())))
    by_feature = usage.get("by_feature") or {}
    if by_feature:
        top = sorted(by_feature.items(), key=lambda kv: -kv[1])[:8]
        lines.append("功能采用   : " + ", ".join(
            "%s=%d" % (k, v) for k, v in top))
    by_day = usage.get("by_day") or {}
    if by_day:
        days = sorted(by_day)[-14:]
        peak = max(by_day[d] for d in days) or 1
        lines.append("日趋势     :")
        for day in days:
            bar = "#" * max(1, int(24 * by_day[day] / peak))
            lines.append("  %s %-24s %d" % (day, bar, by_day[day]))
    lines.append("=" * 52)
    return "\n".join(lines)
