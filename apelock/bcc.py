# -*- coding: utf-8 -*-
"""BCC Mode 原型：函数级 C 编译（v1.11.8，对标 PyArmor BCC Mode）。

把指定函数提取到独立 .py，Nuitka `--module` 编译为 .pyd/.so，
生成 stub 替换原函数调用点。

    apelock bcc app.py --functions hot_path,compute -o dist/

诚实边界：
- 白名单函数须无装饰器/生成器/async/非 const 默认值（同 --dyn 白名单）
- stub 动态 import（__import__ 延迟），运行端需 .pyd/.so 与产物同目录
- Nuitka 只编译当前平台/当前 CPython
"""

import ast
import base64
import os
import sys

from .dynenc import _bound_names, _extract_code


def _vendor_pub_bytes(vendor_priv):
    """从私钥对象提取 32B 公钥原始字节（cryptography Ed25519）。"""
    return vendor_priv.public_key().public_bytes(
        __import__("cryptography.hazmat.primitives.serialization",
                   fromlist=["Encoding"]).Encoding.Raw,
        __import__("cryptography.hazmat.primitives.serialization",
                   fromlist=["PublicFormat"]).PublicFormat.Raw)


def bcc_extract(src_text: str, function_names: list) -> dict:
    """从源码提取指定函数为独立 .py 文本。

    返回 {"function_name": {"source": "..."}}，提取失败的函数不出现。
    """
    if not hasattr(ast, "unparse"):
        raise RuntimeError("BCC 需要 3.9+ 构建端（ast.unparse）")
    tree = ast.parse(src_text)
    import_lines = _top_imports(tree)
    wanted = set(function_names)
    found = {}
    _walk(tree, frozenset(), wanted, found, import_lines)
    return found


def _walk(node, scope, wanted, found, import_lines):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        if node.name in wanted and node.name not in found \
                and not node.decorator_list:
            try:
                frag = ast.unparse(node)
                code, kind, fv = _extract_code(frag, node.name)
                if not fv and kind == "sync":
                    source = import_lines + "\n\n" + frag + "\n"
                    found[node.name] = {"source": source}
            except Exception:       # noqa: BLE001
                pass
        inner = scope | _bound_names(node)
        for stmt in ast.iter_child_nodes(node):
            _walk(stmt, inner, wanted, found, import_lines)
    elif isinstance(node, ast.ClassDef):
        for stmt in ast.iter_child_nodes(node):
            # 方法不支持 BCC（self 语义无法在模块级还原），
            # 不提取 → 上层报"无法提取"，避免静默破坏类定义
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            _walk(stmt, scope, wanted, found, import_lines)
    else:
        for child in ast.iter_child_nodes(node):
            _walk(child, scope, wanted, found, import_lines)


def bcc_auto_functions(src_text: str) -> list:
    """返回源码中**所有可提取**的函数名（``--bcc-functions auto``）。

    复用 :func:`bcc_extract` 的判定，保证自动模式与显式名单完全一致：
    类方法（self 语义无法在模块级还原）、装饰器、生成器/async、闭包
    自由变量、非常量默认值都会被自动排除，不会因为 auto 而构建失败。
    """
    tree = ast.parse(src_text)
    names = sorted({node.name for node in ast.walk(tree)
                    if isinstance(node, (ast.FunctionDef,
                                         ast.AsyncFunctionDef))})
    if not names:
        return []
    return sorted(bcc_extract(src_text, names))


def _top_imports(tree: ast.Module) -> str:
    lines = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            try:
                lines.append(ast.unparse(node))
            except Exception:   # noqa: BLE001
                pass
    return "\n".join(dict.fromkeys(lines))


def _lic_anchor_src(fn_name: str, pyd_sha256: str) -> str:
    """生成许可证锚定检查源码（v1.11.25）。

    要求运行端 .lic 的 features 行包含 ``bcc=<fn>:<sha256>``，且 sha
    与构建期内嵌值一致。定位顺序：
    ``APELOCK_LIC`` → ``__main__._lic_path`` → stub 同目录
    ``license.lic`` → stub 同目录任意 ``*.lic``。

    诚实边界：stub 是明文 Python，patch 掉本调用仍可行（与门禁同级）；
    它的价值是让**许可证本身**成为 BCC 模块的信任根——没有 vendor
    签发的对应 .lic，正常流程无法加载 .pyd。
    """
    want = repr(fn_name + ":" + pyd_sha256)
    return (
        "def _apBccLicCheck():\n"
        "    import os as _o, sys as _sys, glob as _gl\n"
        "    _want = " + want + "\n"
        "    _c = []\n"
        "    _env = _o.environ.get('APELOCK_LIC')\n"
        "    if _env:\n"
        "        _c.append(_env)\n"
        "    _main = _sys.modules.get('__main__')\n"
        "    _lp = getattr(_main, '_lic_path', '') if _main is not None else ''\n"
        "    if _lp:\n"
        "        _c.append(_lp)\n"
        "    _self = globals().get('__file__', '') or ''\n"
        "    _d = _o.path.dirname(_o.path.abspath(_self)) if _self else ''\n"
        "    if _d:\n"
        "        _c.append(_o.path.join(_d, 'license.lic'))\n"
        "        try:\n"
        "            _c.extend(sorted(_gl.glob(_o.path.join(_d, '*.lic'))))\n"
        "        except OSError:\n"
        "            pass\n"
        "    _seen = set()\n"
        "    for _p in _c:\n"
        "        if not _p or _p in _seen:\n"
        "            continue\n"
        "        _seen.add(_p)\n"
        "        if not _o.path.isfile(_p):\n"
        "            continue\n"
        "        try:\n"
        "            with open(_p, encoding='utf-8', errors='replace') as _fh:\n"
        "                for _ln in _fh:\n"
        "                    _s = _ln.strip()\n"
        "                    if not _s.startswith('features='):\n"
        "                        continue\n"
        "                    for _f in _s[9:].split(','):\n"
        "                        _f = _f.strip()\n"
        "                        if _f.startswith('bcc=') and _f[4:] == _want:\n"
        "                            return\n"
        "        except OSError:\n"
        "            pass\n"
        "    raise RuntimeError('ApeLock: BCC license anchor missing/mismatch'\n"
        "                       ' (features bcc=<fn>:<sha>)')\n"
        "_apBccLicCheck()\n"
    )


def bcc_stub(fn_name: str, pyd_sha256: str = "",
             vendor_sig: str = "", vendor_pub_b64: str = "",
             lic_anchor: bool = False) -> str:
    """生成 stub .py：动态加载同名 .pyd/.so + 完整性校验。

    校验三层（v1.11.25）：
    1. SHA256 摘要比对（自引用，patch 可绕——基础层）
    2. vendor_sig（Ed25519 over pyd 字节，公钥内嵌）——patch 掉本
       stub 的验签调用是可能的（与门禁同级），但**伪造新 pyd 的
       签名需要 vendor 私钥**（不可行）。
    3. lic_anchor：.lic 的 features 必须含 ``bcc=<fn>:<sha>``，
       与内嵌 sha 一致（构建端 ``--license`` 时自动启用）。
    注意：Nuitka 编译模块的 __file__/__spec__.origin 保真指向原 .py，
    因此用 EXTENSION_SUFFIXES 在 sys.path 上定位真实 .pyd/.so。
    """
    vendor_check = ""
    if vendor_sig and vendor_pub_b64:
        # _apVendorVerify 由 bcc_emit_stubs 注入合并 stub 头部
        # （自包含纯 Python Ed25519——客户机未必装有 apelock 包）
        vendor_check = (
            "_apSig = _apb64.b64decode('{sig}')\n"
            "_apPub = _apb64.b64decode('{pub}')\n"
            "if not _apVendorVerify(_apPub, open(_pyd_path, 'rb').read(), "
            "_apSig):\n"
            "    raise RuntimeError("
            "'ApeLock: BCC vendor signature check failed')\n"
        ).format(sig=vendor_sig, pub=vendor_pub_b64)
    sha_check = ""
    if pyd_sha256:
        sha_check = (
            "import hashlib as _h, os as _os, sys as _sys\n"
            "from importlib.machinery import EXTENSION_SUFFIXES as _es\n"
            "_pyd_path = ''\n"
            "for _d in _sys.path:\n"
            "    if not _d or not _os.path.isdir(_d):\n"
            "        continue\n"
            "    for _s in _es:\n"
            "        _c = _os.path.join(_d, '{name}_bcc' + _s)\n"
            "        if _os.path.isfile(_c):\n"
            "            _pyd_path = _c\n"
            "            break\n"
            "    if _pyd_path:\n"
            "        break\n"
            "if _pyd_path and _h.sha256(open(_pyd_path, 'rb').read())"
            ".hexdigest() != '{sha}':\n"
            "    raise RuntimeError("
            "'ApeLock: BCC module integrity check failed')\n".format(
                name=fn_name, sha=pyd_sha256)
        )
    lic_check = ""
    if lic_anchor and pyd_sha256:
        lic_check = _lic_anchor_src(fn_name, pyd_sha256)
    return (
        "# ApeLock BCC stub（auto-generated）\n"
        "{lic_check}"
        "_mod = importlib.import_module('{name}_bcc')\n"
        "{sha_check}"
        "{vendor_check}"
        "{name} = _mod.{name}\n".format(
            name=fn_name, sha_check=sha_check, vendor_check=vendor_check,
            lic_check=lic_check)
    )


def bcc_compile(src_text: str, function_names: list, out_dir: str,
                nuitka_args=(), timeout: int = 600,
                vendor_priv=None, lic_anchor: bool = False,
                builtin: bool = False,
                allow_untested_nuitka: bool = False) -> dict:
    """提取 → Nuitka --module 编译 → stub 生成。

    vendor_priv 非空时（Ed25519 私钥对象）为每个 .pyd 产出外部签名
    ``<name>_bcc.sig``（Ed25519 over pyd 字节），stub 内嵌公钥验签——
    相比自引用 SHA256（patch stub 即可绕过），攻击者修改 .pyd 后无法
    用 vendor 密钥重签。

    lic_anchor=True 时（v1.11.25，pack 带 ``--license`` 自动启用）stub
    还会要求 .lic 的 features 含 ``bcc=<fn>:<sha>``，把 pyd 哈希锚定
    进许可证；无许可证的 BCC 用法不受影响。诚实边界：stub 本身是
    明文 Python，patch 掉验签/锚定调用仍是可能的（与 PyArmor 门禁同级）。

    builtin=True 时用随包内置的 Nuitka 4.4.1 编译（无需 pip install），
    与 ``pack --format bin`` 的"全内置"目标一致；默认 False 优先外部，
    但外部缺失时同样回退内置 vendor（v1.11.63 起两种格式都免安装）。

    返回 {"compiled": {name: pyd_path}, "stubs": {name: stub_text},
          "failed": [name...]}。
    """
    from .compat import run_proc
    from .native import _nuitka_command, _gate_with_builtin_fallback
    from . import nuitka_tool
    from .packer import VERSION as _APELOCK_VERSION
    # v1.11.61：BCC 同样走 Nuitka 版本闸门，避免绕过 native/package 的
    # fail-closed 策略。v1.11.63：两种格式统一用回退闸门——外部缺失时
    # --format py 的 BCC 也用内置 vendor 4.4.1（此前只有 bin 能回退）。
    gate_info = _gate_with_builtin_fallback(allow_untested_nuitka)
    builtin = builtin or gate_info.get("source") == "builtin vendor"
    extracted = bcc_extract(src_text, function_names)
    os.makedirs(out_dir, exist_ok=True)
    compiled = {}
    stubs = {}
    failed = []

    errors = {}
    for name, info in sorted(extracted.items()):
        mod_src = os.path.join(out_dir, name + "_bcc.py")
        with open(mod_src, "w", encoding="utf-8") as f:
            f.write(info["source"])
        cmd = _nuitka_command(mod_src, out_dir, False, False,
                              "", list(nuitka_args), builtin=builtin)
        # --module 模式（产物自动命名 <module>.pyd/.so，
        # --output-filename 与 --module 冲突故不传）
        if "--module" not in cmd:
            cmd.insert(len(cmd) - 1, "--module")
        try:
            r = run_proc(cmd, timeout=timeout)
            if r.returncode != 0:
                tail = (r.stderr or r.stdout or "")[-2000:]
                raise RuntimeError("Nuitka 退出码 %d:\n%s"
                                   % (r.returncode, tail))
        except Exception as e:                          # noqa: BLE001
            errors[name] = str(e)
            failed.append(name)
            continue
        # 找产物
        ext = ".pyd" if sys.platform == "win32" else ".so"
        pyd = None
        for search_dir in (out_dir, os.path.join(out_dir, name + "_bcc.dist"),
                           os.getcwd()):
            if not os.path.isdir(search_dir):
                continue
            for f in os.listdir(search_dir):
                if f.startswith(name + "_bcc.") and f.endswith(ext):
                    pyd = os.path.join(search_dir, f)
                    break
            if pyd:
                break
        if pyd:
            import hashlib
            pyd_sha = hashlib.sha256(open(pyd, "rb").read()).hexdigest()
            compiled[name] = pyd
            if vendor_priv is not None:
                sig = vendor_priv.sign(open(pyd, "rb").read())
                with open(pyd + ".sig", "wb") as sf:
                    sf.write(sig)
                stubs[name] = bcc_stub(
                    name, pyd_sha256=pyd_sha,
                    vendor_sig=base64.b64encode(sig).decode("ascii"),
                    vendor_pub_b64=base64.b64encode(
                        _vendor_pub_bytes(vendor_priv)).decode("ascii"),
                    lic_anchor=lic_anchor)
            else:
                stubs[name] = bcc_stub(name, pyd_sha256=pyd_sha,
                                       lic_anchor=lic_anchor)
            # v1.11.61：构建清单（失败只忽略，不拖垮已成功的编译）。
            try:
                manifest = nuitka_tool.build_manifest(
                    backend="nuitka-bcc",
                    version=gate_info.get("version", ""),
                    command=cmd,
                    source=mod_src,
                    product=pyd,
                    extra=nuitka_args,
                    apelock_version=_APELOCK_VERSION)
                nuitka_tool.write_manifest(
                    nuitka_tool.manifest_path_for(pyd), manifest)
            except Exception:              # noqa: BLE001
                pass
            # 中间源码不留在产物目录（防源码泄露）
            try:
                os.remove(mod_src)
            except OSError:
                pass
        else:
            failed.append(name)
            errors[name] = "Nuitka 编译完成但未找到 %s 产物" % (name + "_bcc")

    # 提取失败（装饰器/生成器/async/非 const 默认值）也算 failed
    for name in function_names:
        if name and name not in extracted and name not in failed:
            failed.append(name)
            errors[name] = "无法提取（装饰器/生成器/async/闭包自由变量）"
    return {"compiled": compiled, "stubs": stubs, "failed": failed,
            "errors": errors, "nuitka": gate_info}


def bcc_features(out_dir: str) -> list:
    """扫描产物目录中的 BCC 模块，返回 ``bcc=<fn>:<sha256>`` 列表。

    用于签发许可证时把 pyd/so 哈希锚定进 features（v1.11.25）。
    同时覆盖 Windows ``.pyd`` 与 Linux/macOS 的 ``.so``（含
    ``cpython-312-x86_64-linux-gnu.so`` 这类 ABI 后缀）。
    """
    import glob
    import hashlib
    import re
    found = {}
    pats = ("*_bcc*.pyd", "*_bcc*.so")
    for pat in pats:
        for path in sorted(glob.glob(os.path.join(out_dir, pat))):
            base = os.path.basename(path)
            m = re.match(r"(.+?)_bcc(?:\.|$)", base)
            if not m:
                continue
            name = m.group(1)
            if name in found:
                continue
            with open(path, "rb") as f:
                found[name] = hashlib.sha256(f.read()).hexdigest()
    return ["bcc=%s:%s" % (n, found[n]) for n in sorted(found)]


def merge_bcc_features(features: str, bcc_dir: str = "") -> str:
    """把 ``--bcc-dir`` 扫描到的锚定项合并进 features 串。

    * 未给 bcc_dir：原样返回（无 BCC 的签发流程零变化）；
    * 给了 bcc_dir：替换已有 ``bcc=`` 项（重建后重新签发场景），
      保留其他功能位顺序。
    """
    if not bcc_dir:
        return features
    parts = [p.strip() for p in (features or "").split(",")
             if p.strip() and not p.strip().startswith("bcc=")]
    parts.extend(bcc_features(bcc_dir))
    return ",".join(parts)


def bcc_emit_stubs(stubs: dict, out_dir: str) -> str:
    """把所有函数 stub 合并写入产物目录 `_apelock_bcc.py`（单文件）。

    载荷内通过 `from _apelock_bcc import <fn>` 引用 BCC 编译后的函数；
    stub 内做 SHA256 完整性校验（v1.11.10）+ 延迟 import。
    返回 stub 模块路径。
    """
    path = os.path.join(out_dir, "_apelock_bcc.py")
    from .packer import _B_COMPRESSED_HEX, _ed25519_funcs_src
    header = (
        "# ApeLock BCC stubs（auto-generated，勿手改）\n"
        "import importlib\n"
        # 自包含 Ed25519 验签（客户机无需 apelock 包）——与
        # apelock.license 签发侧逐字节对偶（RFC 8032）
        "import hashlib as _apH\n"
        "import base64 as _apb64\n"
        "_apel_sha512 = _apH.sha512\n"
        + _ed25519_funcs_src()
        + "_apel_B = _apel_decompress(bytes.fromhex('"
        + _B_COMPRESSED_HEX + "'))\n"
        "def _apVendorVerify(pub, msg, sig):\n"
        "    return _apel_ed25519_verify(pub, msg, sig)\n")
    body = "".join(stubs[n] for n in sorted(stubs))
    with open(path, "w", encoding="utf-8") as f:
        f.write(header + body)
    return path
