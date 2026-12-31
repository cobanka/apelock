# -*- coding: utf-8 -*-
"""`doctor capabilities`：能力清单输出（P0 WP-0.2）。

数据源唯一：`apelock/capabilities.py`；本模块只做 argparse 接线与输出。
`--json` 与 MCP `service_info.capability_registry` 同构。
"""
import json


def add_capabilities_router(sub):
    """向 doctor 子解析器注册 capabilities（由 _core_routes 调用）。"""
    p = sub.add_parser("capabilities",
                       help="能力清单：状态/平台/权限/可用性（P0 WP-0.2）")
    p.add_argument("--json", action="store_true",
                   help="机器可读 JSON（含全部能力项与汇总）")
    p.add_argument("--all", dest="show_all", action="store_true",
                   help="详细模式：输出权限/风险/平台/说明/证据")
    p.set_defaults(func=cmd_capabilities)
    return p


def cmd_capabilities(args) -> int:
    from apelock import capabilities
    if getattr(args, "json", False):
        print(json.dumps(capabilities.service_info(), ensure_ascii=False,
                         indent=2, sort_keys=True))
        return 0
    print(capabilities.format_report(
        show_all=getattr(args, "show_all", False)))
    return 0
