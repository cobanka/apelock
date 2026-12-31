from apelock.cli_pkg._common import *  # noqa: F401,F403
from apelock.cli_pkg._common import (
    _dir_worker,
    replace_opts, _opts_from_args, _reject_python_only,
    _for_lang, _lang_exts, _print_warnings,
    _print_result, _print_verify, _verify_and_report,
    _TraceNote, _write_trace_file,
    _warn_license_offline_boundary, _t,
)
from apelock.cli_pkg._lock_pack import _validate_native_modules, _native_module_keys

def cmd_dir(args) -> int:
    try:
        lang_arg = getattr(args, "lang", "auto")
        if lang_arg in ("java", "csharp"):
            _reject_python_only(args, lang_arg)
        opts = _opts_from_args(args, defer_salt=True)
    except Exception as e:          # noqa: BLE001
        print(f"❌ {e}")
        return 1
    if getattr(opts, "lang", "") not in ("java", "csharp"):
        _warn_license_offline_boundary(opts, getattr(args, "quiet", False))
    srcdir = args.srcdir
    outdir = args.outdir or os.path.join(srcdir, "locked")
    # v1.11.87（对标 PythonProtect build_protected）：输出目录不得等于源目录。
    # 否则 `dir src -d src` 会把混淆结果写回原文件，**静默覆盖源码**。
    # 默认的 <srcdir>/locked 与其它嵌套目录不受影响（skip_dirs 已排除）。
    if os.path.normcase(os.path.abspath(outdir)) == \
            os.path.normcase(os.path.abspath(srcdir)):
        print(_t("❌ 输出目录与源目录相同，会覆盖源文件: %s" % outdir,
                 "❌ Output directory equals source directory "
                 "(would overwrite sources): %s" % outdir))
        print(_t("   请改用独立目录（默认 <srcdir>/locked）或 dist。",
                 "   Use a separate directory (default <srcdir>/locked) "
                 "or dist."))
        return 2
    os.makedirs(outdir, exist_ok=True)
    hook_cfg = {}
    if not getattr(args, "no_hooks", False):
        try:
            from apelock.hooks import load_config, run_hooks
            hook_cfg = load_config(getattr(args, "config", ""), srcdir)
            run_hooks(hook_cfg, "pre_build", srcdir)
        except Exception as e:      # noqa: BLE001
            print(f"❌ 钩子失败: {e}")
            return 1
    keep_names = getattr(args, "keep_names", False)
    # v1.11.72：--keep-names 不只是保留文件名，还要传给 symtab 让公开
    # API 名稳定（__all__ + 包 __init__ 的 re-export 不参与 RFT）。
    opts = replace_opts(opts, keep_names=keep_names)
    if keep_names and getattr(opts, "rft_all", False) and not args.quiet:
        print("⚠️  --keep-names 与 --rft-all 同时给出：公开导出名仍保持原样"
              "（--keep-names 优先），其余名字照常 RFT")
    native_mods = list(getattr(args, "native_modules", None) or [])
    try:
        _validate_native_modules(native_mods, keep_names, opts.lang, srcdir)
    except ValueError as e:
        print(f"❌ {e}")
        return 1
    native_keys = _native_module_keys(native_mods, srcdir)
    exts = _lang_exts(opts.lang)
    skip_dirs = {"__pycache__", ".git", ".svn", "node_modules", "bin",
                 "obj", "target", "build", "dist", "out", ".gradle",
                 ".idea", ".vs", os.path.basename(outdir)}

    # ---- 【加固项 5】第一趟：扫描全部 .py，建立跨模块符号表 ----
    sym_index, sym_scans, rename_map, member_map = {}, {}, {}, {}
    sym_alias = {}
    project_modules = ()
    sym_trace = []
    trace_results = []
    needs_sym = (opts.rename_global or opts.assert_import or opts.restrict)
    if needs_sym and ".py" in exts:
        import random
        from apelock.symtab import build_map, build_module_index, scan_source
        sym_index, sym_alias = build_module_index(srcdir)
        project_modules = tuple(sorted(set(sym_index) | set(sym_alias)))
        if opts.rename_global:
            for root, dirs, files in os.walk(srcdir):
                dirs[:] = [d for d in dirs if d not in skip_dirs
                           and not d.startswith(".")]
                for fn in sorted(files):
                    if fn.endswith(".py"):
                        p = os.path.join(root, fn)
                        try:
                            sym_scans[os.path.abspath(p)] = scan_source(
                                read_source(p))
                        except SyntaxError as e:
                            print(f"⚠️  扫描跳过 {fn}: {e}")
            rng = random.Random(opts.seed)
            rename_map, member_map, stats = build_map(
                sym_scans, sym_index, rng, sym_alias,
                rename_methods=opts.rename_methods,
                rename_attributes=opts.rename_attributes,
                rft_all=opts.rft_all,
                keep_public_names=opts.keep_names,
                exclude_patterns=opts.rft_exclude,
                return_members=True)
            if not args.quiet:
                print(f"🔗 跨模块符号表: 候选 {stats['candidates']} → "
                      f"重命名 {stats['renamed']} / 方法属性 {stats['members']} "
                      f"/ 保守跳过 {stats['skipped'] + stats['member_skipped']}")
            if opts.trace:
                sym_trace.append(
                    "trace.sym srcdir=%s candidates=%d renamed=%d "
                    "members=%d skipped=%d"
                    % (srcdir, stats["candidates"], stats["renamed"],
                       stats["members"],
                       stats["skipped"] + stats["member_skipped"]))

    ok_count = fail_count = 0
    warned_nonpy = False
    warned_warnings = set()     # 同一告警（如 --jit）批次内只打印一次
    seen_langs = set()
    native_jobs = []
    pending_jobs = []
    # 方案 C：--jobs 语义（0 = cpu_count，上限 8；默认/负值按串行处理）
    jobs_arg = int(getattr(args, "jobs", 1) or 0)
    if jobs_arg == 0:
        parallel_jobs = min(8, os.cpu_count() or 1)
    elif jobs_arg > 1:
        parallel_jobs = min(8, jobs_arg)
    else:
        parallel_jobs = 1
    try:
        # --rt c 的 salt 是全局态（首个命中即加载）；提升到循环外，
        # 串行/并行共享同一公式（迭代 0 结论：不改 per-file 种子公式）
        if ".py" in exts and opts.rt == "c" and not opts.salt:
            from apelock.rt import load_salt_auto
            opts = replace_opts(opts, salt=load_salt_auto(args.salt))
        # v1.11.28：--rt c 为默认；构建前探测运行时可用性，不可用回退
        # --rt py 并显著告警（与 pack 同策略）。
        # v1.11.66：只有「--rt c 来自默认值」才降级。用户显式写 --rt c 时
        # 必须尊重明确选择（与 pack 的 `"rt" not in args._explicit` 对齐）——
        # 此前 dir 无论显式与否都降级，同一条命令语义在两个子命令间不一致，
        # 且用户明确要硬保护时会被悄悄换成弱保护。
        if (".py" in exts and opts.rt == "c" and not opts.rft_only
                and "rt" not in getattr(args, "_explicit", ())):
            from apelock.rt import probe_runtime
            _rt_ok, _rt_err = probe_runtime(getattr(opts, "rt_dir", ""))
            if not _rt_ok:
                opts = replace_opts(opts, rt="py")
                print("⚠️  C 运行时不可用（%s），本构建回退 --rt py"
                      % (_rt_err.strip().splitlines() or ["导入失败"])[0][:120])
                print("   恢复硬保护: apelock build-runtime（需 MSVC）或 "
                      "--use-runtime 指定预组装运行时目录")
                if getattr(opts, "platform", ""):
                    print("   注意: 已降级为 --rt py，--platform %s 不再生效"
                          % opts.platform)
                    opts = replace_opts(opts, platform="")
    except Exception as e:          # noqa: BLE001
        print(f"❌ salt 读取失败: {e}")
        return 1
    # v1.11.67：--platform 的 ABI 校验前移到**构建之前**（fail-closed）。
    # 放在复制运行时那一刻才校验，会先跑完整个目录的混淆再报错，且报错点
    # 在「运行时随行复制」这种收尾步骤里，语义上不像「参数错误」。
    if opts.rt == "c" and ".py" in exts and getattr(opts, "platform", ""):
        from apelock.rt import find_salt
        from apelock.targetplat import PlatformMissing, select
        try:
            _rt_root = os.path.dirname(
                find_salt(getattr(args, "salt", "") or ""))
            select(_rt_root, opts.platform.split(","))
        except PlatformMissing as e:
            print(f"❌ {e}")
            return 1
        except (OSError, FileNotFoundError) as e:
            print(f"❌ 无法定位运行时目录: {e}")
            return 1
    # v1.11.67：--exclude（对齐 PyArmor gen --exclude）——按相对路径/文件名
    # 做 fnmatch。此前 dir 只能靠 --strings-exclude / --rft-exclude 过滤
    # **内容**，无法整个跳过某个文件或目录（第三方代码、测试、构建脚本）。
    import fnmatch as _fnmatch
    _excl = [p for p in (getattr(args, "exclude", None) or []) if p]

    def _excluded(relpath, is_dir=False):
        if not _excl:
            return False
        rel = relpath.replace(os.sep, "/")
        cands = [rel, os.path.basename(rel)]
        if is_dir:
            cands = [rel, rel + "/", os.path.basename(rel)]
        return any(_fnmatch.fnmatch(c, p) for p in _excl for c in cands)

    _skipped = 0
    for root, dirs, files in os.walk(srcdir):
        _keep_dirs = []
        for _d in dirs:
            if _d in skip_dirs or _d.startswith("."):
                continue
            if _excluded(
                    os.path.relpath(os.path.join(root, _d), srcdir), True):
                _skipped += 1
                continue
            _keep_dirs.append(_d)
        dirs[:] = _keep_dirs
        for fn in sorted(files):
            ext = os.path.splitext(fn)[1].lower()
            if ext not in exts:
                continue
            if _excluded(os.path.relpath(os.path.join(root, fn), srcdir)):
                _skipped += 1
                continue
            try:
                lang = resolve_language(fn, opts.lang)
            except ValueError:
                continue
            seen_langs.add(lang)
            src_path = os.path.join(root, fn)
            rel = os.path.relpath(src_path, srcdir)
            # 方案 F：选中的 .py 不走加壳管线，稍后编译为扩展模块
            if (lang == "python" and native_mods
                    and (os.path.normcase(rel) in native_keys
                         or os.path.normcase(fn) in native_keys
                         or os.path.normcase(os.path.splitext(fn)[0]) in native_keys)):
                native_jobs.append(
                    (src_path, os.path.join(outdir, os.path.dirname(rel) or ".")))
                if not args.quiet:
                    print(f"🧩 原生模块排队: {rel} → Nuitka --module")
                continue
            # Java/C# 默认保留原文件名（public class 与文件名绑定）
            keep = keep_names or lang in ("java", "csharp")
            if keep:
                out_rel = rel
            else:
                out_rel = os.path.splitext(rel)[0] + "_locked" + ext
            dst = os.path.join(outdir, out_rel)
            os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
            try:
                file_opts = _for_lang(opts, lang)
                if lang == "python":
                    file_opts = replace_opts(
                        file_opts,
                        rename_map=rename_map or None,
                        member_map=member_map or None,
                        sym_scans=sym_scans or None,
                        sym_index=sym_index or None,
                        sym_alias=sym_alias or None,
                        project_modules=project_modules,
                        cur_file=os.path.abspath(src_path),
                        module_rel=os.path.normpath(rel).replace("\\", "/"))
                elif not warned_nonpy and (
                        opts.license_pub or opts.expiry or opts.bind_fp
                        or opts.rt == "c" or opts.rename_global
                        or opts.cipher != "prf" or opts.keybind
                        or opts.flatten or opts.assert_call or opts.assert_import
                        or opts.private or opts.restrict or opts.anti_dump
                        or opts.anti_vm or opts.time_source != "system"
                        or bool(opts.outer_key) or bool(opts.revoked_ids)
                        or opts.anti_debug):
                    print("⚠️  Java/C# 为源码级混淆，Python 加载器/许可证选项"
                          "已对非 Python 文件忽略")
                    warned_nonpy = True
                if parallel_jobs > 1:
                    # 方案 C：文件级任务投递（per-file Options 完全可 pickle）
                    pending_jobs.append(
                        (src_path, dst, fn if lang == "python" else rel,
                         file_opts))
                    continue
                res = obfuscate_source(read_source(src_path),
                                       fn if lang == "python" else rel,
                                       file_opts)
                res.out_file = dst
                if opts.trace and res.trace:
                    trace_results.append(res)
                with open(dst, "w", encoding="utf-8") as f:
                    f.write(res.output)
                _print_result(res, args.quiet)
                _print_warnings(res, args.quiet, seen=warned_warnings)
                if _verify_and_report(res, args.quiet) if opts.verify else True:
                    ok_count += 1
                else:
                    fail_count += 1
            except Exception as e:      # noqa: BLE001 单文件失败不阻断批次
                print(f"❌ {fn}: {e}")
                fail_count += 1

    # ---- 方案 C：批量循环结束后并行分发，as_completed 流式打印 ----
    if pending_jobs:
        from concurrent.futures import ProcessPoolExecutor, as_completed
        if not args.quiet:
            print(f"🚀 并行构建: {len(pending_jobs)} 个文件 × "
                  f"{parallel_jobs} 进程")
        with ProcessPoolExecutor(max_workers=parallel_jobs) as pool:
            futures = {pool.submit(_dir_worker, j): j for j in pending_jobs}
            for fut in as_completed(futures):
                job = futures[fut]
                try:
                    res = fut.result()
                except Exception as e:      # noqa: BLE001
                    print(f"❌ {os.path.basename(job[0])}: {e}")
                    fail_count += 1
                    continue
                if opts.trace and res.trace:
                    trace_results.append(res)
                _print_result(res, args.quiet)
                _print_warnings(res, args.quiet, seen=warned_warnings)
                if job[3].verify:
                    ok = _print_verify(res, args.quiet)
                else:
                    ok = True
                if ok:
                    ok_count += 1
                else:
                    fail_count += 1

    # ---- 方案 F：批量循环结束后逐个编译原生扩展模块 ----
    if native_jobs:
        from apelock.native import build_native_modules as _bnm
        nuitka_extra = tuple(getattr(args, "nuitka_arg", []) or ())
        for job in native_jobs:
            try:
                entries = _bnm([job], nuitka_args=nuitka_extra)
            except Exception as e:      # noqa: BLE001
                print(f"❌ 原生模块编译失败: {e}")
                fail_count += 1
                continue
            e = entries[0]
            if not args.quiet:
                print(f"🔥 原生模块完成: {e['file']}（{e['src']}）")
                if e["smoke"]:
                    print(f"   ⚠️  冒烟导入失败（可能依赖未交付的兄弟模块）:"
                          f" {e['smoke'][:200]}")
            if opts.trace:
                sym_trace.append("trace.native-modules src=%s file=%s"
                                 % (e["src"], e["file"]))
            ok_count += 1
    if native_mods and not native_jobs:
        print("⚠️  --native-modules 没有匹配到任何 .py 文件")
        fail_count += 1
    if hook_cfg:
        try:
            from apelock.hooks import run_hooks
            run_hooks(hook_cfg, "post_build", outdir)
        except Exception as e:      # noqa: BLE001
            print(f"❌ post_build 钩子失败: {e}")
            fail_count += 1
    if opts.trace:
        try:
            _write_trace_file(
                ([_TraceNote(sym_trace)] if sym_trace else []) + trace_results,
                os.path.join(outdir, "apelock.trace.log"), args.quiet)
        except OSError as e:            # noqa: BLE001
            print(f"⚠️  trace 写入失败: {e}")
    # 迭代 4：产物清单（merge 输入；失败不影响构建结果）
    try:
        from apelock.manifest import write_manifest
        extra = {"rt": opts.rt}
        if opts.rft_only and opts.lang == "python":
            extra["rft_only"] = True
        mpath = write_manifest(outdir, "dir", opts, extra)
        if not args.quiet:
            print(f"   清单: {mpath}")
    except (OSError, ValueError) as e:
        print(f"⚠️  manifest 写入失败: {e}")
    # v1.11.28：--rt c 默认后，产物需要 apelock_runtime/ 随行——与 pack
    # 对齐，自动把 salt 派生的运行时目录复制到 outdir（整目录分发即可运行）
    try:
        if (opts.rt == "c" and "python" in seen_langs
                and not getattr(opts, "rft_only", False)):
            from apelock.rt import find_salt
            from apelock.targetplat import copy_runtime as _copy_rt
            _salt_path = find_salt(getattr(args, "salt", "") or "")
            _src_rt = os.path.dirname(_salt_path)
            _rt_dst = os.path.join(
                outdir, getattr(opts, "runtime_name", "") or "apelock_runtime")
            _plat = [x for x in
                     (getattr(opts, "platform", "") or "").split(",")
                     if x.strip()] or None
            # v1.11.67：--platform 的 ABI 校验在**复制前**完成；缺失即抛
            # PlatformMissing（fail-closed），不再静默产出一份端机跑不了的产物。
            if (os.path.isdir(_src_rt)
                    and os.path.abspath(_src_rt) != os.path.abspath(_rt_dst)):
                # v1.11.31 安全修复：与 pack 一致，构建端材料绝不随产物分发
                _kept = _copy_rt(_src_rt, _rt_dst, _plat)
                if not getattr(args, "quiet", False):
                    print("   运行时: " + _rt_dst
                          + " （自动复制，--rt c 随行运行时"
                          + ("，仅保留 %d 个目标 ABI" % len(_kept)
                             if _plat else "") + "）")
    except (OSError, FileNotFoundError, ValueError) as e:
        print(f"⚠️  运行时随行复制失败: {e}")
    if not args.quiet:
        print(f"\n完成: {ok_count} 成功 / {fail_count} 失败 → {outdir}"
              + (f"（--exclude 跳过 {_skipped} 个文件）" if _skipped else ""))
        if seen_langs & {"java", "csharp"}:
            from apelock.harden import harden_hint
            for hint_lang in ("java", "csharp"):
                if hint_lang in seen_langs:
                    print(f"后续: {harden_hint(hint_lang)}")
    if getattr(args, "ci", False):
        import json
        print(json.dumps({"status": "ok" if fail_count == 0 else "fail",
                          "output": outdir, "ok": ok_count,
                          "fail": fail_count}, ensure_ascii=False))
    return 0 if fail_count == 0 else 1


