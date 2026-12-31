# -*- coding: utf-8 -*-
"""``apelock project`` 子命令 handler（S2.3）。

参数解析在 ``cli_pkg/parser_v2.py``；业务逻辑在 ``apelock.project_service``
与 ``apelock.config_v2``，本模块只做 CLI 输出与退出码。
"""
import json
import os
import sys

from apelock import config_v2
from apelock.project_service import ProjectService


def _parse_sets(items):
    out = {}
    for item in items or []:
        if "=" not in item:
            raise ValueError("--set 需为 KEY=VALUE 形式: %r" % item)
        k, _, v = item.partition("=")
        k = k.strip()
        if not k:
            raise ValueError("--set 缺少键名: %r" % item)
        out[k] = v.strip()
    return out


def cmd_project_init(args):
    path = getattr(args, "path", "") or "."
    svc = ProjectService(path)
    try:
        res = svc.init(path=path, force=bool(getattr(args, "force", False)))
    except (OSError, ValueError) as e:
        print("错误: %s" % e, file=sys.stderr)
        return 1
    if not res.get("ok"):
        print("错误: %s" % res.get("error"), file=sys.stderr)
        return 1
    print("已生成 %s（schema v2 模板）" % res["path"])
    if getattr(args, "wizard", False):
        from apelock.cli_pkg._small_cmds import cmd_quickstart
        return cmd_quickstart(args)
    return 0


def cmd_project_scan(args):
    path = getattr(args, "path", "") or "."
    svc = ProjectService(path)
    res = svc.scan(path=path, write=bool(getattr(args, "write", False)))
    if not res.get("ok"):
        print("错误: %s" % res.get("error"), file=sys.stderr)
        return 2
    if getattr(args, "json", False):
        doc = {}
        for k in ("ok", "root", "path", "kind", "project_type", "language",
                  "entry", "entry_rel", "name", "scan", "report", "plan",
                  "risks", "suggestions"):
            doc[k] = res.get(k)
        if "write" in res:
            doc["write"] = res["write"]
        print(json.dumps(doc, ensure_ascii=False, indent=2))
        return 0
    print(res.get("report", ""))
    print()
    print("项目类型: %s | 语言: %s" % (res["project_type"], res["language"]))
    print("入口: %s" % (res["entry"] or "（未识别）"))
    print("名称: %s" % res["name"])
    if res.get("risks"):
        print("风险:")
        for r in res["risks"]:
            print("  [%s] %s: %s" % (r["severity"], r["code"], r["msg"]))
    if "write" in res:
        w = res["write"]
        if w.get("written"):
            extra = "；原文件备份: %s" % w["backup"] if w.get("backup") else ""
            print("已写入建议配置: %s（变更: %s%s）"
                  % (w["path"], ", ".join(w.get("changed") or []), extra))
        else:
            print("配置未变更（无空字段需要填写）: %s" % w.get("path", ""))
    return 0


def _config_summary(cfg, meta):
    p = cfg.get("project") or {}
    b = cfg.get("build") or {}
    prot = cfg.get("protection") or {}
    lines = [
        "项目配置: %s" % (meta.get("path") or "（无）"),
        "全局配置: %s" % (meta.get("global") or "（无）"),
    ]
    if meta.get("profile"):
        lines.append("配置档  : %s" % meta["profile"])
    if meta.get("legacy"):
        lines.append("提示: 检测到旧版配置，已按 legacy 适配；"
                     "建议运行 apelock project migrate")
    for n in meta.get("notes") or []:
        lines.append("提示: %s" % n)
    lines.append("project.name = %s" % p.get("name", ""))
    lines.append("project.entry = %s" % p.get("entry", ""))
    lines.append("project.language = %s" % p.get("language", ""))
    lines.append("protection.level = %s" % prot.get("level", ""))
    lines.append("build.target = %s" % b.get("target", ""))
    lines.append("build.output = %s" % b.get("output", ""))
    return "\n".join(lines)


def cmd_project_config(args):
    try:
        cli = _parse_sets(getattr(args, "set", None))
    except ValueError as e:
        print("错误: %s" % e, file=sys.stderr)
        return 2
    cfg_path = getattr(args, "config", "") or ""
    profile = getattr(args, "config_profile", "") or ""
    try:
        entries, meta = config_v2.explain_config(
            path=cfg_path, start=os.getcwd(), cli=cli,
            profile_name=profile)
        cfg = config_v2.load_config(
            path=cfg_path, start=os.getcwd(), cli=cli,
            profile_name=profile)
    except config_v2.ConfigError as e:
        print("错误: %s" % e, file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        doc = {
            "ok": True,
            "config": {k: v for k, v in cfg.items()
                       if not k.startswith("_")},
            "meta": cfg.get("_meta", meta),
            "explain": entries,
        }
        print(json.dumps(doc, ensure_ascii=False, indent=2))
        return 0
    if getattr(args, "explain", False):
        head = _config_summary(cfg, cfg.get("_meta", meta))
        print(head)
        print()
        print(config_v2.format_explain(entries))
        return 0
    print(_config_summary(cfg, cfg.get("_meta", meta)))
    return 0


def cmd_project_migrate(args):
    path = getattr(args, "path", "") or "."
    res = config_v2.migrate_config(
        start=path, accept_hooks=bool(getattr(args, "accept_hooks", False)),
        dry_run=bool(getattr(args, "dry_run", False)))
    if not res.get("ok"):
        print("错误: %s" % res.get("error"), file=sys.stderr)
        return 1
    if res.get("dry_run"):
        sys.stdout.write(res.get("text", ""))
        return 0
    print("已生成 %s（schema v2）" % res["path"])
    if res.get("backup"):
        print("原配置已备份: %s" % res["backup"])
    for s in res.get("sources") or []:
        if s != res["path"]:
            print("已读取旧配置: %s（原文件保留，未删除）" % s)
    for n in res.get("notes") or []:
        print("提示: %s" % n)
    return 0
