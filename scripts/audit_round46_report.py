#!/usr/bin/env python3
"""第 46 轮安全复审缺口审计报告（基于 HEAD=175491e）.

历史归档脚本：原先放在 `apelock/packaging/audit_round46.py`，会随 wheel
发布，且含硬编码的 `H:\\work\\apelock\\apelock` 路径与
`from packaging import ...`（会命中第三方 packaging 包）。v1.11.61 移入
scripts/ 并去掉无用导入——本文件只输出报告文本，不 import 任何包内模块。

关键：
- 每条缺口均给出 file:line 证据，不伪造第三方审计/认证。
- 等级：Critical > High > Medium > Low > Info
- 行号为当时 HEAD 的快照，当前代码行号可能已漂移，仅作线索。

用法：python scripts/audit_round46_report.py
"""

import re
from collections import Counter

REPORT = []


def note(level, msg, *files_lines):
    """记录缺口：level ∈ {Critical, High, Medium, Low, Info}."""
    entry = f"[{level}] {msg}"
    for fl in files_lines:
        entry += f"  {fl}"
    REPORT.append(entry)


defsv = lambda ln: f"server.py:{ln}" if "server" in str(ln) else (f"commercial.py:{ln}" if "commercial" in str(ln) else f"{ln}")  # noqa: E731

# ── N52：_api_register / _api_activate：CUSTOMERS.load→save 非原子 ──
# Evidence: server.py:3456-3459 与 3478-3505
#   - _api_register: token 写入 cs[username] 在 CUSTOMERS.save(cs) 之后，
#     但并发下 CUSTOMERS.load() 可能读到旧值，覆盖 token。
#   - _api_activate: 同理，cs = _comm.CUSTOMERS.load() 后遍历写 token，
#     若同时有另一请求 save，则 token 丢失。
#   - _JsonStore.load: any Exception → return {}，瞬时读失败时 cs[username]
#     KeyError → 500，「用户名已存在但未激活」。
note(
    "Medium",
    "N52: _api_register / _api_activate 的 CUSTOMERS.load→save 非原子，并发时 "
    "activation_token 易丢失；_JsonStore.load 异常返回 {} 导致 KeyError 500。",
    "server.py:3456-3459",  # _api_register: cs = _comm.CUSTOMERS.load(); cs[username]["activation_token"] = token; _comm.CUSTOMERS.save(cs)
    "server.py:3478-3505",  # _api_activate: cs = _comm.CUSTOMERS.load(); for k,v in cs.items(); target=k; cs[target]["activation_token"]=""; _comm.CUSTOMERS.save(cs)
    "commercial.py:77-95",   # _Store.update 已有原子读-改-写锁
)

# ── N53：_write_private / complete：os.replace 无重试、失败不清理 tmp ──
# Evidence: uploads.py:85-94 _write_private: tmp=path+".tmp"; os.replace(tmp,path) 无重试
#           uploads.py:400 complete(): os.replace(tmp,payload) 同样无重试且失败遗留 payload.tmp
note(
    "Medium",
    "N53: _write_private (uploads.py:85-94) 固定 path+.tmp、os.replace 无重试、 "
    "失败不清理 tmp；complete() (uploads.py:400) 同样问题，遗留 .tmp 文件。",
    "uploads.py:85-94",
    "uploads.py:400",
    "fsutil.py:1-156",       # secure_write_json 已有 retry+clean 模式可参考
)

# ── N54：/api/upload 分支跳过 _RATE_LIMITS，导致 upload 无限流 ──
# Evidence: server.py:5484 upload 分支在 _RATE_LIMITS 检查（5601）之前直接 return
#           _RATE_LIMITS "/api/upload":60 "/api/upload/init":60 成为死配置
#           PUT /api/upload/{uid}/{idx} 与 DELETE /api/upload/{uid} 完全无限流
note(
    "Medium",
    "N54: /api/upload 分支 (server.py:5484) 在 _RATE_LIMITS 检查之前直接 return，"
    "导致 /api/upload:60 /api/upload/init:60 成为死配置；上传相关端点PUT/DELETE 完全无限流。",
    "server.py:5484",       # if path.startswith("/api/upload"):
    "server.py:5601-5608",  # _RATE_LIMITS.get(path) 检查在读取正文之后
    "server.py:5695-5759",  # _do_PUT_inner / delete handling upload paths
)

# ── N56：_api_updates_check：LEGAL and _RELEASES.load() 或 {} 逻辑缺陷 ──
# Evidence: server.py:4066: rels = _comm.LEGAL and _RELEASES.load() or {}
#           当 LEGAL 为真且 _RELEASES 为 None 时，_RELEASES.load() 未调用，
#           表达式返回 {}（dict）实际上是安全的，但若 _RELEASES 对象
#           缺失 .load() 方法会 AttributeError（取决于 _RELEASES 类型）。
#           更稳妥写法：_RELEASES.load() if _RELEASES else {}
note(
    "Low",
    "N56: server.py:4066 _api_updates_check 的 LEGAL and _RELEASES.load() or {} "
    "逻辑：当 _RELEASES 为 falsy 时调用 .load() 会 AttributeError。建议改为 "
    "_RELEASES.load() if _RELEASES else {}。",
    "server.py:4066",
    "server.py:5179",       # 同模式：rels = _RELEASES.load()（已在 _mark_download 修正）
)

# ── N57：webui.py:807 CSRF 非常量时间比较且 fail-open ──
# Evidence: webui.py:807: if method == "POST" and params.get("csrf") != sess.get("csrf"):
#           非常量时间比较（Python str != 运算），且两边同为 None 时 fail-open
note(
    "Low",
    "N57: webui.py:807 CSRF 校验使用 params.get('csrf') != sess.get('csrf')，"
    "非常量时间比较，且两边同为 None 时 fail-open（旧/损坏会话缺 csrf）。",
    "webui.py:807",
    "accounts.py:20-21",   # SessionStore 已有 csrf 字段设计
)

# ── N58：notifier/payment/update_config 与 _api_branding / _start_backup_job 非原子 ──
# Evidence: notifier.py:164-175  load→改→save 非原子（admin-only）
#           payment.py:65-77   同模式
#           server.py:3713-3715 _api_branding 普通 open("w") 非原子写
#           server.py:6191-6194 _start_backup_job 固定 .tmp + 无重试 os.replace
note(
    "Low",
    "N58: notifier.update_config (notifier.py:164-175)、payment.update_config "
    "(payment.py:65-77) 为 load→改→save 非原子（admin-only）；"
    "_api_branding (server.py:3713-3715) 普通 open('w') 非原子写；"
    "_start_backup_job (server.py:6191-6194) 固定 .tmp + 无重试 os.replace。",
    "notifier.py:164-175",
    "payment.py:65-77",
    "server.py:3713-3715",
    "server.py:6191-6194",
)

# ── N55（信息级）：_apebox_append_sig 整体 f.read() 读取大产物 ──
# Evidence: server.py:3817-3844: 一次性 f.read() 整个产物计算签名，大产物（上限 2GiB）
#           可能占用大量内存；仅 operator 可触发。
note(
    "Info",
    "N55: _apebox_append_sig (server.py:3817-3844) 一次性 f.read() 整个产物计算签名，"
    "大产物（上限 2GiB）可能占用大量内存；仅 operator 可触发。评估用 mmap/流式哈希，"
    "但不建议本轮改。",
    "server.py:3817-3844",
)

EVIDENCE_RE = re.compile(
    r"server\.py:\d+|commercial\.py:\d+|uploads\.py:\d+|fsutil\.py:\d+|"
    r"webui\.py:\d+|accounts\.py:\d+|payment\.py:\d+|notifier\.py:\d+")


def main():
    print(f"=== 第 46 轮安全复审缺口报告 (共 {len(REPORT)} 条) ===")
    print()
    for r in REPORT:
        print(r)
    print()
    print("等级统计:")
    levels = [r.split("]")[0][1:] for r in REPORT]
    for level, cnt in Counter(levels).items():
        print(f"  {level}: {cnt}")
    print()
    print("证据文件行号:")
    for r in REPORT:
        for f in EVIDENCE_RE.findall(r):
            print(f"  {f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
