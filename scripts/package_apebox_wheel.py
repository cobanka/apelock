# -*- coding: utf-8 -*-
"""打包 apebox 二进制进 apelock 平台 wheel（v1.9.1 批次 B）。

用法（构建机上，apebox 已 cargo build --release）：
    python scripts/package_apebox_wheel.py --apebox apebox/target/release

产物：dist/apelock-<ver>-<platform-tag>.whl，多含 apebox/apebox(.exe)
与 apebox/README.md。安装后 `python -m apelock_apebox` 打印二进制路径，
或直接调用 `import apelock_apebox; apebox_apebox.run([...])`。

CI 对接：release.yml 在三平台各跑一次本脚本后上传合并（见 yml 注释）。
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apebox", default=os.path.join(
        ROOT, "apebox", "target", "release"),
        help="apebox release 目录（含 apebox(.exe)）")
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"))
    args = ap.parse_args()
    args.out = os.path.abspath(args.out)

    exe_name = "apebox.exe" if os.name == "nt" else "apebox"
    src = os.path.join(args.apebox, exe_name)
    if not os.path.isfile(src):
        print("未找到 %s —— 先 cd apebox && cargo build --release" % src)
        return 1

    with tempfile.TemporaryDirectory() as td:
        pkg = os.path.join(td, "apelock_apebox")
        os.makedirs(pkg)
        shutil.copy(src, os.path.join(pkg, exe_name))
        shutil.copy(os.path.join(ROOT, "apebox", "README.md"),
                    os.path.join(pkg, "APEBOX_README.md"))
        with open(os.path.join(pkg, "__init__.py"), "w",
                  encoding="utf-8") as f:
            f.write(
                "# -*- coding: utf-8 -*-\n"
                '"""apebox 二进制载体（scripts/package_apebox_wheel.py 打包）。"""\n'
                "import os\nimport subprocess\n\n"
                "_DIR = os.path.dirname(os.path.abspath(__file__))\n"
                "_EXE = os.path.join(_DIR, %r)\n\n\n"
                "def path():\n"
                "    return _EXE\n\n\n"
                "def run(argv):\n"
                "    if os.name != 'nt':\n"
                "        try:\n"
                "            os.chmod(_EXE, 0o755)\n"
                "        except OSError:\n"
                "            pass\n"
                "    return subprocess.run([_EXE] + list(argv)).returncode\n"
                % exe_name)
        with open(os.path.join(pkg, "__main__.py"), "w",
                  encoding="utf-8") as f:
            f.write(
                "# -*- coding: utf-8 -*-\n"
                "import sys\n\n"
                "from . import path, run\n\n"
                "if len(sys.argv) > 1:\n"
                "    sys.exit(run(sys.argv[1:]))\n"
                "print(path())\n")
        version = "1.0.0"
        pp = os.path.join(ROOT, "pyproject.toml")
        if os.path.isfile(pp):
            for line in open(pp, encoding="utf-8"):
                if line.strip().startswith("version"):
                    version = line.split("=", 1)[1].strip().strip('"')
                    break
        with open(os.path.join(td, "pyproject.toml"), "w",
                  encoding="utf-8") as f:
            f.write(
                "[build-system]\n"
                "requires = [\"setuptools>=61\"]\n"
                "build-backend = \"setuptools.build_meta\"\n\n"
                "[project]\n"
                "name = \"apelock-apebox\"\n"
                "version = \"%s\"\n"
                "description = \"ApeBox binary companion wheel for apelock\"\n"
                "requires-python = \">=3.8\"\n\n"
                "[tool.setuptools]\n"
                "packages = [\"apelock_apebox\"]\n\n"
                "[tool.setuptools.package-data]\n"
                "apelock_apebox = [\"apebox\", \"apebox.exe\", "
                "\"APEBOX_README.md\"]\n" % version)
        r = subprocess.run(
            [sys.executable, "-m", "pip", "wheel", ".", "--no-deps",
             "-w", args.out], cwd=td, capture_output=True, text=True)
        if r.returncode != 0:
            print(r.stderr[-800:])
            return 1
    print("已生成 →", args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
