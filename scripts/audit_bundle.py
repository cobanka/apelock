#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""审计委托包（Audit Bundle）生成与校验。

    python scripts/audit_bundle.py --out audit_bundle
    python scripts/audit_bundle.py --verify audit_bundle

产出（全部由脚本现场生成，审计方不必相信文档里的数字）：

    README.md              包内说明 + 本次生成的 commit/环境 + 边界声明
    sbom.json              Python 声明依赖 + Cargo.lock 全量包 + vendor 清单
    source_manifest.json   受审源码逐文件 sha256（含 commit 与排除规则）
    test_evidence.json     可选：现场跑测试的返回码与摘要（--run-tests）
    docs/                  SECURITY / 威胁模型 / 自评估 / 审计委托书 快照
    manifest.sha256        以上所有文件的哈希清单（--verify 据此查篡改）

**这不是审计报告。** 它只把「审计方需要的东西」一次性、可复核地准备好；
是否做过第三方审计，唯一证据是审计机构出具的签字报告。
"""

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXCLUDE_DIRS = {
    ".git", ".hg", ".svn", "__pycache__", ".pytest_cache", ".mypy_cache",
    ".ruff_cache", "node_modules", ".venv", "venv", "target", "build",
    "dist", "audit_bundle", ".workbuddy-ai", ".idea", ".vscode",
}
EXCLUDE_EXT = {".pyc", ".pyo", ".pdb", ".obj", ".o", ".a", ".so", ".dylib",
               ".dll", ".exe", ".whl", ".egg-info"}
DOC_SNAPSHOT = [
    "SECURITY.md",
    "docs/SECURITY_THREAT_MODEL.md",
    "docs/SECURITY_SELF_ASSESSMENT.md",
    "docs/AUDIT_BRIEF.md",
    "docs/CLAIMS.md",
]


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _git(*args):
    try:
        proc = subprocess.run(["git"] + list(args), cwd=ROOT,
                              stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    if proc.returncode != 0:
        return ""
    return proc.stdout.decode("utf-8", "replace").strip()


def _iter_files(base, skip_abs=()):
    for root, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDE_DIRS)
        if any(os.path.abspath(root).startswith(s) for s in skip_abs):
            dirs[:] = []
            continue
        for fn in sorted(files):
            path = os.path.join(root, fn)
            if os.path.splitext(fn)[1].lower() in EXCLUDE_EXT:
                continue
            if fn.endswith(".egg-info"):
                continue
            yield path


def build_source_manifest(out_dir):
    files = {}
    for path in _iter_files(ROOT, skip_abs=(os.path.abspath(out_dir),)):
        rel = os.path.relpath(path, ROOT).replace("\\", "/")
        try:
            files[rel] = _sha256(path)
        except OSError:
            continue
    return {
        "root": ".",
        "commit": _git("rev-parse", "HEAD"),
        "dirty": bool(_git("status", "--porcelain")),
        "file_count": len(files),
        "exclude_dirs": sorted(EXCLUDE_DIRS),
        "files": files,
    }


def _pyproject():
    path = os.path.join(ROOT, "pyproject.toml")
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return {}
    try:
        import tomllib
        return tomllib.loads(data.decode("utf-8"))
    except ImportError:                                 # Python < 3.11
        try:
            if ROOT not in sys.path:
                sys.path.insert(0, ROOT)
            from apelock import toml_subset
            return toml_subset.loads(data.decode("utf-8"), filename=path)
        except Exception:                               # noqa: BLE001
            return {}
    except Exception:                                   # noqa: BLE001
        return {}


def build_sbom():
    meta = _pyproject().get("project", {})
    rust = []
    lock = os.path.join(ROOT, "apebox", "Cargo.lock")
    lock_missing = not os.path.isfile(lock)
    if not lock_missing:
        name = ver = ""
        with open(lock, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line == "[[package]]":
                    if name:
                        rust.append({"name": name, "version": ver})
                    name = ver = ""
                elif line.startswith("name = "):
                    name = line.split("=", 1)[1].strip().strip('"')
                elif line.startswith("version = "):
                    ver = line.split("=", 1)[1].strip().strip('"')
        if name:
            rust.append({"name": name, "version": ver})
    vendored = []
    for path in _iter_files(ROOT):
        rel = os.path.relpath(path, ROOT).replace("\\", "/")
        if "_vendor/" in rel or rel.endswith("THIRD_PARTY_NOTICES.md"):
            vendored.append({"path": rel, "sha256": _sha256(path)})
    return {
        "python": {
            "name": meta.get("name", "apelock"),
            "version": meta.get("version", ""),
            "requires_python": meta.get("requires-python", ""),
            "dependencies": meta.get("dependencies", []),
            "note": "声明依赖；解析后的版本由审计方在目标环境 pip freeze 复核",
        },
        "rust": {"package_count": len(rust), "packages": rust,
                 "note": ("Cargo.lock 未生成（仓库忽略该文件）；"
                          "先 cargo generate-lockfile 再重跑本脚本"
                          if lock_missing else
                          "来自 apebox/Cargo.lock（含间接依赖）")},
        "vendored": {"count": len(vendored), "files": vendored},
    }


def build_test_evidence():
    cmd = [sys.executable, "scripts/test_fast.py", "--smoke"]
    started = time.time()
    try:
        proc = subprocess.run(cmd, cwd=ROOT, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=1800)
        out = proc.stdout.decode("utf-8", "replace")
        rc = proc.returncode
    except (OSError, subprocess.SubprocessError) as exc:
        return {"command": " ".join(cmd), "returncode": -1,
                "error": str(exc), "duration_s": 0}
    tail = [ln for ln in out.strip().splitlines() if ln.strip()][-12:]
    return {
        "command": " ".join(cmd),
        "returncode": rc,
        "duration_s": round(time.time() - started, 1),
        "tail": tail,
        "note": "本机快跑子集；全量见 README 的复现命令",
    }


def _write(out_dir, rel, text):
    path = os.path.join(out_dir, rel)
    parent = os.path.dirname(path)
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return path


def _readme(manifest, sbom):
    return """# ApeLock / ApeBox 审计委托包

> **这不是第三方审计报告，也不构成任何认证。** 包内所有文件由
> `scripts/audit_bundle.py` 现场生成，可用 `--verify` 复核完整性。
> 是否完成第三方审计，唯一证据是审计机构签字出具的报告。

## 1. 本次快照

| 项 | 值 |
|---|---|
| commit | `{commit}` |
| 工作树有未提交改动 | {dirty} |
| 受审文件数 | {files} |
| 生成时间 | {when} |
| 生成环境 | Python {py} / {osname} {machine} |
| Python 包版本 | {ver} |
| Rust 依赖包数 | {rust} |

## 2. 包内文件

| 文件 | 用途 |
|---|---|
| `sbom.json` | 依赖清单（Python 声明依赖 / Cargo.lock / vendor 文件哈希） |
| `source_manifest.json` | 受审源码逐文件 sha256 + 排除规则 |
| `test_evidence.json` | 现场测试返回码与摘要（若生成时带 `--run-tests`） |
| `docs/` | 安全政策 / 威胁模型 / 自评估 / 委托书 / 声明登记表快照 |
| `manifest.sha256` | 上述文件的哈希清单 |

## 3. 审计方复核步骤

```bash
python scripts/audit_bundle.py --verify audit_bundle   # 1. 完整性
python -m unittest discover -s tests -q                # 2. 全量回归
cd apebox && cargo test --release                      # 3. Rust 向量与单测
python apebox/tools/parity_test.py                     # 4. 跨语言差分
```

## 4. 边界（必须与报告一起引用）

- 无第三方审计 / 无 SOC 2 / ISO 27001 / CC 认证；
- 用户态保护：不承诺对抗内核级调试器、root/管理员、内存转储；
- 自研密码学（Ed25519/SHA-2/HMAC/inflate）只有官方向量与互差分，
  未经外部密码学评审；
- 本包只证明「材料齐全且可复核」，不证明「系统安全」。

## 5. 委托入口

见 `docs/AUDIT_READINESS.md`（范围、交付物、选型标准、数据交接方式）。
""".format(
        commit=manifest["commit"] or "(no git)",
        dirty="是" if manifest["dirty"] else "否",
        files=manifest["file_count"],
        when=time.strftime("%Y-%m-%d %H:%M:%S"),
        py=platform.python_version(),
        osname=platform.system(),
        machine=platform.machine(),
        ver=sbom["python"]["version"],
        rust=sbom["rust"]["package_count"],
    )


def _write_manifest(out_dir):
    lines = []
    for path in _iter_files(out_dir):
        rel = os.path.relpath(path, out_dir).replace("\\", "/")
        if rel == "manifest.sha256":
            continue
        lines.append("%s  %s" % (_sha256(path), rel))
    _write(out_dir, "manifest.sha256", "\n".join(sorted(lines)) + "\n")
    return len(lines)


def generate(out_dir, run_tests=False):
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)
    manifest = build_source_manifest(out_dir)
    sbom = build_sbom()
    _write(out_dir, "source_manifest.json",
           json.dumps(manifest, ensure_ascii=False, indent=2,
                      sort_keys=True))
    _write(out_dir, "sbom.json",
           json.dumps(sbom, ensure_ascii=False, indent=2, sort_keys=True))
    if run_tests:
        _write(out_dir, "test_evidence.json",
               json.dumps(build_test_evidence(), ensure_ascii=False,
                          indent=2, sort_keys=True))
    for rel in DOC_SNAPSHOT:
        src = os.path.join(ROOT, rel)
        if os.path.isfile(src):
            with open(src, "r", encoding="utf-8", errors="replace") as f:
                _write(out_dir, os.path.join("docs", os.path.basename(rel)),
                       f.read())
    _write(out_dir, "README.md", _readme(manifest, sbom))
    count = _write_manifest(out_dir)
    return {"out": out_dir, "files": count,
            "source_files": manifest["file_count"],
            "commit": manifest["commit"]}


def verify(out_dir):
    path = os.path.join(out_dir, "manifest.sha256")
    if not os.path.isfile(path):
        return {"ok": False, "reason": "缺少 manifest.sha256"}
    bad, missing, checked = [], [], 0
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            if not line.strip():
                continue
            digest, _, rel = line.partition("  ")
            full = os.path.join(out_dir, rel)
            checked += 1
            if not os.path.isfile(full):
                missing.append(rel)
                continue
            if _sha256(full) != digest:
                bad.append(rel)
    return {"ok": not bad and not missing, "checked": checked,
            "mismatched": bad, "missing": missing}


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="生成/校验第三方审计委托包（非审计报告）")
    ap.add_argument("--out", default="audit_bundle", metavar="DIR")
    ap.add_argument("--run-tests", dest="run_tests", action="store_true",
                    help="现场跑 tests.test_fast 并记录返回码")
    ap.add_argument("--verify", default="", metavar="DIR",
                    help="校验已有包（逐文件比对 manifest.sha256）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.verify:
        result = verify(args.verify)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2,
                             sort_keys=True))
        else:
            if result.get("reason"):
                print("❌ " + result["reason"])
            elif result["ok"]:
                print("✅ 完整性通过（%d 个文件）" % result["checked"])
            else:
                print("❌ 校验失败：%d 个不一致，%d 个缺失"
                      % (len(result["mismatched"]), len(result["missing"])))
                for rel in result["mismatched"][:20]:
                    print("   ≠ " + rel)
                for rel in result["missing"][:20]:
                    print("   ? " + rel)
        return 0 if result.get("ok") else 1

    info = generate(args.out, run_tests=args.run_tests)
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("✅ 审计委托包 → %s" % info["out"])
        print("   源码文件 %d 个，产物 %d 个，commit %s"
              % (info["source_files"], info["files"],
                 info["commit"][:12] or "(no git)"))
        print("   ⚠️ 这不是审计报告；第三方结论只能由审计机构出具。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
