# -*- coding: utf-8 -*-
"""旧（v1）命令注册块（S1.1：从 _main_parser.py 分层搬出）。

背景：`_main_parser.py` 1004 行预算已顶格，而 42 个旧命令的 argparse
声明全在同一个函数里。重构方案 S1.1 先把 `pack` / `package` 两个注册块
搬到本模块，验证「注册分层 + 运行时 handler 解析」模式；后续 S1.2 的 v2
命令注册在 `parser_v2.py`，旧命令保留为兼容别名。

handler 通过 `_late(name)` 在**调用时**从 `apelock.cli_pkg._main_parser`
解析，保留测试对 `mp.cmd_pack` / `mp.cmd_package` 的 monkeypatch 语义。
"""
from apelock.cli_pkg._common import VERSION, _common_args, _pack_format_args


def _late(name):
    """返回调用时从 _main_parser 取 handler 的包装函数（保留 monkeypatch）。"""
    def _run(args):
        from apelock.cli_pkg import _main_parser as mp
        return getattr(mp, name)(args)
    _run.__name__ = name
    return _run


def register_pack(sub):
    p1 = sub.add_parser("pack", help="混淆单个源码文件（.py/.java/.cs）")
    p1.add_argument("input", help="输入源码文件")
    p1.add_argument("-o", "--output",
                    help="输出文件（Python 默认 <名字>_locked.py；Java/C# 默认 locked/<原名>）")
    _pack_format_args(p1)   # v1.11.59：--format bin/py / --onefile
    _common_args(p1)
    p1.set_defaults(func=_late("cmd_pack"))


def register_package(sub):
    p8 = sub.add_parser(
        "package",
        help="一步打包：混淆后交给 PyInstaller / Nuitka / 原生启动器 / wheel")
    p8.add_argument("input", help="Python 脚本（wheel 路线为项目目录）")
    p8.add_argument("--format",
                    choices=["pyinstaller", "nuitka", "launcher", "wheel"],
                    default="pyinstaller",
                    help="打包格式（默认 pyinstaller；launcher=自研 C 启动器，"
                         "不依赖 Nuitka）")
    p8.add_argument("--output-dir", default="dist", metavar="DIR",
                    help="输出目录（默认 dist）")
    p8.add_argument("--output-name", default="",
                    help="可执行文件名（nuitka/launcher）")
    p8.add_argument("--spec", default="", metavar="FILE",
                    help="v1.11.21：只生成 PyInstaller spec 模板"
                         "（已锁定入口 + apelock_runtime datas），"
                         "跳过打包流程")
    p8.add_argument("--onefile", action="store_true",
                    help="单文件（PyInstaller/Nuitka）")
    p8.add_argument("--standalone", action="store_true",
                    help="独立目录（Nuitka）")
    p8.add_argument("--bundle-python", dest="bundle_python",
                    action="store_true",
                    help="launcher：把当前 CPython 运行时复制到 "
                         "<out>/python（默认整目录；配合 --bundle-stdlib-only "
                         "或 --bundle-exclude 裁剪；默认不复制，目标机需同 "
                         "minor 版本 Python）")
    p8.add_argument("--bundle-exclude", dest="bundle_exclude", default=[],
                    action="append", metavar="PATTERN",
                    help="launcher --bundle-python：跳过匹配的路径/目录名"
                         "（相对 Python home 的 glob，可重复），"
                         "例如 site-packages、Lib/site-packages/torch")
    p8.add_argument("--bundle-stdlib-only", dest="bundle_stdlib_only",
                    action="store_true",
                    help="launcher --bundle-python：只复制标准库，"
                         "排除 site-packages/dist-packages（最小运行时，"
                         "第三方依赖需另行随包）")
    p8.add_argument("--python-home", dest="python_home", default="",
                    metavar="DIR",
                    help="launcher：指定 Python home（默认当前解释器；"
                         "用于目标机与构建机路径不同的场景）")
    p8.add_argument("--keep-launcher-source", dest="keep_launcher_source",
                    action="store_true",
                    help="launcher：保留生成的 launcher.c（排障用）")
    p8.add_argument("--launcher-product", dest="launcher_product", default="",
                    metavar="NAME",
                    help="launcher：EXE 版本资源 ProductName"
                         "（默认输出文件名）")
    p8.add_argument("--launcher-company", dest="launcher_company", default="",
                    metavar="NAME",
                    help="launcher：EXE 版本资源 CompanyName（默认 ApeLock）")
    p8.add_argument("--launcher-description", dest="launcher_description",
                    default="", metavar="TEXT",
                    help="launcher：EXE 版本资源 FileDescription"
                         "（默认输出文件名）")
    p8.add_argument("--launcher-file-version", dest="launcher_file_version",
                    default="", metavar="VER",
                    help="launcher：EXE 版本资源版本号"
                         "（默认 ApeLock 版本，如 %s）" % VERSION)
    p8.add_argument("--launcher-copyright", dest="launcher_copyright",
                    default="", metavar="TEXT",
                    help="launcher：EXE 版本资源 LegalCopyright（可选）")
    p8.add_argument("--extra", action="append", default=[], metavar="ARG",
                    help="追加给打包工具的参数（可重复）")
    p8.add_argument("--allow-untested-nuitka", action="store_true",
                    default=False,
                    help="放行支持范围外/未实测的 Nuitka 版本（默认 fail-closed；"
                         "也可用 APELOCK_NUITKA_ALLOW_UNTESTED=1）")
    _common_args(p8)
    p8.set_defaults(func=_late("cmd_package"))


def register_legacy(sub):
    """注册已搬出的旧命令块（由 _main_parser.build_parser 调用）。"""
    register_pack(sub)
    register_package(sub)
