# -*- coding: utf-8 -*-
"""protect 命令（重构 S3.1）：文件 / 目录 / 目标维度的统一保护入口。

编排现有命令（不复制实现）：
  * ``protect FILE``      → ``lock FILE -o OUT [--level L] [--rt c|py]``
    （engine: auto=按 lock 等级预设；c/py=显式 --rt；vm=--hard 加固档；
      bcc=需要函数名单，报错并指向 ``lock --bcc-functions``）
  * ``protect DIR``       → ``dir DIR [-d OUT]``（等级/引擎不适用，显式提示）
  * ``protect --target k230`` → ``mcu lock FILE -o OUT``（MCU 交付线）

配置层（S2）：``--config`` / ``--profile`` 经 config_v2.load_config 提供
input/level/engine/target 缺省值；命令行显式给出时优先。``--post`` 在保护
完成后按序派发 ``harden`` / ``bcprotect``（Java/C# 产物后处理；Python 产物
上由旧命令自身给出明确错误）。
"""
import os

from apelock.cli_pkg.compat import dispatch_legacy


def _load_cfg(args):
    """按需加载 v2 配置（未给 --config/--profile 时返回 None）。"""
    if not getattr(args, "config", "") and not getattr(
            args, "config_profile", ""):
        return None
    from apelock.config_v2 import load_config
    return load_config(path=args.config, profile_name=args.config_profile)


def _default_file_output(src):
    """与 lock 的语义一致：默认输出 <stem>_locked.py。"""
    d = os.path.dirname(os.path.abspath(src))
    stem = os.path.splitext(os.path.basename(src))[0]
    return os.path.join(d, stem + "_locked.py")


def _file_argv(src, out, level, engine):
    argv = ["lock", src, "-o", out]
    if level:
        argv += ["--level", level]
    if engine == "c":
        argv += ["--rt", "c"]
    elif engine == "py":
        argv += ["--rt", "py"]
    elif engine == "vm":
        # --hard = L3 加固档（vm + assert-call + proc-mitigation）
        argv.append("--hard")
        print("[protect] engine=vm → --hard 加固档（vm/assert-call/"
              "proc-mitigation）")
    elif engine == "bcc":
        print("错误: engine=bcc 需要函数名单（--bcc-functions NAMES）；"
              "请使用 `apelock lock %s --bcc-functions 名单` 或在配置 "
              "[protection.features] function_compile 中列出" % src)
        return None
    return argv


def _run_posts(posts, out, post_args):
    for post in posts:
        argv = [post, out] + list(post_args)
        print("[protect] post → apelock %s" % " ".join(argv))
        rc = dispatch_legacy(argv)
        if rc != 0:
            return rc
    return 0


def cmd_protect(args) -> int:
    cfg = _load_cfg(args)
    src = args.input
    level = args.level
    engine = args.engine
    target = args.target
    out = args.output
    if cfg is not None:
        prot = cfg.get("protection") or {}
        proj = cfg.get("project") or {}
        if not src:
            src = proj.get("entry") or ""
        if src and not os.path.isabs(src):
            # 入口相对配置文件所在目录解析（与 build v2 同规则）
            cfg_dir = os.path.dirname(os.path.abspath(
                (cfg.get("_meta") or {}).get("path") or "."))
            cand = os.path.join(cfg_dir, src)
            src = cand if os.path.isfile(cand) else src
        if level is None and prot.get("level"):
            level = prot["level"]
        if engine == "auto" and prot.get("engine") not in (None, "", "auto"):
            engine = prot["engine"]
        if target == "desktop" and prot.get("target") not in (
                None, "", "desktop"):
            target = prot["target"]
    if not src:
        print("错误: protect 需要输入（PATH 参数，或项目配置 "
              "[project] entry / --config）")
        return 2
    if not os.path.exists(src):
        print("错误: 输入不存在: %s" % src)
        return 2

    mode = args.mode
    if mode == "auto":
        mode = "dir" if os.path.isdir(src) else "file"

    if target == "k230":
        argv = ["mcu", "lock", src, "-o", out or "dist_mcu"]
        if engine != "auto":
            print("[protect] 提示: --engine 不适用于 k230（MCU 线为源码"
                  "混淆 + PRF 加密；等级/引擎参数被忽略）")
    elif mode == "file":
        if os.path.isdir(src):
            print("错误: %s 是目录，请用 --mode dir（或去掉 --mode）" % src)
            return 2
        out = out or _default_file_output(src)
        argv = _file_argv(src, out, level, engine)
        if argv is None:
            return 2
    else:                                    # dir
        if not os.path.isdir(src):
            print("错误: %s 不是目录（单文件请用 --mode file）" % src)
            return 2
        argv = ["dir", src]
        if out:
            argv += ["-d", out]
        if level or engine != "auto":
            print("[protect] 提示: 目录模式按各文件适用档位处理，"
                  "--level/--engine 仅对单文件模式生效")

    print("[protect] → apelock %s" % " ".join(argv))
    rc = dispatch_legacy(argv)
    if rc != 0:
        return rc
    posts = list(getattr(args, "post", []) or [])
    if posts:
        if target == "k230" or mode == "dir":
            print("[protect] 提示: --post 仅对单文件产物生效（目录/MCU "
                  "产物请对最终交付物单独执行 harden/bcprotect）")
            return rc
        return _run_posts(posts, out,
                          list(getattr(args, "post_arg", []) or []))
    return rc
