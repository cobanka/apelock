# -*- coding: utf-8 -*-
"""``apelock packplan`` —— 零门槛打包规划（M1+M2+M3）。

只做静态分析与产物生成，不执行编译：
    依赖扫描 → Nuitka 参数 → 诊断 → 可选输出 bat/sh 脚本。

用法：
    apelock packplan <项目路径> [--entry X] [--name N] [--icon I.ico]
                     [--sa] [--console|--gui] [--json]
                     [--emit-bat FILE] [--emit-sh FILE]
"""

import json
import os
import sys

from apelock.buildscript import write_scripts
from apelock.depscan import DependencyScanner
from apelock.packmap import (build_nuitka_args, project_info, sanitize_name,
                             validate_args)

_SEV_ORDER = {"FATAL": 0, "ERROR": 1, "WARNING": 2, "INFO": 3}


def cmd_packplan(args):
    path = getattr(args, "path", "")
    if not path or not os.path.exists(path):
        print("错误: 路径不存在: %s" % path, file=sys.stderr)
        return 2

    scanner = DependencyScanner()
    entry = getattr(args, "entry", "") or ""
    if os.path.isdir(path):
        if entry and not os.path.isfile(entry):
            print("错误: --entry 不存在: %s" % entry, file=sys.stderr)
            return 2
        scan = scanner.scan_dir(path, entry=entry)
    else:
        scan = scanner.scan_file(path)

    console = getattr(args, "console", None)
    project = project_info(
        scan,
        name=getattr(args, "name", "") or "",
        icon=getattr(args, "icon", "") or "",
        onefile=not getattr(args, "sa", False),
        console=console,
        outdir=getattr(args, "outdir", "") or "",
    )
    nuitka_args = build_nuitka_args(scan, project)
    diags = validate_args(nuitka_args, project)
    max_sev = min((_SEV_ORDER.get(d["severity"], 9) for d in diags),
                  default=9)

    emit_bat = getattr(args, "emit_bat", "") or ""
    emit_sh = getattr(args, "emit_sh", "") or ""
    if emit_bat or emit_sh:
        for _p in (emit_bat, emit_sh):
            _d = os.path.dirname(os.path.abspath(_p))
            os.makedirs(_d, exist_ok=True)
        write_scripts(project, nuitka_args, emit_bat, emit_sh)

    if getattr(args, "json", False):
        payload = {
            "scan": scan,
            "project": {k: project[k]
                        for k in ("entry", "root", "name", "icon",
                                  "onefile", "console", "outdir")},
            "args": nuitka_args,
            "diagnostics": diags,
            "report": scanner.get_report(),
            "emitted": {"bat": emit_bat, "sh": emit_sh},
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(scanner.get_report())
        print()
        print("Nuitka 参数:")
        for a in nuitka_args:
            print("  %s" % a)
        print()
        print("输出名: %s.exe | 图标: %s"
              % (sanitize_name(project["name"]),
                 project["icon"] or "（未找到，使用默认）"))
        if diags:
            print()
            print("诊断信息:")
            for d in diags:
                print("  [%s] %s: %s"
                      % (d["severity"], d["code"], d["msg"]))
        if emit_bat:
            print()
            print("已生成 Windows 构建脚本: %s" % emit_bat)
        if emit_sh:
            print("已生成 Linux/macOS 构建脚本: %s" % emit_sh)

    if max_sev <= _SEV_ORDER["ERROR"]:
        return 2
    return 0
