# -*- coding: utf-8 -*-
"""apelock bcprotect：Java/.NET 字节码级外接加固命令。"""

import json


def cmd_bcprotect(args) -> int:
    from apelock.bcprotect import guess_lang, run_bcprotect

    lang = args.lang
    if lang == "auto":
        lang = guess_lang(args.input)
    mode = args.mode or ("java-vme" if lang == "java" else
                         "dotnet-vme" if lang == "csharp" else "")

    try:
        info = run_bcprotect(
            lang, mode, args.input, args.output or "",
            methods=args.methods or "", java_pass=args.java_pass or "",
            include_embedded=bool(args.include_embedded),
            tool=args.tool or "", config_out=args.config_out or "",
            evidence_out=args.evidence_out or "",
            extra_args=tuple(args.extra or ()),
            dry_run=bool(args.dry_run), config_only=bool(args.config_only))
    except Exception as e:              # noqa: BLE001
        print("❌ 外接加固失败: %s" % e)
        return 1

    if args.json:
        print(json.dumps({
            "status": "ok",
            "mode": info["mode"],
            "lang": info["lang"],
            "tool": info["tool"],
            "input": info["input"],
            "output": info["output"],
            "plan": info.get("plan_path", ""),
            "evidence": info.get("evidence_path", ""),
            "command": info["command_line"],
            "ran": info["ran"],
        }, ensure_ascii=False))
        return 0

    if not args.quiet:
        print("🛡️  外接加固计划: %s" % info.get("plan_path", ""))
        print("   模式: %s（工具 %s）" % (info["mode"], info["tool"]))
        print("   命令: %s" % info["command_line"])
        if info["ran"]:
            print("   产物: %s" % info["output"])
            print("   证据: %s" % info.get("evidence_path", ""))
        else:
            print("   dry-run / config-only：未执行外部工具")
        print("   运行: %s" % info["runtime_note"])
        print("   边界: %s" % info["boundary"])
    return 0
