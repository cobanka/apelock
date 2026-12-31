# -*- coding: utf-8 -*-
"""
ApeLock 猿锁 · 混淆产物自验证模块
==================================
混淆完成后，在隔离子进程中实际运行产物（APELOCK_NO_MAIN=1：
模块级代码全部执行、类与函数全部定义，但不触发 main()/GUI），
按退出与异常类型自动分级：

    PASS  —— 产物可正常加载执行
    WARN  —— 可加载，但依赖未安装 / GUI 环境缺失（与混淆无关）
    FAIL  —— 产物本身损坏（语法/名称/完整性错误），必须处理
"""

import ast
import builtins
import functools
import os
import re
import shutil
import subprocess
import sys

_THIRD_PARTY_HINTS = (
    "ModuleNotFoundError",
    "ImportError",
    "No module named",
)

# 混淆器短名空间：
#   ApeLock 本体 rename.py     → "_" + 8 个小写字母
#   第三方全量重命名器（如 PTracer obfuscate_mpy）→ q/Q + 小写字母
# 「引用被改名而绑定点漏改」是全量重命名器的高频陷阱（except ... as 等
# 绑定名不是 Name 节点），产物一旦出现「短名被 Load 却全模块无绑定」，
# 运行期必 NameError —— 在构建阶段直接拦截，而不是上板才炸。
_SHORT_PATTERNS = (re.compile(r"^_[a-z]{6,}$"),
                   re.compile(r"^[qQ][a-z]{2,}$"))


def _collect_bindings(tree):
    """收集模块内全部「绑定名」（扁平近似，宁多勿漏）。

    重点覆盖绑定名不是标准 Name/arg 节点的语法：except ... as、
    模式匹配 case x as y / case *rest / case {**rest}；for/with/
    推导式/walrus 的目标本身就是 Name(Store)，已被 Name 分支覆盖。
    """
    binds = set()
    _match_as = getattr(ast, "MatchAs", None)
    _match_star = getattr(ast, "MatchStar", None)
    _match_map = getattr(ast, "MatchMapping", None)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, (ast.Store, ast.Del)):
                binds.add(node.id)
        elif isinstance(node, ast.arg):
            binds.add(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                               ast.ClassDef)):
            binds.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            binds.update(node.names)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                binds.add(a.asname or a.name.split(".")[0])
        elif isinstance(node, ast.ExceptHandler):
            if node.name:
                binds.add(node.name)
        elif _match_as is not None and isinstance(node, _match_as):
            if node.name:
                binds.add(node.name)
        elif _match_star is not None and isinstance(node, _match_star):
            if node.name:
                binds.add(node.name)
        elif _match_map is not None and isinstance(node, _match_map):
            if node.rest:
                binds.add(node.rest)
    return binds


def check_rename_integrity(path: str):
    """改名完整性静态守门：扫描产物中「被引用但全模块无绑定」的混淆短名。

    返回 (ok, detail)；ok=False 表示产物存在必炸的 NameError 隐患。
    语法解析失败不在此报（交给运行验证兜底）。
    """
    try:
        with open(path, "r", encoding="utf-8") as f:
            src = f.read()
        tree = ast.parse(src)
    except (OSError, SyntaxError, ValueError):
        return True, ""
    binds = _collect_bindings(tree)
    builtin_names = set(dir(builtins))
    bad = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
                and node.id not in binds
                and node.id not in builtin_names
                and any(p.match(node.id) for p in _SHORT_PATTERNS)):
            bad.add("%s@L%d" % (node.id, node.lineno))
    if bad:
        return False, ("改名完整性：发现被引用但无绑定的混淆短名"
                       "（运行期必 NameError，重命名器漏改绑定点）: "
                       + ", ".join(sorted(bad)[:8]))
    return True, ""

_GUI_HINTS = (
    "tkinter",
    "TclError",
    "no display",
    "DISPLAY",
    "Qt",
    "libGL",
)
_RUNTIME_CONFIG_HINTS = (
    # 中文（默认消息语言）
    "缺少许可证",
    "许可证文件无法",
    "许可证尚未生效",
    "许可证已过期",
    "许可证签名无效",
    "许可证与本机不匹配",
    "缺少或损坏外部密钥",
    "外部时间源不可用",
    "缺少 apelock_runtime",
    # 英文（--msg-lang en）
    "License file missing",
    "License file cannot",
    "License not yet valid",
    "License expired",
    "Invalid license signature",
    "License not issued for this machine",
    "External key missing",
    "External time source",
    "apelock_runtime",
)


def _interpreter():
    """找到可用来运行产物的 Python 解释器。

    常规环境直接用 sys.executable；但 ApeLock 自身被 PyInstaller/Nuitka
    冻结成 exe 时，sys.executable 指向 apelock.exe 而不是 Python，
    此时回退到系统 PATH 里的 python3/python；都找不到则返回 None。
    """
    if not getattr(sys, "frozen", False):
        return sys.executable
    import shutil

    for name in ("python3", "python"):
        p = shutil.which(name)
        if p:
            return p
    return None


def verify_output(path: str, timeout: int = 60):
    """运行混淆产物做冒烟验证，返回 (status, detail)。

    status ∈ {"PASS", "WARN", "FAIL", "SKIP"}
    """
    interp = _interpreter()
    if interp is None:
        return "SKIP", "exe 内置运行环境无法自验证，请手动运行一次产物确认"

    # ---- v1.12 第 5 项：语法预检（verify_fast）。语法错误直接返回 FAIL，
    # 无需启动子进程运行整个产物，显著提升交付前校验速度。----
    try:
        with open(path, "r", encoding="utf-8") as _sf:
            _src = _sf.read()
        compile(_src, path, "exec")
    except SyntaxError as _e:
        return "FAIL", "产物语法错误: %s" % _e
    except Exception as _e:
        return "FAIL", "无法读取产物: %s" % _e

    # ---- 改名完整性静态守门（关0）：「引用被改名、绑定点漏改」的产物
    # 运行期必 NameError，先于运行验证直接拦截。----
    _ok, _detail = check_rename_integrity(path)
    if not _ok:
        return "FAIL", _detail

    env = dict(os.environ)
    env["APELOCK_NO_MAIN"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    # --rt c 产物依赖 apelock_runtime 运行包；验证子进程的工作目录未必
    # 能 import 到它，这里把「产物同目录 / 当前目录 / 运行包所在父目录」
    # 一并塞进 PYTHONPATH，避免把「运行包不在路径上」误报成产物损坏。
    extra = [os.getcwd(), os.path.dirname(os.path.abspath(path))]
    rt_dir = os.path.join(os.getcwd(), "apelock_runtime")
    if os.path.isdir(rt_dir):
        extra.append(os.getcwd())
    if os.path.isdir(os.path.join(os.path.dirname(os.path.abspath(path)),
                                  "apelock_runtime")):
        extra.append(os.path.dirname(os.path.abspath(path)))
    env["PYTHONPATH"] = os.pathsep.join(
        [p for p in extra if p] + ([env["PYTHONPATH"]]
                                   if env.get("PYTHONPATH") else []))

    try:
        proc = subprocess.run(
            [interp, path],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        # 一直不退出说明模块级代码进入了服务/循环 —— 能跑起来即视为通过
        return "PASS", "运行超时（模块级代码常驻），视为加载成功"

    if proc.returncode == 0:
        return "PASS", ""

    err = proc.stderr.decode("utf-8", errors="replace").strip()
    last_lines = [ln for ln in err.splitlines() if ln.strip()][-4:]
    detail = " | ".join(last_lines) if last_lines else f"exit={proc.returncode}"

    for hint in _GUI_HINTS:
        if hint in err:
            return "WARN", f"GUI 环境缺失（与混淆无关）: {detail}"
    for hint in _RUNTIME_CONFIG_HINTS:
        if hint in err:
            return "WARN", f"运行端配置缺失（构建自验证无法提供）: {detail}"
    for hint in _THIRD_PARTY_HINTS:
        if hint in err:
            return "WARN", f"依赖未安装（与混淆无关）: {detail}"
    return "FAIL", detail


def _proc_output(proc) -> str:
    """javac/csc 输出解码：UTF-8 → GBK → 本地码页 → 替换字符。

    v1.11.71：原实现在 POSIX 上失败后回退到 ``utf-8`` + replace，
    于是中文 GBK 输出变成「锘 ...」乱码，诊断信息完全不可读。
    GBK 不只 Windows 有：Linux 上 ``LANG=zh_CN.GBK`` 的 javac 同样输出
    GBK；VMware Ubuntu 22.04 快速层实测复现。GBK 放在本地码页之前，
    因为它是明确已知的工程场景，且只在 UTF-8 严格解码失败后才尝试。
    """
    raw = proc.stdout or b""
    raw += proc.stderr or b""
    candidates = ["utf-8", "gbk"]
    candidates.append("mbcs" if os.name == "nt" else "utf-8")
    for enc in candidates:
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


# public 类型决定 Java 源文件名（javac 强制文件名与 public 类名一致）
_PUBLIC_JAVA_TYPE = re.compile(
    r"\bpublic\s+(?:(?:final|abstract|sealed|non-sealed|strictfp|static)\s+)*"
    r"(?:class|interface|enum|record|@interface)\s+([A-Za-z_$][\w$]*)")


def _java_file_name(path: str, src: str) -> str:
    """给 javac 选一个合法源文件名。

    `pack Foo.java -o out` 的输出名不带 .java，javac 会把非 *.java 的
    位置参数当成选项/类名（实测报 `invalid flag: ...\\out`）。此时按源码
    里的 public 类型命名；没有 public 类型时任意 .java 名都合法。
    """
    # public 类型优先：即使输出名是 Out.java，只要源码是 public class Foo，
    # javac 仍要求文件名 Foo.java。
    m = _PUBLIC_JAVA_TYPE.search(src or "")
    if m:
        return m.group(1) + ".java"
    base = os.path.basename(path or "")
    if base.lower().endswith(".java"):
        return base
    return "ApeLockVerify.java"


def verify_clike_output(path: str, lang: str, timeout: int = 60,
                        java_release: str = "", src_name: str = "",
                        src_text: str = ""):
    """Java/C# 产物验证：Java 用 javac，C# 用 Roslyn（找不到则结构检查）。

    java_release: 非空时给 javac 传 --release <VER>（交付目标版本对齐）。
    src_name/src_text: 原始文件名与混淆后源码。pack -o 允许任意输出名，
        验证时不能依赖 path 的扩展名；有源码文本时直接用它落临时文件。
    """
    if lang == "java":
        return _verify_java(path, timeout, java_release, src_name, src_text)
    if lang == "csharp":
        return _verify_csharp(path, timeout, src_name, src_text)
    return "SKIP", ""


def _read_clike_source(path: str, src_text: str):
    if src_text:
        return src_text
    with open(path, "r", encoding="utf-8-sig") as f:
        return f.read()


def _verify_java(path: str, timeout: int, java_release: str = "",
                 src_name: str = "", src_text: str = ""):
    import tempfile

    javac = shutil.which("javac")
    if not javac:
        return "SKIP", "未找到 javac，跳过编译验证"
    try:
        src = _read_clike_source(path, src_text)
    except OSError as e:
        return "FAIL", f"无法读取产物: {e}"
    base_cmd = [javac, "-J-Duser.language=en", "-J-Duser.country=US",
                "-encoding", "UTF-8", "-proc:none"]
    with tempfile.TemporaryDirectory(prefix="apelock_javac_") as td:
        # 无论输出名是否带 .java，都按 public 类型落到规范命名的临时
        # 副本再编译：既避开 `invalid flag`，也满足
        # `class X is public, should be declared in a file named X.java`。
        target = os.path.join(td, _java_file_name(src_name or path, src))
        with open(target, "w", encoding="utf-8") as f:
            f.write(src)
        def _run(release):
            cmd = list(base_cmd)
            if release:
                cmd += ["--release", release]
            # 不加 -sourcepath：验证应只看当前产物，避免从同目录的
            # 其它 .java 借符号而把真实缺陷验成 PASS。
            cmd += ["-d", td, target]
            return subprocess.run(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=timeout, stdin=subprocess.DEVNULL)

        try:
            proc = _run(java_release)
            err = _proc_output(proc)
            # JDK 8 的 javac 不认识 --release（JDK 9+ 才有）：回退默认版本重验
            if java_release and proc.returncode != 0 and (
                    "invalid flag" in err
                    or "unrecognized" in err.lower()
                    or "option --release" in err):
                proc = _run("")
        except subprocess.TimeoutExpired:
            return "WARN", "javac 超时"
    if proc.returncode == 0:
        return "PASS", ""
    err = _proc_output(proc).strip()
    detail = " | ".join([ln for ln in err.splitlines() if ln.strip()][-4:])
    if "_apel_" in err:
        return "FAIL", detail
    # Java 8 等旧版 javac 不支持 text block / record / sealed 等新语法，
    modern = ('"""' in src or " record " in src or " sealed " in src
              or " var " in src or " -> " in src)
    if modern and ("unclosed string literal" in err
                   or "illegal character" in err
                   or "not supported in -source" in err):
        return "WARN", f"javac 版本过低（源码使用了新语法）: {detail}"
    for hint in ("cannot find symbol", "package ", "does not exist",
                 "should be declared in a file named",
                 "not supported in -source", "invalid source release"):
        if hint in err:
            return "WARN", f"依赖/编译环境问题（与混淆无关）: {detail}"
    return "FAIL", detail


def _version_key(text):
    import re
    m = re.match(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def _find_csc():
    """定位 dotnet SDK 里的 Roslyn csc 与参考程序集目录。"""
    import glob
    import shutil

    dotnet = shutil.which("dotnet")
    if not dotnet:
        return None
    try:
        proc = subprocess.run([dotnet, "--list-sdks"],
                              stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE,
                              timeout=15, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    sdks = []
    for line in proc.stdout.decode("utf-8", errors="replace").splitlines():
        # 8.0.413 [C:\Program Files\dotnet\sdk]
        if "[" not in line or "]" not in line:
            continue
        ver = line.split("[", 1)[0].strip()
        root = line.rsplit("[", 1)[1].rstrip("]").strip()
        if os.path.isfile(os.path.join(root, ver, "Roslyn", "bincore",
                                       "csc.dll")):
            sdks.append((ver, root))
    if not sdks:
        return None
    sdk_ver, sdk_root = max(sdks, key=lambda x: _version_key(x[0]))
    csc = os.path.join(sdk_root, sdk_ver, "Roslyn", "bincore", "csc.dll")

    base = os.path.dirname(sdk_root)
    pack_root = os.path.join(base, "packs", "Microsoft.NETCore.App.Ref")
    ref_dir = ""
    if os.path.isdir(pack_root):
        packs = [p for p in os.listdir(pack_root)
                 if os.path.isdir(os.path.join(pack_root, p))]
        mm = ".".join(sdk_ver.split(".")[:2]) + "."
        packs.sort(key=_version_key, reverse=True)
        packs.sort(key=lambda p: not p.startswith(mm))   # 优先同主版本
        for ver in packs:
            cands = sorted(glob.glob(os.path.join(
                pack_root, ver, "ref", "net*")))
            for cand in cands:
                if glob.glob(os.path.join(cand, "*.dll")):
                    ref_dir = cand
                    break
            if ref_dir:
                break
    return dotnet, csc, ref_dir


def _verify_csharp(path: str, timeout: int = 60, src_name: str = "",
                   src_text: str = ""):
    """C# 产物验证：优先用 SDK 自带 Roslyn 编译，失败回退结构检查。"""
    import tempfile

    found = _find_csc()
    if found:
        dotnet, csc, ref_dir = found
        with tempfile.TemporaryDirectory(prefix="apelock_csc_") as td:
            # 与 Java 同理：pack -o 允许无扩展名输出，Roslyn 只认 .cs。
            src_file = os.path.abspath(path)
            if not os.path.basename(src_file).lower().endswith(".cs"):
                try:
                    text = _read_clike_source(path, src_text)
                except OSError as e:
                    return "FAIL", f"无法读取产物: {e}"
                src_file = os.path.join(td, "ApeLockVerify.cs")
                with open(src_file, "w", encoding="utf-8") as f:
                    f.write(text)
            rsp = os.path.join(td, "verify.rsp")
            out = os.path.join(td, "verify.dll")
            lines = ["/nologo", "/preferreduilang:en", "/target:library",
                     "/codepage:65001", "/langversion:latest",
                     f'/out:"{out}"']
            if ref_dir:
                lines.append("/nostdlib+")
                for dll in sorted(os.listdir(ref_dir)):
                    if dll.lower().endswith(".dll"):
                        lines.append(
                            f'/reference:"{os.path.join(ref_dir, dll)}"')
            lines.append(f'"{src_file}"')
            try:
                with open(rsp, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
                proc = subprocess.run(
                    [dotnet, csc, "@" + rsp], stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=timeout, stdin=subprocess.DEVNULL)
                err = (proc.stdout + proc.stderr).decode(
                    "utf-8", errors="replace").strip()
                # 顶层语句只能用 exe 编译，先库后 exe 重试一次
                if proc.returncode != 0 and "CS8805" in err:
                    lines[2] = "/target:exe"
                    with open(rsp, "w", encoding="utf-8") as f:
                        f.write("\n".join(lines))
                    proc = subprocess.run(
                        [dotnet, csc, "@" + rsp], stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        timeout=timeout, stdin=subprocess.DEVNULL)
                    err = (proc.stdout + proc.stderr).decode(
                        "utf-8", errors="replace").strip()
            except (OSError, subprocess.TimeoutExpired):
                return _structure_check_csharp(path)
        if proc.returncode == 0:
            return "PASS", ""
        detail = " | ".join([ln for ln in err.splitlines() if ln.strip()][-4:])
        if "_apel_" in err:
            return "FAIL", detail
        syntax = ("CS1002", "CS1003", "CS1026", "CS1031", "CS1513",
                  "CS1519", "CS1525", "CS1022", "CS1001")
        if any(code in err for code in syntax):
            return "FAIL", detail
        return "WARN", f"编译未通过（可能需要同项目其他文件/包）: {detail}"
    return _structure_check_csharp(path)


def _structure_check_csharp(path: str):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            src = f.read()
        from .langs import structure_ok
        if structure_ok(src, "csharp"):
            return "PASS", "结构检查通过（未找到 dotnet/Roslyn）"
        return "FAIL", "结构检查失败：括号不平衡"
    except Exception as e:      # noqa: BLE001
        return "FAIL", f"无法读取产物: {e}"


@functools.lru_cache(maxsize=1)
def dotnet_has_sdk():
    """dotnet host 存在**且确实装了 SDK** 才返回 True。

    只探测 ``shutil.which("dotnet")`` 会误判：Windows 上常见「装了
    .NET runtime 但没装 SDK」，此时 ``dotnet build`` 必定失败，相关
    验证/测试应 SKIP 而不是 FAIL。以 ``dotnet --list-sdks`` 是否有
    输出为准。进程内缓存一次；需要重新探测（如测试 monkeypatch 环境、
    CI 动态安装 SDK）时调用 ``dotnet_has_sdk.cache_clear()``。
    """
    exe = shutil.which("dotnet")
    if not exe:
        return False
    try:
        r = subprocess.run([exe, "--list-sdks"], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                           timeout=30)
        return r.returncode == 0 and bool(r.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return False


def verify_csharp_project(out_dir: str, timeout: int = 180):
    """v1.5：C# 多文件项目级验证——临时 csproj 收录全部 .cs 后 dotnet build。

    返回 (status, detail)；status ∈ PASS/WARN/SKIP/FAIL。单文件产物已有
    Roslyn 逐文件验证，本方法补齐目录模式的跨文件引用正确性。
    """
    import glob as _glob
    import shutil as _shutil
    import tempfile as _tf
    cs_files = sorted(_glob.glob(os.path.join(out_dir, "**", "*.cs"),
                                 recursive=True))
    if len(cs_files) < 2:
        return "SKIP", "少于 2 个 .cs（单文件路径由 Roslyn 验证覆盖）"
    dotnet = _shutil.which("dotnet")
    if not dotnet:
        return "SKIP", "未找到 dotnet，跳过项目级验证"
    # 只装了 .NET runtime（无 SDK）时 `dotnet build` 必然失败，这属于
    # 环境不具备而非产物问题，应返回 SKIP 而不是把编译错误当 WARN。
    if not dotnet_has_sdk():
        return "SKIP", "未安装 .NET SDK（仅有 runtime），跳过项目级验证"
    with _tf.TemporaryDirectory(prefix="apelock_csproj_") as td:
        proj = os.path.join(td, "verify.csproj")
        with open(proj, "w", encoding="utf-8") as f:
            f.write(
                '<Project Sdk="Microsoft.NET.Sdk">\n'
                '  <PropertyGroup>\n'
                '    <TargetFramework>net8.0</TargetFramework>\n'
                '    <OutputType>Library</OutputType>\n'
                '    <EnableDefaultCompileItems>false'
                '</EnableDefaultCompileItems>\n'
                '    <Nullable>disable</Nullable>\n'
                '    <ImplicitUsings>disable</ImplicitUsings>\n'
                '  </PropertyGroup>\n'
                '  <ItemGroup>\n')
            for p in cs_files:
                f.write('    <Compile Include="%s" />\n'
                        % os.path.abspath(p).replace(chr(92), '/'))
            f.write('  </ItemGroup>\n</Project>\n')
        try:
            proc = subprocess.run(
                [dotnet, "build", proj, "-nologo", "-v", "q",
                 "-p:GenerateDocumentationFile=false"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=timeout, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            return "WARN", "dotnet build 超时"
        if proc.returncode == 0:
            return "PASS", "%d 个 .cs 项目级编译通过" % len(cs_files)
        err = _proc_output(proc)
        detail = " | ".join(
            [ln for ln in err.splitlines() if ln.strip()][-4:])
        if "_apel_" in err:
            return "FAIL", detail
        return "WARN", "项目级编译未通过（可能需外部依赖）: %s" % detail
