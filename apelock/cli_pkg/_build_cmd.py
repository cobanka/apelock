# -*- coding: utf-8 -*-
"""build / deliver 统一编排（重构 S3.2，D1/D2 决策落地）。

D2（build 语义分流）：
  * ``build --staged`` 或 ``--config`` 指向 YAML/JSON → 旧分阶段构建
    （``buildcmd.cmd_build``，读 apelock.yaml → lock）；
  * 其余走 v2 统一流程：config_v2 加载（含 ``--profile`` 配置档，D1 子
    命令级 dest=config_profile）→ 组装 ``lock`` → 冒烟（``[build] verify``）
    → 写 ``apelock_build_report.json``。

deliver v2：``--product/--level/--expiry/--features`` 改为 None 哨兵，
缺省从 v2 配置 ``license.*`` / ``protection.level`` 填充（交付线仅支持
L1–L4，不支持 L5 在线短期票据门禁；L5 映射为 L4 并提示），否则回落旧默认
（APP / L4 / 2030-12-31），最终仍委托
旧 ``cmd_deliver``（genkeys → 签发 → lock → runtime → smoke → 清单）。
"""
import json
import os

from apelock.cli_pkg.compat import dispatch_legacy


def _is_v2_config(path):
    """D2 判定：显式配置是否按 v2 TOML 走新流程。"""
    if not path:
        return False
    ext = os.path.splitext(path)[1].lower()
    if ext in (".yaml", ".yml", ".json"):
        return False
    if ext == ".toml":
        return True
    try:                                  # 无已知扩展名：能按 TOML 解析即 v2
        from apelock.toml_subset import load_file
        return isinstance(load_file(path), dict)
    except Exception:                     # noqa: BLE001
        return False


def _find_upwards(name, start):
    d = os.path.abspath(start or os.getcwd())
    while True:
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
        parent = os.path.dirname(d)
        if parent == d:
            return ""
        d = parent


def _load_v2_config(path, start, profile=""):
    from apelock.config_v2 import ConfigError, load_config
    try:
        return load_config(path=path, start=start, profile_name=profile)
    except ConfigError as e:
        print("错误: %s" % e)
        return None


def _engine_to_lock_argv(engine, features):
    """protection.engine/features → lock 附加参数与未落地面提示。"""
    extra = []
    if engine == "c":
        extra += ["--rt", "c"]
    elif engine == "py":
        extra += ["--rt", "py"]
    elif engine == "vm":
        extra.append("--hard")
    elif engine == "bcc":
        print("[build] 提示: engine=bcc 需要函数名单；请用 "
              "`lock --bcc-functions NAMES`（本次按等级预设执行）")
    feats = (features or {})
    notes = []
    if feats.get("string_encrypt"):
        notes.append("string_encrypt: lock 默认启用 --strings")
    if feats.get("control_flow"):
        notes.append("control_flow: lock 默认启用 --flatten")
    if feats.get("anti_debug"):
        notes.append("anti_debug: L4/L5 档自动启用 --anti-debug；"
                     "低档位请用 lock --level L4")
    if feats.get("function_compile"):
        notes.append("function_compile: 请用 lock --bcc-functions NAMES")
    for n in notes:
        print("[build] feature: %s" % n)
    return extra


def _resolve_output(target, src):
    """v2 build 输出语义：``-o`` / ``[build] output`` 默认是**目录**。

    显式给出 ``.py``/``.exe`` 后缀时视为产物文件路径（与 lock 一致）；
    否则归一为 ``<dir>/<stem>_locked.py``。返回 (out_dir, out_file)。
    """
    stem = os.path.splitext(os.path.basename(src))[0]
    low = target.lower()
    if low.endswith(".py") or low.endswith(".exe"):
        return os.path.dirname(target) or ".", target
    return target, os.path.join(target, stem + "_locked.py")


def cmd_build_v2(args) -> int:
    """build 统一入口（D2 分流：--staged / YAML → 旧流程；TOML → 新流程）。"""
    staged = bool(getattr(args, "staged", False))
    cfg_path = args.config or ""
    if staged or not _is_v2_config(cfg_path):
        # 旧分阶段构建：入口文件旁/上游有 apelock.yaml 也归旧流程
        start = os.path.dirname(os.path.abspath(
            args.input)) if args.input else os.getcwd()
        if not staged and not cfg_path and \
                _find_upwards("apelock.yaml", start):
            print("[build] 检测到 apelock.yaml → 分阶段构建（--staged "
                  "可显式声明；TOML v2 项目请用 apelock.toml）")
        return __import__("apelock.buildcmd",
                          fromlist=["x"]).cmd_build(args)

    start = os.path.dirname(os.path.abspath(
        args.input)) if args.input else os.getcwd()
    cfg = _load_v2_config(cfg_path, start,
                          profile=getattr(args, "config_profile", ""))
    if cfg is None:
        return 2
    proj = cfg.get("project") or {}
    build = cfg.get("build") or {}
    prot = cfg.get("protection") or {}

    src = args.input or proj.get("entry") or ""
    if src and not os.path.isabs(src):
        cfg_dir = os.path.dirname(os.path.abspath(
            cfg.get("_meta", {}).get("path") or start))
        cand = os.path.join(cfg_dir, src)
        src = cand if os.path.isfile(cand) else os.path.abspath(src)
    if not src or not os.path.isfile(src):
        print("错误: 未指定入口（参数、[project] entry 或 --config）: %s"
              % src)
        return 2

    out_dir, out_file = _resolve_output(
        args.output or build.get("output") or "dist", src)
    argv = ["lock", src, "-o", out_file, "--level",
            prot.get("level") or "L3"]
    argv += _engine_to_lock_argv(prot.get("engine") or "auto",
                                 prot.get("features") or {})
    if getattr(args, "no_verify", False):
        argv.append("--no-verify")
    if getattr(args, "seed", None) is not None:
        argv += ["--seed", str(args.seed)]
    if getattr(args, "quiet", False):
        argv.append("--quiet")

    print("[build] → apelock %s" % " ".join(argv))
    rc = dispatch_legacy(argv)

    smoke = {"ran": False, "ok": None, "msg": ""}
    if rc == 0 and build.get("verify", True) and \
            out_file.lower().endswith(".py") and os.path.isfile(out_file):
        from apelock.smoke import post_build_smoke
        ok, msg = post_build_smoke(out_file, seconds=3.0)
        smoke = {"ran": True, "ok": bool(ok), "msg": msg}
        print("%s [smoke] %s" % ("✅" if ok else "⚠️ ", msg))
        if not ok and rc == 0:
            rc = 1

    report = {
        "tool": "apelock", "kind": "build-v2",
        "argv": argv, "entry": src, "output": out_file,
        "level": prot.get("level") or "L3",
        "engine": prot.get("engine") or "auto",
        "features": prot.get("features") or {},
        "config": {k: v for k, v in (cfg.get("_meta") or {}).items()
                   if k != "legacy_files"},
        "smoke": smoke, "rc": rc,
    }
    try:
        rep_path = os.path.join(out_dir if os.path.isdir(out_dir) else ".",
                                "apelock_build_report.json")
        with open(rep_path, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print("📄 构建报告: %s" % rep_path)
    except OSError as e:                  # noqa: PERF203 - 报告失败不掩盖构建结果
        print("[build] 构建报告写入失败: %s" % e)
    return rc


def cmd_deliver_v2(args) -> int:
    """deliver：v2 配置填充缺省值后委托旧 cmd_deliver。"""
    from apelock.cli_pkg._small_cmds import cmd_deliver

    cfg_arg = args.config or ""
    v2_cfg = None
    if _is_v2_config(cfg_arg):
        v2_cfg = _load_v2_config(cfg_arg, os.getcwd(),
                                 profile=getattr(args, "config_profile", ""))
        if v2_cfg is None:
            return 2
        cfg_arg = ""                      # v2 配置不传给旧 YAML 通道
    lic = (v2_cfg or {}).get("license") or {}
    prot = (v2_cfg or {}).get("protection") or {}
    proj = (v2_cfg or {}).get("project") or {}

    src = args.input or proj.get("entry") or ""
    if src and not os.path.isfile(src):
        print("错误: %s 不存在" % src)
        return 2
    if not src:
        print("错误: deliver 需要入口文件（参数或 [project] entry）")
        return 2

    product = args.product if args.product is not None else (
        lic.get("product") or "APP")
    level = args.level if args.level is not None else (
        prot.get("level") or "L4")
    if level == "L5":
        print("[deliver] 提示: 交付线不支持 L5 在线短期票据门禁，按 L4 执行；"
              "L5 请使用 protect/lock --level L5 + --outer-key-url 票据链")
        level = "L4"
    elif level not in ("L1", "L2", "L3", "L4"):
        print("错误: --level 仅支持 L1-L4（交付线）: %s" % level)
        return 2
    expiry = args.expiry if args.expiry is not None else (
        lic.get("expiry") or "2030-12-31")
    features = args.features if args.features is not None else (
        lic.get("features") or "")

    args.input = src
    args.product = product
    args.level = level
    args.expiry = expiry
    args.features = features
    args.config = cfg_arg
    return cmd_deliver(args)
