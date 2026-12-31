#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""P8（M8）：生成 GA 发布清单 / SBOM / SHA256SUMS。

用法::

    python scripts/release_manifest.py --dir release --out release/ga
    python scripts/release_manifest.py --dir dist --json

产物（确定性、LF 换行；同一输入重复运行字节一致）：
  * `release-manifest.json`  版本/协议常量/产物清单（sha256+size）/已知限制
  * `sbom.cdx.json`          CycloneDX 1.4 JSON（根组件 + 内置 Nuitka/ApeBox
                             组件 + 每个产物的 SHA-256 组件）
  * `SHA256SUMS`             `<sha256>  <相对路径>`（相对 `--dir`，排序）

只扫描 `--dir` 下的文件（跳过 `--out` 子树与隐藏目录），不联网、不调用
外部工具链；版本号从 `apelock.packer.VERSION` 读取，不硬编码。
退出码：0 成功 / 1 输入错误。
"""
import argparse
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

MANIFEST_SCHEMA = 1
SBOM_SPEC_VERSION = "1.4"
# 与 pyproject.toml [project].license / LICENSE / apebox/Cargo.toml 同源；
# 双轨授权：非商业免费、商业用途付费（2026-12-31 起，历史版本仍 MIT）。
LICENSE_NAME = "ApeLock Dual License (Non-Commercial Free / Commercial Paid)"
KNOWN_LIMITATIONS = (
    "远程 MCP（Streamable HTTP/多租户）未纳入 2.0.0 GA，需独立安全评审；"
    "当前仅本地/中心代理兼容模式。",
    "现有 Web 打包分发中心（多租户 SaaS）不与本地桌面 Packaging Center "
    "合并，二者共存。",
    "PyCharm 完整 UI 插件编译需要 PyCharm 2023.1 平台 jars（JDK 17）；"
    "无平台工具链时构建记 skipped-env，不计入通过。",
    "VS Code 插件运行需要 VS Code >= 1.85（扩展宿主 Node 运行时）；"
    "本仓库不内嵌 VS Code。",
    "Python 3.6/3.7 仅源码级兼容声明与局部嵌入版验证，CI 矩阵从 3.8 起；"
    "free-threading 3.13t/3.14t 为实验腿。",
    "PyCharm 插件以 Java 编写（非 Kotlin）；插件仅客户端，不内嵌引擎、"
    "不访问 SQLite。",
)
DOC_LINKS = {
    "release_notes": "docs/RELEASE_NOTES_V2.0.md",
    "ga_acceptance": "docs/GA_ACCEPTANCE.md",
    "operations": "docs/OPERATIONS.md",
    "ide_plugins": "docs/IDE_PLUGINS.md",
    "compatibility": "docs/COMPATIBILITY.md",
    "release_runbook": "docs/RELEASE_RUNBOOK.md",
    "capabilities": "docs/CAPABILITIES.md",
}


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


def _kind(rel):
    low = rel.lower()
    if low.endswith(".whl"):
        return "wheel"
    if low.endswith(".tar.gz"):
        return "sdist"
    if low.endswith(".vsix"):
        return "vscode-plugin"
    if low.endswith(".zip"):
        return "pycharm-plugin"
    if low.endswith(".jar"):
        return "java-archive"
    if low.endswith(".sig"):
        return "signature"
    return "file"


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _collect(base, exclude=None):
    """扫描 base 下文件（相对路径 posix、排序）；跳过隐藏目录/exclude 子树。"""
    base = os.path.abspath(base)
    out_root = os.path.abspath(exclude) if exclude else None
    files = []
    for folder, dirs, names in os.walk(base):
        dirs[:] = sorted(
            d for d in dirs
            if not d.startswith(".") and d != "__pycache__"
            and not (out_root and os.path.abspath(
                os.path.join(folder, d)) == out_root))
        for name in sorted(names):
            if name.startswith("."):
                continue
            path = os.path.join(folder, name)
            rel = os.path.relpath(path, base).replace(os.sep, "/")
            files.append((rel, path))
    files.sort(key=lambda item: item[0])
    return files


def build_manifest(base, out_dir=None):
    base = os.path.abspath(base)
    version = _version()
    proto = _protocol()
    artifacts = []
    for rel, path in _collect(base, exclude=out_dir):
        artifacts.append({
            "path": rel,
            "kind": _kind(rel),
            "size": os.path.getsize(path),
            "sha256": _sha256(path),
        })
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "product": "apelock",
        "version": version,
        "channel": "ga",
        "license": LICENSE_NAME,
        "protocol": proto,
        "artifacts": artifacts,
        "artifact_count": len(artifacts),
        "sbom": "sbom.cdx.json",
        "checksums": "SHA256SUMS",
        "docs": dict(DOC_LINKS),
        "known_limitations": list(KNOWN_LIMITATIONS),
        "generated_by": "scripts/release_manifest.py",
    }
    root_ref = "pkg:pypi/apelock@%s" % version
    components = [
        {
            "type": "application",
            "bom-ref": root_ref,
            "name": "apelock",
            "version": version,
            "licenses": [{"license": {"name": LICENSE_NAME}}],
            "purl": root_ref,
        },
        {
            "type": "library",
            "bom-ref": "component:nuitka-4.4.1",
            "name": "nuitka",
            "version": "4.4.1",
            "description": "内置 Nuitka 源码（随 wheel 分发，独立许可证）",
            "licenses": [{"license": {"name": "AGPL-3.0"}}],
            "properties": [
                {"name": "apelock:bundled", "value": "true"},
                {"name": "apelock:path",
                 "value": "apelock/_vendor/nuitka-4.4.1"},
            ],
        },
        {
            "type": "application",
            "bom-ref": "component:apebox",
            "name": "apebox",
            "version": version,
            "description": "ApeBox 运行时加固伴随组件（Rust；独立 wheel 分发）",
            "licenses": [{"license": {"name": LICENSE_NAME}}],
        },
    ]
    for art in artifacts:
        components.append({
            "type": "file",
            "bom-ref": "artifact:" + art["path"],
            "name": art["path"],
            "version": version,
            "hashes": [{"alg": "SHA-256", "content": art["sha256"]}],
            "properties": [
                {"name": "apelock:kind", "value": art["kind"]},
                {"name": "apelock:size", "value": str(art["size"])},
            ],
        })
    depends = "dependencies"
    sbom = {
        "bomFormat": "CycloneDX",
        "specVersion": SBOM_SPEC_VERSION,
        "version": 1,
        "metadata": {
            "tools": [{
                "vendor": "apelock",
                "name": "release_manifest",
                "version": version,
            }],
            "component": components[0],
        },
        "components": components[1:],
        depends: [{"ref": root_ref,
                   "dependsOn": ["component:nuitka-4.4.1",
                                 "component:apebox"]}],
    }
    return manifest, sbom


def _dumps(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2,
                      sort_keys=True) + "\n"


def render_files(base, out_dir=None):
    manifest, sbom = build_manifest(base, out_dir=out_dir)
    sums = "".join("%s  %s\n" % (a["sha256"], a["path"])
                   for a in manifest["artifacts"])
    return {
        "release-manifest.json": _dumps(manifest),
        "sbom.cdx.json": _dumps(sbom),
        "SHA256SUMS": sums,
    }


def write_bundle(base, out_dir):
    base = os.path.abspath(base)
    out_dir = os.path.abspath(out_dir)
    if not os.path.isdir(base):
        raise ValueError("产物目录不存在: %s" % base)
    files = render_files(base, out_dir=out_dir)
    os.makedirs(out_dir, exist_ok=True)
    written = []
    for name in ("release-manifest.json", "sbom.cdx.json", "SHA256SUMS"):
        path = os.path.join(out_dir, name)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(files[name])
        written.append(path)
    return written, json.loads(files["release-manifest.json"])


def main(argv=None):
    ap = argparse.ArgumentParser(description="生成 GA 发布清单/SBOM/校验值")
    ap.add_argument("--dir", required=True,
                    help="发布产物根目录（扫描其中全部文件）")
    ap.add_argument("--out", default="",
                    help="输出目录（默认 <dir>/ga-release）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    base = os.path.abspath(args.dir)
    out = os.path.abspath(args.out) if args.out else os.path.join(
        base, "ga-release")
    try:
        written, manifest = write_bundle(base, out)
    except (OSError, ValueError) as e:
        sys.stderr.write("错误: %s\n" % e)
        return 1
    if args.json:
        print(json.dumps({
            "ok": True, "out": out,
            "version": manifest["version"],
            "artifacts": manifest["artifact_count"],
            "files": written,
        }, ensure_ascii=False, indent=2))
    else:
        print("已生成 GA 发布清单（版本 %s，产物 %d 个）→ %s"
              % (manifest["version"], manifest["artifact_count"], out))
        for path in written:
            print("  - %s" % path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
