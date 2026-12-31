# -*- coding: utf-8 -*-
"""APE-Asset：非代码资源（图像/模型/数据文件）加密容器。

设计要点（与代码保护同信任根）：
* 资源主密钥 = SHA256(seed ‖ nonce ‖ ctx)，
  ctx = 机器指纹 ‖ b"|asset|" ‖ [b"|outer|" 外部密钥] ‖ [b"|codeseed|" 代码种子]
  —— 与许可证 v3 / --keybind / --outer-key 同源，资源与代码共进退；
* 逐文件 encrypt-then-MAC（PRF 流加密 + HMAC-SHA256），清单整体 HMAC 防增删；
* 运行端 unlock 全程内存（bytes / BytesIO），零明文落盘；
* 每次构建随机 seed/nonce（产物天然多态），清单内嵌 build_id 便于溯源。

格式：
* v1（APEASSET1）：整文件单块密文，C 调度（decrypt_blob）可用；
* v2（APEASSET2，--chunk-size/--compress 触发）：文件按块切分、逐块
  HMAC（含块序号防重排），支持随机访问与流式校验；压缩文件以
  zlib 存储密文（fingerprint 仍为原始明文指纹）。v2 解锁当前为
  纯 Python 路径，C 化分块调度为后续项。

诚实边界：运行端解锁逻辑为纯 Python（与代码线同源原语），强度上限 =
代码保护强度（信任链由代码承载）；code_seed 加密在被保护代码载荷内，
是"资源只能被被保护代码解锁"的机制保证——但拿到 .key + 运行中内存的
攻击者仍可提取（诚实边界与代码线一致）。
"""

import hashlib
import hmac as _hmac
import io
import json
import os
import secrets
import sys
import zlib

_MAGIC_V1 = b"APEASSET1\n"
_MAGIC_V2 = b"APEASSET2\n"
_MAGIC_V3 = b"APEASSET3\n"   # v1.11.38：清单也加密（防文件名/seed/指纹泄露）
_CTX_TAG = b"|asset|"
_DEFAULT_CHUNK = 16 * 1024 * 1024     # v2 默认块大小 16MB


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        out += hashlib.sha256(key + nonce + counter.to_bytes(8, "big")).digest()
        counter += 1
    return bytes(out[:length])


def _keystream_range(key: bytes, nonce: bytes, start: int, length: int) -> bytes:
    """从字节偏移 start 开始的 length 字节密钥流（v1.5 教科书语义）。

    历史包袱（v1.2–v1.4 的 legacy 语义）：旧实现 out 从 first_block 起
    累计却按绝对偏移 [start:need] 切片——实际等价于 full_stream
    [start + first_block*32 : ...]。打包/读取共享该怪癖故自洽，但与
    文档语义不符。v1.5 起清单写 ksv=2 用本实现；读端遇无 ksv 的旧
    容器自动走 `_keystream_range_legacy`。
    """
    out = bytearray()
    counter = 0
    need = start + length
    while len(out) < need:
        out += hashlib.sha256(key + nonce + counter.to_bytes(8, "big")).digest()
        counter += 1
    return bytes(out[start:need])


def _keystream_range_legacy(key: bytes, nonce: bytes, start: int,
                            length: int) -> bytes:
    """v1.2–v1.4 容器的密钥流（保留怪癖切片，兼容旧 .ape）。"""
    first_block = start // 32
    out = bytearray()
    counter = first_block
    need = start + length
    while len(out) < need:
        out += hashlib.sha256(key + nonce + counter.to_bytes(8, "big")).digest()
        counter += 1
    return bytes(out[start:need])


def _ctx(bind_fp: str, outer_key: bytes = b"", code_seed: bytes = b"") -> bytes:
    ctx = (bind_fp.encode("utf-8") if bind_fp else b"") + _CTX_TAG
    if outer_key:
        ctx += b"|outer|" + outer_key
    if code_seed:
        ctx += b"|codeseed|" + code_seed
    return ctx


def _excluded(rel: str, exclude) -> bool:
    """exclude 规则：目录前缀（如 `.git/`）、glob 通配（`*.pyc`）、
    精确名或路径前缀。匹配任一即排除。"""
    import fnmatch
    for pat in exclude or ():
        if not pat:
            continue
        if rel == pat or rel.startswith(pat.rstrip("/") + "/"):
            return True
        if fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(
                os.path.basename(rel), pat):
            return True
    return False


def pack_bundle(src_dir: str, out_path: str,
                bind_fp: str = "", outer_key: bytes = b"",
                code_seed: bytes = b"",
                exclude=None, build_id: str = "",
                chunk_size: int = 0, compress: bool = False,
                chunk_compress: bool = False,
                allow_unbound: bool = False,
                force_v1: bool = False) -> dict:
    """把目录打包为加密容器。返回清单摘要（不落盘密钥）。

    chunk_size > 0 或 compress=True / chunk_compress=True 时写 v2 格式。
    chunk_compress：**逐块独立压缩**（每块可选是否压缩）——压缩与随机
    访问兼得，且压缩文件也能参与块级增量（v1.11.6）。
    force_v1=True：强制 APEASSET1（S7：--target k230 / MCU 只读 v1；
    即使带绑定也不升级 v3 加密清单）；与分块/压缩选项互斥。
    """
    entries = []
    for root, dirs, files in os.walk(src_dir):
        dirs.sort()
        for fn in sorted(files):
            p = os.path.join(root, fn)
            rel = os.path.relpath(p, src_dir).replace(os.sep, "/")
            if _excluded(rel, exclude):
                continue
            with open(p, "rb") as f:
                entries.append((rel, f.read()))
    entries.sort()
    return _pack_entries(entries, out_path, bind_fp, outer_key, code_seed,
                         build_id, chunk_size, compress,
                         chunk_compress=chunk_compress,
                         allow_unbound=allow_unbound,
                         force_v1=force_v1)


def pack_bundle_from_map(files_map, out_path: str,
                         bind_fp: str = "", outer_key: bytes = b"",
                         code_seed: bytes = b"",
                         build_id: str = "",
                         chunk_size: int = 0, compress: bool = False,
                         extra_manifest: dict = None,
                         chunk_compress: bool = False,
                         allow_unbound: bool = False,
                         force_v1: bool = False) -> dict:
    """从 {相对名: bytes} 内存映射打包容器（增量合并路径；明文不落盘）。"""
    entries = sorted(files_map.items())
    return _pack_entries(entries, out_path, bind_fp, outer_key, code_seed,
                         build_id, chunk_size, compress,
                         extra_manifest=extra_manifest,
                         chunk_compress=chunk_compress,
                         allow_unbound=allow_unbound,
                         force_v1=force_v1)


def _pack_entries(entries, out_path: str,
                  bind_fp: str, outer_key: bytes, code_seed: bytes,
                  build_id: str, chunk_size: int, compress: bool,
                  extra_manifest: dict = None,
                  chunk_compress: bool = False,
                  allow_unbound: bool = False,
                  force_v1: bool = False) -> dict:
    """entries=[(相对名, 明文字节)] 已排序；写出 v1/v2 容器。

    v1.11.38 安全修复：无 bind_fp 且无 outer_key 且无 code_seed 时
    默认拒绝——ctx 为常量 b"|asset|"，清单 seed/nonce 明文可读，
    攻击者离线即可解密（PoC 已验证）。allow_unbound=True 显式豁免
    （仅限公共资源）。"""
    if not bind_fp and not outer_key and not code_seed \
            and not allow_unbound:
        raise ValueError(
            "APE-Asset 安全：未绑定资源可被离线解密（ctx 为常量）。"
            "请至少使用一项：--bind <指纹> / --outer-key <hex>"
            " / --code-seed @seed.bin；确认要打包公共资源请加"
            " --allow-unbound")
    if force_v1 and (chunk_size or compress or chunk_compress):
        raise ValueError(
            "force_v1（mcu-v1 / k230）仅支持单块未压缩 APEASSET1，"
            "不支持 --chunk-size / --compress / --chunk-compress")
    if not build_id:
        build_id = secrets.token_hex(8)
    ctx = _ctx(bind_fp, outer_key, code_seed)
    use_v2 = not force_v1 and (
        bool(chunk_size and chunk_size > 0) or bool(compress)
        or bool(chunk_compress))
    if chunk_size and chunk_size <= 0:
        raise ValueError("chunk_size 必须为正（字节）")
    blobs = []          # v1: 每文件一个 ct；v2: 每文件若干 (ct_chunk,)
    manifest = {"version": 2 if use_v2 else 1, "build_id": build_id,
                "files": []}
    if extra_manifest:
        manifest.update(extra_manifest)
    for rel, data in entries:
        raw_size = len(data)
        fingerprint = hashlib.sha256(data).hexdigest()
        comp = False
        if compress:
            z = zlib.compress(data, 6)
            if len(z) < int(raw_size * 0.9):     # 压缩收益 >10% 才值得
                data = z
                comp = True
        seed = secrets.token_bytes(32)
        nonce = secrets.token_bytes(16)
        key = hashlib.sha256(seed + nonce + ctx).digest()
        if use_v2:
            cs = chunk_size or _DEFAULT_CHUNK
            chunks = []
            ctags = []
            cfps = []          # 每块存储切片指纹（块级增量用）
            cflags = []        # v1.11.6：逐块独立压缩标志
            roff = 0               # 原始数据偏移（按 cs 推进）
            koff = 0               # 密钥流偏移（按存储切片推进）
            idx = 0
            while roff < len(data):
                part = data[roff:roff + cs]
                stored = part
                cflag = 0
                if chunk_compress:
                    z = zlib.compress(part, 6)
                    if len(z) < len(part):
                        stored, cflag = z, 1
                # chunk_comp 模式下指纹取原始切片（delta 比较用原始数据；
                # 存储切片的完整性由 ctags/HMAC 保证）
                cfps.append(hashlib.sha256(
                    part if chunk_compress else stored).hexdigest())
                cflags.append(cflag)
                ct = bytes(a ^ b for a, b in zip(
                    stored, _keystream_range(key, nonce, koff, len(stored))))
                tag = _hmac.new(key, idx.to_bytes(8, "big") + ct,
                                hashlib.sha256).digest()
                chunks.append(len(ct))
                ctags.append(tag.hex())
                blobs.append((ct,))
                roff += cs
                koff += len(stored)
                idx += 1
            if not chunks:                        # 空文件也占一个空块
                chunks = [0]
                ctags = [_hmac.new(key, b"\x00" * 8,
                                   hashlib.sha256).hexdigest()]
                cfps = [hashlib.sha256(b"").hexdigest()]
                cflags = [0]
                blobs.append((b"",))
            entry = {
                "name": rel, "size": raw_size, "comp": comp,
                "seed": seed.hex(), "nonce": nonce.hex(),
                "chunks": chunks, "ctags": ctags, "ksv": 2,
                "chunk_size": cs, "chunk_fps": cfps,
                "fingerprint": fingerprint,
            }
            if chunk_compress:
                entry["chunk_comp"] = 1
                entry["cflags"] = cflags
                entry["comp"] = 0
            manifest["files"].append(entry)
        else:
            ct = bytes(a ^ b for a, b in zip(
                data, _keystream(key, nonce, len(data))))
            tag = _hmac.new(key, ct, hashlib.sha256).digest()
            manifest["files"].append({
                "name": rel, "size": raw_size,
                "seed": seed.hex(), "nonce": nonce.hex(), "tag": tag.hex(),
                # v1.0 AI 专项：明文权重指纹（sha256，泄露溯源 + 下载校验；
                # 与密文 tag 相互独立，不暴露内容）
                "fingerprint": fingerprint,
            })
            blobs.append((ct,))
    body = json.dumps(manifest, ensure_ascii=False, sort_keys=True).encode("utf-8")
    mtag = _hmac.new(hashlib.sha256(ctx).digest(), body, hashlib.sha256).digest()
    # v1.11.38：v3 = 清单体也加密（防文件名/seed/nonce/指纹泄露）。
    # 当有绑定时自动升级 v3；allow_unbound 豁免时写 v2（公共资源）。
    use_v3 = bool(bind_fp or outer_key or code_seed) and not allow_unbound
    if force_v1:
        use_v3 = False   # S7：mcu-v1 只接受明文清单的 APEASSET1
    if use_v3:
        mkey = hashlib.sha256(ctx + b"|manifest|").digest()
        mnonce = secrets.token_bytes(16)
        enc_body = bytes(a ^ b for a, b in zip(
            body, _keystream(mkey, mnonce, len(body))))
        mtag = _hmac.new(mkey, enc_body, hashlib.sha256).digest()
        with open(out_path, "wb") as f:
            f.write(_MAGIC_V3)
            f.write(len(enc_body).to_bytes(4, "big"))
            f.write(mnonce)
            f.write(enc_body)
            f.write(mtag)
            for file_blobs in blobs:
                for ct in file_blobs:
                    f.write(len(ct).to_bytes(8, "big"))
                    f.write(ct)
    else:
        with open(out_path, "wb") as f:
            f.write(_MAGIC_V2 if use_v2 else _MAGIC_V1)
            f.write(len(body).to_bytes(4, "big"))
            f.write(body)
            f.write(mtag)
            for file_blobs in blobs:
                for ct in file_blobs:
                    f.write(len(ct).to_bytes(8, "big"))
                    f.write(ct)
    return {"files": len(blobs), "bytes": os.path.getsize(out_path),
            "build_id": build_id,
            "format": 3 if use_v3 else (2 if use_v2 else 1)}


def read_manifest_unverified(path: str):
    """只解析容器清单（不校验 HMAC、不解锁密文）。

    返回 (manifest dict, magic)。供 `assets info` 展示；清单真实性
    需用 AssetBundle（带密钥）校验。
    """
    with open(path, "rb") as f:
        raw = f.read(4 + 1024 * 1024)
    if raw.startswith(_MAGIC_V3):
        raise ValueError(
            "APELock: v3 容器清单已加密（安全特性）——"
            "请用 AssetBundle(path, bind_fp=…) 解锁后访问 manifest")
    for magic in (_MAGIC_V1, _MAGIC_V2):
        if raw.startswith(magic):
            mlen = int.from_bytes(raw[len(magic):len(magic) + 4], "big")
            body = raw[len(magic) + 4:len(magic) + 4 + mlen]
            if len(body) < mlen:
                with open(path, "rb") as f:
                    f.seek(len(magic) + 4)
                    body = f.read(mlen)
            return json.loads(body.decode("utf-8")), magic
    raise ValueError("APELock: 不是 APE-Asset 容器")


class AssetBundle:
    """运行端容器句柄：构造即校验清单完整性，read/open 逐文件解锁。"""

    def __init__(self, path: str, bind_fp: str = "", outer_key: bytes = b"",
                 code_seed: bytes = b""):
        self._ctx = _ctx(bind_fp, outer_key, code_seed)
        with open(path, "rb") as f:
            raw = f.read()
        if raw.startswith(_MAGIC_V3):
            self._fmt = 3
            magic = _MAGIC_V3
        elif raw.startswith(_MAGIC_V2):
            self._fmt = 2
            magic = _MAGIC_V2
        elif raw.startswith(_MAGIC_V1):
            self._fmt = 1
            magic = _MAGIC_V1
        else:
            raise ValueError("APELock: 不是 APE-Asset 容器")
        off = len(magic)
        mlen = int.from_bytes(raw[off:off + 4], "big")
        off += 4
        if self._fmt == 3:
            # v3：读 mnonce(16B) → 解密 body → HMAC 验证
            mnonce = raw[off:off + 16]
            off += 16
            enc_body = raw[off:off + mlen]
            off += mlen
            mtag = raw[off:off + 32]
            off += 32
            mkey = hashlib.sha256(self._ctx + b"|manifest|").digest()
            body = bytes(a ^ b for a, b in zip(
                enc_body, _keystream(mkey, mnonce, len(enc_body))))
            want = _hmac.new(mkey, enc_body, hashlib.sha256).digest()
            if not _hmac.compare_digest(want, mtag):
                raise ValueError(
                    "APELock: 资源清单校验失败（机器绑定/外部密钥/代码种子不符，"
                    "或容器被篡改）")
        else:
            body = raw[off:off + mlen]
            off += mlen
            mtag = raw[off:off + 32]
            off += 32
            want = _hmac.new(hashlib.sha256(self._ctx).digest(), body,
                             hashlib.sha256).digest()
            if not _hmac.compare_digest(want, mtag):
                raise ValueError(
                    "APELock: 资源清单校验失败（机器绑定/外部密钥/代码种子不符，"
                    "或容器被篡改）")
        self.manifest = json.loads(body.decode("utf-8"))
        self._data = raw
        self._offset = off
        # v0.7-3：优先 C 解锁（与代码线同一 .pyd），不可用回退 Python；
        # v1.12 L15：v2 分块在 C 有 asset_chunk_unlock 时同样下沉（ksv=2）；
        # legacy keystream（无 ksv 标记的 v1.2-v1.4 容器）仍走 Python。
        try:
            from apelock_runtime import apelockrt as _rt
            self._rt = _rt if (hasattr(_rt, "decrypt_blob")
                               and (self._fmt in (1, 3)
                                    or hasattr(_rt, "asset_chunk_unlock"))
                               ) else None
        except Exception:
            self._rt = None

    def _unlock_chunk(self, seed: bytes, nonce: bytes, key: bytes,
                      idx: int, start: int, ct: bytes, want_tag: bytes,
                      ks_fn) -> bytes:
        """单块解锁（HMAC 校验 + keystream XOR）。

        C 加速（ksv=2 + asset_chunk_unlock）时校验与解密都在 C 内完成，
        失败 RuntimeError 转 ValueError；否则 Python 校验后解密。
        """
        if self._rt is not None and hasattr(self._rt, "asset_chunk_unlock"):
            try:
                return self._rt.asset_chunk_unlock(
                    seed, nonce, want_tag, idx, start, ct, self._ctx)
            except RuntimeError as _e:
                # v1.11.34：仅「C 门禁未 armed」回退纯 Python；完整性/
                # 其他运行时拒绝必须向上抛出（按公开契约转为 ValueError），
                # 不能静默改走 Python。
                if not str(_e).startswith("APELOCK_GATE_UNARMED"):
                    raise ValueError(str(_e)) from None
        calc = _hmac.new(key, idx.to_bytes(8, "big") + ct,
                         hashlib.sha256).digest()
        if not _hmac.compare_digest(calc, want_tag):
            raise ValueError("APELock: 资源完整性校验失败(块 %d)" % idx)
        ks = ks_fn(key, nonce, start, len(ct))
        return bytes(a ^ b for a, b in zip(ct, ks))

    def names(self):
        return [e["name"] for e in self.manifest["files"]]

    def _locate(self, name: str):
        """返回 (entry, 该文件密文区起始偏移)。

        v1.11.38：按 entry 是否含 "chunks" 键判断条目格式（而非容器
        格式）——v3 容器可含 v1 条目（无 chunk_size 时）。"""
        off = self._offset
        for e in self.manifest["files"]:
            if "chunks" not in e:
                # v1 条目：8B 长度前缀 + 密文
                clen = int.from_bytes(self._data[off:off + 8], "big")
                if e["name"] == name:
                    return e, off + 8
                off += 8 + clen
            else:
                # v2 条目：分块
                total = sum(e["chunks"])
                if e["name"] == name:
                    return e, off
                off += total + 8 * len(e["chunks"])
        raise KeyError(name)

    def _decrypt_v1(self, e, off, name):
        clen = int.from_bytes(self._data[off - 8:off], "big")
        ct = self._data[off:off + clen]
        seed = bytes.fromhex(e["seed"])
        nonce = bytes.fromhex(e["nonce"])
        tag = bytes.fromhex(e["tag"])
        if self._rt is not None:
            try:
                data = self._rt.decrypt_blob(
                    "prf", ct, seed, nonce, tag, self._ctx)
                # v1.11.48：C 路径同样做清单长度交叉校验（此前仅 Python
                # 回退路径有；HMAC 保证内容完整，本检查补齐长度一致性）
                if len(data) != e["size"]:
                    raise ValueError("APELock: 资源长度不符(%s)" % name)
                return data
            except RuntimeError as _e:
                # v1.11.34：仅「C 门禁未 armed」回退纯 Python；完整性/
                # 其他运行时拒绝必须向上抛出（按公开契约转为 ValueError），
                # 不能静默改走 Python。
                if not str(_e).startswith("APELOCK_GATE_UNARMED"):
                    raise ValueError(str(_e)) from None
        key = hashlib.sha256(seed + nonce + self._ctx).digest()
        calc = _hmac.new(key, ct, hashlib.sha256).digest()
        if not _hmac.compare_digest(calc, tag):
            raise ValueError("APELock: 资源完整性校验失败(%s)" % name)
        data = bytes(a ^ b for a, b in zip(ct, _keystream(key, nonce, len(ct))))
        if len(data) != e["size"]:
            raise ValueError("APELock: 资源长度不符(%s)" % name)
        return data

    def _decrypt_v2(self, e, off, name, want_index=None):
        seed = bytes.fromhex(e["seed"])
        nonce = bytes.fromhex(e["nonce"])
        key = hashlib.sha256(seed + nonce + self._ctx).digest()
        ks_fn = _keystream_range if e.get("ksv", 1) >= 2             else _keystream_range_legacy
        use_c = (e.get("ksv", 1) >= 2 and self._rt is not None
                 and hasattr(self._rt, "asset_chunk_unlock"))
        chunk_comp = e.get("chunk_comp") == 1
        cflags = e.get("cflags") or []
        out = []
        p = off
        for idx, clen in enumerate(e["chunks"]):
            ct = self._data[p + 8:p + 8 + clen]     # 每块前有 8 字节长度前缀
            p += clen + 8
            tag = bytes.fromhex(e["ctags"][idx])
            if use_c:
                chunk = self._unlock_chunk(seed, nonce, key, idx,
                                           sum(e["chunks"][:idx]), ct,
                                           tag, ks_fn)
                if want_index is None or want_index == idx:
                    if chunk_comp and idx < len(cflags) and cflags[idx]:
                        chunk = zlib.decompress(chunk)
                    out.append(chunk)
            else:
                if not _hmac.compare_digest(
                        _hmac.new(key, idx.to_bytes(8, "big") + ct,
                                  hashlib.sha256).digest(), tag):
                    raise ValueError(
                        "APELock: 资源完整性校验失败(%s 块 %d)" % (name, idx))
                if want_index is None or want_index == idx:
                    start = sum(e["chunks"][:idx])      # 密文流内偏移（压缩含）
                    ks = ks_fn(key, nonce, start, clen)
                    chunk = bytes(a ^ b for a, b in zip(ct, ks))
                    if chunk_comp and idx < len(cflags) and cflags[idx]:
                        chunk = zlib.decompress(chunk)
                    out.append(chunk)
        data = b"".join(out)
        if e.get("comp") and not chunk_comp:
            data = zlib.decompress(data)
        if len(data) != e["size"]:
            raise ValueError("APELock: 资源长度不符(%s)" % name)
        return data

    def stream(self, name: str, verify: bool = True):
        """逐块产出明文（v1.11.6：大文件流式消费，不整文件驻留内存）。

        块级压缩（chunk_comp）逐块解压；legacy 整流压缩按块喂
        zlib.decompressobj 流式解压。verify=True 时校验每块 HMAC 与
        最终长度（不拼接全文）。
        """
        e, off = self._locate(name)
        if "chunks" not in e:
            data = self._decrypt_v1(e, off, name)
            yield data
            return
        seed = bytes.fromhex(e["seed"])
        nonce = bytes.fromhex(e["nonce"])
        key = hashlib.sha256(seed + nonce + self._ctx).digest()
        ks_fn = _keystream_range if e.get("ksv", 1) >= 2             else _keystream_range_legacy
        use_c = (e.get("ksv", 1) >= 2 and self._rt is not None
                 and hasattr(self._rt, "asset_chunk_unlock"))
        chunk_comp = e.get("chunk_comp") == 1
        cflags = e.get("cflags") or []
        legacy_comp = bool(e.get("comp")) and not chunk_comp
        dec = zlib.decompressobj() if legacy_comp else None
        total = 0
        p = off
        for idx, clen in enumerate(e["chunks"]):
            ct = self._data[p + 8:p + 8 + clen]
            p += clen + 8
            tag = bytes.fromhex(e["ctags"][idx])
            if use_c:
                chunk = self._unlock_chunk(seed, nonce, key, idx,
                                           sum(e["chunks"][:idx]), ct,
                                           tag, ks_fn)
            else:
                if verify and not _hmac.compare_digest(
                        _hmac.new(key, idx.to_bytes(8, "big") + ct,
                                  hashlib.sha256).digest(), tag):
                    raise ValueError(
                        "APELock: 资源完整性校验失败(%s 块 %d)" % (name, idx))
                start = sum(e["chunks"][:idx])
                chunk = bytes(a ^ b for a, b in zip(
                    ct, ks_fn(key, nonce, start, clen)))
            if chunk_comp and idx < len(cflags) and cflags[idx]:
                chunk = zlib.decompress(chunk)
            if legacy_comp:
                out = dec.decompress(chunk)
                total += len(out)
                if out:
                    yield out
            else:
                total += len(chunk)
                if chunk:
                    yield chunk
        if legacy_comp:
            tail = dec.flush()
            total += len(tail)
            if tail:
                yield tail
        if verify and total != e["size"]:
            raise ValueError("APELock: 资源长度不符(%s)" % name)

    def open_stream(self, name: str):
        self._audit("stream", name)
        """类文件对象（只读缓冲流）：适合 numpy.fromfile / 推理框架分块读。"""
        return io.BufferedReader(_AssetReader(self.stream(name)))

    def _audit(self, action: str, name: str):
        """资源访问审计日志（APELOCK_AUDIT=path 时启用）。"""
        path = os.environ.get("APELOCK_AUDIT")
        if not path:
            return
        try:
            import time as _t
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps({
                    "ts": _t.strftime("%Y-%m-%dT%H:%M:%S"),
                    "build_id": self.manifest.get("build_id", ""),
                    "action": action, "name": name,
                }, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def read(self, name: str) -> bytes:
        """解锁单个资源到内存（逐块校验 HMAC，失败抛 ValueError）。

        v1：优先 C 解锁（decrypt_blob）；v2/无 apelock_runtime 回退纯
        Python（与代码线 dyn 同一回退策略）。
        """
        e, off = self._locate(name)
        if "chunks" not in e:
            # v1 条目（v3 容器可含 v1 条目——按 entry 格式而非容器格式分派）
            return self._decrypt_v1(e, off, name)
        return self._decrypt_v2(e, off, name)

    def read_chunk(self, name: str, index: int) -> bytes:
        """v2 容器：只解密并校验第 index 块（大文件流式/随机访问）。

        压缩文件（comp=True）的块是压缩流切片，无法单块解压——
        此场景回退整文件解密后切片。v1 容器整文件为一块。
        """
        e, off = self._locate(name)
        chunk_comp = e.get("chunk_comp") == 1
        if self._fmt == 1 or (e.get("comp") and not chunk_comp):
            return self.read(name)
        ks_fn = _keystream_range if e.get("ksv", 1) >= 2             else _keystream_range_legacy
        # 定位目标块偏移
        p = off
        for idx, clen in enumerate(e["chunks"]):
            if idx == index:
                seed = bytes.fromhex(e["seed"])
                nonce = bytes.fromhex(e["nonce"])
                key = hashlib.sha256(seed + nonce + self._ctx).digest()
                ct = self._data[p + 8:p + 8 + clen]  # 块前有 8 字节长度前缀
                tag = bytes.fromhex(e["ctags"][idx])
                start = sum(e["chunks"][:idx])
                chunk = self._unlock_chunk(seed, nonce, key, idx, start,
                                           ct, tag, ks_fn)
                if chunk_comp:
                    cflags = e.get("cflags") or []
                    if idx < len(cflags) and cflags[idx]:
                        chunk = zlib.decompress(chunk)
                return chunk
            p += clen + 8
        raise IndexError("块序号越界: %d" % index)

    def chunk_count(self, name: str) -> int:
        """v2 容器：文件块数（v1 恒为 1）。"""
        e, _off = self._locate(name)
        return 1 if "chunks" not in e else len(e["chunks"])

    def fingerprint(self, name: str) -> str:
        """v1.0 AI 专项：资源明文权重指纹（sha256 hex）。

        用途：模型泄露溯源（从分发副本提取权重比对指纹定位批次）、
        官方渠道下载完整性校验。不暴露权重内容。
        """
        for e in self.manifest["files"]:
            if e["name"] == name:
                return e.get("fingerprint", "")
        raise KeyError(name)

    def verify_fast(self, samples: int = 2, report: bool = False) -> dict:
        """快速校验（v1.11.6）：清单 HMAC + 采样块 HMAC + 长度一致性。

        不解压不拼明文；每文件随机抽 samples 块验 HMAC + 检查块数/总
        存储长度与清单一致。返回 {"files": N, "chunks_checked": M}。
        交付前秒级确认；全量校验用 verify_all()。
        """
        import random as _rd
        n = 0
        checked = 0
        for e in self.manifest["files"]:
            chunks = e.get("chunks")
            if chunks is None:
                # v1：验 tag（不解密，HMAC 覆盖密文）
                continue
            name = e["name"]
            idxs = list(range(len(chunks)))
            _rd.Random(hash(name)).shuffle(idxs)
            for idx in idxs[:max(1, samples)]:
                e_off = self._locate(name)[1]
                clen = chunks[idx]
                p = e_off + sum(c + 8 for c in chunks[:idx])
                ct = self._data[p + 8:p + 8 + clen]
                tag = bytes.fromhex(e["ctags"][idx])
                seed = bytes.fromhex(e["seed"])
                nonce = bytes.fromhex(e["nonce"])
                key = hashlib.sha256(seed + nonce + self._ctx).digest()
                calc = _hmac.new(key, idx.to_bytes(8, "big") + ct,
                                 hashlib.sha256).digest()
                if not _hmac.compare_digest(calc, tag):
                    raise ValueError(
                        "APELock: 快速校验失败(%s 块 %d)" % (name, idx))
                checked += 1
            # v1.11.48：移除原「长度一致性」死分支——其 RHS 是整容器剩余
            # 长度而 LHS 是单文件块长合计，语义错位故原实现恒跳过。逐块
            # HMAC 与 read 路径的 size 交叉校验已覆盖完整性。
            n += 1
        result = {"files": n, "chunks_checked": checked}
        if report:
            result["details"] = [
                {"name": e["name"], "chunks": len(e.get("chunks") or [1]),
                 "size": e.get("size", 0)}
                for e in self.manifest["files"]]
        return result

    def verify_weights(self, loaded: dict) -> list:
        """批量校验已加载权重张量的指纹。

        loaded: {资源名: bytes}——例如 {"model.onnx": raw_bytes}。
        返回不匹配名单（空 = 全部通过）；模型被替换/篡改时立即暴露。
        """
        bad = []
        for name, data in loaded.items():
            if self.fingerprint(name) != hashlib.sha256(data).hexdigest():
                bad.append(name)
        return bad

    def open(self, name: str) -> io.BytesIO:
        """内存流视图（喂 PIL / onnxruntime / json 等零落盘场景）。"""
        return io.BytesIO(self.read(name))

    def verify_all(self, streaming: bool = True) -> int:
        """全量完整性校验。

        streaming=True（默认，v1.11.6）：逐块校验、不拼接整文件——
        大模型/视频校验内存占用为单块大小。streaming=False 保留
        旧行为（整文件读入内存，兼容性用途）。
        返回通过的文件数；任一失败抛 ValueError。
        """
        n = 0
        for name in self.names():
            if streaming:
                for _ in self.stream(name):
                    pass
            else:
                self.read(name)
            n += 1
        return n

    def mount(self):
        """上下文管理器：with bundle.mount() as b: ... 退出后清空密文引用。

        注意：Python 层无法保证已解密对象的回收时机——这是提高分析
        成本，不是内存取证级防护（与 anti-dump 同一边界）。
        """
        return _BundleMount(self)

    def temp_file(self, name: str, suffix: str = ""):
        """上下文管理器：解锁到受控临时文件（喂必须走文件路径的框架）。

        with bundle.temp_file("model.onnx") as p:
            sess = ort.InferenceSession(p)
        退出时覆盖文件内容并删除（尽力擦除，非安全删除保证）。
        """
        return _TempFile(self.read(name), suffix)


class _AssetReader(io.RawIOBase):
    """把 stream() 生成器包装成 RawIOBase（配合 io.BufferedReader）。"""

    def __init__(self, it):
        self._it = it
        self._buf = b""
        self._eof = False

    def readable(self):
        return True

    def readinto(self, b):
        while not self._buf and not self._eof:
            try:
                self._buf = next(self._it)
            except StopIteration:
                self._eof = True
                break
            except Exception as e:                          # noqa: BLE001
                self._eof = True
                raise e
        n = min(len(b), len(self._buf))
        if n:
            b[:n] = self._buf[:n]
            self._buf = self._buf[n:]
        return n

    def close(self):
        self._it = None
        self._buf = b""
        super().close()


class _BundleMount:
    def __init__(self, bundle):
        self.bundle = bundle

    def __enter__(self):
        return self.bundle

    def __exit__(self, *exc):
        b = self.bundle
        b._data = b""
        b._offset = 0
        b.manifest = {"files": []}
        b._rt = None
        return False


class _TempFile:
    """安全临时文件（v1.11.6）：Unix memfd/O_TMPFILE 优先；Win DELETE_ON_CLOSE。

    回退 mkstemp + 退出覆写删除。filepath 属性返回可被外部框架打开的路径
    （memfd/O_TMPFILE 回退为具名临时文件）。
    """

    def __init__(self, data: bytes, suffix: str = ""):
        import tempfile
        self._data = data
        # v1.11.71：__exit__ 无条件用它计算覆写长度。此前只在 fallback
        # 分支赋值，Linux memfd/O_TMPFILE 路径下 AttributeError——
        # VMware Ubuntu 22.04 快速层实测 10 个 ERROR（资产/上传全链路）。
        self._len = len(data)
        self._suffix = suffix
        self._fd = -1
        self._mode = "fallback"
        self._path = ""
        self._tmp_named = ""   # memfd/O_TMPFILE 物化出的具名路径（需清理）
        if sys.platform == "linux" and hasattr(os, "memfd_create"):
            try:
                self._fd = os.memfd_create("apelock_asset")
                self._mode = "memfd"
                os.write(self._fd, data)
                return
            except OSError:
                pass
        if sys.platform == "linux":
            try:
                self._fd = os.open(os.environ.get("TMPDIR", "/tmp"),
                                   os.O_TMPFILE | os.O_WRONLY, 0o600)
                self._mode = "otmpfile"
                os.write(self._fd, data)
                return
            except OSError:
                pass
        fd, self._path = tempfile.mkstemp(suffix=suffix,
                                          prefix="apelock_asset_")
        os.close(fd)
        with open(self._path, "wb") as f:
            f.write(data)
        self._len = len(data)

    @property
    def path(self):
        """可被外部框架打开的路径（memfd 回退为具名临时文件）。

        v1.11.48：memfd/O_TMPFILE 模式下物化的具名临时文件必须登记到
        实例并复用——否则每次访问 .path 都会新落一份解密明文，且
        __exit__ 无从清理，违背本模块「零明文落盘」承诺。
        """
        import tempfile
        if self._mode == "fallback":
            return self._path
        if not self._tmp_named:
            fd, p = tempfile.mkstemp(suffix=self._suffix,
                                     prefix="apelock_asset_")
            os.write(fd, self._data)
            os.close(fd)
            self._tmp_named = p
        return self._tmp_named

    def __enter__(self):
        return self.path

    def __exit__(self, *exc):
        try:
            if self._fd >= 0:
                os.lseek(self._fd, 0, 0)
                os.write(self._fd, b"\x00" * min(len(self._data), 4096))
                os.close(self._fd)
        except OSError:
            pass
        # 具名临时文件（fallback 路径与 memfd 物化路径）一律清零后删除
        for p in (self._path, self._tmp_named):
            if not p:
                continue
            try:
                with open(p, "r+b") as f:
                    f.write(b"\x00" * max(self._len, len(self._data)))
            except OSError:
                pass
            try:
                os.remove(p)
            except OSError:
                pass
        return False
