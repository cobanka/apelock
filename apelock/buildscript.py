# -*- coding: utf-8 -*-
"""bat / sh 构建脚本生成（打包平台 M3，对应需求 §4）。

对需求稿模板的修正：
1. ``if errorlevel 0`` 恒真 → ``if not errorlevel 1``（失败分支可达）；
2. 全链路路径加引号 + ``cd /d "%~dp0"``，支持空格/中文路径；
3. 日志落盘 ``build_<stamp>.log``，失败时打印日志路径与退出码；
4. sh 版 ``set -euo pipefail`` + ``"$@"`` 安全传参；
5. sh 渲染时把 Windows 专属参数翻译为 Linux 等价（``--linux-icon``），
   去掉 ``--windows-console-mode``；
6. v1.11.64：脚本调用 ``python -m apelock.buildscript`` 驱动，闸门、编译、
   构建清单全在 ApeLock 内完成；编译固定走随包内置 Nuitka 4.4.1，
   脚本里不再出现 ``python -m nuitka``，目标机无需 pip install nuitka。

用法::

    from apelock.buildscript import render_bat, render_sh
    bat = render_bat(project, args, stamp="20261204_101010")
    open("build_myapp.bat", "w", encoding="gbk").write(bat)

    # 驱动也可独立运行：
    # python -m apelock.buildscript --entry app.py --product app.exe -- --onefile app.py
"""

import subprocess
import sys
import time

from apelock.packmap import sanitize_name
from apelock.packer import VERSION


def _stamp(stamp):
    return stamp or time.strftime("%Y%m%d_%H%M%S")


def _bat_quote(text):
    return '"%s"' % text


def _sh_quote(text):
    if not text:
        return "''"
    if all(c.isalnum() or c in "._-/:=+" for c in text):
        return text
    return "'" + text.replace("'", "'\\''") + "'"


def _sh_args(args):
    """Windows 专属参数 → Linux 等价/剔除。"""
    out = []
    for a in args:
        if a.startswith("--windows-console-mode="):
            continue
        if a.startswith("--windows-icon-from-ico="):
            out.append("--linux-icon=%s" % a.split("=", 1)[1])
            continue
        out.append(a)
    return out


def _driver_cmd(python, project, args, sh=False):
    """生成调用内置驱动的命令行（编译参数在 ``--`` 后原样透传）。"""
    name = sanitize_name(project.get("name"))
    product = ("./" + name) if sh else (name + ".exe")
    params = ["--entry", project.get("entry", ""),
              "--product", product, "--"]
    params.extend(_sh_args(args) if sh else list(args or ()))
    quote = _sh_quote if sh else _bat_quote
    parts = [quote(python), "-m", "apelock.buildscript"]
    parts.extend(quote(p) for p in params)
    return " ".join(parts)


def render_bat(project, args, stamp=None, python="python", pause=True):
    """渲染 Windows 构建脚本（CRLF 换行，中文应写 cp936）。"""
    name = sanitize_name(project.get("name"))
    log = "build_%s.log" % _stamp(stamp)
    out = "%s.exe" % name
    pause_line = "pause" if pause else "rem pause"

    lines = [
        "@echo off",
        "title ApeLock 一键打包 - %s" % name,
        "setlocal",
        'cd /d "%~dp0"',
        "",
        'set "LOG=%s"' % log,
        'echo [ApeLock] 打包开始 %DATE% %TIME% > "%LOG%"',
        "%s >> \"%%LOG%%\" 2>&1" % _driver_cmd(python, project, args),
        "",
        "if not errorlevel 1 goto ok",
        "goto fail",
        "",
        ":fail",
        "echo.",
        "echo ============================================",
        "echo [FAIL] 打包失败，退出码 %ERRORLEVEL%",
        'echo 日志: "%LOG%"',
        "echo 请查看日志最后 20 行定位原因；常见修复：",
        "echo   1) 运行 apelock doctor 检查内置 Nuitka / MSVC 是否就绪",
        "echo   2) 确认入口文件存在: %s" % project.get("entry", ""),
        "echo   3) 确认 pip 依赖已安装（pip install -r requirements.txt）",
        "echo ============================================",
        pause_line,
        "exit /b 1",
        "",
        ":ok",
        "echo.",
        "echo ============================================",
        "echo [OK] 打包成功",
        'echo 产物: "%%CD%%\\%s"' % out,
        'echo 日志: "%LOG%"',
        "echo ============================================",
        pause_line,
        "exit /b 0",
    ]
    return "\r\n".join(lines) + "\r\n"


def render_sh(project, args, stamp=None, python="python3"):
    """渲染 Linux/macOS 构建脚本（UTF-8，LF）。"""
    name = sanitize_name(project.get("name"))
    log = "build_%s.log" % _stamp(stamp)
    out = "./%s" % name
    cmd = _driver_cmd(python, project, args, sh=True)

    lines = [
        "#!/usr/bin/env bash",
        "# ApeLock 一键打包脚本 - %s" % name,
        "set -euo pipefail",
        'cd "$(dirname "$0")"',
        "",
        'LOG="%s"' % log,
        'echo "[ApeLock] 打包开始 $(date \'+%F %T\')" | tee "$LOG"',
        "if %s 2>&1 | tee -a \"$LOG\"; then" % cmd,
        '  echo "============================================"',
        '  echo "[OK] 打包成功"',
        '  echo "产物: %s"' % out,
        '  echo "日志: $LOG"',
        "else",
        "  rc=$?",
        '  echo "============================================"',
        '  echo "[FAIL] 打包失败，退出码 $rc"',
        '  echo "日志: $LOG"',
        '  echo "请运行 apelock doctor 检查内置 Nuitka / 编译工具链" >&2',
        "  exit 1",
        "fi",
    ]
    return "\n".join(lines) + "\n"


def run_build(nuitka_args, entry="", product=""):
    """构建脚本驱动：闸门 + 内置 Nuitka 编译 + 构建清单。

    v1.11.64：固定使用随包内置 Nuitka 4.4.1，不探测、不调用外部 Nuitka。
    返回编译退出码；vendor 缺失返回 3，版本闸门未通过返回 2。
    """
    from apelock import nuitka_tool
    from apelock._nuitka_builtin import (VENDOR_VERSION, check_vendor,
                                          nuitka_prefix)

    ok, err = check_vendor()
    if not ok:
        print("[FAIL] 内置编译后端不可用: %s" % err, file=sys.stderr)
        return 3
    try:
        gate_info = nuitka_tool.gate(version=VENDOR_VERSION)
    except Exception as e:                  # noqa: BLE001
        print("[FAIL] Nuitka 版本闸门未通过: %s" % e, file=sys.stderr)
        return 2
    cmd = nuitka_prefix() + list(nuitka_args or ())
    try:
        rc = subprocess.call(cmd)
    except OSError as e:                    # noqa: BLE001
        print("[FAIL] 无法启动内置编译器: %s" % e, file=sys.stderr)
        return 3
    if rc == 0 and product:
        try:
            manifest = nuitka_tool.build_manifest(
                backend="nuitka-buildscript",
                version=gate_info.get("version", VENDOR_VERSION),
                command=cmd,
                source=entry,
                product=product,
                apelock_version=VERSION)
            nuitka_tool.write_manifest(
                nuitka_tool.manifest_path_for(product), manifest)
        except Exception as e:              # noqa: BLE001
            print("[WARN] 构建清单写入失败: %s" % e, file=sys.stderr)
    return rc


def main(argv=None):
    """``python -m apelock.buildscript --entry ... --product ... -- <args>``。"""
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--" in argv:
        i = argv.index("--")
        head, nuitka_args = argv[:i], argv[i + 1:]
    else:
        head, nuitka_args = argv, []
    entry, product = "", ""
    k = 0
    while k < len(head):
        if head[k] == "--entry" and k + 1 < len(head):
            entry = head[k + 1]
            k += 2
        elif head[k] == "--product" and k + 1 < len(head):
            product = head[k + 1]
            k += 2
        else:
            k += 1
    return run_build(nuitka_args, entry, product)


def write_scripts(project, args, bat_path="", sh_path=""):
    """写入构建脚本：bat 用 GBK（中文 Windows cmd 兼容），sh 用 UTF-8。"""
    written = {"bat": "", "sh": ""}
    if bat_path:
        with open(bat_path, "w", encoding="gbk", errors="replace",
                  newline="") as f:
            f.write(render_bat(project, args))
        written["bat"] = bat_path
    if sh_path:
        with open(sh_path, "w", encoding="utf-8", newline="") as f:
            f.write(render_sh(project, args))
        written["sh"] = sh_path
    return written


if __name__ == "__main__":
    sys.exit(main())
