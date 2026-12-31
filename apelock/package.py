# -*- coding: utf-8 -*-
"""ApeLock 猿锁 · 一步打包（P1）

支持：

* ``pyinstaller``  先做 ApeLock 混淆，再调用 PyInstaller 生成 exe/目录，
* ``nuitka``       复用 native 的整脚本原生编译，
* ``launcher``     v1.11.58+ 自研 C 启动器：原生 EXE + ``--rt c`` 加密载荷
  （不依赖 Nuitka；默认要求目标机有同 minor CPython，
  ``--bundle-python`` 可把运行时一起复制），
* ``wheel``        对源目录逐文件混淆后用 ``python -m build`` 打 wheel。

所有路线都只使用当前平台工具链；没有预编译的跨平台 runtime。
"""

import os
import shutil
import sys
import tempfile
from .dataclasses_compat import replace

from .compat import run_proc
from .core import Options, obfuscate_source, read_source


def _pkg_timeout():
    """构建子进程超时（秒）；APELOCK_BUILD_TIMEOUT=0 表示不限（CI 慎用）。"""
    raw = os.environ.get("APELOCK_BUILD_TIMEOUT", "").strip()
    if not raw:
        return 3600.0
    try:
        val = float(raw)
    except ValueError:
        return 3600.0
    return val if val > 0 else None


_RUNTIME_BIN_SUFFIXES = (".pyd", ".so", ".dylib")
_RUNTIME_SIG_SUFFIXES = tuple(s + ".sig" for s in _RUNTIME_BIN_SUFFIXES)

# v1.11.33：wheel 输入目录里常见的构建端机密/本地产物，绝不能进入
# 分发包。copytree 的 ignore 同时匹配文件和目录名。
_WHEEL_IGNORE = (
    "__pycache__", ".git", ".svn", ".hg", ".venv", "venv", "env",
    "build", "dist", "locked", "*.egg-info",
    "salt.bin", "*.pem", "*.key", "*.lic", "*.bak", "*.bak_*", "*.bak-*",
    "*.pyc", "*.pyo", ".apelock_keys", "apelock_keys", "apelock_runtime",
)


def _runtime_staging(runtime: str, parent: str) -> str:
    """只复制可分发运行时文件到临时 staging 目录。

    PyInstaller 的 ``--add-data`` 会递归复制整个目录；直接把构建机的
    ``apelock_runtime/`` 传进去会把 ``salt.bin``、``*.bak``、``__pycache__``
    一起打进 exe（v1.11.33 修复）。此函数是唯一入口，白名单只允许
    二进制/签名/公钥/``__init__.py``。
    """
    dst = os.path.join(parent, "apelock_runtime")
    os.makedirs(dst, exist_ok=True)
    for name in sorted(os.listdir(runtime)):
        src = os.path.join(runtime, name)
        if not os.path.isfile(src):
            continue
        if not (name.endswith(_RUNTIME_BIN_SUFFIXES)
                or name.endswith(_RUNTIME_SIG_SUFFIXES)
                or name == "apelockrt.pub"
                or name == "__init__.py"):
            continue
        shutil.copy2(src, os.path.join(dst, name))
    if not os.listdir(dst):
        raise RuntimeError("apelock_runtime/ 中没有可分发的运行时二进制")
    return dst


def _find_runtime_dir(warn: bool = True) -> str:
    """定位可分发运行时目录（优先可导入包，再 cwd 回退）。

    v1.11.52：以入口脚本方式启动 CLI 时 cwd 不在 sys.path，
    ``import apelock_runtime`` 会失败；退回在当前工作目录探测
    ``apelock_runtime/``（标准构建布局）。
    v1.11.51 P1：cwd 候选必须真有运行时二进制才接受——否则可能静默
    打包陈旧/无关目录。
    """
    try:
        import apelock_runtime as _art
        d = os.path.dirname(os.path.abspath(_art.__file__))
        if _has_runtime_bins(d):
            return d
    except Exception:
        pass
    cand = os.path.join(os.getcwd(), "apelock_runtime")
    if _has_runtime_bins(cand):
        if warn:
            print("警告: apelock_runtime 不可导入，回退使用 "
                  "cwd/apelock_runtime；请确认其与当前 apelock "
                  "版本一致", file=sys.stderr)
        return cand
    return ""


def _resolve_runtime_dir(opts, warn: bool = True) -> str:
    """按 ``--use-runtime`` → ``--salt`` 派生目录 → 可导入包的顺序定位。"""
    for cand in (getattr(opts, "use_runtime", ""),
                 getattr(opts, "rt_dir", "")):
        if cand and os.path.isdir(cand) and _has_runtime_bins(cand):
            return os.path.abspath(cand)
    return _find_runtime_dir(warn=warn)


def _stage_runtime(runtime: str, parent: str) -> str:
    """重建 ``parent/apelock_runtime`` 并只复制可分发白名单文件。"""
    dst = os.path.join(parent, "apelock_runtime")
    if os.path.isdir(dst):
        shutil.rmtree(dst)
    return _runtime_staging(runtime, parent)


def _check_tool(module: str, hint: str):
    r = run_proc([sys.executable, "-c", "import %s" % module])
    if r.returncode != 0:
        raise RuntimeError("缺少 %s，请先安装：%s" % (module, hint))


def _locked_source(src_path: str, opts: Options) -> tuple:
    src = read_source(src_path)
    res = obfuscate_source(src, src_path, opts)
    return res.output, res


def _has_runtime_bins(d):
    """目录里是否真有运行时二进制（apelockrt.*.pyd|so|dylib）。

    v1.11.51 P1：cwd 回退候选必须真有运行时二进制——否则可能静默打包
    陈旧/无关目录，产出缺运行时的残缺 exe。
    v1.11.53 P4：``apelockrt.`` 前缀必须同时匹配二进制后缀——仅有
    apelockrt.pub（验签公钥）、apelockrt.h 等非二进制文件的目录不算
    “有运行时”。
    """
    try:
        for fn in os.listdir(d):
            low = fn.lower()
            if low.startswith("apelockrt.") and \
                    low.endswith(_RUNTIME_BIN_SUFFIXES):
                return True
    except OSError:
        pass
    return False


def pack_pyinstaller(src_path: str, opts: Options, *, out_dir: str = "dist",
                     onefile: bool = True, extra=()) -> dict:
    """混淆后调用 PyInstaller。

    v1.11.29：冻结后 loader 的 ``__file__`` 指向的 .py 源文件并不在磁盘上
    （脚本被编译进 PYZ），两层加壳的「文件自绑定」无法计算 H，会直接
    exit 4 使 exe 不可用。PyInstaller 路线由构建端显式关闭自绑定，退回
    单层加壳（载荷加密 + 门禁保留）；文件级完整性由外层 exe 签名承担。
    """
    opts = replace(opts, freeze=True)
    _check_tool("PyInstaller", "pip install pyinstaller")
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="apelock_pyi_")
    try:
        stem = os.path.splitext(os.path.basename(src_path))[0]
        locked = os.path.join(tmp, stem + "_locked.py")
        text, res = _locked_source(src_path, opts)
        with open(locked, "w", encoding="utf-8") as f:
            f.write(text)
        cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
               "--distpath", out_dir, "--workpath", os.path.join(tmp, "build"),
               "--specpath", tmp, "--name", stem]
        if onefile:
            cmd.append("--onefile")
        if opts.rt == "c":
            runtime = _resolve_runtime_dir(opts)
            if runtime and os.path.isdir(runtime) and \
                    _has_runtime_bins(runtime):
                # v1.11.33：先过滤到 staging，绝不把 salt.bin / *.bak /
                # __pycache__ 通过 --add-data 打进 exe。
                staged = _stage_runtime(runtime, tmp)
                cmd += ["--add-data", staged + os.pathsep + "apelock_runtime"]
            else:
                raise RuntimeError("--rt c 需要 apelock_runtime/ 目录随包分发")
        # v1.11.52：按原始源码补齐 hidden-import。加载器只明文保留部分
        # 顶层 import（--private 还会隐藏它们），PyInstaller 的静态分析
        # 看不到加密载荷里的 import，会漏掉 numpy/cv2 等运行依赖，产出
        # 一启动就 ModuleNotFoundError 的残缺 exe；这里从原始源码的
        # import 语句（含函数级）自动补齐。
        # v1.11.51 P2：源码解析失败不再静默吞掉——那会产出缺依赖的
        # 残缺 exe 且无任何提示；这里显式失败（fail-closed）。
        # 说明：stdlib import 也需要注入（载荷被加密，PyInstaller 分析
        # 不到），因此不过滤 stdlib；打包面由 PyInstaller 按实际依赖
        # 收敛。
        import ast as _ast
        try:
            _tree = _ast.parse(read_source(src_path))
        except SyntaxError as e:
            raise RuntimeError("源码存在语法错误，无法分析 import 依赖："
                               "%s（行 %s）" % (e.msg, e.lineno))
        _names = set()
        for _node in _ast.walk(_tree):
            if isinstance(_node, _ast.Import):
                for _a in _node.names:
                    _names.add(_a.name.split(".")[0])
            elif isinstance(_node, _ast.ImportFrom):
                if _node.module and _node.level == 0:
                    _names.add(_node.module.split(".")[0])
        _names.discard(stem)
        for _n in sorted(_names):
            if _n:
                cmd.append("--hidden-import=" + _n)
        for arg in extra or ():
            cmd.append(str(arg))
        cmd.append(locked)
        # v1.11.70：PyInstaller 也可能在工具链问题上挂死，统一加超时。
        r = run_proc(cmd, timeout=_pkg_timeout())
        if r.returncode != 0:
            raise RuntimeError("PyInstaller 失败（%d）：\n%s"
                               % (r.returncode, (r.stderr or r.stdout)[-3000:]))
        return {"format": "pyinstaller", "output_dir": out_dir,
                "source": src_path, "command": cmd,
                "locked_stats": res, "stdout": r.stdout, "stderr": r.stderr}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def pack_nuitka(src_path: str, opts: Options, *, out_dir: str = "dist",
                onefile: bool = False, standalone: bool = True,
                output_name: str = "", extra=(),
                allow_untested_nuitka: bool = False) -> dict:
    from .native import build_native
    info = build_native(src_path, opts, out_dir=out_dir, onefile=onefile,
                        standalone=standalone, output_name=output_name,
                        nuitka_args=extra,
                        allow_untested_nuitka=allow_untested_nuitka)
    info["format"] = "nuitka"
    return info


def _iter_py(root: str):
    skip = {"__pycache__", ".git", ".venv", "venv", "env", "build", "dist",
            "locked", "apelock_runtime"}
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in skip and not d.startswith(".")]
        for fn in files:
            if fn.endswith(".py") and fn not in ("setup.py",):
                yield os.path.join(base, fn)


def pack_launcher(src_path: str, opts: Options, *, out_dir: str = "dist",
                  output_name: str = "", bundle_python: bool = False,
                  bundle_exclude=(), bundle_stdlib_only: bool = False,
                  keep_source: bool = False, python_home: str = "",
                  version_info=None, extra=()) -> dict:
    """v1.11.58：自研 C 启动器 + 已锁定加载器（Nuitka-free）。

    产物布局（``--rt c``）::

        dist/app.exe             原生启动器（门禁/解密在 C 运行时内）
        dist/app.exe.sha256      EXE 哈希（分发校验用）
        dist/app_locked.py       已锁定加载器（``__file__``/自完整性基线）
        dist/apelock_runtime/    签名 C 运行时

    ``--rt py`` 时不复制运行时，加载器仍为纯 Python 执行。

    诚实边界：EXE 是原生的，但用户逻辑不是机器码；加载器文本以字节
    数组嵌入 EXE（可被 dump）。真正的密钥应放在外部/票据/服务端。
    ``--bundle-python`` 复制当前 CPython 运行时（可用
    ``--bundle-stdlib-only`` / ``--bundle-exclude`` 裁剪）。
    """
    from .launcher import build_launcher_exe

    if not src_path.lower().endswith(".py"):
        raise ValueError("launcher 路线只支持单个 .py 文件")
    if extra:
        raise ValueError("launcher 路线不接受 --extra（启动器无第三方打包器）")
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    if python_home:
        python_home = os.path.abspath(python_home)
        if not os.path.isdir(python_home):
            raise ValueError("--python-home 目录不存在: %s" % python_home)

    if getattr(opts, "rt", "py") == "c":
        runtime = _resolve_runtime_dir(opts)
        if not runtime:
            raise RuntimeError(
                "--rt c 需要 apelock_runtime/ 目录随包分发；请先 "
                "apelock build-runtime，或用 --use-runtime 指定预组装目录")
        _stage_runtime(runtime, out_dir)

    stem = os.path.splitext(os.path.basename(src_path))[0]
    text, res = _locked_source(src_path, opts)
    locked_name = stem + "_locked.py"
    locked_path = os.path.join(out_dir, locked_name)
    # 必须与嵌入 EXE 的文本逐字节一致：运行端会读 __file__ 做
    # CRLF 归一化后的自完整性哈希校验。
    with open(locked_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)

    exe_name = (output_name or stem) + (
        ".exe" if sys.platform == "win32" else "")
    info = build_launcher_exe(
        text, out_dir, exe_name, locked_name=locked_name,
        python_home=python_home, bundle_python=bundle_python,
        bundle_exclude=bundle_exclude,
        bundle_stdlib_only=bundle_stdlib_only,
        keep_source=keep_source, version_info=version_info)
    info.update({
        "format": "launcher", "output_dir": out_dir, "source": src_path,
        "locked_stats": res, "rt": opts.rt, "locked_file": locked_path,
    })
    return info


def pack_wheel(src_dir: str, opts: Options, *, out_dir: str = "dist",
               extra=()) -> dict:
    """复制目录 → 逐文件混淆（保留文件名）→ 构建 wheel。

    这条路线只做源码级 字节码加载器保护；不要把 ``--rt c`` 的许可证门禁
    当成 wheel 内所有模块都具备的保护。
    """
    src_dir = os.path.abspath(src_dir)
    if not os.path.isdir(src_dir):
        raise ValueError("wheel 路线的输入必须是项目目录")
    tmp = tempfile.mkdtemp(prefix="apelock_whl_")
    try:
        work = os.path.join(tmp, "src")
        shutil.copytree(src_dir, work,
                        ignore=shutil.ignore_patterns(*_WHEEL_IGNORE))
        local = Options(**{k: getattr(opts, k) for k in opts.__dataclass_fields__})
        local.lang = "python"
        local.rt = "py"
        # wheel 是归档分发：解压安装时 .py 在磁盘上，但 zipimport / PEX /
        # zipapp 会从归档内导入（__file__ 不可读）。统一关闭文件自绑定，
        # 避免同一 wheel 在不同安装方式下行为不一致。
        local.freeze = True
        local.verify = False
        local.rename_global = False
        local.license_pub = b""
        local.lic_name = ""
        local.product = ""
        local.expiry = ""
        local.bind_fp = ""
        local.keybind = False
        local.outer_key = b""
        local.outer_key_file = ""
        local.revoked_ids = ()
        local.time_source = "system"
        local.time_url = ""
        local.time_server = ""
        local.anti_vm = False
        local.anti_dump = False
        local.private = False
        local.restrict = False
        local.assert_import = False
        local.project_modules = ()
        local.sym_scans = ()
        local.sym_index = {}
        local.sym_alias = {}
        local.rename_map = {}
        local.member_map = {}
        local.cur_file = ""
        n = 0
        for path in list(_iter_py(work)):
            rel = os.path.relpath(path, work)
            text = read_source(path)
            res = obfuscate_source(text, rel, local)
            with open(path, "w", encoding="utf-8") as f:
                f.write(res.output)
            n += 1
        out_abs = os.path.abspath(out_dir)
        os.makedirs(out_abs, exist_ok=True)
        cmd = [sys.executable, "-m", "build", "--wheel",
               "--outdir", out_abs, work]
        for arg in extra or ():
            cmd.append(str(arg))
        r = run_proc(cmd, timeout=_pkg_timeout())
        if r.returncode != 0:
            # 退化到 pip wheel（有些项目没有 build 模块）
            cmd = [sys.executable, "-m", "pip", "wheel", work,
                   "--no-deps", "--no-build-isolation", "-w", out_abs]
            r = run_proc(cmd, timeout=_pkg_timeout())
        if r.returncode != 0:
            raise RuntimeError("wheel 构建失败：\n"
                               + (r.stderr or r.stdout)[-3000:])
        wheels = [os.path.join(out_abs, f) for f in os.listdir(out_abs)
                  if f.endswith(".whl")]
        return {"format": "wheel", "output_dir": out_abs,
                "source": src_dir, "modules": n, "wheels": wheels,
                "command": cmd, "stdout": r.stdout, "stderr": r.stderr}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def build_package(fmt: str, src: str, opts: Options, *, out_dir: str = "dist",
                  onefile: bool = False, standalone: bool = True,
                  output_name: str = "", extra=(),
                  bundle_python: bool = False,
                  bundle_exclude=(), bundle_stdlib_only: bool = False,
                  keep_source: bool = False,
                  python_home: str = "", version_info=None,
                  allow_untested_nuitka: bool = False) -> dict:
    fmt = (fmt or "").lower()
    if fmt == "pyinstaller":
        return pack_pyinstaller(src, opts, out_dir=out_dir, onefile=onefile,
                                extra=extra)
    if fmt == "nuitka":
        return pack_nuitka(src, opts, out_dir=out_dir, onefile=onefile,
                           standalone=standalone, output_name=output_name,
                           extra=extra,
                           allow_untested_nuitka=allow_untested_nuitka)
    if fmt == "launcher":
        return pack_launcher(src, opts, out_dir=out_dir,
                             output_name=output_name,
                             bundle_python=bundle_python,
                             bundle_exclude=bundle_exclude,
                             bundle_stdlib_only=bundle_stdlib_only,
                             keep_source=keep_source,
                             python_home=python_home,
                             version_info=version_info, extra=extra)
    if fmt == "wheel":
        return pack_wheel(src, opts, out_dir=out_dir, extra=extra)
    raise ValueError("未知打包格式: %s（可用 pyinstaller|nuitka|launcher|wheel）"
                     % fmt)
