# -*- coding: utf-8 -*-
"""Nuitka 参数映射引擎（打包平台 M2，对应需求 §3）。

输入 ``DependencyScanner`` 的扫描结果与项目信息，输出确定性的
Nuitka 命令行参数列表；``validate_args`` 给出诊断项（M4 统一诊断码
前的轻量结构：{"code","severity","msg"}）。

用法::

    from apelock.depscan import DependencyScanner
    from apelock.packmap import build_nuitka_args, validate_args, project_info

    scan = DependencyScanner().scan_file("src/app.py")
    project = project_info(scan, name="myapp")
    args = build_nuitka_args(scan, project)
    for d in validate_args(args, project):
        print(d["severity"], d["code"], d["msg"])
"""

import glob
import os

# 库名 → (kind, value)
#   kind = "package" → --include-package=value
#          "module"  → --include-module=value
#          "plugin"  → --plugin-enable=value
LIB_MAP = {
    "serial": ("package", "serial"),
    "openpyxl": ("package", "openpyxl"),
    "uuid": ("module", "uuid"),
    "pandas": ("package", "pandas"),
    "numpy": ("package", "numpy"),
    "PIL": ("package", "PIL"),
    "Pillow": ("package", "PIL"),
    "requests": ("package", "requests"),
    "flask": ("package", "flask"),
    "django": ("package", "django"),
    "sqlalchemy": ("package", "sqlalchemy"),
    "yaml": ("package", "yaml"),
    "bs4": ("package", "bs4"),
    "lxml": ("package", "lxml"),
    "matplotlib": ("package", "matplotlib"),
    "scipy": ("package", "scipy"),
    "sklearn": ("package", "sklearn"),
    "cv2": ("package", "cv2"),
    "pydantic": ("package", "pydantic"),
    "click": ("package", "click"),
    "rich": ("package", "rich"),
    "loguru": ("package", "loguru"),
    "watchdog": ("package", "watchdog"),
    "zmq": ("package", "zmq"),
    "websocket": ("package", "websocket"),
    "websockets": ("package", "websockets"),
    "aiohttp": ("package", "aiohttp"),
    "httpx": ("package", "httpx"),
    "cryptography": ("package", "cryptography"),
    "nacl": ("package", "nacl"),
    "pkg_resources": ("package", "pkg_resources"),
    "pytz": ("package", "pytz"),
    "dateutil": ("package", "dateutil"),
    "tkinter": ("plugin", "tk-inter"),
}

# GUI 框架 → Nuitka 插件
GUI_PLUGINS = {
    "pyqt5": "pyqt5",
    "pyqt6": "pyqt6",
    "pyside2": "pyside2",
    "pyside6": "pyside6",
    "tkinter": "tk-inter",
}

# 标准库中 Nuitka 需要显式包含的模块（动态加载/插件机制导致静态追踪缺失）
STDLIB_INCLUDES = {
    "uuid": ("module", "uuid"),
    "sqlite3": ("package", "sqlite3"),
}

_ICON_NAMES = ("logo.ico", "favicon.ico", "app.ico", "icon.ico",
               "logo.png", "icon.png", "app.png")
_ICON_SUBDIRS = ("", "assets", "resources", "res", "static")


def sanitize_name(name):
    """输出文件名清洗：非法字符 → ``_``"""
    name = (name or "app").strip()
    for ch in '\\/:*?"<>|':
        name = name.replace(ch, "_")
    return name or "app"


def project_info(scan, name="", icon="", onefile=True, console=None,
                 root="", outdir=""):
    """由扫描结果构造项目信息字典。

    console: None=按 GUI 自动判定；True=保留控制台；False=禁用控制台。
    root: 目录扫描的工程根（用于图标搜索）；缺省取 entry 所在目录。
    outdir: Nuitka 输出目录（空=当前目录）。
    """
    entry = scan.get("entry", "")
    if os.path.isfile(entry):
        base_root = os.path.dirname(entry)
        stem = os.path.splitext(os.path.basename(entry))[0]
    else:
        base_root = entry if os.path.isdir(entry) else ""
        stem = os.path.basename(base_root.rstrip("\\/")) if base_root else ""
    info = {
        "entry": entry,
        "root": root or base_root,
        "name": sanitize_name(name or stem or "app"),
        "icon": icon or "",
        "onefile": bool(onefile),
        "console": console,
        "outdir": outdir or "",
    }
    if not info["icon"]:
        info["icon"] = find_icon(info) or ""
    return info


def find_icon(project):
    """搜索顺序：entry 目录 → 工程根 → 子目录（assets/resources/res/static）。"""
    roots = []
    entry = project.get("entry", "")
    if os.path.isfile(entry):
        roots.append(os.path.dirname(entry))
    root = project.get("root", "")
    if root and root not in roots:
        roots.append(root)
    for base in roots:
        for sub in _ICON_SUBDIRS:
            d = os.path.join(base, sub) if sub else base
            if not os.path.isdir(d):
                continue
            for fn in _ICON_NAMES:
                p = os.path.join(d, fn)
                if os.path.isfile(p):
                    return p
            for pattern in ("*.ico", "*.png"):
                hits = sorted(glob.glob(os.path.join(d, pattern)))
                if hits:
                    return hits[0]
    return ""


def is_gui(scan):
    return scan.get("pyqt") in GUI_PLUGINS


def suggest_include_flags(scan):
    """仅由扫描结果推导 include/plugin 参数（不依赖文件系统）。

    顺序：GUI 插件 → --include-package（按库名排序）→ --include-module。
    平台侧（打包中心）与 CLI 共用，保证单一事实源。
    """
    plugins = []
    framework = scan.get("pyqt")
    if framework in GUI_PLUGINS:
        plugins.append(GUI_PLUGINS[framework])
    libs = dict(scan.get("third_party") or {})
    for name in scan.get("stdlib") or []:
        if name in STDLIB_INCLUDES:
            libs.setdefault(name, True)
    include_pkg, include_mod = [], []
    for lib in sorted(libs):
        kind, value = LIB_MAP.get(lib) or STDLIB_INCLUDES.get(lib) \
            or ("package", lib)
        if kind == "plugin":
            plugins.append(value)
        elif kind == "module":
            include_mod.append(value)
        else:
            include_pkg.append(value)
    flags = []
    for p in plugins:
        flag = "--plugin-enable=%s" % p
        if flag not in flags:
            flags.append(flag)
    seen = set()
    for value in include_pkg:
        if ("package", value) in seen:
            continue
        seen.add(("package", value))
        flags.append("--include-package=%s" % value)
    for value in include_mod:
        if ("module", value) in seen:
            continue
        seen.add(("module", value))
        flags.append("--include-module=%s" % value)
    return flags


def build_nuitka_args(scan, project):
    """生成确定性的 Nuitka 参数列表（入口路径放最后）。"""
    args = []
    # 1) 构建形态
    args.append("--onefile" if project.get("onefile", True)
                else "--standalone")
    # 2) 依赖包含（插件 + package/module，顺序见 suggest_include_flags）
    args.extend(suggest_include_flags(scan))
    # 3) 编译期自动确认下载
    args.append("--assume-yes-for-downloads")
    # 4) 控制台策略
    console = project.get("console")
    if console is None:
        console = not is_gui(scan)
    args.append("--windows-console-mode=%s" % ("keep" if console else "disable"))
    # 5) 图标
    icon = project.get("icon") or ""
    if icon:
        args.append("--windows-icon-from-ico=%s" % icon)
    # 6) 输出目录/文件名 + 入口
    outdir = project.get("outdir") or ""
    if outdir:
        args.append("--output-dir=%s" % outdir)
    args.append("--output-filename=%s.exe" % sanitize_name(project.get("name")))
    args.append(project.get("entry", ""))
    return args


def validate_args(args, project):
    """参数/项目一致性检查，返回诊断项列表（code/severity/msg）。"""
    diags = []

    def _add(code, severity, msg):
        diags.append({"code": code, "severity": severity, "msg": msg})

    if "--onefile" in args and "--standalone" in args:
        _add("PARAM_FORMAT", "ERROR",
             "--onefile 与 --standalone 不能同时使用（构建形态冲突）")

    entry = project.get("entry", "")
    if not entry:
        _add("NO_ENTRY", "FATAL", "未指定入口文件（--entry 或目录扫描时无 .py）")
    elif not os.path.isfile(entry):
        _add("NO_ENTRY", "FATAL", "入口文件不存在: %s" % entry)

    seen, dups = set(), []
    for a in args:
        if a.startswith("-") and a in seen:
            dups.append(a)
        seen.add(a)
    if dups:
        _add("DUP_ARG", "INFO", "重复参数已去重: %s" % ", ".join(sorted(set(dups))))

    if entry and (" " in entry or any(ord(c) > 127 for c in entry)):
        _add("PATH_SPACE", "INFO",
             "入口路径含空格/中文，生成脚本时会自动加引号")

    icon = project.get("icon") or ""
    if icon and not os.path.isfile(icon):
        _add("ICON_NOT_FOUND", "WARNING", "图标文件不存在: %s" % icon)

    return diags
