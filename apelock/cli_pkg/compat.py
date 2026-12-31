# -*- coding: utf-8 -*-
"""旧命令 → v2 核心命令兼容层（重构 S3.4）。

三件事（docs/REFACTOR_PLAN_APELOCK_APEBOX.md 附录 A 42 行映射）：
1. ``LEGACY_MAP`` —— 42 个旧一级命令的规范新形式（单一真源，测试与
   弃用提示共用；扩展入口 webui/center/gui/ds 映射到自身，不发弃用提示）；
2. ``dispatch_legacy`` / ``route_legacy`` —— 新命令薄封装复用旧 handler：
   按**完整 argv 重新解析**（build_parser().parse_args），旧命令的默认值、
   参数校验与 _late() 运行时解析（monkeypatch 语义）全部原样继承；
3. ``warn_if_legacy`` —— main() 解析后按顶层命令发 stderr 弃用提示，
   ``APELOCK_NO_DEPRECATION=1`` 可关闭（CI/回归测试用）。

注意：本层不做参数翻译——凡新旧参数同名的（lock/protect、assets/asset
pack 等）直接透传；参数形状不同的（asset watermark 去掉 embed/detect
位置参数）由 parser_v2 的帮助文本声明旧形状。
"""
import os
import sys

# 扩展入口（方案 §5.1）：保留一级命令、不进核心 8 命令、不发弃用提示。
EXTENSION_COMMANDS = ("webui", "center", "gui", "ds")

# 42 个旧一级命令 → 新形式（首个 token 必须是核心命令或自身=扩展/保留）。
# 顺序与 docs/REFACTOR_PLAN_APELOCK_APEBOX.md 附录 A 一一对应。
LEGACY_MAP = {
    "packplan": "project scan",
    "easy-pack": "build",
    "vm-coverage": "protect report --coverage",
    "init": "project init",
    "config": "project config",
    "deliver-check": "deliver check",
    "trace-html": "doctor trace",
    "watermark": "asset watermark",
    "ops": "license ops",
    "license": "license",                       # 子命令归组保留
    "mcu": "protect --target k230",
    "lock": "protect",
    "pack": "protect --mode file",
    "ds": "ds",                                 # 扩展
    "dir": "protect --mode dir",
    "genkeys": "license keygen",
    "manifest": "deliver manifest",
    "sign": "license issue",
    "sign-exe": "deliver sign-exe",
    "licserver": "license server",
    "runtime-pack": "runtime pack",
    "env": "doctor env",
    "kms": "doctor kms",
    "build": "build",                           # 新语义统一；--staged 走旧行为
    "webui": "webui",                           # 扩展
    "center": "center",                         # 扩展
    "fingerprint": "doctor fingerprint",
    "native": "build --engine native",
    "package": "build --package",
    "rust-rt": "runtime check",
    "gui": "gui",                               # 扩展
    "build-runtime": "runtime build",
    "doctor": "doctor",
    "list-platforms": "doctor platforms",
    "smoke": "doctor smoke",
    "deliver": "deliver",
    "quickstart": "project init --wizard",
    "licgate": "license gate",
    "harden": "protect --post harden",
    "bcprotect": "protect --post bcprotect",
    "merge": "deliver merge",
    "assets": "asset",
}

_DEPRECATED = {
    cmd: target for cmd, target in LEGACY_MAP.items()
    if target.split()[0] != cmd
}


def _deprecation_env_off():
    return os.environ.get("APELOCK_NO_DEPRECATION", "") not in ("", "0")


def warn_if_legacy(cmd):
    """顶层命令解析后按映射表发 stderr 弃用提示（每个进程每命令至多一次）。"""
    if not cmd or cmd not in _DEPRECATED or _deprecation_env_off():
        return
    if getattr(warn_if_legacy, "_seen", None) is None:
        warn_if_legacy._seen = set()
    if cmd in warn_if_legacy._seen:
        return
    warn_if_legacy._seen.add(cmd)
    sys.stderr.write(
        "[apelock] 弃用提示：`apelock %s` 是旧命令，已由 `apelock %s` 取代；"
        "本版本仍可用（详见 apelock --help），后续主版本将移除。"
        "（APELOCK_NO_DEPRECATION=1 可关闭本提示）\n"
        % (cmd, _DEPRECATED[cmd]))


def dispatch_legacy(argv):
    """按旧命令语义执行 argv：完整重新解析后调用旧 handler。

    与直接调 handler 相比：默认值/互斥校验/帮助行为一致；与 main() 相比：
    不重复包全局 --profile 与错误 JSON（调用方已在 main 语义内）。
    """
    from apelock.cli_pkg._main_parser import build_parser
    ns = build_parser().parse_args(argv)
    return ns.func(ns)


def _passthrough_tokens(args, prefix):
    """取原始 argv 中 prefix 路由路径之后的透传 token（保序）。

    REMAINDER 首位形如 --opt 的 token 会漏到 extras 且被 argparse 重排，
    故以 main() 注入的 ``_raw_argv`` 为准；拿不到时回退 rem+extras。
    """
    raw = getattr(args, "_raw_argv", None)
    prefix = list(prefix)
    if raw:
        n = len(prefix)
        for i in range(len(raw) - n + 1):
            if list(raw[i:i + n]) == prefix:
                return list(raw[i + n:])
    return (list(getattr(args, "rem", []) or [])
            + list(getattr(args, "_extra", []) or []))


def route_legacy(prefix, route=None):
    """构造透传路由 handler：``<新命令路径> <rem...>`` → 旧命令。

    prefix 是**旧命令 argv 前缀**（派发目标）；route 是 v2 命令路径
    （用于在原始 argv 里定位透传 token 起点，缺省等于 prefix——两者
    只在 license/doctor/asset/runtime 这类「改名」路由上不同）。
    例：``license keygen -d K`` → dispatch_legacy(["genkeys", "-d", K])。
    """
    prefix = list(prefix)
    route = list(route) if route else list(prefix)

    def _run(args):
        return dispatch_legacy(prefix + _passthrough_tokens(args, route))
    _run.__name__ = "route_legacy_%s" % "_".join(prefix)
    # main() 的 parse_known_args 把子解析器吞不掉的 --opt 形态参数
    # 并入 args.rem（REMAINDER 首位 optional 的 argparse 已知缺陷）。
    _run.accepts_extras = True
    return _run


def reset_warn_cache():
    """测试辅助：清空「每命令至多提示一次」缓存。"""
    warn_if_legacy._seen = set()
