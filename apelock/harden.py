# -*- coding: utf-8 -*-
"""Java / C# 编译后加固适配器（P2）。

ApeLock 的 Java/C# 后端是 **源码级预处理**，不会假装提供 IL/字节码级保护。
本模块负责把 ApeLock 的输出接到成熟的编译后加固工具上：

* Java  : ProGuard / R8
* C#    : ConfuserEx / dotfuscator（dotfuscator 通过 ``--tool-cmd`` 接入）

设计原则：
- 只生成保守配置，不替用户猜测反射/框架规则；
- 工具不存在时给出可执行的安装/配置提示，而不是静默成功；
- ``--dry-run`` / ``--config-only`` 可在没有安装工具的构建机上生成配置。
"""

import json
import os
import shlex
import shutil
import subprocess
from xml.sax.saxutils import escape

from .compat import run_proc
from .harden_keep import (confuserex_keep_rules, proguard_keep_lines)
from .harden_dotfuscator import default_config as _dotfuscator_default_config, dotfuscator_text

LANG_TOOLS = {
    "java": ("proguard", "r8", "custom"),
    "csharp": ("confuserex", "dotfuscator", "custom"),
}

DEFAULT_TOOL = {"java": "proguard", "csharp": "confuserex"}

_HINTS = {
    "proguard": (
        "安装 ProGuard，或设置 PROGUARD_JAR / PROGUARD_HOME；\n"
        "例如 set PROGUARD_JAR=C:\\tools\\proguard\\lib\\proguard.jar"),
    "r8": (
        "设置 R8_JAR 指向 r8.jar，或把 r8 加入 PATH；\n"
        "Android SDK 用户通常位于 build-tools/<ver>/lib/r8.jar"),
    "confuserex": (
        "设置 CONFUSEREX 指向 Confuser.CLI.exe，或把 Confuser.CLI 加入 PATH；\n"
        "下载：https://github.com/mkaring/ConfuserEx/releases"),
    "dotfuscator": (
        "用 --tool-cmd 指定 dotfuscator 命令行（支持 {input}/{output}/{config} 占位符）"),
    "custom": "用 --tool-cmd 指定命令模板（支持 {input}/{output}/{config} 占位符）",
}


def _java_cmd() -> str:
    return os.environ.get("JAVA") or shutil.which("java") or "java"


def _as_command(path: str):
    """把显式路径转成 argv；jar 自动用 java -jar 启动。"""
    path = os.path.expanduser(path)
    if os.path.isdir(path):
        return None
    if path.lower().endswith(".jar"):
        return [_java_cmd(), "-jar", path]
    return [path]


def _find_android_r8():
    for env in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        root = os.environ.get(env)
        if not root:
            continue
        tools = os.path.join(root, "build-tools")
        if not os.path.isdir(tools):
            continue
        for name in sorted(os.listdir(tools), reverse=True):
            cand = os.path.join(tools, name, "lib", "r8.jar")
            if os.path.exists(cand):
                return cand
    return ""


def detect_tool(tool: str, explicit: str = ""):
    """返回工具 argv，找不到返回 None。显式路径优先于环境变量/PATH。"""
    tool = (tool or "").lower()
    if explicit:
        return _as_command(explicit)

    if tool == "proguard":
        jar = os.environ.get("PROGUARD_JAR", "")
        home = os.environ.get("PROGUARD_HOME", "")
        if not jar and home:
            jar = os.path.join(home, "lib", "proguard.jar")
        if jar and os.path.exists(jar):
            return [_java_cmd(), "-jar", jar]
        exe = shutil.which("proguard") or shutil.which("proguard.bat")
        return [exe] if exe else None

    if tool == "r8":
        jar = os.environ.get("R8_JAR", "") or _find_android_r8()
        if jar and os.path.exists(jar):
            return [_java_cmd(), "-jar", jar]
        exe = shutil.which("r8")
        return [exe] if exe else None

    if tool == "confuserex":
        path = os.environ.get("CONFUSEREX", "")
        if path:
            if os.path.isdir(path):
                for name in ("Confuser.CLI.exe", "Confuser.CLI"):
                    cand = os.path.join(path, name)
                    if os.path.exists(cand):
                        return [cand]
            return _as_command(path)
        for name in ("Confuser.CLI", "Confuser.CLI.exe", "confuserex"):
            exe = shutil.which(name)
            if exe:
                return [exe]
        return None

    if tool == "dotfuscator":
        path = os.environ.get("DOTFUSCATOR", "")
        if path:
            return _as_command(path)
        exe = shutil.which("dotfuscator") or shutil.which("dotfuscator.exe")
        return [exe] if exe else None

    return None


def tool_hint(tool: str) -> str:
    return _HINTS.get((tool or "").lower(), "请检查工具是否安装并加入 PATH")


def _default_output(lang: str, input_path: str) -> str:
    base, ext = os.path.splitext(os.path.abspath(input_path))
    if lang == "java":
        return base + "-hardened" + (ext or ".jar")
    # ConfuserEx 的 outputDir 是目录；默认放到 <输入目录>/hardened
    return os.path.join(os.path.dirname(base), "hardened")


def _default_config(tool: str, input_path: str) -> str:
    base = os.path.abspath(input_path)
    if tool in ("proguard", "r8"):
        return base + ".pro"
    if tool == "confuserex":
        return base + ".crproj"
    if tool == "dotfuscator":
        return _dotfuscator_default_config(input_path)
    return ""


def _q(value: str) -> str:
    """ProGuard/R8 配置里的单引号路径。"""
    return "'" + str(value).replace("\\", "/").replace("'", "\\'") + "'"


def _proguard_text(input_path: str, output_path: str, *, r8: bool = False) -> str:
    lines = [
        "# ApeLock P2: generated %s rules (conservative)." % (
            "R8" if r8 else "ProGuard"),
        "# ApeLock 只做源码级预处理；本配置负责编译后的类 成员/字符串混淆。",
    ]
    # R8 用命令行 --output / 输入文件，不是 -injars/-outjars 塞进规则。
    if not r8:
        lines += [
            "-injars %s" % _q(input_path),
            "-outjars %s" % _q(output_path),
        ]
    lines += [
        # P1：keep 规则单一真源见 apelock/harden_keep.py；
        # 混淆字符串/整型解码器与门禁类会破坏运行时解码。
        *proguard_keep_lines(),
        "-dontshrink",
        "-dontoptimize",
        "-dontnote",
        "-dontwarn",
        "-keepattributes *Annotation*,Signature,InnerClasses,EnclosingMethod",
        "-keep public class * {",
        "    public static void main(java.lang.String[]);",
        "}",
        "-keepclassmembers class * {",
        "    @* <fields>;",
        "    @* <methods>;",
        "}",
        "-keepclassmembers class * {",
        "    static final long serialVersionUID;",
        "}",
        "",
    ]
    return "\n".join(lines)


def _confuserex_text(input_path: str, output_dir: str) -> str:
    base_dir = os.path.dirname(os.path.abspath(input_path)) or "."
    module = os.path.basename(input_path)
    protections = (
        "anti debug", "anti dump", "anti ildasm", "anti tamper",
        "constants", "ctrl flow", "invalid metadata", "ref proxy",
        "resources", "rename",
    )
    # P1：keep 规则单一真源见 apelock/harden_keep.py
    keep_rules = confuserex_keep_rules()
    rules = "\n".join(
        '    <protection id="%s" />' % p for p in protections)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<project outputDir="%s" baseDir="%s">\n'
        '  <module path="%s" />\n'
        '  <probePath>%s</probePath>\n'
        '%s'
        '  <rule pattern="true" inherit="false">\n'
        '%s\n'
        '  </rule>\n'
        '</project>\n'
    ) % (escape(os.path.abspath(output_dir)), escape(base_dir),
         escape(module), escape(base_dir), keep_rules, rules)


def write_config(tool: str, input_path: str, output_path: str,
                 config_path: str) -> str:
    """生成工具配置；返回写入的文本（空字符串表示该工具不需要配置）。"""
    tool = (tool or "").lower()
    if tool in ("proguard", "r8"):
        text = _proguard_text(input_path, output_path, r8=(tool == "r8"))
    elif tool == "confuserex":
        text = _confuserex_text(input_path, output_path)
    elif tool == "dotfuscator":
        # P1：生成保守 XML 骨架（含注入类排除规则）；schema 需按版本复核
        text = dotfuscator_text(input_path, output_path)
    else:
        # custom 由用户自己的配置或命令模板负责
        if not config_path:
            return ""
        text = json.dumps({
            "generator": "apelock",
            "tool": tool,
            "input": os.path.abspath(input_path),
            "output": os.path.abspath(output_path),
            "note": "自定义工具：请把实际配置放到 --tool-cmd 里，"
                    "或替换本清单。",
        }, ensure_ascii=False, indent=2) + "\n"

    if config_path:
        parent = os.path.dirname(os.path.abspath(config_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(config_path, "w", encoding="utf-8") as f:
            f.write(text)
    return text


def _split_tool_cmd(text: str, input_path: str, output_path: str,
                    config_path: str):
    rendered = (text or "").format(
        input=input_path, output=output_path, config=config_path)
    parts = shlex.split(rendered, posix=(os.name != "nt"))
    if os.name == "nt":
        parts = [p[1:-1] if len(p) >= 2 and p[0] == p[-1] == '"' else p
                 for p in parts]
    return parts


def build_command(tool: str, input_path: str, output_path: str,
                  config_path: str, *, tool_cmd="", java_home="",
                  tool_argv=None, extra_args=()):
    """构造外部工具命令行；不检查工具是否存在（dry-run/测试）。"""
    tool = (tool or "").lower()
    argv = list(tool_argv or [])
    if not argv and tool in ("custom", "dotfuscator"):
        if not tool_cmd:
            raise ValueError("%s 需要 --tool-cmd 命令模板" % tool)
        argv = _split_tool_cmd(tool_cmd, input_path, output_path, config_path)
    if not argv:
        # dry-run 时工具未安装：保留占位符，方便用户复制安装后的命令
        argv = ["<%s>" % tool]

    if tool in ("proguard", "r8"):
        if not config_path:
            raise ValueError("%s 需要配置文件路径" % tool)
        if tool == "proguard":
            cmd = argv + [config_path]
        else:
            cmd = argv + ["--release", "--classfile",
                          "--output", output_path,
                          "--pg-conf", config_path]
            if java_home:
                for lib in (os.path.join(java_home, "lib", "rt.jar"),
                            os.path.join(java_home, "jmods",
                                         "java.base.jmod")):
                    if os.path.exists(lib):
                        cmd += ["--lib", lib]
                        break
            cmd.append(input_path)
    elif tool == "confuserex":
        if not config_path:
            raise ValueError("confuserex 需要配置文件路径")
        cmd = argv + ["-n", config_path]
    else:
        cmd = argv
    cmd += [str(a) for a in (extra_args or ())]
    return cmd


def display_command(cmd) -> str:
    if os.name == "nt":
        return subprocess.list2cmdline([str(x) for x in cmd])
    return " ".join(shlex.quote(str(x)) for x in cmd)


def run_harden(lang: str, tool: str, input_path: str, output_path: str = "",
               *, config_out: str = "", java_home: str = "", tool_cmd: str = "",
               dry_run: bool = False, config_only: bool = False,
               extra_args=()) -> dict:
    """生成配置并（可选）调用 ProGuard/R8/ConfuserEx。
    ``dry_run`` / ``config_only`` 只写配置并返回命令，不要求工具已安装。
    """
    lang = (lang or "").lower()
    tool = (tool or DEFAULT_TOOL.get(lang, "")).lower()
    if lang not in LANG_TOOLS:
        raise ValueError("harden 只支持 java/csharp，当前 %s" % lang)
    if tool not in LANG_TOOLS[lang]:
        raise ValueError("%s 可用工具: %s" % (lang, ", ".join(LANG_TOOLS[lang])))
    if not os.path.exists(input_path):
        raise FileNotFoundError("找不到输入产物: %s" % input_path)
    if not os.path.isfile(input_path):
        raise ValueError("harden 输入必须是已编译产物（jar/dll/exe）: %s"
                         % input_path)

    output_path = output_path or _default_output(lang, input_path)
    java_home = java_home or os.environ.get("JAVA_HOME", "")
    config_path = config_out or _default_config(tool, input_path)
    if tool in ("proguard", "r8", "confuserex") and not config_path:
        config_path = _default_config(tool, input_path)

    # 先写配置，确保 --dry-run / --config-only 在没有工具时也有产出
    config_text = write_config(tool, input_path, output_path, config_path)

    if tool == "dotfuscator" and not tool_cmd and not (dry_run or config_only):
        raise RuntimeError(
            "dotfuscator 的命令行参数随版本/项目变化，请用 --tool-cmd 显式指定；"
            + tool_hint(tool))
    if tool == "custom" and not tool_cmd:
        raise RuntimeError("custom 工具需要 --tool-cmd 命令模板")

    argv = None if tool in ("custom", "dotfuscator") else detect_tool(tool)
    if tool == "dotfuscator" and not tool_cmd and (dry_run or config_only):
        # P1：--config-only/--dry-run 允许只生成 XML 骨架，不要求工具安装
        argv = ["<dotfuscator>"]
    elif argv is None and tool in ("custom", "dotfuscator") and tool_cmd:
        argv = None  # build_command 会解析模板
    elif argv is None and not (dry_run or config_only):
        raise RuntimeError(
            "找不到 %s。%s" % (tool, tool_hint(tool)))

    cmd = build_command(
        tool, input_path, output_path, config_path,
        tool_cmd=tool_cmd, java_home=java_home,
        tool_argv=argv, extra_args=extra_args)

    result = {
        "format": "harden",
        "lang": lang,
        "tool": tool,
        "input": os.path.abspath(input_path),
        "output": os.path.abspath(output_path),
        "config": os.path.abspath(config_path) if config_path else "",
        "command": cmd,
        "command_line": display_command(cmd),
        "config_text": config_text,
        "ran": False,
        "stdout": "",
        "stderr": "",
    }
    if dry_run or config_only:
        return result

    r = run_proc(cmd, cwd=os.path.dirname(os.path.abspath(input_path)) or None)
    result["stdout"] = r.stdout or ""
    result["stderr"] = r.stderr or ""
    result["returncode"] = r.returncode
    if r.returncode != 0:
        raise RuntimeError(
            "%s 加固失败（退出码 %d）：\n%s"
            % (tool, r.returncode, (r.stderr or r.stdout)[-3000:]))
    result["ran"] = True
    return result


def harden_hint(lang: str) -> str:
    if lang == "java":
        return ("Java 源码级预处理已完成；生产建议再用 apelock harden "
                "--lang java --tool proguard 或 r8 做编译后类 成员混淆。")
    return ("C# 源码级预处理已完成；生产建议再用 apelock harden "
            "--lang csharp --tool confuserex 做编译后 IL 混淆。")


# ================================================================
# v1.12 Java/C# .lic 许可证门禁提示
# ================================================================
# Java/C# 交付物的许可证验签由外部机制承担（Spring Filter /
# ASP.NET Middleware），apelock harden 的职责是：
# 1. 生成 harden 配置时提示嵌入 lic 校验
# 2. 提供 Java/C# 验签代码模板（与 apelock Ed25519 同根）

JAVA_LIC_TEMPLATE = """// ApeLock license verification (Ed25519, add to your app init)
// Requires: java.security, java.util.Base64
// Place .lic file next to the jar, load with:
//   String lic = new String(Files.readAllBytes(Paths.get("app.lic")));
// Verify with: apelock public.pem (Ed25519, RFC 8032)
"""

CSHARP_LIC_TEMPLATE = """// ApeLock license verification (Ed25519, add to your app init)
// Requires: System.Security.Cryptography
// Place .lic file next to the dll, verify Ed25519 signature
// with the public key embedded in your app.
"""

def lic_gate_hint(lang: str) -> str:
    """返回对应语言的许可证门禁代码模板。"""
    if lang == "java":
        return JAVA_LIC_TEMPLATE
    if lang == "csharp":
        return CSHARP_LIC_TEMPLATE
    return ""
