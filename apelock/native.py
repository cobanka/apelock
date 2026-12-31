# -*- coding: utf-8 -*-
"""ApeLock 猿锁 · Nuitka 整脚本原生编译（P0）

与 ``--rt c`` 的区别：

* ``--rt c`` 把 Python 字节码加壳后交给 C 运行时解密执行，加载器是 C；
  但用户代码仍然是 CPython 字节码；
* ``native`` 把「门禁 + 用户源码」合并后交给 Nuitka 编译成机器码；
  用户代码不再以 .pyc 形式独立存在。

诚实边界：Nuitka 是源到 C 的编译器，不是 PyArmor Pro 的 BCC/VM。它提高
逆向成本，但不能保证常量、字符串和部分运行时元数据完全不出现；真正的
强保护仍应叠加 ``--rt c``、许可证和外部密钥。

跨平台说明：Nuitka 只能编译「当前平台 / 当前 CPython」的产物，未实现
交叉编译矩阵。
"""

import ast
import os
import random
import shutil
import sys
import tempfile

from .compat import ProcFailFast, ProcTimeout, run_proc, ast_is_str_const
from .nuitka_tool import NuitkaGateError as _NuitkaGateError
from .nuitka_tool import build_manifest as _nuitka_build_manifest
from .nuitka_tool import gate as _nuitka_gate
from .nuitka_tool import manifest_path_for as _nuitka_manifest_path
from .nuitka_tool import write_manifest as _nuitka_write_manifest
from .packer import VERSION as _APELOCK_VERSION
from .packer import _ed25519_runtime_src
from .fingerprint import runtime_source as _fingerprint_runtime_source
from .timecheck import runtime_source as _time_runtime_source

__all__ = ["build_gate_source", "prepare_native_source", "build_native",
           "build_native_modules"]


# ================================================================ 门禁源码

def _outer_key_source(opts) -> str:
    from .packer import _gate_msgs
    M = _gate_msgs(getattr(opts, "msg_lang", "zh") or "zh")
    return (
        "def _ap_outer():\n"
        "    import os as _ap_o, base64 as _ap_b64\n"
        "    _v = _ap_o.environ.get(_APEL_OUTER_ENV, '')\n"
        "    _b = b''\n"
        "    if _v:\n"
        "        try:\n"
        "            _b = bytes.fromhex(_v)\n"
        "        except Exception:\n"
        "            _b = _ap_b64.b64decode(_v)\n"
        "    else:\n"
        "        _p = _APEL_OUTER_FILE or (_ap_o.path.basename(__file__) + '.key')\n"
        "        if not _ap_o.path.isabs(_p):\n"
        "            _p = _ap_o.path.join(_ap_o.path.dirname(_ap_o.path.abspath(__file__)), _p)\n"
        "        try:\n"
        "            with open(_p, 'rb') as _f:\n"
        "                _b = _f.read()\n"
        "        except Exception:\n"
        "            _b = b''\n"
        "    if len(_b) != 32:\n"
        "        _ap_refuse(" + repr(M["key_missing"].split("{env}")[0]
        + "APELOCK_OUTER_KEY" + M["key_missing"].split("{env}")[1]) + ", 11)\n"
        "    return _b\n"
    )


def _anti_debug_source() -> str:
    """v1.11.1 改进项 8 / v1.11.58 修复：native 软反调试（源码注入自检）。

    Nuitka 路线没有加载器可注入，门禁源码在编译前合并进用户源码；
    这里做用户态最小自检：Python trace/profile + Windows
    IsDebuggerPresent/DR0-3 + Linux TracerPid。

    v1.11.58 修复（与 ``packer.py`` 的加载器实现对齐）：x64 CONTEXT
    必须先写 ``ContextFlags=CONTEXT_DEBUG_REGISTERS``（偏移 0x30），
    Dr0 在 0x48；旧实现未设标志位且用 x86 偏移 0x04，x64 上读到的
    是无关字段，硬件断点检测恒为假。x86 用 0x10010 / Dr0 0x04。
    """
    return (
        "def _ap_anti_debug():\n"
        "    import sys as _s\n"
        "    try:\n"
        "        if _s.gettrace() is not None or _s.getprofile() is not None:\n"
        "            return True\n"
        "    except Exception:\n"
        "        pass\n"
        "    try:\n"
        "        if _s.platform == 'win32':\n"
        "            import ctypes as _c, struct as _st\n"
        "            if _c.windll.kernel32.IsDebuggerPresent():\n"
        "                return True\n"
        "            _is64 = _st.calcsize('P') == 8\n"
        "            _buf = _c.create_string_buffer(0x4D8 if _is64 else 0x2CC)\n"
        "            _st.pack_into('<I', _buf, 0x30 if _is64 else 0x0,\n"
        "                          0x100010 if _is64 else 0x10010)\n"
        "            if _c.windll.kernel32.GetThreadContext(\n"
        "                    _c.windll.kernel32.GetCurrentThread(), _buf):\n"
        "                _o = 0x48 if _is64 else 0x04\n"
        "                _w = 8 if _is64 else 4\n"
        "                for _i in range(4):\n"
        "                    _p = _o + _w * _i\n"
        "                    if int.from_bytes(\n"
        "                            _buf.raw[_p:_p + _w], 'little'):\n"
        "                        return True\n"
        "        elif _s.platform.startswith('linux'):\n"
        "            for _l in open('/proc/self/status'):\n"
        "                if _l.startswith('TracerPid:'):\n"
        "                    return int(_l.split(':')[1]) != 0\n"
        "    except Exception:\n"
        "        pass\n"
        "    return False\n\n")


def _anti_vm_source() -> str:
    return (
        "def _ap_is_vm():\n"
        "    import os as _ap_o\n"
        "    try:\n"
        "        _s = ''\n"
        "        if _ap_o.name == 'nt':\n"
        "            import winreg as _ap_w\n"
        "            try:\n"
        "                _k = _ap_w.OpenKey(_ap_w.HKEY_LOCAL_MACHINE,\n"
        "                    r'HARDWARE\\\\DESCRIPTION\\\\System\\\\BIOS')\n"
        "                for _n in ('SystemManufacturer', 'SystemProductName',\n"
        "                           'BIOSVendor', 'BIOSVersion'):\n"
        "                    try:\n"
        "                        _s += ' ' + str(_ap_w.QueryValueEx(_k, _n)[0])\n"
        "                    except Exception:\n"
        "                        pass\n"
        "            except Exception:\n"
        "                pass\n"
        "        else:\n"
        "            for _p in ('/sys/class/dmi/id/product_name',\n"
        "                       '/sys/class/dmi/id/sys_vendor',\n"
        "                       '/sys/class/dmi/id/board_vendor'):\n"
        "                try:\n"
        "                    with open(_p, 'r', encoding='utf-8', errors='ignore') as _f:\n"
        "                        _s += ' ' + _f.read()\n"
        "                except Exception:\n"
        "                    pass\n"
        "            try:\n"
        "                with open('/proc/cpuinfo', 'r', encoding='utf-8', errors='ignore') as _f:\n"
        "                    if 'hypervisor' in _f.read().lower():\n"
        "                        return True\n"
        "            except Exception:\n"
        "                pass\n"
        "        _s = _s.lower()\n"
        "        for _x in ('vmware', 'virtualbox', 'vbox', 'qemu', 'xen',\n"
        "                   'hyper-v', 'kvm', 'parallels', 'bochs'):\n"
        "            if _x in _s:\n"
        "                return True\n"
        "    except Exception:\n"
        "        return False\n"
        "    return False\n"
    )


def build_gate_source(opts) -> str:
    """生成原生脚本顶部的门禁源码（自包含，不依赖项目模块）。"""
    from .packer import _gate_msgs
    M = _gate_msgs(getattr(opts, "msg_lang", "zh") or "zh")
    needs_time = bool(opts.expiry or opts.license_pub)
    needs_fp = bool(opts.bind_fp or opts.license_pub)
    parts = [
        "import sys as _ap_sys, os as _ap_os\n",
    ]
    if opts.license_pub:
        parts.append("import base64 as _ap_b64, hashlib as _ap_h\n")
    if needs_time:
        parts.append("import time as _ap_t\n")
        parts.append(_time_runtime_source(
            opts.time_source, opts.time_url, opts.time_server,
            fn_name="_ap_time", fallback=opts.time_fallback))
    if needs_fp:
        parts.append(_fingerprint_runtime_source(opts.fp_components, "_ap_fp"))
    if opts.license_pub:
        parts.append(_ed25519_runtime_src("_ap_h"))
    if opts.outer_key:
        parts.append("_APEL_OUTER_ENV = %r\n" % opts.outer_key_env)
        parts.append("_APEL_OUTER_FILE = %r\n" % (opts.outer_key_file or ""))
        parts.append(_outer_key_source(opts))
    if opts.anti_vm:
        parts.append(_anti_vm_source())

    parts.append(
        "def _ap_refuse(_m, _code=3):\n"
        "    _ap_sys.stderr.write('ApeLock: ' + _m + '\\n')\n"
        "    raise SystemExit(_code)\n\n")
    if needs_time:
        parts.append(
            "try:\n"
            "    _ap_now = _ap_time()\n"
            "except Exception as _e:\n"
            "    _ap_refuse(" + repr(M["time_unavailable"].replace("{e}", "%s"))
            + " % str(_e), 8)\n")
    if opts.expiry:
        parts.append(
            "if _ap_now > _ap_t.mktime(_ap_t.strptime(" + repr(opts.expiry)
            + ", '%Y-%m-%d')):\n"
            "    _ap_refuse(" + repr(M["expired"].format(expiry=opts.expiry))
            + ", 8)\n")
    if opts.bind_fp and not opts.license_pub:
        parts.append(
            "if _ap_fp() != " + repr(opts.bind_fp) + ":\n"
            "    _ap_refuse(" + repr(M["fp_mismatch"]) + ", 7)\n")
    if opts.anti_vm:
        parts.append(
            "if _ap_is_vm():\n"
            "    _ap_refuse(" + repr(M["vm_detected"]) + ", 10)\n")
    if getattr(opts, "anti_debug", False):
        parts.append(_anti_debug_source())
        parts.append(
            "if _ap_anti_debug():\n"
            "    _ap_refuse(" + repr(M["debugger"]) + ", 5)\n")
    if opts.outer_key:
        parts.append("_ap_outer()\n")

    if opts.license_pub:
        revoked = tuple(str(x) for x in (opts.revoked_ids or ()))
        if opts.lic_name:
            parts.append(
                "_ap_exe = (_ap_sys.argv[0] if getattr(_ap_sys, 'argv', None)\n"
                "           else __file__)\n"
                "_ap_lic_dir = _ap_os.path.dirname(_ap_os.path.abspath(\n"
                "    _ap_exe if '__compiled__' in globals() else __file__))\n"
                "_ap_lic_path = _ap_os.path.join(_ap_lic_dir, %r)\n"
                % opts.lic_name)
        else:
            parts.append(
                "_ap_exe = (_ap_sys.argv[0] if getattr(_ap_sys, 'argv', None)\n"
                "           else __file__)\n"
                "_ap_lic_dir = _ap_os.path.dirname(_ap_os.path.abspath(\n"
                "    _ap_exe if '__compiled__' in globals() else __file__))\n"
                "_ap_lic_base = _ap_os.path.basename(\n"
                "    _ap_exe if '__compiled__' in globals() else __file__)\n"
                "_ap_lic_path = _ap_os.path.join(_ap_lic_dir, _ap_lic_base + '.lic')\n"
                "if not _ap_os.path.exists(_ap_lic_path):\n"
                "    _ap_lic_alt = _ap_os.path.join(\n"
                "        _ap_lic_dir, _ap_os.path.splitext(_ap_lic_base)[0] + '.lic')\n"
                "    if _ap_os.path.exists(_ap_lic_alt):\n"
                "        _ap_lic_path = _ap_lic_alt\n")
        parts.append(
            "if not _ap_os.path.exists(_ap_lic_path):\n"
            "    _ap_refuse(" + repr(M["lic_missing_native"]) + ", 3)\n"
            "_ap_lic = {}\n"
            "_ap_sig = b''\n"
            "try:\n"
            "    with open(_ap_lic_path, encoding='utf-8') as _lf:\n"
            "        for _line in _lf:\n"
            "            _line = _line.strip()\n"
            "            if not _line or _line.startswith('#') or '=' not in _line:\n"
            "                continue\n"
            "            _k, _v = _line.split('=', 1)\n"
            "            if _k == 'signature':\n"
            "                _ap_sig = _ap_b64.b64decode(_v)\n"
            "            else:\n"
            "                _ap_lic[_k] = _v\n"
            "except Exception:\n"
            "    _ap_refuse(" + repr(M["lic_parse"]) + ")\n"
            "_ap_fmt = _ap_lic.get('format', '2')\n"
            "if _ap_fmt == '4':\n"
            "    _ap_keys = ('format', 'product', 'license_id', 'not_before',\n"
            "                'expiry', 'machine_fp', 'features', 'notes', 'issued',\n"
            "                'kid', 'min_abx_version', 'container_binding')\n"
            "    _ap_head = b'APELOCK-LIC4\\n'\n"
            "elif _ap_fmt == '3':\n"
            "    _ap_keys = ('format', 'product', 'license_id', 'not_before',\n"
            "                'expiry', 'machine_fp', 'features', 'notes', 'issued')\n"
            "    _ap_head = b'APELOCK-LIC3\\n'\n"
            "else:\n"
            "    _ap_keys = ('product', 'expiry', 'machine_fp', 'notes', 'issued')\n"
            "    _ap_head = b'APELOCK-LIC2\\n'\n"
            "_ap_msg = _ap_head + b''.join(\n"
            "    (_k + '=' + _ap_lic.get(_k, '') + '\\n').encode()\n"
            "    for _k in _ap_keys)\n"
            "if _ap_fmt in ('3', '4') and _ap_lic.get('wrap_sig') == '1':\n"
            "    _ap_msg += ('wrap_sig=1\\nwrap=' + _ap_lic.get('wrap', '')"
            " + '\\n').encode()\n"
            "_ap_ok = False\n"
            "try:\n"
            "    from cryptography.hazmat.primitives.asymmetric.ed25519 import (\n"
            "        Ed25519PublicKey as _ap_EPK)\n"
            "    _ap_EPK.from_public_bytes(" + repr(opts.license_pub)
            + ").verify(_ap_sig, _ap_msg)\n"
            "    _ap_ok = True\n"
            "except Exception:\n"
            "    _ap_ok = _apel_ed25519_verify(" + repr(opts.license_pub)
            + ", _ap_msg, _ap_sig)\n"
            "if not _ap_ok:\n"
            "    _ap_refuse(" + repr(M["lic_bad_sig"]) + ")\n"
            "if _ap_fmt == '4':\n"
            "    _ap_kid = _ap_lic.get('kid', '')\n"
            "    _ap_exp_kid = __import__('hashlib').sha256("
            + repr(opts.license_pub) + ").hexdigest()[:32]\n"
            "    if len(_ap_kid) != 32 or _ap_kid != _ap_kid.lower() or any(\n"
            "            _c not in '0123456789abcdef' for _c in _ap_kid):\n"
            "        _ap_refuse(" + repr(M["lic_kid"]) + ")\n"
            "    if _ap_kid != _ap_exp_kid:\n"
            "        _ap_refuse(" + repr(M["lic_kid_mismatch"]) + ")\n"
            "    _ap_ma = _ap_lic.get('min_abx_version', '')\n"
            "    if _ap_ma and not _ap_ma.isdigit():\n"
            "        _ap_refuse(" + repr(M["lic_min_abx"]) + ")\n"
            "    _ap_cb = _ap_lic.get('container_binding', '')\n"
            "    if _ap_cb:\n"
            "        _ap_cbs = _ap_cb.split(':')\n"
            "        if len(_ap_cbs) != 2 or not (_ap_cbs[0] or _ap_cbs[1]):\n"
            "            _ap_refuse(" + repr(M["lic_binding"]) + ")\n"
            "        for _ap_seg in _ap_cbs:\n"
            "            _ap_seg = _ap_seg.lower()\n"
            "            if _ap_seg and (len(_ap_seg) != 32 or any(\n"
            "                    _c not in '0123456789abcdef' for _c in _ap_seg)):\n"
            "                _ap_refuse(" + repr(M["lic_binding"]) + ")\n"
            "if _ap_lic.get('not_before'):\n"
            "    try:\n"
            "        if _ap_now < _ap_t.mktime(_ap_t.strptime(\n"
            "                _ap_lic['not_before'], '%Y-%m-%d')):\n"
            "            _ap_refuse(" + repr(M["lic_not_yet"].replace("{d}", "%s"))
            + " % _ap_lic['not_before'])\n"
            "    except ValueError:\n"
            "        _ap_refuse(" + repr(M["lic_nb_fmt"]) + ")\n"
            "if _ap_lic.get('expiry'):\n"
            "    try:\n"
            "        if _ap_now > _ap_t.mktime(_ap_t.strptime(\n"
            "                _ap_lic['expiry'], '%Y-%m-%d')):\n"
            "            _ap_refuse(" + repr(M["lic_expired"].replace("{d}", "%s"))
            + " % _ap_lic['expiry'])\n"
            "    except ValueError:\n"
            "        _ap_refuse(" + repr(M["lic_exp_fmt"]) + ")\n"
            "if " + repr(opts.product) + " and _ap_lic.get('product') != "
            + repr(opts.product) + ":\n"
            "    _ap_refuse(" + repr(M["lic_product"]) + ")\n"
            "_ap_lid = _ap_lic.get('license_id', '')\n"
            "if _ap_lid and _ap_lid in " + repr(revoked) + ":\n"
            "    _ap_refuse(" + repr(M["lic_revoked"].replace("{d}", "%s"))
            + " % _ap_lid)\n"
            "_ap_bind = _ap_lic.get('machine_fp') or ''\n"
            "if _ap_bind and not __import__('hmac').compare_digest("
            "_ap_fp(), _ap_bind):\n"
            "    _ap_refuse(" + repr(M["lic_fp"]) + ", 7)\n")
    return "".join(parts) + "\n"


# ================================================================ 源码合并

def _preamble_index(body):
    """docstring / __future__ 之后的位置。"""
    at = 0
    if (body and isinstance(body[0], ast.Expr)
            and ast_is_str_const(getattr(body[0], "value", None))):
        at = 1
    while (at < len(body) and isinstance(body[at], ast.ImportFrom)
           and body[at].module == "__future__"):
        at += 1
    return at


def _insert_after_preamble_text(text: str, code: str) -> str:
    """把代码插入 docstring/future 之后，保留 shebang/coding/注释。"""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return code + "\n" + text
    at = _preamble_index(tree.body)
    lines = text.splitlines(True)
    if at:
        line_no = getattr(tree.body[at - 1], "end_lineno", None)
        if line_no is None:
            line_no = getattr(tree.body[at - 1], "lineno", 1)
        pos = line_no
    elif tree.body:
        pos = max(0, tree.body[0].lineno - 1)
    else:
        pos = len(lines)
    return "".join(lines[:pos]) + ("" if pos == 0 or lines[pos - 1].endswith("\n") else "\n") \
        + code + "\n\n" + "".join(lines[pos:])


def _unparse(tree) -> str:
    if not hasattr(ast, "unparse"):
        raise RuntimeError(
            "此 Python 版本没有 ast.unparse；native 的 AST 变换需要 Python 3.9+。\n"
            "可去掉 --strings/--flatten/--assert-call 等变换后重试。")
    return ast.unparse(tree)


def prepare_native_source(src_text: str, opts, rng: random.Random) -> str:
    """对用户源码做可逆 AST 变换，再插入门禁。返回可交给 Nuitka 的源码。"""
    for _attr, _flag in (("wrap_mode", "--wrap-mode"),
                         ("runtime_patch", "--runtime-patch")):
        if getattr(opts, _attr, ""):
            raise ValueError(
                "%s 需要 Python 加载器的运行期上下文，native 由 Nuitka "
                "直接编译，不经过加载器；请改用 pack/dir 加载器路线"
                % _flag)
    transforms = bool(opts.strings or opts.flatten or opts.assert_call
                      or opts.rename or opts.restrict or opts.assert_import
                      or getattr(opts, "obf_code", 1) >= 2
                      or getattr(opts, "obf_mode", "default") == "arith")
    if not transforms:
        return _insert_after_preamble_text(src_text, build_gate_source(opts))

    tree = ast.parse(src_text)
    if not opts.keep_docs:
        from .transforms import DocstringStripper
        tree = DocstringStripper().visit(tree)
        ast.fix_missing_locations(tree)
    if opts.rename:
        from .rename import rename_locals
        tree, _n, _ = rename_locals(tree, rng)
        ast.fix_missing_locations(tree)
    if opts.flatten:
        from .flatten import flatten_functions
        tree, _n = flatten_functions(
            tree, rng, min_blocks=max(1, opts.flatten_min_blocks))
        ast.fix_missing_locations(tree)
    if opts.assert_call or opts.restrict:
        from .assertions import inject_assert_call
        tree, _n = inject_assert_call(tree, rng)
        ast.fix_missing_locations(tree)
    _attr_prefix = ""
    if getattr(opts, "obf_code", 1) >= 2:
        from .attrcrypt import apply_attribute_obfuscation
        tree, _attr_prefix, _n_attrs = apply_attribute_obfuscation(
            tree, rng, opts, src_name=getattr(opts, "cur_file", "")
            or "native")
        ast.fix_missing_locations(tree)
    prefix = _attr_prefix
    if getattr(opts, "obf_mode", "default") == "arith":
        from .arith import apply_arithmetic_obfuscation
        tree, _arith_prefix, _n_arith = apply_arithmetic_obfuscation(
            tree, rng, opts, src_name=getattr(opts, "cur_file", "")
            or "native")
        prefix += _arith_prefix
        ast.fix_missing_locations(tree)
    if opts.assert_import or opts.restrict:
        from .assertions import build_import_guard_source
        prefix += build_import_guard_source(opts.project_modules, rng)
    if opts.strings:
        from .transforms import StringEncryptor, build_decoder_source, derive_strings_key
        seed = rng.getrandbits(128).to_bytes(16, "big")
        func = "".join(rng.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(12))
        bind_fp = opts.bind_fp if opts.keybind else ""
        key = derive_strings_key(seed, bind_fp)
        enc = StringEncryptor(
            key, func, include=opts.strings_include,
            exclude=opts.strings_exclude, min_len=opts.strings_min_len)
        tree = enc.visit(tree)
        ast.fix_missing_locations(tree)
        prefix += build_decoder_source(
            seed, func, rng, bind_fp=bind_fp,
            fp_components=opts.fp_components) + "\n\n"

    gate = build_gate_source(opts)
    prefix += gate
    if prefix:
        body = list(tree.body)
        at = _preamble_index(body)
        body[at:at] = ast.parse(prefix).body
        tree.body = body
        ast.fix_missing_locations(tree)
    return _unparse(tree) + "\n"


# ================================================================ Nuitka 调用

# v1.11.70：Nuitka 在**找不到 C 编译器**时会打印 FATAL 然后**不退出**
# （实测 >15 分钟无任何输出，管道始终不 EOF）。只靠超时兜底要等一小时，
# 而且拿不到原因。命中这些标记立刻杀掉整棵进程树，几秒内失败。
_NUITKA_FAIL_FAST = (
    "FATAL:",
    "cannot locate suitable C compiler",
    "no suitable C compiler",
    "could not find a C compiler",
)

_msvc_env_cache = {}


def _build_timeout() -> float:
    """构建子进程超时（秒）。``APELOCK_BUILD_TIMEOUT`` 可覆盖；0 = 不限。"""
    raw = os.environ.get("APELOCK_BUILD_TIMEOUT", "").strip()
    if raw:
        try:
            val = float(raw)
        except ValueError:
            val = 3600.0
    else:
        val = 3600.0
    return val if val > 0 else None


def _msvc_env():
    """带 MSVC/SDK 环境变量的 env 副本（按需计算并缓存）。

    v1.11.70 修复：此前 ``build_native`` 直接 ``dict(os.environ)``，**没有**
    配 MSVC 的 INCLUDE/LIB/PATH，于是 Nuitka 探测不到 cl.exe，报
    ``FATAL: Error, cannot locate suitable C compiler``。而 ``packbin``
    一直调 ``ensure_msvc_env()``，两条路径行为不一致——这才是「Windows
    SDK 缺失」表象的真正原因（SDK 其实装着，只是没进环境）。

    探测只读、结果进程内复用；非 Windows 原样返回。
    """
    if "env" in _msvc_env_cache:
        return dict(_msvc_env_cache["env"])
    try:
        from .msvc_env import ensure_msvc_env
        env = ensure_msvc_env()
    except Exception:                                   # noqa: BLE001
        env = dict(os.environ)
    _msvc_env_cache["env"] = dict(env)
    return dict(env)


def _nuitka_diag(what: str, tail: str, first_line: str = "") -> str:
    """把 Nuitka 失败输出转成「原因 + 影响 + 修复建议」的可读文本。"""
    try:
        from .packdiag import PackDiag, diag_payload, parse_nuitka_error
        diag = parse_nuitka_error(tail) or PackDiag.COMPILE_FAILED
        p = diag_payload(diag)
    except Exception:                                   # noqa: BLE001
        return "%s失败：\n%s" % (what, tail)
    lines = ["%s失败（诊断码 %s）" % (what, p["code"])]
    if first_line:
        lines.append("触发标记：" + first_line.strip()[:300])
    lines.append("影响：" + p["impact"])
    for i, fix in enumerate(p["fix"], 1):
        lines.append("  建议%d：%s" % (i, fix))
    if tail.strip():
        lines.append("--- 输出尾部 ---")
        lines.append(tail.strip()[-2500:])
    return "\n".join(lines)


def _run_nuitka(cmd, what="Nuitka 编译", env=None):
    """执行 Nuitka 命令：配好 MSVC、带超时、命中 FATAL 立即终止。

    失败一律转 ``RuntimeError``，消息里带诊断码与输出尾部——绝不把
    ``ProcTimeout``/``ProcFailFast`` 原样抛给上层（那只会变成一串
    traceback，用户看不到「装 VS Build Tools」这类可操作建议）。
    """
    env = _msvc_env() if env is None else env
    try:
        return run_proc(cmd, env=env, timeout=_build_timeout(),
                        fail_fast=_NUITKA_FAIL_FAST)
    except ProcFailFast as e:
        raise RuntimeError(_nuitka_diag(what, e.tail(), e.line))
    except ProcTimeout as e:
        raise RuntimeError(
            "%s超时（>%ss），已终止整棵进程树。可用 "
            "APELOCK_BUILD_TIMEOUT=<秒> 调整上限。\n--- 输出尾部 ---\n%s"
            % (what, e.timeout, (e.tail() or "（无输出）").strip()))


def _assume_downloads_flag() -> list:
    """v1.11.58：供应链/可复现构建开关。

    Nuitka 默认允许在构建时联网下载 ccache/gcc/依赖
    （``--assume-yes-for-downloads``）；高安全构建机可用
    ``APELOCK_NUITKA_ALLOW_DOWNLOADS=0`` 强制离线，缺工具时显式失败
    而不是静默拉取外部代码。
    """
    allow_dl = os.environ.get(
        "APELOCK_NUITKA_ALLOW_DOWNLOADS", "1").strip().lower()
    if allow_dl in ("0", "false", "no", "off"):
        return []
    return ["--assume-yes-for-downloads"]


def _nuitka_command(source: str, out_dir: str, onefile: bool,
                    standalone: bool, output_name: str, extra,
                    builtin: bool = False) -> list:
    """构造编译命令。

    builtin=True：走 ``apelock/_vendor/nuitka-4.4.1`` 内置源码（子进程隔离，
    无需 pip install nuitka）；默认 False 保持原有 ``python -m nuitka`` 行为。
    """
    if builtin:
        from ._nuitka_builtin import nuitka_prefix
        cmd = nuitka_prefix()
    else:
        cmd = [sys.executable, "-m", "nuitka"]
    cmd += _assume_downloads_flag()
    cmd += ["--remove-output",
            "--output-dir=" + out_dir]
    if standalone or onefile:
        cmd.append("--standalone")
    if onefile:
        cmd.append("--onefile")
    if output_name:
        cmd.append("--output-filename=" + output_name)
    cmd += list(extra or ())
    cmd.append(source)
    return cmd


def _native_product(out_dir: str, stem: str, onefile: bool,
                    standalone: bool, output_name: str):
    """推断 Nuitka 产物路径（找不到返回空串，不伪造）。

    产物定位修复：**源 stem** 与 **输出名** 必须分开推导。
    Nuitka 的 ``.dist`` 目录名来自合并后的脚本 ``<stem>_apelock.py``，
    而 ``--output-filename`` 只改 EXE 文件名。旧实现把 output_name
    同时当目录名和文件名，传 ``--output-name hello_native`` 时去找
    ``hello_native.dist/hello_native.exe``，真实产物却在
    ``hello_apelock.dist/hello_native.exe`` → info["exe"] 为空，
    build_native 不写 SHA256/清单，CLI smoke 又自行拼错路径。
    """
    source_stem = stem + "_apelock"
    exe_name = output_name or source_stem
    exts = [".exe", ".bin", ""] if os.name == "nt" else [".bin", ""]

    def variants(name):
        low = name.lower()
        if any(low.endswith(e) for e in exts if e):
            return [name]
        return [name + e for e in exts]

    bases = []
    if onefile or not standalone:
        bases.append(os.path.join(out_dir, exe_name))
    else:
        bases.append(os.path.join(out_dir, source_stem + ".dist", exe_name))
        # 兜底：不同 Nuitka 版本可能用别的 .dist 名；只扫 .dist 子目录，
        # 且不凭空伪造产物。先优先源 stem 对应目录，再按时间倒序找。
        others = []
        try:
            for n in os.listdir(out_dir):
                if not n.endswith(".dist") or n == source_stem + ".dist":
                    continue
                p = os.path.join(out_dir, n)
                if os.path.isdir(p):
                    others.append(p)
            def _mtime(p):
                try:
                    return os.path.getmtime(p)
                except OSError:
                    return 0
            others.sort(key=_mtime, reverse=True)
        except OSError:
            others = []
        for d in others:
            bases.append(os.path.join(d, exe_name))
            if output_name:
                bases.append(os.path.join(d, source_stem))
        # standalone 偶尔也把 EXE 直接放根目录；最后兜底一次。
        bases.append(os.path.join(out_dir, exe_name))
    for base in bases:
        for cand in variants(base):
            if os.path.isfile(cand):
                return cand
    return ""


def _sha256_sidecar(path: str) -> str:
    """为原生产物写 ``<file>.sha256``（分发/签名前置校验）。"""
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    digest = h.hexdigest()
    with open(path + ".sha256", "w", encoding="utf-8", newline="\n") as f:
        f.write(digest + "\n")
    return digest


def _gate_with_builtin_fallback(allow_untested: bool = False) -> dict:
    """先校验外部 Nuitka；缺失时回退到随包内置 vendor（4.4.1）。

    v1.11.61 外部工具闸门保留 fail-closed 语义；v1.11.59 起随包已带
    内置 Nuitka，干净构建机未 pip install 时也能编译，不必强行联网装包。
    """
    try:
        info = _nuitka_gate(allow_untested=allow_untested)
    except _NuitkaGateError:
        return _nuitka_gate(allow_untested=allow_untested,
                            builtin_fallback=True)
    # v1.11.63：allow_untested=True 时外部缺失不抛异常（只给 warn），
    # 但结果没有 source；此时也必须回退内置，否则闸门放行、命令却
    # 仍找外部 Nuitka，构建在 clean 机上失败。
    if not info.get("source"):
        return _nuitka_gate(allow_untested=allow_untested,
                            builtin_fallback=True)
    return info


def build_native(src_path: str, opts, *, out_dir: str = "", onefile: bool = False,
                 standalone: bool = False, output_name: str = "",
                 nuitka_args=(), keep_source: bool = False,
                 allow_untested_nuitka: bool = False) -> dict:
    """编译单个 Python 脚本为原生可执行文件。返回构建信息 dict。"""
    from .core import read_source

    # v1.11.61：Nuitka 是 AGPLv3+ 外部工具。先过版本闸门再读源码/编译，
    # 范围外默认 fail-closed，避免在未验证版本上产出不可复现的产物。
    # v1.11.62：外部 Nuitka 缺失时回退到内置 vendor，并让编译命令走同一后端。
    gate_info = _gate_with_builtin_fallback(allow_untested_nuitka)
    builtin = gate_info.get("source") == "builtin vendor"

    if not src_path.lower().endswith(".py"):
        raise ValueError("native 目前只支持单个 .py 文件（项目目录请用 dir 模式 + --rt c）")
    src_text = read_source(src_path)
    rng = random.Random(opts.seed) if opts.seed is not None else random.Random()
    merged = prepare_native_source(src_text, opts, rng)

    out_dir = os.path.abspath(out_dir or "dist")
    os.makedirs(out_dir, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="apelock_native_")
    stem = os.path.splitext(os.path.basename(src_path))[0]
    merged_path = os.path.join(tmp, stem + "_apelock.py")
    try:
        with open(merged_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(merged)
        cmd = _nuitka_command(merged_path, out_dir, onefile, standalone,
                              output_name, nuitka_args, builtin=builtin)
        # v1.11.70：env 由 _run_nuitka 统一注入 MSVC/SDK 环境（此前只用
        # os.environ，Nuitka 找不到 cl.exe → FATAL 后挂死）。
        # v1.11.58：把原脚本目录加入构建期 PYTHONPATH。Nuitka 用合并后
        # 的临时文件作为主脚本，主脚本目录=临时目录；同目录兄弟模块
        # （import helper）在 standalone 时不会被收集，产物运行期报
        # ModuleNotFoundError。加入原目录后与「直接运行脚本」的
        # sys.path[0] 语义一致。
        env = _msvc_env()
        src_dir = os.path.dirname(os.path.abspath(src_path))
        prev = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = src_dir + (os.pathsep + prev if prev else "")
        r = _run_nuitka(cmd, env=env)
        if r.returncode != 0:
            tail = (r.stderr or r.stdout or "")[-3000:]
            raise RuntimeError(_nuitka_diag(
                "Nuitka 编译", tail,
                "退出码 %d" % r.returncode))
        if keep_source:
            shutil.copy(merged_path, os.path.join(out_dir, stem + "_apelock.py"))
        info = {"source": src_path, "merged_source": merged_path,
                "output_dir": out_dir, "command": cmd,
                "nuitka": gate_info,
                "stdout": r.stdout, "stderr": r.stderr}
        product = _native_product(out_dir, stem, onefile, standalone,
                                  output_name)
        if product:
            info["exe"] = product
            info["sha256"] = _sha256_sidecar(product)
            # v1.11.61：构建清单（版本/命令/源码与产物哈希），便于复现与审计。
            manifest = _nuitka_build_manifest(
                backend="nuitka",
                version=gate_info["version"],
                command=cmd,
                source=src_path,
                product=product,
                merged_source=merged_path,
                extra=nuitka_args,
                apelock_version=_APELOCK_VERSION)
            try:
                info["manifest"] = _nuitka_write_manifest(
                    _nuitka_manifest_path(product), manifest)
            except Exception as e:          # noqa: BLE001
                # 产物已成功生成；清单失败只记录，不把构建判为失败。
                info["manifest_error"] = str(e)
        return info
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ================================================================ 方案 F：模块级原生拆分

def _nuitka_module_command(py_path: str, out_dir: str, extra,
                           builtin: bool = False) -> list:
    if builtin:
        from ._nuitka_builtin import nuitka_prefix
        cmd = nuitka_prefix()
    else:
        cmd = [sys.executable, "-m", "nuitka"]
    cmd += _assume_downloads_flag()
    cmd += ["--remove-output",
            "--module",
            "--output-dir=" + out_dir]
    cmd += list(extra or ())
    cmd.append(py_path)
    return cmd


def _latest_ext_file(out_dir: str, stem: str):
    """在 out_dir 里找 stem 的扩展模块产物（<stem>.<tag>.pyd/.so）。

    以 ``stem`` 或 ``stem.`` 开头才命中（util 不会误吞 util_extra）。
    返回 (绝对路径, 文件名)；找不到返回 None。
    """
    best = None
    try:
        names = os.listdir(out_dir)
    except OSError:
        return None
    for name in names:
        if not name.endswith((".pyd", ".so")):
            continue
        if not (name == stem + ".pyd" or name == stem + ".so"
                or name.startswith(stem + ".")):
            continue
        path = os.path.join(out_dir, name)
        try:
            mt = os.path.getmtime(path)
        except OSError:
            continue
        if best is None or mt > best[0]:
            best = (mt, path, name)
    if best is None:
        return None
    return best[1], best[2]


def _smoke_import(final_dir: str, stem: str) -> str:
    """冒烟：扩展模块能否按文件 stem 直接 import。失败返回原因，成功返回 ""。"""
    code = ("import sys; sys.path.insert(0, %r)\n"
            "import importlib as _il\n"
            "_il.import_module(%r)\n"
            "print('ok')\n" % (final_dir, stem))
    r = run_proc([sys.executable, "-c", code])
    if r.returncode == 0 and "ok" in (r.stdout or ""):
        return ""
    tail = ((r.stderr or "") or (r.stdout or "")).strip()[-1500:]
    return tail or "动态导入冒烟失败（无输出）"


def build_native_modules(jobs, nuitka_args=(), smoke: bool = True,
                         allow_untested_nuitka: bool = False) -> list:
    """方案 F：把一批 .py 编译为 Nuitka 扩展模块（.pyd / .so）。

    ``jobs = [(py_file, final_dir), ...]``：产物直接落在每个模块自己的
    最终目录（如输出目录树内），Python 的导入机制会优先按
    ExtensionFileLoader 加载同目录下的 .pyd/.so。

    诚实边界：模块级 native 是**模块级**不可逆（不是函数级 BCC）；
    本函数**不带任何门禁**——许可证/绑定门禁应放在入口程序，
    由 pack/dir 的加载器执行。

    返回 ``[{"src", "dir", "path", "file", "smoke"}, ...]``；编译失败抛
    ``RuntimeError``。``smoke=False`` 跳过导入冒烟（单元测试用）。
    """
    gate_info = _gate_with_builtin_fallback(allow_untested_nuitka)
    builtin = gate_info.get("source") == "builtin vendor"
    results = []
    for py_file, final_dir in jobs:
        py_file = os.path.abspath(py_file)
        if os.path.basename(py_file) == "__init__.py":
            raise ValueError(
                "native --module 不能编译 __init__.py（包结构由入口保护）")
        stem = os.path.splitext(os.path.basename(py_file))[0]
        final_dir = os.path.abspath(final_dir)
        os.makedirs(final_dir, exist_ok=True)
        cmd = _nuitka_module_command(py_file, final_dir, nuitka_args,
                                     builtin=builtin)
        r = _run_nuitka(cmd, what="Nuitka 模块编译")
        if r.returncode != 0:
            tail = ((r.stderr or "") or (r.stdout or "")).strip()[-3000:]
            raise RuntimeError(
                "Nuitka 模块编译失败（退出码 %d）：%s\n%s"
                % (r.returncode, py_file, tail))
        hit = _latest_ext_file(final_dir, stem)
        if hit is None:
            raise RuntimeError(
                "Nuitka 未产出 %s 的扩展模块；检查 --output-dir 与产物名" % py_file)
        path, fname = hit
        # ---- 第 2 项：BCC .pyd 完整性校验。生成 .sha256 哈希文件，
        # 运行端加载模块前可校验，防止 .pyd 被篡改。----
        import hashlib as _hashlib
        _h = _hashlib.sha256()
        with open(path, "rb") as _f:
            for _chunk in iter(lambda: _f.read(65536), b""):
                _h.update(_chunk)
        _sha_path = path + ".sha256"
        with open(_sha_path, "w") as _sf:
            _sf.write(_h.hexdigest() + "\n")
        note = _smoke_import(final_dir, stem) if smoke else ""
        manifest = _nuitka_build_manifest(
            backend="nuitka-module",
            version=gate_info["version"],
            command=cmd,
            source=py_file,
            product=path,
            extra=nuitka_args,
            apelock_version=_APELOCK_VERSION)
        entry = {"src": py_file, "dir": final_dir, "path": path,
                 "file": fname, "smoke": note,
                 "sha256": _sha_path,
                 "nuitka": gate_info}
        try:
            entry["manifest"] = _nuitka_write_manifest(
                _nuitka_manifest_path(path), manifest)
        except Exception as e:              # noqa: BLE001
            entry["manifest_error"] = str(e)
        results.append(entry)
    return results
