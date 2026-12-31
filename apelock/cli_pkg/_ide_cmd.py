# -*- coding: utf-8 -*-
"""`apelock ide`：IDE 插件（VS Code / PyCharm）生成、构建与契约信息（P7 / M6）。

子命令：
  generate  由 Core Schema 生成 TS/JS/Java 客户端（--check 仅校验不写）
  build     构建 VSIX 与 PyCharm 插件包（工具链缺失记 skipped，不冒充通过）
  info      输出协议常量、命令表、方法白名单与工具链探测结果

插件只是 Service Host 的客户端：不内嵌引擎、不访问数据库，全部业务调用经
loopback HTTP JSON-RPC（权限/审批/审计由 Host 每次复核）。
"""
import json
import os
import sys

from apelock.ide import build as build_mod
from apelock.ide import catalog, codegen


def _out_json(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def cmd_ide_generate(args):
    check = bool(getattr(args, "check", False))
    root = getattr(args, "root", "") or None
    changed = codegen.sync_generated(root=root, check=check)
    if check:
        if changed:
            sys.stderr.write("IDE 生成物过期或缺失（请运行 `apelock ide generate`）:\n")
            for rel in changed:
                sys.stderr.write("  - %s\n" % rel)
            if getattr(args, "json", False):
                _out_json({"ok": False, "check": True, "outdated": changed})
            return 1
        if getattr(args, "json", False):
            _out_json({"ok": True, "check": True, "outdated": [],
                       "files": [rel for rel, _ in codegen.GENERATED_FILES]})
        else:
            print("IDE 生成物已是最新：%d 个文件"
                  % len(codegen.GENERATED_FILES))
        return 0
    if getattr(args, "json", False):
        _out_json({"ok": True, "written": changed})
    else:
        for rel in changed:
            print("已生成: %s" % rel)
    return 0


def cmd_ide_build(args):
    out_dir = os.path.abspath(getattr(args, "out", "") or "dist/ide")
    vscode_only = bool(getattr(args, "vscode_only", False))
    pycharm_only = bool(getattr(args, "pycharm_only", False))
    if vscode_only and pycharm_only:
        sys.stderr.write("错误: --vscode-only 与 --pycharm-only 不能同时使用\n")
        return 2
    try:
        result = build_mod.build_plugins(
            out_dir, build_vscode=not pycharm_only,
            build_pycharm=not vscode_only)
    except (build_mod.BuildError, OSError) as e:
        sys.stderr.write("错误: IDE 插件构建失败: %s\n" % e)
        return 1
    payload = {
        "ok": bool(result["artifacts"]),
        "out_dir": out_dir,
        "artifacts": result["artifacts"],
        "skipped": result["skipped"],
        "complete": not result["skipped"],
    }
    if getattr(args, "json", False):
        _out_json(payload)
    else:
        for path in result["artifacts"]:
            print("已构建: %s" % path)
        for item in result["skipped"]:
            sys.stderr.write(
                "跳过（工具链缺失，未验证）: %s — %s\n"
                % (item.get("component"), item.get("reason")))
    return 0 if payload["ok"] else 1


def contract_info():
    consts = catalog.protocol_constants()
    tools = build_mod.find_toolchains()
    return {
        "ok": not catalog.validate_contract(),
        "protocol": consts,
        "ide_channels": list(catalog.IDE_CHANNELS),
        "roles": list(catalog.ROLES),
        "commands": [
            {
                "id": spec["id"], "title": spec["title"],
                "method": spec["method"], "permission": spec["permission"],
                "risk": spec["risk"], "params": list(spec["params"]),
                "optional": list(spec["optional"]),
            }
            for spec in catalog.PLUGIN_COMMANDS
        ],
        "allowed_exact": list(catalog.ALLOWED_EXACT),
        "allowed_prefixes": list(catalog.ALLOWED_PREFIXES),
        "forbidden_exact": list(catalog.FORBIDDEN_EXACT),
        "contract_errors": catalog.validate_contract(),
        "generated_files": [rel for rel, _ in codegen.GENERATED_FILES],
        "toolchains": {
            "node": tools.get("node"),
            "javac": tools.get("javac"),
            "java": tools.get("java"),
            "pycharm_home": tools.get("pycharm_home"),
        },
    }


def cmd_ide_info(args):
    info = contract_info()
    if getattr(args, "json", False):
        _out_json(info)
    else:
        p = info["protocol"]
        print("IDE 协议: %s（插件版本 %s）"
              % (p["ide_protocol"], p["plugin_version"]))
        print("Host API: %s · protocol %s · schema %s"
              % (p["api_version"], p["protocol_version"],
                 p["schema_version"]))
        print("通道: %s · 角色: %s"
              % (", ".join(info["ide_channels"]),
                 ", ".join(info["roles"])))
        print("命令（%d）:" % len(info["commands"]))
        for c in info["commands"]:
            print("  %-16s %-18s %-16s %s"
                  % (c["id"], c["method"], c["permission"], c["risk"]))
        print("生成文件（%d）:" % len(info["generated_files"]))
        for rel in info["generated_files"]:
            print("  - %s" % rel)
        tc = info["toolchains"]
        print("工具链: node=%s javac=%s java=%s pycharm_home=%s"
              % (tc["node"] or "缺失", tc["javac"] or "缺失",
                 tc["java"] or "缺失", tc["pycharm_home"] or "缺失"))
        if info["contract_errors"]:
            for err in info["contract_errors"]:
                sys.stderr.write("契约错误: %s\n" % err)
    return 0 if info["ok"] else 1


__all__ = ["cmd_ide_generate", "cmd_ide_build", "cmd_ide_info",
           "contract_info"]
