# -*- coding: utf-8 -*-
"""
ApeLock 猿锁 · 命令行界面（v1.1.0）
====================================
用法：

    apelock pack <input> [-o output] [选项]            # Python/Java/C#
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

import argparse
import os
import sys
from apelock.dataclasses_compat import replace as _dc_replace
from apelock.i18n import t as _t          # v1.11.4：APELOCK_LANG=en

from apelock.core import (Options, obfuscate_source, read_source,
                          resolve_language)  # noqa: F401 (re-export)
from apelock.langs import detect_language, language_extensions  # noqa: F401
from apelock.modulehooks import discover_hooks_dir  # noqa: F401
from apelock.packer import VERSION
from apelock.verify import verify_clike_output, verify_output
import io  # noqa: F401  (watermark/ast 用)
import json  # noqa: F401
import random  # noqa: F401
import tempfile  # noqa: F401
import zipfile  # noqa: F401
import runpy  # noqa: F401
import shutil  # noqa: F401
import subprocess  # noqa: F401
import time  # noqa: F401
import hashlib  # noqa: F401
import base64  # noqa: F401
import importlib  # noqa: F401
import multiprocessing  # noqa: F401
from concurrent.futures import as_completed  # noqa: F401
from concurrent.futures import ProcessPoolExecutor  # noqa: F401


def replace_opts(opts: Options, **kw) -> Options:
    """复制 Options 并覆盖若干字段（dir 模式逐文件注入符号表用）。"""
    return _dc_replace(opts, **kw)


def add_lic_version_arg(p: argparse.ArgumentParser) -> None:
    """S6：许可证签发格式版本（D4：S6.3 起默认 4，可显式回退 3）。"""
    p.add_argument("--lic-version", type=int, choices=[3, 4], default=4,
                   dest="lic_version",
                   help="许可证格式版本（默认 4=LIC4；3=回退旧 v3，兼容旧验证端）")


def _pack_format_args(p: argparse.ArgumentParser) -> None:
    """v1.11.59：pack 的输出格式选项（--format bin/py / --onefile）。

    抽到公共模块，避免继续扩大 _main_parser.py（体量棘轮门禁）。
    默认 bin（用户拍板）；APELOCK_PACK_FORMAT 供 CI/测试显式切 py 逃生舱，
    不改变产品 CLI 默认行为。
    """
    _fmt_default = os.environ.get("APELOCK_PACK_FORMAT", "bin")
    if _fmt_default not in ("py", "bin"):
        _fmt_default = "bin"
    p.add_argument("--format", choices=["py", "bin"], default=_fmt_default,
                   help="输出格式（默认 bin：--rt c 时用内置 Nuitka 编译为"
                        "原生 EXE；py=旧链路 .py 存根 + apelock_runtime/）")
    p.add_argument("--onefile", action="store_true", default=True,
                   help="bin 模式产物为单文件 EXE（默认；内嵌 apelock_runtime）")
    p.add_argument("--no-onefile", dest="onefile", action="store_false",
                   help="bin 模式改为目录分发（EXE + 同目录 apelock_runtime/）")


def _common_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--lang", choices=["auto", "python", "java", "csharp"],
                   default="auto",
                   help="源码语言（默认按扩展名自动识别）")
    p.add_argument("--rounds", type=int, default=2,
                   help="PRF 加壳轮数（默认 2；仅 Python）")
    p.add_argument("--cipher", choices=["prf", "aes"], default="prf",
                   help="加密算法：prf=标准库流加密（默认），aes=AES-256-GCM（仅 Python）")
    p.add_argument("--strings", dest="strings", action="store_true",
                   help="启用字符串常量加密（替换+独立解码器）")
    p.add_argument("--clike-arith", dest="clike_arith", action="store_true",
                   help="Java/C#：AST 级整数常量算术混淆（源码级，非字节码加密）")
    p.add_argument("--clike-flatten", dest="clike_flatten", action="store_true",
                   help="Java/C#：保守 if/else 链状态机平坦化（源码级，非虚拟化）")
    p.add_argument("--bind-data", default="", metavar="PATH",
                   help="v1.11.9：绑定到数据文件（内容 SHA256 参与密钥派生；"
                        "运行端需同路径文件）")
    p.add_argument("--bcc-functions", default="", metavar="NAMES",
                   help="v1.11.9 BCC：函数级 C 编译（逗号分隔函数名；"
                        "auto/* = 自动选择全部可提取函数；"
                        "Nuitka --module 编译为 .pyd）")
    p.add_argument("--obf-mode", choices=["fast", "default", "strong", "arith"],
                   default="default",
                   help="v1.11.9：混淆强度（PRF 轮数 fast=1/default=2/strong=4）；"
                        "arith=整数常量算术混淆（AST 级，+PRF 2 轮；仅 Python）")
    p.add_argument("--obf-code", type=int, choices=[0, 1, 2], default=1,
                   metavar="{0,1,2}",
                   help="代码混淆级别（默认 1）：0/1=现行字节码加壳；"
                        "2=属性链改写（obj.attr → getattr/setattr + 加密"
                        "属性名；仅 Python）")
    p.add_argument("--wrap-mode", dest="wrap_mode", action="store_true",
                   help="v1.11.18 反 trace 包裹层：净化未捕获异常栈，隐藏"
                        "加载器路径与 <apelock*> 内部帧（仅 Python；不是"
                        " anti-debug，不阻止调试器附着）")
    p.add_argument("--runtime-patch", default="", metavar="FILE",
                   help="v1.11.18 运行期补丁点：构建期读入 FILE（可信源码），"
                        "载荷启动时在 dyn 运行时之后执行一次，可包装"
                        " _apDyn/_apDk/_apKs/_apRf 等（仅 Python）")
    p.add_argument("--hooks-dir", default="", metavar="DIR",
                   help="v1.11.72 按模块脚本补丁目录（默认自动发现项目根的 "
                        ".hooks/；也可设 APELOCK_HOOKS_DIR）。"
                        "pkg/card.py 匹配 DIR/pkg.card.py 或 DIR/pkg/card.py；"
                        "只注入对应模块（仅 Python）")
    p.add_argument("--jit", action="store_true",
                   help="兼容占位：当前版本不生成 JIT 机器码，构建时告警；"
                        "性能需求请用 --bcc-functions 或 --vm")
    p.add_argument("--mix-str", dest="mix_str", action="store_true",
                   help="v1.11.7 Mix String：字符串拆散为 XOR bytes 内联"
                        "（优先于 --strings；marshal/strings 无明文残留）")
    p.add_argument("--strings-include", default="", metavar="REGEX",
                   help="只加密匹配的字符串常量（仅 Python）")
    p.add_argument("--strings-exclude", default="", metavar="REGEX",
                   help="不加密匹配的字符串常量（仅 Python，优先于 include）")
    p.add_argument("--strings-min-len", type=int, default=1, metavar="N",
                   help="最短加密长度（默认 1；仅 Python）")
    p.add_argument("--rename", action="store_true", help="启用保守本地变量重命名")
    p.add_argument("--rename-params", action="store_true",
                   help="Java/C# 同时重命名方法参数（默认关闭：避免命名参数/框架绑定失效）")
    p.add_argument("--expiry", default="", metavar="DATE", help="有效期（仅 Python）："
                   "YYYY-MM-DD，或相对天数 30 / +30 / .30 / 30d")
    p.add_argument("--bind", default="", metavar="指纹", help="绑定机器指纹（仅 Python）")
    p.add_argument("--license", default="", metavar="公钥.pem",
                   help="启用许可证校验（仅 Python）")
    p.add_argument("--lic-name", default="", metavar="NAME",
                   help="许可证文件名（默认 <产物名>.lic；仅 Python）")
    p.add_argument("--customer", default="", metavar="NAME",
                   help="v1.11.21 按客户派生密钥：不同客户的同源码产物"
                        "密钥空间隔离（rt py 进 ctx；rt c 折入 mask）；"
                        "授权运营按客户归组签发")
    p.add_argument("--use-runtime", dest="use_runtime", default="",
                   metavar="DIR",
                   help="v1.11.21 使用预组装的 apelock_runtime 目录"
                        "（runtime-pack 产物/CI 下载件），构建机不再需要"
                        "本地编译 C 运行时（--rt c 时复制到产物目录）")
    p.add_argument("--platform", action="append", default=[], metavar="SPEC",
                   help="v1.11.67 目标平台（对齐 PyArmor gen --platform；"
                        "仅 --rt c）：PyArmor 标准名如 windows.x86_64 / "
                        "linux.aarch64 / darwin.arm64，旧写法如 "
                        "linux-aarch64 / win-amd64 / 3.12-win_amd64；"
                        "可重复或用逗号分隔。从运行时目录挑选匹配 ABI 并"
                        "裁剪其余，缺失则构建期 fail-closed（不做交叉编译）。"
                        "用 `apelock list-platforms` 查看可识别名")
    p.add_argument("--runtime-name", dest="runtime_name", default="",
                   metavar="NAME",
                   help="运行包名（默认 apelock_runtime）。改掉可去除"
                        "最省事的识别特征（grep apelock_runtime）；须为合法包名，"
                        "且不得与已安装模块同名。产物目录与存根 import 同步改名")
    p.add_argument("--lic-wrap", dest="lic_wrap", action="store_true",
                   help="v1.11.15 授权信封：构建时不绑定机器，载荷密钥含"
                        "盐派生因子（不进产物）；交付后 ops issue --bind FP"
                        " --salt salt.bin 逐机签发 .lic（编译后一机一码，"
                        "加密级绑定；需 --license）")
    class _StoreExplicit(argparse.Action):
        """记录用户显式传入的选项（默认值不算）。

        供 --rft-only / native 等冲突检查区分"用户明确传了 --rt c"与
        "--rt c 只是默认值"——默认值不应触发互斥报错（v1.11.28）。
        """

        def __call__(self, parser, namespace, values, option_string=None):
            setattr(namespace, self.dest, values)
            explicit = getattr(namespace, "_explicit", None)
            if explicit is None:
                explicit = set()
                namespace._explicit = explicit
            explicit.add(self.dest)

    p.add_argument("--rt", choices=["py", "c"], default="c",
                   action=_StoreExplicit,
                   help="v1.11.28 默认 c=C 运行时（解密在签名原生代码内，"
                        "硬保护）；py=纯 Python（防篡改能力弱，需明示选择）")
    p.add_argument("--payload-mode", default="compact",
                   choices=["compact", "legacy"], dest="payload_mode",
                   help="v1.11.30 载荷格式：compact=lzma+轮间免b64+b85"
                        "（默认，体积约省一半）；legacy=zlib+全b64"
                        "（仅目标机使用旧版 C 运行时时需要）")
    p.add_argument("--allow-unsigned-runtime", dest="allow_unsigned_runtime",
                    action="store_true",
                    help="v1.11.34 P1-6：允许用未签名 C 运行时打包"
                         "（默认拒绝——无签名运行时可被整包替换绕过原生门禁）")
    p.add_argument("--salt", default="", metavar="PATH",
                   help="C 运行时 salt.bin 路径（仅 Python）")
    p.add_argument("--keep-docs", action="store_true",
                   help="Python 保留 docstring/assert；Java/C# 保留注释")
    p.add_argument("--keep-annotations", action="store_true",
                   help="v1.11.28 保留函数签名类型注解（默认剥离，降低"
                        "dump 后还原可读性）")
    p.add_argument("--hook-check-interval", dest="hook_check_interval",
                   type=int, default=0, metavar="SEC",
                   help="v1.11.28 周期反 hook 复检间隔秒数（0=随 "
                        "--lic-check-interval；反 hook 从一次性变持续）")
    p.add_argument("--outer-key-url", dest="outer_key_url", default="",
                   metavar="URL",
                   help="v1.11.28 外部密钥在线下发 URL（https；运行端每次"
                        "启动拉取，离线/失败拒绝运行，授权机器无法离线"
                        "重推导密钥；与 --outer-key 互斥）")
    p.add_argument("--high-security", dest="high_security", action="store_true",
                   help="v1.11.55 高安全档（反破解 P0-1）：禁用 --outer-key/"
                        "--outer-key-file 本地密钥分支，强制 --outer-key-url "
                        "+ Ed25519 短期票据（绑机器指纹/TTL/可撤销）；"
                        "必须同时给 --ticket-pub（32B 裸公钥 hex）。"
                        "攻击者拷走产物到未授权机器无法解密。")
    p.add_argument("--ticket-pub", dest="ticket_pub", default="", metavar="HEX",
                   help="v1.11.55：票据验签公钥（64 位 hex 裸公钥；与票据服务端"
                        "签名私钥配对）。--high-security 必填；公钥可随产物分发。")
    p.add_argument("--ticket-product", dest="ticket_product", default="",
                   metavar="NAME",
                   help="v1.11.55：票据绑定的产品标识（运行端校验票据 prd 字段；"
                        "建议填 --product 同名）")
    p.add_argument("--no-imports", action="store_true",
                   help="不保留顶层 import 明文（会破坏打包工具依赖分析；仅 Python）")
    p.add_argument("--anti-debug", action="store_true",
                   help="运行时检测调试器（仅 Python）")
    p.add_argument("--no-verify", action="store_true", help="跳过构建自验证")
    p.add_argument("--no-self-bind", dest="no_self_bind", action="store_true",
                   help="冻结/归档分发（PyInstaller、zipapp、PEX）时关闭"
                        "文件自绑定两层加壳：运行时读不到自身 .py 源文件。"
                        "package 命令自动设置；手工冻结 locked .py 时需显式指定")
    # ---- 加固项（v0.4.0+）----
    p.add_argument("--keybind", action="store_true",
                   help="【加固2/3】载荷与字符串密钥绑定机器指纹（仅 Python，须同时 --bind）")
    p.add_argument("--no-anti-hook", action="store_true",
                   help="【加固4】关闭运行环境完整性检测（默认开启；仅 Python）")
    p.add_argument("--rename-global", action="store_true",
                   help="【加固5】跨模块符号重命名（仅 Python，dir 模式）")
    p.add_argument("--rft", action="store_true",
                   help="启用完整项目级 RFT（模块/方法/类属性/__all__；仅 Python dir）")
    p.add_argument("--rft-methods", action="store_true",
                   help="RFT 同时重命名安全的方法（仅 Python dir）")
    p.add_argument("--rft-attributes", action="store_true",
                   help="RFT 同时重命名安全的类属性（仅 Python dir）")
    p.add_argument("--rft-all", action="store_true",
                   help="重命名 __all__ 中导出的名字，并展开 * 导入别名（仅 Python dir）")
    p.add_argument("--rft-exclude", action="append", default=[], metavar="REGEX",
                   help="不参与 RFT 的名字/正则（可重复）")
    p.add_argument("--flatten", action="store_true",
                   help="控制流平坦化（函数级状态机；仅 Python）")
    p.add_argument("--flatten-min-blocks", type=int, default=2, metavar="N",
                   help="至少 N 个基本块才平坦化（默认 2）")
    p.add_argument("--assert-call", action="store_true",
                   help="函数代码令牌断言（发现运行时替换；仅 Python）")
    p.add_argument("--assert-import", action="store_true",
                   help="项目模块只允许从锁定目录导入（仅 Python dir）")
    p.add_argument("--private", action="store_true",
                   help="清理加载器内部变量并隐藏 dir() 私有名（仅 Python）")
    p.add_argument("--restrict", action="store_true",
                   help="严格模式 = assert-call + assert-import + private（仅 Python）")
    p.add_argument("--anti-dump", action="store_true",
                   help="解密后擦除中间缓冲（仅 Python；C 运行时也会擦除密钥）")
    p.add_argument("--vm", action="store_true",
                   help="v0.9：VM 化 dyn 白名单函数（随机化 ISA；构建端 "
                        "3.11–3.14，其中 C-VM 子集在 3.11–3.14 均可用）")
    p.add_argument("--dyn", choices=("off", "cache", "strict"), default="off",
                   help="函数级动态加解密：cache=首调解密+缓存 / "
                        "strict=每次调用解密+用后擦除（条目加密基于 PRF 层，"
                        "要求 --cipher prf；rt py 与 rt c 均支持，C 运行时"
                        "负责载荷解密/门禁）")
    p.add_argument("--lic-check-interval", type=int, default=0, metavar="SEC",
                   help="周期验权间隔秒数（0=关闭；需 --license，仅 --rt py；"
                        "运行中重校验有效期/绑定并检测许可证文件被更换）")
    p.add_argument("--java-release", default="", metavar="VER",
                   help="Java 编译自验证传给 javac 的 --release 版本（如 11）")
    p.add_argument("--protect-config", default="", metavar="TOML",
                   help="函数保护清单 apelock.toml（[protect.dyn/vm/flatten] "
                        "include/exclude/require；默认自构建文件向上查找）")
    p.add_argument("--asset-seed-file", default="", metavar="PATH",
                   help="v1.2 资源保护：生成/读取 32B 代码侧资产种子（加密进"
                        "载荷；资源容器用 --code-seed @该文件 打包后，只能被"
                        "本产物解锁）")
    p.add_argument("--proc-mitigation", action="store_true",
                   help="v1.8：进程缓解策略（Windows 禁传统扩展点 DLL 注入面；"
                        "用户态，非驱动级）")
    p.add_argument("--smoke", type=float, default=0.0, metavar="SEC",
                   help="构建后冒烟：启动产物 SEC 秒（存活或 rc=0 通过）；"
                        "0=关闭")
    p.add_argument("--msg-lang", choices=["zh", "en"], default="zh",
                   help="v1.11 L16：加载器门禁拒绝消息语言（zh=中文默认 /"
                        " en=英文；退出码不变）")
    p.add_argument("--anti-vm", action="store_true",
                   help="拒绝在常见虚拟机/沙箱中运行（仅 Python；可能误报）")
    p.add_argument("--fp-components", default="base", metavar="LIST",
                   help="机器指纹组件：base,disk,ip,domain（默认 base）")
    p.add_argument("--time-source", choices=["system", "ntp", "http"],
                   default="system", help="有效期取时来源（默认 system）")
    p.add_argument("--time-url", default="", metavar="URL",
                   help="HTTP 时间源（--time-source http）")
    p.add_argument("--time-server", default="", metavar="HOST",
                   help="NTP 服务器（--time-source ntp，默认 pool.ntp.org）")
    p.add_argument("--time-fallback", choices=["fail", "system"],
                   default="fail", help="外部时间源失败策略（默认 fail-closed）")
    p.add_argument("--outer-key", default="", metavar="PATH",
                   help="外部密钥文件（32 字节；构建后不写入产物）")
    p.add_argument("--outer-key-file", default="", metavar="NAME",
                   help="运行端读取的外部密钥文件名（默认 <产物名>.key）")
    p.add_argument("--outer-key-env", default="APELOCK_OUTER_KEY",
                   help="运行端读取外部密钥的环境变量名")
    p.add_argument("--revoke-file", default="", metavar="PATH",
                   help="吊销许可证 ID 列表（每行一个，# 注释）")
    p.add_argument("--product", default="", metavar="NAME",
                   help="许可证产品名校验（可选）")
    p.add_argument("--seed", type=int, default=None, help="随机种子（复现构建）")
    p.add_argument("--quiet", action="store_true", help="精简输出")
    p.add_argument("--ci", action="store_true",
                   help="CI 模式（非交互；输出机器可读摘要）")
    p.add_argument("--config", default="", metavar="JSON",
                   help="构建钩子配置 apelock.json（默认自动向上查找）")
    p.add_argument("--no-hooks", action="store_true",
                   help="不执行 apelock.json 中的 pre_build/post_build 钩子")
    p.add_argument("--trace", action="store_true",
                   help="生成 apelock.trace.log（构建期逐文件诊断明细）")
    p.add_argument("--rft-only", action="store_true",
                   help="只输出纯重命名源码（无加载器/无运行时/可逆），"
                        "3.9+ 构建端；与加载器选项互斥")


def _warn_license_offline_boundary(opts, quiet: bool = False) -> bool:
    """提示：没有外部密钥时，许可证门禁不是离线机密性边界。

    v1.11.33：``--rt c`` 的盐可从 pyd 恢复、``--rt py`` 的载荷可完全
    离线重加密——两者都能在无 vendor 私钥的情况下重打包并移除许可证
    门禁。只有 ``--outer-key`` / ``--outer-key-url`` 提供不随产物分发
    的密钥。这里只告警，不改变既有构建行为（兼容性）。
    """
    if quiet or not getattr(opts, "license_pub", b""):
        return False
    if (getattr(opts, "outer_key", b"")
            or getattr(opts, "outer_key_url", "")):
        return False
    print("⚠️  许可证未使用外部密钥：--rt c/--rt py 的盐与载荷密钥可从产物"
          "恢复，许可证门禁只能提高破解成本，不能离线防绕过。")
    print("    需要离线不可解密/不可重打包：加 --outer-key 或 "
          "--outer-key-url（密钥不随产物分发）。")
    return True


def _read_outer_key(path: str) -> bytes:
    if not path:
        return b""
    if not os.path.exists(path):
        raise FileNotFoundError("找不到外部密钥文件: %s" % path)
    with open(path, "rb") as f:
        data = f.read()
    if len(data) != 32:
        raise ValueError("外部密钥必须为 32 字节，当前 %d 字节" % len(data))
    return data


def _fetch_outer_key_url(url: str) -> bytes:
    """v1.11.28：构建端从 URL 拉取外部密钥（32B；hex 或裸字节均可）。

    强制 https://——HTTP 会把密钥暴露给链路中间人。运行端同一 URL 每次
    启动重新拉取（见 packer.build_loader / rt.build_cstub）。
    """
    if not url.startswith("https://"):
        raise ValueError(
            "--outer-key-url 仅支持 https://（明文 HTTP 会向链路泄露密钥）")
    import urllib.request
    try:
        raw = urllib.request.urlopen(url, timeout=15).read(4096)
    except Exception as e:
        raise RuntimeError("外部密钥在线拉取失败（%s）: %s" % (url, e))
    try:
        key = bytes.fromhex(raw.decode("ascii").strip())
    except Exception:
        key = raw.strip()
    if len(key) != 32:
        raise ValueError(
            "外部密钥必须为 32 字节，URL 返回 %d 字节" % len(key))
    return key


def _read_revoke(path: str):
    if not path:
        return ()
    if not os.path.exists(path):
        raise FileNotFoundError("找不到吊销列表: %s" % path)
    out = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                out.append(line)
    return tuple(dict.fromkeys(out))


_RFT_ONLY_FORBIDDEN = (
    # 加载器/门禁类（rft-only 产物没有加载器，运行时选项无从生效）
    # 注：--rt 单独处理——rt c 现为默认值，只有显式传入才算冲突
    ("cipher", "--cipher", lambda v: v != "prf"),
    ("license", "--license", bool),
    ("lic_name", "--lic-name", bool),
    ("expiry", "--expiry", bool),
    ("bind", "--bind", bool),
    ("keybind", "--keybind", bool),
    ("salt", "--salt", bool),
    ("outer_key", "--outer-key", bool),
    ("outer_key_file", "--outer-key-file", bool),
    ("outer_key_url", "--outer-key-url", bool),
    ("hook_check_interval", "--hook-check-interval", lambda v: bool(int(v or 0))),
    ("revoke_file", "--revoke-file", bool),
    ("product", "--product", bool),
    ("time_source", "--time-source", lambda v: v != "system"),
    ("anti_debug", "--anti-debug", bool),
    ("anti_dump", "--anti-dump", bool),
    ("anti_vm", "--anti-vm", bool),
    ("private", "--private", bool),
    ("restrict", "--restrict", bool),
    # 变换类（rft-only 定位是"只改名"）
    ("strings", "--strings", bool),
    ("mix_str", "--mix-str", bool),
    ("obf_code", "--obf-code 2", lambda v: int(v or 1) >= 2),
    ("obf_mode", "--obf-mode arith", lambda v: v == "arith"),
    ("wrap_mode", "--wrap-mode", bool),
    ("runtime_patch", "--runtime-patch", bool),
    ("flatten", "--flatten", bool),
    ("assert_call", "--assert-call", bool),
    ("assert_import", "--assert-import", bool),
    ("jit", "--jit", bool),
)


def _reject_rft_only(args) -> None:
    """--rft-only 与加载器/加密选项互斥：显式报错，不静默降级。"""
    if not getattr(args, "rft_only", False):
        return
    bad = []
    for attr, flag, test in _RFT_ONLY_FORBIDDEN:
        try:
            value = getattr(args, attr)
        except AttributeError:
            continue
        if value is None:
            continue
        try:
            if test(value):
                bad.append(flag)
        except Exception:       # noqa: BLE001
            continue
    if (getattr(args, "rt", "c") == "c"
            and "rt" in getattr(args, "_explicit", ())):
        bad.append("--rt c")
    if getattr(args, "native_modules", None):
        bad.append("--native-modules")
    if bad:
        raise ValueError(
            "--rft-only 的产物是纯重命名源码（无加载器/无运行时），这些选项无法生效：%s；"
            "要完整保护请去掉 --rft-only。" % "、".join(bad))


def _normalize_expiry(raw):
    """规范化有效期：相对天数（``30`` / ``+30`` / ``.30`` / ``30d``）→ 具体日期。

    v1.11.67：对齐 PyArmor ``gen -e 30``（相对天数）的写法；同时把**格式
    校验**前移到构建期。此前 ``--expiry 2026-13-45`` 这类笔误会一路走到
    端机才被 C 运行时的 ``ymd_to_epoch`` 拒绝（虽然也是 fail-closed，但
    报错点离病因太远，且 Py 加载器与 C 运行时的拒绝时机不一致）。

    v1.11.68：补 ``.30`` 写法。PyArmor 文档里 ``-e`` 只写了「数字 = 天数」
    和 ``YYYY-MM-DD``，但它自己的示例（``pyarmor gen -e .30``、
    ``gen runtime -e .10``）用的是**点号前缀**——用户会照着抄。这个写法
    此前会被当成日期解析失败而报错，属于"文档没写但产品在用"的兼容缺口。
    """
    import datetime as _dt
    import re as _re

    s = str(raw or "").strip()
    if not s:
        return ""
    m = _re.fullmatch(r"[+.]?(\d{1,4})\s*[dD]?", s)
    if m:
        return (_dt.date.today()
                + _dt.timedelta(days=int(m.group(1)))).isoformat()
    try:
        return _dt.date(*[int(x) for x in s.split("-")]).isoformat()
    except (TypeError, ValueError):
        raise ValueError(
            "--expiry 格式错误：%r —— 支持 YYYY-MM-DD 或相对天数"
            "（如 30 / +7d / .30 表示今天起 N 天）" % (s,))


def _normalize_runtime_name(raw):
    """校验并规范化 ``--runtime-name``（运行包名，去指纹用）。

    v1.11.69：固定包名 ``apelock_runtime`` 是最省事的识别特征——攻击者
    ``grep -r apelock_runtime`` 就能确认产物出自 ApeLock。允许改名后，
    这一步至少不再是"一条命令"的成本。

    校验是 **fail-closed** 的，因为改错的后果很难在事后看出来：
    * 必须是合法 Python 包名（存根里是 ``from <name> import apelockrt``，
      非法标识符会让产物语法错误）；
    * 不能与已安装模块同名——否则存根 import 到别人的包，运行端
      报的是「缺少运行包」，与真实病因（重名）差得很远。
    """
    import re as _re

    s = str(raw or "").strip()
    if not s:
        return "apelock_runtime"
    if not _re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", s):
        raise ValueError(
            "--runtime-name 必须是合法 Python 包名（字母/下划线开头，"
            "只含字母数字下划线）：%r" % (s,))
    if s != "apelock_runtime":
        import importlib.util
        try:
            _spec = importlib.util.find_spec(s)
        except (ImportError, ValueError, AttributeError):
            _spec = None
        if _spec is not None:
            raise ValueError(
                "--runtime-name %r 与已安装模块同名——存根会 import 到别人的包，"
                "运行端只会报「缺少运行包」。请换一个不冲突的名字" % (s,))
    return s


def _platform_specs(args):
    """把 ``--platform``（可重复/逗号分隔）规整成列表。"""
    out = []
    for raw in (getattr(args, "platform", None) or []):
        out.extend(x.strip() for x in str(raw).split(",") if x.strip())
    return out


def _opts_from_args(args, defer_salt: bool = False) -> Options:
    _reject_rft_only(args)
    # v1.11.67：--platform 只对「带原生运行时」的产物有意义。--rt py 是纯
    # Python 加载器，--rft-only 连加载器都没有——两者静默忽略该选项会让
    # 用户以为已按目标平台裁剪，实际什么也没发生，故 fail-closed。
    _plats = _platform_specs(args)
    if _plats:
        if getattr(args, "rt", "c") == "py":
            raise ValueError(
                "--platform 仅对 --rt c 有意义：--rt py 产物是纯 Python 加载器，"
                "不含原生运行时（去掉 --rt py，或去掉 --platform）")
        if getattr(args, "rft_only", False):
            raise ValueError(
                "--platform 与 --rft-only 互斥：--rft-only 产物没有运行时")
    try:
        _bind_data_hash, _bind_data_path = _read_bind_data(
            getattr(args, "bind_data", ""))
    except ValueError:
        raise
    lic_pub = b""
    if getattr(args, "license", ""):
        from apelock.license import load_public_key_raw
        lic_pub = load_public_key_raw(args.license)
    salt = b""
    rt_dir = ""
    lang = getattr(args, "lang", "auto")
    if (getattr(args, "rt", "c") == "c"
            and lang not in ("java", "csharp") and not defer_salt):
        from apelock.rt import find_salt, load_salt_auto
        salt_path = getattr(args, "salt", "")
        use_rt = getattr(args, "use_runtime", "")
        # v1.11.58：--use-runtime 目录自带 salt.bin 时优先用它。
        # 否则会退回 cwd 的其它运行时盐，导致载荷与 C 运行时密钥不一致
        # （构建成功、端机解密失败）。
        if not salt_path and use_rt:
            cand = os.path.join(use_rt, "salt.bin")
            if os.path.isfile(cand):
                salt_path = cand
        salt = load_salt_auto(salt_path)
        try:
            rt_dir = os.path.dirname(os.path.abspath(
                find_salt(salt_path)))
        except (FileNotFoundError, OSError):
            rt_dir = ""
    if getattr(args, "use_runtime", ""):
        rt_dir = os.path.abspath(args.use_runtime)
    from apelock.fingerprint import parse_components
    fp_components = ",".join(parse_components(
        getattr(args, "fp_components", "base")))
    rft = bool(getattr(args, "rft", False))
    restrict = bool(getattr(args, "restrict", False))
    rename_global = bool(getattr(args, "rename_global", False) or rft
                         or getattr(args, "rft_methods", False)
                         or getattr(args, "rft_attributes", False))
    outer_key_url = str(getattr(args, "outer_key_url", "") or "")
    high_security = bool(getattr(args, "high_security", False))
    ticket_pub_hex = str(getattr(args, "ticket_pub", "") or "").strip()
    ticket_product = str(getattr(args, "ticket_product", "") or "")
    _ticket_pub_bytes = b""
    outer_key_path = str(getattr(args, "outer_key", "") or "")
    outer_key_file = str(getattr(args, "outer_key_file", "") or "")

    # ---- v1.11.55 高安全档强制（反破解 P0-1，fail-closed）----
    # 关键：先于文件读取判断，避免用--outer-key路径在高安全档触发 FileNotFoundError
    # 而不是明确的策略拒绝（fail-closed 语义必须清晰）。
    if high_security:
        if outer_key_path or outer_key_file:
            raise ValueError(
                "--high-security 禁用 --outer-key/--outer-key-file 本地密钥"
                "分支（同机文件会被 root 一次性窃取，见破解复盘）；"
                "请改用 --outer-key-url 短期票据")
        if not outer_key_url:
            raise ValueError("--high-security 必须提供 --outer-key-url（短期票据端点）")
        if not ticket_pub_hex:
            raise ValueError("--high-security 必须提供 --ticket-pub（票据验签公钥 hex）")
        from apelock.keyticket import fetch_key, ticket_pub_from_hex
        _ticket_pub_bytes = ticket_pub_from_hex(ticket_pub_hex)
        outer_key = fetch_key(outer_key_url, pub32=_ticket_pub_bytes,
                              product=ticket_product)
    else:
        if outer_key_url and outer_key_path:
            raise ValueError("--outer-key-url 与 --outer-key 互斥"
                             "（在线下发与本地文件二选一）")
        outer_key = _read_outer_key(outer_key_path)
        if outer_key_url:
            outer_key = _fetch_outer_key_url(outer_key_url)
    return Options(
        rounds=max(1, args.rounds),
        cipher=args.cipher,
        lang=lang,
        strings=args.strings,
        mix_str=bool(getattr(args, "mix_str", False)),
        rename=args.rename,
        rename_params=getattr(args, "rename_params", False),
        clike_arith=bool(getattr(args, "clike_arith", False)),
        clike_flatten=bool(getattr(args, "clike_flatten", False)),
        keep_docs=args.keep_docs,
        keep_annotations=bool(getattr(args, "keep_annotations", False)),
        keep_imports=not args.no_imports,
        anti_debug=args.anti_debug,
        expiry=_normalize_expiry(getattr(args, "expiry", "")),
        bind_fp=args.bind,
        license_pub=lic_pub,
        lic_name=getattr(args, "lic_name", ""),
        rt=args.rt,
        salt=salt,
        platform=",".join(
            s for s in (x.strip() for x in
                        (getattr(args, "platform", None) or [])) if s),
        runtime_name=_normalize_runtime_name(
            getattr(args, "runtime_name", "")),
        payload_mode=getattr(args, "payload_mode", "") or "compact",
        allow_unsigned_runtime=bool(getattr(args, "allow_unsigned_runtime", False)),
        verify=not args.no_verify,
        seed=args.seed,
        keybind=getattr(args, "keybind", False),
        lic_wrap=bool(getattr(args, "lic_wrap", False)),
        customer=getattr(args, "customer", ""),
        use_runtime=getattr(args, "use_runtime", ""),
        rt_dir=rt_dir,
        anti_hook=not getattr(args, "no_anti_hook", False),
        rename_global=rename_global,
        flatten=bool(getattr(args, "flatten", False)),
        flatten_min_blocks=max(1, getattr(args, "flatten_min_blocks", 2)),
        strings_include=getattr(args, "strings_include", ""),
        strings_exclude=getattr(args, "strings_exclude", ""),
        strings_min_len=max(0, getattr(args, "strings_min_len", 1)),
        rft_all=bool(getattr(args, "rft_all", False) or rft),
        rename_methods=bool(getattr(args, "rft_methods", False) or rft),
        rename_attributes=bool(getattr(args, "rft_attributes", False) or rft),
        rft_exclude=tuple(getattr(args, "rft_exclude", []) or ()),
        assert_call=bool(getattr(args, "assert_call", False) or restrict),
        assert_import=bool(getattr(args, "assert_import", False) or restrict),
        private=bool(getattr(args, "private", False) or restrict),
        restrict=restrict,
        anti_dump=bool(getattr(args, "anti_dump", False)),
        anti_vm=bool(getattr(args, "anti_vm", False)),
        proc_mitigation=bool(getattr(args, "proc_mitigation", False)),
        msg_lang=str(getattr(args, "msg_lang", "zh") or "zh"),
        freeze=bool(getattr(args, "no_self_bind", False)),
        dyn=getattr(args, "dyn", "off"),
        vm=bool(getattr(args, "vm", False)),
        lic_check_interval=max(0, getattr(args, "lic_check_interval", 0) or 0),
        java_release=str(getattr(args, "java_release", "") or "").strip(),
        fp_components=fp_components,
        time_source=getattr(args, "time_source", "system"),
        time_url=getattr(args, "time_url", ""),
        time_server=getattr(args, "time_server", ""),
        time_fallback=getattr(args, "time_fallback", "fail"),
        outer_key=outer_key,
        outer_key_env=getattr(args, "outer_key_env", "APELOCK_OUTER_KEY"),
        outer_key_file=outer_key_file,
        outer_key_url=outer_key_url,
        high_security=high_security,
        ticket_pub=_ticket_pub_bytes,
        ticket_pub_hex=ticket_pub_hex,
        ticket_product=ticket_product,
        hook_check_interval=max(0, getattr(args, "hook_check_interval", 0) or 0),
        revoked_ids=_read_revoke(getattr(args, "revoke_file", "")),
        product=getattr(args, "product", ""),
        trace=bool(getattr(args, "trace", False)),
        rft_only=bool(getattr(args, "rft_only", False)),
        asset_seed=_read_asset_seed(getattr(args, "asset_seed_file", "")),
        bind_data=_bind_data_hash,
        bind_data_path=_bind_data_path,
        obf_mode=getattr(args, "obf_mode", "default"),
        obf_code=max(0, min(2, int(getattr(args, "obf_code", 1) or 0))),
        wrap_mode=bool(getattr(args, "wrap_mode", False)),
        runtime_patch=_read_runtime_patch(getattr(args, "runtime_patch", "")),
        hooks_dir=discover_hooks_dir(
            getattr(args, "hooks_dir", ""),
            getattr(args, "srcdir", "") or getattr(args, "input", "")),
        bcc_functions=[x.strip() for x in
                       (getattr(args, "bcc_functions", "") or "").split(",")
                       if x.strip()],
        jit=bool(getattr(args, "jit", False)),
        protect_cfg=_load_protect_cfg(getattr(args, "protect_config", ""),
                                      getattr(args, "input", "")),
        plugins_config=_load_plugins_cfg(getattr(args, "config", ""),
                                         getattr(args, "input", "")),
    )


def _read_bind_data(path: str) -> tuple:
    """读 --bind-data 文件 → (sha256_bytes, resolved_path)。"""
    if not path:
        return b"", ""
    p = os.path.abspath(path)
    if not os.path.isfile(p):
        raise ValueError("--bind-data 文件不存在: %s" % p)
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).digest(), p


def _read_runtime_patch(path: str) -> str:
    """读 --runtime-patch 源码并做构建期语法检查（内嵌进产物）。"""
    if not path:
        return ""
    p = os.path.abspath(path)
    if not os.path.isfile(p):
        raise ValueError("--runtime-patch 文件不存在: %s" % p)
    try:
        src = read_source(p)
    except OSError as e:
        raise ValueError("--runtime-patch 读取失败: %s" % e)
    try:
        compile(src, p, "exec")
    except SyntaxError as e:
        raise ValueError("--runtime-patch 语法错误: %s（%s）" % (p, e))
    return src


def _load_plugins_cfg(explicit: str, start: str):
    """apelock.json 中的 plugins/ast_post 配置（v1.11.8 Plugin 系统）。"""
    from apelock.hooks import find_config, load_config
    path = find_config(explicit, start) if explicit else find_config("", start)
    if not path:
        return None
    try:
        cfg = load_config(path)
        if cfg.get("plugins") or cfg.get("ast_post"):
            return cfg
    except Exception:                                       # noqa: BLE001
        pass
    return None


def _load_protect_cfg(explicit: str, start: str):
    """apelock.toml 保护清单（v1.4）：显式路径 → 构建文件向上查找。"""
    from apelock.protect_config import find_config, load_config
    path = find_config(explicit, start)
    if not path:
        if explicit:
            print("⚠️  未找到保护清单: %s" % explicit)
        return None
    cfg = load_config(path)
    for feat in ("dyn", "vm", "flatten"):
        c = cfg[feat]
        if c["include"] or c["exclude"]:
            print("📋 protect[%s]: include=%s exclude=%s%s"
                  % (feat, c["include"], c["exclude"],
                     "（require）" if c["require"] else ""))
    return cfg


def _read_asset_seed(path: str) -> bytes:
    """--asset-seed-file：文件存在则读取；不存在则生成 32B 随机种子并写入。

    种子是构建端机密：分发给客户的清单 = 产物 + .ape + .lic/.key，
    种子文件本身不随产物分发（它已加密在产物载荷内）。
    """
    if not path:
        return b""
    if os.path.exists(path):
        with open(path, "rb") as f:
            seed = f.read()
        if len(seed) != 32:
            raise ValueError("资产种子文件须为 32 字节，当前 %d 字节: %s"
                             % (len(seed), path))
        return seed
    import secrets
    seed = secrets.token_bytes(32)
    with open(path, "wb") as f:
        f.write(seed)
    print("🔑 已生成资产种子: %s（构建端留存；资源容器须用同一把"
          " --code-seed 打包）" % path)
    return seed


def _python_only_flags(args) -> list:
    """CLI 层先收集 Python 专属参数，避免为 Java/C# 去读不存在的许可证文件。"""
    used = []
    if getattr(args, "rt", "py") == "c":
        used.append("--rt c")
    if getattr(args, "license", ""):
        used.append("--license")
    if getattr(args, "lic_name", ""):
        used.append("--lic-name")
    if getattr(args, "expiry", ""):
        used.append("--expiry")
    if getattr(args, "bind", ""):
        used.append("--bind")
    if getattr(args, "keybind", False):
        used.append("--keybind")
    if getattr(args, "anti_debug", False):
        used.append("--anti-debug")
    if getattr(args, "rename_global", False):
        used.append("--rename-global")
    for name in ("rft", "rft_methods", "rft_attributes", "rft_all",
                 "flatten", "assert_call", "assert_import", "private",
                 "restrict", "anti_dump", "anti_vm", "keybind"):
        if getattr(args, name, False):
            used.append("--" + name.replace("_", "-"))
    if getattr(args, "rft_exclude", None):
        used.append("--rft-exclude")
    if getattr(args, "strings_include", ""):
        used.append("--strings-include")
    if getattr(args, "strings_exclude", ""):
        used.append("--strings-exclude")
    if getattr(args, "strings_min_len", 1) != 1:
        used.append("--strings-min-len")
    if getattr(args, "fp_components", "base") != "base":
        used.append("--fp-components")
    if getattr(args, "time_source", "system") != "system":
        used.append("--time-source")
    if getattr(args, "outer_key", ""):
        used.append("--outer-key")
    if getattr(args, "outer_key_file", ""):
        used.append("--outer-key-file")
    if getattr(args, "revoke_file", ""):
        used.append("--revoke-file")
    if getattr(args, "product", ""):
        used.append("--product")
    if getattr(args, "cipher", "prf") != "prf":
        used.append(f"--cipher {args.cipher}")
    if int(getattr(args, "obf_code", 1) or 0) >= 2:
        used.append("--obf-code 2")
    if getattr(args, "obf_mode", "default") == "arith":
        used.append("--obf-mode arith")
    if getattr(args, "wrap_mode", False):
        used.append("--wrap-mode")
    if getattr(args, "runtime_patch", ""):
        used.append("--runtime-patch")
    if getattr(args, "jit", False):
        used.append("--jit")
    return used


def _reject_python_only(args, lang: str) -> None:
    if lang == "python":
        return
    used = _python_only_flags(args)
    if used:
        raise ValueError(
            f"{lang} 为源码级混淆，不支持 Python 专属选项: "
            + ", ".join(used))


def _default_output(input_path: str, lang: str) -> str:
    """Java/C# 必须保留原文件名（public class 与文件名绑定）。"""
    d, name = os.path.split(input_path)
    if lang == "python":
        return os.path.splitext(input_path)[0] + "_locked.py"
    return os.path.join(d or ".", "locked", name)


def _for_lang(opts: Options, lang: str) -> Options:
    """Java/C# 去掉仅 Python 加载器支持的选项。"""
    if lang == "python":
        return replace_opts(opts, lang=lang)
    return replace_opts(
        opts, lang=lang, rt="py", salt=b"", cipher="prf",
        expiry="", bind_fp="", license_pub=b"", keybind=False,
        anti_debug=False, rename_global=False,
        rename_map=None, member_map=None, sym_scans=None, sym_index=None,
        sym_alias=None, flatten=False, assert_call=False, assert_import=False,
        private=False, restrict=False, anti_dump=False, anti_vm=False,
        time_source="system", time_url="", time_server="",
        time_fallback="fail", outer_key=b"", outer_key_file="",
        outer_key_url="", high_security=False, ticket_pub=b"",
        ticket_pub_hex="", ticket_product="",
        revoked_ids=(), product="", project_modules=(), rft_all=False,
        rename_methods=False, rename_attributes=False, rft_exclude=(),
        obf_code=1, jit=False, wrap_mode=False, runtime_patch="")


def _lang_exts(lang: str) -> set:
    if lang == "auto":
        return {".py", ".pyw", ".java", ".cs"}
    return set(language_extensions(lang))


def _print_warnings(res, quiet: bool, seen=None) -> None:
    if quiet:
        return
    for w in getattr(res, "warnings", None) or []:
        if seen is not None:
            if w in seen:
                continue
            seen.add(w)
        print(f"   ⚠️  {w}")


def _print_result(res: str, quiet: bool) -> None:
    if quiet:
        return
    tag = {"python": "", "java": " [Java]", "csharp": " [C#]"}.get(
        getattr(res, "lang", "python"), "")
    print(f"🔒 {os.path.basename(res.src_file)}{tag}  "
          f"({res.src_size:,} → {res.out_size:,} B)"
          + (f"  " + _t("字符串×", "strings×") + f"{res.n_strings}"
              if res.n_strings else "")
          + (f"  " + _t("属性×", "attrs×")
             + f"{getattr(res, 'n_attrs', 0)}"
             if getattr(res, "n_attrs", 0) else "")
          + (f"  " + _t("算术×", "arith×")
             + f"{getattr(res, 'n_arith', 0)}"
             if getattr(res, "n_arith", 0) else "")
          + (f"  " + _t("重命名×", "renamed×") + f"{res.n_renamed}"
              if res.n_renamed else "")
          + (f"  " + _t("平坦化×", "flattened×")
             + f"{getattr(res, 'n_flattened', 0)}"
             if getattr(res, "n_flattened", 0) else "")
          + (f"  " + _t("断言×", "asserts×")
             + f"{getattr(res, 'n_asserted', 0)}"
             if getattr(res, "n_asserted", 0) else "")
          + f"  {res.elapsed*1000:.0f}ms")


def _dir_verify(res):
    """按语言执行自验证（worker 与主进程共用）。"""
    if getattr(res, "lang", "python") == "python":
        return verify_output(res.out_file)
    # P1 修复：pack -o 允许任意输出名（可能没有 .java/.cs 扩展名），
    # 验证器需要原始文件名与混淆后源码文本来落规范命名的临时文件。
    return verify_clike_output(
        res.out_file, res.lang,
        java_release=getattr(res, "java_release", ""),
        src_name=getattr(res, "src_file", "") or "",
        src_text=getattr(res, "output", "") or "")


def _print_verify(res, quiet: bool) -> bool:
    """打印验证行；返回 False 表示出现 FAIL。"""
    if quiet:
        return res.verify_status != "FAIL"
    mark = {"PASS": "✅ PASS", "WARN": "⚠️  WARN",
            "FAIL": "❌ FAIL",
            "SKIP": "⏭️ " + _t("跳过", "skipped")}.get(
        res.verify_status, res.verify_status)
    line = f"   " + _t("验证: ", "Verify: ") + mark
    if res.verify_detail:
        line += f"  ({res.verify_detail})"
    print(line)
    return res.verify_status != "FAIL"


def _verify_and_report(res, quiet: bool) -> bool:
    """执行自验证并打印结果；返回 False 表示出现 FAIL。"""
    res.verify_status, res.verify_detail = _dir_verify(res)
    return _print_verify(res, quiet)


def _dir_worker(job):
    """--jobs worker（进程池执行，Windows spawn 可 pickle）。

    混淆 + 写盘 + 自验证；**不执行 hooks**（pre/post_build 仅在主进程）。
    返回 Result（含 verify 结果）；抛出的异常由主进程按
    "单文件失败不阻断批次" 语义记 fail。
    """
    src_path, dst, name, file_opts = job
    res = obfuscate_source(read_source(src_path), name, file_opts)
    res.out_file = dst
    with open(dst, "w", encoding="utf-8") as f:
        f.write(res.output)
    if file_opts.verify:
        res.verify_status, res.verify_detail = _dir_verify(res)
    return res


class _TraceNote:
    """聚合若干行 trace 的轻量容器（与 Result.trace 接口一致），供合并写入。"""

    def __init__(self, lines):
        self.trace = lines


def _write_trace_file(results, path, quiet: bool) -> None:
    """把若干 Result 的 trace 明细写成 apelock.trace.log（三行文件头）。"""
    import time as _time
    lines = [
        "# ApeLock trace %s (Python %s)" % (VERSION, sys.version.split()[0]),
        "# cmd: %s" % " ".join(sys.argv[1:]),
        "# time: %s" % _time.strftime("%Y-%m-%dT%H:%M:%S"),
    ]
    n = 0
    for res in results:
        lines.extend(res.trace or [])
        n += len(res.trace or [])
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    if not quiet:
        print(f"   trace: {path}（{n} 行明细）")


