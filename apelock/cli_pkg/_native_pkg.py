from apelock.cli_pkg._common import *  # noqa: F401,F403
from apelock.cli_pkg._common import _opts_from_args, _warn_license_offline_boundary  # noqa: F401

def _reject_native_options(args, label: str, collect: bool = False):
    bad = []
    for attr, flag in (("private", "--private"), ("restrict", "--restrict"),
                       ("anti_dump", "--anti-dump")):
        if getattr(args, attr, False):
            bad.append(flag)
    if getattr(args, "rounds", 2) != 2:
        bad.append("--rounds")
    if getattr(args, "salt", ""):
        bad.append("--salt")
    if getattr(args, "wrap_mode", False):
        bad.append("--wrap-mode")
    if getattr(args, "runtime_patch", ""):
        bad.append("--runtime-patch")
    if getattr(args, "hooks_dir", ""):
        bad.append("--hooks-dir")
    if bad and not collect:
        raise ValueError("%s 由 Nuitka 编译，不支持 %s；"
                         "这些选项只适用于 pack/dir 的加载器路线"
                         % (label, "、".join(bad)))
    return bad


def _collect_gate_flags(args) -> list:
    """门禁/加载器/变换类选项 → 模块级 native 不支持它们的旗标名列表。"""
    flags = []
    checks = (
        ("license", "--license", None), ("lic_name", "--lic-name", None),
        ("expiry", "--expiry", None), ("bind", "--bind", None),
        ("keybind", "--keybind", None), ("salt", "--salt", None),
        ("outer_key", "--outer-key", None),
        ("outer_key_file", "--outer-key-file", None),
        ("revoke_file", "--revoke-file", None), ("product", "--product", None),
        ("time_source", "--time-source", "system"),
        ("anti_debug", "--anti-debug", None),
        ("anti_dump", "--anti-dump", None), ("anti_vm", "--anti-vm", None),
        ("private", "--private", None), ("restrict", "--restrict", None),
        ("strings", "--strings", None), ("flatten", "--flatten", None),
        ("assert_call", "--assert-call", None),
        ("assert_import", "--assert-import", None),
        ("rt", "--rt c", "py"), ("cipher", "--cipher", "prf"),
        ("obf_code", "--obf-code 2", 1), ("jit", "--jit", None),
        ("obf_mode", "--obf-mode", "default"),
        ("wrap_mode", "--wrap-mode", None),
        ("runtime_patch", "--runtime-patch", None),
        ("hooks_dir", "--hooks-dir", None),
    )
    for attr, flag, neutral in checks:
        v = getattr(args, attr, None)
        if v is None:
            continue
        if neutral is None:
            if v:
                flags.append(flag)
        elif v != neutral:
            flags.append(flag)
    for attr, flag in (("rft", "--rft"), ("rft_all", "--rft-all"),
                       ("rft_methods", "--rft-methods"),
                       ("rft_attributes", "--rft-attributes"),
                       ("rename", "--rename"), ("rename_global",
                                                "--rename-global")):
        if getattr(args, attr, False):
            flags.append(flag)
    return flags


def cmd_native(args) -> int:
    if getattr(args, "lang", "auto") not in ("auto", "python"):
        print("❌ native 只支持 Python 源码")
        return 1
    try:
        # v1.11.52：一次性收集 native 路线的全部选项冲突并单条报出，
        # 避免用户按报错逐轮删选项（每轮只提示一个冲突）。
        conflicts = []
        if getattr(args, "cipher", "prf") != "prf":
            conflicts.append("--cipher（native 由 Nuitka 编译，不使用该选项）")
        conflicts.extend(_reject_native_options(args, "native", collect=True))
        if (getattr(args, "rft", False) or getattr(args, "rft_all", False)
                or getattr(args, "rft_methods", False)
                or getattr(args, "rft_attributes", False)
                or getattr(args, "rename_global", False)):
            conflicts.append("--rft*（native 只支持单文件，项目级 RFT 请用"
                             " dir --rft）")
        if getattr(args, "rft_only", False):
            conflicts.append("--rft-only（native 不做 --rft-only；请用"
                             " pack/dir --rft-only 产出纯源码后再自行交给"
                             " Nuitka 或审计管线）")
        if getattr(args, "rt", "c") == "c":
            conflicts.append("--rt c（native 已是原生编译；需要 C 运行时"
                             "门禁请用 pack --rt c）")
        if conflicts:
            raise ValueError("native 路线不支持的选项：%s"
                             % "；".join(conflicts))
        # v1.11.6 P1.4：--assets 自动把 .ape 容器作为数据文件打包
        assets_list = list(getattr(args, "assets", []) or [])
        for a in assets_list:
            if not os.path.isfile(a):
                raise ValueError("--assets 文件不存在: %s" % a)
        nuitka_extra = ["--include-data-files=%s=%s" % (
            os.path.abspath(a), os.path.basename(a)) for a in assets_list]
        mods = list(getattr(args, "module", []) or [])
        if mods:
            bad = []
            if getattr(args, "onefile", False):
                bad.append("--onefile")
            if getattr(args, "standalone", False):
                bad.append("--standalone")
            if getattr(args, "output_name", ""):
                bad.append("--output-name")
            if getattr(args, "keep_source", False):
                bad.append("--keep-source")
            gate = _collect_gate_flags(args)
            if bad or gate:
                raise ValueError(
                    "native --module 是纯模块编译（无门禁，门禁在入口加载器），"
                    "不支持：%s" % "、".join(bad + gate))
            engine = (getattr(args, "module_engine", "nuitka")
                      or "nuitka").strip().lower()
            out_base = getattr(args, "output_dir", "") or "dist"
            jobs = [(m, out_base) for m in mods]
            if engine == "cython":
                from apelock.cython_tool import build_modules
                entries = build_modules(jobs)
                print(f"🐍 Cython 模块完成: {len(entries)} 个 → {out_base}")
                for e in entries:
                    print(f"   {e['src']} → {e['file']}"
                          f"（Cython {e['cython']}，Apache-2.0）")
                print("   说明: Cython 只覆盖可静态编译的 Python 子集；"
                      "门禁仍应放在入口加载器")
                return 0
            from apelock.native import build_native_modules
            entries = build_native_modules(
                jobs, nuitka_args=tuple(getattr(args, "nuitka_arg", []) or ()),
                allow_untested_nuitka=bool(
                    getattr(args, "allow_untested_nuitka", False)))
            print(f"🔥 原生扩展模块完成: {len(entries)} 个 → {out_base}")
            for e in entries:
                print(f"   {e['src']} → {e['file']}")
                if e["smoke"]:
                    print(f"   ⚠️  冒烟导入失败（模块可能依赖未同时交付的兄弟模块）:"
                          f" {e['smoke'][:200]}")
            print("   说明: 模块级 native 不可逆，但保护粒度是模块级而非函数级；")
            print("         无许可证门禁——请把门禁放在入口程序（pack/dir 加壳）")
            return 0
        args.lang = "python"
        opts = _opts_from_args(args, defer_salt=True)
        opts.lang = "python"
        opts.rt = "py"
        if getattr(opts, "jit", False):
            print("⚠️  --jit 尚未实现：Nuitka 已生成原生机器码，本次构建"
                  "不会启用 JIT（该开关仅为兼容保留）")
        from apelock.native import build_native
        onefile = bool(getattr(args, "onefile", False))
        standalone = bool(getattr(args, "standalone", False)) or not onefile
        info = build_native(
            args.input, opts,
            out_dir=getattr(args, "output_dir", "") or "",
            onefile=onefile,
            standalone=standalone,
            output_name=getattr(args, "output_name", "") or "",
            nuitka_args=tuple(
                list(getattr(args, "nuitka_arg", []) or []) + nuitka_extra),
            keep_source=bool(getattr(args, "keep_source", False)),
            allow_untested_nuitka=bool(
                getattr(args, "allow_untested_nuitka", False)),
        )
    except Exception as e:      # noqa: BLE001
        print(f"❌ native 构建失败: {e}")
        return 1
    print(f"🔥 原生编译完成: {info['output_dir']}")
    print(f"   源文件: {info['source']}")
    print(f"   命令:   {' '.join(info['command'][:6])} ...")
    if info.get("exe"):
        print(f"   产物:   {info['exe']}")
    if info.get("sha256"):
        print(f"   SHA256: {info['sha256']}（sidecar: {info['exe']}.sha256）")
        print("   提示:   apelock sign-exe <exe> --pfx ... 做 Authenticode 签名"
              "（哈希 sidecar 可用于分发前核验）")
    if info.get("manifest"):
        print(f"   清单:   {info['manifest']}")
    if info.get("nuitka"):
        from apelock.nuitka_tool import license_line
        print("   工具:   " + license_line(info["nuitka"].get("version", "")))
    print("   说明:   Nuitka 只能编译当前平台/当前 CPython；许可证/绑定/外部密钥"
          "由合并到源码顶部的门禁执行")
    _smoke_sec = float(getattr(args, "smoke", 0) or 0)
    if _smoke_sec > 0:
        # 产物定位修复后：smoke 只用 build_native 返回的权威路径。
        # 旧实现在此按 output_name / 输入 stem 重拼路径，漏掉 Nuitka
        # standalone 的 <stem>_apelock.dist/ 目录层 → 编译成功却
        # FileNotFoundError、退出码 1；Popen 异常还会裸奔成 traceback。
        exe = info.get("exe") or ""
        if not exe or not os.path.isfile(exe):
            print("❌ 冒烟失败：构建未返回可定位的产物路径"
                  "（不自行拼接；请检查 Nuitka 输出目录）")
            return 1
        from apelock.smoke import post_build_smoke
        try:
            sok, sdetail = post_build_smoke(exe, seconds=_smoke_sec)
        except Exception as e:      # noqa: BLE001
            print("❌ 冒烟执行失败：%s: %s" % (type(e).__name__, e))
            return 1
        print("   %s 冒烟: %s" % ("✅" if sok else "❌", sdetail))
        if not sok:
            return 1
    return 0


def cmd_package(args) -> int:
    if getattr(args, "spec", ""):
        # v1.11.21：PyInstaller spec 模板生成（复杂项目手工接装的起点）
        from ..pyspec import write_spec
        try:
            info = write_spec(args.input, args.spec,
                              getattr(args, "output_name", ""))
        except ValueError as e:
            print(f"❌ {e}")
            return 1
        print(f"✅ PyInstaller spec 已生成: {info['spec']}")
        print(f"   入口: {info['entry']}（应为已锁定产物）")
        print(f"   datas: {info['datas']} 项（apelock_runtime/.lic 自动探测）")
        print("   按项目手工调整后: pyinstaller <spec>")
        return 0
    try:
        fmt = args.format
        if (getattr(args, "rft", False) or getattr(args, "rft_all", False)
                or getattr(args, "rft_methods", False)
                or getattr(args, "rft_attributes", False)
                or getattr(args, "rename_global", False)):
            raise ValueError("package 不做项目级 RFT；请先用 dir --rft 生成目录再打包")
        if getattr(args, "rft_only", False):
            raise ValueError("package 不做 --rft-only；请先用 pack/dir --rft-only"
                             "产出纯源码，再对输出目录打包")
        if fmt != "launcher":
            bad = []
            if getattr(args, "bundle_python", False):
                bad.append("--bundle-python")
            if getattr(args, "bundle_exclude", None):
                bad.append("--bundle-exclude")
            if getattr(args, "bundle_stdlib_only", False):
                bad.append("--bundle-stdlib-only")
            if getattr(args, "keep_launcher_source", False):
                bad.append("--keep-launcher-source")
            if getattr(args, "python_home", ""):
                bad.append("--python-home")
            for attr, flag in (
                    ("launcher_product", "--launcher-product"),
                    ("launcher_company", "--launcher-company"),
                    ("launcher_description", "--launcher-description"),
                    ("launcher_file_version", "--launcher-file-version"),
                    ("launcher_copyright", "--launcher-copyright")):
                if getattr(args, attr, ""):
                    bad.append(flag)
            if bad:
                raise ValueError("%s 仅用于 --format launcher"
                                 % "、".join(bad))
        if fmt == "launcher":
            if getattr(args, "onefile", False):
                raise ValueError(
                    "launcher 的 EXE 本身即单文件；加载器与 apelock_runtime/ "
                    "必须同目录分发，不能用 --onefile 合并")
            if getattr(args, "standalone", False):
                raise ValueError("launcher 不支持 --standalone；默认就是"
                                 " 目录布局（EXE + 加载器 + 运行时）")
            if ((getattr(args, "bundle_exclude", None)
                 or getattr(args, "bundle_stdlib_only", False))
                    and not getattr(args, "bundle_python", False)):
                raise ValueError("--bundle-exclude/--bundle-stdlib-only "
                                 "需要同时指定 --bundle-python")
            _lv = getattr(args, "launcher_file_version", "") or ""
            if _lv and not any(ch.isdigit() for ch in _lv):
                raise ValueError(
                    "--launcher-file-version 必须是数字版本号"
                    "（如 %s），收到: %s" % (VERSION, _lv))
        if fmt == "nuitka" and getattr(args, "rt", "py") == "c":
            raise ValueError("package --format nuitka 不使用 --rt c；"
                             "需要 C 运行时请用 --format pyinstaller 或 pack")
        if fmt == "nuitka":
            if getattr(args, "cipher", "prf") != "prf":
                raise ValueError("package --format nuitka 不使用 --cipher")
            _reject_native_options(args, "package --format nuitka")
        if fmt == "wheel":
            if getattr(args, "rt", "py") == "c":
                raise ValueError("package --format wheel 不使用 --rt c；"
                                 "需要 C 运行时请用 --format pyinstaller 或 pack")
            bad = []
            for attr, flag in (("license", "--license"),
                               ("lic_name", "--lic-name"),
                               ("expiry", "--expiry"),
                               ("bind", "--bind"), ("keybind", "--keybind"),
                               ("outer_key", "--outer-key"),
                               ("revoke_file", "--revoke-file"),
                               ("product", "--product"), ("private", "--private"),
                               ("restrict", "--restrict"),
                               ("anti_dump", "--anti-dump"),
                               ("anti_vm", "--anti-vm"),
                               ("assert_import", "--assert-import")):
                if getattr(args, attr, None):
                    bad.append(flag)
            if getattr(args, "time_source", "system") != "system":
                bad.append("--time-source")
            if bad:
                raise ValueError("package --format wheel 只做逐模块加载器混淆，"
                                 "不支持 %s；这些选项请用 pack/dir 或 "
                                 "--format pyinstaller" % "、".join(bad))
        args.lang = "python"
        opts = _opts_from_args(args, defer_salt=(fmt in ("nuitka", "wheel")))
        opts.lang = "python"
        if fmt in ("nuitka", "wheel"):
            opts.rt = "py"
        if fmt in ("pyinstaller", "nuitka", "launcher"):
            _warn_license_offline_boundary(opts,
                                           getattr(args, "quiet", False))
        if (fmt == "pyinstaller" and getattr(args, "onefile", False)
                and (getattr(opts, "license_pub", b"")
                     or getattr(opts, "anti_dump", False)
                     or getattr(opts, "private", False)
                     or getattr(opts, "restrict", False))):
            print("⚠️  --onefile 会在每次启动时解压到临时目录；高安全档/"
                  "许可证门禁建议改用目录模式（去掉 --onefile），以便"
                  "文件自绑定、签名校验与 .lic 同目录发现",
                  file=sys.stderr)
        if getattr(opts, "jit", False):
            print("⚠️  --jit 尚未实现：本次打包不会生成 JIT 机器码"
                  "（兼容占位；性能需求请用 --bcc-functions / --vm）")
        from apelock.package import build_package
        version_info = {}
        if fmt == "launcher":
            for key, attr in (
                    ("product", "launcher_product"),
                    ("company", "launcher_company"),
                    ("description", "launcher_description"),
                    ("version", "launcher_file_version"),
                    ("copyright", "launcher_copyright")):
                val = getattr(args, attr, "") or ""
                if val:
                    version_info[key] = val
        info = build_package(
            fmt, args.input, opts,
            out_dir=getattr(args, "output_dir", "dist") or "dist",
            onefile=bool(getattr(args, "onefile", False)),
            standalone=bool(getattr(args, "standalone", False)),
            output_name=getattr(args, "output_name", "") or "",
            extra=tuple(getattr(args, "extra", []) or ()),
            bundle_python=bool(getattr(args, "bundle_python", False)),
            bundle_exclude=tuple(getattr(args, "bundle_exclude", []) or ()),
            bundle_stdlib_only=bool(
                getattr(args, "bundle_stdlib_only", False)),
            keep_source=bool(getattr(args, "keep_launcher_source", False)),
            python_home=getattr(args, "python_home", "") or "",
            version_info=version_info,
            allow_untested_nuitka=bool(
                getattr(args, "allow_untested_nuitka", False)),
        )
    except Exception as e:      # noqa: BLE001
        print(f"❌ 打包失败: {e}")
        return 1
    print(f"📦 打包完成（{info.get('format')}）: {info.get('output_dir')}")
    if info.get("wheels"):
        for w in info["wheels"]:
            print(f"   wheel: {w}")
    if info.get("exe"):
        print(f"   EXE: {info['exe']}")
    if info.get("sha256"):
        print(f"   SHA256: {info['sha256']}（sidecar: {info['exe']}.sha256）")
    if info.get("manifest"):
        print(f"   清单:   {info['manifest']}")
    if info.get("nuitka"):
        from apelock.nuitka_tool import license_line
        print("   工具:   " + license_line(info["nuitka"].get("version", "")))
    if info.get("version_resource"):
        print("   版本资源: 已嵌入（VERSIONINFO）")
    elif info.get("version_resource_error"):
        print(f"   版本资源: 未嵌入（{info['version_resource_error']}）")
    if info.get("locked_file"):
        print(f"   加载器: {info['locked_file']}")
    if info.get("locked_stats") is not None:
        st = info["locked_stats"]
        print(f"   混淆: 字符串×{st.n_strings} 重命名×{st.n_renamed} "
              f"平坦化×{st.n_flattened} 断言×{st.n_asserted}")
    bundled = info.get("bundled_python")
    if bundled:
        mb = bundled.get("bytes", 0) / (1024 * 1024)
        print(f"   随包 Python: {bundled.get('dest')} "
              f"（{bundled.get('files', 0)} 文件, {mb:.1f} MB）")
        excludes = bundled.get("exclude") or []
        if excludes:
            print(f"     已排除: {', '.join(excludes)}")
    print("   提示: 打包工具只分析加载器头部保留的顶层 import；"
          "动态 import 请显式加入打包参数")
    return 0


def cmd_rust_rt(args) -> int:
    """Rust 运行时工具（v1.11.61）：自检 / fail-closed 校验运行时目录。"""
    import json as _json
    from apelock import rust_rt
    if getattr(args, "selftest", False):
        try:
            res = rust_rt.selftest()
        except Exception as e:      # noqa: BLE001
            print(f"❌ {e}")
            return 1
        print(res.get("stdout") or res.get("stderr"))
        return 0 if res.get("ok") else 1
    verify_dir = getattr(args, "verify", "") or ""
    if verify_dir:
        try:
            report = rust_rt.verify_runtime_dir(verify_dir)
        except Exception as e:      # noqa: BLE001
            print(f"❌ {e}")
            return 1
        print(_json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report.get("ok") else 1
    info = rust_rt.status()
    if not info.get("available"):
        print(f"❌ {info.get('hint') or 'apelock-rt 未构建'}")
        return 1
    print(f"Rust 运行时: {info.get('version')} ({info.get('path')})")
    print("   自检: apelock rust-rt --selftest")
    print("   校验: apelock rust-rt --verify apelock_runtime")
    return 0


def cmd_gui(args) -> int:
    from apelock.gui import main as gui_main
    return gui_main()


