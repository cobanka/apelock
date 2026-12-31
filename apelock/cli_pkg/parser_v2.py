# -*- coding: utf-8 -*-
"""ApeLock CLI v2 核心命令注册（S1.2 骨架 → S3 编排落地）。

重构方案 docs/REFACTOR_PLAN_APELOCK_APEBOX.md §5.1：ApeLock 收敛为 8 个核心
命令（project / protect / build / license / asset / runtime / deliver / doctor），
旧命令全部保留为兼容别名并在顶层帮助标 `(legacy)`。

S3 起各核心命令接入真实实现：
  * `project`（S2.3）与 `protect`（S3.1）为完整实现；
  * `asset` / `runtime` 子命令为薄封装：pack/info/verify/watermark 原样
    透传旧 `assets`（REMAINDER），unpack/keygen 是新能力（_core_routes），
    runtime build/pack/check 透传 build-runtime / runtime-pack / rust-rt；
  * `build` / `license` / `deliver` / `doctor` 沿用现有解析器（同名不重复
    注册），S3.2/S3.3 在 _main_parser/_license_cmd/_core_routes 统一语义；
  * 每个新命令及子命令接受 `--advanced` / `--all`（与 `--help` 连用），
    为 §5.2 的三层参数帮助预留入口。

`_mark_legacy()` 只改顶层帮助里旧命令的说明前缀与排列顺序，旧命令自身的
`--help` 输出保持不变；扩展入口（webui/center/gui/ds）标 `(ext) `。
"""
import argparse
import sys
from collections import OrderedDict

from apelock.cli_pkg._core_routes import (cmd_asset_keygen,
                                          cmd_asset_unpack,
                                          cmd_runtime_check)
from apelock.cli_pkg._project_cmd import (
    cmd_project_config, cmd_project_init, cmd_project_migrate,
    cmd_project_scan)
from apelock.cli_pkg._protect_cmd import cmd_protect
from apelock.cli_pkg.compat import route_legacy

CORE_COMMANDS = ("project", "protect", "build", "license", "asset",
                 "runtime", "deliver", "doctor")

EXTENSION_COMMANDS = ("webui", "center", "gui", "ds")
V2_ADMIN_COMMANDS = ("service", "desktop", "ide")

_REMAINDER = {"nargs": argparse.REMAINDER}   # 2.7+/3.0+ 均可用
# 说明：REMAINDER 位置参数会吞掉后续全部 token（含未知 --opt），使透传
# 子命令的参数形状与旧命令完全一致。


def _usage_only(parser):
    """无子命令时打印帮助到 stderr 并返回用法错误码 2。"""
    def _run(args):
        parser.print_help(sys.stderr)
        return 2
    _run.is_usage_only = True
    return _run


def _add_help_tiers(p):
    """参数分层入口：`--help --advanced` / `--help --all`（§5.2）。"""
    p.add_argument("--advanced", dest="show_advanced", action="store_true",
                   default=False,
                   help="与 --help 连用：显示高级参数（骨架阶段同基础层）")
    p.add_argument("--all", dest="show_all", action="store_true",
                   default=False,
                   help="与 --help 连用：显示全部参数（含专家级）")
    return p


def _register_project(sub):
    p = sub.add_parser(
        "project", help="项目管理：初始化 / 扫描分析 / 配置解释 / 迁移")
    _add_help_tiers(p)
    ps = p.add_subparsers(dest="project_cmd")
    pi = _add_help_tiers(ps.add_parser("init", help="生成 apelock.toml v2 模板"))
    pi.add_argument("path", nargs="?", default=".", metavar="DIR")
    pi.add_argument("--force", action="store_true")
    pi.add_argument("--wizard", action="store_true",
                    help="交互式向导（旧 quickstart）")
    pi.set_defaults(func=cmd_project_init)
    psc = _add_help_tiers(ps.add_parser("scan", help="依赖扫描与打包规划"))
    psc.add_argument("path", nargs="?", default=".", metavar="DIR")
    psc.add_argument("--json", action="store_true")
    psc.add_argument("--write", action="store_true",
                     help="写回建议配置（默认只输出，不修改项目）")
    psc.set_defaults(func=cmd_project_scan)
    pc = _add_help_tiers(ps.add_parser("config", help="查看生效配置与来源"))
    pc.add_argument("--explain", action="store_true",
                    help="逐键输出生效值 + 来源 + 被覆盖值")
    pc.add_argument("--json", action="store_true")
    pc.add_argument("--config", default="", metavar="FILE",
                    help="显式指定 apelock.toml（缺省向上查找）")
    pc.add_argument("--profile", dest="config_profile", default="",
                    metavar="NAME", help="配置档（[profiles.NAME]）")
    pc.add_argument("--set", action="append", default=[],
                    metavar="KEY=VALUE",
                    help="命令行覆盖（最高优先级，可重复）")
    pc.set_defaults(func=cmd_project_config)
    pm = _add_help_tiers(ps.add_parser("migrate", help="旧配置迁移为 v2"))
    pm.add_argument("path", nargs="?", default=".", metavar="DIR")
    pm.add_argument("--accept-hooks", action="store_true",
                    help="显式启用 apelock.json 中的 hooks/plugins")
    pm.add_argument("--dry-run", action="store_true",
                    help="只打印生成的 TOML，不写文件")
    pm.set_defaults(func=cmd_project_migrate)
    p.set_defaults(func=_usage_only(p))


def _register_protect(sub):
    p = sub.add_parser(
        "protect", help="代码保护：文件 / 目录 / 目标维度与保护后处理")
    _add_help_tiers(p)
    p.add_argument("input", nargs="?", default="", metavar="PATH",
                   help="源文件或目录（缺省读项目配置）")
    p.add_argument("-o", "--output", default="", metavar="PATH")
    p.add_argument("--level", default=None, choices=("L1", "L2", "L3", "L4",
                                                     "L5"))
    p.add_argument("--target", default="desktop",
                   choices=("desktop", "k230"))
    p.add_argument("--mode", default="auto",
                   choices=("auto", "file", "dir"))
    p.add_argument("--engine", default="auto",
                   choices=("auto", "c", "py", "vm", "bcc"))
    p.add_argument("--post", action="append", default=[],
                   choices=("harden", "bcprotect"))
    p.add_argument("--post-arg", dest="post_arg", action="append", default=[],
                   metavar="ARG",
                   help="透传给 --post 后处理命令的参数（可重复）")
    p.add_argument("--config", default="", metavar="FILE")
    p.add_argument("--profile", dest="config_profile", default="",
                   metavar="NAME",
                   help="配置档（子命令级；与全局 --profile FILE 性能采样独立）")
    p.set_defaults(func=cmd_protect)


def _register_asset(sub):
    p = sub.add_parser(
        "asset", help="资源保护：打包 / 校验 / 解包 / 密钥 / 水印")
    _add_help_tiers(p)
    ps = p.add_subparsers(dest="asset_cmd")
    for name, hlp in (("pack", "打包资源为 .ape 容器（参数同 assets pack）"),
                      ("info", "查看资源清单（参数同 assets info）"),
                      ("verify", "校验资源容器（参数同 assets verify）"),
                      ("watermark", "水印 embed/detect（参数同 assets "
                                    "watermark）")):
        _rem_sub(ps, name, hlp,
                 route_legacy(["assets", name], route=["asset", name]))
    pu = _add_help_tiers(ps.add_parser("unpack", help="解包资源容器（新能力）"))
    pu.add_argument("input", metavar="FILE.ape")
    pu.add_argument("-o", "--output", default="", metavar="DIR")
    pu.add_argument("--bind", default="", metavar="FP",
                    help="机器指纹（打包时 --bind 的值）")
    pu.add_argument("--key", default="", metavar="HEX",
                    help="外部密钥 64 位 hex（打包时 --outer-key 的值）")
    pu.add_argument("--seed", default="", metavar="HEX",
                    help="代码种子 64 位 hex（打包时 --code-seed 的值）")
    pu.set_defaults(func=cmd_asset_unpack)
    pk = _add_help_tiers(ps.add_parser("keygen", help="生成 32B 资源密钥"))
    pk.add_argument("-o", "--out", default="", metavar="FILE")
    pk.set_defaults(func=cmd_asset_keygen)
    p.set_defaults(func=_usage_only(p))


def _rem_sub(ps, name, hlp, func):
    """REMAINDER 透传子命令（兼容 3.6：nargs='*' 首位吞尽后续 token）。"""
    px = _add_help_tiers(ps.add_parser(name, help=hlp))
    px.add_argument("rem", **_REMAINDER, metavar="ARGS",
                    help="原样透传给旧命令的参数")
    px.set_defaults(func=func)
    return px


def _register_runtime(sub):
    p = sub.add_parser(
        "runtime", help="运行时：构建 / 多平台组装 / 自检")
    _add_help_tiers(p)
    ps = p.add_subparsers(dest="runtime_cmd")
    _rem_sub(ps, "build", "编译 C 运行时（参数同 build-runtime）",
             route_legacy(["build-runtime"], route=["runtime", "build"]))
    _rem_sub(ps, "pack", "多平台运行时组装（参数同 runtime-pack）",
             route_legacy(["runtime-pack"], route=["runtime", "pack"]))
    pc = _add_help_tiers(ps.add_parser("check", help="Rust 运行时自检"
                                               "（参数同 rust-rt）"))
    pc.add_argument("rem", **_REMAINDER, metavar="ARGS",
                    help="[DIR] 或 rust-rt 参数（--selftest / --verify DIR）")
    pc.set_defaults(func=cmd_runtime_check)
    p.set_defaults(func=_usage_only(p))


def _reorder_and_mark(sub):
    """顶层帮助：8 个核心命令排前；旧命令标 `(legacy) `、扩展标 `(ext) `。"""
    core = set(CORE_COMMANDS)
    ext = set(EXTENSION_COMMANDS)
    admin = set(V2_ADMIN_COMMANDS)
    actions = list(getattr(sub, "_choices_actions", []))
    by_name = {}
    for a in actions:
        name = getattr(a, "dest", "")
        if not name:
            continue
        by_name[name] = a
        if name not in core and name not in admin:
            text = getattr(a, "help", "") or ""
            mark = "(ext) " if name in ext else "(legacy) "
            if not text.startswith("(ext)") and not text.startswith("(legacy)"):
                a.help = mark + text
    ordered = [by_name[n] for n in CORE_COMMANDS if n in by_name]
    ordered += [a for a in actions
                if getattr(a, "dest", "") not in core]
    if len(ordered) == len(actions):
        sub._choices_actions[:] = ordered
    # usage 行的 {a,b,c} 顺序与 choices 字典保持一致（原地更新，保持
    # _name_parser_map 引用不变；CPython 3.6+ dict 保序）。
    old = list(sub.choices.items())
    merged = OrderedDict()
    for n in CORE_COMMANDS:
        if n in sub.choices:
            merged[n] = sub.choices[n]
    for n, parser in old:
        if n not in merged:
            merged[n] = parser
    sub.choices.clear()
    sub.choices.update(merged)


def _register_service(sub):
    """`service`：本地 Service Host 生命周期与统一 RPC 客户端（P2/P4）。

    v1.11.92：公开客户端包不含 Service Host，缺失时保留命令名并降级提示，
    避免在 build_parser() 阶段直接 ImportError。
    """
    try:
        from apelock.cli_pkg._service_cmd import (
            cmd_service_call, cmd_service_events, cmd_service_methods,
            cmd_service_start, cmd_service_status, cmd_service_stop)
    except ImportError:
        from apelock.cli_pkg._server_notice import server_only_notice
        p = sub.add_parser("service",
                           help="Service Host（仅私有服务端提供）")
        p.add_argument("rem", nargs="*", metavar="ARGS")
        p.set_defaults(func=lambda a: server_only_notice("service"))
        return
    p = sub.add_parser(
        "service", help="Service Host：start / status / stop / call / "
                        "events / methods")
    ps = p.add_subparsers(dest="service_cmd")
    pst = ps.add_parser("start", help="启动本地 Service Host（后台守护）")
    pst.add_argument("--home", default="", metavar="DIR")
    pst.add_argument("--workspace", default="", metavar="DIR")
    pst.add_argument("--port", type=int, default=0)
    pst.add_argument("--foreground", action="store_true",
                     help="前台运行（Ctrl+C 停止）")
    pst.add_argument("--timeout", type=float, default=15.0)
    pst.add_argument("--json", action="store_true")
    pst.set_defaults(func=cmd_service_start)

    pss = ps.add_parser("status", help="查看 Host 状态与健康检查")
    pss.add_argument("--home", default="", metavar="DIR")
    pss.add_argument("--json", action="store_true")
    pss.add_argument("--role", default="")
    pss.set_defaults(func=cmd_service_status)

    psp = ps.add_parser("stop", help="停止 Service Host")
    psp.add_argument("--home", default="", metavar="DIR")
    psp.add_argument("--timeout", type=float, default=10.0)
    psp.set_defaults(func=cmd_service_stop)

    psc = ps.add_parser("call", help="调用 Host RPC 方法（JSON 参数）")
    psc.add_argument("method", metavar="METHOD")
    psc.add_argument("--params", default=None, metavar="JSON",
                     help="JSON 对象参数（默认 {}）")
    psc.add_argument("--params-file", default="", metavar="FILE")
    psc.add_argument("--home", default="", metavar="DIR")
    psc.add_argument("--workspace", default="", metavar="DIR")
    psc.add_argument("--role", default="",
                     help="viewer|developer|release_manager|administrator")
    psc.add_argument("--principal-id", default="", metavar="ID")
    psc.add_argument("--principal-type", default="cli")
    psc.add_argument("--approval-id", default="", metavar="ID",
                     help="_meta.approval_id（R3/R4 审批单）")
    psc.add_argument("--confirm", action="store_true",
                     help="_meta.confirm=true（R4 二次确认）")
    psc.add_argument("--idempotency-key", default="", metavar="KEY")
    psc.add_argument("--trace-id", default="", metavar="ID")
    psc.add_argument("--timeout", type=float, default=30.0)
    psc.add_argument("--json", action="store_true",
                     help="错误也以 JSON 输出到 stdout")
    psc.set_defaults(func=cmd_service_call)

    pse = ps.add_parser("events", help="按游标读取事件（可长轮询）")
    pse.add_argument("--after-cursor", type=int, default=0)
    pse.add_argument("--limit", type=int, default=200)
    pse.add_argument("--topic", default="")
    pse.add_argument("--wait", action="store_true")
    pse.add_argument("--timeout", type=float, default=1.0)
    pse.add_argument("--home", default="", metavar="DIR")
    pse.add_argument("--role", default="")
    pse.set_defaults(func=cmd_service_events)

    psm = ps.add_parser("methods", help="列出已注册 Service 与方法")
    psm.add_argument("--home", default="", metavar="DIR")
    psm.add_argument("--json", action="store_true")
    psm.set_defaults(func=cmd_service_methods)
    p.set_defaults(func=_usage_only(p))


def _register_desktop(sub):
    """`desktop`：本地桌面 Packaging Center 工作区（P6 / M5，Host 客户端）。

    v1.11.92：公开客户端包不含桌面工作区服务端，缺失时降级提示。
    """
    try:
        from apelock.cli_pkg._desktop_cmd import (
            cmd_desktop_start, cmd_desktop_status, cmd_desktop_stop)
    except ImportError:
        from apelock.cli_pkg._server_notice import server_only_notice
        p = sub.add_parser("desktop",
                           help="桌面 Packaging Center（仅私有服务端提供）")
        p.add_argument("rem", nargs="*", metavar="ARGS")
        p.set_defaults(func=lambda a: server_only_notice("desktop"))
        return
    p = sub.add_parser(
        "desktop", help="桌面 Packaging Center 工作区：start / status / stop"
                        "（本地 Web 视图，经 Service Host）")
    ps = p.add_subparsers(dest="desktop_cmd")
    pst = ps.add_parser("start", help="启动桌面工作区（默认后台守护）")
    pst.add_argument("--home", default="", metavar="DIR",
                     help="桌面状态目录（默认 APELOCK_DESKTOP_HOME / ~/.apelock）")
    pst.add_argument("--host-home", default="", metavar="DIR",
                     help="Service Host 状态目录（默认 APELOCK_HOST_HOME）")
    pst.add_argument("--workspace", default="", metavar="DIR")
    pst.add_argument("--role", default="",
                     choices=("viewer", "developer", "release_manager",
                              "administrator"),
                     help="桌面角色（默认 developer；启动后固定，页面不可提权）")
    pst.add_argument("--principal-id", default="", metavar="ID")
    pst.add_argument("--port", type=int, default=0)
    pst.add_argument("--foreground", action="store_true",
                     help="前台运行（Ctrl+C 停止）")
    pst.add_argument("--no-open", action="store_true",
                     help="不自动打开浏览器（默认自动打开工作台 URL）")
    pst.add_argument("--timeout", type=float, default=15.0)
    pst.add_argument("--json", action="store_true")
    pst.set_defaults(func=cmd_desktop_start)

    pss = ps.add_parser("status", help="查看桌面工作区状态与 URL")
    pss.add_argument("--home", default="", metavar="DIR")
    pss.add_argument("--json", action="store_true")
    pss.set_defaults(func=cmd_desktop_status)

    psp = ps.add_parser("stop", help="停止桌面工作区")
    psp.add_argument("--home", default="", metavar="DIR")
    psp.add_argument("--timeout", type=float, default=10.0)
    psp.set_defaults(func=cmd_desktop_stop)
    p.set_defaults(func=_usage_only(p))


def _register_ide(sub):
    """`ide`：VS Code / PyCharm 插件的生成、构建与契约信息（P7 / M6）。

    v1.11.92：公开客户端包不含 IDE 契约服务端依赖，缺失时降级提示。
    """
    try:
        from apelock.cli_pkg._ide_cmd import (
            cmd_ide_build, cmd_ide_generate, cmd_ide_info)
    except ImportError:
        from apelock.cli_pkg._server_notice import server_only_notice
        p = sub.add_parser("ide",
                           help="IDE 插件工具（仅内部开发环境提供）")
        p.add_argument("rem", nargs="*", metavar="ARGS")
        p.set_defaults(func=lambda a: server_only_notice("ide"))
        return
    p = sub.add_parser(
        "ide", help="IDE 插件（VS Code / PyCharm）：generate / build / info")
    ps = p.add_subparsers(dest="ide_cmd")
    pg = ps.add_parser("generate", help="由 Core Schema 生成 TS/JS/Java 客户端")
    pg.add_argument("--check", action="store_true",
                    help="只校验仓库内生成文件是否最新（不写文件）")
    pg.add_argument("--root", default="", metavar="DIR",
                    help="仓库根目录（默认自动探测）")
    pg.add_argument("--json", action="store_true")
    pg.set_defaults(func=cmd_ide_generate)

    pb = ps.add_parser("build", help="构建 VSIX 与 PyCharm 插件包")
    pb.add_argument("--out", default="", metavar="DIR",
                    help="输出目录（默认 dist/ide）")
    pb.add_argument("--vscode-only", action="store_true",
                    help="只构建 VS Code VSIX")
    pb.add_argument("--pycharm-only", action="store_true",
                    help="只构建 PyCharm 插件包")
    pb.add_argument("--json", action="store_true")
    pb.set_defaults(func=cmd_ide_build)

    pi = ps.add_parser("info", help="协议常量 / 命令表 / 白名单 / 工具链")
    pi.add_argument("--json", action="store_true")
    pi.set_defaults(func=cmd_ide_info)
    p.set_defaults(func=_usage_only(p))


def register_v2(sub):
    """注册 v2 核心命令骨架并标记旧命令（由 _main_parser.build_parser 调用）。"""
    _register_project(sub)
    _register_protect(sub)
    _register_asset(sub)
    _register_runtime(sub)
    _register_service(sub)
    _register_desktop(sub)
    _register_ide(sub)
    _reorder_and_mark(sub)
