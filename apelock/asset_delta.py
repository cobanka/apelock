# -*- coding: utf-8 -*-
"""APE-Asset 增量更新：按指纹 diff + 增量容器打包/合并协议。

协议（v1.12 补完）：

1.  ``pack_delta``   —— 新目录 + 旧容器 → 增量容器（只含 changed+added；
    manifest 里记录 ``delta.base_build_id`` 与 ``delta.removed``）。
2.  ``apply_delta``  —— 旧容器 + 增量容器 → 新全量容器（removed 丢弃；
    base_build_id 不符时拒绝合并，防止把增量贴到错误的基底上）。

全程密钥三元组 (bind_fp, outer_key, code_seed) 与普通容器一致；
合并路径明文只经内存（``pack_bundle_from_map``），不落临时文件。
"""
import hashlib
import os


def scan_dir_fingerprints(src_dir: str) -> dict:
    """扫描目录 → {相对路径: sha256_hex}。"""
    result = {}
    for root, dirs, files in os.walk(src_dir):
        dirs.sort()
        for fn in sorted(files):
            fp = os.path.join(root, fn)
            rel = os.path.relpath(fp, src_dir).replace(os.sep, "/")
            with open(fp, "rb") as f:
                result[rel] = hashlib.sha256(f.read()).hexdigest()
    return result


def diff_manifests(old_manifest: dict, new_scan: dict) -> dict:
    """对比新旧清单 → {"unchanged": [], "changed": [], "added": [], "removed": []}。"""
    old_fps = {f["name"]: f.get("fingerprint", "")
               for f in old_manifest.get("files", [])}
    new_names = set(new_scan)
    old_names = set(old_fps)
    return {
        "unchanged": sorted(n for n in new_names
                            if n in old_names and old_fps[n] == new_scan[n]),
        "changed": sorted(n for n in new_names
                          if n in old_names and old_fps[n] != new_scan[n]),
        "added": sorted(new_names - old_names),
        "removed": sorted(old_names - new_names),
    }


def _chunk_fps(data: bytes, cs: int):
    out = []
    for off in range(0, len(data), cs):
        out.append(hashlib.sha256(data[off:off + cs]).hexdigest())
    return out


def pack_delta(new_dir: str, old_bundle_path: str, out_path: str,
               bind_fp: str = "", outer_key: bytes = b"",
               code_seed: bytes = b"",
               build_id: str = "", chunk_size: int = 0,
               compress: bool = False, chunk_compress: bool = False) -> dict:
    """打增量容器。

    v1.11.1 改进项 7：对可比较的 v2 未压缩文件做**块级 diff**——只有
    明文块指纹变化的块进入增量包（伪文件 `#chunk:<name>:<idx>`）；
    其余情况（v1 容器/压缩文件/块数不一致）回退文件级整文件重传。

    manifest.delta 结构：
        {"base_build_id", "removed",
         "chunk_delta": {name: {"size", "chunk_size", "chunk_fps",
                                "sent": [idx...]}}}
    """
    from .assets import AssetBundle, pack_bundle_from_map
    old = AssetBundle(old_bundle_path, bind_fp=bind_fp,
                      outer_key=outer_key, code_seed=code_seed)
    old_manifest = old.manifest
    old_build = old_manifest.get("build_id", "")
    diff = diff_manifests(old_manifest, scan_dir_fingerprints(new_dir))
    old_by_name = {e["name"]: e for e in old_manifest.get("files", [])}
    files_map = {}
    chunk_delta = {}
    for rel in diff["changed"]:
        with open(os.path.join(new_dir, rel.replace("/", os.sep)), "rb") as f:
            data = f.read()
        e_old = old_by_name.get(rel) or {}
        cs = e_old.get("chunk_size") or (chunk_size or 0)
        old_fps = e_old.get("chunk_fps")
        can_chunk = (old_fps is not None and cs
                     and (not e_old.get("comp")
                          or e_old.get("chunk_comp") == 1))
        if can_chunk:
            new_fps = _chunk_fps(data, cs)
            if len(new_fps) != len(old_fps):
                can_chunk = False
        if can_chunk:
            sent = [i for i in range(len(new_fps))
                    if new_fps[i] != old_fps[i]]
            if sent and len(sent) * cs < len(data):
                for i in sent:
                    files_map["#chunk:%s:%d" % (rel, i)] = \
                        data[i * cs:(i + 1) * cs]
                chunk_delta[rel] = {"size": len(data), "chunk_size": cs,
                                    "chunk_fps": new_fps, "sent": sent}
                continue
        files_map[rel] = data          # 回退：整文件
    for rel in diff["added"]:
        with open(os.path.join(new_dir, rel.replace("/", os.sep)), "rb") as f:
            files_map[rel] = f.read()
    info = pack_bundle_from_map(
        files_map, out_path, bind_fp=bind_fp, outer_key=outer_key,
        code_seed=code_seed, build_id=build_id,
        chunk_size=chunk_size, compress=compress,
        chunk_compress=chunk_compress,
        extra_manifest={"delta": {"base_build_id": old_build,
                                  "removed": diff["removed"],
                                  "chunk_delta": chunk_delta}},
        allow_unbound=True)
    info["diff"] = diff
    info["base_build_id"] = old_build
    info["chunk_delta"] = chunk_delta
    return info


def apply_delta(old_bundle_path: str, delta_bundle_path: str, out_path: str,
                bind_fp: str = "", outer_key: bytes = b"",
                code_seed: bytes = b"",
                build_id: str = "", chunk_size: int = 0,
                compress: bool = False,
                chunk_compress: bool = False) -> dict:
    """旧容器 + 增量容器 → 新全量容器（removed 丢弃，明文仅内存途经）。"""
    from .assets import AssetBundle, pack_bundle_from_map
    old = AssetBundle(old_bundle_path, bind_fp=bind_fp,
                      outer_key=outer_key, code_seed=code_seed)
    delta = AssetBundle(delta_bundle_path, bind_fp=bind_fp,
                        outer_key=outer_key, code_seed=code_seed)
    dmeta = delta.manifest.get("delta") or {}
    old_build = old.manifest.get("build_id", "")
    want_base = dmeta.get("base_build_id", "")
    if want_base and old_build and want_base != old_build:
        raise ValueError(
            "APE-Asset 增量基底不符：增量基于 %s，旧容器为 %s"
            % (want_base, old_build))
    removed = set(dmeta.get("removed") or [])
    chunk_delta = dmeta.get("chunk_delta") or {}
    files_map = {}
    for name in old.names():
        if name not in removed and name not in chunk_delta:
            files_map[name] = old.read(name)
    # 块级重建：未变块取自旧容器，变化块取自增量包伪文件
    for name, meta in chunk_delta.items():
        sent = set(meta.get("sent") or ())
        parts = []
        for i in range(len(meta["chunk_fps"])):
            if i in sent:
                parts.append(delta.read("#chunk:%s:%d" % (name, i)))
            else:
                parts.append(old.read_chunk(name, i))
        data = b"".join(parts)
        if len(data) != meta["size"]:
            raise ValueError("APE-Asset 增量块重建长度不符: %s" % name)
        files_map[name] = data
    for name in delta.names():
        if name.startswith("#chunk:"):
            continue
        files_map[name] = delta.read(name)
    info = pack_bundle_from_map(
        files_map, out_path, bind_fp=bind_fp, outer_key=outer_key,
        code_seed=code_seed, build_id=build_id,
        chunk_size=chunk_size, compress=compress,
        chunk_compress=chunk_compress,
        allow_unbound=True)
    info["removed"] = sorted(removed)
    info["base_build_id"] = old_build
    info["chunk_files"] = sorted(chunk_delta)
    return info
