# -*- coding: utf-8 -*-
"""APELock MCU 构建端（v1.11.16 · K230/CanMV MicroPython 目标）。

桌面端 ApeLock 的 MCU 适配层——复用构建端变换与加密，运行端换纯
MicroPython 子集实现（mcu/apelock_mcu.py）：

  1. 源码级混淆（µPy 兼容子集）：docstring 剥离 + 局部重命名 +
     控制流平坦化 + 字符串加密（µPy 解码器：uhashlib/binascii）
  2. 载荷加密 + 授权信封：PRF 层加密（与 pack_payload 同格式），
     lic-wrap 绑定 machine.unique_id——编译后逐机签发 .lic
  3. 资产绑定：APEASSET1 容器 bind_fp=设备指纹，MCU 端 asset_read 解锁

诚实边界：
- 字节码级保护（marshal/dyn/VM/C 运行时）不适用 µPy（.mpy 格式不同）
- 字符串加密解码器走 µPy 兼容模板（非桌面端 hashlib/uuid 版）
- 产物在设备上解密后 exec，固件被 dump 的根防线是 RDP/Secure Boot
"""

import ast
import os

from .transforms import (DocstringStripper, StringEncryptor,
                         derive_strings_key, rand_name)
from .compat import randbytes
from .packer import pack_payload
from .license import (lic_wrap_encode, lic_wrap_secret,
                      lic_wrap_secret_for_uid, sign_license,
                      load_private_key)
from .rt import find_salt, load_salt

MCU_LOADER_SRC = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "mcu", "apelock_mcu.py")

_MCU_DECODER_TEMPLATE = """\
# ---- 字符串解码器（µPy 兼容：uhashlib/binascii）----
try:
    import uhashlib as _{h}
    def _{hf}(b):
        _x = _{h}.sha256(); _x.update(b); return _x.digest()
except ImportError:
    import hashlib as _{h}
    def _{hf}(b):
        return _{h}.sha256(b).digest()
try:
    import ubinascii as _{b64}
    _{bd} = _{b64}.a2b_base64
except ImportError:
    import binascii as _{b64}
    _{bd} = _{b64}.a2b_base64
{seed_name} = {seed!r}
{sk_name} = _{hf}({seed_name})[:16]
{cache_name} = {{}}
def {func}(_s):
    _c = {cache_name}.get(_s)
    if _c is not None:
        return _c
    _r = bytearray(_{bd}(_s))
    _k = {sk_name}
    for _i in range(len(_r)):
        _r[_i] ^= _k[_i % len(_k)]
    _c = bytes(_r).decode("utf-8")
    {cache_name}[_s] = _c
    return _c
"""


def fp_from_uid(uid: str) -> str:
    """设备指纹 = SHA256(unique_id) 前 32 hex（与 apelock_mcu.device_fp
    对偶；uid 为 CanMV machine.unique_id() 的 hex 字符串）。"""
    import hashlib
    return hashlib.sha256(uid.encode("utf-8")).hexdigest()[:32]


def host_uid(platform: str = "") -> str:
    """host / µPy unix port 无 ``machine`` 时的设备 ID（合法 hex）。

    与 ``mcu/apelock_mcu.py:device_uid()`` 的 host 回退分支逐字节对偶：
    SHA256("apelock-mcu-host:" + sys.platform) 的 64 位 hex。构建端
    ``_validate_uid`` 要求偶数长度 hex，故夹具/冒烟必须用本函数取 uid，
    不能再用旧的非 hex 字符串。
    """
    import hashlib
    import sys
    return hashlib.sha256(
        ("apelock-mcu-host:" + (platform or sys.platform)).encode("utf-8")
    ).hexdigest()


def _validate_uid(uid: str) -> str:
    """校验 uid 是偶数长度 hex（至少 8 位），保留原始大小写。

    设备端 fp = SHA256(uid 原文)；构建端必须用同一字符串才能对上，
    因此单机/签发路径不做大小写改写（CSV 批量用 _normalize_uid）。
    """
    u = (uid or "").strip()
    if (len(u) < 8 or len(u) % 2
            or any(c not in "0123456789abcdefABCDEF" for c in u)):
        raise ValueError("uid 必须是偶数长度 hex 字符串: %r" % uid)
    return u


def _normalize_uid(uid: str) -> str:
    """校验并规范化 uid：小写 hex、偶数长度、至少 8 位（CSV 用）。"""
    return _validate_uid(uid).lower()


def _safe_name(name: str, fallback: str) -> str:
    """把序列号规范成安全文件名（防路径穿越/非法字符）。"""
    out = "".join(c if (c.isalnum() or c in "._-") else "_"
                  for c in (name or "").strip())
    return out or fallback


def read_uid_csv(path: str) -> list:
    """读取量产 CSV：列 = uid[,serial]；支持首行表头（uid/unique_id/chipid）。

    返回 [{"uid": 小写 hex, "serial": 原文}]；空行忽略。
    """
    import csv
    rows = []
    header_checked = False
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.reader(f):
            if not row or not any(x.strip() for x in row):
                continue
            c0 = row[0].strip()
            if not header_checked:
                header_checked = True
                if c0.lower() in ("uid", "unique_id", "uniqueid",
                                  "chipid", "chip_id"):
                    continue
            serial = row[1].strip() if len(row) > 1 else ""
            rows.append({"uid": _normalize_uid(c0), "serial": serial})
    if not rows:
        raise ValueError("CSV 中没有有效记录: %s" % path)
    return rows


def _dedupe_rows(rows, *, force=False):
    """补全 serial 并查重（uid 与 serial 均不允许重复，--force 除外）。"""
    seen_uid = set()
    seen_serial = set()
    out = []
    for idx, row in enumerate(rows, 1):
        uid = row["uid"]
        serial = _safe_name(row.get("serial") or ("SN-%04d" % idx),
                            "SN-%04d" % idx)
        if not force:
            if uid in seen_uid:
                raise ValueError("CSV 中 uid 重复: %s" % uid)
            if serial in seen_serial:
                raise ValueError("CSV 中 serial 重复: %s" % serial)
        seen_uid.add(uid)
        seen_serial.add(serial)
        out.append({"uid": uid, "serial": serial})
    return out


def _mpy_safe_source(src_text: str, rng, *, do_rename=True, do_flatten=True,
                     do_strings=True, strings_min_len=4) -> tuple:
    """µPy 兼容源码级混淆。返回 (source_text, 统计 dict)。"""
    if not hasattr(ast, "unparse"):
        raise RuntimeError("MCU 构建需要 3.9+ 构建端（ast.unparse）")
    stats = {"strings": 0, "renamed": 0, "flattened": 0}
    tree = ast.parse(src_text)
    tree = DocstringStripper().visit(tree)
    ast.fix_missing_locations(tree)
    if do_rename:
        from .rename import rename_locals
        tree, n, _f = rename_locals(tree, rng)
        stats["renamed"] = n
    if do_flatten:
        from .flatten import flatten_functions
        tree, n = flatten_functions(tree, rng)
        stats["flattened"] = n
    # µPy 方言预检：CPython 能编译、µPy 大概率 SyntaxError 的特性
    hard = []
    _Match = getattr(ast, "Match", None)
    _TryStar = getattr(ast, "TryStar", None)
    _TypeAlias = getattr(ast, "TypeAlias", None)
    for nd in ast.walk(tree):
        if _Match is not None and isinstance(nd, _Match):
            hard.append("match/case")
        elif _TryStar is not None and isinstance(nd, _TryStar):
            hard.append("except*")
        elif _TypeAlias is not None and isinstance(nd, _TypeAlias):
            hard.append("type 别名语句（PEP 695）")
    if hard:
        raise ValueError(
            "µPy 方言预检失败: %s——当前 MicroPython 固件不支持，请改写后"
            "重试（详见 docs/MCU_K230.md §9）" % "、".join(sorted(set(hard))))
    prefix = ""
    if do_strings:
        seed = randbytes(rng, 16)
        func = rand_name(rng)
        key = derive_strings_key(seed, "")      # 无绑定：SK=SHA256(seed)[:16]
        enc = StringEncryptor(key, func, min_len=strings_min_len)
        tree = enc.visit(tree)
        ast.fix_missing_locations(tree)
        stats["strings"] = enc.count
        names = {n: rand_name(rng) for n in
                 ("h", "hf", "b64", "bd", "seed_name", "sk_name", "cache_name")}
        prefix = _MCU_DECODER_TEMPLATE.format(func=func, seed=seed, **names)
        prefix += "\n\n"
    text = prefix + ast.unparse(tree)
    # 编译冒烟：变换产物至少是合法 Python（µPy 侧差异由方言预检 + 设备
    # selfcheck 兜底，见 docs/MCU_K230.md）
    compile(text, "<apelock-mcu>", "exec")
    return text, stats


_MAIN_ENC_TEMPLATE = """\
# -*- coding: utf-8 -*-
# ApeLock MCU locked payload（K230/CanMV · 自动生成，勿手改）
# 运行: 把 apelock_mcu.py、本文件、.lic 放同一目录后 import 本文件
import apelock_mcu

apelock_mcu.{fn}(
    payload={payload},
    layers={layers},
    compressed={compressed},
    lic={lic},
    product={product},
    pubkey={pubkey}{entry},
)
"""


def _prepare_source(src, rng, *, do_rename=True, do_flatten=True,
                    do_strings=True) -> dict:
    """混淆源码（一次构建复用；批量构建只调用一次）。"""
    from .core import read_source
    is_project = os.path.isdir(src)
    if is_project:
        # 多文件工程：目录内全部 .py 逐个混淆 → 单加密容器
        # （relpath 作模块路径；loader 端 import 钩子延迟解密）
        modules = {}
        stats = {"strings": 0, "renamed": 0, "flattened": 0, "files": 0}
        for root, dirs, files in os.walk(src):
            dirs.sort()
            for fn in sorted(files):
                if not fn.endswith(".py") or fn.startswith("."):
                    continue
                p = os.path.join(root, fn)
                rel = os.path.relpath(p, src).replace(os.sep, "/")
                if rel == "__init__.py":
                    # 根 __init__.py 无法映射为包名（诚实跳过，不静默破坏）
                    continue
                text = read_source(p)
                obf_i, st = _mpy_safe_source(
                    text, rng, do_rename=do_rename,
                    do_flatten=do_flatten, do_strings=do_strings)
                modules[rel] = obf_i
                stats["files"] += 1
                for k in ("strings", "renamed", "flattened"):
                    stats[k] += st.get(k, 0)
        if not modules:
            raise ValueError("工程目录内没有 .py 文件: %s" % src)
        import json as _json
        obf = _json.dumps({"modules": modules}, ensure_ascii=False)
        entry = "main"      # 工程入口约定：根目录 main.py
        stem = os.path.basename(os.path.abspath(src))
    else:
        src_text = read_source(src)
        obf, stats = _mpy_safe_source(
            src_text, rng, do_rename=do_rename, do_flatten=do_flatten,
            do_strings=do_strings)
        entry = ""
        stem = os.path.splitext(os.path.basename(src))[0]
    return {"obf": obf, "stats": stats, "entry": entry,
            "is_project": is_project, "stem": stem}


def _write_bundle(prep, out_dir, *, product="APP", expiry="", priv_pem="",
                  license_pub=None, uid="", salt=b"", seed=None, rounds=2,
                  compress=True, per_device_key=False, lic_name="",
                  issue_lic=True) -> dict:
    """把已混淆源码加密写入交付目录（批量构建可复用 prep）。"""
    import random
    import zlib
    rng = random.Random(seed) if seed is not None else random.Random()
    if isinstance(license_pub, str) and license_pub:
        from .license import load_public_key_raw
        license_pub = load_public_key_raw(license_pub)
    have_lic = bool(license_pub)
    bind_ctx = b""
    if per_device_key and not license_pub:
        raise ValueError("--per-device-key 需要 --license（启用许可证门禁）")
    if per_device_key and not uid:
        raise ValueError("--per-device-key 需要设备 uid")
    if have_lic and uid:
        uid = _validate_uid(uid)
        if not salt:
            sp = find_salt()
            if not sp:
                raise ValueError("授权信封模式需要 salt.bin（--salt 或 "
                                 "apelock_runtime/salt.bin）")
            salt = load_salt(sp)
        X = (lic_wrap_secret_for_uid(salt, uid) if per_device_key
             else lic_wrap_secret(salt))
        bind_ctx = b"|licwrap|" + X
    elif have_lic and not uid:
        pass   # v1.11.26：许门禁模式（无机器绑定），.lic 仅验 product/expiry

    payload = zlib.compress(prep["obf"].encode("utf-8"), 9) if compress \
        else prep["obf"].encode("utf-8")
    data_b64, layers = pack_payload(payload, rounds, "prf", rng, bind_ctx)

    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    stem = prep["stem"]
    # 运行端 loader 随产物分发
    with open(MCU_LOADER_SRC, encoding="utf-8") as f:
        loader_src = f.read()
    loader_path = os.path.join(out_dir, "apelock_mcu.py")
    with open(loader_path, "w", encoding="utf-8") as f:
        f.write(loader_src)

    lic_name = lic_name or (stem + ".lic")
    lic_path = os.path.join(out_dir, lic_name)
    if have_lic and issue_lic:
        if not priv_pem:
            raise ValueError("许可证模式需要 priv_pem（私钥路径，自动签发"
                             "交付 .lic）；或先用 apelock mcu issue 签发")
        issue_uid_lic(uid, product=product, expiry=expiry, salt=salt,
                      out_path=lic_path, priv_pem=priv_pem,
                      per_device_key=per_device_key)
    fn = "boot_project" if prep["is_project"] else "boot"
    entry_arg = repr(prep["entry"]) if prep["is_project"] else ""
    main_enc = _MAIN_ENC_TEMPLATE.format(
        payload=repr(data_b64.decode("ascii")),
        layers="( %s )" % "".join(
            '("%s", %r, %r, %r), ' % (m, s, n, t) for m, s, n, t in layers),
        compressed=repr(bool(compress)),
        lic=repr(lic_name if have_lic else None),
        product=repr(product if have_lic else ""),
        pubkey=repr(license_pub if have_lic else None),
        fn=fn,
        entry=(", entry=%s" % entry_arg) if prep["is_project"] else "",
    )
    enc_path = os.path.join(out_dir, stem + "_enc.py")
    with open(enc_path, "w", encoding="utf-8") as f:
        f.write(main_enc)
    return {"ok": True, "out_dir": out_dir, "enc": enc_path,
            "loader": loader_path,
            "lic": lic_path if (have_lic and issue_lic) else "",
            "uid": uid, "stats": prep["stats"],
            "layers": len(layers), "payload_b": len(data_b64)}


def lock_mcu(src: str, out_dir: str, *, product: str = "APP",
             expiry: str = "", priv_pem: str = "", license_pub=None,
             uid: str = "", salt: bytes = b"", seed: int = None,
             rounds: int = 2, compress: bool = True,
             do_rename: bool = True, do_flatten: bool = True,
             do_strings: bool = True, lic_name: str = "",
             per_device_key: bool = False) -> dict:
    """MCU 一键锁定：源码混淆 → zlib → PRF 加密(+授权信封) → 交付目录。

    uid         设备 unique_id hex（配合 --license = 授权信封一机一码）
    license_pub Ed25519 公钥 32B 或 .pem 路径（给出 = 启用许可证门禁）
    priv_pem    私钥路径（给出时自动签发 .lic 到交付目录）
    salt        构建端盐（缺省 find_salt 自动定位）
    per_device_key 每机载荷密钥 X_i（载荷须逐机构建；见 K230_HARDENING）
    返回交付信息 dict（out_dir/<stem>_enc.py + apelock_mcu.py + .lic）。
    """
    import random
    rng = random.Random(seed) if seed is not None else random.Random()
    prep = _prepare_source(src, rng, do_rename=do_rename,
                           do_flatten=do_flatten, do_strings=do_strings)
    return _write_bundle(
        prep, out_dir, product=product, expiry=expiry, priv_pem=priv_pem,
        license_pub=license_pub, uid=uid, salt=salt, seed=seed,
        rounds=rounds, compress=compress, per_device_key=per_device_key,
        lic_name=lic_name)


def lock_mcu_batch(src: str, csv_path: str, out_dir: str, *, product="APP",
                   expiry="", priv_pem="", license_pub=None, salt=b"",
                   seed=None, rounds=2, compress=True, do_rename=True,
                   do_flatten=True, do_strings=True, per_device_key=False,
                   force=False) -> dict:
    """量产批量构建：混淆一次，按 CSV 逐机签发（可选逐机载荷密钥）。

    per_device_key=False：所有设备共用一份载荷（一次构建），每台只
        得到自己的 .lic（写入 out_dir/lics/<serial>.lic）。
    per_device_key=True：每台一个独立目录 out_dir/<serial>/（载荷密钥
        X_i 不同；安全收益最大，代价是逐机打包）。
    """
    if not license_pub or not priv_pem:
        raise ValueError("批量构建需要 --license 与 --keys-dir/private.pem")
    if not salt:
        sp = find_salt()
        if not sp:
            raise ValueError("批量构建需要 salt.bin（--salt 或 "
                             "apelock_runtime/salt.bin）")
        salt = load_salt(sp)
    rows = _dedupe_rows(read_uid_csv(csv_path), force=force)
    import random
    rng = random.Random(seed) if seed is not None else random.Random()
    prep = _prepare_source(src, rng, do_rename=do_rename,
                           do_flatten=do_flatten, do_strings=do_strings)
    if per_device_key:
        devices = []
        for row in rows:
            sub = os.path.join(out_dir, row["serial"])
            r = _write_bundle(
                prep, sub, product=product, expiry=expiry, priv_pem=priv_pem,
                license_pub=license_pub, uid=row["uid"], salt=salt,
                seed=seed, rounds=rounds, compress=compress,
                per_device_key=True)
            r["serial"] = row["serial"]
            devices.append(r)
        return {"ok": True, "count": len(devices), "out_dir": out_dir,
                "devices": devices, "shared": "", "lic_dir": "",
                "per_device_key": True}
    # 一次构建：所有设备共用同一载荷（X 与 uid 无关），逐机签发 .lic
    shared = _write_bundle(
        prep, out_dir, product=product, expiry=expiry, priv_pem=priv_pem,
        license_pub=license_pub, uid=rows[0]["uid"], salt=salt, seed=seed,
        rounds=rounds, compress=compress, per_device_key=False,
        issue_lic=False)
    lic_dir = os.path.join(out_dir, "lics")
    for row in rows:
        issue_uid_lic(row["uid"], product=product, expiry=expiry,
                      salt=salt, lic_dir=lic_dir, lic_id=row["serial"],
                      priv_pem=priv_pem)
    return {"ok": True, "count": len(rows), "out_dir": out_dir,
            "devices": rows, "shared": shared["enc"], "lic_dir": lic_dir,
            "per_device_key": False}


def issue_uid_lic(uid: str, *, product: str = "APP", expiry: str = "",
                  salt: bytes = b"", out_path: str = "",
                  lic_dir: str = "", lic_id: str = "",
                  priv_key=None, priv_pem: str = "",
                  per_device_key: bool = False) -> str:
    """为设备 unique_id 签发 .lic（machine_fp=SHA256(uid)[:32] + 授权信封）。

    priv_key 私钥对象 / priv_pem 私钥路径 二选一；salt 缺省自动定位。
    per_device_key=True 时信封内是 X_i=HMAC-X(uid)，必须与构建端同时启用。
    返回 .lic 文本（out_path/lic_dir 给出时同时落盘）。
    """
    if priv_key is None:
        if not priv_pem:
            raise ValueError("需要 priv_key 或 priv_pem（私钥路径）")
        priv_key = load_private_key(priv_pem)
    if not salt:
        sp = find_salt()
        if sp:
            salt = load_salt(sp)
    if per_device_key and not uid:
        raise ValueError("--per-device-key 需要设备 uid")
    if per_device_key and not salt:
        raise ValueError("--per-device-key 需要 salt.bin")
    fp = fp_from_uid(uid) if uid else ""
    wrap = ""
    if salt and uid:
        sec = (lic_wrap_secret_for_uid(salt, uid) if per_device_key
               else lic_wrap_secret(salt))
        wrap = lic_wrap_encode(sec, fp)
    lic_text = sign_license(priv_key, product=product, expiry=expiry,
                            machine_fp=fp, license_id=lic_id, wrap=wrap)
    path = out_path or os.path.join(
        lic_dir or ".", (lic_id or "mcu_" + (fp[:8] or "noid")) + ".lic")
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(lic_text)
    return lic_text


def issue_batch(csv_path: str, *, product="APP", expiry="", salt=b"",
                lic_dir="lics", priv_key=None, priv_pem="",
                per_device_key=False, id_prefix="", force=False) -> dict:
    """按 CSV 批量签发 .lic（产线离线签名站）。

    CSV 列：uid[,serial]。serial 作为 license_id 与文件名；重复 uid 或
    serial 默认报错，--force 可覆盖。per_device_key 必须与构建端一致。
    """
    if priv_key is None:
        if not priv_pem:
            raise ValueError("批量签发需要私钥（--key）")
        priv_key = load_private_key(priv_pem)
    if not salt:
        sp = find_salt()
        if sp:
            salt = load_salt(sp)
    if not salt:
        raise ValueError("批量签发需要 salt.bin（授权信封必须逐机封装）")
    rows = _dedupe_rows(read_uid_csv(csv_path), force=force)
    issued = []
    for row in rows:
        lic_id = (id_prefix + row["serial"]) if id_prefix else row["serial"]
        out = os.path.join(lic_dir, lic_id + ".lic")
        issue_uid_lic(row["uid"], product=product, expiry=expiry, salt=salt,
                      out_path=out, lic_id=lic_id, priv_key=priv_key,
                      per_device_key=per_device_key)
        issued.append({"uid": row["uid"], "serial": row["serial"],
                       "license_id": lic_id, "path": out})
    return {"ok": True, "count": len(issued), "lic_dir": lic_dir,
            "issued": issued, "per_device_key": per_device_key}


def pack_mcu_assets(src_dir: str, out_path: str, uid: str = "",
                    asset_key: bytes = b"") -> dict:
    """资源目录 → APEASSET1 容器（v1；uid 给出时绑定设备指纹）。

    asset_key 给出时作为 outer_key 参与密钥派生（32B；与 MCU 端
    asset_read(..., outer_key=...) 对偶），实现“共享密文 + 每机密钥包装”。
    MCU 端用 apelock_mcu.asset_read(path, name) 解锁。
    """
    from .assets import pack_bundle
    if isinstance(asset_key, str):
        asset_key = asset_key.encode("utf-8")
    if asset_key and len(asset_key) != 32:
        raise ValueError("资产密钥必须 32 字节（--asset-key-file）")
    return pack_bundle(src_dir, out_path,
                       bind_fp=fp_from_uid(uid) if uid else "",
                       outer_key=asset_key or b"",
                       allow_unbound=True,  # 无密钥/无 uid 时允许公共资源
                       force_v1=True)       # MCU 仅支持 APEASSET1


def generate_asset_key() -> bytes:
    """生成 32B 随机资产密钥（构建端，不写入设备日志）。"""
    return os.urandom(32)


def wrap_asset_key(asset_key: bytes, machine_fp: str) -> str:
    """把 32B 资产密钥装进指向 machine_fp 的 lic-wrap 信封。

    设备端用 apelock_mcu.asset_key(wrap_b64) 拆开；一台设备的信封
    不能用于另一台（指纹不符 → 密钥错误 → 资产 HMAC 失败）。
    """
    if isinstance(asset_key, str):
        asset_key = asset_key.encode("utf-8")
    if len(asset_key) != 32:
        raise ValueError("资产密钥必须 32 字节")
    if not machine_fp:
        raise ValueError("包装资产密钥需要目标机指纹")
    return lic_wrap_encode(asset_key, machine_fp)


# ================================================================ CLI

def cmd_mcu(args) -> int:
    import binascii
    sub = getattr(args, "mcu_cmd", "")

    def _pubkey():
        if not getattr(args, "license", ""):
            return None
        from .license import load_public_key_raw
        return load_public_key_raw(args.license)

    def _priv_pem():
        return (os.path.join(args.keys_dir, "private.pem")
                if getattr(args, "keys_dir", "") else "")

    def _salt():
        return load_salt(args.salt) if getattr(args, "salt", "") else b""

    if sub == "lock":
        if not (os.path.isfile(args.input) or os.path.isdir(args.input)):
            print("错误: %s 不存在" % args.input)
            return 2
        try:
            r = lock_mcu(args.input, args.output or "dist_mcu",
                         product=args.product, expiry=args.expiry,
                         priv_pem=_priv_pem(), license_pub=_pubkey(),
                         uid=args.uid, salt=_salt(),
                         seed=args.seed, do_rename=not args.no_rename,
                         do_flatten=not args.no_flatten,
                         do_strings=not args.no_strings,
                         per_device_key=getattr(args, "per_device_key", False))
        except (ValueError, OSError) as e:
            print("错误:", e)
            return 2
        print("✅ MCU 交付目录: %s" % r["out_dir"])
        _n_files = r["stats"].get("files", 1)
        print("   载荷:   %s（%s，%d 层 PRF，混淆 字符串×%d 重命名×%d "
              "平坦×%d）"
              % (os.path.basename(r["enc"]),
                 ("工程 %d 文件" % _n_files) if _n_files > 1 else "单文件",
                 r["layers"],
                 r["stats"]["strings"], r["stats"]["renamed"],
                 r["stats"]["flattened"]))
        print("   运行端: %s（随产物分发）" % os.path.basename(r["loader"]))
        if r["lic"]:
            print("   许可证: %s（绑定 uid %s…）" % (os.path.basename(r["lic"]),
                                                    args.uid[:16]))
        if getattr(args, "per_device_key", False):
            print("   载荷密钥: 每机独立（X_i = HMAC-X(uid)，逐机构建）")
        if _pubkey() and args.uid:
            print("   设备运行: import %s（需 .lic 同目录）"
                  % os.path.splitext(os.path.basename(r["enc"]))[0])
        else:
            print("   ⚠️  无许可证模式：载荷仅 PRF 加密（防静态提取），"
                  "不防复制；一机一码请加 --license + --uid")
        return 0

    if sub == "lock-batch":
        if not (os.path.isfile(args.input) or os.path.isdir(args.input)):
            print("错误: %s 不存在" % args.input)
            return 2
        try:
            r = lock_mcu_batch(
                args.input, args.csv, args.output or "dist_mcu",
                product=args.product, expiry=args.expiry,
                priv_pem=_priv_pem(), license_pub=_pubkey(), salt=_salt(),
                seed=args.seed, do_rename=not args.no_rename,
                do_flatten=not args.no_flatten,
                do_strings=not args.no_strings,
                per_device_key=getattr(args, "per_device_key", False),
                force=getattr(args, "force", False))
        except (ValueError, OSError) as e:
            print("错误:", e)
            return 2
        print("✅ 批量构建: %d 台 → %s" % (r["count"], r["out_dir"]))
        if r["per_device_key"]:
            print("   模式: 每机载荷密钥（逐机目录 <serial>/）")
        else:
            print("   模式: 一次构建共享载荷 + 逐机 .lic")
            print("   载荷: %s" % os.path.basename(r["shared"]))
            print("   许可证: %s/<serial>.lic" % r["lic_dir"])
        return 0

    if sub == "issue":
        if getattr(args, "batch_csv", ""):
            try:
                r = issue_batch(
                    args.batch_csv, product=args.product, expiry=args.expiry,
                    salt=_salt(), lic_dir=args.lic_dir, priv_pem=args.key,
                    per_device_key=getattr(args, "per_device_key", False),
                    id_prefix=getattr(args, "id_prefix", ""),
                    force=getattr(args, "force", False))
            except (ValueError, OSError) as e:
                print("错误:", e)
                return 2
            print("✅ 批量签发: %d 张 → %s" % (r["count"], r["lic_dir"]))
            if r["per_device_key"]:
                print("   信封: 每机载荷密钥（须与构建端 --per-device-key 一致）")
            return 0
        try:
            uid = _validate_uid(args.uid)
        except ValueError as e:
            print("错误:", e)
            return 2
        lic_id = args.id or ("mcu_" + fp_from_uid(uid)[:8])
        lic = issue_uid_lic(uid, product=args.product,
                            expiry=args.expiry, lic_dir=args.lic_dir,
                            lic_id=lic_id, priv_pem=args.key,
                            salt=_salt(),
                            per_device_key=getattr(args, "per_device_key",
                                                   False))
        print("✅ 已签发:", os.path.join(args.lic_dir, lic_id + ".lic"))
        print("   绑定 uid=%s… fp=%s" % (uid[:16], fp_from_uid(uid)))
        if getattr(args, "per_device_key", False):
            print("   信封: 每机载荷密钥 X_i（须与构建端 --per-device-key 一致）")
        if args.print_lic:
            print(lic)
        return 0

    if sub == "assets":
        if not os.path.isdir(args.input):
            print("错误: 资源目录不存在 %s" % args.input)
            return 2
        asset_key = b""
        if getattr(args, "asset_key_file", ""):
            with open(args.asset_key_file, "rb") as f:
                asset_key = f.read()
            if len(asset_key) != 32:
                print("错误: 资产密钥必须 32 字节: %s" % args.asset_key_file)
                return 2
        info = pack_mcu_assets(args.input, args.output or "assets_mcu.ape",
                               uid=args.uid, asset_key=asset_key)
        print("✅ 资产容器: %s（%d 文件，%d 字节，绑定=%s，密钥=%s）"
              % (args.output or "assets_mcu.ape", info["files"],
                 info["bytes"], "uid" if args.uid else "无",
                 "outer-key" if asset_key else "无"))
        if asset_key:
            print("   MCU 端: key = apelock_mcu.asset_key('<wrap>'); "
                  "asset_read(..., outer_key=key)")
        print("   MCU 端: import apelock_mcu; "
              "data = apelock_mcu.asset_read('%s', '<文件名>')"
              % (args.output or "assets_mcu.ape"))
        return 0

    if sub == "asset-key":
        key = generate_asset_key()
        if getattr(args, "out", ""):
            with open(args.out, "wb") as f:
                f.write(key)
            print("✅ 资产密钥: %s（32 字节）" % args.out)
        if getattr(args, "wrap_fp", ""):
            print("   包装给 %s: %s"
                  % (args.wrap_fp, wrap_asset_key(key, args.wrap_fp)))
        print("   hex: %s" % binascii.hexlify(key).decode("ascii"))
        return 0

    print("错误: 未知 mcu 子命令")
    return 2
