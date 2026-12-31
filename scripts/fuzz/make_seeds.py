# -*- coding: utf-8 -*-
"""生成模糊测试种子语料（有效许可证/截断/非法 b64/随机）。

用法: python scripts/fuzz/make_seeds.py <输出目录>
"""
import base64
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

OUT = sys.argv[1] if len(sys.argv) > 1 else "corpus"
os.makedirs(OUT, exist_ok=True)
n = 0


def put(name, data):
    global n
    with open(os.path.join(OUT, name), "wb") as f:
        f.write(data)
    n += 1


# 1) 有效许可证 v3（含 wrap 与边界字段）
from apelock.license import (generate_keypair, lic_wrap_encode,
                             lic_wrap_secret, sign_license)
import tempfile
td = tempfile.mkdtemp()
_, pub, _ = generate_keypair(td)
priv = __import__("apelock.license", fromlist=["x"]).load_private_key(
    os.path.join(td, "private.pem"))
x = lic_wrap_secret(b"\x01" * 32)
lic_full = sign_license(priv, product="APP", expiry="2031-01-01",
                        machine_fp="a" * 32, license_id="FUZZ-1",
                        not_before="2026-01-01", features="pro,lab",
                        notes="fuzz", wrap=lic_wrap_encode(x, "a" * 32))
put("lic_full.txt", lic_full.encode())
lic_min = sign_license(priv, product="APP")
put("lic_min.txt", lic_min.encode())

# 2) 截断/破坏许可证（解析器路径深处）
b = lic_full.encode()
put("lic_trunc.bin", b[:len(b) // 2])
put("lic_nonul.bin", b[:60] + b"\xff" * 8)
put("lic_long_field.bin",
    b"product=" + b"A" * 4096 + b"\nexpiry=2031-01-01\n" +
    b"signature=" + b"AA" * 44 + b"\n")
put("lic_noeol.bin", lic_full.encode().rstrip(b"\n"))

# 3) b64 边界
put("b64_ok.bin", base64.b64encode(os.urandom(64)))
put("b64_bad_len.bin", b"AAAAA")
put("b64_bad_char.bin", b"!!!!!!!!")
put("b64_empty.bin", b"")
put("b64_big.bin", base64.b64encode(os.urandom(8192)))

# 4) 随机（选择器覆盖各分支）
for i in range(20):
    put("rand_%02d.bin" % i, bytes([i % 5]) + os.urandom(97))

print("seeds:", n, "→", OUT)
