# -*- coding: utf-8 -*-
"""通用依赖扫描器（打包平台 M1，对应需求 §2）。

非侵入式：只做 AST 静态分析，不执行被扫描代码。
语法错误的文件退化为正则关键词扫描（``files[i]["ok"] = False``），
不中断整体扫描。扫描结果供 ``apelock.packmap`` 生成 Nuitka 参数。

用法::

    from apelock.depscan import DependencyScanner
    sc = DependencyScanner()
    info = sc.scan_file(r"src\\\\app.py")   # 或 sc.scan_dir("src/")
    print(sc.get_report())
    print(info["third_party"])

返回结构（稳定契约）::

    {
      "entry": 入口/根目录,
      "pyqt": "pyqt5"|"pyqt6"|"pyside2"|"pyside6"|"tkinter"|None,
      "third_party": {"serial": True, ...},
      "stdlib": ["os", "sys", ...],
      "dynamic": ["numpy", ...],          # 动态导入（需人工确认）
      "files": [{"path": ..., "ok": True|False}],
    }
"""

import ast
import os
import re
import sys

# GUI 框架归一表：import 名(小写) → 框架标识
GUI_FRAMEWORKS = {
    "pyqt5": "pyqt5",
    "pyqt6": "pyqt6",
    "pyside2": "pyside2",
    "pyside6": "pyside6",
    "pyqt": "pyqt5",
    "pyside": "pyside6",
    "tkinter": "tkinter",
}

# 目录扫描跳过的目录
SKIP_DIRS = {
    ".git", ".hg", ".svn", "__pycache__", ".venv", "venv", "env",
    "build", "dist", ".tox", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", "node_modules", ".idea", ".vscode",
}

# Python < 3.10 无 sys.stdlib_module_names，静态表兜底
_LEGACY_STDLIB = {
    "__future__", "_thread", "abc", "argparse", "array", "ast", "asyncio",
    "atexit", "base64", "binascii", "bisect", "builtins", "bz2", "calendar",
    "cmath", "cmd", "codecs", "collections", "colorsys", "concurrent",
    "configparser", "contextlib", "copy", "csv", "ctypes", "curses",
    "dataclasses", "datetime", "decimal", "difflib", "dis", "doctest",
    "email", "encodings", "enum", "errno", "faulthandler", "fcntl",
    "filecmp", "fileinput", "fnmatch", "fractions", "ftplib", "functools",
    "gc", "getopt", "getpass", "gettext", "glob", "graphlib", "grp",
    "gzip", "hashlib", "heapq", "hmac", "html", "http", "imaplib",
    "imghdr", "importlib", "inspect", "io", "ipaddress", "itertools",
    "json", "keyword", "linecache", "locale", "logging", "lzma", "mailbox",
    "marshal", "math", "mimetypes", "mmap", "multiprocessing", "netrc",
    "numbers", "operator", "optparse", "os", "pathlib", "pdb", "pickle",
    "pipes", "pkgutil", "platform", "plistlib", "poplib", "pprint",
    "profile", "pty", "pwd", "py_compile", "queue", "quopri", "random",
    "re", "readline", "reprlib", "resource", "rlcompleter", "runpy",
    "sched", "secrets", "select", "selectors", "shelve", "shlex", "shutil",
    "signal", "site", "smtplib", "sndhdr", "socket", "socketserver",
    "sqlite3", "ssl", "stat", "statistics", "string", "stringprep",
    "struct", "subprocess", "sunau", "symtable", "sys", "sysconfig",
    "syslog", "tabnanny", "tarfile", "telnetlib", "tempfile", "termios",
    "textwrap", "threading", "time", "timeit", "tkinter", "token",
    "tokenize", "trace", "traceback", "tracemalloc", "tty", "turtle",
    "types", "typing", "unicodedata", "unittest", "urllib", "uuid", "venv",
    "warnings", "wave", "weakref", "webbrowser", "wsgiref", "xml",
    "xmlrpc", "zipapp", "zipfile", "zipimport", "zlib", "zoneinfo",
}

_DYN_PATTERNS = (
    re.compile(r"import_module\s*\(\s*['\"]([\w.]+)['\"]"),
    re.compile(r"__import__\s*\(\s*['\"]([\w.]+)['\"]"),
    re.compile(r"exec\s*\(\s*['\"]\s*import\s+([\w.]+)['\"]"),
)

_FALLBACK_IMPORT = re.compile(
    r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))", re.M)


class DependencyScanner:
    """通用依赖扫描器（无项目硬编码）。"""

    def __init__(self, stdlib=None):
        if stdlib is not None:
            self.stdlib = set(stdlib)
        elif hasattr(sys, "stdlib_module_names"):
            self.stdlib = set(sys.stdlib_module_names)
        else:                       # Python 3.9 兜底
            self.stdlib = set(_LEGACY_STDLIB)
        self.reset()

    # ---------------- 公共 API ----------------
    def reset(self):
        self.entry = ""
        self.pyqt = None
        self._third = {}
        self._stdlib = set()
        self._dynamic = []
        self._files = []

    def scan_file(self, path):
        """扫描单个 .py 文件，返回结果字典。"""
        self.reset()
        self.entry = os.path.abspath(path)
        self._scan_one(self.entry)
        return self.to_dict()

    def scan_dir(self, root, entry=""):
        """扫描目录下全部 .py（跳过 SKIP_DIRS），结果聚合。"""
        self.reset()
        root = os.path.abspath(root)
        self.entry = os.path.abspath(entry) if entry else root
        for path in self._iter_py(root):
            self._scan_one(path)
        return self.to_dict()

    def scan(self, path, entry=""):
        """便捷入口：文件或目录自动分派。"""
        if os.path.isdir(path):
            return self.scan_dir(path, entry=entry)
        return self.scan_file(path)

    def scan_sources(self, sources, entry=""):
        """扫描内存中的源码字典（{相对路径: 文本}），如平台侧 job 文件。

        非 .py 键跳过；单文件解析失败走正则兜底，不中断。
        """
        self.reset()
        self.entry = entry
        for name in sorted(sources):
            if not str(name).lower().endswith(".py"):
                continue
            text = sources[name]
            if isinstance(text, bytes):
                text = text.decode("utf-8", "replace")
            ok = True
            try:
                tree = ast.parse(text, filename=str(name))
            except SyntaxError:
                ok = False
                self._faulty_scan(text)
            else:
                self._ast_scan(tree)
            self._scan_dynamic(text)
            self._files.append({"path": str(name), "ok": ok})
        return self.to_dict()

    def get_report(self):
        """中文文本报告（供 CLI 直接打印）。"""
        lines = [
            "=" * 56,
            "ApeLock 依赖扫描报告",
            "=" * 56,
            "入口/根目录: %s" % (self.entry or "-"),
            "扫描文件: %d 个（失败 %d 个）"
            % (len(self._files),
               sum(1 for f in self._files if not f["ok"])),
            "GUI 框架: %s" % (self.pyqt or "无"),
            "第三方库: %d 个" % len(self._third),
        ]
        for name in sorted(self._third):
            lines.append("  - %s" % name)
        if self._dynamic:
            lines.append("动态导入（需人工确认）: %s"
                         % ", ".join(self._dynamic))
        bad = [f["path"] for f in self._files if not f["ok"]]
        if bad:
            lines.append("语法错误文件（已用正则兜底）:")
            for path in bad:
                lines.append("  ! %s" % path)
        lines.append("标准库: %d 个" % len(self._stdlib))
        lines.append("=" * 56)
        return "\n".join(lines)

    def to_dict(self):
        return {
            "entry": self.entry,
            "pyqt": self.pyqt,
            "third_party": dict(sorted(self._third.items())),
            "stdlib": sorted(self._stdlib),
            "dynamic": list(self._dynamic),
            "files": list(self._files),
        }

    # ---------------- 内部实现 ----------------
    def _iter_py(self, root):
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            for fn in sorted(filenames):
                if fn.endswith(".py"):
                    yield os.path.join(dirpath, fn)

    def _scan_one(self, path):
        ok = True
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            self._files.append({"path": path, "ok": False})
            return
        try:
            tree = ast.parse(text, filename=path)
        except SyntaxError:
            ok = False
            self._faulty_scan(text)
        else:
            self._ast_scan(tree)
        self._scan_dynamic(text)
        self._files.append({"path": path, "ok": ok})

    def _ast_scan(self, tree):
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self._classify(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.level:          # 相对导入 → 本地包，不计依赖
                    continue
                if node.module:
                    self._classify(node.module.split(".")[0])

    def _classify(self, name):
        if not name:
            return
        low = name.lower()
        if low in GUI_FRAMEWORKS:
            self.pyqt = self.pyqt or GUI_FRAMEWORKS[low]
            return
        if name in self.stdlib:
            self._stdlib.add(name)
            return
        self._third[name] = True

    def _faulty_scan(self, text):
        """语法错误兜底：正则找 import 关键词。"""
        low = text.lower()
        for alias, key in (("pyqt5", "pyqt5"), ("pyqt6", "pyqt6"),
                           ("pyside2", "pyside2"), ("pyside6", "pyside6")):
            if ("import " + alias) in low or ("from " + alias) in low:
                self.pyqt = self.pyqt or key
        for m in _FALLBACK_IMPORT.finditer(text):
            name = (m.group(1) or m.group(2) or "").split(".")[0]
            if name:
                self._classify(name)

    def _scan_dynamic(self, text):
        found = []
        for pat in _DYN_PATTERNS:
            for m in pat.finditer(text):
                top = m.group(1).split(".")[0]
                if top and top not in found and top not in self.stdlib:
                    found.append(top)
        for name in found:
            if name not in self._third:
                self._third[name] = True
                self._dynamic.append(name)
