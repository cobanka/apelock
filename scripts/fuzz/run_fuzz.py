# -*- coding: utf-8 -*-
"""C 层模糊测试驱动（v1.11.25，跨平台）。

支持两个 harness：

* ``crypto``（默认）：许可证解析 / base64 / Ed25519 / PRF 等纯函数面；
* ``vm``（``--vm``）：C-VM 字节码解释器 ``rt_vm_exec``（内嵌 CPython，
  从真实 vmenc 帧与 raw 兜底输入出发）。

自动完成：种子生成 → 找编译器（clang libFuzzer 优先 / MSVC / gcc）→
编译 harness（ASAN）→ 运行。崩溃（ASAN 报告）以非零码退出。

用法:
    python scripts/fuzz/run_fuzz.py [--vm] [--corpus DIR] [--secs 20]
                                    [--cc clang|msvc|gcc] [--keep]

本机无 clang 时 vm 走 MSVC ASAN 独立驱动；libFuzzer 由 CI（ubuntu +
clang）覆盖。vm 种子需 CPython 3.11–3.14（``compile_to_vm`` 的限制），
其他版本会自动退化为 raw 兜底语料。
"""
import glob
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

HARNESS = {
    "crypto": {
        "src": os.path.join(HERE, "fuzz_crypto.c"),
        "seed_script": os.path.join(HERE, "make_seeds.py"),
        "corpus": os.path.join(HERE, "seed_corpus"),
        "exe": "fuzz_crypto",
        "extra_inc": [os.path.join(ROOT, "mcu", "k230_firmware")],
        "python": False,
        "max_len": 70000,
    },
    "vm": {
        "src": os.path.join(HERE, "fuzz_vm.c"),
        "seed_script": os.path.join(HERE, "make_vm_seeds.py"),
        "corpus": os.path.join(HERE, "vm_seed_corpus"),
        "exe": "fuzz_vm",
        "extra_inc": [HERE],          # apelock_salt.h（fuzz 占位盐）
        "python": True,
        "max_len": 1 << 20,
    },
}


def find_msvc():
    # 注意：这台机器 glob 对 BuildTools 子目录枚举有 ACL 怪癖——
    # 显式路径模式优先（实测可用），vswhere 兜底
    pats = [
        "C:/Program Files (x86)/Microsoft Visual Studio/2022/BuildTools/"
        "VC/Tools/MSVC/*/bin/Hostx64/x64/cl.exe",
        "C:/Program Files/Microsoft Visual Studio/2022/BuildTools/"
        "VC/Tools/MSVC/*/bin/Hostx64/x64/cl.exe",
        "C:/Program Files (x86)/Microsoft Visual Studio/*/VC/Tools/MSVC/"
        "*/bin/Hostx64/x64/cl.exe",
    ]
    for pat in pats:
        hits = sorted(glob.glob(pat))
        if hits:
            return hits[-1]
    # vswhere 兜底（标准定位方式）
    vswhere = ("C:/Program Files (x86)/Microsoft Visual Studio/Installer/"
               "vswhere.exe")
    if os.path.isfile(vswhere):
        try:
            r = subprocess.run(
                [vswhere, "-latest", "-products", "*",
                 "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                 "-property", "installationPath"],
                capture_output=True, text=True, timeout=30)
            root = r.stdout.strip().splitlines()[0] if r.stdout else ""
            hits = sorted(glob.glob(
                root + "/VC/Tools/MSVC/*/bin/Hostx64/x64/cl.exe"))
            if hits:
                return hits[-1]
        except Exception:                                       # noqa: BLE001
            pass
    return None


def _msvc_env(cl):
    """cl 需要 vcvars 环境（INCLUDE/LIB）；返回带 PATH 增强的环境。"""
    vc_root = cl
    for _ in range(7):
        vc_root = os.path.dirname(vc_root)
    vcvars = os.path.join(vc_root, "Auxiliary", "Build", "vcvars64.bat")
    env = dict(os.environ)
    if os.path.isfile(vcvars):
        import tempfile
        bat = os.path.join(tempfile.gettempdir(), "_apelock_vcenv.bat")
        with open(bat, "w") as f:
            f.write('@echo off\ncall "{}" >nul 2>&1\nset\n'.format(vcvars))
        r = subprocess.run([os.environ.get("COMSPEC", "cmd"), "/c", bat],
                           capture_output=True)
        try:
            os.remove(bat)
        except OSError:
            pass
        for ln in r.stdout.decode("gbk", "replace").splitlines():
            if "=" in ln and not ln.startswith("="):
                k, _, v = ln.partition("=")
                env[k] = v
    # ASAN 运行时 DLL + Python DLL 搜索路径（Windows 环境变量名大小写
    # 不敏感，先删旧键再写，避免同时存在 PATH/Path 两个键）
    for k in [k for k in env if k.lower() == "path"]:
        del env[k]
    env["PATH"] = (os.path.dirname(cl) + os.pathsep +
                   sys.base_prefix + os.pathsep + os.environ.get("PATH", ""))
    env.setdefault("ASAN_OPTIONS", "detect_leaks=0:abort_on_error=1")
    return env


def _norm_includes(parts):
    """把 ``python3-config --includes`` 的 ``-I`` 前缀去掉。

    调用方（``_clang_flags``/``_build_and_run_gcc``）会再拼 ``-I``；
    若这里保留前缀会在 POSIX 上得到 ``-I-I/usr/include/...``，导致
    vm harness 找不到 ``Python.h``（v1.11.27 修复）。
    """
    return [x[2:] if x.startswith("-I") else x for x in parts]


def _python_link_flags():
    """当前解释器的 Python.h 目录与链接参数（vm harness 需要）。"""
    import sysconfig
    inc = sysconfig.get_paths().get("include")
    win = sys.platform == "win32"
    if win:
        libdir = os.path.join(sys.base_prefix, "libs")
        lib = "python%d%d.lib" % sys.version_info[:2]
        return [inc], ["/LIBPATH:" + libdir, lib]
    # POSIX：优先 python3-config（含 --embed 的完整依赖）
    cfg = shutil.which("python3-config") or shutil.which("python-config")
    if cfg:
        try:
            got = subprocess.run([cfg, "--includes"], capture_output=True,
                                 text=True, timeout=30)
            ldf = subprocess.run([cfg, "--ldflags", "--embed"],
                                 capture_output=True, text=True, timeout=30)
            if got.returncode == 0 and ldf.returncode == 0:
                # 统一返回**裸目录**：调用方会再拼 -I。
                return (_norm_includes(got.stdout.split()),
                        ldf.stdout.split())
        except Exception:                                       # noqa: BLE001
            pass
    libdir = sysconfig.get_config_var("LIBDIR")
    version = sysconfig.get_config_var("LDVERSION") or (
        "%d.%d" % sys.version_info[:2])
    flags = []
    if libdir:
        flags += ["-L" + libdir, "-Wl,-rpath," + libdir]
    flags += ["-lpython" + version, "-lpthread", "-ldl", "-lutil", "-lm"]
    return ([inc] if inc else []), flags


def _asan_env():
    """子进程 ASAN 环境：关闭 LSan（CPython 常驻分配会误报泄漏）。"""
    env = dict(os.environ)
    opts = env.get("ASAN_OPTIONS", "")
    if "detect_leaks" not in opts:
        env["ASAN_OPTIONS"] = (opts + ":" if opts else "") + "detect_leaks=0"
    return env


def _build_and_run_msvc(cfg, corpus, secs):
    cl = find_msvc()
    if not cl:
        return None
    env = _msvc_env(cl)
    exe = os.path.join(HERE, cfg["exe"] + "_sa.exe")
    print("[MSVC ASAN 独立驱动]")
    cmd = [cl, "/nologo", "/Zi", "/utf-8", "/fsanitize=address"]
    for d in cfg["extra_inc"]:
        cmd.append("/I" + d)
    link = []
    if cfg["python"]:
        incs, link = _python_link_flags()
        cmd += ["/I" + d for d in incs]
    cmd += [cfg["src"], "/Fe:" + exe]
    if link:
        cmd += ["/link"] + link
    r = subprocess.run(cmd, capture_output=True, env=env)
    out = (r.stdout + r.stderr).decode("gbk", "replace")
    if r.returncode != 0:
        print(out[-2000:])
        return r.returncode
    return subprocess.run([exe, corpus], env=env).returncode


def _clang_flags(cfg):
    flags = ["-g", "-O1"]
    for d in cfg["extra_inc"]:
        flags.append("-I" + d)
    if cfg["python"]:
        incs, link = _python_link_flags()
        flags += ["-I" + d for d in incs]
        return flags, link
    return flags, []


def _build_and_run_clang(cfg, corpus, secs):
    if not shutil.which("clang"):
        return None
    flags, link = _clang_flags(cfg)
    exe = os.path.join(HERE, cfg["exe"] + "_lf")
    print("[clang libFuzzer + ASAN]")
    cmd = (["clang"] + flags + ["-fsanitize=fuzzer,address",
                                "-D__LIBFUZZER__", cfg["src"], "-o", exe]
           + link)
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print((r.stdout + r.stderr)[-2000:])
        return r.returncode
    # 输出语料写到临时目录，种子目录只读——避免 libFuzzer 把演化出的
    # SHA1 条目写进已入库的 seed_corpus/（v1.11.27）。
    work = tempfile.mkdtemp(prefix="apelock_fuzz_")
    try:
        return subprocess.run(
            [exe, work, corpus, "-max_total_time=%d" % secs,
             "-max_len=%d" % cfg["max_len"],
             "-print_final_stats=1"], env=_asan_env()).returncode
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _build_and_run_gcc(cfg, corpus, secs):
    if not shutil.which("gcc"):
        return None
    flags, link = _clang_flags(cfg)
    exe = os.path.join(HERE, cfg["exe"] + "_sa")
    print("[gcc ASAN 独立驱动]")
    cmd = ["gcc"] + flags + ["-fsanitize=address", cfg["src"], "-o", exe] + link
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print((r.stdout + r.stderr)[-2000:])
        return r.returncode
    # CPython 嵌入式解释器即使 Py_FinalizeEx 也会留下内部常驻分配，
    # 关闭 LSan 避免把解释器泄漏误报为 VM 缺陷（v1.11.27）。
    return subprocess.run([exe, corpus], env=_asan_env()).returncode


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--vm", action="store_true",
                    help="模糊测试 C-VM 解释器（默认：crypto 纯函数面）")
    ap.add_argument("--corpus", default="",
                    help="语料目录（默认按 harness 选 seed_corpus/"
                         "vm_seed_corpus）")
    ap.add_argument("--secs", type=int, default=20)
    ap.add_argument("--cc", choices=["auto", "clang", "msvc", "gcc"],
                    default="auto")
    ap.add_argument("--keep", action="store_true",
                    help="保留语料（默认跑完即删，避免入库）")
    a = ap.parse_args()

    name = "vm" if a.vm else "crypto"
    cfg = HARNESS[name]
    corpus = a.corpus or cfg["corpus"]
    generated = False
    if not os.path.isdir(corpus) or not os.listdir(corpus):
        subprocess.run([sys.executable, cfg["seed_script"], corpus],
                       check=True)
        generated = True

    try:
        for fn in (_build_and_run_clang, _build_and_run_msvc,
                   _build_and_run_gcc):
            if a.cc not in ("auto", fn.__name__.split("_")[-1]):
                continue
            rc = fn(cfg, corpus, a.secs)
            if rc is not None:
                return rc
        print("错误: 未找到可用编译器（clang/msvc/gcc）")
        return 2
    finally:
        if generated and not a.keep and corpus.startswith(HERE):
            shutil.rmtree(corpus, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
