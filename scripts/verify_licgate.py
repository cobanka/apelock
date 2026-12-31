# -*- coding: utf-8 -*-
"""licgate 生成物编译自验证（v1.11.24，项 1b）。

生成 Java/C# 许可证门禁源码 → javac（Java 8 兼容腿 + 当前 JDK 腿）/
csc（Roslyn）实际编译——此前 818 行生成代码从未被编译器验证过，
模板回归只能靠人眼。工具缺失时逐项 SKIP（CI 中标记为警告）。

用法: python scripts/verify_licgate.py [--json]
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from apelock.license import generate_keypair, load_public_key_raw  # noqa
from apelock.licgate import render                                 # noqa


def _run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, **kw)


def _decode(proc):
    raw = (proc.stdout or b"") + (proc.stderr or b"")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("mbcs" if os.name == "nt" else "utf-8",
                          errors="replace")


def verify_java(td, pub: bytes, results: list) -> None:
    java_src = render("java", pub, product="APP")["source"]
    src = os.path.join(td, "ApeLicGate.java")
    with open(src, "w", encoding="utf-8") as f:
        f.write(java_src)
    import shutil
    javac = shutil.which("javac")
    if not javac:
        results.append(("java-compile", "SKIP", "未找到 javac"))
        return
    # 腿 1：当前 JDK
    r = _run([javac, "-J-Duser.language=en", "-encoding", "UTF-8",
              "-d", td, src])
    out = _decode(r)
    ok = r.returncode == 0
    results.append(("java-compile(current)", "PASS" if ok else "FAIL",
                    out[-300:] if not ok else ""))
    if not ok:
        return
    # 腿 2：JRE 8 兼容（--release 8；JDK 9+ 才支持）
    r8 = _run([javac, "-J-Duser.language=en", "-encoding", "UTF-8",
               "--release", "8", "-d", td, src])
    out8 = _decode(r8)
    if r8.returncode != 0 and ("invalid flag" in out8
                               or "release" in out8.lower()
                               and "option" in out8.lower()):
        results.append(("java-compile(jre8)", "SKIP",
                        "当前 JDK 不支持 --release 8"))
    else:
        results.append(("java-compile(jre8)",
                        "PASS" if r8.returncode == 0 else "FAIL",
                        out8[-300:] if r8.returncode != 0 else ""))


def verify_csharp(td, pub: bytes, results: list) -> None:
    cs_src = render("csharp", pub, product="APP")["source"]
    src = os.path.join(td, "ApeLicGate.cs")
    with open(src, "w", encoding="utf-8") as f:
        f.write(cs_src)
    import glob
    cscs = glob.glob(os.path.join(
        "C:/Program Files/dotnet/sdk/*", "Roslyn", "bincore", "csc.dll"))
    if not cscs:
        results.append(("csharp-compile", "SKIP", "未找到 dotnet SDK"))
        return
    # Roslyn 裸 csc 缺运行时引用——用 dotnet build 临时项目（net8.0）
    proj = os.path.join(td, "licgate_test")
    os.makedirs(proj, exist_ok=True)
    shutil_cs = os.path.join(proj, "ApeLicGate.cs")
    with open(shutil_cs, "w", encoding="utf-8") as f:
        f.write(cs_src)
    with open(os.path.join(proj, "test.csproj"), "w") as f:
        f.write('<Project Sdk="Microsoft.NET.Sdk">\n'
                '  <PropertyGroup>\n'
                '    <OutputType>Exe</OutputType>\n'
                '    <TargetFramework>net8.0</TargetFramework>\n'
                '    <Nullable>disable</Nullable>\n'
                '    <AssemblyName>licgatetest</AssemblyName>\n'
                '  </PropertyGroup>\n</Project>\n')
    r = _run(["dotnet", "build", "-v", "q", "--nologo"], cwd=proj)
    out = _decode(r)
    results.append(("csharp-compile(net8)", "PASS" if r.returncode == 0
                    else "FAIL", out[-300:] if r.returncode != 0 else ""))


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    results = []
    with tempfile.TemporaryDirectory(prefix="apelock_licgate_") as td:
        _, pub, _ = generate_keypair(td)
        pub = load_public_key_raw(os.path.join(td, "public.pem"))
        verify_java(td, pub, results)
        verify_csharp(td, pub, results)
    ok = all(st in ("PASS", "SKIP") for _, st, _ in results)
    if a.json:
        import json
        print(json.dumps({
            "ok": ok,
            "results": [{"target": t, "status": s, "detail": d}
                        for t, s, d in results],
        }, ensure_ascii=False, indent=2))
    else:
        for t, st, d in results:
            mark = {"PASS": "✅", "SKIP": "⏭️ ", "FAIL": "❌"}.get(st, "?")
            print("%s %-24s %s %s" % (mark, t, st, d[:120]))
        print("RESULT:", "OK" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
