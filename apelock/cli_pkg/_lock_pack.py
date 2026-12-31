from apelock.i18n import t as _t  # noqa: E402
from apelock.cli_pkg._common import *  # noqa: F401,F403
from apelock.cli_pkg._common import (
    replace_opts, _opts_from_args, _reject_python_only, _default_output,
    _print_warnings, _print_result,
    _verify_and_report, _write_trace_file,
    _warn_license_offline_boundary,
)


def _bcc_extra_data(opts, out_dir):
    """P1-1：收集 BCC 产物供 bin 模式内嵌。

    BCC 编译产物在 ``out_dir``（或 ``<name>_bcc.dist/``），载荷通过
    ``from _apelock_bcc import <fn>`` 引用，stub 再通过 ``sys.path``
    查找同名 ``.pyd``。bin 模式必须把两类文件都放进 EXE 根。

    返回 ``[(src_path, dest_rel), ...]``；未启用 BCC 或未找到产物时返回 []。
    """
    if not getattr(opts, "bcc_build", False):
        return []
    extra = []
    stub = os.path.join(out_dir, "_apelock_bcc.py")
    if os.path.isfile(stub):
        extra.append((stub, "_apelock_bcc.py"))
    for name in (getattr(opts, "bcc_functions", None) or []):
        if not name:
            continue
        prefixes = (name + "_bcc.",)
        for src_dir in (out_dir, os.path.join(out_dir, name + "_bcc.dist")):
            if not os.path.isdir(src_dir):
                continue
            for fn in sorted(os.listdir(src_dir)):
                if fn.startswith(prefixes) and fn.endswith(
                        (".pyd", ".so", ".dylib", ".sig")):
                    extra.append((os.path.join(src_dir, fn), fn))
    return extra


def cmd_lock(args) -> int:
    from apelock.cli_pkg._main_parser import main  # lazy: 循环依赖
    """v1.4 推荐组合一键（糖衣）：pack --rt c --strings --flatten --dyn
    strict --private --anti-dump + 许可证（给了 --license 才启用）+ 资产
    种子（给了 --asset-seed-file 才启用）。

    v1.10.2 起支持 --level 快速预设（显式参数可再覆盖）：
        L1 读取保护  rt py + strings + flatten
                    （无 dyn/personal：内网防静态偷窥）
        L2 源码级    rt py + strings + flatten + dyn strict + private
                    + anti-dump（原 oec_locked.py 同口径）
        L3 进程加固  rt c + L2 组合 + vm + assert-call + proc-mitigation
                    （= --hard；dyn off 时自动去 --vm）
        L4 授权发版  L3 + --license/--bind 必填 + 自动 --keybind
                    + --anti-debug（一机一码 + 调试对抗）
        L5 高安全    L4 + --high-security：禁 --outer-key/--outer-key-file
                    本地密钥分支，必须 --outer-key-url 短期票据 +
                    --ticket-pub（机器指纹绑定/TTL/服务端可撤销）

    --hard 加固档（向后兼容）：等价 --level L3 + 显式 rt。
    --outer-key / --revoke-file 原样透传。参数原样透传给 pack。"""
    level = getattr(args, "level", None)
    # rt 解析：未显式给出时，L1/L2 用 py，其余默认 c
    rt = getattr(args, "rt", None)
    if rt is None:
        rt = "py" if level in (None, "L1", "L2") else "c"
    dyn = "off" if level == "L1" else args.dyn
    argv = ["pack", args.input, "-o", args.output,
            "--rt", rt, "--strings", "--flatten",
            "--dyn", dyn, "--seed",
            str(args.seed) if args.seed is not None else "1"]
    if dyn != "off" or level in ("L3", "L4", "L5"):
        argv += ["--private", "--anti-dump"]
    # L1 是否 private/anti-dump 由用户显式传 pack 参数即可，lock L1 不带
    if level in ("L3", "L4", "L5"):
        argv += ["--assert-call", "--proc-mitigation"]
        if dyn != "off":
            argv.append("--vm")     # 非支持构建端由 pack 回退并告警
        else:
            print("⚠️  L3/L4：--dyn off 时无白名单函数可 VM 化，跳过 --vm")
    elif args.hard:
        argv += ["--assert-call", "--proc-mitigation"]
        if args.dyn != "off":
            argv.append("--vm")
        else:
            print("⚠️  --hard：--dyn off 时无白名单函数可 VM 化，跳过 --vm")
    # license/keybind 门
    keybind = bool(getattr(args, "keybind", False))
    if level in ("L4", "L5"):
        if not args.license:
            print(_t("❌ --level %s（授权发版档）需要 --license 公钥.pem；" % level +
                     "机器绑定二选一：--bind 指纹（构建时绑定，apebox "
                     "fingerprint / apelock fingerprint 获取）或不给 "
                     "--bind（v1.11.15 授权信封模式：编译后逐机签发 "
                     ".lic，ops issue --bind FP --salt salt.bin）",
                     "❌ --level L4 requires --license public.pem; machine "
                     "binding: either --bind FP (bind at build) or omit "
                     "--bind (v1.11.15 lic-wrap: issue per-machine .lic "
                     "after build via ops issue --bind FP --salt salt.bin)"))
            return 2
        if args.bind:
            keybind = True
        else:
            # v1.11.15 授权信封：构建时不绑定，交付后逐机签发 .lic
            argv.append("--lic-wrap")
            print(_t("✉️  L4 授权信封模式：构建时不绑定机器（产物可分发）；"
                     "对每台目标机：apelock fingerprint → ops issue --bind "
                     "FP --salt salt.bin 签发 .lic（加密级机器绑定）",
                     "✉️  L4 lic-wrap: no machine bound at build (artifact "
                     "is distributable); per machine: apelock fingerprint "
                     "→ ops issue --bind FP --salt salt.bin"))
        argv.append("--anti-debug")
    # L5 高安全档：强制短期票据（禁本地 key 文件分支）
    if level == "L5" or getattr(args, "high_security", False):
        if getattr(args, "outer_key", ""):
            print(_t("❌ L5/--high-security 禁用 --outer-key 本地密钥文件"
                     "（同机文件会被 root 一次窃取）；请用 --outer-key-url "
                     "短期票据。",
                     "❌ L5/--high-security rejects --outer-key local file; "
                     "use --outer-key-url short-lived ticket."))
            return 2
        if not getattr(args, "outer_key_url", ""):
            print(_t("❌ L5/--high-security 必须提供 --outer-key-url（票据端点）",
                     "❌ L5/--high-security requires --outer-key-url."))
            return 2
        if not getattr(args, "ticket_pub", ""):
            print(_t("❌ L5/--high-security 必须提供 --ticket-pub"
                     "（票据验签公钥 64 位 hex）",
                     "❌ L5/--high-security requires --ticket-pub (pubkey hex)."))
            return 2
        argv.append("--high-security")
    if keybind:
        if not args.bind:
            print("❌ --keybind 需要 --bind（机器指纹）")
            return 2
        argv.append("--keybind")
    if getattr(args, "fp_components", ""):
        argv += ["--fp-components", args.fp_components]
    if args.no_verify:
        argv.append("--no-verify")
    if args.quiet:
        argv.append("--quiet")
    if args.license:
        argv += ["--license", args.license]
    if args.product:
        argv += ["--product", args.product]
    if args.expiry:
        argv += ["--expiry", args.expiry]
    # v1.11.67：--platform 透传（lock 的产物同样是 --rt c 的随行运行时）
    for _p in (getattr(args, "platform", None) or []):
        argv += ["--platform", _p]
    if args.bind:
        argv += ["--bind", args.bind]
    if args.asset_seed_file:
        argv += ["--asset-seed-file", args.asset_seed_file]
    if args.protect_config:
        argv += ["--protect-config", args.protect_config]
    if getattr(args, "outer_key", ""):
        argv += ["--outer-key", args.outer_key]
    if getattr(args, "outer_key_url", ""):
        argv += ["--outer-key-url", args.outer_key_url]
    if getattr(args, "ticket_pub", ""):
        argv += ["--ticket-pub", args.ticket_pub]
    if getattr(args, "ticket_product", ""):
        argv += ["--ticket-product", args.ticket_product]
    if int(getattr(args, "hook_check_interval", 0) or 0):
        argv += ["--hook-check-interval",
                 str(int(args.hook_check_interval))]
    if getattr(args, "revoke_file", ""):
        argv += ["--revoke-file", args.revoke_file]
    if getattr(args, "lic_name", ""):
        argv += ["--lic-name", args.lic_name]
    interval = int(getattr(args, "lic_interval", 0) or 0)
    if (level in ("L3", "L4", "L5") or args.hard) and interval:
        if args.license and rt == "py":
            argv += ["--lic-check-interval", str(interval)]
        elif args.license:
            print("⚠️  %s：--lic-interval 仅 --rt py 支持；C 运行时门禁已"
                  "内建校验（不轮询），本构建未启用周期验权" %
                  ("--hard" if args.hard else "L3/L4"))
        else:
            print("⚠️  %s：--lic-interval 需要 --license，本构建未启用"
                  "周期验权" % ("--hard" if args.hard else "L3/L4"))
    elif interval and not (level in ("L3", "L4", "L5") or args.hard):
        print("⚠️  --lic-interval 仅在 --hard / --level L3/L4 档生效"
              "（现忽略）")
    if getattr(args, "msg_lang", "zh") not in ("", "zh"):
        argv += ["--msg-lang", args.msg_lang]
    if getattr(args, "smoke", 0):
        argv += ["--smoke", str(args.smoke)]
    if getattr(args, "mix_str", False):
        argv.append("--mix-str")
    if getattr(args, "bcc_functions", ""):
        argv += ["--bcc-functions", args.bcc_functions]
    if getattr(args, "lic_wrap", False):
        argv.append("--lic-wrap")
    if getattr(args, "obf_mode", "default") != "default":
        argv += ["--obf-mode", args.obf_mode]
    if int(getattr(args, "obf_code", 1) or 0) != 1:
        argv += ["--obf-code", str(args.obf_code)]
    if getattr(args, "jit", False):
        argv.append("--jit")
    if getattr(args, "wrap_mode", False):
        argv.append("--wrap-mode")
    if getattr(args, "runtime_patch", ""):
        argv += ["--runtime-patch", args.runtime_patch]
    if getattr(args, "bind_data", ""):
        argv += ["--bind-data", args.bind_data]
    tag = ("lock %s" % level) if level else ("lock --hard" if args.hard
                                             else "lock")
    print("🔒 apelock %s = %s" % (tag, " ".join(argv[2:])))
    return main(argv)


def cmd_pack(args) -> int:
    try:
        if args.lang == "auto":
            detected = detect_language(args.input)
            if detected in ("java", "csharp"):
                args.lang = detected
        lang = resolve_language(args.input, args.lang)
        _reject_python_only(args, lang)
        _fmt = getattr(args, "format", "bin") or "bin"
        opts = _opts_from_args(args)
        opts = replace_opts(opts, lang=lang)
        # v1.11.70：--format bin 把存根编成机器码，端机没有可读的自身
        # .py 源文件（onefile 解压目录里只有产物名），构建期存根自哈希
        # 必然报 exit 9。只关自基线，不设 freeze——否则会连带把两层
        # 加壳降成单层，白白损失保护强度。
        if lang == "python" and opts.rt == "c" and _fmt == "bin":
            opts = replace_opts(opts, no_self_bind=True)
        if lang == "python":
            _warn_license_offline_boundary(opts, getattr(args, "quiet", False))
        out = args.output or _default_output(args.input, lang)
        # v1.11.87（对标 PythonProtect build_protected）：输出路径不得等于
        # 输入源文件。否则 `apelock pack app.py -o app.py` 会在读取源码后
        # 把加载器写回同一路径，**静默覆盖用户源码**（不可逆）。
        if (os.path.isfile(args.input)
                and os.path.normcase(os.path.abspath(out))
                == os.path.normcase(os.path.abspath(args.input))):
            print(_t("❌ 输出路径与输入源文件相同，会覆盖源码: %s" % out,
                     "❌ Output path equals input source (would overwrite it): %s"
                     % out))
            print(_t("   请改用不同文件名（如 app_locked.py）或输出目录。",
                     "   Use a different output name (e.g. app_locked.py) "
                     "or output directory."))
            return 2
        # v1.11.28：--rt c 为默认；构建前探测 C 运行时可用性，不可用则
        # 回退 --rt py 并显著告警（而不是产出到端机才报"缺少运行时"）。
        # 用户显式传 --rt c 时不回退（尊重明确选择，构建照常，端机问题
        # 端机暴露）；仅默认值场景才自动降级。
        if (opts.rt == "c" and lang == "python" and not opts.rft_only
                and "rt" not in getattr(args, "_explicit", ())):
            from apelock.rt import probe_runtime
            _rt_ok, _rt_err = probe_runtime(getattr(opts, "rt_dir", ""))
            if not _rt_ok:
                opts.rt = "py"
                print("⚠️  C 运行时不可用（%s），本构建回退 --rt py"
                      % (_rt_err.strip().splitlines() or ["导入失败"])[0][:120])
                print("   恢复硬保护: apelock build-runtime（需 MSVC）或 "
                      "--use-runtime 指定预组装运行时目录")
                if getattr(opts, "platform", ""):
                    # v1.11.67：--rt py 产物没有原生运行时，--platform 已无对象。
                    # 降级本身已告警，这里只补充说明，不让构建失败。
                    print("   注意: 已降级为 --rt py，--platform %s 不再生效"
                          % opts.platform)
                    opts.platform = ""
        # v1.11.67：--platform 的 ABI 校验前移到构建**之前**（fail-closed），
        # 而不是等产物做完、复制运行时那一刻才发现目录里没有目标 ABI。
        if (opts.rt == "c" and lang == "python"
                and getattr(opts, "platform", "")):
            from apelock.targetplat import select as _select_platform
            _plat_src = (getattr(opts, "use_runtime", "")
                         or getattr(opts, "rt_dir", "") or "apelock_runtime")
            _select_platform(_plat_src, opts.platform.split(","))
        hook_cfg = {}
        if not getattr(args, "no_hooks", False):
            from apelock.hooks import load_config, run_hooks
            hook_cfg = load_config(getattr(args, "config", ""), args.input)
            run_hooks(hook_cfg, "pre_build", os.path.dirname(os.path.abspath(args.input)))
        src = read_source(args.input)
        # v1.11.14 BCC 管线（全自动）：extract → Nuitka --module 编译 →
        # .pyd + _apelock_bcc.py stub → 载荷内移除函数定义改为 stub import
        bcc_names = [x.strip() for x in
                     (getattr(args, "bcc_functions", "") or "").split(",")
                     if x.strip()]
        # v1.11.27：auto/* 自动选择所有可提取函数（扩大 BCC 覆盖面）
        if any(n in ("auto", "*") for n in bcc_names):
            from apelock.bcc import bcc_auto_functions
            auto = bcc_auto_functions(src)
            explicit = [n for n in bcc_names if n not in ("auto", "*")]
            seen = set()
            bcc_names = [n for n in explicit + auto
                         if not (n in seen or seen.add(n))]
            if not bcc_names:
                print("⚠️  BCC auto: 没有可提取的函数，跳过 BCC")
        opts.bcc_functions = bcc_names
        if bcc_names and lang == "python" and not opts.rft_only:
            from apelock.bcc import bcc_compile, bcc_emit_stubs
            bcc_out = os.path.dirname(os.path.abspath(out))
            # vendor 私钥（对 .pyd 外部签名）：与许可证同目录的
            # private.pem（genkeys 布局 keys/{private,public}.pem）
            _vpriv = None
            if getattr(args, "license", ""):
                _kp = os.path.join(
                    os.path.dirname(os.path.abspath(args.license)),
                    "private.pem")
                if os.path.isfile(_kp):
                    from apelock.license import load_private_key
                    _vpriv = load_private_key(_kp)
            bres = bcc_compile(
                src, bcc_names, bcc_out,
                vendor_priv=_vpriv,
                lic_anchor=bool(getattr(args, "license", "")),
                # P2-3 / v1.11.63：两种格式都不依赖目标机 pip install
                # nuitka；bin 强制内置，py 在外部缺失时回退内置。
                builtin=(_fmt == "bin"),
                # v1.11.61：显式放行未实测版本（范围外 fail-closed）
                allow_untested_nuitka=bool(
                    getattr(args, "allow_untested_nuitka", False)))
            if bres["failed"]:
                for n in bres["failed"]:
                    print(f"❌ BCC: {n}: "
                          f"{bres['errors'].get(n, '编译失败')}")
                _hint = "Nuitka 编译失败（外部缺失时自动用内置 4.4.1）"
                print("   提示: %s；白名单函数须无装饰器"
                      "/生成器/async/闭包自由变量" % _hint)
                return 1
            bcc_emit_stubs(bres["stubs"], bcc_out)
            opts.bcc_build = True
            for n, p in sorted(bres["compiled"].items()):
                print(f"🔧 BCC: {n} → {os.path.basename(p)} "
                      f"(stub: _apelock_bcc.py)")
        # v1.11.72：单文件 pack 也要能命中 .hooks/<module>.py。
        opts = replace_opts(
            opts,
            module_rel=os.path.basename(args.input).replace("\\", "/"))
        res = obfuscate_source(src, os.path.basename(args.input), opts)
        res.out_file = out
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        # v1.11.59：--rt c 默认 --format bin——内置 Nuitka 编译为原生 EXE。
        # --format py 保留旧链路（.py 存根 + apelock_runtime/ 目录）。
        # 非 Python / rt py 不受格式选项影响。
        if lang == "python" and opts.rt == "c" and _fmt == "bin":
            from apelock.packbin import build_bin
            # P1-1：BCC 产物必须随 EXE 内嵌，否则端机 import 失败
            _extra = _bcc_extra_data(
                opts, os.path.dirname(os.path.abspath(out)))
            _bin = build_bin(
                res.output, out, opts,
                onefile=bool(getattr(args, "onefile", True)),
                quiet=bool(getattr(args, "quiet", False)),
                extra_data=_extra)
            # 后续 manifest/验证/smoke 指向真实 EXE
            out = _bin["exe"]
            res.out_file = out
            res.output = ""      # 二进制产物不再落 .py
            # 源码级 verify 不适用 EXE；标记为 PASS（编译本身已验证语法）
            res.verify_status = "PASS"
            res.verify_detail = "bin: built-in nuitka compile"
        else:
            with open(out, "w", encoding="utf-8") as f:
                f.write(res.output)
        if hook_cfg:
            run_hooks(hook_cfg, "post_build", os.path.dirname(os.path.abspath(out)))
        # v1.11.21：--use-runtime 预组装运行时（构建机无需本地编译）
        # v1.11.28：--rt c 为默认后，无 --use-runtime 时自动复制 salt
        # 派生的运行时目录（rt_dir）到产物目录——产物 + apelock_runtime/
        # 整目录分发即可运行，不再要求部署方手工摆放。
        _ur = getattr(opts, "use_runtime", "")
        # bin 模式运行时已在构建时内嵌进 EXE，无须再复制一份到产物目录
        if (opts.rt == "c" and lang == "python"
                and _fmt != "bin"):
            _src_rt = _ur or getattr(opts, "rt_dir", "")
            if _src_rt and os.path.isdir(_src_rt):
                # v1.11.69：目录名必须与存根里的 import 一致（--runtime-name）。
                _rt_name = (getattr(opts, "runtime_name", "")
                            or "apelock_runtime")
                _rt_dst = os.path.join(os.path.dirname(os.path.abspath(out)),
                                       _rt_name)
                if (os.path.abspath(_src_rt) != os.path.abspath(_rt_dst)):
                    # v1.11.31 安全修复：构建端材料绝不随产物分发。
                    # salt.bin 可离线解出全部同盐产物；.bak/.pyc 既无用途
                    # 又会暴露旧二进制与构建路径。deliver.py 早已剔除，
                    # 这里必须与之一致（此前整目录 copytree 造成泄露）。
                    # v1.11.67：统一走 targetplat.copy_runtime——同一份剔除
                    # 规则 + --platform 裁剪，避免三处各写一遍 ignore 列表。
                    from apelock.targetplat import copy_runtime as _copy_rt
                    _kept = _copy_rt(_src_rt, _rt_dst,
                                     [x for x in
                                      (getattr(opts, "platform", "") or "").split(",")
                                      if x.strip()] or None)
                    if not getattr(args, "quiet", False):
                        _src_note = ("（来自 --use-runtime）" if _ur
                                     else "（自动复制，--rt c 随行运行时）")
                        _plat_note = ("，仅保留 %d 个目标 ABI" % len(_kept)
                                      if getattr(opts, "platform", "") else "")
                        print("   " + _t("运行时: ", "Runtime: ")
                              + _rt_dst + " " + _src_note + _plat_note)
    except Exception as e:          # noqa: BLE001
        print(f"❌ {e}")
        return 1
    _print_result(res, args.quiet)
    _print_warnings(res, args.quiet)
    if not args.quiet:
        print(f"   " + _t("输出: ", "Output: ") + out)
    if (_fmt == "bin" and lang == "python" and opts.rt == "c"
            and getattr(res, "verify_status", "") == "PASS"):
        # bin 模式：编译已验证语法，源码级 verify_output 不适用 EXE
        ok = True
        if not args.quiet:
            print("   " + _t("验证: ", "Verify: ")
                  + "✅ PASS  (bin: built-in nuitka compile)")
    else:
        ok = _verify_and_report(res, args.quiet) if opts.verify else True
    if opts.trace and res.trace:
        try:
            _write_trace_file([res], os.path.join(
                os.path.dirname(os.path.abspath(out)) or ".",
                "apelock.trace.log"), args.quiet)
        except OSError as e:            # noqa: BLE001 trace 失败不影响构建
            print(f"⚠️  trace 写入失败: {e}")
    # 迭代 4：构建产物清单（merge 的输入约定；失败不影响构建）
    try:
        from apelock.manifest import write_manifest
        extra = {"rt": opts.rt}
        if getattr(opts, "customer", ""):
            extra["customer"] = opts.customer
        if opts.rft_only and lang == "python":
            extra["rft_only"] = True
        mpath = write_manifest(os.path.dirname(os.path.abspath(out)) or ".",
                               "pack", opts, extra)
        if not args.quiet:
            print(f"   " + _t("清单: ", "Manifest: ") + mpath)
    except (OSError, ValueError) as e:
        print(f"⚠️  manifest 写入失败: {e}")
    if opts.license_pub and not args.quiet:
        print(_t("   许可证: 运行时需 ", "   License: runtime needs ")
              + f"{os.path.basename(out)}.lic "
              f"（用 sign 子命令签发，--bind 指纹用 fingerprint 获取）")
    if lang != "python" and not args.quiet:
        from apelock.harden import harden_hint
        print("   " + _t("后续: ", "Next: ") + harden_hint(lang))
    _smoke_sec = float(getattr(args, "smoke", 0) or 0)
    if ok and _smoke_sec > 0 and lang == "python":
        from apelock.smoke import post_build_smoke
        sok, sdetail = post_build_smoke(out, seconds=_smoke_sec)
        print("   %s " % ("✅" if sok else "❌")
              + _t("冒烟: ", "Smoke: ") + sdetail)
        ok = ok and sok
    if getattr(args, "ci", False):
        import json
        print(json.dumps({
            "status": "ok" if ok else "fail",
            "input": args.input, "output": out,
            "n_strings": res.n_strings, "n_renamed": res.n_renamed,
            "n_flattened": res.n_flattened, "n_asserted": res.n_asserted,
            "verify": res.verify_status,
        }, ensure_ascii=False))
    return 0 if ok else 1


def _validate_native_modules(specs, keep_names, lang, srcdir) -> None:
    """方案 F 的 dir 集成校验：显式报错而不是静默改变行为。"""
    if not specs:
        return
    if not keep_names:
        raise ValueError(
            "--native-modules 需要 --keep-names（.py 输出改名会破坏包内 import）")
    if lang in ("java", "csharp"):
        raise ValueError("--native-modules 只用于 Python 项目")
    if not srcdir or not os.path.isdir(srcdir):
        raise ValueError("--native-modules：源码目录不存在 %s" % srcdir)
    for s in specs:
        if os.path.basename(s) == "__init__.py":
            raise ValueError("--native-modules 不支持 __init__.py（包结构由入口保护）")
        p = os.path.join(srcdir, s)
        if not os.path.isfile(p):
            raise ValueError(
                "--native-modules 找不到文件: %s（相对 srcdir 填写，如 pkg/util.py）" % s)


def _native_module_keys(specs, srcdir) -> set:
    keys = set()
    for s in specs:
        keys.add(os.path.normcase(s))
        keys.add(os.path.normcase(os.path.abspath(os.path.join(srcdir, s))))
        keys.add(os.path.normcase(os.path.basename(s)))
        keys.add(os.path.normcase(os.path.splitext(os.path.basename(s))[0]))
    return keys


