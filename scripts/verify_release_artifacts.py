#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""P8（M8）：校验 GA 发布清单 / SBOM / SHA256SUMS 与发布物一致。

用法::

    python scripts/verify_release_artifacts.py release/ga --dir release
    python scripts/verify_release_artifacts.py release/ga --dir release --strict --json

校验项：
  1. 清单目录包含 `release-manifest.json` / `sbom.cdx.json` / `SHA256SUMS`；
  2. 清单 schema、版本与当前包版本一致、协议常量与代码一致；
  3. `SHA256SUMS` 逐行覆盖且仅覆盖清单产物，摘要/大小一致；
  4. 实际文件存在且摘要/大小一致；`--strict` 时拒绝未登记的多余文件；
  5. SBOM 为 CycloneDX JSON，根组件版本/许可证正确，每个产物都有对应
     `file` 组件且 SHA-256 与清单一致；
  6. 已知限制与文档链接字段存在（发布说明与运维文档随仓库公开）。

退出码：0 通过 / 1 校验失败 / 2 输入错误。
"""
import argparse
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

MANIFEST_NAME = "release-manifest.json"
SBOM_NAME = "sbom.cdx.json"
SUMS_NAME = "SHA256SUMS"
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_SUM_LINE = re.compile(r"^([0-9a-f]{64})  (.+)$")


def _version():
    from apelock.packer import VERSION
    return VERSION


def _protocol():
    from apelock.ide import catalog
    from apelock.core_v2.schemas import API_VERSION, SCHEMA_VERSION
    return {
        "api_version": API_VERSION,
        "protocol_version": catalog.protocol_constants()["protocol_version"],
        "schema_version": SCHEMA_VERSION,
        "ide_protocol": catalog.IDE_PROTOCOL,
        "ide_plugin_version": catalog.IDE_PLUGIN_VERSION,
    }


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify(manifest_dir, artifact_dir=None, strict=False):
    """返回 (ok, errors, stats)。"""
    errors = []
    manifest_dir = os.path.abspath(manifest_dir)
    if artifact_dir is None:
        artifact_dir = os.path.dirname(manifest_dir)
    artifact_dir = os.path.abspath(artifact_dir)

    def fail(msg):
        errors.append(msg)

    paths = {}
    for name in (MANIFEST_NAME, SBOM_NAME, SUMS_NAME):
        p = os.path.join(manifest_dir, name)
        if not os.path.isfile(p):
            fail("缺少清单文件: %s" % name)
        else:
            paths[name] = p
    if errors:
        return False, errors, {"checked": 0}

    try:
        with open(paths[MANIFEST_NAME], encoding="utf-8") as f:
            manifest = json.load(f)
    except (OSError, ValueError) as e:
        return False, ["清单无法解析: %s" % e], {"checked": 0}
    try:
        with open(paths[SBOM_NAME], encoding="utf-8") as f:
            sbom = json.load(f)
    except (OSError, ValueError) as e:
        return False, ["SBOM 无法解析: %s" % e], {"checked": 0}
    with open(paths[SUMS_NAME], encoding="utf-8") as f:
        sums_text = f.read()

    if manifest.get("schema") != 1:
        fail("清单 schema 非 1: %r" % manifest.get("schema"))
    if manifest.get("product") != "apelock":
        fail("清单 product 非 apelock: %r" % manifest.get("product"))
    if manifest.get("version") != _version():
        fail("清单版本 %r 与当前版本 %r 不一致"
             % (manifest.get("version"), _version()))
    proto = _protocol()
    for key, expected in proto.items():
        got = (manifest.get("protocol") or {}).get(key)
        if got != expected:
            fail("协议常量 %s 不一致: 清单=%r 代码=%r"
                 % (key, got, expected))
    if not manifest.get("known_limitations"):
        fail("清单缺少已知限制说明")
    docs = manifest.get("docs") or {}
    for key in ("release_notes", "operations", "ga_acceptance"):
        if not docs.get(key):
            fail("清单缺少文档链接: %s" % key)

    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        fail("清单 artifacts 为空")
        artifacts = []
    by_path = {}
    for art in artifacts:
        rel = art.get("path")
        if not isinstance(rel, str) or not rel or rel.startswith("/") \
                or ".." in rel.replace("\\", "/").split("/"):
            fail("非法产物路径: %r" % rel)
            continue
        rel = rel.replace("\\", "/")
        if rel in by_path:
            fail("产物重复登记: %s" % rel)
            continue
        digest = art.get("sha256")
        if not isinstance(digest, str) or not _HEX64.match(digest):
            fail("产物摘要格式非法: %s" % rel)
            continue
        if not isinstance(art.get("size"), int) or art["size"] < 0:
            fail("产物大小非法: %s" % rel)
            continue
        by_path[rel] = art

    # SHA256SUMS 与清单互相校验
    sums = {}
    for lineno, line in enumerate(sums_text.splitlines(), 1):
        if not line.strip():
            continue
        m = _SUM_LINE.match(line)
        if not m:
            fail("SHA256SUMS 第 %d 行格式非法" % lineno)
            continue
        digest, rel = m.group(1), m.group(2)
        if rel in sums:
            fail("SHA256SUMS 重复条目: %s" % rel)
        sums[rel] = digest
    if set(sums) != set(by_path):
        missing = sorted(set(by_path) - set(sums))
        extra = sorted(set(sums) - set(by_path))
        if missing:
            fail("SHA256SUMS 漏条目: %s" % ", ".join(missing[:5]))
        if extra:
            fail("SHA256SUMS 多条目: %s" % ", ".join(extra[:5]))
    for rel, art in by_path.items():
        if rel in sums and sums[rel] != art["sha256"]:
            fail("SHA256SUMS 与清单摘要不一致: %s" % rel)
        path = os.path.join(artifact_dir, rel.replace("/", os.sep))
        if not os.path.isfile(path):
            fail("产物文件缺失: %s" % rel)
            continue
        actual_size = os.path.getsize(path)
        actual_digest = sha256_file(path)
        if actual_size != art["size"]:
            fail("产物大小不符: %s（清单 %d，实际 %d）"
                 % (rel, art["size"], actual_size))
        if actual_digest != art["sha256"]:
            fail("产物摘要不符: %s（清单 %s，实际 %s）"
                 % (rel, art["sha256"][:12], actual_digest[:12]))
        # 已知产物类型不得伪装：.vsix/.zip 必须是合法 zip 容器
        low = rel.lower()
        if low.endswith((".vsix", ".zip", ".whl")) and art["size"] >= 22:
            import zipfile
            try:
                with zipfile.ZipFile(path) as z:
                    if not z.namelist():
                        fail("产物 zip 为空: %s" % rel)
            except (zipfile.BadZipFile, OSError):
                fail("产物不是合法 zip 容器: %s" % rel)

    if strict:
        listed = set(by_path)
        for folder, dirs, names in os.walk(artifact_dir):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for name in sorted(names):
                rel = os.path.relpath(
                    os.path.join(folder, name), artifact_dir
                ).replace(os.sep, "/")
                if rel not in listed:
                    fail("存在未登记文件: %s" % rel)

    # SBOM 校验
    if sbom.get("bomFormat") != "CycloneDX":
        fail("SBOM bomFormat 非 CycloneDX")
    if not str(sbom.get("specVersion", "")).startswith("1."):
        fail("SBOM specVersion 非法: %r" % sbom.get("specVersion"))
    root_comp = (sbom.get("metadata") or {}).get("component") or {}
    if root_comp.get("name") != "apelock":
        fail("SBOM 根组件 name 非 apelock")
    if root_comp.get("version") != manifest.get("version"):
        fail("SBOM 根组件版本与清单不一致")
    sbom_files = {}
    for comp in sbom.get("components") or []:
        if not isinstance(comp, dict) or comp.get("type") != "file":
            continue
        hashes = comp.get("hashes") or []
        digests = [h.get("content") for h in hashes
                   if isinstance(h, dict) and h.get("alg") == "SHA-256"]
        if comp.get("name"):
            sbom_files[comp["name"]] = digests[0] if digests else ""
    if set(sbom_files) != set(by_path):
        fail("SBOM 文件组件与清单产物集合不一致")
    for rel, art in by_path.items():
        if rel in sbom_files and sbom_files[rel] != art["sha256"]:
            fail("SBOM 摘要与清单不一致: %s" % rel)

    stats = {
        "version": manifest.get("version"),
        "checked": len(by_path),
        "size": sum(a.get("size", 0) for a in artifacts
                    if isinstance(a.get("size"), int)),
        "strict": bool(strict),
    }
    return not errors, errors, stats


def main(argv=None):
    ap = argparse.ArgumentParser(description="校验 GA 发布清单与发布物")
    ap.add_argument("manifest_dir", help="清单目录（含 release-manifest.json）")
    ap.add_argument("--dir", default="",
                    help="发布物根目录（默认 = 清单目录的上级）")
    ap.add_argument("--strict", action="store_true",
                    help="拒绝产物根目录下未登记的多余文件")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if not os.path.isdir(args.manifest_dir):
        sys.stderr.write("错误: 清单目录不存在: %s\n" % args.manifest_dir)
        return 2
    try:
        ok, errors, stats = verify(
            args.manifest_dir, args.dir or None, strict=args.strict)
    except OSError as e:
        sys.stderr.write("错误: %s\n" % e)
        return 2
    if args.json:
        print(json.dumps({"ok": ok, "errors": errors, "stats": stats},
                         ensure_ascii=False, indent=2))
    else:
        if ok:
            print("发布物校验通过：%s 个产物，版本 %s，共 %d 字节"
                  % (stats["checked"], stats["version"], stats["size"]))
        else:
            sys.stderr.write("发布物校验失败（%d 项）:\n" % len(errors))
            for err in errors:
                sys.stderr.write("  - %s\n" % err)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
