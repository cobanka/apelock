# -*- coding: utf-8 -*-
"""错误分级与诊断码（打包平台 M4，对应需求 §6）。

诊断码与 ``apelock.error_codes.ExitCode`` 的 PACK_* 段（40-43）对齐；
每条诊断给出：中文原因、影响范围、一键修复建议、可重试次数。

用法::

    from apelock.packdiag import parse_nuitka_error, diag_payload
    d = parse_nuitka_error(stderr_tail)
    if d:
        print(diag_payload(d)["msg"])
"""

import enum
import time

from apelock.error_codes import ExitCode


class PackDiag(enum.Enum):
    ICON_NOT_FOUND = "ICON_NOT_FOUND"
    PYQT_PLUGIN_MISSING = "PYQT_PLUGIN_MISSING"
    NETWORK_TIMEOUT = "NETWORK_TIMEOUT"
    PARAM_FORMAT = "PARAM_FORMAT"
    MISSING_LIB = "MISSING_LIB"
    SYNTAX_ERROR = "SYNTAX_ERROR"
    NO_ENTRY = "NO_ENTRY"
    NO_COMPILER = "NO_COMPILER"
    COMPILE_FAILED = "COMPILE_FAILED"


# name → (severity, 影响范围, 修复建议列表, 自动重试次数, 退出码)
DIAG_TEXT = {
    PackDiag.ICON_NOT_FOUND: (
        "INFO", "程序无自定义图标，将使用系统默认图标",
        ["确认项目根目录是否有 logo.ico / icon.ico",
         "把图标放到入口同目录或 assets/ 下，平台会自动检测",
         "不处理也可继续打包（仅外观差异）"],
        0, ExitCode.PACK_PLAN),
    PackDiag.PYQT_PLUGIN_MISSING: (
        "ERROR", "PyQt/PySide 界面无法编译或运行",
        ["确认已安装对应框架：pip install PyQt5",
         "检查 import 名与框架一致（PyQt5/PyQt6/PySide2/PySide6）",
         "重新运行 packplan 确认 GUI 框架被识别"],
        0, ExitCode.PACK_PLAN),
    PackDiag.NETWORK_TIMEOUT: (
        "WARNING", "编译组件/依赖下载失败，编译未完成",
        ["检查网络与代理设置",
         "重试打包（已自动重试 3 次）",
         "离线环境：预装 Visual C++ 运行时 / VS Build Tools 后重试"],
        3, ExitCode.PACK_COMPILE),
    PackDiag.PARAM_FORMAT: (
        "ERROR", "Nuitka 参数冲突或格式错误，编译无法开始",
        ["检查是否同时使用 --onefile 与 --standalone",
         "路径含空格/中文时确认已加引号（生成的脚本已自动处理）",
         "重新运行 packplan 生成参数"],
        0, ExitCode.PACK_PLAN),
    PackDiag.MISSING_LIB: (
        "ERROR", "第三方库缺失，产物运行时将 ImportError",
        ["pip install 缺失的库（见日志 No module named 后的名字）",
         "确认 requirements.txt 与扫描报告的第三方库一致",
         "重新运行 packplan 检查依赖清单"],
        0, ExitCode.PACK_SCAN),
    PackDiag.SYNTAX_ERROR: (
        "ERROR", "源码存在语法错误，编译中断",
        ["按日志的行号修复语法错误",
         "本地运行 python -m py_compile <文件> 复现",
         "修复后重新打包"],
        0, ExitCode.PACK_SCAN),
    PackDiag.NO_ENTRY: (
        "FATAL", "未找到入口文件，无法开始编译",
        ["确认入口文件路径存在（--entry）",
         "目录模式下确保包含 main.py 或指定入口",
         "检查文件名大小写与扩展名 .py"],
        0, ExitCode.PACK_SCAN),
    PackDiag.NO_COMPILER: (
        "FATAL", "找不到 C 编译器，编译无法开始（通常 3 秒内失败）",
        ["Windows：装 VS Build Tools 并勾选「使用 C++ 的桌面开发」（含 Windows SDK）",
         "已装但 ApeLock 没找到：设置 APELOCK_VCVARS=<vcvars64.bat 完整路径>",
         "Linux/macOS：装 gcc/clang（apt install build-essential / xcode-select --install）",
         "用 apelock doctor 查看 MSVC/SDK 探测结果"],
        0, ExitCode.PACK_COMPILE),
    PackDiag.COMPILE_FAILED: (
        "FATAL", "C 编译器/链接器缺失或编译失败，无产物",
        ["安装 Visual Studio Build Tools（勾选 C++ 生成工具）",
         "确认网络可下载 Nuitka 编译组件（或使用离线编译包）",
         "查看日志最后 20 行定位具体的编译错误"],
        0, ExitCode.PACK_COMPILE),
}

# Nuitka/编译错误关键词 → 诊断码（顺序=优先级：具体短语先于宽泛词）
_ERROR_RULES = [
    # v1.11.70：Nuitka 找不到 C 编译器时的原文（实测 Windows 上打这行后
    # **不退出**，所以要在流式输出里 fail-fast 命中它）。
    ("cannot locate suitable C compiler", PackDiag.NO_COMPILER),
    ("no suitable C compiler", PackDiag.NO_COMPILER),
    ("could not find a C compiler", PackDiag.NO_COMPILER),
    ("No module named 'PyQt5'", PackDiag.PYQT_PLUGIN_MISSING),
    ("No module named 'PyQt6'", PackDiag.PYQT_PLUGIN_MISSING),
    ("No module named 'PySide", PackDiag.PYQT_PLUGIN_MISSING),
    ("No module named", PackDiag.MISSING_LIB),
    ("Failed to download", PackDiag.NETWORK_TIMEOUT),
    ("ConnectionError", PackDiag.NETWORK_TIMEOUT),
    ("Connection refused", PackDiag.NETWORK_TIMEOUT),
    ("timed out", PackDiag.NETWORK_TIMEOUT),
    ("Temporary failure in name resolution", PackDiag.NETWORK_TIMEOUT),
    ("SyntaxError", PackDiag.SYNTAX_ERROR),
    ("invalid syntax", PackDiag.SYNTAX_ERROR),
    ("can't open file", PackDiag.NO_ENTRY),
    ("FileNotFoundError", PackDiag.NO_ENTRY),
    ("No such file or directory", PackDiag.NO_ENTRY),
    ("gcc: not found", PackDiag.COMPILE_FAILED),
    ("gcc: error", PackDiag.COMPILE_FAILED),
    ("'cl.exe' is not recognized", PackDiag.COMPILE_FAILED),
    ("cannot find -l", PackDiag.COMPILE_FAILED),
    ("linker command failed", PackDiag.COMPILE_FAILED),
    ("FATAL: Failed to add resources", PackDiag.COMPILE_FAILED),
    ("onefile payload", PackDiag.COMPILE_FAILED),
]


def diag_payload(diag):
    """诊断码 → 可读 JSON 结构（severity/影响/建议/退出码）。"""
    severity, impact, fixes, retry, code = DIAG_TEXT[diag]
    return {
        "code": diag.value,
        "severity": severity,
        "impact": impact,
        "fix": list(fixes),
        "retry": retry,
        "exit_code": int(code),
    }


def parse_nuitka_error(text):
    """从 Nuitka 输出尾部推断诊断码；无法识别返回 None。"""
    msg = (text or "")[-8000:]
    for pattern, diag in _ERROR_RULES:
        if pattern in msg:
            return diag
    if "Traceback (most recent call last)" in msg:
        return PackDiag.COMPILE_FAILED
    return None


def exit_code_for(diag):
    """诊断码 → 进程退出码（PACK_* 段）。"""
    return int(DIAG_TEXT[diag][4])


def run_with_diag(fn, diag, attempts=None, log=None):
    """执行 fn；仅对可重试诊断做指数退避重试。

    fn: 无参可调用，返回 (ok: bool, result)
    diag: 失败时的诊断码（决定重试次数）
    返回 (ok, result, used_attempts)
    """
    max_try = attempts if attempts is not None else DIAG_TEXT[diag][3]
    max_try = max(1, int(max_try))
    last = None
    for i in range(1, max_try + 1):
        ok, result = fn()
        if ok:
            return True, result, i
        last = result
        if i < max_try:
            delay = 2 ** i
            if log:
                log("诊断 %s：第 %d/%d 次失败，%ds 后重试"
                    % (diag.value, i, max_try, delay))
            time.sleep(delay)
    return False, last, max_try
