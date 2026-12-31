# -*- coding: utf-8 -*-
"""生成 APE-ASSET Protocol v1 跨实现一致性向量（S7.2）。

输出 tests/fixtures/asset_protocol/：
  cfg.json / model.bin / sub/notes.txt   同一组明文
  v1.ape / v2.ape / v3.ape / k230.ape    四种物理容器（同一明文）
  index.json                             键材料/格式/能力位/明文指纹

固定 PRNG 注入 apelock.assets.secrets，重复运行逐字节一致。Python / Rust /
K230（apelock_mcu）三端读取同一组夹具做一致性差分。
"""
import hashlib
import json
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from apelock import assets as A                      # noqa: E402
from apelock.asset_protocol import PROTOCOL_VERSION  # noqa: E402
from apelock.mcu import fp_from_uid, pack_mcu_assets  # noqa: E402

BIND_FP = "FP-APE-ASSET-V1"
OUTER_KEY = bytes(range(1, 33))
CODE_SEED = bytes(range(33, 65))
MCU_UID = "a1b2c3d4e5f60718a1b2c3d4"
OUT = os.path.join(ROOT, "tests", "fixtures", "asset_protocol")


class _FakeSecrets(object):
    def __init__(self, seed):
        self._rng = random.Random(seed)

    def token_bytes(self, n):
        return bytes(self._rng.randrange(256) for _ in range(n))

    def token_hex(self, n):
        return self.token_bytes(n).hex()


def _files():
    return {
        "cfg.json": b'{"asset":"protocol","version":1}\n',
        "model.bin": (b"APELOCK-ASSET-BLOCK-" * 64
                      + bytes((i * 37 + 11) % 256 for i in range(2048))
                      + b"tail"),
        "sub/notes.txt": b"nested resource fixture for protocol v1\n",
    }


def main():
    if not os.path.isdir(OUT):
        os.makedirs(OUT)
    src = os.path.join(OUT, "_src")
    files = _files()
    for rel, data in files.items():
        p = os.path.join(src, rel.replace("/", os.sep))
        d = os.path.dirname(p)
        if d and not os.path.isdir(d):
            os.makedirs(d)
        with open(p, "wb") as f:
            f.write(data)

    old_secrets = A.secrets
    try:
        # 每个容器重置 PRNG：夹具内容稳定、与生成顺序无关
        A.secrets = _FakeSecrets(20261219)
        A.pack_bundle(src, os.path.join(OUT, "v1.ape"),
                      bind_fp=BIND_FP, outer_key=OUTER_KEY,
                      code_seed=CODE_SEED, force_v1=True)
        A.secrets = _FakeSecrets(20261220)
        A.pack_bundle(src, os.path.join(OUT, "v2.ape"),
                      outer_key=OUTER_KEY, chunk_size=1024,
                      chunk_compress=True, allow_unbound=True)
        A.secrets = _FakeSecrets(20261221)
        A.pack_bundle(src, os.path.join(OUT, "v3.ape"),
                      bind_fp=BIND_FP, outer_key=OUTER_KEY,
                      code_seed=CODE_SEED, chunk_size=1024,
                      compress=True)
        A.secrets = _FakeSecrets(20261222)
        pack_mcu_assets(src, os.path.join(OUT, "k230.ape"),
                        uid=MCU_UID, asset_key=OUTER_KEY)
    finally:
        A.secrets = old_secrets

    # 清掉临时源目录（夹具中只保留容器与明文文件）
    import shutil
    shutil.rmtree(src)

    caps_py_v1 = sorted(["read", "stream", "verify", "memory_only",
                         "temp_file"])
    caps_py_v2 = sorted(["read", "stream", "random_access", "compress",
                         "chunked", "verify", "memory_only", "temp_file"])
    caps_py_v3 = sorted(["read", "stream", "random_access", "compress",
                         "chunked", "encrypted_manifest", "verify",
                         "memory_only", "temp_file"])
    caps_rust_v1 = sorted(["read", "verify"])
    caps_rust_v2 = sorted(["chunked", "compress", "read", "verify"])
    caps_rust_v3 = sorted(["chunked", "compress", "encrypted_manifest",
                           "read", "verify"])
    mcu_fp = fp_from_uid(MCU_UID)
    index = {
        "protocol_version": PROTOCOL_VERSION,
        "files": {
            rel: {"size": len(data),
                  "sha256": hashlib.sha256(data).hexdigest()}
            for rel, data in sorted(files.items())
        },
        "keys": {
            "bind_fp": BIND_FP,
            "outer_key": OUTER_KEY.hex(),
            "code_seed": CODE_SEED.hex(),
            "mcu_uid": MCU_UID,
            "mcu_fp": mcu_fp,
        },
        "containers": {
            "v1.ape": {
                "format": 1, "target": "desktop",
                "caps_python": caps_py_v1,
                "caps_rust": caps_rust_v1,
                "keys": ["bind_fp", "outer_key", "code_seed"],
            },
            "v2.ape": {
                "format": 2, "target": "python",
                "caps_python": caps_py_v2,
                "caps_rust": caps_rust_v2,
                "keys": ["outer_key"],
            },
            "v3.ape": {
                "format": 3, "target": "desktop",
                "caps_python": caps_py_v3,
                "caps_rust": caps_rust_v3,
                "keys": ["bind_fp", "outer_key", "code_seed"],
            },
            "k230.ape": {
                "format": 1, "target": "k230",
                "profile_mcu": "mcu-v1",
                "caps_mcu": sorted(["read", "verify", "path_unpack"]),
                "profile_python": "python",
                "caps_python": caps_py_v1,
                "caps_rust": caps_rust_v1,
                "keys": ["mcu_bind_fp", "outer_key"],
            },
        },
    }
    with open(os.path.join(OUT, "index.json"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(index, ensure_ascii=False, indent=2,
                           sort_keys=True))
        f.write("\n")
    print("✅ 生成 %s（v1/v2/v3/k230 四个容器）" % OUT)
    for name in ("cfg.json", "model.bin", os.path.join("sub", "notes.txt")):
        p = os.path.join(OUT, name.replace("/", os.sep))
        d = os.path.dirname(p)
        if d and not os.path.isdir(d):
            os.makedirs(d)
        with open(p, "wb") as f:
            f.write(files[name.replace(os.sep, "/")])


if __name__ == "__main__":
    main()
