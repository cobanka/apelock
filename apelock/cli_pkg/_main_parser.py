import os

from apelock.cli_pkg._common import *  # noqa: F401,F403
from apelock.cli_pkg._common import (  # noqa: F401
    _common_args, _opts_from_args, _read_bind_data, _read_asset_seed, _read_revoke, _read_outer_key,
    _print_warnings, _print_result, _dir_verify, _print_verify,
    _verify_and_report, _dir_worker, _TraceNote, _write_trace_file,
    _reject_rft_only, _python_only_flags, _reject_python_only,
    _default_output, _for_lang, _lang_exts, _load_plugins_cfg, _pack_format_args,
    replace_opts, _load_protect_cfg)
from apelock.cli_pkg._lock_pack import cmd_lock, cmd_pack  # noqa: F401
from apelock.cli_pkg._dir_cmd import cmd_dir
from apelock.cli_pkg._merge_lic import (cmd_merge, cmd_genkeys,
    cmd_sign, cmd_fingerprint)
from apelock.cli_pkg._sign_exe import cmd_sign_exe
from apelock.cli_pkg._native_pkg import (cmd_native, cmd_package,  # noqa: F401
    cmd_gui, cmd_rust_rt)
from apelock.cli_pkg._small_cmds import (cmd_smoke, cmd_doctor,  # noqa: F401
    cmd_deliver, cmd_quickstart, cmd_licgate, cmd_harden,
    cmd_build_runtime, cmd_webui, cmd_licserver, cmd_center,
    cmd_list_platforms)
from apelock.cli_pkg._assets_cmd import (cmd_assets, cmd_vm_coverage, cmd_init, cmd_config, cmd_deliver_check, cmd_watermark)
from apelock.cli_pkg._packplan_cmd import cmd_packplan
from apelock.cli_pkg._easy_pack_cmd import cmd_easy_pack
from apelock.cli_pkg._ds_cmd import build_ds_parser
from apelock.cli_pkg._manifest_cmd import build_manifest_parser
from apelock.cli_pkg._bc_cmd import cmd_bcprotect
from apelock.cli_pkg.legacy_parsers import register_legacy
from apelock.cli_pkg.parser_v2 import register_v2
from apelock.compat import subparsers
from apelock.tracehtml import cmd_trace_html

def build_parser():
    """构建完整 argparse 树（旧命令 + legacy 注册块 + v2 核心命令）。

    S1.3 的 CLI 手册生成器与 test_cli_surface 直接遍历本函数返回的
    parser；main() 只负责流编码、解析与派发。
    """
    ap = argparse.ArgumentParser(
        prog="apelock",
        description=f"ApeLock 猿锁 v{VERSION} — Python / Java / C# 源码混淆工具")
    ap.add_argument("--version", action="version", version=f"apelock {VERSION}")
    ap.add_argument("--profile", default="", metavar="FILE",
                    help="opt-in：记录 ApeLock 构建进程自身函数计数/耗时到 JSON；"
                         "不包含被保护代码 profile，也不上报云端")
    sub = subparsers(ap, dest="cmd", required=True)

    ppk = sub.add_parser(
        "packplan",
        help="零门槛打包规划：依赖扫描 + Nuitka 参数 + 构建脚本生成")
    ppk.add_argument("path", metavar="PROJECT",
                     help="项目入口 .py 或工程目录")
    ppk.add_argument("--entry", default="",
                     help="目录扫描时的入口文件")
    ppk.add_argument("--name", default="", help="产物名（默认取入口文件名）")
    ppk.add_argument("--icon", default="", help="图标路径（默认自动搜索）")
    ppk.add_argument("--sa", action="store_true",
                     help="standalone 目录模式（默认 onefile）")
    ppk.add_argument("--console", dest="console", action="store_const",
                     const=True, default=None,
                     help="强制保留控制台（默认按 GUI 自动判定）")
    ppk.add_argument("--gui", dest="console", action="store_const",
                     const=False, help="强制禁用控制台")
    ppk.add_argument("--json", action="store_true", help="输出 JSON 报告")
    ppk.add_argument("--outdir", default="",
                     help="Nuitka 输出目录（默认当前目录）")
    ppk.add_argument("--emit-bat", default="", metavar="FILE",
                     help="生成 Windows 构建脚本")
    ppk.add_argument("--emit-sh", default="", metavar="FILE",
                     help="生成 Linux/macOS 构建脚本")
    ppk.set_defaults(func=cmd_packplan)

    pep = sub.add_parser(
        "easy-pack",
        help="零门槛一键打包：扫描→参数→Nuitka 编译→冒烟（--dry-run 只出计划）")
    pep.add_argument("path", metavar="PROJECT",
                     help="项目入口 .py 或工程目录")
    pep.add_argument("--entry", default="", help="目录模式入口文件")
    pep.add_argument("--name", default="", help="产物名")
    pep.add_argument("--icon", default="", help="图标路径")
    pep.add_argument("--onefile", dest="form", action="store_const",
                     const="onefile", default=None,
                     help="onefile 单文件（默认）")
    pep.add_argument("--sa", dest="form", action="store_const",
                     const="sa", help="standalone 目录模式")
    pep.add_argument("--console", dest="console", action="store_const",
                     const=True, default=None, help="保留控制台")
    pep.add_argument("--gui", dest="console", action="store_const",
                     const=False, help="禁用控制台")
    pep.add_argument("--outdir", default="", help="输出目录（默认工程目录/dist）")
    pep.add_argument("--dry-run", action="store_true",
                     help="只扫描与生成参数，不编译")
    pep.add_argument("--json", action="store_true", help="输出 JSON 结果")
    pep.add_argument("--no-smoke", action="store_true", help="跳过产物冒烟")
    pep.add_argument("--smoke-seconds", type=float, default=8.0,
                     help="冒烟存活检查秒数（默认 8）")
    pep.add_argument("--timeout", type=int, default=3600,
                     help="编译超时秒数（默认 3600）")
    pep.add_argument("--allow-untested-nuitka", action="store_true",
                     default=False,
                     help="放行支持范围外/未实测的 Nuitka 版本"
                          "（默认 fail-closed；也可用 "
                          "APELOCK_NUITKA_ALLOW_UNTESTED=1）")
    pep.set_defaults(func=cmd_easy_pack)

    pcov = sub.add_parser("vm-coverage", help="报告各函数 VM 归属（C-VM/Py-VM/回退）")
    pcov.add_argument("input", metavar="FILE.py")
    pcov.add_argument("--json", action="store_true",
                      help="机器可读输出（含 counts/c_vm_ratio/functions），供 CI 卡覆盖率")
    pcov.add_argument("-o", "--output", default="",
                      help="配合 --json：写入文件而不是打印到 stdout")
    pcov.set_defaults(func=cmd_vm_coverage)

    pini = sub.add_parser("init", help="生成 apelock.toml 保护清单模板")
    pini.add_argument("-o", "--output", default="")
    pini.add_argument("--force", action="store_true")
    pini.set_defaults(func=cmd_init)

    pcfg = sub.add_parser("config", help="查看生效的保护清单（全局 + 项目）")
    pcfg.add_argument("--path", default="", help="显式指定项目 apelock.toml")
    pcfg.add_argument("--json", action="store_true", help="机器可读输出")
    pcfg.set_defaults(func=cmd_config)

    pdc = sub.add_parser("deliver-check", help="交付目录配套核对（产物/许可证/运行时/资源）")
    pdc.add_argument("product", metavar="PRODUCT.py")
    pdc.add_argument("--lic", default="")
    pdc.add_argument("--pubkey", default="")
    pdc.add_argument("--runtime-dir", default="")
    pdc.add_argument("--ape", default="")
    pdc.add_argument("--bind", default="")
    pdc.add_argument("--outer-key-env", default="")
    pdc.set_defaults(func=cmd_deliver_check)

    pth = sub.add_parser(
        "trace-html", help="trace 日志 → 单页 HTML 报告（变换统计/VM 归属/排除项）")
    pth.add_argument("trace_log", metavar="FILE")
    pth.add_argument("-o", "--output", default="apelock_report.html",
                     metavar="HTML", help="输出路径（默认 apelock_report.html）")
    pth.add_argument("--title", default="ApeLock Trace Report")
    pth.set_defaults(func=cmd_trace_html)

    pwm = sub.add_parser("watermark", help="AI 水印 embed/detect（float32/image/ids）")
    pwm.add_argument("action", choices=["embed", "detect"])
    pwm.add_argument("input", metavar="FILE")
    pwm.add_argument("-o", "--output", default="")
    pwm.add_argument("--kind", default="float32", choices=["float32", "image", "ids"])
    pwm.add_argument("--key", required=True, help="密钥（自动补齐 32B）")
    pwm.set_defaults(func=cmd_watermark)

    pops = sub.add_parser("ops", help="授权运营台 MVP：issue/list/revoke/check")
    pops_sub = pops.add_subparsers(dest="ops_cmd")
    pi = pops_sub.add_parser("issue")
    for f, kw in [("--key", {"required": True}), ("--product", {"default": "app"}),
                  ("--expiry", {"default": ""}), ("--bind", {"default": ""}),
                  ("--id", {"default": ""}), ("--not-before", {"default": ""}),
                  ("--any-machine", {"action": "store_true", "dest": "any_machine", "default": False,
                   "help": "v1.11.34 P1-4：显式签发不绑机许可证（默认拒绝——"
                           "构建 --bind 后漏签 bind 的 .lic 任意机器可跑）"}),
                  ("--features", {"default": ""}), ("--lic-dir", {"default": "lics"}),
                  ("--salt", {"default": "",
                              "help": "salt.bin 路径；给出且 --bind 非空时嵌入"
                                      "授权信封 wrap（lic-wrap 产物必需）"}),
                  ("--bcc-dir", {"default": "",
                                 "help": "扫描目录内 *_bcc.pyd/*.so，把 "
                                         "bcc=<fn>:<sha256> 写入 features"
                                         "（BCC 许可证锚定，v1.11.25）"})]:
        pi.add_argument(f, **kw)
    add_lic_version_arg(pi)
    pi.set_defaults(func=lambda a: __import__("apelock.ops", fromlist=["x"]).cmd_issue(a))
    pl_ = pops_sub.add_parser("list")
    pl_.add_argument("--lic-dir", default="lics")
    pl_.set_defaults(func=lambda a: __import__("apelock.ops", fromlist=["x"]).cmd_list(a))
    pr = pops_sub.add_parser("revoke")
    pr.add_argument("--lic-dir", default="lics")
    pr.add_argument("--id", required=True)
    pr.add_argument("--out", default="")
    pr.set_defaults(func=lambda a: __import__("apelock.ops", fromlist=["x"]).cmd_revoke(a))
    pch = pops_sub.add_parser("challenge")
    pch.set_defaults(func=lambda a: __import__("apelock.ops", fromlist=["x"]).cmd_challenge(a))
    pac = pops_sub.add_parser("activate")
    pac.add_argument("--key", required=True)
    pac.add_argument("--challenge", required=True)
    pac.add_argument("--product", default="app")
    pac.add_argument("--expiry", default="")
    pac.add_argument("--id", default="")
    pac.add_argument("--not-before", default="")
    pac.add_argument("--features", default="")
    pac.add_argument("--salt", default="", metavar="PATH",
                     help="salt.bin；给出时嵌入授权信封（lic-wrap 产物必需）")
    pac.add_argument("--bcc-dir", default="",
                     help="扫描目录内 *_bcc.pyd/*.so 生成 bcc=<fn>:<sha> features")
    pac.add_argument("--lic-dir", default="lics")
    add_lic_version_arg(pac)
    pac.set_defaults(func=lambda a: __import__("apelock.ops", fromlist=["x"]).cmd_activate(a))
    pc = pops_sub.add_parser("check")
    pc.add_argument("--lic", required=True)
    pc.add_argument("--pubkey", required=True)
    pc.add_argument("--bind", default="")
    pc.add_argument("--product", default="")
    pc.add_argument("--current", action="store_true",
                    help="（兼容旧参数）等同默认行为：与当前机器真实指纹比对")
    pc.add_argument("--bound", action="store_true",
                    help="只用许可证内嵌指纹做格式检查（构建机验客户证时用；"
                         "默认用本机真实指纹）")
    pc.add_argument("--revoke-file", default="", metavar="PATH",
                    help="吊销清单文件（ops revoke 格式）")
    pc.add_argument("--licserver", default="", metavar="URL",
                    help="licserver 地址；GET /api/list 拉取吊销清单交叉校验")
    pc.add_argument("--token", default="", metavar="TOK",
                    help="licserver X-ApeLock-Token")
    pc.add_argument("--offline", action="store_true",
                    help="licserver 不可达时降级为本地校验（默认失败）")
    pc.set_defaults(func=lambda a: __import__("apelock.ops", fromlist=["x"]).cmd_check(a))
    pck = pops_sub.add_parser("ci-keygen", help="生成独立 CI 计数密钥（下发给 CI 机器）")
    pck.add_argument("--out", default="", metavar="PATH",
                     help="输出路径（默认 ~/.apelock/ci_key.bin）")
    pck.set_defaults(func=lambda a: __import__("apelock.ops", fromlist=["x"]).cmd_ci_keygen(a))

    p_lic = sub.add_parser(
        "license", help="许可证全生命周期：无云激活 / 软许可策略 / 硬件锁 / "
                        "私有化授权中心 / APM 运营闭环")
    from apelock.cli_pkg._license_cmd import build_license_parser
    build_license_parser(p_lic)

    pm = sub.add_parser(
        "mcu", help="MCU/嵌入式目标（K230/CanMV MicroPython）：源码级混淆 "
                    "+ PRF 加密 + uid 一机一码（授权信封）+ 资产绑定；"
                    "运行端为纯 MicroPython 的 apelock_mcu.py")
    pm_sub = pm.add_subparsers(dest="mcu_cmd")
    pm_l = pm_sub.add_parser("lock", help="锁定 MicroPython 源码为加密交付目录")
    pm_l.add_argument("input", metavar="FILE")
    pm_l.add_argument("-o", "--output", default="dist_mcu", metavar="DIR")
    pm_l.add_argument("--uid", default="",
                      help="设备 unique_id（hex；配合 --license 启用"
                           "授权信封一机一码）")
    pm_l.add_argument("--license", default="", metavar="公钥.pem")
    pm_l.add_argument("--keys-dir", default="", metavar="DIR",
                      help="私钥目录（含 private.pem；许可证模式自动签发 .lic）")
    pm_l.add_argument("--product", default="APP")
    pm_l.add_argument("--expiry", default="", metavar="YYYY-MM-DD")
    pm_l.add_argument("--salt", default="", metavar="PATH",
                      help="salt.bin 路径（缺省自动定位）")
    pm_l.add_argument("--seed", type=int, default=None)
    pm_l.add_argument("--no-rename", action="store_true")
    pm_l.add_argument("--no-flatten", action="store_true")
    pm_l.add_argument("--no-strings", action="store_true")
    pm_l.add_argument("--per-device-key", action="store_true",
                      dest="per_device_key",
                      help="每机载荷密钥 X_i=HMAC-X(uid)（载荷须逐机构建；"
                           "与 mcu issue 同开关）")
    pm_l.set_defaults(func=lambda a: __import__("apelock.mcu", fromlist=["x"]).cmd_mcu(a))
    pm_lb = pm_sub.add_parser(
        "lock-batch", help="量产批量构建：混淆一次 + 按 CSV 逐机签发")
    pm_lb.add_argument("input", metavar="SRC")
    pm_lb.add_argument("--csv", required=True, metavar="CSV",
                       help="列 uid[,serial]（首行可为表头）")
    pm_lb.add_argument("-o", "--output", default="dist_mcu", metavar="DIR")
    pm_lb.add_argument("--license", default="", metavar="公钥.pem")
    pm_lb.add_argument("--keys-dir", default="", metavar="DIR")
    pm_lb.add_argument("--product", default="APP")
    pm_lb.add_argument("--expiry", default="", metavar="YYYY-MM-DD")
    pm_lb.add_argument("--salt", default="", metavar="PATH")
    pm_lb.add_argument("--seed", type=int, default=None)
    pm_lb.add_argument("--per-device-key", action="store_true",
                       dest="per_device_key")
    pm_lb.add_argument("--force", action="store_true",
                       help="允许 CSV 中 uid/serial 重复")
    pm_lb.add_argument("--no-rename", action="store_true")
    pm_lb.add_argument("--no-flatten", action="store_true")
    pm_lb.add_argument("--no-strings", action="store_true")
    pm_lb.set_defaults(func=lambda a: __import__("apelock.mcu", fromlist=["x"]).cmd_mcu(a))
    pm_i = pm_sub.add_parser("issue", help="为设备 uid 签发 .lic（含授权信封）")
    pm_i.add_argument("--uid", default="", metavar="UNIQUE_ID")
    pm_i.add_argument("--batch-csv", default="", metavar="CSV",
                      help="批量签发：列 uid[,serial]（与 --uid 二选一）")
    pm_i.add_argument("--key", required=True, metavar="私钥.pem")
    pm_i.add_argument("--product", default="APP")
    pm_i.add_argument("--expiry", default="", metavar="YYYY-MM-DD")
    pm_i.add_argument("--salt", default="", metavar="PATH",
                      help="salt.bin 路径（给出时嵌入授权信封）")
    pm_i.add_argument("--lic-dir", default="lics")
    pm_i.add_argument("--id", default="", metavar="LICENSE_ID")
    pm_i.add_argument("--id-prefix", default="", dest="id_prefix",
                      metavar="PREFIX", help="批量签发时 license_id 前缀")
    pm_i.add_argument("--per-device-key", action="store_true",
                      dest="per_device_key",
                      help="信封装 X_i（须与构建端 --per-device-key 一致）")
    pm_i.add_argument("--force", action="store_true")
    pm_i.add_argument("--print-lic", action="store_true")
    pm_i.set_defaults(func=lambda a: __import__("apelock.mcu", fromlist=["x"]).cmd_mcu(a))
    pm_a = pm_sub.add_parser("assets", help="资源目录打包为 MCU 可读的"
                                            " APEASSET1 容器（可绑 uid）")
    pm_a.add_argument("input", metavar="DIR")
    pm_a.add_argument("-o", "--output", default="assets_mcu.ape", metavar="FILE")
    pm_a.add_argument("--uid", default="", help="绑定设备 unique_id（缺省不绑定）")
    pm_a.add_argument("--asset-key-file", default="", dest="asset_key_file",
                      metavar="FILE",
                      help="32B 资产密钥（outer_key；与设备端 outer_key 对偶）")
    pm_a.set_defaults(func=lambda a: __import__("apelock.mcu", fromlist=["x"]).cmd_mcu(a))
    pm_ak = pm_sub.add_parser("asset-key", help="生成/包装 32B 资产密钥")
    pm_ak.add_argument("-o", "--out", default="", metavar="FILE")
    pm_ak.add_argument("--wrap-fp", default="", dest="wrap_fp", metavar="FP",
                       help="输出指向该设备指纹的密钥信封（lic-wrap）")
    pm_ak.set_defaults(func=lambda a: __import__("apelock.mcu", fromlist=["x"]).cmd_mcu(a))

    pl = sub.add_parser(
        "lock", help="推荐组合一键（rt c + strings + flatten + dyn strict +"
                     " private + anti-dump [+ license/asset-seed]）；"
                     "--hard 加固档追加 vm/assert-call/proc-mitigation；"
                     "--level L1..L5 安全等级快速预设")
    pl.add_argument("input", metavar="FILE")
    pl.add_argument("-o", "--output", required=True, metavar="FILE")
    pl.add_argument("--level", default=None,
                    choices=("L1", "L2", "L3", "L4", "L5"),
                    help="安全等级预设（优先于默认组合；显式参数可再覆盖）："
                         "L1=读取保护（strings+flatten）；"
                         "L2=源码级（+dyn strict+private+anti-dump）；"
                         "L3=进程加固（rt c + --hard 三件套）；"
                         "L4=授权发版（L3 + license 必填 + anti-debug；"
                         "给 --bind = 构建时绑定，缺省 = 授权信封模式"
                         "（lic-wrap，编译后逐机签发 .lic））；"
                         "L5=高安全（L4 + --high-security 强制短期票据："
                         "禁本地 key 文件、必须 --outer-key-url + --ticket-pub）")
    pl.add_argument("--lic-wrap", dest="lic_wrap", action="store_true",
                    help="授权信封模式透传 pack（构建时不绑定机器，交付后"
                         " ops issue --bind FP --salt salt.bin 逐机签发）")
    pl.add_argument("--rt", default=None, choices=("py", "c"))
    pl.add_argument("--platform", action="append", default=[], metavar="SPEC",
                    help="v1.11.67 目标平台（透传 pack；仅 --rt c）：如 "
                         "linux-aarch64 / 3.12-win_amd64，可重复。从运行时目录"
                         "挑选并裁剪目标 ABI，缺失即构建期 fail-closed")
    pl.add_argument("--payload-mode", default="compact",
                    choices=("compact", "legacy"), dest="payload_mode",
                    help="v1.11.30 载荷格式：compact=lzma+轮间免b64+b85"
                         "（默认，体积约省一半）；legacy=zlib+全b64"
                         "（仅在目标机使用旧版 C 运行时时需要）")
    pl.add_argument("--keybind", action="store_true",
                    help="载荷/字符串密钥绑定机器指纹（须 --bind；一般配"
                         " --license；--level L4 自动携带）")
    pl.add_argument("--fp-components", default="", metavar="LIST",
                    help="机器指纹组件 base,disk,ip,domain（透传 pack）")
    pl.add_argument("--dyn", default="strict", choices=("off", "cache", "strict"))
    pl.add_argument("--anti-debug", action="store_true",
                    help="运行时检测调试器（透传 pack；--level L4 自动携带）")
    pl.add_argument("--hard", action="store_true",
                    help="加固档（对纯 Python 输入）：在推荐组合上追加 "
                         "--vm（dyn 白名单函数 VM 化；3.11–3.14 构建端，"
                         "不支持时 pack 自动回退并告警）+ --assert-call"
                         "（令牌断言防运行时替换）+ --proc-mitigation"
                         "（Windows 进程缓解策略）；需外部密钥/吊销表时配合 "
                         "--outer-key / --revoke-file 透传")
    pl.add_argument("--lic-interval", type=int, default=0, metavar="SEC",
                    help="周期验权秒数（--hard 用；仅 --rt py + --license "
                         "生效——C 运行时门禁内建校验不轮询，会给出提示）")
    pl.add_argument("--outer-key", default="", metavar="PATH",
                    help="外部密钥文件（32 字节；构建后不写入产物，透传给 pack）")
    pl.add_argument("--outer-key-url", dest="outer_key_url", default="",
                    metavar="URL",
                    help="外部密钥在线下发 URL（https；透传给 pack，与 "
                         "--outer-key 互斥）")
    pl.add_argument("--high-security", dest="high_security",
                    action="store_true",
                    help="v1.11.55 高安全档：禁本地 key 文件，强制票据 URL"
                         "（--level L5 自动携带；透传 pack）")
    pl.add_argument("--ticket-pub", dest="ticket_pub", default="",
                    metavar="HEX",
                    help="v1.11.55：票据验签公钥 64 位 hex（透传 pack）")
    pl.add_argument("--ticket-product", dest="ticket_product", default="",
                    metavar="NAME",
                    help="v1.11.55：票据绑定产品标识（透传 pack）")
    pl.add_argument("--hook-check-interval", dest="hook_check_interval",
                    type=int, default=0, metavar="SEC",
                    help="周期反 hook 复检秒数（透传给 pack）")
    pl.add_argument("--revoke-file", default="", metavar="PATH",
                    help="吊销许可证 ID 列表（每行一个，透传给 pack）")
    pl.add_argument("--lic-name", default="", metavar="NAME",
                    help="运行端许可证文件名（默认 <产物名>.lic，透传 pack）")
    pl.add_argument("--license", default="", metavar="PEM")
    pl.add_argument("--product", default="", metavar="NAME")
    pl.add_argument("--expiry", default="", metavar="YYYY-MM-DD")
    pl.add_argument("--bind", default="", metavar="FP")
    pl.add_argument("--asset-seed-file", default="", metavar="PATH")
    pl.add_argument("--protect-config", default="", metavar="TOML")
    pl.add_argument("--msg-lang", choices=["zh", "en"], default="zh",
                    help="门禁拒绝消息语言（zh 默认 / en；透传给 pack）")
    pl.add_argument("--mix-str", dest="mix_str", action="store_true",
                    help="Mix String 内联字符串混淆（透传给 pack）")
    pl.add_argument("--bcc-functions", default="", metavar="NAMES",
                    help="函数级 C 编译（逗号分隔；透传给 pack）")
    pl.add_argument("--obf-mode", choices=["fast", "default", "strong", "arith"],
                    default="default", help="混淆强度（透传给 pack；arith=整数"
                    "常量算术混淆，仅 Python）")
    pl.add_argument("--obf-code", type=int, choices=[0, 1, 2], default=1,
                    metavar="{0,1,2}",
                    help="代码混淆级别（透传给 pack）：2=属性链改写")
    pl.add_argument("--wrap-mode", dest="wrap_mode", action="store_true",
                    help="反 trace 包裹层（透传给 pack；仅 Python）")
    pl.add_argument("--runtime-patch", default="", metavar="FILE",
                    help="运行期补丁源码（透传给 pack；仅 Python）")
    pl.add_argument("--jit", action="store_true",
                    help="兼容占位（未实现；透传给 pack 并由其告警）")
    pl.add_argument("--bind-data", default="", metavar="PATH",
                    help="绑定数据文件（透传给 pack）")
    pl.add_argument("--smoke", type=float, default=0.0, metavar="SEC",
                    help="构建后冒烟 SEC 秒（透传给 pack）")
    pl.add_argument("--seed", type=int, default=None)
    pl.add_argument("--no-verify", action="store_true")
    pl.add_argument("--quiet", action="store_true")
    pl.set_defaults(func=cmd_lock)

    register_legacy(sub)

    # P3 架构 spike：实验性 Java DS；具体命令定义在 _ds_cmd.py，避免 parser 膨胀。
    build_ds_parser(sub)

    p2 = sub.add_parser("dir", help="批量混淆目录（可混合 Python/Java/C#）")
    p2.add_argument("srcdir", help="源码目录")
    p2.add_argument("-d", "--outdir", help="输出目录（默认 <srcdir>/locked）")
    p2.add_argument("--keep-names", action="store_true",
                    help="Python 输出保留原文件名（包内相对导入必须用；Java/C# 始终保留）；"
                         "v1.11.72 起同时稳定包级公开 API：__all__ 与包 __init__ "
                         "的 re-export 名不参与 RFT（优先于 --rft-all）")
    p2.add_argument("--native-modules", action="append", default=[], metavar="PY",
                    help="方案 F：匹配的 .py 改用 Nuitka 编译为扩展模块"
                         "（.pyd/.so）放进输出目录树，不输出 .py 源；"
                         "需 --keep-names。可重复")
    p2.add_argument("--nuitka-arg", action="append", default=[], metavar="ARG",
                    help="传给 Nuitka 的附加参数（配合 --native-modules）")
    p2.add_argument("--exclude", action="append", default=[], metavar="PATTERN",
                    help="v1.11.67 跳过匹配的文件/目录（对齐 PyArmor gen "
                         "--exclude）：fnmatch 语法，匹配相对路径或文件名，"
                         "可重复。如 --exclude 'tests/*' --exclude '*.pb.py'")
    p2.add_argument("--jobs", type=int, default=1, metavar="N",
                    help="并行构建进程数（迭代 3；0 = CPU 数，上限 8；"
                         "默认 1 = 串行现行行为；串/并产物逐字节一致）")
    _common_args(p2)
    p2.set_defaults(func=cmd_dir)

    p3 = sub.add_parser("genkeys", help="生成 Ed25519 密钥对（需 cryptography）")
    p3.add_argument("-d", "--dir", default="apelock_keys", help="输出目录")
    p3.add_argument("--force", action="store_true",
                    help="密钥已存在时仍覆盖（会让既有许可证/产物公钥失效；"
                         "旧密钥请先备份）")
    p3.set_defaults(func=cmd_genkeys)

    build_manifest_parser(sub)

    p4 = sub.add_parser("sign", help="签发许可证 .lic（需 cryptography）")
    p4.add_argument("--key", required=True, help="私钥 PEM 路径")
    p4.add_argument("--product", default="apelock-protected", help="产品名")
    p4.add_argument("--expiry", default="", metavar="YYYY-MM-DD", help="有效期")
    p4.add_argument("--bind", default="", metavar="指纹", help="绑定机器指纹")
    p4.add_argument("--notes", default="", help="备注（客户名等）")
    p4.add_argument("--license-id", default="", help="许可证 ID（用于吊销/续期追踪）")
    p4.add_argument("--not-before", default="", metavar="YYYY-MM-DD",
                    help="生效日期（v3 许可证）")
    p4.add_argument("--features", default="", help="功能位（v3 许可证，预留）")
    p4.add_argument("--bcc-dir", default="",
                    help="扫描目录内 *_bcc.pyd/*.so 生成 bcc=<fn>:<sha> features")
    add_lic_version_arg(p4)
    p4.add_argument("-o", "--output", default="", help="输出 .lic 路径")
    p4.set_defaults(func=cmd_sign)
    pse = sub.add_parser(
        "sign-exe",
        help="Authenticode 代码签名（signtool/osslsigncode；CI secrets）")
    pse.add_argument("files", nargs="+", metavar="FILE")
    pse.add_argument("--pfx", default="", metavar="PFX",
                     help="代码签名证书 .pfx（自备；仓库不持有证书）")
    pse.add_argument("--pfx-env", default="", metavar="VAR",
                     help="从环境变量读取 PFX 路径（CI 推荐）")
    pse.add_argument("--pfx-b64-env", default="", metavar="VAR",
                     help="从环境变量读取 base64 PFX（默认 APEBOX_PFX_B64）")
    pse.add_argument("--pwd-env", default="APEBOX_PFX_PWD", metavar="VAR",
                     help="PFX 密码所在环境变量（默认 APEBOX_PFX_PWD）")
    pse.add_argument("--timestamp", default="", metavar="URL",
                     help="RFC 3161 时间戳服务（默认 DigiCert）")
    pse.add_argument("--no-timestamp", action="store_true",
                     help="不添加时间戳（离线/内网）")
    pse.add_argument("--desc", default="", help="签名描述")
    pse.add_argument("--tool", default="", metavar="PATH",
                     help="显式指定 signtool/osslsigncode 路径")
    pse.add_argument("--require-verify", action="store_true",
                     help="签名后验证失败即返回非 0（CI 推荐）")
    pse.add_argument("--dry-run", action="store_true",
                     help="只打印命令（密码脱敏），不执行")
    pse.set_defaults(func=cmd_sign_exe)
    p_ls = sub.add_parser(
        "licserver", help="License Server（吊销/清单/Token 认证/限流/"
                          "宽限可配；默认 127.0.0.1，生产挂 HTTPS 反代）")
    p_ls.add_argument("--key", default="", metavar="PEM",
                      help="Ed25519 私钥（/api/issue 与 /api/renew 需要）")
    p_ls.add_argument("--pubkey", default="", metavar="PEM",
                      help="Ed25519 公钥（/api/validate 与 /api/renew 验签）")
    p_ls.add_argument("--port", type=int, default=8700)
    p_ls.add_argument("--product", default="APP", metavar="NAME")
    p_ls.add_argument("--salt", default="", metavar="PATH",
                      help="salt.bin；配置后 /api/issue /api/renew 会自动为"
                           "绑定许可证嵌入 lic-wrap 授权信封")
    p_ls.add_argument("--host", default="127.0.0.1", metavar="ADDR",
                      help="监听地址（默认 127.0.0.1；0.0.0.0 须自担暴露面，"
                           "生产建议反代）")
    p_ls.add_argument("--grace-days", type=int, default=30, metavar="N",
                      help="续期宽限期天数（旧证过期 N 天内可自助续期，"
                           "默认 30）")
    p_ls.add_argument("--revoke-file", default="", metavar="TXT",
                      help="吊销清单文件（ops revoke 格式，可预置）")
    p_ls.add_argument("--state-dir", default="", metavar="DIR",
                      help="状态目录（issued.jsonl 签发记录 + revoke.txt）")
    p_ls.add_argument("--token", default="", metavar="TOK",
                      help="API 令牌（设置后除 /health 外要求 "
                           "X-ApeLock-Token 头；也可用环境变量 "
                           "APELOCK_LIC_TOKEN）")
    p_ls.add_argument("--rate-limit", type=int, default=60, metavar="N",
                      help="每 IP 每分钟请求上限（默认 60，0=不限）")
    p_ls.add_argument("--allow-open-issue", dest="allow_open_issue",
                      action="store_true",
                      help="豁免签发/吊销的强制认证（仅限内网调试；"
                           "默认拒绝——无 token 时 /api/issue、/api/revoke "
                           "返回 403）")
    p_ls.add_argument("--trust-proxy", action="store_true",
                      help="信任 X-Forwarded-For 首段作为限流键"
                           "（挂反向代理时开启；否则该头可伪造限流键）")
    p_ls.add_argument("--client-token", default="", metavar="TOK",
                      help="客户端角色令牌（仅 validate/renew；环境变量 "
                           "APELOCK_CLIENT_TOKEN）——与 --token 分离管理")
    p_ls.set_defaults(func=cmd_licserver)

    prp = sub.add_parser(
        "runtime-pack", help="v1.11.21：多 Python/平台运行时组装"
                             "（对标 gen runtime；多 ABI 共存一目录）")
    prp.add_argument("--from", dest="src", required=True, metavar="DIR",
                     help="预编译运行时根目录（CI runtime-matrix 产物/"
                          "本地 build_runtime 汇集；含 apelockrt.*.pyd/so）")
    prp.add_argument("-o", "--output", default="apelock_runtime",
                     metavar="DIR")
    prp.add_argument("--py", action="append", default=[], metavar="VER",
                     help="Python 标签子串过滤（如 3.9；可重复）")
    prp.add_argument("--platform", action="append", default=[],
                     metavar="PLAT",
                     help="平台子串过滤（如 win/linux；可重复）")
    prp.set_defaults(func=lambda a: __import__(
        "apelock.rtpack", fromlist=["x"]).cmd_runtime_pack(a))

    penv = sub.add_parser(
        "env", help="v1.11.21：构建环境摘要（doctor 轻量版，CI 友好）")
    penv.add_argument("--json", action="store_true")
    penv.set_defaults(func=lambda a: __import__(
        "apelock.rtpack", fromlist=["x"]).cmd_env(a))

    pkms = sub.add_parser(
        "kms", help="v1.11.25：KMS 后端连通性测试（file/env/http/vault）")
    pkms.set_defaults(func=lambda a: __import__(
        "apelock.kms", fromlist=["x"]).cmd_kms(a))

    pb = sub.add_parser(
        "build", help="v1.11.21：分阶段构建（读 apelock.yaml → lock；"
                      "对标 PyArmor 9.1 env/build 工作流）；重构 S3.2 起为"
                      "统一入口：apelock.toml v2 项目走新流程，--staged 显式"
                      "走旧分阶段行为")
    pb.add_argument("input", nargs="?", default="", metavar="FILE",
                    help="入口源码（缺省读配置的 input / [project] entry）")
    pb.add_argument("-o", "--output", default="", metavar="DIR")
    pb.add_argument("--config", default="", metavar="FILE",
                    help="配置文件（apelock.toml=v2 流程；"
                         "apelock.yaml=旧分阶段流程）")
    pb.add_argument("--staged", action="store_true",
                    help="显式走旧分阶段构建（D2：跳过 v2 统一流程判定）")
    pb.add_argument("--profile", dest="config_profile", default="",
                    metavar="NAME",
                    help="配置档（[profiles.NAME]；与全局 --profile FILE "
                         "性能采样独立）")
    pb.add_argument("--no-verify", action="store_true")
    pb.add_argument("--seed", type=int, default=None)
    pb.add_argument("--quiet", action="store_true")
    pb.set_defaults(func=lambda a: __import__(
        "apelock.cli_pkg._build_cmd", fromlist=["x"]).cmd_build_v2(a))
    pweb = sub.add_parser("webui", help="启动本地 WebUI（构建/签发/doctor，127.0.0.1）")
    pweb.add_argument("--port", type=int, default=8686)
    pweb.set_defaults(func=cmd_webui)

    pcen = sub.add_parser(
        "center", help="打包分发中心 HTTP API（提交构建/签发/吊销/下载；"
                       "复用 MCP 工具实现）")
    pcen.add_argument("--host", default="127.0.0.1", metavar="ADDR",
                      help="监听地址（默认 127.0.0.1；0.0.0.0 须自担暴露面）")
    _env_tp = [x.strip() for x in
               os.environ.get("APELOCK_TRUSTED_PROXIES", "").split(",")
               if x.strip()]
    pcen.add_argument("--trusted-proxy", action="append",
                      default=list(_env_tp), metavar="CIDR",
                      dest="trusted_proxy",
                      help="可信反向代理地址/CIDR（可多次，或用逗号分隔的 "
                           "APELOCK_TRUSTED_PROXIES）；仅当直连对端属于该"
                           "集合时才解析 X-Forwarded-For")
    pcen.add_argument("--port", type=int, default=8800)
    pcen.add_argument("--token",
                      default=os.environ.get("APELOCK_API_TOKEN", ""),
                      metavar="TOK",
                      help="API 令牌（设置后除 /api/health 外要求 "
                           "X-ApeLock-Token 头；也可用 APELOCK_API_TOKEN）")
    pcen.add_argument("--data-dir", default="", metavar="DIR",
                      help="产物存储目录（默认 <项目>/data/packaging）")
    pcen.add_argument("--keys-dir", default="", metavar="DIR",
                      help="License 密钥目录（默认 <项目>/keys）")
    pcen.add_argument("--admin-user", default="admin", metavar="NAME",
                      help="初始管理员用户名（账户库为空时创建）")
    pcen.add_argument("--admin-pass",
                      default=os.environ.get("APELOCK_ADMIN_PASS", ""),
                      metavar="PASS",
                      help="初始管理员口令（缺省随机生成并打印一次；"
                           "也可用 APELOCK_ADMIN_PASS）")
    pcen.add_argument("--build-sandbox", default="local", choices=("local", "docker"),
                      dest="build_sandbox",
                      help="v1.11.36 P1：构建隔离（docker=一次性容器）")
    pcen.add_argument("--build-workers", type=int, default=2, metavar="N",
                      dest="build_workers", help="构建并发线程数")
    pcen.add_argument("--multi-tenant", dest="multi_tenant",
                      action="store_true",
                      help="v1.11.39：启用多租户 SaaS 模式"
                           "（租户注册/隔离/路由）")
    pcen.add_argument("--force-secure-cookies", dest="force_secure_cookies",
                      action="store_true",
                      help="v1.11.48：强制会话 cookie 带 Secure 属性"
                           "（TLS 在白名单之外的代理侧终结时使用）")
    pcen.add_argument("--allow-open-trial", dest="allow_open_trial",
                      action="store_true",
                      help="启用未认证的公开试用签发（默认关闭；"
                           "开启后仍强制 machine_fp/产品白名单/≤14 天）")
    pcen.set_defaults(func=cmd_center)

    p5 = sub.add_parser("fingerprint", help="打印本机机器指纹")
    p5.add_argument("--components", default="base", metavar="LIST",
                    help="指纹组件：base,disk,ip,domain（默认 base）")
    p5.set_defaults(func=cmd_fingerprint)

    p7 = sub.add_parser(
        "native",
        help="用 Nuitka 把「门禁 + 用户脚本」编译为原生可执行文件（P0）")
    p7.add_argument("input", nargs="?", default="",
                    help="输入 Python 脚本（--module 模式可省）")
    p7.add_argument("--output-dir", default="dist", metavar="DIR",
                    help="Nuitka 输出目录（默认 dist）")
    p7.add_argument("--output-name", default="", help="可执行文件名（可选）")
    p7.add_argument("--module", action="append", default=[], metavar="PY",
                    help="方案 F：把指定 .py 编译为可 import 的扩展模块"
                         "（.pyd/.so，模块级不可逆）；可重复，与"
                         " onefile/standalone/output-name 互斥")
    p7.add_argument("--module-engine", choices=["nuitka", "cython"],
                    default="nuitka", dest="module_engine",
                    help="--module 的编译引擎（默认 nuitka；cython 为 "
                         "Apache-2.0 的第二引擎，只覆盖可静态编译的 Python 子集）")
    p7.add_argument("--onefile", action="store_true",
                    help="生成单文件可执行程序（Nuitka --onefile）")
    p7.add_argument("--standalone", action="store_true",
                    help="生成独立目录（Nuitka --standalone；默认即此模式）")
    p7.add_argument("--assets", action="append", default=[], metavar="APE",
                    help="资源容器 .ape 自动 --include-data-files 打入单文件")
    p7.add_argument("--nuitka-arg", action="append", default=[], metavar="ARG",
                    help="追加给 Nuitka 的参数（可重复）")
    p7.add_argument("--allow-untested-nuitka", action="store_true",
                    default=False,
                    help="放行支持范围外/未实测的 Nuitka 版本（默认 fail-closed；"
                         "也可用 APELOCK_NUITKA_ALLOW_UNTESTED=1）")
    p7.add_argument("--keep-source", action="store_true",
                    help="保留合并后的源码到输出目录（排障用，含明文门禁）")
    _common_args(p7)
    # native 路线本身已是原生编译：--rt 共享默认（pack 用 c）在此不适用，
    # 缺省按 py 处理，避免“未传 --rt 也报不需要 --rt c”的误报；
    # 用户显式传 --rt c 时仍会得到对应的冲突提示。
    p7.set_defaults(rt="py")
    p7.set_defaults(func=cmd_native)


    pr = sub.add_parser(
        "rust-rt",
        help="Rust 运行时工具（MIT）：自检 / fail-closed 校验运行时目录")
    pr.add_argument("--selftest", action="store_true",
                    help="运行内置向量自检（SHA-256/HMAC/PRF-XOR）")
    pr.add_argument("--verify", default="", metavar="DIR",
                    help="fail-closed 校验 apelock_runtime/ 的签名与摘要")
    pr.set_defaults(func=cmd_rust_rt)

    p9 = sub.add_parser("gui", help="启动极简 Tkinter 图形界面")
    p9.set_defaults(func=cmd_gui)

    p6 = sub.add_parser("build-runtime", help="编译 C 运行时（生成 apelock_runtime/ 包）")
    p6.add_argument("-d", "--dir", default="apelock_runtime", help="输出目录")
    p6.add_argument("--salt", default="",
                    help="指定构建盐（64位hex 或 salt.bin 路径）；缺省复用输出目录的 salt.bin")
    p6.add_argument("--new-salt", action="store_true", help="强制换盐；既有产物须重新 pack")
    p6.add_argument("--key", default="", metavar="PRIVATE.pem",
                    help="Ed25519 私钥签名运行时；pack --rt c 时 import 前验签")
    p6.set_defaults(func=cmd_build_runtime)

    p10 = sub.add_parser(
        "doctor", help="环境自检：Python 版本、C 运行时 ABI、可选工具")
    p10.add_argument("--json", action="store_true", help="输出 JSON（便于 CI）")
    p10.add_argument("--fix", action="store_true",
                     help="输出可复制的修复命令（v1.11.23）")
    p10.add_argument("--no-tools", action="store_true",
                     help="跳过 Nuitka/PyInstaller/Java/C# 工具探测")
    p10.set_defaults(func=cmd_doctor)
    # S3.3：doctor 子命令薄封装（env/platforms/...）；bare doctor 自检
    # 不受影响——子解析器只在显式给出时覆盖 func。
    from apelock.cli_pkg._core_routes import add_doctor_routers
    add_doctor_routers(p10)

    plp = sub.add_parser(
        "list-platforms",
        help="列出可识别的 --platform 标准名（PyArmor os.arch 写法）")
    plp.add_argument("--json", action="store_true", help="输出 JSON")
    plp.add_argument("--runtime-dir", default="", metavar="DIR",
                     help="附带列出该运行时目录里实际有的 ABI 与架构标签")
    plp.set_defaults(func=cmd_list_platforms)

    p_smoke = sub.add_parser(
        "smoke", help="产物冒烟：真正启动产物并判定（GUI offscreen / CLI 退出码）")
    p_smoke.add_argument("product", help="产物路径（.py 用当前解释器启动，其余直接执行）")
    p_smoke.add_argument("--seconds", type=float, default=5.0, metavar="SEC",
                         help="观察窗口（默认 5 秒）")
    p_smoke.add_argument("--expect", choices=["alive", "exit"], default="alive",
                         help="alive=窗口内仍存活（GUI/服务）；exit=自行退出")
    p_smoke.add_argument("--exit-code", type=int, default=0, metavar="N",
                         help="--expect exit 时期望的退出码（默认 0）")
    p_smoke.add_argument("--no-gui", action="store_true",
                         help="不注入 QT_QPA_PLATFORM=offscreen")
    p_smoke.add_argument("--env", action="append", default=[], metavar="K=V",
                         help="附加环境变量（可重复）")
    p_smoke.add_argument("--wait-output", default="", metavar="REGEX",
                         help="stdout 命中正则即判定成功（CLI 产物更强判据）")
    p_smoke.add_argument("--json", action="store_true", help="JSON 输出")
    p_smoke.set_defaults(func=cmd_smoke)

    p_dlv = sub.add_parser(
        "deliver", help="一键交付向导：genkeys → 签发 → lock → .lic → "
                        "runtime（自动剔除 salt.bin）→ smoke → 交付清单")
    p_dlv.add_argument("input", nargs="?", default="", metavar="FILE",
                       help="入口源码（缺省读 [project] entry；S3.2）")
    p_dlv.add_argument("-o", "--output", default="dist", metavar="DIR",
                       help="交付输出目录（默认 dist/）")
    p_dlv.add_argument("--product", default=None, metavar="NAME",
                       help="缺省读 [license] product，否则 APP")
    p_dlv.add_argument("--customer", default="", metavar="NAME",
                       help="客户名（写入交付清单；license_id 组成部分）")
    p_dlv.add_argument("--level", choices=["L1", "L2", "L3", "L4", "L5"],
                       default=None,
                       help="缺省读 [protection] level（L5 按 L4 执行），否则 L4")
    p_dlv.add_argument("--expiry", default=None, metavar="YYYY-MM-DD",
                       help="缺省读 [license] expiry，否则 2030-12-31")
    p_dlv.add_argument("--bind", default="", metavar="FP",
                       help="客户机指纹（缺省=本机）")
    p_dlv.add_argument("--keys-dir", default="", metavar="DIR",
                       help="密钥目录（缺省 <out>/keys；已有则复用）")
    p_dlv.add_argument("--lic-dir", default="", metavar="DIR")
    p_dlv.add_argument("--license-id", default="", metavar="ID")
    p_dlv.add_argument("--features", default=None, metavar="FEATS",
                       help="功能授权（缺省读 [license] features）")
    p_dlv.add_argument("--assets", default="", metavar="APE",
                       help="资源容器 .ape（一并放入交付目录）")
    p_dlv.add_argument("--lang", default="", choices=["", "java", "csharp"],
                       help="v1.11.26：交付目标语言（java/csharp 走源码"
                            "混淆+编译验证+licgate+harden 链；默认 "
                            "python 走 lock 链）")
    p_dlv.add_argument("--msg-lang", choices=["zh", "en"], default="zh")
    p_dlv.add_argument("--smoke", type=float, default=3.0, metavar="SEC",
                       help="交付后冒烟秒数（0=跳过）")
    p_dlv.add_argument("--dry-run", action="store_true",
                       help="只打印将执行的步骤")
    p_dlv.add_argument("--config", default="", metavar="FILE",
                       help="项目配置（apelock.yaml=旧参数缺省源；"
                            "apelock.toml=v2 缺省源；参数缺省值来源）")
    p_dlv.add_argument("--profile", dest="config_profile", default="",
                       metavar="NAME",
                       help="配置档（[profiles.NAME]；仅 v2 TOML 配置生效）")
    add_lic_version_arg(p_dlv)
    p_dlv.set_defaults(func=lambda a: __import__(
        "apelock.cli_pkg._build_cmd", fromlist=["x"]).cmd_deliver_v2(a))

    p_qs = sub.add_parser(
        "quickstart", help="交互式上手向导：回答 3 个问题，产出可复制的交付命令")
    p_qs.set_defaults(func=cmd_quickstart)

    p_lg = sub.add_parser(
        "licgate", help="生成 Java/C# 可编译的 .lic 许可证门禁源码（验签+绑定）")
    p_lg.add_argument("--lang", choices=["java", "csharp"], required=True)
    p_lg.add_argument("--pubkey", required=True, metavar="PEM",
                      help="Ed25519 公钥（genkeys 的 public.pem）")
    p_lg.add_argument("-o", "--output", required=True, metavar="DIR")
    p_lg.add_argument("--product", default="", metavar="NAME")
    p_lg.add_argument("--revoke-file", default="", metavar="PATH")
    p_lg.add_argument("--lic-name", default="", metavar="NAME",
                      help="运行端 .lic 文件名（默认 <product>.lic）")
    p_lg.add_argument("--fp-components", default="base", metavar="LIST")
    p_lg.add_argument(
        "--allow-fp-override", action="store_true",
        help="允许生成的 Java/C# 门禁读取 APELOCK_FP/machine_fp.txt 覆盖"
             "指纹（默认关闭；开启会削弱机器绑定，仅用于受控校准）")
    p_lg.set_defaults(func=cmd_licgate)

    p11 = sub.add_parser(
        "harden", help="Java/C# 编译后加固：ProGuard/R8/ConfuserEx 配置与调用")
    p11.add_argument("input", help="已编译产物（.jar/.war/.apk/.dll/.exe）")
    p11.add_argument("-o", "--output",
                     help="输出文件（Java）或输出目录（C#/ConfuserEx）")
    p11.add_argument("--lang", choices=["auto", "java", "csharp"], default="auto",
                     help="语言（默认按扩展名）")
    p11.add_argument("--tool", default="",
                     help="proguard|r8|confuserex|dotfuscator|custom（默认按语言）")
    p11.add_argument("--config-out", default="", metavar="PATH",
                     help="配置输出路径（默认 <input>.pro / <input>.crproj）")
    p11.add_argument("--java-home", default="", metavar="DIR",
                     help="R8 使用的 JAVA_HOME（可选）")
    p11.add_argument("--tool-cmd", default="", metavar="CMD",
                     help="自定义/dotfuscator 命令模板，支持 {input}/{output}/{config}")
    p11.add_argument("--dry-run", action="store_true",
                     help="只生成配置并打印命令，不执行外部工具")
    p11.add_argument("--config-only", action="store_true",
                     help="只生成配置（不要求工具已安装）")
    p11.add_argument("--extra", action="append", default=[], metavar="ARG",
                     help="追加给外部工具的参数（可重复）")
    p11.add_argument("--json", action="store_true", help="输出 JSON 摘要")
    p11.add_argument("--quiet", action="store_true", help="精简输出")
    p11.set_defaults(func=cmd_harden)

    pbc = sub.add_parser(
        "bcprotect", help="Java/.NET 字节码级外接加固（Virbox CLI 计划/校验/证据）")
    pbc.add_argument("input", help="jar/war 或 dll/exe（BCE 也接受目录）")
    pbc.add_argument("-o", "--output", help="输出文件（VME）或目录（BCE）")
    pbc.add_argument("--lang", choices=["auto", "java", "csharp"], default="auto",
                     help="语言（默认按扩展名）")
    pbc.add_argument("--mode", choices=["java-bce", "java-vme", "dotnet-vme"],
                     default=None, help="保护模式（默认按语言选 VME）")
    pbc.add_argument("--methods", default="",
                     help="虚拟化方法模式，分号分隔，如 'com.a.B.*;*'")
    pbc.add_argument("--java-pass", default="",
                     help="Java BCE 密码（不写入证据；缺省由外部工具随机生成）")
    pbc.add_argument("--include-embedded", action="store_true",
                     help="Java BCE：同时加密内嵌 jar")
    pbc.add_argument("--tool", default="", metavar="PATH",
                     help="virboxprotector_con 路径（或设 VIRBOX_PROTECTOR）")
    pbc.add_argument("--config-out", default="", metavar="PATH",
                     help="构建计划 JSON 输出路径")
    pbc.add_argument("--evidence-out", default="", metavar="PATH",
                     help="证据 JSON 输出路径")
    pbc.add_argument("--extra", action="append", default=[], metavar="ARG",
                     help="追加给外部工具的参数（可重复）")
    pbc.add_argument("--dry-run", action="store_true",
                     help="只生成计划并打印命令，不执行")
    pbc.add_argument("--config-only", action="store_true",
                     help="只生成计划（不要求工具已安装）")
    pbc.add_argument("--json", action="store_true", help="输出 JSON 摘要")
    pbc.add_argument("--quiet", action="store_true", help="精简输出")
    pbc.set_defaults(func=cmd_bcprotect)

    p12 = sub.add_parser(
        "merge",
        help="把多个构建端（不同 CPython minor）的 pack/dir 产物收纳成"
             "可分发目录树 release/pyXY/...，并可选生成 run.py 分派器"
             "（只收纳，不解除同 minor 限制；rft-only 产物进 any/）")
    p12.add_argument("inputs", nargs="+", metavar="DIST",
                     help="输入产物目录（各含 apelock_manifest.json，"
                          "或目录名可猜出构建版本如 dist38/py313）")
    p12.add_argument("-o", "--output", default="release", metavar="DIR",
                     help="输出释放目录（默认 release）")
    p12.add_argument("--launcher", action="store_true",
                     help="生成 run.py 分派器（按当前解释器 minor 选目录）")
    p12.add_argument("--entry", default="", metavar="FILE",
                     help="launcher 入口文件（相对各版本目录根，如"
                          " app_locked.py；缺省自动选取唯一同名 .py）")
    p12.add_argument("--quiet", action="store_true", help="精简输出")
    p12.add_argument("--ci", action="store_true", help="CI 模式：汇总为 JSON")
    p12.set_defaults(func=cmd_merge)

    p13 = sub.add_parser(
        "assets", help="APE-Asset 资源容器：打包/校验图像、模型、数据文件"
                       "（与许可证同信任根，逐文件加密+完整性校验）")
    p13.add_argument("action", choices=("pack", "verify", "info",
                                        "delta", "apply-delta",
                                        "watermark"),
                     help="pack=打包目录 verify=全量完整性校验 "
                          "info=只读清单（不解锁密文）"
                          " delta=对比 --base 旧容器打增量包"
                          " apply-delta=旧容器 + --delta 增量合并新全量包")
    p13.add_argument("input", metavar="DIR|BUNDLE",
                     help="pack|delta: 资源目录 / verify|info|apply-delta:"
                          " 容器文件")
    p13.add_argument("--base", default="", metavar="BUNDLE",
                     help="delta: 旧容器（增量对比基底，必选）")
    p13.add_argument("--delta", default="", metavar="BUNDLE",
                     help="apply-delta: 增量容器（必选）")
    p13.add_argument("-o", "--output", default="assets.ape", metavar="FILE",
                     help="输出容器（默认 assets.ape，pack/delta/apply-delta）")
    p13.add_argument("--bind", default="", metavar="FP",
                     help="绑定机器指纹（与 --bind/-license 同源；缺省不绑定）")
    p13.add_argument("--outer-key", default="", metavar="HEX",
                     help="外部密钥 64 位 hex（32 字节，与 --outer-key 同源）")
    p13.add_argument("--outer-key-env", default="", metavar="NAME",
                     help="从环境变量读外部密钥（64 位 hex；优先级低于"
                          " --outer-key，避免密钥上命令行/进 CI 日志）")
    p13.add_argument("--code-seed", default="", metavar="HEX|@FILE",
                     help="代码侧资产种子（v1.2）：64 位 hex 或 @种子文件；"
                          "与 pack --asset-seed-file 配对——资源只能被"
                          "持有该种子的被保护代码解锁")
    p13.add_argument("--exclude", action="append", default=[],
                     metavar="PAT",
                     help="排除规则（可重复）：目录前缀 .git/ 、glob *.pyc、"
                          "精确路径")
    p13.add_argument("--chunk-size", type=int, default=0, metavar="MB",
                     help="v2 分块加密块大小 MB（大模型流式/随机访问；"
                          "缺省 0=整文件单块 v1）")
    p13.add_argument("--compress", action="store_true",
                     help="文本/JSON 类资源 zlib 压缩后再加密（收益<10%%不压）")
    p13.add_argument("--allow-unbound", dest="allow_unbound",
                     action="store_true",
                     help="v1.11.38：允许打包未绑定资源（默认拒绝——"
                          "无绑定可被离线解密）")
    p13.add_argument("--name", default="", metavar="NAME",
                     help="watermark: 目标资源名")
    p13.add_argument("--watermark-key", default="", metavar="KEY",
                     help="watermark: 嵌入密钥（任意字符串）")
    p13.add_argument("--fast", action="store_true",
                     help="verify 采样快速校验（不解压不拼明文，秒级）")
    p13.add_argument("--samples", type=int, default=2, metavar="N",
                     help="verify --fast 每文件采样块数（默认 2）")
    p13.add_argument("--chunk-compress", action="store_true",
                     help="v1.11.6：逐块独立压缩（随机访问与压缩兼得；"
                          "压缩文件也可参与块级增量）")
    p13.add_argument("--target", default="desktop",
                     choices=("desktop", "python", "k230"),
                     help="S7 资源目标 profile：desktop=桌面全功能（默认，"
                          "绑定自动升级 v3 加密清单）；python=Python 适配器；"
                          "k230=MCU 子集（强制 APEASSET1，不支持分块/压缩）")
    p13.set_defaults(func=cmd_assets)

    register_v2(sub)

    return ap


def main(argv=None) -> int:
    # Windows 默认 GBK 控制台无法输出 emoji；统一切到 UTF-8，失败则忽略
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:           # noqa: BLE001
            pass
    ap = build_parser()
    raw_argv = list(argv) if argv is not None else list(sys.argv[1:])
    # S3.3：透传路由（REMAINDER）在子解析器里吞不掉**首位**形如 --opt 的
    # token（argparse 已知行为）——改用 parse_known_args，多余参数交给
    # 标记了 accepts_extras 的路由 handler；其余命令保持旧行为
    # （未知参数 → usage error 2）。
    args, extra = ap.parse_known_args(argv)
    # 透传路由需要**原始 token 序**（argparse 的 extras 会被重排）：
    args._raw_argv = list(argv) if argv is not None else sys.argv[1:]
    args._extra = list(extra)
    func = getattr(args, "func", None)
    if extra:
        if getattr(func, "accepts_extras", False):
            args.rem = list(getattr(args, "rem", []) or []) + list(extra)
        else:
            ap.error("unrecognized arguments: %s" % " ".join(extra))
    # S3.4：旧命令 stderr 弃用提示（APELOCK_NO_DEPRECATION=1 关闭）
    from apelock.cli_pkg.compat import warn_if_legacy
    warn_if_legacy(getattr(args, "cmd", ""))

    # 公开客户端包不含在线服务端/Web 管理端：给出明确降级提示
    from apelock.cli_pkg._server_notice import (
        SERVER_ONLY_COMMANDS, SERVER_ONLY_LICENSE_SUBS,
        host_available, server_only_notice,
    )
    cmd_name = getattr(args, "cmd", "")
    lic_sub = getattr(args, "license_cmd", "")
    if cmd_name in SERVER_ONLY_COMMANDS:
        return server_only_notice(cmd_name)
    if cmd_name == "license" and lic_sub in SERVER_ONLY_LICENSE_SUBS:
        return server_only_notice("license " + lic_sub)

    # P4：CLI 核心命令改为薄客户端（经 Service Host `cli.run` 执行兼容
    # 通道；APELOCK_CLI_LOCAL=1 或 Host 未随包分发时回到进程内执行）。
    from apelock.cli_pkg.parser_v2 import CORE_COMMANDS
    if (cmd_name in CORE_COMMANDS
            and not os.environ.get("APELOCK_CLI_LOCAL")
            and not getattr(func, "is_usage_only", False)
            and host_available()):
        from apelock.cli_pkg._service_cmd import route_core_via_host
        rc = route_core_via_host(args, raw_argv)
        if rc is not None:
            return rc
    # P5：默认路径不挂任何 hook（零开销）；--profile 只在构建进程内生效。
    from contextlib import ExitStack
    ctx = ExitStack()
    if getattr(args, "profile", ""):
        from apelock.build_profile import FunctionProfiler
        ctx = FunctionProfiler(args.profile)
    try:
        with ctx:
            return args.func(args)
    except KeyboardInterrupt:
        print("\n已中止")
        return 130
    except Exception as e:                      # noqa: BLE001
        # v1.11.3：CI 友好的结构化错误（APELOCK_ERROR_JSON=1）
        if os.environ.get("APELOCK_ERROR_JSON"):
            from apelock.error_codes import classify_error, error_json
            code = classify_error(str(e))
            print(error_json(code, str(e)))
            return int(code)
        raise




if __name__ == "__main__":
    sys.exit(main())
