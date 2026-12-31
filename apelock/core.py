# -*- coding: utf-8 -*-
"""
ApeLock 猿锁 · 混淆引擎主流程
==============================
obfuscate_source() 是唯一入口，编排完整流水线：

    1. 解析源码（尊重 coding cookie，中文文件安全）
    2. 提取顶层 import（PyInstaller / Nuitka 兼容）
    3. AST：剥离 docstring（可选保留）
    4. AST：字符串常量加密（可选，f-string / match 模式自动跳过）
    5. 注入运行时解码器 → compile（默认 optimize=2）
    6. marshal → zlib → N 轮 XOR+Base64 加壳
    7. 生成随机化加载器（含 SHA-256 完整性校验、反调试可选）
    8. 返回产物源码与统计信息
"""

import ast
import marshal
import os
import random
import time
import tokenize
import zlib
from .dataclasses_compat import dataclass, field
from .compat import randbytes, ast_module, ast_is_str_const
from .imports import extract_top_level_imports, format_imports_block
from .langs import detect_language, obfuscate_source as obfuscate_clike_source
from .packer import build_loader, pack_payload, license_bind_bytes
from .transforms import (
    DocstringStripper,
    StringEncryptor,
    build_decoder_source,
    derive_strings_key,
    rand_name,
)


@dataclass
class Options:
    """混淆选项（与 CLI 参数一一对应）。"""

    rounds: int = 2          # PRF 加壳轮数（aes 模式忽略）
    cipher: str = "prf"      # prf（标准库）/ aes（需 cryptography）
    lang: str = "auto"       # auto / python / java / csharp
    strings: bool = False    # 字符串常量加密
    mix_str: bool = False    # v1.11.7：Mix String 内联拆散（优先于 strings）

    # ---- v1.11.9 bind-data ----
    bind_data: bytes = b""       # 用户数据内容哈希（参与密钥派生）
    bind_data_path: str = ""     # 运行端文件路径（loader 读此文件算哈希）
    obf_mode: str = "default"    # v1.11.9：PRF 轮数 fast=1/default=2/strong=4
    bcc_functions: list = None   # v1.11.9：函数级 C 编译名单
    bcc_build: bool = False      # v1.11.14：pack 已完成 BCC 编译（启用 AST 移除+stub import）
    lic_wrap: bool = False       # v1.11.15：授权信封（编译后逐机签发 .lic 的一机一码）
    obf_code: int = 1            # 代码混淆级别：0/1=现行行为，2=属性链改写
    payload_mode: str = "compact"  # v1.11.30：compact=lzma+轮间免b64+b85；
                                   # legacy=zlib+全b64（兼容旧 C 运行时）
    customer: str = ""           # v1.11.21：按客户派生密钥（每客户产物不同）
    use_runtime: str = ""        # v1.11.21：预组装运行时目录（pack 时复制）
    rt_dir: str = ""             # v1.11.27：运行时目录（签名信任根来源）
    platform: str = ""           # v1.11.67：目标平台（逗号分隔；仅 --rt c）
    allow_unsigned_runtime: bool = False  # v1.11.34 P1-6：无签名运行时豁免
    jit: bool = False            # v1.11.9 兼容占位（未实现，构建时告警）
    wrap_mode: bool = False      # v1.11.18 反 trace 包裹层（净化未捕获异常栈）
    runtime_patch: str = ""      # v1.11.18 运行期补丁源码（构建期读入并内嵌）
    # v1.11.72 按模块脚本补丁（.hooks/<module>.py）
    hooks_dir: str = ""          # 显式 hooks 目录；空=自动发现 .hooks
    module_rel: str = ""         # 当前模块的相对路径（dir 模式由调用方填）
    module_dotted: str = ""      # 点分模块名（可选，用于 hooks/pkg.mod.py）
    module_hook: str = ""        # 命中的 hook 源码（读入后内嵌）
    module_hook_path: str = ""   # 命中的 hook 文件路径（诊断用）
    rename: bool = False     # 保守本地变量重命名
    rename_params: bool = False  # Java/C# 是否同时重命名方法参数（默认关闭）
    # P1：Java/C# 源码级增强（AST 整数混淆 / if 链状态机平坦化）
    clike_arith: bool = False
    clike_flatten: bool = False
    keep_docs: bool = False  # 保留 docstring（同时放弃优化编译，保留 assert）
    keep_annotations: bool = False  # v1.11.28：保留函数签名类型注解（默认剥离）
    keep_imports: bool = True   # 顶层 import 明文保留（打包工具依赖分析需要）
    anti_debug: bool = False    # 运行时检测调试器（sys.gettrace）
    expiry: str = ""            # 有效期 YYYY-MM-DD（运行端拒绝过期）
    bind_fp: str = ""           # 机器指纹绑定（直连模式）
    license_pub: bytes = b""    # Ed25519 公钥（启用许可证校验）
    lic_name: str = ""          # 许可证文件名（<产物名>.lic）
    rt: str = "py"              # py=纯 Python 加载器 / c=C 运行时（硬保护）
    salt: bytes = b""           # C 运行时编译期盐（build-runtime 生成）
    verify: bool = True         # 构建后自动自验证
    seed: int = None            # 随机种子（测试用；None=每次随机）
    # ---- 加固项（v0.4.0+）----
    keybind: bool = False       # 载荷/字符串密钥与机器指纹绑定（需 --bind）
    anti_hook: bool = True      # 运行环境完整性检测（marshal/exec 是否被 hook）
    hook_check_interval: int = 0  # v1.11.28：周期反 hook 复检秒数（0=复用 lic_check_interval）
    rename_global: bool = False  # 跨模块一致的模块级符号重命名（RFT）
    rename_map: dict = None     # symtab.build_map 产物 {(文件, 原名): 新名}
    member_map: dict = None     # {(文件, 类名, 成员名): 新名}（方法/类属性）
    sym_scans: dict = None      # symtab.scan_source 产物
    sym_index: dict = None      # {点分模块名: 文件路径}
    sym_alias: dict = None      # {去根前缀的点分名: 文件路径}（宽松匹配绝对导入）
    cur_file: str = ""          # 当前文件（rename_map 的键之一）

    # ---- P0（v0.6.0）----
    flatten: bool = False        # 控制流平坦化
    flatten_min_blocks: int = 2  # 至少多少个基本块才平坦化
    strings_include: str = ""    # 字符串加密包含正则
    strings_exclude: str = ""    # 字符串加密排除正则
    strings_min_len: int = 1     # 加密字符串最短长度
    rft_all: bool = False        # 重命名 __all__ 中导出的名字（并展开 * 导入）
    keep_names: bool = False     # v1.11.72 dir --keep-names 的包级语义：公开名稳定
    rename_methods: bool = False  # RFT 同时处理方法名
    rename_attributes: bool = False  # RFT 同时处理类属性
    rft_exclude: tuple = ()      # 不参与 RFT 的名字/正则
    project_modules: tuple = ()  # 项目模块名集合（--assert-import 用）

    # ---- P1（v0.6.0）----
    assert_call: bool = False    # 函数代码令牌断言
    assert_import: bool = False  # 项目模块导入路径断言
    private: bool = False        # 清理加载器内部变量 / 隐藏 dir()
    restrict: bool = False      # 严格导入限制（等同 assert-import + 私有清理）
    anti_dump: bool = False     # 解密后擦除中间缓冲
    anti_vm: bool = False       # 拒绝在常见虚拟机中运行（C 运行时/加载器）
    fp_components: str = "base"  # 指纹组件 base,disk,ip,domain
    time_source: str = "system"  # system / ntp / http
    time_url: str = ""           # HTTP 时间源 URL（可逗号分隔多个）
    time_server: str = ""        # NTP 服务器（可逗号分隔多个）
    time_fallback: str = "fail"  # 外部时间失败：fail / system
    # v1.11.69：运行包名（去指纹）。固定名是最省事的识别特征，改名后
    # `grep apelock_runtime` 不再命中；默认值与历史产物一致。
    runtime_name: str = "apelock_runtime"
    outer_key: bytes = b""       # 外部密钥（32B，构建期读入）
    outer_key_env: str = "APELOCK_OUTER_KEY"
    outer_key_file: str = ""     # 运行端读取外部密钥的文件名
    outer_key_url: str = ""      # v1.11.28：运行端在线拉取外部密钥的 URL
    # v1.11.55 反破解 P0-1：高安全档强制短期票据（禁本地 key 文件分支）。
    high_security: bool = False  # True=禁 --outer-key/--outer-key-file，必须票据 URL
    ticket_pub: bytes = b""      # 票据验签公钥（32B 裸公钥，构建端入参）
    ticket_pub_hex: str = ""     # 内嵌 stub 的公钥 hex（与 ticket_pub 同源）
    ticket_product: str = ""     # 票据绑定产品标识（空=不校验）
    revoked_ids: tuple = ()      # 吊销的许可证 ID
    product: str = ""            # 许可证产品名（可选校验）
    trace: bool = False          # 生成 apelock.trace.log（构建期诊断明细）

    # ---- v0.7-1：函数级动态加解密 ----
    dyn: str = "off"             # off / cache（首调解密+缓存）/ strict（每次解密+用后擦除）
    vm: bool = False             # v0.9：VM 化白名单函数（随机化 ISA，需 --dyn）
    rft_only: bool = False       # 只输出纯重命名源码（无加载器，3.9+ 构建端）

    # ---- v1.1 ----
    lic_check_interval: int = 0  # 周期验权间隔（秒，0=关闭；需 --license，仅 --rt py）
    java_release: str = ""       # javac --release 版本（Java 编译自验证用）

    # ---- v1.2 资源保护 ----
    asset_seed: bytes = b""      # 32B 代码侧资产种子（加密进载荷；assets --code-seed 对应）

    # ---- v1.4 函数保护清单（apelock.toml [protect.*]）----
    protect_cfg: dict = None     # protect_config.load_config 产物
    plugins_config: dict = None  # v1.11.8：apelock.json 的 plugins/ast_post

    # ---- v1.8 运行时加固 ----
    proc_mitigation: bool = False  # Windows 扩展点禁用等缓解策略

    # ---- v1.11 L16 国际化 ----
    # ---- v1.11.29 分发形态 ----
    freeze: bool = False        # 冻结/归档分发（PyInstaller、wheel、zipapp、
                                # PEX）：运行时读不到自身 .py 源文件，构建端
                                # 关闭两层加壳的「文件自绑定」，退回单层加壳。
                                # 决定权只在构建端；运行时不做隐式降级，
                                # 避免「exec 成字符串即可绕过自哈希」的旁路。
    # v1.11.70：只关「存根自哈希基线」，**不**做 freeze 的单层加壳降级。
    # 用于 --format bin：Nuitka 把存根编成机器码，运行时 __file__ 指向
    # onefile 解压目录里的 .py 名字，但那不是源文件，自哈希必然失败。
    no_self_bind: bool = False
    msg_lang: str = "zh"         # 加载器门禁消息语言：zh（默认）/ en


@dataclass
class Result:
    """单文件混淆结果。"""

    output: str = ""                # 产物源码
    src_file: str = ""              # 输入文件路径
    out_file: str = ""              # 输出文件路径
    lang: str = "python"            # python / java / csharp
    src_size: int = 0
    out_size: int = 0
    n_strings: int = 0              # 加密的字符串常量数
    n_attrs: int = 0                # --obf-code 2 改写的属性访问数
    n_arith: int = 0                # --obf-mode arith 改写的整数常量数
    n_renamed: int = 0              # 重命名的本地变量数
    n_imports: int = 0              # 保留的顶层 import 数
    n_flattened: int = 0            # 控制流平坦化函数数
    n_asserted: int = 0             # --assert-call 保护的函数数
    n_dyn: int = 0                  # --dyn 动态加密提取的函数数
    n_vm: int = 0                   # 其中 VM 化（随机化 ISA）的函数数
    java_release: str = ""          # --java-release（Java 编译自验证）
    elapsed: float = 0.0
    verify_status: str = ""         # PASS / WARN / FAIL / SKIP
    verify_detail: str = ""
    warnings: list = field(default_factory=list)
    trace: list = field(default_factory=list)   # --trace 明细行


def read_source(path: str) -> str:
    """读取源码：Python 尊重 coding cookie；Java/C# 依次尝试常见编码。"""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".java", ".cs"):
        for enc in ("utf-8-sig", "utf-8", "gbk", "latin-1"):
            try:
                with open(path, "r", encoding=enc) as f:
                    return f.read()
            except UnicodeDecodeError:
                continue
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    with tokenize.open(path) as f:
        return f.read()


def resolve_language(src_name: str, lang: str = "auto") -> str:
    """把 auto 解析成具体语言；无法识别或与扩展名冲突时给出明确错误。"""
    detected = detect_language(src_name)
    if lang and lang != "auto":
        if detected and detected != lang:
            raise ValueError(
                f"文件扩展名与 --lang 不一致: {src_name} 是 {detected} 源码，"
                f"却指定了 --lang {lang}")
        return lang
    if not detected:
        raise ValueError(
            f"无法从扩展名识别语言: {src_name}（请用 --lang python|java|csharp）")
    return detected


def _check_clike_options(opts: Options, lang: str) -> None:
    """Java/C# 不具备 Python 加载器门禁，提前拒绝而不是静默忽略。"""
    used = []
    if opts.rt == "c":
        used.append("--rt c")
    if opts.license_pub:
        used.append("--license")
    if opts.expiry:
        used.append("--expiry")
    if opts.bind_fp:
        used.append("--bind")
    if opts.keybind:
        used.append("--keybind")
    if opts.anti_debug:
        used.append("--anti-debug")
    if opts.rename_global:
        used.append("--rename-global")
    if opts.flatten:
        used.append("--flatten")
    if opts.assert_call or opts.restrict:
        used.append("--assert-call")
    if opts.assert_import or opts.restrict:
        used.append("--assert-import")
    if opts.private or opts.restrict:
        used.append("--private")
    if opts.anti_dump:
        used.append("--anti-dump")
    if opts.anti_vm:
        used.append("--anti-vm")
    if opts.outer_key:
        used.append("--outer-key")
    if opts.time_source != "system":
        used.append("--time-source")
    if opts.revoked_ids:
        used.append("--revoke-file")
    if opts.cipher != "prf":
        used.append("--cipher")
    if getattr(opts, "obf_code", 1) >= 2:
        used.append("--obf-code 2")
    if getattr(opts, "obf_mode", "default") == "arith":
        used.append("--obf-mode arith")
    if getattr(opts, "jit", False):
        used.append("--jit")
    if getattr(opts, "wrap_mode", False):
        used.append("--wrap-mode")
    if getattr(opts, "runtime_patch", ""):
        used.append("--runtime-patch")
    if used:
        raise ValueError(
            f"{lang} 为源码级混淆，不支持 Python 专属选项: "
            + ", ".join(used))


def _obf_excluded(feature, opts, src_name):
    """v1.11.21 模块粒度门控：protect-config [protect.<feature>] exclude
    按模块排除 arith/attrcrypt/strings（选择器 `模块.py` / `名`）。"""
    pcfg = getattr(opts, "protect_cfg", None)
    if pcfg is None:
        return False
    from .protect_config import rule_for
    return rule_for(pcfg, feature, src_name, src_name) == "exclude"


def _compile_payload(src_text: str, opts: Options, rng: random.Random,
                     trace=None, src_name: str = "", dyn_ctx: bytes = b"",
                     vm: bool = False):
    """AST 变换 + 编译，返回 marshal 字节码与统计。

    ``trace``（可选）为列表时，各阶段把明细行追加进去；None 即零开销旧行为。
    """
    tree = ast.parse(src_text)
    if trace is not None:
        trace.append("trace.file %s lang=python seed=%s docstring=%s"
                     % (src_name,
                        "random" if opts.seed is None else opts.seed,
                        "keep" if opts.keep_docs else "strip"))

    if not opts.keep_docs:
        tree = DocstringStripper().visit(tree)
        ast.fix_missing_locations(tree)

    # v1.11.28 P2：函数签名类型注解剥离（默认开启，--keep-annotations 保留）。
    # 只剥离函数签名（returns/参数注解）——类/模块级 AnnAssign 注册
    # __annotations__，dataclass/pydantic 等运行时内省依赖它，动不得。
    if not getattr(opts, "keep_annotations", False):
        from .annotstrip import strip_annotations
        n_annot = strip_annotations(tree)
        if trace is not None and n_annot:
            trace.append("trace.annotstrip %s stripped=%d" % (src_name, n_annot))
        ast.fix_missing_locations(tree)

    n_renamed = 0
    if opts.rename:
        from .rename import rename_locals
        tree, n_renamed, _ = rename_locals(tree, rng, trace=trace,
                                           src_name=src_name)
        ast.fix_missing_locations(tree)

    # 【加固项 5】跨模块一致的模块级符号重命名（dir 模式第二趟生效）
    if opts.rename_global and opts.rename_map:
        from .symtab import rename_file
        tree, n_glob = rename_file(
            tree, opts.rename_map, opts.cur_file,
            opts.sym_index or {}, opts.sym_scans or {},
            opts.sym_alias or {},
            member_map=opts.member_map or {},
            rename_all=opts.rft_all)
        n_renamed += n_glob
        if trace is not None:
            trace.append("trace.sym-rename %s renamed=%d" % (src_name, n_glob))
        ast.fix_missing_locations(tree)

    # P0：控制流平坦化。放在重命名之后、断言之前：
    # 状态变量由本模块生成，不能被本地变量重命名器改名。
    n_flattened = 0
    if opts.flatten:
        from .flatten import flatten_functions
        tree, n_flattened = flatten_functions(
            tree, rng, min_blocks=max(1, opts.flatten_min_blocks),
            trace=trace, src_name=src_name,
            protect_cfg=getattr(opts, "protect_cfg", None))
        ast.fix_missing_locations(tree)

    # P1：函数代码令牌断言 + 模块级全量校验。
    # v1.6.1 重排：原在此处（--dyn 之前）注入，与 dyn 同开时致命——
    # dyn 会用存根(*_apA,**_apK → _apDyn)替换真实函数，存根 co_consts 无
    # 构建期令牌，模块级全量校验在导入期立刻误报
    # "ApeLock: function integrity check failed"。现后置到 dyn 提取之后：
    # 存根携带令牌（入口检查/调用点 guard/全量校验对存根成立），被提取
    # 函数的真实完整性由 dyn 的 co_code 指纹 + VM 差分验证承接。
    # 在重命名之后提取，加载器头部的 import 才能与 payload 内的符号一致
    import_lines = extract_top_level_imports(tree) if opts.keep_imports else []

    # v1.11.8：AST Plugin 系统（ast_pre 在所有变换之前；ast_post 在末尾）
    if getattr(opts, "plugins_config", None):
        from .plugins import run_ast_plugins
        tree = run_ast_plugins(tree, opts.plugins_config, src_name,
                               lang="python", trace=trace)

    # v1.11.21：模块/函数粒度（对标 --obf-module/--obf-code 降级）——
    # protect-config [obf.*] exclude 按模块/函数排除（选择器
    # `模块.py` / `名` / `模块.py:名`）；arith/attrcrypt/strings 三档
    # v1.11.18 P0：--obf-code 2 属性链改写。放在重命名/平坦化/插件之后，
    # 字符串加密与 dyn 提取之前：属性名用独立解码器，不依赖 --strings。
    n_attrs = 0
    attr_prefix = ""
    if getattr(opts, "obf_code", 1) >= 2 and not _obf_excluded(
            "attrcrypt", opts, src_name):
        from .attrcrypt import apply_attribute_obfuscation
        tree, attr_prefix, n_attrs = apply_attribute_obfuscation(
            tree, rng, opts, trace=trace, src_name=src_name)
    elif trace is not None and getattr(opts, "obf_code", 1) >= 2:
        trace.append("trace.attrcrypt %s skipped=protect-exclude"
                     % src_name)

    prefix = attr_prefix
    n_arith = 0
    if getattr(opts, "obf_mode", "default") == "arith" and not _obf_excluded(
            "arith", opts, src_name):
        # v1.11.18 P1：整数常量算术混淆（AST 级；见 arith.py 的诚实边界）
        from .arith import apply_arithmetic_obfuscation
        tree, _arith_prefix, n_arith = apply_arithmetic_obfuscation(
            tree, rng, opts, trace=trace, src_name=src_name)
        prefix += _arith_prefix
    elif trace is not None and getattr(opts, "obf_mode", "default") == "arith":
        trace.append("trace.arith %s constants=0 skipped=protect-exclude"
                     % src_name)
    n_strings = 0
    if getattr(opts, "mix_str", False):
        # v1.11.7：Mix String——字符串拆散为 XOR bytes 内联表达式
        from .mixstr import mix_transform
        _rng_ms = random.Random(rng.getrandbits(64))
        n_strings = mix_transform(tree, _rng_ms,
                                  min_len=getattr(opts, "strings_min_len", 4)
                                  or 4)
        if trace is not None:
            trace.append("trace.mixstr %s mixed=%d" % (src_name, n_strings))
    if opts.assert_import or opts.restrict:
        from .assertions import build_import_guard_source
        prefix += build_import_guard_source(opts.project_modules, rng)
    if opts.strings and not getattr(opts, "mix_str", False) and not             _obf_excluded("strings", opts, src_name):
        seed = randbytes(rng, 16)
        func = rand_name(rng)
        # 密钥由 seed(+机器指纹) 派生，与运行时解码器严格对偶
        bind_fp = opts.bind_fp if opts.keybind else ""
        key = derive_strings_key(seed, bind_fp)
        enc = StringEncryptor(
            key, func,
            include=opts.strings_include,
            exclude=opts.strings_exclude,
            min_len=opts.strings_min_len)
        tree = enc.visit(tree)
        ast.fix_missing_locations(tree)
        n_strings = enc.count
        if trace is not None:
            trace.append(
                "trace.str %s encrypted=%d skipped-minlen=%d "
                "skipped-include=%d skipped-exclude=%d"
                % (src_name, enc.count, enc.skips["min_len"],
                   enc.skips["include"], enc.skips["exclude"]))
        prefix += build_decoder_source(
            seed, func, rng, bind_fp=bind_fp,
            fp_components=opts.fp_components) + "\n\n"

    # v1.2：代码侧资产种子 —— 注入 payload（加密保护内），运行端用户代码
    # 以 _APELOCK_ASSET_SEED 全局取用（AssetBundle(code_seed=...)）。
    # 种子只在被保护代码内部存在，.ape + .key 单独泄露无法解资源。
    if getattr(opts, "asset_seed", b""):
        prefix += ('\n# ApeLock asset seed（代码侧资源解锁根，勿外传）\n'
                   '_APELOCK_ASSET_SEED = %r\n' % (opts.asset_seed,))

    # v0.7-1：函数级动态加解密。放在全部 AST 变换之后（最终形态提取），
    # prefix（字符串解码器等）组装之后追加 _DYN 表与 _apDyn 运行时。
    n_dyn = 0
    if opts.dyn in ("cache", "strict"):
        import sys as _sys
        if _sys.version_info < (3, 9):
            raise SystemExit("--dyn 需要 3.9+ 构建端（ast.unparse），"
                             "与 --rft-only/native 同一约束")
        from .dynenc import DynStats, dyn_transform
        dstats = DynStats()
        dyn_block, n_dyn = dyn_transform(
            tree, rng, opts.dyn, dyn_ctx, dstats, trace=trace,
            vm=getattr(opts, "vm", False),
            protect_cfg=getattr(opts, "protect_cfg", None),
            src_module=src_name)
        prefix += dyn_block
        if trace is not None:
            trace.append("trace.dyn %s %s" % (src_name, dstats.summary()))
        n_vm = sum(1 for _n, k in dstats.extracted if k == "vm")
        if trace is not None:
            trace.append(
                "trace.vm-coverage %s dyn=%d vm=%d marshal-fallback=%d"
                % (src_name, n_dyn, n_vm, n_dyn - n_vm))
        ast.fix_missing_locations(tree)
    else:
        n_vm = 0

    # v1.11.72 按模块 hook：先于 --runtime-patch 注入，因此 hook 代码可
    # 依赖后续补丁点定义的运行时，且两处源码都进同一份 marshal 载荷。
    if getattr(opts, "module_hook", ""):
        from .modulehooks import build_hook_source
        prefix += build_hook_source(opts.module_hook,
                                    getattr(opts, "module_hook_path", ""))

    # v1.11.18 P2：--runtime-patch 运行期补丁点。放在 dyn 运行时定义之后、
    # 断言/用户模块级代码之前：补丁可包装 _apDyn/_apDk/_apKs 等。
    if getattr(opts, "runtime_patch", ""):
        from .runtimepatch import build_runtime_patch_source
        prefix += build_runtime_patch_source(opts.runtime_patch, rng)

    # P1：函数代码令牌断言 + 模块级全量校验（必须后置到 --dyn 提取之后，
    # 见上方注释；on 3.8 无 ast.unparse 时 dyn 已先在此抛出明确错误）。
    n_asserted = 0
    if opts.assert_call or opts.restrict:
        from .assertions import inject_assert_call
        tree, n_asserted = inject_assert_call(tree, rng, trace=trace,
                                              src_name=src_name)
        ast.fix_missing_locations(tree)

    # 直接把 AST 合并后编译：不依赖 3.9+ 的 ast.unparse。
    # 解码器插入到 docstring / __future__ import 之后，保证两者语义不变。
    optimize = -1 if opts.keep_docs else 2   # optimize=2 额外剥离 assert
    body = tree.body
    if prefix:
        at = 0
        if (body and isinstance(body[0], ast.Expr)
                and ast_is_str_const(getattr(body[0], "value", None))):
            at = 1
        while (at < len(body) and isinstance(body[at], ast.ImportFrom)
               and body[at].module == "__future__"):
            at += 1
        body = body[:at] + ast.parse(prefix).body + body[at:]
    module = ast_module(body)
    ast.fix_missing_locations(module)
    code = compile(module, "<apelock>", "exec", optimize=optimize)
    blob = marshal.dumps(code)
    return (blob, import_lines, n_strings, n_renamed, n_flattened,
            n_asserted, n_dyn, n_vm, n_attrs, n_arith)


def _rft_only_python_source(src_text: str, src_name: str, opts: Options) -> Result:
    """--rft-only：AST 重命名后直接输出纯源码。

    诚实边界（也是文档口径）：
    * 产物**零运行时依赖**：不加壳、无解码器、无门禁，可直接喂给
      CPython / Nuitka / 审计管线继续处理；
    * RFT 是可逆改名，只抬高阅读成本，不是不可逆混淆；
    * 需要 3.9+ 构建端（``ast.unparse``）——与 ``native`` 的 AST 变换
      同一约束；3.8 构建端得到明确的报错而不是错误产物。
    """
    if getattr(opts, "jit", False):
        # v1.11.19 一致性：与 CLI _reject_rft_only 相同语义——显式报错，
        # 不静默降级（jit 尚未实现，rft-only 产物无运行时可挂载）
        raise ValueError("--rft-only 与 --jit 不兼容：jit 尚未实现，"
                         "且 rft-only 产物无运行时可挂载")
    from .native import _unparse
    from .transforms import DocstringStripper

    t0 = time.time()
    rng = random.Random(opts.seed) if opts.seed is not None else random.Random()
    if opts.seed is not None:
        # v1.11.48 提示：--seed 只保证 AST 变换/排列可复现，不是安全
        # 参数；不要用固定种子当作“密钥”或唯一防逆向手段。
        import sys as _sys
        print("[ApeLock] 提示: --seed 仅用于构建可复现，不构成安全参数",
              file=_sys.stderr)
    res = Result(src_file=src_name, src_size=len(src_text.encode("utf-8")),
                 lang="python",
                 java_release=getattr(opts, "java_release", ""))
    trace = [] if opts.trace else None

    try:
        if trace is not None:
            trace.append(
                "trace.file %s lang=python mode=rft-only seed=%s docstring=%s"
                % (src_name,
                   "random" if opts.seed is None else opts.seed,
                   "keep" if opts.keep_docs else "strip"))
        tree = ast.parse(src_text)
        if not opts.keep_docs:
            tree = DocstringStripper().visit(tree)
            ast.fix_missing_locations(tree)

        n_renamed = 0
        if opts.rename:
            from .rename import rename_locals
            tree, n_l, _ = rename_locals(tree, rng, trace=trace,
                                         src_name=src_name)
            n_renamed += n_l
            ast.fix_missing_locations(tree)
        if opts.rename_global and opts.rename_map:
            from .symtab import rename_file
            tree, n_glob = rename_file(
                tree, opts.rename_map, opts.cur_file,
                opts.sym_index or {}, opts.sym_scans or {},
                opts.sym_alias or {},
                member_map=opts.member_map or {},
                rename_all=opts.rft_all)
            n_renamed += n_glob
            if trace is not None:
                trace.append("trace.sym-rename %s renamed=%d"
                             % (src_name, n_glob))
            ast.fix_missing_locations(tree)

        if getattr(opts, "module_hook", ""):
            # rft-only 产物是零依赖源码，hook 直接作为模块体插入；
            # 位置与加壳路线一致：docstring / __future__ 之后。
            at = 0
            body = tree.body
            if (body and isinstance(body[0], ast.Expr)
                    and ast_is_str_const(getattr(body[0], "value", None))):
                at = 1
            while (at < len(body) and isinstance(body[at], ast.ImportFrom)
                   and body[at].module == "__future__"):
                at += 1
            tree.body = (body[:at] + ast.parse(opts.module_hook).body
                         + body[at:])
            ast.fix_missing_locations(tree)

        _unparse(tree)      # 3.8 无 ast.unparse 时在此抛出明确错误
        header = ("# ApeLock RFT-only（重命名可逆：防读不防改）\n"
                  "# 构建 seed=%s\n\n" % (
                      "random" if opts.seed is None else opts.seed,))
        text = header + ast.unparse(tree) + "\n"
        compile(text, "<apelock-rft>", "exec", optimize=0)   # 语法冒烟
    except SyntaxError as e:
        raise SyntaxError(f"[{src_name}] 源码解析失败: {e}") from None

    res.output = text
    res.out_size = len(text.encode("utf-8"))
    res.n_renamed = n_renamed
    if trace:
        res.trace = trace
    res.elapsed = time.time() - t0
    return res


def _remove_bcc_functions(tree, names):
    """从 AST 中移除已被 BCC 编译的函数定义（替换为 stub import）。"""
    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            seq = getattr(node, field, None)
            if not isinstance(seq, list):
                continue
            seq[:] = [x for x in seq
                      if not (isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef))
                              and x.name in names)]
        # 类方法也要移除
        if isinstance(node, ast.ClassDef):
            node.body = [x for x in node.body
                         if not (isinstance(x, (ast.FunctionDef,
                                                ast.AsyncFunctionDef))
                                 and x.name in names)]
    return tree


def _obfuscate_python_source(src_text: str, src_name: str, opts: Options) -> Result:
    """Python 原有流水线：AST 变换 + 字节码加壳 + 加载器生成。"""
    t0 = time.time()
    trace = [] if opts.trace else None
    rng = random.Random(opts.seed) if opts.seed is not None else random.Random()
    res = Result(src_file=src_name, src_size=len(src_text.encode("utf-8")),
                 lang="python",
                 java_release=getattr(opts, "java_release", ""))

    # v1.11.14 BCC 管线：pack 端已完成 Nuitka 编译（bcc_build=True）时，
    # 从 AST 移除原函数定义并注入 `from _apelock_bcc import ...`——
    # 载荷内不再含函数字节码，运行端加载 _apelock_bcc.py → name_bcc.pyd。
    if getattr(opts, "bcc_functions", None) and getattr(opts, "bcc_build",
                                                        False):
        from .bcc import bcc_extract
        extracted = bcc_extract(src_text, opts.bcc_functions)
        missing = [n for n in opts.bcc_functions if n not in extracted]
        if missing:
            raise ValueError(
                "BCC: 以下函数无法提取（装饰器/生成器/async/闭包自由变量）"
                "，拒绝静默回退为 Python 字节码: %s" % ", ".join(missing))
        tree = ast.parse(src_text)
        _remove_bcc_functions(tree, set(extracted))
        import_src = "\n".join(
            "from _apelock_bcc import %s" % n for n in sorted(extracted))
        tree.body = ast.parse(import_src).body + tree.body
        src_text = ast.unparse(tree)
        if trace is not None:
            trace.append("trace.bcc %s removed=%d stubs=_apelock_bcc"
                         % (src_name, len(extracted)))

    # v1.11.9 obf-mode：PRF 轮数覆盖；arith 同时启用整数常量算术混淆
    _obf_rounds = {"fast": 1, "default": 2, "strong": 4,
                   "arith": 2}.get(
        getattr(opts, "obf_mode", "default"), 2)
    if _obf_rounds != opts.rounds:
        opts.rounds = _obf_rounds

    try:
        trace = [] if opts.trace else None
        if opts.dyn != "off":
            # v1.11.1：rt c + dyn —— C 负责载荷解密/门禁，Python 侧调度
            # dyn 条目（条目解密优先走 C dyn_unlock）；要求 prf 加密层。
            if opts.cipher != "prf":
                raise ValueError("--dyn 条目加密基于 PRF 层，要求 --cipher prf")
        if opts.lic_check_interval:
            if not opts.license_pub:
                raise ValueError("--lic-check-interval 需要 --license（周期验权"
                                 "复用许可证门禁上下文）")
            if opts.rt != "py":
                raise ValueError("--lic-check-interval 当前仅支持纯 Python 加载器"
                                 "（--rt py）；C 运行时门禁在原生层内")
        # v1.11.15 授权信封（lic-wrap）：X 由构建端盐派生，参与载荷密钥
        # 派生，不进产物——编译后逐机签发 .lic 即可实现一机一码。
        # v1.11.49：lic-wrap X 与 liccfg 必须在 dyn 变换前定稿（见下）。
        lic_wrap_x = b""
        if getattr(opts, "lic_wrap", False):
            if not opts.license_pub:
                raise ValueError("--lic-wrap 需要 --license（授权信封随 .lic 签发）")
            salt = opts.salt
            if not salt or len(salt) != 32:
                from .rt import load_salt_auto
                try:
                    salt = load_salt_auto()
                except FileNotFoundError:
                    pass
            from .license import lic_wrap_secret
            lic_wrap_x = lic_wrap_secret(salt)

        # v1.11.49：bind_ctx 提前定稿。dyn 层密钥 = SHA256(seed ‖ nonce ‖
        # dyn_ctx)，而运行端 loader 的 _apCtx() 返回完整 bind_ctx（含
        # liccfg）——此前 dyn_ctx 只含 bind_fp/outer_key，licensed+dyn
        # 组合运行期必现 "dyn integrity check failed"（exit 13）。
        bind_ctx = (opts.bind_fp.encode("utf-8")
                    if (opts.keybind and opts.bind_fp) else b"")
        if getattr(opts, "bind_data", b""):
            bind_ctx = bind_ctx + b"|binddata|" + opts.bind_data
        if lic_wrap_x:
            bind_ctx = bind_ctx + b"|licwrap|" + lic_wrap_x
        _liccfg = license_bind_bytes(
            opts.license_pub, opts.expiry, opts.bind_fp, opts.lic_name)
        if _liccfg:
            bind_ctx = bind_ctx + _liccfg
        if getattr(opts, "customer", ""):
            bind_ctx = bind_ctx + b"|customer|" +                 opts.customer.encode("utf-8")
        if opts.rt == "c":
            # C 存根的 ctx 由 C 侧 real_key 派生（含 lic_cfg/gate_cfg），
            # 维持原 dyn_ctx 语义；rt c + license + dyn 的对偶性另行验证。
            dyn_ctx = (opts.bind_fp.encode("utf-8")
                       if (opts.keybind and opts.bind_fp) else b"")
        else:
            dyn_ctx = bind_ctx
        if opts.outer_key:
            dyn_ctx = dyn_ctx + b"|outer|" + opts.outer_key
        (blob, import_lines, n_strings, n_renamed,
         n_flattened, n_asserted, n_dyn, n_vm, n_attrs,
         n_arith) = _compile_payload(
            src_text, opts, rng, trace=trace, src_name=src_name,
            dyn_ctx=dyn_ctx, vm=opts.vm)
    except SyntaxError as e:
        raise SyntaxError(f"[{src_name}] 源码解析失败: {e}") from None

    # v1.11.30 紧凑载荷：lzma(9|EXTREME) 替代 zlib（marshal 字节流再省
    # ~25%），配套 C 端 zfmt/benc/inner_b64 三开关（缺省走旧路径兼容）
    _pm = getattr(opts, "payload_mode", "compact")
    if _pm == "compact":
        import lzma as _lzma
        payload = _lzma.compress(blob, preset=9 | _lzma.PRESET_EXTREME)
    else:
        payload = zlib.compress(blob, 9)

    if opts.rt == "c":
        from . import rt as _rt
        if not opts.salt or len(opts.salt) != 32:
            raise ValueError("--rt c 需要 32 字节盐（先运行 apelock build-runtime）")
        # v1.11.27 运行时签名信任根：pack 端从运行时目录读取公钥/摘要。
        # 未签名运行时返回空值 → 存根不插入校验（存量行为不变）。
        _rt_pub, _rt_digests = b"", {}
        _rt_sigs = {}
        _rt_dir = getattr(opts, "rt_dir", "") or ""
        if not _rt_dir:
            try:
                _rt_dir = os.path.dirname(os.path.abspath(_rt.find_salt()))
            except (FileNotFoundError, OSError):
                _rt_dir = ""
        if _rt_dir:
            from .rtsig import verify_runtime_dir
            _rt_info = verify_runtime_dir(_rt_dir)
            _rt_pub = _rt_info["pubkey"]
            _rt_digests = _rt_info["digests"]
            _rt_sigs = _rt_info.get("sigs", {})
        # v1.11.34 P1-6：签名 fail-closed——无 .sig 的运行时（可被整包
        # 替换即绕过全部原生门禁）默认拒绝打包；--allow-unsigned-runtime
        # 显式豁免并留痕。
        if not _rt_pub and not getattr(opts, "allow_unsigned_runtime", False):
            raise ValueError(
                "C 运行时未签名（%s 缺 apelockrt.pub/.sig）——替换运行时"
                "即绕过全部原生门禁。请先 build-runtime --key 签名，或"
                "显式 --allow-unsigned-runtime 接受风险"
                % (_rt_dir or "apelock_runtime"))
        mask = randbytes(rng, 32)
        if getattr(opts, "customer", ""):
            # v1.11.21 按客户派生：mask' = SHA256(mask ‖ "|customer|" ‖ 客户)
            # ——mask 内嵌 cfg，运行端无感知即逐字节一致
            import hashlib as _ch
            mask = _ch.sha256(
                mask + b"|customer|" +
                opts.customer.encode("utf-8")).digest()
        data_b64, layers = _rt.derive_layer_keys(
            payload, opts.rounds, mask, opts.salt, rng,
            outer_key=opts.outer_key, cipher=opts.cipher,
            bind_data=getattr(opts, "bind_data", b"") or b"",
            lic_wrap=lic_wrap_x,
            lic_cfg=license_bind_bytes(
                opts.license_pub, opts.expiry, opts.bind_fp, opts.lic_name),
            gate_cfg=_gate_cfg_bytes(opts),
            inner_encode=(_pm != "compact"),
            enc="b85" if _pm == "compact" else "b64")
        loader = _rt.build_cstub(
            src_name=src_name,
            imports_block=format_imports_block(import_lines) if import_lines else "",
            expiry=opts.expiry, bind_fp=opts.bind_fp,
            pubkey=opts.license_pub, lic_name=opts.lic_name,
            payload_b64=data_b64, layers=layers, mask=mask,
            cipher=opts.cipher, rng=rng,
            zfmt="lzma" if _pm == "compact" else "zlib",
            benc="b85" if _pm == "compact" else "b64",
            inner_b64=(_pm != "compact"),
            fp_components=opts.fp_components,
            time_source=opts.time_source, time_url=opts.time_url,
            time_server=opts.time_server,
            time_fallback=opts.time_fallback,
            revoked_ids=opts.revoked_ids,
            product=opts.product,
            outer_key_env=opts.outer_key_env,
            outer_key_file=opts.outer_key_file or "",
            outer_key_present=bool(opts.outer_key),
            outer_key_url=getattr(opts, "outer_key_url", "") or "",
            private=opts.private or opts.restrict,
            anti_dump=opts.anti_dump,
            anti_vm=opts.anti_vm,
            msg_lang=getattr(opts, "msg_lang", "zh") or "zh",
            dyn_runtime=opts.dyn != "off",
            keybind=bool(opts.keybind and opts.bind_fp),
            bind_data_path=getattr(opts, "bind_data_path", ""),
            lic_wrap=bool(lic_wrap_x),
            wrap_mode=bool(getattr(opts, "wrap_mode", False)),
            rt_pubkey=_rt_pub, rt_digests=_rt_digests, rt_sigs=_rt_sigs,
            # v1.11.69：运行包名可改（去指纹）。默认 apelock_runtime，
            # 与历史产物逐字节一致。
            rt_pkg=getattr(opts, "runtime_name", "") or "apelock_runtime",
            # v1.11.33：冻结/归档路线无磁盘源文件，关闭存根自基线。
            self_bind=not bool(opts.freeze
                               or getattr(opts, "no_self_bind", False)))
    else:
        # v1.11.49：bind_ctx 已在 dyn 变换前定稿（与 dyn_ctx 同源），
        # 不再重复构造。
        if opts.freeze:
            # 冻结/归档分发（运行时无自身 .py 文件可读）：只能单层打包。
            # 完整性依赖外层归档签名/哈希，ApeLock 层只保证载荷加密与门禁，
            # 诚实边界见 docs/COMPATIBILITY.md。
            data_b64, layers = pack_payload(
                payload, opts.rounds, opts.cipher, rng, bind_ctx,
                outer_key=opts.outer_key,
                inner_encode=(_pm != "compact"),
                enc="b85" if _pm == "compact" else "b64")
            extra_loader_kwargs = {"payload_b64": data_b64, "layers": layers}
        else:
            # v1.11.29：两层加壳——内层密钥派生含 loader 文件自哈希。
            # v1.11.31：dyn 模式也走两层（此前被排除，导致 dyn 产物
            # 只有逻辑门禁，`if False and` 一改就绕过）。文件哈希绑定
            # 不是不可伪造签名（H 可由产物重算），但把篡改成本从
            # “改一行”提高到“重做整条打包流程”。
            extra_loader_kwargs = {"raw_payload": payload,
                                   "pack_rounds": opts.rounds,
                                   "bind_ctx": bind_ctx,
                                   "outer_key": opts.outer_key}
        loader = build_loader(
            cipher=opts.cipher,
            src_name=src_name,
            imports_block=format_imports_block(import_lines) if import_lines else "",
            zfmt="lzma" if _pm == "compact" else "zlib",
            enc="b85" if _pm == "compact" else "b64",
            inner_encode=(_pm != "compact"),
            # 非冻结产物读不到自身文件时基线 fail-closed（exit 9）；
            # 冻结产物没有磁盘源文件，允许跳过基线。
            file_binding=not bool(opts.freeze),
            anti_debug=opts.anti_debug,
            expiry=opts.expiry,
            bind_fp=opts.bind_fp,
            license_pub=opts.license_pub,
            lic_name=opts.lic_name,
            rng=rng,
            keybind=opts.keybind,
            anti_hook=opts.anti_hook,
            fp_components=opts.fp_components,
            time_source=opts.time_source,
            time_url=opts.time_url,
            time_server=opts.time_server,
            time_fallback=opts.time_fallback,
            revoked_ids=opts.revoked_ids,
            product=opts.product,
            outer_key_env=opts.outer_key_env,
            outer_key_file=opts.outer_key_file,
            outer_key_present=bool(opts.outer_key),
            private=opts.private or opts.restrict,
            anti_dump=opts.anti_dump,
            anti_vm=opts.anti_vm,
            dyn_runtime=opts.dyn != "off",
            lic_check_interval=getattr(opts, "lic_check_interval", 0) or 0,
            proc_mitigation=getattr(opts, "proc_mitigation", False),
            msg_lang=getattr(opts, "msg_lang", "zh") or "zh",
            bind_data_path=getattr(opts, "bind_data_path", ""),
            lic_wrap=bool(lic_wrap_x),
            wrap_mode=bool(getattr(opts, "wrap_mode", False)),
            customer=getattr(opts, "customer", ""),
            hook_check_interval=getattr(opts, "hook_check_interval", 0) or 0,
            outer_key_url=getattr(opts, "outer_key_url", "") or "",
            high_security=bool(getattr(opts, "high_security", False)),
            ticket_pub_hex=getattr(opts, "ticket_pub_hex", "") or "",
            ticket_product=getattr(opts, "ticket_product", "") or "",
            **extra_loader_kwargs
        )

    res.output = loader
    res.out_size = len(loader.encode("utf-8"))
    res.n_strings = n_strings
    res.n_dyn = n_dyn
    res.n_vm = n_vm
    if getattr(opts, "vm", False) and n_vm == 0:
        import sys as _s
        ok_build = _s.version_info[:2] in ((3, 11), (3, 12), (3, 13), (3, 14))
        res.warnings.append(
            "--vm 本次构建 0 个函数被 VM 化，全部回退 dyn 加密条目" +
            ("" if ok_build else
             "（--vm 仅支持 3.11–3.14 构建端，当前为 %d.%d）" % _s.version_info[:2]))
    res.n_attrs = n_attrs
    res.n_arith = n_arith
    res.n_renamed = n_renamed
    res.n_imports = len(import_lines)
    res.n_flattened = n_flattened
    res.n_asserted = n_asserted
    if getattr(opts, "jit", False):
        res.warnings.append(
            "--jit 尚未实现：当前版本不生成 JIT 机器码，本次构建按常规"
            "字节码/VM 处理；性能需求请用 --bcc-functions 或 --vm")
    if trace:
        res.trace = trace
    res.elapsed = time.time() - t0
    return res


def _gate_cfg_bytes(opts):
    """v1.11.34 P1-1：门禁字段派生因子（取值须与 build_cstub 入参一致）。"""
    from .packer import gate_cfg_bytes
    return gate_cfg_bytes(
        expiry=opts.expiry, bind_fp=opts.bind_fp,
        lic_name=opts.lic_name, product=opts.product,
        revoked=tuple(str(x) for x in (opts.revoked_ids or ())),
        time_source=opts.time_source, time_fallback=opts.time_fallback,
        anti_vm=bool(opts.anti_vm),
        private=bool(opts.private or opts.restrict))


def obfuscate_source(src_text: str, src_name: str, opts: Options) -> Result:
    """统一入口：按 --lang / 扩展名分派到 Python、Java、C# 后端。"""
    lang = resolve_language(src_name, opts.lang)
    if lang == "python":
        from .modulehooks import attach_module_hook
        opts = attach_module_hook(opts, src_name)
    res_java_release = getattr(opts, "java_release", "")
    if lang == "python":
        if opts.rft_only:
            if getattr(opts, "obf_code", 1) >= 2:
                raise ValueError(
                    "--obf-code 2 需要注入运行时解码器，而 --rft-only 的"
                    "产物是零依赖纯源码；两者互斥，请去掉其中一个")
            for _attr, _flag in (("wrap_mode", "--wrap-mode"),
                                 ("runtime_patch", "--runtime-patch")):
                if getattr(opts, _attr, ""):
                    raise ValueError(
                        "%s 需要加载器运行时，而 --rft-only 的产物是零依赖"
                        "纯源码；两者互斥，请去掉其中一个" % _flag)
            if getattr(opts, "obf_mode", "default") == "arith":
                raise ValueError(
                    "--obf-mode arith 需要注入算术解码器，而 --rft-only 的"
                    "产物是零依赖纯源码；两者互斥，请去掉其中一个")
            return _rft_only_python_source(src_text, src_name, opts)
        return _obfuscate_python_source(src_text, src_name, opts)

    _check_clike_options(opts, lang)
    t0 = time.time()
    lr = obfuscate_clike_source(
        src_text, src_name, lang,
        strings=opts.strings,
        rename=opts.rename,
        rename_params=opts.rename_params,
        seed=opts.seed,
        keep_comments=opts.keep_docs,
        arith=bool(getattr(opts, "clike_arith", False)),
        flatten=bool(getattr(opts, "clike_flatten", False)),
    )
    res = Result(
        output=lr.output,
        src_file=src_name,
        lang=lang,
        src_size=len(src_text.encode("utf-8")),
        out_size=len(lr.output.encode("utf-8")),
        n_strings=lr.n_strings,
        n_renamed=lr.n_renamed,
        java_release=res_java_release,
        elapsed=time.time() - t0,
    )
    res.warnings.extend(lr.warnings)
    if opts.trace:
        res.trace = ["trace.file %s lang=%s seed=%s" % (
            src_name, lang,
            "random" if opts.seed is None else opts.seed)]
        res.trace += ["trace.clike %s warn %s" % (src_name, w)
                      for w in lr.warnings]
        res.trace.append("trace.clike %s encrypted=%d renamed=%d"
                         % (src_name, lr.n_strings, lr.n_renamed))
    return res
