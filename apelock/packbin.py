# -*- coding: utf-8 -*-
"""``pack --rt c --format bin`` 内置编译链路。

把已锁定加载器（C 运行时门禁存根）连同 ``apelock_runtime/`` 一起交给
内置 Nuitka 4.4.1 编译成原生 EXE；目标机无需 Python、无需 pip install nuitka。

门禁完整性：存根内嵌 pubkey/签名/密文，运行时从 ``__file__`` 同目录或
``apelock_runtime`` 包位置定位 pyd（见 ``rt.py::_apRtLocate``）。因此
``--include-data-dir`` 必须把 runtime 目录放到 EXE 的解压/同目录。
"""

import os
import shutil
import tempfile

from .compat import ProcFailFast, ProcTimeout, run_proc
from .native import (_NUITKA_FAIL_FAST, _assume_downloads_flag, _build_timeout,
                     _nuitka_diag, _sha256_sidecar)

__all__ = ["build_bin"]


def _find_bin_product(out_dir, exe_name, onefile):
    """定位编译产物。

    v1.11.70：``--no-onefile`` 时 Nuitka 用**脚本 stem** 命名 .dist 目录
    （``o_locked.dist``），而 ``--output-filename`` 只改 EXE 名（``o.exe``）。
    旧代码委托 ``_native_product(out_dir, stem, ..., exe_name)``，它把
    ``o.exe`` 当 stem 去找 ``o.exe.dist/o.exe``，必然找不到 → 明明编译
    成功却报「未找到 EXE 产物」。
    """
    direct = os.path.join(out_dir, exe_name)
    if os.path.isfile(direct):
        return direct
    if onefile:
        return ""
    try:
        names = sorted(os.listdir(out_dir))
    except OSError:
        return ""
    for name in names:
        cand = os.path.join(out_dir, name, exe_name)
        if name.endswith(".dist") and os.path.isfile(cand):
            return cand
    return ""


def _has_runtime_bin(path):
    """目录里是否有可用的 apelockrt 二进制（ABI 感知）。

    v1.11.63：``build-runtime`` 只产出**带 ABI 后缀**的文件名
    （``apelockrt.cp313-win_amd64.pyd`` /
    ``apelockrt.cpython-313-aarch64-linux-gnu.so``）。旧检查写死
    ``apelockrt.pyd``，于是全新构建的运行时被判成「缺失」，
    ``--format bin`` 直接报「内置编译需要 C 运行时」——功能整体不可用，
    而运行端 ``rt._apRtLocate`` 本来就是 ABI 感知的（两侧不一致）。
    这里与运行端对齐：优先当前解释器 ABI，其余任一可用即可。
    """
    try:
        names = os.listdir(path)
    except OSError:
        return False
    bins = [n for n in names
            if n.startswith("apelockrt")
            and n.endswith((".pyd", ".so", ".dylib"))]
    if not bins:
        return False
    try:
        import importlib.machinery
        ext = importlib.machinery.EXTENSION_SUFFIXES[0]
    except Exception:                                     # noqa: BLE001
        ext = ""
    return any(ext and n.endswith(ext) for n in bins) or bool(bins)


def _runtime_dir(opts):
    """取构建端可用的 C 运行时目录（--use-runtime 或自动探测）。"""
    ur = getattr(opts, "use_runtime", "") or ""
    candidates = [ur, getattr(opts, "rt_dir", ""), "apelock_runtime"]
    for p in candidates:
        if p and os.path.isdir(p) and _has_runtime_bin(p):
            return os.path.abspath(p)
    return ""


def abi_mismatch_warning(rt_dir):
    """运行时目录缺**当前解释器 ABI** 的二进制时返回告警文案，否则空串。

    v1.11.66：``_has_runtime_bin`` 接受任意 ABI（跨架构预组装目录是合法
    用法），但 ``--format bin`` 用**当前**解释器编译，产物只会加载同 ABI
    的 pyd。缺同 ABI 二进制时构建照样能过，端机却报「缺少 apelock_runtime
    运行包」——报错点离病因很远。这里在构建期把话说清楚。
    """
    try:
        import importlib.machinery
        import sysconfig
        ext = (sysconfig.get_config_var("EXT_SUFFIX")
               or importlib.machinery.EXTENSION_SUFFIXES[0])
        names = os.listdir(rt_dir)
    except Exception:                                     # noqa: BLE001
        return ""
    bins = [n for n in names
            if n.startswith("apelockrt")
            and n.endswith((".pyd", ".so", ".dylib"))]
    if not bins or any(n.endswith(ext) for n in bins):
        return ""
    return ("运行时目录没有当前解释器 ABI 的二进制（需要 apelockrt%s，"
            "现有：%s）。产物在目标机将无法加载——请在本机执行 "
            "apelock build-runtime。" % (ext, ", ".join(sorted(bins))))


def _platform_specs(opts):
    """``--platform`` 规整成列表（``opts.platform`` 是逗号分隔串）。"""
    raw = getattr(opts, "platform", "") or ""
    return [x.strip() for x in str(raw).split(",") if x.strip()]


def _copy_runtime(src, dst_root, specs=None, rt_name="apelock_runtime"):
    """复制运行时到临时构建目录，剔除构建端私密材料（同 cmd_pack 策略）。

    v1.11.67：给了 ``specs``（--platform）时只保留目标 ABI 的二进制——
    onefile EXE 里塞进其它平台的 .pyd 既增大体积又误导排障。
    v1.11.69：``rt_name`` 为 ``--runtime-name``——目录名必须与存根里的
    ``from <name> import apelockrt`` 一致，否则端机 import 失败。
    返回复制后的目录路径（调用方要拿它做 ``--include-data-dir``）。
    """
    from .targetplat import copy_runtime
    dst = os.path.join(dst_root, rt_name)
    copy_runtime(src, dst, specs)
    return dst


def build_bin(stub_text, out_path, opts, *, onefile=True, quiet=False,
              extra_data=None):
    """编译存根为原生 EXE。

    :param stub_text: ``obfuscate_source()`` 产出的加载器源码
    :param out_path: 用户期望的输出路径（.py 或 .exe 后缀均可）
    :param opts: 构建选项（含 rt_dir / use_runtime）
    :param onefile: True=单文件 EXE；False=目录分发（EXE + apelock_runtime/）
    :param extra_data: 额外内嵌的 ``(src_path, dest_rel)`` 列表。
        BCC 产物（``_apelock_bcc.py`` + ``<fn>_bcc*.pyd``）经此放入 EXE 根，
        使 stub 的 ``sys.path`` 查找（``importlib.import_module``）在端机可用。
    :return: dict（exe / output_dir / command / sha256 / runtime）
    """
    from ._nuitka_builtin import nuitka_prefix
    from .msvc_env import ensure_msvc_env

    rt_src = _runtime_dir(opts)
    if not rt_src:
        raise RuntimeError(
            "内置编译需要 C 运行时：先运行 apelock build-runtime，"
            "或用 --use-runtime 指定预组装运行时目录")
    _specs = _platform_specs(opts)
    # v1.11.67：显式指定了目标平台时，先 fail-closed 校验该 ABI 是否在
    # 目录里——不再提示「当前解释器 ABI 不匹配」（那是没声明目标时的
    # 诊断；声明了跨平台目标后它只是噪音）。
    from .targetplat import select as _select_platform
    if _specs:
        _select_platform(rt_src, _specs)
    else:
        _abi_warn = abi_mismatch_warning(rt_src)
        if _abi_warn and not quiet:
            print("⚠️  " + _abi_warn)

    out_path = os.path.abspath(out_path)
    out_dir = os.path.dirname(out_path)
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(out_path))[0]
    # 用户给 .py 后缀时仍产出 .exe（格式由 --format bin 决定）
    exe_name = stem + (".exe" if os.name == "nt" else ".bin")
    tmp = tempfile.mkdtemp(prefix="apelock_packbin_")
    try:
        stub_path = os.path.join(tmp, stem + "_locked.py")
        with open(stub_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(stub_text)
        _rt_name = getattr(opts, "runtime_name", "") or "apelock_runtime"
        rt_tmp = _copy_runtime(rt_src, tmp, _specs, _rt_name)

        cmd = nuitka_prefix()
        cmd += _assume_downloads_flag()
        cmd += ["--remove-output", "--output-dir=" + out_dir]
        if onefile:
            cmd += ["--onefile", "--standalone"]
        else:
            cmd += ["--standalone"]
        cmd += ["--output-filename=" + exe_name]
        cmd += ["--include-data-dir=%s=%s" % (rt_tmp, _rt_name)]
        # P1-1：BCC 产物（_apelock_bcc.py + <fn>_bcc*.pyd/.so）必须随 EXE
        # 分发，否则载荷里的 `from _apelock_bcc import <fn>` 在端机失败。
        # Nuitka 的 --include-data-file=SRC=DEST 把文件放到 EXE 根
        # （onefile 解压目录 / standalone EXE 同目录），正是 stub 的
        # sys.path 查找位置。
        for src, dest in (extra_data or []):
            if not src or not os.path.isfile(src):
                raise RuntimeError("BCC 产物缺失，无法内嵌: %s" % src)
            cmd.append("--include-data-file=%s=%s" % (src, dest))
        cmd.append(stub_path)

        env = ensure_msvc_env()
        # Nuitka 以临时目录为主脚本目录；把原运行时目录加入 PYTHONPATH
        # 以便 import apelock_runtime 的兜底路径可用。
        prev = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (tmp + (os.pathsep + prev if prev else ""))

        # v1.11.70：统一超时 + FATAL fail-fast。此前只有 timeout=1800，
        # Nuitka 打完 FATAL 不求值退出时管道不 EOF，1800s 内一直挂死。
        try:
            r = run_proc(cmd, env=env, timeout=_build_timeout(),
                         fail_fast=_NUITKA_FAIL_FAST)
        except ProcFailFast as e:
            raise RuntimeError(_nuitka_diag(
                "内置编译", e.tail(), e.line))
        except ProcTimeout as e:
            raise RuntimeError(
                "内置编译超时（>%ss），已终止整棵进程树。\n--- 输出尾部 ---\n%s"
                % (e.timeout, (e.tail() or "（无输出）").strip()))
        if r.returncode != 0:
            tail = (r.stderr or r.stdout or "")[-3000:]
            raise RuntimeError(_nuitka_diag(
                "内置编译", tail, "退出码 %d" % r.returncode))
        product = _find_bin_product(out_dir, exe_name, onefile)
        if not product:
            raise RuntimeError("编译成功但未找到 EXE 产物（目录: %s）" % out_dir)
        # P3-1：standalone 目录模式下运行时须落在 EXE 同目录，否则端机
        # 的 _apRtLocate 按 __file__ 同目录查找会失败。onefile 下 runtime
        # 在 EXE 内解压，路径由 Nuitka 管理，此处不校验磁盘目录。
        if not onefile:
            # v1.11.70：--include-data-dir 落点是 .dist 目录（EXE 同目录），
            # 不是 --output-dir 指定的父目录。此前按 out_dir 找，永远找不到。
            rt_landed = os.path.join(os.path.dirname(product), _rt_name)
            pyds = ([f for f in os.listdir(rt_landed)
                     if f.startswith("apelockrt.") and f.endswith(
                         (".pyd", ".so", ".dylib"))]
                    if os.path.isdir(rt_landed) else [])
            if not pyds:
                raise RuntimeError(
                    "standalone 编译成功但 EXE 同目录缺 %s/*.pyd；"
                    "C 运行时门禁在端机将不可用（目录: %s）"
                    % (_rt_name, rt_landed))
        sha = _sha256_sidecar(product)
        if not quiet:
            print("   " + "二进制: " + product)
            print("   " + "运行时: " + rt_tmp + "（已内嵌）")
        return {"exe": product, "output_dir": out_dir, "command": cmd,
                "sha256": sha, "runtime": rt_src, "onefile": onefile}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
