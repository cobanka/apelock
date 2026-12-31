# -*- coding: utf-8 -*-
"""环境自检 / 支持矩阵（P2）。

``apelock doctor`` 用同一份代码回答三个问题：

1. 当前解释器是否在支持/已测试范围内，
2. C 运行时是否为当前 CPython ABI 编译，
3. 原生编译、打包、Java/C# 编译后加固工具是否可用。

它只做只读探测，不修改环境。
"""

import json
import os
import platform
import re
import shutil
import sys

from .compat import python_support, run_proc, supported_versions_text
from .support_matrix import as_dict as _support_matrix, STATUS_LABELS as _STATUS_LABELS
from .harden import detect_tool
from .packer import VERSION
from . import rust_rt


def _module_version(name: str):
    # 包元数据优先：Nuitka 没有可用的 __version__（4.2.2 实测为 "?"），
    # 即使 import 失败（例如通过 --target 安装、仅元数据可见）也应能报告版本。
    try:
        import importlib.metadata as _md
        ver = _md.version(name)
        if ver:
            return ver
    except Exception:       # noqa: BLE001
        pass
    try:
        mod = __import__(name)
    except Exception:       # noqa: BLE001
        return None
    ver = getattr(mod, "__version__", None)
    if ver:
        return ver
    return "installed"


def _command_version(command: str, args=("--version",)):
    exe = shutil.which(command)
    if not exe:
        return None
    try:
        r = run_proc([exe] + list(args), timeout=8)
    except Exception:       # noqa: BLE001
        return exe
    text = (r.stdout or r.stderr or "").strip().splitlines()
    return text[0].strip() if text else exe


def _has_runtime_bins(directory: str) -> bool:
    try:
        for name in os.listdir(directory):
            low = name.lower()
            if low.startswith("apelockrt.") and low.endswith(
                    (".pyd", ".so", ".dylib")):
                return True
    except OSError:
        pass
    return False


def _signature_state(report: dict):
    """把 ``rtsig.runtime_report`` 归纳为 ``(状态, 原因, 全通过, 通过数)``。

    fail-closed：同目录**任一**二进制无效，``--rt c`` 就会拒绝整目录，
    因此这里也按「全部通过才算 OK」判定，而不是只看 ABI 匹配的那个。
    """
    entries = report.get("entries") or []
    pub_error = report.get("pub_error") or ""
    signed_all = bool(entries) and all(e.get("signed") for e in entries)
    signed_count = sum(1 for e in entries if e.get("signed"))
    if not report.get("has_pub"):
        if pub_error:
            return ("invalid", "apelockrt.pub 无效: %s" % pub_error,
                    signed_all, signed_count)
        return ("unsigned", "缺少 apelockrt.pub（未签名运行时）",
                signed_all, signed_count)
    if signed_all:
        return "ok", "ok", True, signed_count
    bad = [e for e in entries if not e.get("signed")]
    if bad:
        reason = "%s: %s" % (
            bad[0].get("name"), bad[0].get("reason") or "签名无效")
    else:
        reason = "运行时签名无效"
    return "invalid", reason, False, signed_count


def _arch_tag(suffix: str = "") -> str:
    """v1.11.63：把扩展后缀规约成 ABI 标签，例如
    ``.cpython-313-aarch64-linux-gnu.so`` → ``cp313-aarch64-linux-gnu``。
    目标机架构诊断（尤其 ARM64/Linux）靠它，不依赖文件名猜测。"""
    tag = (suffix or "")
    for tail in (".so", ".pyd", ".dylib"):
        if tag.endswith(tail):
            tag = tag[: -len(tail)]
            break
    tag = tag.lstrip(".")
    if tag.startswith("cpython-"):
        tag = "cp" + tag[len("cpython-"):]
    return tag


def _arch_info(suffix: str = "") -> dict:
    """v1.11.63：构建/目标机架构信息。

    诚实边界：预编译运行时矩阵按「平台 + ABI」命名，ARM64/Linux
    （aarch64-linux-gnu）与 x86_64 的 .so 互不通用，必须由目标机
    本机 ``build-runtime`` 或由 CI 的 arm64 腿产出。这里只报告事实。"""
    machine = platform.machine() or ""
    libc = ""
    if sys.platform.startswith("linux"):
        try:
            libc = "musl" if "musl" in (platform.libc_ver()[0] or "").lower() \
                   else "glibc"
        except Exception:       # noqa: BLE001
            libc = ""
    return {
        "machine": machine,
        "system": platform.system(),
        "libc": libc,
        "abi_tag": _arch_tag(suffix),
        "python_bits": 64 if sys.maxsize > 2 ** 32 else 32,
    }


def _runtime_info() -> dict:
    detail = ""
    root = ""
    try:
        import apelock_runtime  # noqa: F401
        root = os.path.dirname(os.path.abspath(apelock_runtime.__file__))
    except Exception as e:  # noqa: BLE001
        detail = str(e)
        # 解释器 ABI 不匹配时 import 会失败，但目录/二进制仍在——回退探测
        # cwd/apelock_runtime，避免 doctor 误报「未安装」。
        cand = os.path.join(os.getcwd(), "apelock_runtime")
        if _has_runtime_bins(cand):
            root = cand
    if not root:
        # 未安装也要报架构：ARM64/Linux 上最常见的情形就是「仓库只有
        # win_amd64 运行时」，此时用户需要知道自己在什么 ABI 上。
        return {"installed": False, "detail": detail, "arch": _arch_info()}
    suffix = ""
    try:
        import importlib.machinery
        suffix = importlib.machinery.EXTENSION_SUFFIXES[0]
    except Exception:       # noqa: BLE001
        pass
    binary = ""
    binaries = []
    try:
        names = sorted(os.listdir(root))
    except OSError as e:
        return {"installed": False, "detail": str(e), "dir": root}
    for name in names:
        if name.startswith("apelockrt.") and (
                name.endswith(".pyd") or name.endswith(".so")
                or name.endswith(".dylib")):
            binaries.append(name)
            # 优先选与当前解释器 ABI 匹配的二进制（同目录可并存多版本）
            if suffix and name.endswith(suffix):
                binary = os.path.join(root, name)
    if not binary and binaries:
        binary = os.path.join(root, binaries[0])

    report = {}
    try:
        from . import rtsig
        report = rtsig.runtime_report(root)
    except Exception as e:      # noqa: BLE001
        report = {"error": str(e), "entries": [], "has_pub": False}

    entries = report.get("entries") or []
    signature, sig_reason, signed_all, signed_count = _signature_state(report)
    return {
        "installed": True,
        "dir": root,
        "binary": binary,
        "binaries": binaries,
        "binary_matches_interpreter": bool(
            binary and suffix and binary.endswith(suffix)),
        "arch": _arch_info(suffix),
        "salt": os.path.exists(os.path.join(root, "salt.bin")),
        "signature": signature,
        "signature_reason": sig_reason,
        "signed_all": signed_all,
        "signed_count": signed_count,
        "runtime_entries": [
            {"name": e.get("name"), "abi_match": e.get("abi_match"),
             "signed": e.get("signed"), "reason": e.get("reason")}
            for e in entries],
        "import_detail": detail,
    }


def _launcher_info() -> dict:
    """``package --format launcher`` 的就绪状态（只探测，不编译）。"""
    supported = sys.version_info >= (3, 8)
    compiler = ""
    if supported:
        if sys.platform == "win32":
            try:
                from .launcher import _find_msvc_vcvars
                compiler = _find_msvc_vcvars()
            except Exception:       # noqa: BLE001
                compiler = ""
        else:
            compiler = (shutil.which("cc") or shutil.which("gcc")
                        or shutil.which("clang") or "")
    return {"supported": supported, "compiler": compiler or "",
            "ready": bool(supported and compiler)}


def _builtin_nuitka_info() -> dict:
    """内置 Nuitka（pack --rt c 默认编译后端）就绪状态。"""
    try:
        from ._nuitka_builtin import check_vendor, version as nuitka_version
        ok, err = check_vendor()
        ver = nuitka_version() if ok else ""
    except Exception:                                   # noqa: BLE001
        ok, err, ver = False, "内置编译器模块不可用", ""
    try:
        from .msvc_env import msvc_status
        m_ok, m_src, m_detail = msvc_status()
    except Exception:                                   # noqa: BLE001
        m_ok, m_src, m_detail = False, "missing", "MSVC 探测模块不可用"
    return {"version": ver or None, "vendor_ok": bool(ok),
            "vendor_error": err if not ok else "",
            "compiler_ready": bool(m_ok), "compiler_source": m_src,
            "compiler_detail": m_detail,
            "ready": bool(ok and ver and m_ok)}


def _tool_info():
    harden = {}
    for name in ("proguard", "r8", "confuserex", "dotfuscator"):
        argv = detect_tool(name)
        # java -jar proguard.jar 时展示 jar 路径，而不是 java 解释器
        harden[name] = argv[-1] if argv else None
    nuitka_info = {}
    nuitka_ver = _module_version("nuitka")
    if nuitka_ver:
        from . import nuitka_tool
        try:
            gate = nuitka_tool.evaluate(
                nuitka_ver,
                allow_untested=nuitka_tool.allow_untested_from_env())
        except Exception as e:      # noqa: BLE001
            gate = {"version": nuitka_ver, "status": "blocked",
                    "message": str(e)}
        nuitka_info = {
            "version": nuitka_ver,
            "license": nuitka_tool.LICENSE_ID,
            "license_note": nuitka_tool.LICENSE_SUMMARY,
            "status": gate.get("status", ""),
            "message": gate.get("message", ""),
            "supported_range": ">=%d.%d,<%d" % (
                nuitka_tool.MIN_VERSION[0], nuitka_tool.MIN_VERSION[1],
                nuitka_tool.MAX_VERSION[0]),
        }
    return {
        "python": {
            "nuitka": nuitka_ver,
            "pyinstaller": _module_version("PyInstaller"),
            "cryptography": _module_version("cryptography"),
            "build": _module_version("build"),
        },
        "nuitka": nuitka_info,
        "commands": {
            "java": _command_version("java", ("-version",)),
            "javac": _command_version("javac", ("-version",)),
            "dotnet": _command_version("dotnet", ("--version",)),
        },
        "harden": harden,
        "launcher": _launcher_info(),
        "builtin_nuitka": _builtin_nuitka_info(),
        "rust_rt": rust_rt.status(),
    }


def _nearby_interpreters(exe_dir: str = None) -> list:
    """探测当前解释器目录里的其他 CPython（3.15、free-threaded 等）。

    只做只读列目录 + 文件名匹配（pythonXY[t][.exe]），不运行、不承诺；
    用于提示"发现邻近版本但未测试"。当前版本自身的可执行文件不重复列出。
    """
    if exe_dir is None:
        exe_dir = os.path.dirname(sys.executable)
    local = (sys.version_info[0], sys.version_info[1])
    found = []
    try:
        entries = sorted(os.listdir(exe_dir))
    except OSError:
        return found
    for name in entries:
        base = name[:-4] if name.lower().endswith(".exe") else name
        m = re.match(r"^python(\d)(\d+)(t)?$", base, re.IGNORECASE)
        if not m:
            continue
        ver = (int(m.group(1)), int(m.group(2)))
        freethreaded = bool(m.group(3))
        if freethreaded:
            status = "free-threaded，未测试"
        elif ver == local:
            continue
        else:
            status = {
                "tested": "已测试",
                "source_only": "源码级支持",
                "unsupported": "低于最低支持版本",
                "untested": "未测试（可能可用）",
            }.get(python_support(ver)["status"], "未测试")
        found.append({"name": name, "version": "%d.%d" % ver,
                      "freethreaded": freethreaded, "status": status})
        if len(found) >= 8:
            break
    return found


def collect_environment(include_tools: bool = True) -> dict:
    support = python_support()
    data = {
        "apelock": VERSION,
        "python": {
            "version": platform.python_version(),
            "implementation": platform.python_implementation(),
            "executable": sys.executable,
            "support": support,
            "supported_versions": supported_versions_text(),
            "nearby": _nearby_interpreters(),
            "vm_build": sys.version_info[:2] in ((3, 11), (3, 12), (3, 13), (3, 14)),
        },
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "platform": platform.platform(),
        },
        "c_runtime": _runtime_info(),
        "support_matrix": _support_matrix(),
    }
    if include_tools:
        data["tools"] = _tool_info()
    return data


def _mark(value, ok_text="OK", missing_text="缺失"):
    return ok_text if value else missing_text


def suggest_fixes(data: dict) -> list:
    """诊断结果 → 可复制的修复命令（v1.11.23 doctor --fix）。

    返回 [(问题, 修复命令), ...]——命令均为已验证语法的 CLI 调用，
    用户复制即用。"""
    fixes = []
    cr = data.get("c_runtime", {})
    if not cr.get("installed"):
        fixes.append((
            "C 运行时未安装（--rt c 不可用）",
            "apelock build-runtime --dir apelock_runtime"))
    elif not cr.get("binary_matches_interpreter"):
        # runtime-pack 可用标签来自同目录既有二进制
        tags = [b[len("apelockrt."):-4] for b in (cr.get("binaries") or [])
                if b.endswith((".pyd", ".so"))]
        arch = cr.get("arch") or {}
        want = arch.get("abi_tag") or ""
        if tags and want and not any(want in t for t in tags):
            # v1.11.63：跨架构（如仓库只有 win_amd64，而本机是
            # aarch64-linux-gnu）——换解释器也没用，必须本机重编。
            fixes.append((
                "C 运行时架构不匹配：本机需要 %s，现有 %s"
                % (want, ", ".join(tags)),
                "在目标机本机编译: apelock build-runtime --dir "
                "apelock_runtime --salt apelock_runtime/salt.bin"))
        elif tags:
            fixes.append((
                "C 运行时 ABI 与当前解释器不匹配（已有标签: %s）"
                % ", ".join(tags),
                "换解释器或运行: apelock build-runtime --dir apelock_runtime"))
        else:
            fixes.append((
                "C 运行时目录存在但无二进制",
                "apelock build-runtime --dir apelock_runtime"))
    if not cr.get("salt"):
        fixes.append((
            "salt.bin 缺失（--rt c 构建必需）",
            "apelock build-runtime --dir apelock_runtime --salt "
            "apelock_runtime/salt.bin"))
    if cr.get("installed") and cr.get("signature") == "invalid":
        fixes.append((
            "C 运行时签名无效（与 apelockrt.pub 不一致，--rt c 会拒绝）",
            "apelock build-runtime --dir apelock_runtime "
            "--key keys/private.pem（会重签整目录并同步 apelockrt.pub）"))
    # lic-wrap 产物缺 .lic（产物同目录 *_locked.py 无 .lic）——
    # 无法从 doctor 环境推断，属运行期问题，FAQ 覆盖
    if not data.get("python", {}).get("vm_build"):
        fixes.append((
            "当前构建端不支持 --vm（仅 3.11-3.14）",
            "换 3.11-3.14 解释器构建，或接受 --vm 自动回退 dyn 条目"))
    if data.get("tools", {}).get("cryptography") is None or True:
        try:
            import cryptography  # noqa: F401
        except ImportError:
            fixes.append((
                "cryptography 未安装（许可证签发/aes 模式不可用）",
                "pip install cryptography"))
    nuitka = ((data.get("tools") or {}).get("python") or {}).get("nuitka")
    if not nuitka:
        fixes.append((
            "外部 Nuitka 未安装（pack/native/bcc/easy-pack 自动回退"
            "内置 4.4.1，不会阻断构建）",
            "pip install nuitka（可选；内置 4.4.1 已可回退）"))
    builtin = (data.get("tools") or {}).get("builtin_nuitka") or {}
    if builtin and not builtin.get("ready"):
        fixes.append((
            "内置编译后端未就绪（%s）" % (
                builtin.get("vendor_error") or
                builtin.get("compiler_detail") or "缺失"),
            "检查 apelock/_vendor/nuitka-* 完整性；MSVC 需要安装 "
            "VS Build Tools（C++ 工作负载）或设置 APELOCK_VCVARS"))
    launcher = (data.get("tools") or {}).get("launcher") or {}
    if launcher and not launcher.get("ready"):
        if not launcher.get("supported"):
            fixes.append((
                "launcher 需要 CPython 3.8+（PyConfig API）",
                "换 3.8+ 解释器，或改用 --format pyinstaller/nuitka"))
        else:
            fixes.append((
                "launcher 缺少 C 编译器（MSVC/cc）",
                "安装 VS Build Tools 或设置 APELOCK_VCVARS=vcvars64.bat"))
    return fixes


def format_fixes(fixes: list) -> str:
    if not fixes:
        return ""
    lines = ["", "修复建议（doctor --fix）", "-" * 58]
    for i, (issue, cmd) in enumerate(fixes, 1):
        lines.append("%d. %s" % (i, issue))
        lines.append("   $ %s" % cmd)
    return "\n".join(lines)


def format_report(data: dict) -> str:
    py = data["python"]
    support = py["support"]
    status = {
        "tested": "已测试",
        "source_only": "源码级（未进测试矩阵）",
        "unsupported": "不支持",
        "untested": "未测试（可能可用）",
    }.get(support["status"], support["status"])
    lines = [
        "ApeLock %s doctor" % data["apelock"],
        "=" * 58,
        "Python : %s (%s)  [%s]" % (
            py["version"], py["implementation"], status),
        "支持   : %s（构建端最低 %s；产物必须同 minor）" % (
            py["supported_versions"], support["min"]),
        "解释器 : %s" % py["executable"],
        "--vm   : %s" % ("支持（3.11–3.14 构建端）" if py.get("vm_build")
                          else "不支持（--vm 仅 3.11–3.14 构建端，将回退 dyn 条目）"),
    ]
    nearby = py.get("nearby") or []
    if nearby:
        lines.append("邻近   : " + ", ".join(
            "%s（%s）" % (n["name"], n["status"]) for n in nearby))
    lines += [
        "平台   : %s / %s / %s" % (
            data["platform"]["system"], data["platform"]["release"],
            data["platform"]["machine"]),
    ]
    # v1.11.73：四层支持声明与 README / 对标文档同一真源。
    mx = data.get("support_matrix") or _support_matrix()
    lines.append("分层   : " + " | ".join(
        "%s %s" % (k, _STATUS_LABELS.get(v, v))
        for k, v in (mx.get("layers") or {}).items()))
    lines += ["", "C 运行时"]
    lines += ["         " + s for s in (mx.get("summary") or {}).values()]
    cr = data.get("c_runtime", {})
    if cr.get("installed"):
        lines.append("  目录   : %s" % cr.get("dir", ""))
        lines.append("  二进制 : %s" % (cr.get("binary") or "未找到"))
        lines.append("  ABI    : %s" % (
            "匹配当前解释器" if cr.get("binary_matches_interpreter")
            else "不匹配当前解释器（需重新 build-runtime）"))
        sig = cr.get("signature")
        if sig == "ok":
            lines.append("  签名   : OK")
        elif sig == "invalid":
            reason = cr.get("signature_reason") or "签名无效"
            lines.append("  签名   : ⚠️ 无效（%s）" % reason)
            total = len(cr.get("runtime_entries") or [])
            if total:
                lines.append("           通过 %d/%d 个二进制"
                             % (cr.get("signed_count", 0), total))
            lines.append("           提示: apelock build-runtime --key "
                         "keys/private.pem 会重签整目录并同步公钥")
        else:
            lines.append("  签名   : 未签名（无 apelockrt.pub）")
        if cr.get("import_detail"):
            lines.append("  导入   : ⚠️ %s" % cr.get("import_detail"))
        lines.append("  salt   : %s" % _mark(cr.get("salt"), "存在", "缺失"))
        if cr.get("salt"):
            lines.append("  ⚠️ salt.bin 是构建端机密（密钥派生根），"
                         "只留在构建机；分发给客户的 apelock_runtime/ 必须删除它")
    else:
        lines.append("  未安装 未为当前解释器编译")
        lines.append("  %s" % cr.get("detail", ""))
        lines.append("  提示: apelock build-runtime")

    tools = data.get("tools") or {}
    if tools:
        lines += ["", "可选工具"]
        for name, ver in (tools.get("python") or {}).items():
            lines.append("  %-12s %s" % (name + ":", ver or "缺失"))
        nk = tools.get("nuitka") or {}
        if nk:
            lines.append("    许可证   : %s" % nk.get("license", ""))
            lines.append("    闸门     : %s" % (nk.get("message") or ""))
            lines.append("    说明     : %s" % nk.get("license_note", ""))
        for name, ver in (tools.get("commands") or {}).items():
            lines.append("  %-12s %s" % (name + ":", ver or "缺失"))
        harden = tools.get("harden") or {}
        if harden:
            lines.append("  Java/C# 编译后加固")
            for name, path in harden.items():
                lines.append("    %-12s %s" % (name + ":", path or "缺失"))
            if not any(harden.values()):
                lines.append("    提示: apelock harden --dry-run 可先生成配置")
        launcher = tools.get("launcher") or {}
        if launcher:
            lines.append("  原生启动器 (package --format launcher)")
            lines.append("    Python 3.8+ : %s" % (
                "OK" if launcher.get("supported") else "不支持"))
            lines.append("    C 编译器    : %s" % (
                launcher.get("compiler") or "缺失"))
        builtin = tools.get("builtin_nuitka") or {}
        if builtin:
            lines.append("  内置编译器 (pack --rt c 默认)")
            lines.append("    Nuitka 版本: %s" % (
                builtin.get("version") or "缺失"))
            lines.append("    vendor 完整: %s" % (
                "OK" if builtin.get("vendor_ok") else
                (builtin.get("vendor_error") or "缺失")))
            lines.append("    MSVC 环境   : %s" % (
                "OK (%s)" % builtin.get("compiler_source")
                if builtin.get("compiler_ready") else
                (builtin.get("compiler_detail") or "缺失")))
        rust = tools.get("rust_rt") or {}
        if rust:
            if rust.get("available"):
                lines.append("  Rust 运行时 : %s（%s）" % (
                    rust.get("version") or "已构建", rust.get("path") or ""))
                if not rust.get("trusted"):
                    lines.append("    签名   : 未通过（%s）"
                                 % (rust.get("trust_reason") or "未知"))
            else:
                lines.append("  Rust 运行时 : 未构建（可选，MIT 独立实现）")
                lines.append("    提示: scripts\\build_rust_rt.ps1")

    if support["status"] == "unsupported":
        lines += ["", "⚠️ 当前 Python 低于最低支持版本，构建可能失败。"]
    elif support["status"] == "source_only":
        lines += ["", "ℹ️ 当前 Python 为源码级支持：兼容层完整，但未进入"]
        lines.append("   回归测试矩阵（实测覆盖 3.8-%s）。" % support["max_tested"])
    elif support["status"] == "untested":
        lines += ["", "⚠️ 当前 Python 高于已测试上限；可运行，但请先跑回归测试。"]
    return "\n".join(lines)


def dumps(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, default=str)
