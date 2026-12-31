# -*- coding: utf-8 -*-
"""v2 核心命令 → 旧 handler 的路由与新能力（重构 S3.3）。

三类内容：
1. ``add_license_routers`` —— license 组补 keygen/issue/ops/server/gate
   五个薄封装（REFACTOR_PLAN 附录 A：genkeys→license keygen、sign→license
   issue、ops→license ops、licserver→license server、licgate→license gate）；
2. ``add_doctor_routers`` —— doctor 组补 env/platforms/fingerprint/kms/
   smoke/trace 子命令；bare `doctor` 的原有 flags 不受影响（子解析器缺省
   不覆盖 func）；
3. ``asset unpack / asset keygen / runtime check`` —— 旧 `assets` 命令
   没有 unpack/keygen 动作、`rust-rt` 是 flag 式接口，属真正的新 v2 能力，
   在此实现（其余 asset/runtime 子命令是 REMAINDER 透传，见 parser_v2）。
"""
import argparse
import os

from apelock.compat import subparsers

from apelock.cli_pkg.compat import route_legacy


def _rem_parser(ps, name, hlp, func):
    """REMAINDER 透传子命令：参数形状与旧命令完全一致，帮助指向旧名。"""
    px = ps.add_parser(name, help=hlp)
    px.add_argument("rem", nargs=argparse.REMAINDER, metavar="ARGS",
                    help="原样透传给旧命令 `%s` 的参数" % name)
    px.set_defaults(func=func)
    return px


def add_license_routers(sub):
    """向 license 子命令组追加 keygen/issue/ops/server/gate（S3.3）。"""
    _rem_parser(sub, "keygen", "生成 Ed25519 密钥对（旧 genkeys）",
                route_legacy(["genkeys"], route=["license", "keygen"]))
    _rem_parser(sub, "issue", "签发 .lic 许可证（旧 sign）",
                route_legacy(["sign"], route=["license", "issue"]))
    _rem_parser(sub, "ops", "运营操作 issue/list/revoke/...（旧 ops）",
                route_legacy(["ops"], route=["license", "ops"]))
    _rem_parser(sub, "server", "启动 License Server（旧 licserver）",
                route_legacy(["licserver"], route=["license", "server"]))
    _rem_parser(sub, "gate", "生成 Java/C# 门禁源码（旧 licgate）",
                route_legacy(["licgate"], route=["license", "gate"]))


def add_doctor_routers(p_doctor):
    """向 doctor 追加子命令（bare doctor 自检不受影响）。"""
    sub = subparsers(p_doctor, dest="doctor_cmd", required=False)
    _rem_parser(sub, "env", "构建环境摘要（旧 env）",
                route_legacy(["env"], route=["doctor", "env"]))
    _rem_parser(sub, "platforms", "平台标准名列表（旧 list-platforms）",
                route_legacy(["list-platforms"],
                             route=["doctor", "platforms"]))
    _rem_parser(sub, "fingerprint", "本机机器指纹（旧 fingerprint）",
                route_legacy(["fingerprint"],
                             route=["doctor", "fingerprint"]))
    _rem_parser(sub, "kms", "KMS 后端连通性检查（旧 kms）",
                route_legacy(["kms"], route=["doctor", "kms"]))
    _rem_parser(sub, "smoke", "产物冒烟（旧 smoke）",
                route_legacy(["smoke"], route=["doctor", "smoke"]))
    _rem_parser(sub, "trace", "trace 日志 → HTML 报告（旧 trace-html）",
                route_legacy(["trace-html"], route=["doctor", "trace"]))
    # P0 WP-0.2：doctor capabilities（静态能力清单；输出层在新模块）。
    from apelock.cli_pkg._capabilities_cmd import add_capabilities_router
    add_capabilities_router(sub)


def cmd_asset_unpack(args) -> int:
    """asset unpack：解包 APE-Asset 容器（旧 assets 无此动作，v2 新能力）。

    密钥不给时按「未绑定容器」尝试；绑定容器（机器指纹/外部密钥/种子）
    给错或缺失会得到明确错误（fail-closed，不解出任何文件）。
    """
    from apelock.assets import AssetBundle
    src = args.input
    if not os.path.isfile(src):
        print("错误: 容器不存在: %s" % src)
        return 2
    out_dir = args.output or os.path.splitext(src)[0]
    bind = getattr(args, "bind", "") or ""
    key_hex = getattr(args, "key", "") or ""
    seed_hex = getattr(args, "seed", "") or ""
    try:
        outer = bytes.fromhex(key_hex) if key_hex else b""
        seed = bytes.fromhex(seed_hex) if seed_hex else b""
        bundle = AssetBundle(src, bind_fp=bind, outer_key=outer,
                             code_seed=seed)
    except ValueError as e:
        print("错误: %s" % e)
        print("提示: 绑定容器需要与打包时一致的 --bind 指纹 / --key "
              "外部密钥 / --seed 代码种子。")
        return 1
    names = bundle.names()
    os.makedirs(out_dir, exist_ok=True)
    root = os.path.abspath(out_dir)
    for name in names:
        rel = name.replace("\\", "/").lstrip("/")
        dest = os.path.abspath(os.path.join(root, rel))
        if not dest.startswith(root + os.sep) and dest != root:
            print("错误: 容器内路径越界: %s" % name)
            return 1
        data = bundle.read(name)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(data)
    print("📦 %s → %s（%d 文件）" % (src, out_dir, len(names)))
    return 0


def cmd_asset_keygen(args) -> int:
    """asset keygen：生成 32 字节资源外部密钥（hex，每容器一把）。"""
    import secrets
    key = secrets.token_hex(32)
    out = getattr(args, "out", "") or ""
    if out:
        d = os.path.dirname(os.path.abspath(out))
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(key + "\n")
        except OSError as e:
            print("错误: 写入失败: %s" % e)
            return 1
        print("🔑 资源密钥已写入 %s（0600；打包用 --outer-key @%s）"
              % (out, out))
    else:
        print(key)
    return 0


def cmd_runtime_check(args) -> int:
    """runtime check：Rust 运行时自检/fail-closed 校验（旧 rust-rt）。

    `runtime check DIR` ≙ `rust-rt --verify DIR`；`--selftest` 等参数
    原样透传。首位不以 ``-`` 开头的 token 视为目录。
    """
    from apelock.cli_pkg.compat import _passthrough_tokens, dispatch_legacy
    rem = _passthrough_tokens(args, ("runtime", "check"))
    argv = ["rust-rt"]
    if rem and not rem[0].startswith("-"):
        argv += ["--verify", rem.pop(0)]
    argv += rem
    return dispatch_legacy(argv)


cmd_runtime_check.accepts_extras = True   # --selftest 等（REMAINDER 首位漏出）
