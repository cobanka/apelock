# -*- coding: utf-8 -*-
"""apelock build（v1.11.21，P2：对标 PyArmor 9.1 的 env/build 分阶段）。

读 apelock.yaml → 组装 lock 参数执行（不含签发/交付——那是 deliver）。
与 deliver 的分工：build = 只出锁定产物（CI 中间步骤）；deliver =
genkeys+签发+组装+冒烟+清单（最终交付）。

    # apelock.yaml
    input: app.py
    level: L4
    product: OEC
    customer: 客户A          # v1.11.21 按客户派生密钥
    expiry: "2030-12-31"

    apelock build            # 等价 apelock lock app.py --level L4 ...
"""

import os


def cmd_build(args) -> int:
    from .project_config import load_config
    from .cli import main as cli_main

    cfg = load_config(args.config or "")
    src = args.input or cfg.get("input") or ""
    if not src or not os.path.isfile(src):
        print("错误: 未指定入口（参数或 apelock.yaml 的 input: %s）" % src)
        return 2
    out = args.output or (cfg.get("deliver") or {}).get("out") or "dist/"
    argv = ["lock", src, "-o", out]
    for key, flag in (("level", "--level"), ("product", "--product"),
                      ("expiry", "--expiry"), ("customer", "--customer"),
                      ("msg_lang", "--msg-lang")):
        if cfg.get(key):
            argv += [flag, str(cfg[key])]
    if (cfg.get("deliver") or {}).get("smoke"):
        argv += ["--smoke", str(cfg["deliver"]["smoke"])]
    if getattr(args, "no_verify", False):
        argv.append("--no-verify")
    if getattr(args, "seed", None) is not None:
        argv += ["--seed", str(args.seed)]
    if getattr(args, "quiet", False):
        argv.append("--quiet")
    print("🔒 build =", " ".join(argv))
    return cli_main(argv)
