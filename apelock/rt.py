# -*- coding: utf-8 -*-
"""
ApeLock 猿锁 · C 运行时（阶段二硬保护）编排模块
================================================
两个职责：

1. build_runtime() —— `apelock build-runtime` 的实现：
   - 生成编译期随机盐（写入 apelock_salt.h，编进 .pyd/.so 二进制）
   - 调用本机编译器构建扩展（Linux: gcc/clang；Windows: MSVC via setuptools）
   - 组装可分发的 apelock_runtime/ 包（二进制 + __init__.py）
   - 保存 salt.bin（pack 端派生真实密钥用；**不要随产物分发给最终用户**）

2. build_cstub() —— `pack --rt c` 的产物生成：
   产物 .py 只剩一个薄存根：顶层 import + run(config) 调用，
   解密/完整性/有效期/机器绑定/许可证验签全部在原生二进制内完成。

密钥派生（pack 端与 C 端对偶）：
    real_key_i = SHA256(salt ‖ mask ‖ masked_key_i ‖ nonce_i
                        [‖ outer_key][‖ |binddata|…][‖ |licwrap|…][‖ |liccfg|…])
    masked_key_i = key_i XOR mask（mask 为每次构建的 32 字节随机值）
    tag_i = HMAC-SHA256(real_key_i, ct_i)

真实密钥 = f(编译期盐, 存根内掩码数据)。v1.11.31 起分发目录不再包含
salt.bin；v1.11.33 起盐以 XOR 字节数组而非 ASCII hex 编进二进制，降低
``strings``/正则枚举的成本，但盐仍在产物内、可被逆向恢复——这是提高
逆向成本，不是“仅从存根无法还原密钥”的密码学保证。需要不随产物分发
的真正机密时请用 --outer-key、--outer-key-url 或逐机 lic-wrap。
"""

import base64
import hashlib
import hmac
import os
import shutil
import sys
from typing import Any, Dict, Optional

from .compat import randbytes, run_proc
from .msvc_env import ensure_msvc_env
from .layers_codec import (decoder_source, encode_layers, encode_mask,
                           xor_decoder_source)
from .packer import VERSION, build_trace_sanitizer_source

_RUNTIME_VERSION = 1
_SALT_BYTES = 32

# v1.11.33：C 存根构建期自完整性基线占位符。build_cstub 生成文本后
# 立即回填真实 SHA-256；运行端读自身文件、把该行还原为占位符再哈希。
CSTUB_SELF_SHA_TOKEN = "APELOCK_CSTUB_SELF_SHA_PLACEHOLDER"


def _salt_header(salt: bytes, mask: bytes, dev_unarmed: bool = False,
                 shares: Optional[list] = None, mask_rng=None) -> str:
    """生成混淆后的盐头。

    v1.11.33：BLOB = salt XOR mask（避免 hex 明文被 strings 一步恢复）。
    v1.11.54（反破解加固）：新增 **多分享 XOR 派生**（``shares``）——
    真盐不再以任何单一 32B 连续数组存在于二进制。构造：

        share_last = salt XOR share_0 XOR share_1 ... XOR share_{N-2}

    每份 share 再各自 XOR 一个独立 mask 写成数组，C 端运行时逐份还原
    后 XOR 合并得到真盐。攻击者对 .so 做 O(n) 单窗口扫描时，命中的是
    某一片 share（无意义），无法充当 real_key 的盐候选 → 直接废掉
    复盘里"offset 79024 命中"的扫盐步骤。

    兼容性：``shares=None`` 走旧的单份 BLOB/MASK 路径（旧格式、旧
    运行时与现有测试契约不变）；提供 shares 时额外输出 share 数组和
    ``APELOCK_SALT_KDF 1`` 标志，C 端据此选择新派生。

    v1.11.56（反破解加固）：每份 share 的 mask 改为独立随机 32B
    （``mask_rng``，缺省 ``secrets``），不再使用 ``idx`` 可预测公式。
    旧公式即使被逆向者从公开源码读出，也只能还原随机 share（无意义），
    但随机 mask 消除了「构建参数/公式固定 → 同一 share 在不同产物里
    出现相同掩码字节」的相关性，也让每份 BLOB 与 MASK 之间没有可推导
    的线性关系。
    """
    if len(salt) != _SALT_BYTES or len(mask) != _SALT_BYTES:
        raise ValueError("盐与掩码都必须为 %d 字节" % _SALT_BYTES)
    blob = bytes(a ^ b for a, b in zip(salt, mask))

    def _arr(name: str, data: bytes) -> str:
        vals = ", ".join(str(b) for b in data)
        return ("static volatile const unsigned char %s[%d] = {%s};\n"
                % (name, len(data), vals))

    out = _arr("APELOCK_SALT_BLOB", blob) + _arr("APELOCK_SALT_MASK", mask)
    if shares:
        if len(shares) < 2:
            raise ValueError("多分享模式至少需要 2 份 share")
        # 校验构造：所有 share XOR 起来必须等于真盐
        merged = bytes(32)
        for sh in shares:
            if len(sh) != _SALT_BYTES:
                raise ValueError("每份 share 必须为 %d 字节" % _SALT_BYTES)
            merged = bytes(x ^ y for x, y in zip(merged, sh))
        if merged != salt:
            raise ValueError("share XOR 合并结果与盐不一致")
        out += "#define APELOCK_SALT_KDF 1\n"
        import secrets as _secrets
        _mr = mask_rng or _secrets
        _tok = getattr(_mr, "token_bytes", None)
        if _tok is not None:
            def _new_mask():
                return _tok(_SALT_BYTES)
        else:                                  # 兼容 random.Random 等测试替身
            def _new_mask():
                return bytes(_mr.randrange(256) for _ in range(_SALT_BYTES))
        for idx, sh in enumerate(shares):
            sh_mask = _new_mask()
            out += _arr("APELOCK_SS%d_BLOB" % idx,
                        bytes(a ^ b for a, b in zip(sh, sh_mask)))
            out += _arr("APELOCK_SS%d_MASK" % idx, sh_mask)
        out += "#define APELOCK_SALT_NSHARE %d\n" % len(shares)
    out += "#define APELOCK_DEV_UNARMED 1\n" if dev_unarmed else ""
    return out


def make_salt_shares(salt: bytes, n: int = 4, rng=None) -> list:
    """把真盐拆成 n 份 XOR share（前 n-1 份随机，最后一份补齐）。

    供 build_runtime 生成新格式盐头使用。任一份 share 单独泄露都无法
    还原盐；只有全部 n 份 XOR 合并才是真盐。
    """
    import secrets as _secrets
    r = rng or _secrets
    src = r.token_bytes if hasattr(r, "token_bytes") else (lambda k: bytes(r.randrange(256) for _ in range(k)))
    shares = [src(_SALT_BYTES) for _ in range(max(1, n - 1))]
    last = bytearray(salt)
    for sh in shares:
        for i in range(_SALT_BYTES):
            last[i] ^= sh[i]
    shares.append(bytes(last))
    return shares


# ================================================================ 密钥派生

def derive_layer_keys(payload: bytes, rounds: int, mask: bytes, salt: bytes, rng,
                      outer_key: bytes = b"", cipher: str = "prf",
                      bind_data: bytes = b"", lic_wrap: bytes = b"",
                      lic_cfg: bytes = b"",
                      gate_cfg: bytes = b"",  # v1.11.34 P1-1 门禁因子
                      inner_encode: bool = True, enc: str = "b64"):
    """对压缩 payload 施加 N 层加密，返回 (final_b64, layers, mask)。

    v0.7-3：layers 升级为 (mode, masked_key, nonce, tag) 四元组。
    * prf（默认）：key=32B/nonce=16B/tag=HMAC32B，可多轮链式（b64）；
    * aes：key=32B/nonce=12B/GCM tag 附在密文尾 16B，强制单层
      （GCM 认证已含完整性，多层无增益）；构建端需 cryptography。
    outer_key: 外部密钥，构建端/运行端必须一致（C 运行时在原生代码内读取）。
    lic_wrap: v1.11.15 授权信封因子 X（构建端盐派生；运行端从 .lic 还原）。
    inner_encode: True（旧行为）= 每轮后 b64 转码（文本膨胀 33%/轮）；
                  False（v1.11.30 紧凑）= 轮间保持原始密文，仅终层编码。
    enc: 终层编码 "b64"（默认，兼容）/ "b85"（RFC1924，膨胀 25%→更小）。
    """
    if cipher not in ("prf", "aes"):
        raise ValueError("derive_layer_keys: cipher 须为 prf/aes")
    if cipher == "aes":     # GCM 仅 AES 需要 cryptography；prf 纯标准库
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    keys_struct = []
    data = payload
    rounds_n = max(1, rounds) if cipher == "prf" else 1
    for _ in range(rounds_n):
        key = randbytes(rng, 32)
        nonce = randbytes(rng, 12 if cipher == "aes" else 16)
        masked = bytes(k ^ m for k, m in zip(key, mask))
        real_key = hashlib.sha256(
            salt + mask + masked + nonce + (outer_key or b"")
            + (b"|binddata|" + bind_data if bind_data else b"")
            + (b"|licwrap|" + lic_wrap if lic_wrap else b"")
            + (lic_cfg or b"")
            + (b"|gates|" + gate_cfg if gate_cfg else b"")).digest()
        if cipher == "aes":
            blob = AESGCM(real_key).encrypt(nonce, data, None)   # ct ‖ tag16
            keys_struct.append(("aes", masked, nonce, None))
        else:
            ct = _prf_xor_py(data, real_key, nonce)
            tag = hmac.new(real_key, ct, hashlib.sha256).digest()
            keys_struct.append(("prf", masked, nonce, tag))
            blob = ct
        data = base64.b64encode(blob) if inner_encode else blob
    if not inner_encode:
        data = (base64.b85encode(data) if enc == "b85"
                else base64.b64encode(data))
    return data, keys_struct


def _prf_xor_py(data: bytes, key: bytes, nonce: bytes) -> bytes:
    """SHA256 计数器伪随机流 XOR（与 C 端 prf_xor 对偶）。"""
    out = bytearray()
    counter = 0
    for off in range(0, len(data), 32):
        blk = hashlib.sha256(key + nonce + counter.to_bytes(8, "big")).digest()
        chunk = data[off:off + 32]
        out.extend(bytes(a ^ b for a, b in zip(chunk, blk)))
        counter += 1
    return bytes(out)


# ================================================================ build-runtime

_BUILD_SETUP = """\\
import sys
from setuptools import setup, Extension
# MSVC: /std:c17 makes C99 style legal (declarations after statements,
#       for-loop declarations). /utf-8 parses source as UTF-8 so the
#       Chinese comments/literals survive on GBK codepage systems.
# gcc/clang: keep -O2.
# v1.11.54 反破解：Linux 加 -fvisibility=hidden + strip（去掉符号表，
# 复盘证据：旧 .so "not stripped" 暴露内部符号，缩短分析时间）。
# MSVC 用 /Gy（函数级链接，配合链接器默认 COMDAT 折叠）；/OPT:REF
# 是链接器选项且冒号参数会被 distutils 拆坏，改由 extra_link_args 传。
_args = (["/std:c17", "/utf-8", "/O2", "/Gy"]
         if sys.platform == "win32"
         else ["-O2", "-fvisibility=hidden", "-s"])
_link_args = (["/OPT:REF", "/OPT:ICF"] if sys.platform == "win32" else [])
setup(name="apelockrt",
      ext_modules=[Extension("apelockrt",
                             sources=["apelockrt.c"],
                             extra_compile_args=_args,
                             extra_link_args=_link_args)])
"""


def _locate_runtime_source() -> str:
    """在若干候选位置找 apelockrt.c（包内 / 源码树 / 安装目录 / 构建目录）。

    v1.3 起 C 源码随包分发（apelock/runtime_src/，见 pyproject
    package-data），pip 安装后 build-runtime 开箱即用；其余候选
    兼容旧布局（源码树根 runtime_src/、/opt 安装位置）。
    """
    here = os.path.dirname(os.path.abspath(__file__))          # .../apelock
    parent = os.path.dirname(here)                              # .../site-packages
    cands = [
        os.path.join(here, "runtime_src", "apelockrt.c"),
        os.path.join(os.path.dirname(parent), "runtime_src", "apelockrt.c"),
        os.path.join(parent, "runtime_src", "apelockrt.c"),
        os.path.join(os.path.dirname(parent), "runtime_src", "apelockrt.c"),
        "/opt/apelock_rs/runtime_src/apelockrt.c",
    ]
    for p in cands:
        if os.path.exists(p):
            return p
    return ""


def _build_salt_source(outdir: str, salt, new_salt: bool = False):
    """v1.11.62：重建缺省复用同目录盐；显式 salt / --new-salt 优先。"""
    if salt or new_salt:
        return salt
    old = os.path.join(outdir, "salt.bin")
    return old if os.path.isfile(old) else ""


def build_runtime(outdir: str = "apelock_runtime", salt: Optional[str] = "",
                  sign_key: str = "", dev_unarmed: bool = False,
                  new_salt: bool = False, plugins_config=None) -> Dict[str, Any]:
    """编译 C 运行时 + 组装运行时分发包。返回信息 dict。

    salt: v1.11.62 起缺省复用 outdir/salt.bin，换盐会让既有产物 GCM 失败
    （exit 4，只报「载荷被篡改」）；仅 ``--new-salt`` 才轮换。跨平台
    分发传同一个盐（hex 或路径）即可让两套二进制通用。

    sign_key: v1.11.27 Ed25519 私钥路径（PEM）。给出时为二进制写
    ``<binary>.sig`` 与 ``apelockrt.pub``；随后 ``pack --rt c`` 会把
    公钥/摘要内嵌进产物存根，import 前验签（防 patch/替换）。

    dev_unarmed: **仅限本地差分测试**。未 armed 时放行 C 解密原语
    （decrypt_blob/asset_chunk_unlock/dyn_unlock）；CLI 不暴露，正式
    交付/签名构建必须保持 False。
    """
    import secrets
    import tempfile

    c_src = _locate_runtime_source()
    if not c_src:
        raise FileNotFoundError(
            "找不到运行时源码 apelockrt.c。已查找：源码树 runtime_src/、"
            "包安装目录同级 runtime_src/、/opt/apelock_rs/runtime_src/。")

    # 缺省复用已有 salt.bin；换盐会让既有产物 GCM 失败且只报「载荷被篡改」
    salt = _build_salt_source(outdir, salt, new_salt)
    if isinstance(salt, str) and salt:
        if os.path.exists(salt):                     # salt.bin 文件路径
            with open(salt, "rb") as f:
                salt = f.read()
        else:                                        # 64 位 hex 字符串
            salt = bytes.fromhex(salt)
    if isinstance(salt, bytes) and salt:
        if len(salt) != _SALT_BYTES:
            raise ValueError(f"盐须为 {_SALT_BYTES} 字节（64 位 hex）")
    else:
        salt = secrets.token_bytes(_SALT_BYTES)

    with tempfile.TemporaryDirectory(prefix="apelock_rt_") as tmp:
        shutil.copy(c_src, os.path.join(tmp, "apelockrt.c"))
        # v1.11.54 反破解加固：真盐拆成 4 份 XOR share，各自独立 mask。
        # 二进制里不再有等于真盐的连续 32B 窗口 → 单窗口扫盐失效。
        # salt.bin 仍写真盐（pack 端 derive_layer_keys 派生用，不分发）。
        salt_mask = secrets.token_bytes(_SALT_BYTES)
        salt_shares = make_salt_shares(salt, n=4, rng=secrets)
        with open(os.path.join(tmp, "apelock_salt.h"), "w", encoding="utf-8") as f:
            f.write("/* ApeLock runtime salt (multi-share XOR, build-time generated). */\n")
            f.write(_salt_header(salt, salt_mask, dev_unarmed=dev_unarmed,
                                 shares=salt_shares, mask_rng=secrets))
        with open(os.path.join(tmp, "setup.py"), "w", encoding="utf-8") as f:
            f.write(_BUILD_SETUP)

        if sys.platform == "win32":
            # Windows：优先继承已配置的 INCLUDE/LIB；受限环境（reg.exe 被拦）
            # 用 msvc_env 的手工路径兜底，避免 setuptools 探测 SDK 失败。
            cmd = [sys.executable, "setup.py", "build_ext", "--inplace"]
            r = run_proc(cmd, cwd=tmp, env=ensure_msvc_env())
            if r.returncode != 0:
                # cl.exe 诊断在 stdout，只取 stderr 只剩 exit status（v1.11.61）
                detail = ((r.stdout or "") + (r.stderr or "")).strip()
                raise RuntimeError("MSVC 编译失败：\n" + detail[-3000:])
        else:
            # 【加固项 1】Linux 构建：先自检头文件，再编译，最后冒烟测试。
            # 失败信息必须能直接告诉运维该装什么包 —— 生产机上最常见的
            # 失败就是「只有 python3 没有 python3-devel」。
            cc = (os.environ.get("CC") or shutil.which("gcc")
                  or shutil.which("clang") or "cc")
            inc = sysconfig_include()
            pyh = os.path.join(inc, "Python.h")
            if not os.path.exists(pyh):
                raise RuntimeError(
                    f"缺少 Python 头文件: {pyh}\n"
                    "  当前没有开发包，请先安装后重试：\n"
                    "    dnf install python3-devel     "
                    "  (Alibaba Cloud Linux / RHEL / Fedora)\n"
                    "    apt install python3-dev       "
                    "  (Debian / Ubuntu)\n"
                    f"  当前解释器: {sys.executable} ({sys.version.split()[0]})\n"
                    f"  include 路径: {inc}")
            ext = _ext_suffix()
            out = os.path.join(tmp, "apelockrt" + ext)
            # v1.11.54 反破解：-fvisibility=hidden 隐藏内部符号，
            # -Wl,--strip-all 去掉符号表（复盘证据：旧 .so "not stripped"
            # 暴露 derive_layer_keys 等符号，缩短分析时间）。
            cmd = [cc, "-O2", "-fvisibility=hidden", "-shared", "-fPIC",
                   "-I", inc, "-I", ".", "apelockrt.c", "-o", out,
                   "-Wl,--strip-all"]
            if sys.platform.startswith("linux"):
                cmd.append("-ldl")      # v1.11.27: dladdr (glibc < 2.34)
            # v1.11.70：gcc/clang 也可能因缺头文件/交叉工具链卡住，补超时
            # 与 FATAL fail-fast，与 Windows/Nuitka 两条路径行为一致。
            from .native import _build_timeout, _NUITKA_FAIL_FAST
            try:
                r = run_proc(cmd, cwd=tmp, timeout=_build_timeout(),
                             fail_fast=_NUITKA_FAIL_FAST)
            except Exception as e:                      # noqa: BLE001
                raise RuntimeError(
                    "编译失败（需 python3-devel 与 gcc/clang）：%s\n"
                    "  CC=%s  include=%s\n"
                    "  可用 APELOCK_BUILD_TIMEOUT=<秒> 调整上限"
                    % (e, cc, inc))
            if r.returncode != 0:
                raise RuntimeError("编译失败（需 python3-devel 与 gcc）：\n"
                                   + (r.stderr or r.stdout)[-2000:])

        # 收集产物
        os.makedirs(outdir, exist_ok=True)
        built = None
        for fn in sorted(os.listdir(tmp)):
            if fn.startswith("apelockrt.") and (fn.endswith(".so") or fn.endswith(".pyd")):
                built = fn
                shutil.copy(os.path.join(tmp, fn), os.path.join(outdir, fn))
        if not built:
            raise RuntimeError("编译产物未找到")

        # ---- v1.11.73 Darwin 架构 sidecar ----
        # macOS 的扩展名只有 cpython-XY-darwin.so，不写 x86_64/arm64；
        # 文件名无法区分两种 ABI。写一份 manifest，让 --platform
        # darwin.arm64 / darwin.x86_64 能真正选中对应二进制。只在本机
        # Darwin 构建时写（Linux/Windows 的 tag 自带架构，不需要）。
        if sys.platform == "darwin":
            import json
            import platform as _platform
            from .targetplat import SIDECAR
            arch = (_platform.machine() or "").lower()
            if arch in ("arm64", "aarch64"):
                arch = "arm64"
            elif arch in ("x86_64", "amd64"):
                arch = "x86_64"
            sp = os.path.join(outdir, SIDECAR)
            meta = {}
            if os.path.isfile(sp):
                try:
                    with open(sp, encoding="utf-8") as f:
                        loaded = json.load(f)
                    if isinstance(loaded, dict):
                        meta = loaded
                except (OSError, ValueError):
                    pass
            meta.setdefault("binaries", {})[built] = {
                "arch": arch or "unknown",
                "abi": "darwin." + (arch or "unknown"),
                "system": "Darwin",
                "python": "%d.%d" % sys.version_info[:2],
            }
            with open(sp, "w", encoding="utf-8", newline="\n") as f:
                json.dump(meta, f, ensure_ascii=False, indent=2, sort_keys=True)

        # ---- v1.11.27 运行时签名 ----
        # 签名在 outdir 内进行（构建机持有私钥；产物目录只留公钥/签名）。
        signed = False
        pub_hex = ""
        if sign_key:
            from .rtsig import sign_runtime_dir, verify_runtime_dir
            # v1.11.58：重签**整目录**（不只新建的 ABI），并同步 apelockrt.pub。
            # 只签单个二进制会把其它 ABI 留在旧密钥下，导致整目录验签
            # fail-closed 失败（"签名目录必须整体一致"）。
            sign_info = sign_runtime_dir(outdir, sign_key)
            verify_runtime_dir(outdir)      # 自校验：整目录必须一致
            pub_hex = sign_info["pubkey"]
            signed = True
        else:
            # 同目录重建为未签名版本时清掉旧签名，避免验签必然失败。
            stale = os.path.join(outdir, built + ".sig")
            if os.path.exists(stale):
                try:
                    os.remove(stale)
                except OSError:
                    pass
            if not any(n.endswith(".sig") for n in os.listdir(outdir)):
                pub_stale = os.path.join(outdir, "apelockrt.pub")
                if os.path.exists(pub_stale):
                    try:
                        os.remove(pub_stale)
                    except OSError:
                        pass

        # v1.11.66：显式 newline="\n"——文本模式在 Windows 上会把 \n 翻成
        # \r\n，同一份运行包在不同平台产出不同字节（本项目要求产物逐字节
        # 一致，且会让仓库里 LF 的文件每次构建都变「已修改」）。
        with open(os.path.join(outdir, "__init__.py"), "w",
                  encoding="utf-8", newline="\n") as f:
            f.write(
                "# -*- coding: utf-8 -*-\n"
                f"# ApeLock v{VERSION} 运行时分发包（本目录随锁定产物一同分发）\n"
                "# ⚠️  salt.bin 仅供构建端（pack）派生真实密钥；pack/deliver\n"
                "#    分发时会自动剔除，切勿手工把它拷进交付目录。\n"
                "from . import apelockrt  # noqa: F401\n"
                "# v1.11.69：运行时授权信息（受保护代码也可直接用内建\n"
                "# apelock_keyinfo()，无需知道本包名）。\n"
                "from .apelockrt import keyinfo  # noqa: F401\n")
        with open(os.path.join(outdir, "salt.bin"), "wb") as f:
            f.write(salt)

        # ---- v1.11.69 插件 post_runtime 挂载点 ----
        # 对标 PyArmor 的 post_runtime(ctx, source, target, platform)：
        # 产物落盘之后、冒烟之前调用，让插件能修正二进制（典型场景是
        # macOS 用 install_name_tool 改 dylib 路径后重签）。放在冒烟前
        # 才能验证「修完还能 import」；失败即抛出，不产出半成品。
        _hook_called = []
        if plugins_config:
            from .plugins import run_hook
            _hook_called = run_hook(
                "post_runtime", plugins_config,
                {"dir": outdir, "binary": built, "signed": signed,
                 "python": "%d.%d" % sys.version_info[:2]},
                os.path.join(tmp, built), os.path.join(outdir, built),
                _abi_tag(built))

        # ---- 冒烟测试：产物必须能被「当前」解释器 import ----
        # C 扩展与 Python 大版本强绑定（cp311 的 .so 不能在 3.12 上用），
        # 这里就地验证，避免把编错的二进制带到生产机才发现。
        smoke = run_proc(
            [sys.executable, "-c",
             "import apelockrt; print('OK', [n for n in dir(apelockrt)"
             " if not n.startswith('_')])"],
            cwd=tmp)
        smoke_ok = smoke.returncode == 0
        smoke_msg = (smoke.stdout or smoke.stderr).strip()

    info = {"dir": outdir, "binary": built, "salt_hex": salt.hex(),
            "python": sys.version.split()[0], "ext": _ext_suffix(),
            "smoke_ok": smoke_ok, "smoke_msg": smoke_msg,
            "signed": signed, "pubkey_hex": pub_hex}
    if sys.platform == "darwin":
        info["sidecar"] = SIDECAR
    return info


def sysconfig_include() -> str:
    import sysconfig
    return sysconfig.get_paths()["include"]


def _ext_suffix() -> str:
    import importlib.machinery
    return importlib.machinery.EXTENSION_SUFFIXES[0]


def _abi_tag(binary_name: str) -> str:
    """``apelockrt.cp313-win_amd64.pyd`` → ``cp313-win_amd64``。

    供插件 ``post_runtime(ctx, source, target, platform)`` 的 platform
    参数使用（PyArmor 用 ``windows.x86_64`` 这类写法，ApeLock 沿用自己
    的 ABI 标签，文档已写明）。
    """
    stem = (binary_name[len("apelockrt."):]
            if binary_name.startswith("apelockrt.") else binary_name)
    for ext in (".pyd", ".so", ".dylib"):
        if stem.endswith(ext):
            return stem[:-len(ext)]
    return stem


def load_salt(salt_path: str) -> bytes:
    with open(salt_path, "rb") as f:
        salt = f.read()
    if len(salt) != _SALT_BYTES:
        raise ValueError(f"salt.bin 应为 {_SALT_BYTES} 字节，实际 {len(salt)}")
    return salt


def find_salt(explicit: str = "") -> Optional[str]:
    """定位 salt.bin：显式路径 → 当前目录 → 脚本目录 → 包安装目录。"""
    if explicit:
        if not os.path.exists(explicit):
            raise FileNotFoundError(f"找不到 salt.bin: {explicit}")
        return explicit
    script_dir = os.path.dirname(os.path.abspath(
        next((a for a in sys.argv if a.endswith(".py")), ".")))
    pkg_dir = os.path.dirname(os.path.abspath(__file__))
    roots = (os.getcwd(), script_dir, os.path.dirname(pkg_dir), pkg_dir)
    seen = set()
    for d in roots:
        if d in seen:
            continue
        seen.add(d)
        cand = os.path.join(d, "apelock_runtime", "salt.bin")
        if os.path.exists(cand):
            return cand
    raise FileNotFoundError(
        "找不到 apelock_runtime/salt.bin —— 先运行 apelock build-runtime 生成运行时")


def _stub_default_gate_cfg() -> bytes:
    """按 ``build_cstub`` 的**默认**门禁参数构造 gate 因子。

    v1.11.66：``probe_runtime`` 此前手抄了一份默认值（``time_source=
    "system"`` / ``time_fallback="fail"`` / ``anti_vm=False`` …）。它与
    存根 cfg 必须逐字一致，但两处各自维护——只要有人改了 ``build_cstub``
    的默认值而忘了同步这里，自测就会再次假阴性、``pack`` 静默从
    ``--rt c`` 降级到 ``--rt py``（v1.11.65 修的正是这个事故）。
    这里改为直接读函数签名里的默认值，让存根生成成为唯一真源。
    """
    import inspect

    from .packer import gate_cfg_bytes
    d = {k: p.default for k, p in
         inspect.signature(build_cstub).parameters.items()
         if p.default is not inspect.Parameter.empty}
    return gate_cfg_bytes(
        expiry=d.get("expiry", ""),
        bind_fp=d.get("bind_fp", ""),
        lic_name=d.get("lic_name", ""),
        product=d.get("product", ""),
        revoked=d.get("revoked_ids", ()),
        time_source=d.get("time_source", "system"),
        time_fallback=d.get("time_fallback", "fail"),
        anti_vm=bool(d.get("anti_vm", False)),
        private=bool(d.get("private", False)))


def probe_runtime(rt_dir: str = "", rt_pkg: str = "apelock_runtime") -> "tuple[bool, str]":
    """v1.11.28：探测 C 运行时（apelockrt）在构建机是否真正可用。

    两级探测（缺一不可，历史教训：只查 import 会漏掉协议漂移——
    旧 .pyd 能 import 但解不开现行 packer 的产物，pack verify 阶段
    报"载荷被篡改"）：

    1. import apelockrt；
    2. 端到端迷你锁自测：用当前 packer 的 derive_layer_keys/build_cstub
       生成一条 rt c 迷你产物，子进程运行并核对输出。

    用途：pack/dir 在 --rt c（现为默认）构建前探测；不可用时回退
    --rt py 并显著告警，而不是产出到端机才报错。返回 (ok, error)。
    """
    import marshal as _m
    import random as _r
    import subprocess as _sp
    import sys as _sys
    import tempfile as _tf
    import zlib as _z

    try:
        if rt_dir:
            _parent = os.path.dirname(os.path.abspath(rt_dir))
            if _parent not in _sys.path:
                _sys.path.insert(0, _parent)
        # v1.11.69：--runtime-name 改了包名后，自测必须 import 那个名字，
        # 否则一律「找不到运行包」→ 误判不可用 → 静默降级回 --rt py。
        _pkg_mod = __import__(rt_pkg, fromlist=["apelockrt"])
        apelockrt = getattr(_pkg_mod, "apelockrt")
        # 无 rt_dir 调用（测试/库场景）也要让子进程找到运行包——
        # 从已导入包的 __file__ 推导父目录（v1.11.28 修复：probe("")
        # 自测误报"缺少 apelock_runtime 运行包"）
        if not rt_dir:
            rt_dir = os.path.dirname(os.path.abspath(apelockrt.__file__))
    except Exception as e:  # noqa: BLE001
        return False, str(e)

    try:
        rng = _r.Random(20261104)
        salt = (load_salt(os.path.join(rt_dir, "salt.bin")) if rt_dir
                else load_salt_auto())
        code = _m.dumps(compile("print('APELOCK_PROBE_OK')", "<probe>",
                                "exec"))
        mask = bytes(rng.randrange(256) for _ in range(32))
        # v1.11.65：存根 cfg 里 "gates":"1" 是无条件写死的，运行端因此
        # **总会**把 |gates| 因子折进密钥派生。自测若按空 gate_cfg 派生，
        # 两端密钥必然不同 → 一律报「载荷被篡改」（假阴性），后果是
        # pack 静默从 --rt c 降级到 --rt py（保护降级）。这里必须用与
        # 存根 cfg 默认值同构的因子。
        # v1.11.66：因子改由 _stub_default_gate_cfg() 从 build_cstub 签名
        # 推导，不再手抄默认值（两处独立维护＝下次改默认值又会静默坏掉）。
        _gate_cfg = _stub_default_gate_cfg()
        data_b64, layers = derive_layer_keys(_z.compress(code, 9), 1,
                                             mask, salt, rng,
                                             gate_cfg=_gate_cfg)
        stub = build_cstub(src_name="probe.py", imports_block="",
                           expiry="", bind_fp="", pubkey=b"", lic_name="",
                           payload_b64=data_b64, layers=layers, mask=mask,
                           rng=rng, rt_pkg=rt_pkg)
        with _tf.TemporaryDirectory() as td:
            stub_path = os.path.join(td, "probe_locked.py")
            with open(stub_path, "w", encoding="utf-8") as f:
                f.write(stub)
            env = dict(os.environ)
            if rt_dir:
                env["PYTHONPATH"] = os.pathsep.join(filter(None, [
                    os.path.dirname(os.path.abspath(rt_dir)),
                    env.get("PYTHONPATH", "")]))
            r = _sp.run([_sys.executable, stub_path], stdout=_sp.PIPE,
                        stderr=_sp.PIPE, universal_newlines=True,
                        encoding="utf-8", errors="replace",
                        timeout=60, env=env, cwd=td)
        if r.returncode == 0 and "APELOCK_PROBE_OK" in r.stdout:
            return True, ""
        return False, ("C 运行时自测失败（协议/二进制不匹配，"
                       "需 build-runtime 重建）: "
                       + (r.stderr.strip().splitlines() or [""])[-1][:120])
    except Exception as e:  # noqa: BLE001
        return False, str(e)


def load_salt_auto(explicit: str = "") -> bytes:
    """解析构建端盐：显式路径 > 非 file KMS 后端 > 默认 salt.bin。

    构建端统一入口（pack/dir/L4 项目构建）。语义：

    * ``explicit`` 非空：只读该文件，保持 ``--salt`` 的最高优先级；
    * ``APELOCK_KMS_BACKEND`` 为 file（默认）：行为与旧版完全一致，
      定位 ``apelock_runtime/salt.bin``；
    * 其他后端：交给 ``apelock.kms.load_salt_kms()``（env/http/vault/插件）。

    这样 CI/容器可只靠环境变量取盐，无需改动任何命令行。
    """
    from .kms import backend_name, load_salt_kms

    if explicit:
        return load_salt(find_salt(explicit))
    if backend_name() != "file":
        return load_salt_kms()
    return load_salt(find_salt())


# ================================================================ C 存根生成

_STUB_TEMPLATE = '''\
# -*- coding: utf-8 -*-
# ============================================================
#  ApeLock v{version} · C 运行时存根（阶段二硬保护）
#  source : {src_name}
#  产物依赖 {rt_pkg}/ 运行包（apelockrt 二进制）。
#  解密/完整性/有效期/机器绑定/许可证验签全部在原生代码内完成。
#  DO NOT EDIT — 修改将无法通过完整性校验。
# ============================================================
{imports_block}
import os as {os_n}, sys as {sys_n}
{self_guard}{rt_guard}
try:
    from {rt_pkg} import apelockrt as {rt_n}
except ImportError:
    {sys_n}.stderr.write("ApeLock: 缺少 {rt_pkg} 运行包（与产物一同分发）\\n")
    {sys_n}.exit(2)

{outer_url_block}{dyn_prelude}{wrap_source}{layers_dec}{cfg_n} = {{
    "src_name": {src_name_r},
    "cipher": {cipher_r},
    "expiry": {expiry_r},
    "bind_fp": {bind_fp_r},
    "lic_name": {lic_name_r},
    "pubkey": {pubkey_expr},
    "fp_components": {fp_components_r},
    "time_source": {time_source_r},
    "time_url": {time_url_r},
    "time_server": {time_server_r},
    "time_fallback": {time_fallback_r},
    "revoked": {revoked_r},
    "product": {product_r},
    "outer_key_env": {outer_key_env_r},
    "outer_key_file": {outer_key_file_r},
    "outer_key_present": {outer_key_present_r},
    "bind_data_path": {bind_data_path_r},
    "lic_wrap": {lic_wrap_r},
    "msg_lang": {msg_lang_r},
    "private": {private_r},
    "anti_dump": {anti_dump_r},
    "anti_vm": {anti_vm_r},
    "build_py": {build_py_r},
    "gates": "1",
    "zfmt": {zfmt_r},
    "benc": {benc_r},
    "inner_b64": {inner_b64_r},
    "file": {os_n}.path.abspath(__file__),
    "payload": {payload_expr},
    "mask": {mask_expr},
    "layers": {layers_expr},
}}
try:
    {rt_n}.run({cfg_n})
finally:
    if {private_r}:
        {cfg_n}.clear()
'''


_DYN_PRELUDE = """\
# ---- v1.11.1 rt c + dyn：dyn 运行时依赖符号（载荷 exec 在本模块 globals）----
_apRt = {rt_n}
_ap_dyn_ctx0 = {bind_fp_r}.encode('utf-8') if {keybind_r} else b''


def _apOuterDyn():
    if not {outer_present_r}:
        return b''
    _v = {os_n}.environ.get({outer_env_r}, '')
    if _v:
        try:
            return bytes.fromhex(_v)
        except ValueError:
            import base64 as _b64
            return _b64.b64decode(_v)
    _p = {outer_file_r} or ({os_n}.path.basename(__file__) + '.key')
    if not {os_n}.path.isabs(_p):
        _p = {os_n}.path.join({os_n}.path.dirname(
            {os_n}.path.abspath(__file__)), _p)
    with open(_p, 'rb') as _f:
        return _f.read()


def _apCtx():
    if {outer_present_r}:
        return _ap_dyn_ctx0 + b'|outer|' + _apOuterDyn()
    return _ap_dyn_ctx0


def _apDk(_s, _n):
    import hashlib as _h
    return _h.sha256(_s + _n + _apCtx()).digest()


def _apKs(_d, _key, _n):
    import hashlib as _h
    _o = bytearray()
    _c = 0
    while len(_o) < len(_d):
        _o += _h.sha256(_key + _n + _c.to_bytes(8, 'big')).digest()
        _c += 1
    return bytearray(a ^ b for a, b in zip(_d, _o))


def _apGd():
    return True          # 环境完整性由 C 运行时门禁负责


def _apRf(_msg, _code=13):
    {sys_n}.stderr.write('ApeLock: ' + _msg + '\\n')
    {sys_n}.exit(_code)


"""


def _rt_guard_src(os_n: str, sys_n: str, pubkey: bytes, digests,
                  sigs=None, rt_pkg: str = "apelock_runtime") -> str:
    """v1.11.27：生成存根内的运行时签名校验代码（import 之前执行）。

    只在 pack 端检测到已签名运行时（``apelockrt.pub``）时插入；未签名
    存量产物完全不变。校验顺序：定位当前 ABI 二进制 → SHA-256 摘要
    → Ed25519 外部签名。任一失败 exit 4（GATE_INTEGRITY）。

    v1.11.29：签名内嵌存根（``_apRtSig``）——运行目录只需二进制+盐，
    丢 sidecar 不再误杀；sidecar 作为回退（内嵌表缺该名时读取）。

    v1.11.69：``rt_pkg`` 参与定位（``--runtime-name`` 改运行包名后，
    这里若仍硬编码 ``apelock_runtime`` 就会找不到目录 → 一律 exit 4）。
    """
    if not pubkey:
        return ""
    from .packer import _ed25519_funcs_src, _B_COMPRESSED_HEX
    rt_pkg_r = repr(rt_pkg)
    return (
        "\n# ---- v1.11.27 运行时签名校验（必须在 import apelockrt 之前）----\n"
        "import hashlib as _apRtH\n"
        "_apel_sha512 = _apRtH.sha512\n"
        + _ed25519_funcs_src()
        + "_apel_B = _apel_decompress(bytes.fromhex("
        + repr(_B_COMPRESSED_HEX) + "))\n"
        + "_apRtPub = bytes.fromhex(" + repr(pubkey.hex()) + ")\n"
        + "_apRtExp = " + repr(dict(digests)) + "\n"
        + ("_apRtSig = " + repr({k: str(v) for k, v in dict(sigs).items()})
           + "\n" if sigs else "_apRtSig = {}\n")
        + "def _apRtLocate():\n"
        "    import sysconfig as _sc\n"
        "    _dirs = [" + os_n + ".path.join(" + os_n + ".path.dirname("
        + os_n + ".path.abspath(__file__)), " + rt_pkg_r + ")]\n"
        "    try:\n"
        "        import importlib.util as _iu\n"
        "        _spec = _iu.find_spec(" + rt_pkg_r + ")\n"
        "        if _spec and _spec.submodule_search_locations:\n"
        "            _dirs.append(list(_spec.submodule_search_locations)[0])\n"
        "    except Exception:\n"
        "        pass\n"
        "    _ext = _sc.get_config_var('EXT_SUFFIX') or ''\n"
        "    for _d in _dirs:\n"
        "        try:\n"
        "            _c = [_f for _f in " + os_n + ".listdir(_d)\n"
        "                  if _f.startswith('apelockrt.') and\n"
        "                  _f.endswith(('.pyd', '.so', '.dylib'))]\n"
        "        except OSError:\n"
        "            continue\n"
        "        if not _c:\n"
        "            continue\n"
        "        for _f in _c:\n"
        "            if _ext and _f.endswith(_ext):\n"
        "                return " + os_n + ".path.join(_d, _f)\n"
        "        return " + os_n + ".path.join(_d, sorted(_c)[-1])\n"
        "    return ''\n"
        "def _apRtKey(_n):\n"
        "    if _n in _apRtExp:\n"
        "        return _n\n"
        # v1.11.70：Nuitka 的 --include-data-dir 会把带 ABI 后缀的
        # apelockrt.cp313-win_amd64.pyd 改名成 apelockrt.pyd（这样它才能
        # 作为包内扩展模块被 import）。文件内容不变，所以摘要/签名仍可对
        # 上，只是键名不同。别名解析只对 apelockrt.<ext> 开放，不放宽
        # 任意文件名匹配。
        "    if _n.startswith('apelockrt.') and _n.endswith(\n"
        "            ('.pyd', '.so', '.dylib')):\n"
        "        _ext = _n[_n.rfind('.'):]\n"
        "        for _k in _apRtExp:\n"
        "            if _k.startswith('apelockrt.') and _k.endswith(_ext):\n"
        "                return _k\n"
        "    return ''\n"
        "def _apRtCheck():\n"
        "    import base64 as _b64\n"
        "    _p = _apRtLocate()\n"
        "    _n = " + os_n + ".path.basename(_p)\n"
        "    _k = _apRtKey(_n)\n"
        "    _ok = bool(_p) and bool(_k)\n"
        "    if _ok:\n"
        "        try:\n"
        "            with open(_p, 'rb') as _f:\n"
        "                _raw = _f.read()\n"
        "            _ok = (_apRtH.sha256(_raw).hexdigest() == _apRtExp[_k])\n"
        "            _sig = b''\n"
        "            _sig64 = _apRtSig.get(_k, '')\n"
        "            if _sig64:\n"
        "                _sig = _b64.b64decode(_sig64)\n"
        "            else:\n"
        "                with open(_p + '.sig', 'r', encoding='ascii') as _f:\n"
        "                    for _ln in _f.read().splitlines():\n"
        "                        if _ln.startswith('sig='):\n"
        "                            _sig = _b64.b64decode(_ln[4:].strip())\n"
        "            _ok = _ok and len(_sig) == 64 and _apel_ed25519_verify(\n"
        "                _apRtPub, _raw, _sig)\n"
        "        except Exception:\n"
        "            _ok = False\n"
        "    if not _ok:\n"
        # v1.11.70：失败时带上定位结果与期望文件名。此前只有一句中文，
        # 在 --format bin 的 onefile 里完全看不出是「找不到 pyd」还是
        # 「摘要不匹配」，排查要靠反编译产物。
        "        _apRtWhere = _apRtLocate()\n"
        "        " + sys_n + ".stderr.write(\n"
        "            'ApeLock: 运行时完整性校验失败（runtime integrity failed）'\n"
        "            + ' [path=' + repr(_apRtWhere)\n"
        "            + ', expected=' + repr(sorted(_apRtExp))\n"
        "            + ', file=' + repr(__file__) + ']\\n')\n"
        "        " + sys_n + ".exit(4)\n"
        "_apRtCheck()\n\n"
    )


def build_cstub(*, src_name: str, imports_block: str, expiry: str, bind_fp: str,
                pubkey: bytes, lic_name: str, payload_b64: bytes,
                layers: list, mask: bytes, cipher: str = "prf", rng,
                fp_components: str = "base", time_source: str = "system",
                time_url: str = "", time_server: str = "",
                time_fallback: str = "fail", revoked_ids=(),
                product: str = "", outer_key_env: str = "APELOCK_OUTER_KEY",
                outer_key_file: str = "", outer_key_present: bool = False,
                private: bool = False,
                anti_dump: bool = False, anti_vm: bool = False,
                msg_lang: str = "zh",
                dyn_runtime: bool = False, keybind: bool = False,
                bind_data_path: str = "", lic_wrap: bool = False,
                wrap_mode: bool = False,
                outer_key_url: str = "",
                high_security: bool = False, ticket_pub_hex: str = "",
                ticket_product: str = "",
                zfmt: str = "zlib", benc: str = "b64",
                inner_b64: bool = True,
                rt_pubkey: bytes = b"", rt_digests=(), rt_sigs=None,
                self_bind: bool = True,
                rt_pkg: str = "apelock_runtime") -> str:
    """生成 C 运行时存根源码。layers 为 derive_layer_keys 的输出。

    rt_pubkey/rt_digests：v1.11.27 运行时签名信任根。运行时目录由
    ``build-runtime --key`` 签名后，pack 把公钥 + 各 ABI 二进制摘要
    内嵌进存根；存根在 import apelockrt 之前验签。未签名运行时保持
    旧行为（空公钥/空摘要 → 不插入校验代码）。

    self_bind：v1.11.33 构建期存根自完整性基线。为 True 时对最终文本
    取 SHA-256 并回填，运行端读 ``__file__`` 后还原占位符再比对，失败
    exit 9。冻结/归档路线（PyInstaller、zipapp）读不到磁盘源文件，需
    传 False。注意这仍是提高篡改成本，不是不可伪造签名。
    """
    from .transforms import rand_name
    os_n, sys_n, rt_n, cfg_n = (rand_name(rng) for _ in range(4))

    if self_bind:
        sh_n, sh_re, sh_fn, sh_var, sh_fd = (
            rand_name(rng) for _ in range(5))
        self_guard = (
            "\n# ---- v1.11.33 构建期存根自完整性基线 ----\n"
            f"import hashlib as {sh_n}\n"
            f"import re as {sh_re}\n"
            f"{sh_var} = '{CSTUB_SELF_SHA_TOKEN}'\n\n"
            f"def {sh_fn}():\n"
            f"    try:\n"
            f"        with open(__file__, 'rb') as {sh_fd}:\n"
            f"            _t = {sh_fd}.read().replace(b'\\r\\n', b'\\n')\n"
            f"        _t = {sh_re}.compile(\n"
            f"            rb\"(?m)^{sh_var} = '[0-9a-f]{{64}}'$\").sub(\n"
            f"            b\"{sh_var} = '{CSTUB_SELF_SHA_TOKEN}'\", _t, count=1)\n"
            f"        return {sh_n}.sha256(_t).hexdigest() == {sh_var}\n"
            f"    except (OSError, NameError):\n"
            f"        return False\n"
            f"if not {sh_fn}():\n"
            f"    {sys_n}.stderr.write("
            "'ApeLock: 存根完整性校验失败（stub integrity failed）\\n')\n"
            f"    {sys_n}.exit(9)\n")
    else:
        self_guard = ""

    dyn_prelude = ""
    if dyn_runtime:
        # v1.11.1：rt c + dyn —— 载荷 exec 进本存根 globals，先把 dynenc
        # 运行时依赖的符号定义好；条目解密优先走 C dyn_unlock。
        dyn_prelude = _DYN_PRELUDE.format(
            os_n=os_n, sys_n=sys_n, rt_n=rt_n,
            bind_fp_r=repr(bind_fp if keybind else ""),
            keybind_r=repr(bool(keybind)),
            outer_present_r=repr(bool(outer_key_present)),
            outer_env_r=repr(outer_key_env),
            outer_file_r=repr(outer_key_file or ""))

    pubkey_expr = repr(pubkey) if pubkey else "None"
    payload_expr = _bytes_literal(payload_b64)
    rt_guard = _rt_guard_src(os_n, sys_n, rt_pubkey, rt_digests, rt_sigs,
                             rt_pkg=rt_pkg)
    # v1.11.28 P1：外部密钥在线下发。存根启动时 HTTPS 拉取并写入
    # os.environ[outer_key_env]——C 运行时 getenv 原生读取，dyn 的
    # _apOuterDyn 走 env 分支同样复用。拉取失败/长度不符 exit 11。
    outer_url_block = ""
    if outer_key_url:
        uq_n, kb_n = rand_name(rng), rand_name(rng)
        if high_security:
            # v1.11.55 反破解 P0-1：短期票据。运行端验 Ed25519 签名 +
            # 机器指纹 + TTL，失败 exit 11；key 只经环境变量短暂传给 C 运行时。
            # 验签源码自包含（不依赖 apelock 包），见 keyticket.stub_verifier_source。
            from .keyticket import stub_verifier_source
            outer_url_block = (
                f"\n# ---- v1.11.55 短期票据（--high-security；反破解 P0-1）----\n"
                + stub_verifier_source(fp_components)
                + f"_ap_ticket_key({outer_key_url!r}, {ticket_pub_hex!r}, "
                f"{ticket_product!r}, {outer_key_env!r})\n\n")
        else:
            outer_url_block = (
                f"\n# ---- v1.11.28 外部密钥在线下发（--outer-key-url）----\n"
                f"import urllib.request as {uq_n}\n"
                f"try:\n"
                f"    {kb_n} = {uq_n}.urlopen({outer_key_url!r}, timeout=15).read(4096)\n"
                f"except Exception:\n"
                f"    {sys_n}.stderr.write('ApeLock: outer key fetch failed\\n')\n"
                f"    {sys_n}.exit(11)\n"
                f"try:\n"
                f"    {kb_n} = bytes.fromhex({kb_n}.decode('ascii').strip())\n"
                f"except Exception:\n"
                f"    {kb_n} = {kb_n}.strip()\n"
                f"if len({kb_n}) != 32:\n"
                f"    {sys_n}.stderr.write('ApeLock: outer key must be 32 bytes\\n')\n"
                f"    {sys_n}.exit(11)\n"
                f"{os_n}.environ[{outer_key_env!r}] = {kb_n}.hex()\n\n")
    # v1.11.57 P1-2：层表编码（不再以明文元组写入存根）
    ld_fn = rand_name(rng)
    blob_hex, key_hex = encode_layers(layers, rng)
    layers_expr = f"{ld_fn}('{blob_hex}', '{key_hex}')"
    layers_dec = decoder_source(ld_fn)
    # 同一把 XOR 掩码也用于 C 存根的 mask 字段（不再明文 32B）
    md_fn = rand_name(rng)
    mask_expr = f"{md_fn}('{encode_mask(mask, key_hex)}', '{key_hex}')"
    layers_dec += xor_decoder_source(md_fn)
    revoked = tuple(str(x) for x in (revoked_ids or ()))

    out = _STUB_TEMPLATE.format(
        version=VERSION, src_name=src_name, imports_block=imports_block,
        os_n=os_n, sys_n=sys_n, rt_n=rt_n, cfg_n=cfg_n, cipher=cipher,
        rt_pkg=rt_pkg,
        expiry=expiry, bind_fp=bind_fp, lic_name=lic_name,
        src_name_r=repr(src_name), cipher_r=repr(cipher),
        expiry_r=repr(expiry), bind_fp_r=repr(bind_fp), lic_name_r=repr(lic_name),
        pubkey_expr=pubkey_expr, payload_expr=payload_expr,
        mask_expr=mask_expr, layers_expr=layers_expr,
        fp_components_r=repr(fp_components), time_source_r=repr(time_source),
        time_url_r=repr(time_url), time_server_r=repr(time_server),
        time_fallback_r=repr(time_fallback), revoked_r=repr(revoked),
        product_r=repr(product), outer_key_env_r=repr(outer_key_env),
        msg_lang_r=repr(msg_lang),
        bind_data_path_r=repr(bind_data_path or ""),
        lic_wrap_r=repr(bool(lic_wrap)),
        outer_key_file_r=repr(outer_key_file),
        outer_key_present_r=repr(outer_key_present),
        private_r=repr(bool(private)), anti_dump_r=repr(bool(anti_dump)),
        anti_vm_r=repr(bool(anti_vm)),
        build_py_r=repr("%d.%d" % sys.version_info[:2]),
        zfmt_r=repr(zfmt), benc_r=repr(benc), inner_b64_r=repr(bool(inner_b64)),
        dyn_prelude=dyn_prelude,
        outer_url_block=outer_url_block,
        self_guard=self_guard,
        rt_guard=rt_guard,
        layers_dec=layers_dec,
        wrap_source=(build_trace_sanitizer_source(sys_n, os_n)
                     if wrap_mode else ""),
    )
    if self_bind:
        # 对"占位符态"的完整存根取基线，再回填；运行端按同一规则还原。
        digest = hashlib.sha256(out.encode("utf-8")).hexdigest()
        out = out.replace(CSTUB_SELF_SHA_TOKEN, digest, 1)
    return out


def _bytes_literal(b: bytes, chunk: int = 96) -> str:
    # 单一字节字面量（repr）：避免超大 payload 拆成海量相邻字符串字面量拼接
    # （逼近单模块常量数上限、解析器递归更深）。config["payload"] 仍为 bytes，
    # 与旧行为一致，C 运行时期望 bytes。
    return repr(b)
