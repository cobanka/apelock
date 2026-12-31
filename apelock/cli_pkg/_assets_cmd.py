from apelock.cli_pkg._common import *  # noqa: F401,F403

def _asset_keys(args):
    """解析 assets 子命令的密钥三元组 (bind_fp, outer_key, code_seed)。"""
    bind_fp = args.bind or ""
    outer = b""
    if getattr(args, "outer_key", ""):
        outer = bytes.fromhex(args.outer_key)
    elif getattr(args, "outer_key_env", ""):
        import os as _os
        v = _os.environ.get(args.outer_key_env, "")
        if v:
            outer = bytes.fromhex(v)
    if outer and len(outer) != 32:
        raise ValueError("外部密钥须为 64 位 hex（32 字节）")
    seed = b""
    cs = getattr(args, "code_seed", "") or ""
    if cs:
        if cs.startswith("@"):
            with open(cs[1:], "rb") as f:
                seed = f.read()
        else:
            seed = bytes.fromhex(cs)
        if len(seed) != 32:
            raise ValueError("代码种子须为 32 字节")
    return bind_fp, outer, seed




# ================================================================ v1.9 子命令

def cmd_vm_coverage(args) -> int:
    """vm-coverage：报告源码中各函数的保护归属（C-VM / Py-VM / dyn / 回退+原因）。

    v1.11.68：``--json`` 输出机器可读结果（``-o`` 落文件），供 CI 卡覆盖率。
    此前只有人类可读的表格，CI 要判断「C-VM 占比是否达标」只能抓 stdout
    正则——既脆又容易被告警行干扰。
    """
    import ast as _ast
    import json as _json
    if sys.version_info[:2] not in ((3, 11), (3, 12), (3, 13), (3, 14)):
        print("--vm 仅支持 3.11-3.14 构建端（当前 %d.%d）"
              % sys.version_info[:2])
        return 1
    from apelock.dynenc import analyze_functions
    src = read_source(args.input)
    tree = _ast.parse(src)
    rows = analyze_functions(tree)

    if getattr(args, "json", False):
        counts = {}
        funcs = []
        for name, kind, why in rows:
            counts[kind] = counts.get(kind, 0) + 1
            funcs.append({"name": name, "kind": kind, "reason": why})
        total = len(rows)
        cvm = counts.get("C-VM", 0)
        doc = {
            "input": args.input,
            "python": "%d.%d" % sys.version_info[:2],
            "total": total,
            "counts": counts,
            # 便于 CI 直接比对：C-VM 占全部函数的比例（0..1，无函数时为 0）
            "c_vm_ratio": (float(cvm) / total) if total else 0.0,
            "functions": funcs,
        }
        text = _json.dumps(doc, ensure_ascii=False, indent=2)
        out = getattr(args, "output", "") or ""
        if out:
            with open(out, "w", encoding="utf-8", newline="\n") as f:
                f.write(text + "\n")
            print("已写入 %s（%d 个函数）" % (out, total))
        else:
            print(text)
        return 0

    if not rows:
        print("源码中无函数")
        return 0
    print("%-28s %-10s %s" % ("函数", "归属", "原因/说明"))
    counts = {"C-VM": 0, "Py-VM": 0, "dyn-marshal": 0, "回退": 0}
    for name, kind, why in rows:
        print("%-28s %-10s %s" % (name, kind, why))
        counts[kind] = counts.get(kind, 0) + 1
    print("合计 %d：C-VM %d / Py-VM %d / dyn-marshal %d / 回退 %d"
          % (len(rows), counts["C-VM"], counts["Py-VM"],
             counts["dyn-marshal"], counts["回退"]))
    return 0


_INIT_TOML = """\
# ApeLock 保护清单（apelock init 生成，详见 docs/USAGE.md）
[protect.dyn]
# include = ["core.py:license_check"]   # 强制纳入动态加密
exclude = []                            # 强制跳过

[protect.vm]
include = []                            # 期望 VM 化的函数（require=true 时失败即构建失败）
exclude = []
require = false

[protect.flatten]
exclude = []
"""


def cmd_config(args) -> int:
    """config：查看**生效**的保护清单（全局 + 项目）与各自的来源。

    v1.11.69：全局配置 ``~/.apelock/config.toml`` 作为底层、项目
    ``apelock.toml`` 逐键覆盖。没有这个命令时，「这条排除项到底从哪来的」
    只能靠翻两个文件猜——合并层数一多就会反复踩。
    """
    import json as _json
    import os as _os
    from apelock.protect_config import global_config_path, load_config

    cfg = load_config(getattr(args, "path", "") or "", _os.getcwd())
    feats = ("dyn", "vm", "flatten", "arith", "attrcrypt", "strings")
    if getattr(args, "json", False):
        doc = {
            "global": global_config_path(),
            "project": cfg.get("_path", ""),
            "sources": cfg.get("_sources", []),
            "protect": {f: cfg[f] for f in feats},
        }
        print(_json.dumps(doc, ensure_ascii=False, indent=2))
        return 0

    gp = global_config_path()
    print("全局配置: %s" % (gp or "（无；~/.apelock/config.toml 不存在）"))
    print("项目配置: %s" % (cfg.get("_path") or "（无）"))
    any_rule = False
    for f in feats:
        c = cfg[f]
        if not (c["include"] or c["exclude"] or c["require"]):
            continue
        any_rule = True
        print("  [protect.%s] include=%s exclude=%s%s"
              % (f, c["include"] or "[]", c["exclude"] or "[]",
                 "  require=true" if c["require"] else ""))
    if not any_rule:
        print("  （没有任何保护规则——全部走默认策略）")
    return 0


def cmd_init(args) -> int:
    """init：生成 apelock.toml 推荐配置模板。"""
    out = args.output or "apelock.toml"
    if os.path.exists(out) and not args.force:
        print("已存在 %s（--force 覆盖）" % out)
        return 1
    with open(out, "w", encoding="utf-8") as f:
        f.write(_INIT_TOML)
    print("已生成 %s；配合 --protect-config 或自动向上查找生效" % out)
    return 0


def cmd_deliver_check(args) -> int:
    """deliver-check：交付目录配套核对（产物/许可证/运行时/资源）。"""
    problems = []
    prod = args.product
    if not os.path.isfile(prod):
        print("❌ 产物不存在: %s" % prod)
        return 1
    print("✅ 产物: %s" % prod)
    lic = args.lic or (prod + ".lic")
    if args.pubkey:
        if not os.path.isfile(lic):
            problems.append("缺少许可证 %s" % lic)
        else:
            from apelock.license import load_public_key_raw, verify_license_text
            try:
                pub = load_public_key_raw(args.pubkey)
                ok, info = verify_license_text(pub, open(lic, encoding="utf-8").read())
                if ok:
                    print("✅ 许可证验签通过: %s" % lic)
                else:
                    problems.append("许可证验签失败: %s" % info)
            except Exception as e:
                problems.append("许可证读取失败: %s" % e)
    elif os.path.isfile(lic):
        print("ℹ️ 发现 %s（未给 --pubkey，跳过验签）" % lic)
    # v1.11.40：交付清单 Ed25519 detached 签名校验
    ddir = os.path.dirname(os.path.abspath(prod))
    if os.path.isfile(os.path.join(ddir, "DELIVERY_MANIFEST.json")):
        if not args.pubkey:
            print("ℹ️ 发现交付清单（未给 --pubkey，跳过签名校验）")
        else:
            from apelock.deliver import verify_delivery_manifest
            okm, mmsg = verify_delivery_manifest(ddir, args.pubkey)
            if okm:
                print("✅ 交付清单签名校验通过")
            else:
                problems.append("交付清单签名校验失败: %s" % mmsg)
    rt_dir = args.runtime_dir or "apelock_runtime"
    if os.path.isdir(rt_dir):
        import importlib.machinery as _im
        suffix = _im.EXTENSION_SUFFIXES[0]
        has_bin = any(n.startswith("apelockrt.") and n.endswith((".pyd", ".so"))
                      for n in os.listdir(rt_dir))
        if has_bin:
            match = any(n.endswith(suffix)
                        for n in os.listdir(rt_dir))
            print("✅ 运行时目录: %s（%s当前解释器 ABI）"
                  % (rt_dir, "匹配" if match else "⚠️ 不匹配——按目标机核对"))
        if os.path.isfile(os.path.join(rt_dir, "salt.bin")):
            problems.append("运行时目录含 salt.bin——构建端机密，禁止随产物分发！")
    ape = getattr(args, "ape", "")
    if ape and os.path.isfile(ape):
        if args.pubkey or args.bind or args.outer_key_env:
            try:
                from apelock.assets import AssetBundle
                b = AssetBundle(ape, bind_fp=args.bind or "",
                                outer_key=bytes.fromhex(
                                    __import__("os").environ.get(
                                        args.outer_key_env or "_", "") or "0" * 64))
                n = b.verify_all()
                print("✅ 资源容器: %s（%d 文件）" % (ape, n))
            except Exception as e:
                problems.append("资源容器校验失败: %s" % e)
        else:
            print("ℹ️ 发现 %s（未给密钥参数，跳过校验）" % ape)
    if problems:
        for p_ in problems:
            print("❌ %s" % p_)
        return 1
    print("交付核对通过 ✅")
    return 0


def cmd_watermark(args) -> int:
    """watermark：AI 输出水印 CLI（float32/图像 uint8/token ids）。"""
    from apelock import aiwm
    key = args.key.encode("utf-8").ljust(32, b"\0")[:32]
    data = open(args.input, "rb").read()
    if args.action == "embed":
        out = aiwm.embed_robust(data, key) if args.kind == "image" else \
            aiwm.embed(aiwm._np().frombuffer(data, dtype="<f4").copy(), key)
        if args.kind != "image":
            out = out.tobytes()
        with open(args.output or (args.input + ".wm"), "wb") as f:
            f.write(out if isinstance(out, bytes) else out.tobytes())
        print("已嵌入水印 → %s（kind=%s）" % (args.output or args.input + ".wm", args.kind))
        return 0
    if args.action == "detect":
        if args.kind == "ids":
            ids = [int(x) for x in data.split() if x.strip().isdigit()]
            m, c = aiwm.detect_text_watermark(key, ids)
        elif args.kind == "image":
            m, c = aiwm.detect_robust(data, key)
        else:
            m, c = aiwm.detect(aiwm._np().frombuffer(data, dtype="<f4"), key)
        print("%s 置信度 %.3f（阈值 0.62）" % ("✅ 含水印" if m else "❌ 未检出", c))
        return 0 if m else 2
    print("用法: watermark embed|detect --kind float32|image|ids ...")
    return 1


def cmd_assets(args) -> int:
    """APE-Asset 资源加密容器（与代码线同信任根；v1.2 分块/压缩/种子）。"""
    from apelock.assets import (AssetBundle, pack_bundle,
                                read_manifest_unverified)
    try:
        bind_fp, outer, seed = _asset_keys(args)
    except (ValueError, OSError) as e:
        print("错误: %s" % e)
        return 1

    if args.action == "pack":
        if not os.path.isdir(args.input):
            print("错误: %s 不是目录" % args.input)
            return 1
        from apelock.asset_protocol import TARGET_PROFILES
        target = getattr(args, "target", "desktop") or "desktop"
        force_v1 = target == "k230"
        chunk_bytes = max(0, getattr(args, "chunk_size", 0) or 0) * 1024 * 1024
        compress = bool(getattr(args, "compress", False))
        chunk_compress = bool(getattr(args, "chunk_compress", False))
        if force_v1 and (chunk_bytes or compress or chunk_compress):
            print("错误: --target k230（mcu-v1）仅支持 APEASSET1 单块未压缩，"
                  "不能与 --chunk-size / --compress / --chunk-compress 同用")
            return 1
        try:
            info = pack_bundle(
                args.input, args.output,
                bind_fp=bind_fp, outer_key=outer,
                code_seed=seed,
                allow_unbound=bool(getattr(args, "allow_unbound", False)),
                exclude=tuple(getattr(args, "exclude", []) or ()),
                chunk_size=0 if force_v1 else chunk_bytes,
                compress=False if force_v1 else compress,
                chunk_compress=False if force_v1 else chunk_compress,
                force_v1=force_v1)
        except (ValueError, OSError) as e:
            print("错误: %s" % e)
            return 1
        print("🔒 assets %s  (%d 文件, %d B, 格式 v%d, profile %s)" %
              (args.output, info["files"], info["bytes"], info["format"],
               TARGET_PROFILES.get(target, target)))
        print("   build_id: %s（多态溯源用）" % info["build_id"])
        if seed:
            print("   code_seed: 已绑定（解锁需被保护代码提供同一种子）")
        return 0

    if args.action == "watermark":
        from apelock.assets import AssetBundle, pack_bundle_from_map
        from apelock import aiwm as _wm
        if not os.path.isfile(args.input):
            print("错误: %s 不是容器文件" % args.input)
            return 1
        name = getattr(args, "name", "") or ""
        key_hex = getattr(args, "watermark_key", "") or ""
        if not name or not key_hex:
            print("错误: watermark 需要 --name 与 --watermark-key")
            return 1
        key = key_hex.encode("utf-8")
        b = AssetBundle(args.input, bind_fp=bind_fp, outer_key=outer,
                        code_seed=seed)
        if name not in b.names():
            print("错误: 资源 %s 不在容器中" % name)
            return 1
        data = b.read(name)
        # kind 检测：.npy → 数组加载/嵌入；.f32 → float32；其他 → 原始字节嵌入
        import numpy as _np
        if name.endswith(".npy"):
            arr = _np.load(io.BytesIO(data))
            if arr.dtype == _np.uint8:
                marked = _wm.embed_image(arr, key)
            else:
                marked = _wm.embed(arr.astype(_np.float32), key)
            buf = io.BytesIO()
            _np.save(buf, marked)
            new_data = buf.getvalue()
        elif name.endswith(".f32"):
            arr = _np.frombuffer(data, dtype=_np.float32)
            marked = _wm.embed(arr, key)
            new_data = marked.tobytes()
        else:
            print("错误: watermark 支持 .npy / .f32 文件（视频帧请用"
                  " aiwm.embed_frames + assets delta 更新）")
            return 1
        files = {n2: b.read(n2) for n2 in b.names() if n2 != name}
        files[name] = new_data
        info = pack_bundle_from_map(
            files, args.output, bind_fp=bind_fp, outer_key=outer,
            code_seed=seed, chunk_size=max(0, getattr(args, "chunk_size", 0)
                                           or 0) * 1024 * 1024,
            compress=bool(getattr(args, "compress", False)))
        print("✅ assets watermark %s → %s（%d B）"
              % (name, args.output, info["bytes"]))
        return 0

    if args.action == "verify":
        b = AssetBundle(args.input, bind_fp=bind_fp, outer_key=outer,
                        code_seed=seed)
        if getattr(args, "fast", False):
            info = b.verify_fast(samples=getattr(args, "samples", 2) or 2)
            print("✅ 快速校验 %d 文件 / %d 采样块（格式 v%d，profile python）"
                  % (info["files"], info["chunks_checked"], b._fmt))
            return 0
        n = b.verify_all()
        print("✅ %d 个资源完整性校验通过（格式 v%d，profile python）"
              % (n, b._fmt))
        return 0

    if args.action == "info":
        try:
            manifest, magic = read_manifest_unverified(args.input)
        except (ValueError, OSError) as e:
            if "v3" in str(e) or "加密" in str(e):
                # v3 容器清单已加密——提示用 AssetBundle 解锁
                print("%s（v3 加密容器——清单已加密，须用 AssetBundle + 密钥解锁）"
                      % args.input)
                return 0
            print("错误: %s" % e)
            return 1
        print("容器  : %s（格式 v%d）" % (
            args.input, 2 if magic.endswith(b"2\n") else 1))
        print("build_id: %s" % manifest.get("build_id", "?"))
        print("文件  : %d 个" % len(manifest.get("files", [])))
        total = 0
        for e in manifest.get("files", []):
            total += e.get("size", 0)
            extra = ""
            if e.get("comp"):
                extra += " [zlib]"
            if "chunks" in e:
                extra += " [%d 块]" % len(e["chunks"])
            print("  %-40s %10d B%s  fp=%s…"
                  % (e["name"], e.get("size", 0), extra,
                     e.get("fingerprint", "")[:8]))
        print("明文合计: %d B" % total)
        try:
            b = AssetBundle(args.input, bind_fp=bind_fp, outer_key=outer,
                            code_seed=seed)
            print("清单校验: ✅ 通过（密钥/绑定匹配）")
            del b
        except ValueError as e:
            if bind_fp or outer or seed:
                print("清单校验: ❌ %s" % e)
            else:
                print("清单校验: ⚠️ 未校验（未提供 --bind/--outer-key/"
                      "--code-seed；清单可能被替换）")
        return 0

    if args.action == "delta":
        from apelock.asset_delta import pack_delta
        if not os.path.isdir(args.input):
            print("错误: %s 不是目录" % args.input)
            return 1
        if not args.base or not os.path.isfile(args.base):
            print("错误: delta 需要 --base 指向旧容器文件")
            return 1
        try:
            info = pack_delta(args.input, args.base, args.output,
                              bind_fp=bind_fp, outer_key=outer,
                              code_seed=seed,
                              chunk_size=max(0, getattr(args, "chunk_size", 0)
                                             or 0) * 1024 * 1024,
                              compress=bool(getattr(args, "compress", False)),
                              chunk_compress=bool(
                                  getattr(args, "chunk_compress", False)))
        except (ValueError, OSError) as e:
            print("错误: %s" % e)
            return 1
        d = info["diff"]
        print("🔄 assets delta %s（基底 %s）" % (args.output,
                                                 info["base_build_id"]))
        print("   changed=%d added=%d removed=%d unchanged=%d"
              % (len(d["changed"]), len(d["added"]),
                 len(d["removed"]), len(d["unchanged"])))
        print("   增量包: %d 文件, %d B, 格式 v%d, build_id=%s"
              % (info["files"], info["bytes"], info["format"],
                 info["build_id"]))
        cd = info.get("chunk_delta") or {}
        if cd:
            print("   块级增量: %d 文件 / %d 块（仅变化块入包）"
                  % (len(cd), sum(len(v["sent"]) for v in cd.values())))
        return 0

    if args.action == "apply-delta":
        from apelock.asset_delta import apply_delta
        if not os.path.isfile(args.input):
            print("错误: %s 不是容器文件" % args.input)
            return 1
        if not args.delta or not os.path.isfile(args.delta):
            print("错误: apply-delta 需要 --delta 指向增量容器文件")
            return 1
        try:
            info = apply_delta(args.input, args.delta, args.output,
                               bind_fp=bind_fp, outer_key=outer,
                               code_seed=seed,
                               chunk_size=max(0, getattr(args, "chunk_size", 0)
                                              or 0) * 1024 * 1024,
                               compress=bool(getattr(args, "compress", False)),
                               chunk_compress=bool(
                                   getattr(args, "chunk_compress", False)))
        except (ValueError, OSError) as e:
            print("错误: %s" % e)
            return 1
        print("✅ assets apply-delta %s（合并基底 %s）"
              % (args.output, info["base_build_id"]))
        print("   新全量包: %d 文件, %d B, 格式 v%d；丢弃 removed=%d"
              % (info["files"], info["bytes"], info["format"],
                 len(info["removed"])))
        if info.get("chunk_files"):
            print("   块级重建: %d 文件" % len(info["chunk_files"]))
        return 0

    print("错误: 未知 action %r" % args.action)
    return 1


if __name__ == "__main__":
    sys.exit(main())
