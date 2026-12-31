# -*- coding: utf-8 -*-
"""uid 到手后一键构建 K230 真机验证包（多文件工程 + AI 模型资产）。

用法: python build_bundle.py <uid_hex>
输出: $APELOCK_K230_OUT（默认 scripts/k230/_out/，gitignore 不入库）
      + FILES.txt（交付文件清单，host_server 据此下发）
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
OUT = os.environ.get("APELOCK_K230_OUT", os.path.join(HERE, "_out"))
os.makedirs(OUT, exist_ok=True)
UID = sys.argv[1]
PRODUCT = "K230APP"

# 示例资产：1.5MB 伪随机"AI 模型"（确定性生成，真机校验用）
RES = os.path.join(OUT, "res")
os.makedirs(RES, exist_ok=True)
MODEL = os.path.join(RES, "model.kmodel")
if not os.path.isfile(MODEL) or os.path.getsize(MODEL) != 1572864:
    with open(MODEL, "wb") as f:
        for i in range(1572864 // 4096):
            f.write(bytes((i * 4096 + j * 13 + 7) % 256 for j in range(4096)))

# 示例多文件工程（含包结构 + 跨模块 import + 字符串）
PROJ = os.path.join(OUT, "proj")
os.makedirs(os.path.join(PROJ, "detect"), exist_ok=True)
open(os.path.join(PROJ, "main.py"), "w").write(
    "from detect import infer\n"
    "import vision\n"
    "print('proj-ok', infer.run(6), vision.tag)\n")
open(os.path.join(PROJ, "vision.py"), "w").write(
    "DEVICE = 'K230-CAM-01'\n"
    "def greet(n):\n"
    "    return 'hello ' + n + ' from ' + DEVICE\n"
    "print(greet('CanMV'))\n"
    "tag = 'cam-A'\n")
open(os.path.join(PROJ, "detect", "__init__.py"), "w").write("")
open(os.path.join(PROJ, "detect", "infer.py"), "w").write(
    "def run(n):\n"
    "    total = 0\n"
    "    for i in range(n):\n"
    "        total += i * i\n"
    "    return total\n")


def cli(*argv):
    r = subprocess.run([sys.executable, "-m", "apelock.cli_pkg._main_parser",
                        *argv], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=ROOT)
    print(r.stdout[-800:])
    if r.returncode != 0:
        print(r.stderr[-500:])
        sys.exit(1)


# 1) 密钥（幂等）
if not os.path.isfile(os.path.join(OUT, "keys", "private.pem")):
    cli("genkeys", "-d", os.path.join(OUT, "keys"))

# 2) 多文件工程锁定（授权信封绑定 uid）
cli("mcu", "lock", PROJ, "-o", OUT,
    "--uid", UID, "--license", os.path.join(OUT, "keys", "public.pem"),
    "--keys-dir", os.path.join(OUT, "keys"), "--product", PRODUCT,
    "--expiry", "2031-12-31", "--seed", "42")

# 3) 他人 uid 的 lic（负向用例）
cli("mcu", "issue", "--uid", "0" * 32,
    "--key", os.path.join(OUT, "keys", "private.pem"),
    "--product", PRODUCT, "--expiry", "2031-12-31",
    "--lic-dir", OUT, "--id", "WRONGUID",
    "--salt", os.path.join(ROOT, "apelock_runtime", "salt.bin"))

# 4) 资产绑定 uid（AI 模型）
cli("mcu", "assets", RES, "-o", os.path.join(OUT, "model.ape"),
    "--uid", UID)

# 5) 模型基准（设备端 T6 校验用）+ 交付清单
# lic 文件名统一为 app.lic（设备端编排器固定读该名）
_src_lic = os.path.join(OUT, "proj.lic")
if os.path.isfile(_src_lic):
    os.replace(_src_lic, os.path.join(OUT, "app.lic"))
import hashlib
_h = hashlib.sha256()
with open(MODEL, "rb") as f:
    while True:
        b = f.read(65536)
        if not b:
            break
        _h.update(b)
with open(os.path.join(OUT, "expected.json"), "w") as f:
    import json
    json.dump({"model_len": 1572864,
               "model_sha": _h.hexdigest()}, f)

FILES = ["apelock_mcu.py", "proj_enc.py", "app.lic", "app_wrong.lic",
         "model.ape", "apelock_test.py", "expected.json"]
with open(os.path.join(OUT, "FILES.txt"), "w") as f:
    f.write("\n".join(FILES))

print("\n=== 交付包就绪（输出目录 %s）===" % OUT)
for n in sorted(os.listdir(OUT)):
    p = os.path.join(OUT, n)
    if os.path.isfile(p):
        print("  %-20s %d B" % (n, os.path.getsize(p)))
