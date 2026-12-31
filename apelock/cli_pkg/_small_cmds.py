from apelock.cli_pkg._common import *  # noqa: F401,F403

def cmd_build_runtime(args) -> int:
    from apelock.rt import build_runtime
    from apelock.cli_pkg._common import _load_plugins_cfg
    try:
        info = build_runtime(args.dir or "apelock_runtime",
                             salt=args.salt or "",
                             sign_key=getattr(args, "key", "") or "",
                             new_salt=getattr(args, "new_salt", False),
                             # v1.11.69：插件 post_runtime 挂载点
                             plugins_config=_load_plugins_cfg(
                                 getattr(args, "config", ""), os.getcwd()))
    except Exception as e:      # noqa: BLE001
        print(f"❌ {e}")
        return 1
    print(f"🔨 C 运行时已构建: {info['dir']}/")
    print(f"   二进制: {info['binary']}")
    print(f"   盐:     {info['salt_hex'][:16]}… (salt.bin，pack 端派生密钥用，勿随产物分发)")
    print(f"   解释器: Python {info.get('python')}  扩展后缀 {info.get('ext')}")
    if info.get("signed"):
        print(f"   签名:   ✅ {info['binary']}.sig  "
              f"(pub {info.get('pubkey_hex', '')[:16]}…)")
    else:
        print("   签名:   ⚠️  未签名——审计建议 build-runtime --key private.pem")
    if info.get("smoke_ok"):
        print(f"   冒烟:   ✅ {info.get('smoke_msg')}")
    else:
        print(f"   冒烟:   ❌ {info.get('smoke_msg')}")
        print("           ⚠️ 该二进制与目标机 Python 版本不匹配时无法 import，"
              "请在目标机同版本解释器下重新 build-runtime")
    if info.get("sidecar"):
        print(f"   ABI:    {info['sidecar']}（Darwin 架构标签，"
              "随 runtime-pack / --platform 一起走）")
    print("   用法: apelock pack 工具.py --rt c --strings ...")
    return 0


def cmd_list_platforms(args) -> int:
    """v1.11.73：列出可识别的平台标准名（不代表已有对应 ABI）。"""
    import json
    from apelock.targetplat import (standard_names, runtime_bins,
                                    read_sidecar)
    if getattr(args, "json", False):
        print(json.dumps({"standard_names": standard_names()},
                         ensure_ascii=False))
        return 0
    from apelock.targetplat import print_supported_names
    print(print_supported_names())
    rt_dir = getattr(args, "runtime_dir", "") or ""
    if rt_dir:
        bins = runtime_bins(rt_dir)
        print("\n%s 里实际有的 ABI：%s"
              % (rt_dir, ", ".join(bins) if bins else "（无）"))
        meta = read_sidecar(rt_dir).get("binaries") or {}
        if meta:
            print("架构标签：%s" % ", ".join(
                "%s=%s" % (n, (v or {}).get("arch", "?"))
                for n, v in sorted(meta.items())))
    return 0


def cmd_webui(args) -> int:
    from apelock.webui import main as _wmain
    return _wmain()


def cmd_center(args) -> int:
    """v1.11.30：打包分发中心 HTTP API（构建/签发/吊销/下载）。"""
    from apelock.packaging import serve
    return serve(host=args.host, port=args.port, token=args.token,
                 data_dir=args.data_dir,
                 keys_dir=getattr(args, "keys_dir", ""),
                 admin_user=getattr(args, "admin_user", "admin"),
                 admin_pass=getattr(args, "admin_pass", ""),
                 allow_open_trial=bool(getattr(args, "allow_open_trial",
                                               False)),
                 build_sandbox=getattr(args, "build_sandbox", "local"),
                 build_workers=getattr(args, "build_workers", 2),
                 multi_tenant=getattr(args, "multi_tenant", False),
                 trusted_proxies=getattr(args, "trusted_proxy", []),
                 force_secure_cookies=bool(getattr(
                     args, "force_secure_cookies", False)))


def cmd_licserver(args) -> int:
    """v1.11.19：License Server（吊销/清单/认证/限流/宽限可配）。"""
    from apelock.licserver import serve
    try:
        serve(args.key, args.pubkey, args.port, args.product, args.salt,
              host=args.host, grace_days=args.grace_days,
              revoke_file=args.revoke_file, state_dir=args.state_dir,
              token=args.token, rate_limit=args.rate_limit,
              allow_open_issue=bool(getattr(args, "allow_open_issue",
                                            False)),
              trust_proxy=bool(getattr(args, "trust_proxy", False)),
              client_token=getattr(args, "client_token", ""))
    except KeyboardInterrupt:
        return 0
    except Exception as e:      # noqa: BLE001
        print(f"❌ licserver: {e}")
        return 1
    return 0


def cmd_smoke(args) -> int:
    """v1.11.1：产物冒烟（门禁通过 + 载荷启动的最小可判定门线）。"""
    import json as _json
    from apelock.smoke import run_smoke
    if not os.path.isfile(args.product):
        print("错误: %s 不存在" % args.product)
        return 2
    extra = {}
    for kv in getattr(args, "env", []) or []:
        if "=" not in kv:
            print("错误: --env 需 K=V 形式: %r" % kv)
            return 2
        k, v = kv.split("=", 1)
        extra[k] = v
    try:
        info = run_smoke(args.product, seconds=args.seconds,
                         expect=args.expect, exit_code=args.exit_code,
                         env_extra=extra, gui=not getattr(args, "no_gui", False),
                         wait_output=getattr(args, "wait_output", "") or "")
    except ValueError as e:
        print("错误: %s" % e)
        return 2
    if getattr(args, "json", False):
        print(_json.dumps(info, ensure_ascii=False))
    else:
        if info["ok"]:
            if info["status"] == "alive":
                print("✅ smoke: %s 存活 %.1fs（启动成功）"
                      % (args.product, info["seconds"]))
            else:
                print("✅ smoke: %s 退出码 %d（符合期望）"
                      % (args.product, info["rc"]))
        else:
            if info["status"] == "alive":
                print("❌ smoke: %s 未在 %.1fs 内退出（期望 exit %d）"
                      % (args.product, args.seconds, args.exit_code))
            else:
                print("❌ smoke: %s 提前退出 rc=%s（期望 %s）"
                      % (args.product, info["rc"],
                         "存活" if args.expect == "alive" else args.exit_code))
        for line in info["stderr_tail"]:
            print("   stderr: %s" % line)
    return 0 if info["ok"] else 1


def cmd_doctor(args) -> int:
    from apelock.doctor import (collect_environment, dumps, format_fixes,
                                format_report, suggest_fixes)
    data = collect_environment(include_tools=not getattr(args, "no_tools", False))
    if getattr(args, "json", False):
        print(dumps(data))
        if getattr(args, "fix", False):
            print(dumps({"fixes": suggest_fixes(data)}))
    else:
        print(format_report(data))
        if getattr(args, "fix", False):
            report = format_fixes(suggest_fixes(data))
            if report:
                print(report.replace(chr(10), chr(10)))
    return 0 if data["python"]["support"]["supported"] else 1


def _harden_lang(path: str, lang: str) -> str:
    if lang and lang != "auto":
        return lang
    ext = os.path.splitext(path)[1].lower()
    if ext in (".jar", ".war", ".ear", ".apk"):
        return "java"
    if ext in (".dll", ".exe"):
        return "csharp"
    raise ValueError("无法从扩展名判断 harden 语言；请显式 --lang java|csharp")


def cmd_licgate(args) -> int:
    """v1.11.1：生成可编译的 Java/C# 许可证门禁源码。"""
    from apelock.licgate import write_gate
    from apelock.license import load_public_key_raw
    try:
        pub = load_public_key_raw(args.pubkey)
    except Exception as e:                              # noqa: BLE001
        print("错误: 读取公钥失败: %s" % e)
        return 1
    revoked = []
    if getattr(args, "revoke_file", ""):
        try:
            with open(args.revoke_file, encoding="utf-8") as f:
                revoked = [ln.strip() for ln in f
                           if ln.strip() and not ln.startswith("#")]
        except OSError as e:
            print("错误: 读取吊销列表失败: %s" % e)
            return 1
    try:
        info = write_gate(args.output, args.lang, pub,
                          product=args.product, revoked=revoked,
                          lic_name=args.lic_name,
                          fp_components=args.fp_components,
                          allow_fp_override=getattr(
                              args, "allow_fp_override", False))
    except ValueError as e:
        print("错误: %s" % e)
        return 1
    print("✅ 已生成 %s 门禁: %s" % (args.lang, info["path"]))
    print("   %s" % info["notes"])
    print("   运行端：把 .lic 与产物同目录；默认按本机指纹校验")
    if getattr(args, "allow_fp_override", False):
        print("   注意：已开启 --allow-fp-override，可用 machine_fp.txt 或 "
              "APELOCK_FP 覆盖指纹（会削弱机器绑定）")
    return 0


def cmd_harden(args) -> int:
    from apelock.harden import harden_hint, run_harden
    try:
        lang = _harden_lang(args.input, args.lang)
        info = run_harden(
            lang, args.tool, args.input, args.output or "",
            config_out=args.config_out or "",
            java_home=args.java_home or "",
            tool_cmd=args.tool_cmd or "",
            dry_run=bool(args.dry_run),
            config_only=bool(args.config_only),
            extra_args=tuple(args.extra or ()),
        )
    except Exception as e:      # noqa: BLE001
        print(f"❌ 加固失败: {e}")
        return 1

    if args.json:
        import json
        print(json.dumps({
            "status": "ok", "lang": info["lang"], "tool": info["tool"],
            "input": info["input"], "output": info["output"],
            "config": info["config"], "command": info["command_line"],
            "ran": info["ran"],
        }, ensure_ascii=False))
        return 0
    if not args.quiet:
        print(f"🛡️  {info['tool']} 配置已生成: {info['config'] or '(无需配置)'}")
        print(f"   命令: {info['command_line']}")
        if info["ran"]:
            print(f"   输出: {info['output']}")
            if info.get("stdout"):
                print(f"   stdout: {info['stdout'].strip()[:500]}")
        else:
            print("   dry-run: 未执行外部工具")
        print(f"   {harden_hint(lang)}")
    return 0


def cmd_deliver(args) -> int:
    """v1.11.12 一键交付：genkeys → issue → lock → .lic → runtime → smoke → manifest。"""
    from apelock.deliver import deliver
    if not os.path.isfile(args.input):
        print("错误: %s 不存在" % args.input)
        return 2
    if args.dry_run:
        r = deliver(args.input, args.output or "dist", args.product,
                    customer=args.customer, level=args.level,
                    expiry=args.expiry, bind=args.bind,
                    keys_dir=args.keys_dir, lic_dir=args.lic_dir,
                    license_id=args.license_id, features=args.features,
                    assets_bundle=args.assets, msg_lang=args.msg_lang,
                    smoke_sec=args.smoke, dry_run=True, log=print,
                    lic_version=getattr(args, "lic_version", 4))
        return 0
    r = deliver(args.input, args.output or "dist", args.product,
                customer=args.customer, level=args.level,
                expiry=args.expiry, bind=args.bind,
                keys_dir=args.keys_dir, lic_dir=args.lic_dir,
                license_id=args.license_id, features=args.features,
                assets_bundle=args.assets, msg_lang=args.msg_lang,
                smoke_sec=args.smoke, config_path=args.config,
                log=print, lang=getattr(args, "lang", ""),
                lic_version=getattr(args, "lic_version", 4))
    if not r["ok"]:
        print("❌ 交付失败: %s" % r.get("error", "smoke 失败"))
        return 1
    print("\n📦 交付目录: %s" % r["out_dir"])
    print("   交付清单: %s（发给客户核对 SHA256）" % r["manifest_path"])
    return 0


def cmd_quickstart(args) -> int:
    """v1.11.12 交互式上手向导：回答几个问题，产出可复制的交付命令。"""
    print("=" * 56)
    print(" ApeLock 猿锁 · 快速上手（3 个问题）")
    print("=" * 56)

    def ask(prompt, default=""):
        try:
            v = input("%s [%s]: " % (prompt, default or "回车=默认")).strip()
            return v or default
        except (EOFError, KeyboardInterrupt):
            print()
            return default

    src = ask("1) 要保护的入口文件", "app.py")
    if not os.path.isfile(src):
        print("⚠️  %s 不存在——向导结束后请修正路径再执行" % src)
    product = ask("2) 产品名", "MY-APP")
    with_lic = ask("3) 需要许可证门禁吗（y=机器绑定+有效期）", "y")
    assets_dir = ask("4) 有资源目录要打包吗（回车=跳过）", "")

    print("\n—— 以下命令可直接复制执行 ——")
    if with_lic.lower().startswith("y"):
        print("# 1. 本机指纹（发给客户的许可证绑定这个）")
        print("apelock fingerprint")
        print("\n# 2. 一键交付（自动 genkeys/签发/加壳/组装/冒烟/清单）")
        cmd = ("apelock deliver %s --product %s --customer 客户A "
               "--level L4 --expiry 2030-12-31 -o dist/" % (src, product))
        if assets_dir:
            cmd += (" && apelock assets pack %s -o dist/assets.ape "
                    "--chunk-compress" % assets_dir)
        print(cmd)
    else:
        print("# 无许可证（内网防偷窥）：")
        print("apelock lock %s --level L2 -o dist/ 2>/dev/null || "
              "apelock lock %s --level L2 -o dist/app_locked.py"
              % (src, src))
        if assets_dir:
            print("apelock assets pack %s -o dist/assets.ape "
                  "--chunk-compress" % assets_dir)
    print("\n# 3. 验证交付产物能跑起来")
    print("apelock smoke dist/app_locked.py --expect exit --exit-code 0")
    print("\n提示：把参数写进项目根的 apelock.yaml 后，交付只需 "
          "apelock deliver <入口文件>（配置成为默认值）。")
    print("\n详细文档: docs/USAGE.md ｜ 一键交付说明: apelock deliver --help")
    return 0
