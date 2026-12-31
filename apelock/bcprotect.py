# -*- coding: utf-8 -*-
"""Java/.NET 字节码级保护的**外接**适配器（P8）。

边界先说清：ApeLock **不实现** Java BCE / Java VME / .NET IL 虚拟化。
P3 的 No-Go 备忘录与可复现绕过证据仍然有效（docs/DS_JAVA_SPIKE.md）。
本模块只做一件事：把 ApeLock 源码混淆后的 jar/dll 交给**用户自备**的
Virbox Protector CLI，生成可复核的构建计划、执行它、校验产物并留下
脱敏证据链。保护强度由外部工具与外部许可证决定，ApeLock 不分发
Virbox 工具、许可证或运行时 agent。

官方 CLI 口径（2026-12 核对）：
* Java BCE  ``virboxprotector_con -java <dir> --java-pass=... -o <dir>``
* Java VME  ``virboxprotector_con <jar> -v "pkg.Class.*" -o <out>``
* .NET      ``virboxprotector_con <dll> -v "Ns.Type.*" ... -o <out>``
            其中 ``-e``=加密、``-m``=混淆、``-v``=虚拟化。
"""

import hashlib
import json
import os
import shlex
import shutil
import subprocess
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .compat import run_proc

MODES = ("java-bce", "java-vme", "dotnet-vme")
MODE_LANG = {
    "java-bce": "java",
    "java-vme": "java",
    "dotnet-vme": "csharp",
}
TOOL_ENV = ("VIRBOX_PROTECTOR", "VIRBOX_CON")

_RUNTIME_NOTE = {
    "java-bce": (
        "Virbox Java BCE：运行时需 javaagent（sjt_agent.jar）或 "
        "-agentpath:sjt_<platform>.dll/.so；ApeLock 不分发这些 agent。"
    ),
    "java-vme": (
        "Virbox Java VME：运行时需 VME agent；被虚拟化的类在 defineClass 前"
        "由外部 agent 解释。ApeLock 不分发 agent，也不核验其签名。"
    ),
    "dotnet-vme": (
        "Virbox .NET 虚拟化：运行时需 Virbox .NET runtime；强名/延迟签名"
        "程序集须在目标版本上实测。"
    ),
}

_BOUNDARY = (
    "ApeLock 只负责接装与证据链；不内置 BCE/VME/IL 虚拟化，不分发外部工具"
    "或其运行时，保护强度与兼容性由用户自备的外部工具决定。"
)


class BytecodeProtectError(RuntimeError):
    """外接加固失败（参数、工具缺失或产物校验失败）。"""


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def digest_path(path: str) -> str:
    """文件取内容摘要；目录取「相对路径 + 内容」的稳定摘要。"""
    path = os.path.abspath(path)
    if os.path.isfile(path):
        return _sha256_file(path)
    h = hashlib.sha256()
    for base, dirs, files in os.walk(path):
        dirs.sort()
        for name in sorted(files):
            full = os.path.join(base, name)
            rel = os.path.relpath(full, path).replace("\\", "/")
            h.update(rel.encode("utf-8"))
            h.update(b"\0")
            h.update(_sha256_file(full).encode("ascii"))
            h.update(b"\n")
    return h.hexdigest()


def guess_lang(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext in (".jar", ".war", ".apk", ".class"):
        return "java"
    if ext in (".dll", ".exe"):
        return "csharp"
    return ""


def detect_tool(explicit: str = "") -> List[str]:
    """定位 virboxprotector_con；找不到返回空列表。"""
    candidate = (explicit or "").strip()
    if not candidate:
        for key in TOOL_ENV:
            candidate = os.environ.get(key, "").strip()
            if candidate:
                break
    if candidate:
        if os.path.isdir(candidate):
            name = ("virboxprotector_con.exe" if os.name == "nt"
                    else "virboxprotector_con")
            candidate = os.path.join(candidate, name)
        if os.path.isfile(candidate):
            return [os.path.abspath(candidate)]
        return []

    exe = (shutil.which("virboxprotector_con")
           or shutil.which("virboxprotector_con.exe"))
    if exe:
        return [exe]

    if os.name == "nt":
        roots = [r"C:\Program Files\senseshield\Virbox Protector 3\bin"]
    elif sys_platform() == "darwin":
        roots = ["/Applications/Virbox Protector 3.app/Contents/MacOS/bin"]
    else:
        roots = ["/usr/share/virboxprotector/bin"]
    for root in roots:
        for name in ("virboxprotector_con", "virboxprotector_con.exe"):
            path = os.path.join(root, name)
            if os.path.isfile(path):
                return [path]
    return []


def sys_platform() -> str:
    # 单独函数便于测试注入，也避免模块导入时锁死 sys.platform。
    import sys
    return sys.platform


def tool_hint() -> str:
    return (
        "找不到 virboxprotector_con。请安装 Virbox Protector 并加入 PATH，"
        "或设置 VIRBOX_PROTECTOR 指向其可执行文件；Java BCE/VME 需要对应"
        "外部许可证。"
    )


def _methods_value(methods: Any) -> str:
    if isinstance(methods, (list, tuple, set)):
        value = ";".join(str(m).strip() for m in methods if str(m).strip())
    else:
        value = str(methods or "").strip()
    return value


def _default_output(input_path: str, mode: str) -> str:
    base, ext = os.path.splitext(os.path.abspath(input_path))
    if mode == "java-bce":
        # Virbox BCE 的 -o 是输出目录。
        return base + "-bc-protected"
    return base + "-protected" + (ext or ".bin")


def _redact(argv: Sequence[str], secret: str) -> List[str]:
    if not secret:
        return [str(x) for x in argv]
    token = "--java-pass=" + secret
    return [("***" if x == token or str(x).startswith(token + " ") else str(x))
            for x in argv]


def display_command(argv: Sequence[str]) -> str:
    vals = [str(x) for x in argv]
    if os.name == "nt":
        return subprocess.list2cmdline(vals)
    return " ".join(shlex.quote(x) for x in vals)


def build_plan(lang: str, mode: str, input_path: str, output_path: str = "",
               *, methods: Any = "", java_pass: str = "",
               include_embedded: bool = False, tool: str = "",
               extra_args: Iterable[str] = (),
               tool_argv: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """只生成构建计划，不执行外部工具。"""
    mode = (mode or "").strip().lower()
    if mode not in MODES:
        raise BytecodeProtectError(
            "mode 必须是 %s 之一" % " / ".join(MODES))
    lang = (lang or "").strip().lower() or guess_lang(input_path)
    if lang and lang != MODE_LANG[mode]:
        raise BytecodeProtectError(
            "%s 需要 %s 产物，当前识别为 %s"
            % (mode, MODE_LANG[mode], lang))
    lang = MODE_LANG[mode]
    if not os.path.exists(input_path):
        raise BytecodeProtectError("找不到输入产物: %s" % input_path)
    if mode == "java-bce":
        # BCE 的官方入口是「含 jar 的项目目录」，不是单个 jar。
        if not os.path.isdir(input_path) and not os.path.isfile(input_path):
            raise BytecodeProtectError("BCE 输入必须是目录或 jar: %s" % input_path)
    elif not os.path.isfile(input_path):
        raise BytecodeProtectError("VME 输入必须是 jar/dll 文件: %s" % input_path)

    output_path = output_path or _default_output(input_path, mode)
    if os.path.abspath(output_path) == os.path.abspath(input_path):
        raise BytecodeProtectError("输出路径不能覆盖输入产物")

    argv: List[str] = list(tool_argv or []) or ["<virboxprotector_con>"]
    if mode == "java-bce":
        argv += ["-java", input_path,
                 "--include-embedded=1" if include_embedded
                 else "--include-embedded=0"]
        if java_pass:
            argv += ["--java-pass=" + java_pass]
        argv += ["-o", output_path]
        selected = ""
    else:
        selected = _methods_value(methods)
        if not selected:
            raise BytecodeProtectError(
                "%s 必须指定 --methods（可写 '*' 全量，建议逐方法列出）"
                % mode)
        argv += [input_path, "-v", selected]
        if mode == "dotnet-vme":
            argv += ["--jit-enc=1", "--str-enc=1", "--rename=0",
                     "--ignore-unsupported=1"]
        argv += ["-o", output_path]
    argv += [str(a) for a in (extra_args or ())]

    shown = _redact(argv, java_pass)
    return {
        "format": "bcprotect",
        "generator": "apelock",
        "lang": lang,
        "mode": mode,
        "tool": tool or "virboxprotector_con",
        "input": os.path.abspath(input_path),
        "input_sha256": digest_path(input_path),
        "output": os.path.abspath(output_path),
        "methods": selected,
        "java_pass_source": "explicit" if java_pass else "tool-random",
        "include_embedded": bool(include_embedded),
        "argv": shown,
        "command_line": display_command(shown),
        "runtime_note": _RUNTIME_NOTE[mode],
        "boundary": _BOUNDARY,
        "ran": False,
    }


def write_plan(plan: Dict[str, Any], plan_path: str) -> str:
    path = os.path.abspath(plan_path)
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    return path


def _evidence_path(plan: Dict[str, Any], explicit: str = "") -> str:
    if explicit:
        return os.path.abspath(explicit)
    out = plan["output"]
    if os.path.isdir(out):
        return os.path.join(out, "apelock-evidence.json")
    return out + ".apelock-evidence.json"


def run_bcprotect(lang: str, mode: str, input_path: str,
                  output_path: str = "", *, methods: Any = "",
                  java_pass: str = "", include_embedded: bool = False,
                  tool: str = "", config_out: str = "",
                  evidence_out: str = "", extra_args: Iterable[str] = (),
                  tool_argv: Optional[Sequence[str]] = None,
                  dry_run: bool = False, config_only: bool = False,
                  cwd: str = "") -> Dict[str, Any]:
    """生成计划；非 dry-run/config-only 时调用外部工具并校验产物。"""
    plan = build_plan(
        lang, mode, input_path, output_path, methods=methods,
        java_pass=java_pass, include_embedded=include_embedded, tool=tool,
        extra_args=extra_args, tool_argv=tool_argv)
    plan_path = write_plan(plan, config_out or (plan["input"] + ".apelock-bc.json"))
    plan["plan_path"] = plan_path

    if dry_run or config_only:
        return plan

    resolved = list(tool_argv or []) or detect_tool(tool)
    if not resolved:
        raise BytecodeProtectError(tool_hint())
    # 真实 argv 里保留密码；证据/日志只写脱敏后的 plan["argv"]。
    real = build_plan(
        lang, mode, input_path, plan["output"], methods=methods,
        java_pass=java_pass, include_embedded=include_embedded, tool=tool,
        extra_args=extra_args, tool_argv=resolved)["argv"]

    r = run_proc(real, cwd=cwd or os.path.dirname(plan["input"]) or None)
    plan["stdout"] = r.stdout or ""
    plan["stderr"] = r.stderr or ""
    plan["returncode"] = r.returncode
    if r.returncode != 0:
        raise BytecodeProtectError(
            "Virbox 加固失败（退出码 %d）：\n%s"
            % (r.returncode, (r.stderr or r.stdout or "")[-3000:]))
    if not os.path.exists(plan["output"]):
        raise BytecodeProtectError(
            "外部工具返回成功但未生成产物：%s（拒绝写入成功证据）"
            % plan["output"])

    out_hash = digest_path(plan["output"])
    if os.path.isfile(plan["output"]) and out_hash == plan["input_sha256"]:
        raise BytecodeProtectError("产物与输入摘要相同，疑似未实际加固")

    evidence = {
        "format": "bcprotect-evidence",
        "generator": "apelock",
        "mode": plan["mode"],
        "lang": plan["lang"],
        "tool": tool or "virboxprotector_con",
        "input": plan["input"],
        "input_sha256": plan["input_sha256"],
        "output": plan["output"],
        "output_sha256": out_hash,
        "command_line": plan["command_line"],
        "methods": plan["methods"],
        "runtime_note": plan["runtime_note"],
        "boundary": _BOUNDARY,
        "external_tool_version": "",
        "version_note": "由用户自备外部工具决定；请另行记录版本/许可证",
        "returncode": r.returncode,
    }
    ev_path = write_plan(evidence, _evidence_path(plan, evidence_out))
    plan.update({
        "ran": True,
        "output_sha256": out_hash,
        "evidence_path": ev_path,
    })
    return plan
