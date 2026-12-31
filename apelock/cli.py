# -*- coding: utf-8 -*-
"""
ApeLock 猿锁 · 命令行界面（v1.11.10 起为兼容 shim）。
====================================================================
实现已拆分到 apelock/cli_pkg/ 包（每子命令一模块）。本文件保留
全部公开符号的 re-export，保证 `from apelock.cli import main`、
`python -m apelock.cli` 等既有用法不变。

拆分结构：
    cli_pkg/_common.py       共享 helpers + Options 构造
    cli_pkg/_lock_pack.py    cmd_lock / cmd_pack
    cli_pkg/_dir_cmd.py      cmd_dir（批量 + worker）
    cli_pkg/_merge_lic.py    cmd_merge / genkeys / sign / fingerprint
    cli_pkg/_native_pkg.py   cmd_native / package / gui / build_runtime / webui
    cli_pkg/_small_cmds.py   smoke / doctor / licgate / harden
    cli_pkg/_main_parser.py  main() + argparse 树
    cli_pkg/_assets_cmd.py   assets / vm-coverage / init / deliver-check / watermark
"""

# 原始文档字符串（help 用）
"""
ApeLock 猿锁 · 命令行界面（v1.1.0）
====================================
用法：

    apelock pack <input> [-o output] [选项]            # Python/Java/C#
    apelock packplan <项目> [--emit-bat FILE]         # 依赖扫描+参数+构建脚本（零门槛）
    apelock easy-pack <项目> [--dry-run]              # 一键打包：扫描→参数→Nuitka→冒烟
    apelock dir  <srcdir> [-d outdir] [选项]          # 批量（可混合语言）
    apelock genkeys [-d 目录]                          # 生成 Ed25519 密钥对
    apelock sign --key private.pem [参数] -o tool.lic  # 签发许可证
    apelock fingerprint                                # 打印本机指纹
    apelock doctor                                     # 环境自检 / 版本矩阵
    apelock harden app.jar --tool proguard --dry-run   # Java/C# 编译后加固
    apelock --version

多语言：
    --lang auto|python|java|csharp   默认按扩展名自动识别
    Java/C# 为源码级混淆（注释剥离 + 字符串加密 + 保守局部重命名），
    不支持 --rt c / --license / --expiry / --bind 等 Python 加载器门禁。

混淆常用选项：
    --rounds N      PRF 加壳轮数（默认 2，aes 模式忽略）
    --cipher prf|aes  加密算法（默认 prf 纯标准库；aes 需运行端装 cryptography）
    --strings       启用字符串常量加密
    --rename        启用保守本地变量重命名
    --rename-params Java/C# 同时重命名方法参数（默认关闭）
    --expiry 日期   有效期 YYYY-MM-DD
    --bind 指纹     机器绑定（用 fingerprint 子命令获取）
    --license 公钥.pem  启用 Ed25519 许可证校验（配合 sign 子命令签发 .lic）
    --anti-debug    运行时检测调试器
    --no-verify     跳过构建后的自验证
"""

# ---- re-export 全部公开符号（兼容面）----
from apelock.cli_pkg._common import *  # noqa: F401,F403
from apelock.cli_pkg._common import (  # noqa: F401
    replace_opts, _common_args, _read_outer_key, _read_revoke,
    _reject_rft_only, _opts_from_args, _read_bind_data,
    _load_plugins_cfg, _load_protect_cfg, _read_asset_seed,
    _python_only_flags, _reject_python_only, _default_output,
    _for_lang, _lang_exts, _print_warnings, _print_result,
    _dir_verify, _print_verify, _verify_and_report, _dir_worker,
    _TraceNote, _write_trace_file,
)
from apelock.cli_pkg._lock_pack import cmd_lock, cmd_pack  # noqa: F401
from apelock.cli_pkg._dir_cmd import cmd_dir  # noqa: F401
from apelock.cli_pkg._merge_lic import (  # noqa: F401
    cmd_merge, cmd_genkeys, cmd_sign, cmd_fingerprint)
from apelock.cli_pkg._sign_exe import cmd_sign_exe  # noqa: F401
from apelock.cli_pkg._native_pkg import (  # noqa: F401
    cmd_native, cmd_package, cmd_gui)
from apelock.cli_pkg._native_pkg import (  # noqa: F401
    _reject_native_options, _collect_gate_flags)
from apelock.cli_pkg._small_cmds import (  # noqa: F401
    cmd_smoke, cmd_doctor, cmd_licgate, cmd_harden, cmd_build_runtime,
    cmd_webui, cmd_licserver, cmd_center, _harden_lang)
from apelock.cli_pkg._assets_cmd import (  # noqa: F401
    cmd_assets, _asset_keys, cmd_vm_coverage, cmd_init,
    cmd_deliver_check, cmd_watermark, _INIT_TOML)
from apelock.cli_pkg._packplan_cmd import cmd_packplan  # noqa: F401
from apelock.cli_pkg._easy_pack_cmd import cmd_easy_pack  # noqa: F401
from apelock.cli_pkg._main_parser import main  # noqa: F401

if __name__ == "__main__":
    sys.exit(main())
