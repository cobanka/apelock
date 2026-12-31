from apelock.cli_pkg._common import *  # noqa: F401,F403

import fnmatch
from apelock.manifest import MANIFEST_NAME, TRACE_NAME

# v1.11.34：merge 只允许白名单式的发布内容——密钥/盐/签发目录即便在输入
# 目录里存在，也绝不进入发布目录；复制后再扫描一次并硬失败。
_SECRET_DIRS = {"keys", "issued", ".apelock_keys"}
_SECRET_NAMES = {"private.pem", "salt.bin", "apelock_salt.h"}


def _is_secret_rel(rel):
    parts = rel.replace("\\", "/").split("/")
    if any(p in _SECRET_DIRS for p in parts[:-1]):
        return True
    name = parts[-1]
    if name in _SECRET_NAMES or (name.endswith((".key", ".pem"))
                                 and name != "public.pem"):
        return True
    return False


def _merge_ignore(src_root):
    """copytree 忽略规则：机密/本地产物排除，但 public.pem 例外。

    不能直接用 ``ignore_patterns("*.pem")``——那会把本应随产物分发的
    ``public.pem`` 一起丢掉，与 deliver 端 ``_is_secret_rel`` 策略不一致。
    public.pem 仍受 ``_SECRET_DIRS`` 约束（如 keys/public.pem 仍排除）。
    """
    src_root = os.path.abspath(src_root)

    def _ignore(dir_, names):
        out = []
        for name in names:
            full = os.path.join(dir_, name)
            rel = os.path.relpath(full, src_root)
            parts = rel.replace("\\", "/").split("/")
            if any(p in _SECRET_DIRS for p in parts):
                out.append(name)
                continue
            if name in (MANIFEST_NAME, TRACE_NAME, "__pycache__"):
                out.append(name)
                continue
            if name.endswith(".pyc") or name in ("salt.bin",
                                                 "apelock_salt.h"):
                out.append(name)
                continue
            if (fnmatch.fnmatch(name, "*.bak")
                    or fnmatch.fnmatch(name, "*.bak_*")
                    or fnmatch.fnmatch(name, "*.bak-*")):
                out.append(name)
                continue
            if name == "private.pem" or name.endswith(".key"):
                out.append(name)
                continue
            if name.endswith(".pem") and name != "public.pem":
                out.append(name)
                continue
        return out

    return _ignore


def _secret_entries(root):
    bad = []
    for base, dirs, files in os.walk(root):
        for d in dirs:
            if d in _SECRET_DIRS:
                bad.append(os.path.relpath(os.path.join(base, d), root))
        for fn in files:
            rel = os.path.relpath(os.path.join(base, fn), root)
            if _is_secret_rel(rel):
                bad.append(rel)
    return bad

# ================================================================ 许可证命令

# ================================================================ merge 命令

def _pick_launcher_entry(plan, explicit: str, outdir: str):
    """确定 launcher 入口文件名（相对各版本目录根）。

    返回 (entry_name, 错误信息)；成功则错误信息为 None。
    "any"（rft-only）目录不参与自动选取的候选交集——它是分派器的
    优先通道，不应反向约束 pyXY 目录的入口命名。
    """
    from apelock.manifest import ANY_DIR_NAME

    def _label(key):
        return ANY_DIR_NAME if key == ANY_DIR_NAME else "py%d%d" % key

    name = (explicit or "").replace("\\", "/").strip("/")
    if name:
        missing = [v for v, (src, dst, _rt) in plan.items()
                   if not os.path.isfile(os.path.join(dst, name))]
        if missing:
            return None, ("--entry %s 在这些产物目录里不存在: %s"
                          % (name, "、".join(_label(v) for v in missing)))
        return name, None
    # 无显式入口：取"所有 pyXY 版本目录顶层都存在的同名 .py"，唯一才可用
    sets = []
    for ver, (src, dst, _rt) in plan.items():
        if ver == ANY_DIR_NAME:
            continue
        tops = {fn for fn in os.listdir(dst)
                if fn.endswith(".py") and os.path.isfile(os.path.join(dst, fn))}
        sets.append(tops)
    common = set.intersection(*sets) if sets else set()
    common = {c for c in common
              if not any(c.startswith(x) for x in ("apelock_manifest",
                                                   "run", "_apelock")
                         )}
    if len(common) == 1:
        return common.pop(), None
    if not common:
        # 只有 rft-only 输入（无 pyXY 目录）时，入口可从 any/ 自动选取
        any_entry = plan.get(ANY_DIR_NAME)
        if any_entry and not sets:
            tops = {fn for fn in os.listdir(any_entry[1])
                    if fn.endswith(".py")
                    and os.path.isfile(os.path.join(any_entry[1], fn))}
            tops = {c for c in tops
                    if not c.startswith(("run", "apelock_manifest"))}
            if len(tops) == 1:
                return tops.pop(), None
        return None, ("自动选定入口失败：请用 --entry 指定入口文件"
                      "（相对各版本目录根，如 app_locked.py）")
    return None, ("顶层 .py 不唯一，请用 --entry 指定: %s"
                  % "、".join(sorted(common)))


def _launcher_source(entry: str) -> str:
    """生成 run.py 分派器源码（纯 stdlib；不是安全边界）。"""
    tmpl = '''#!/usr/bin/env python
# ApeLock merge 分派器（--launcher 生成）：按当前解释器 minor 选择 pyXY 子目录
# 诚实边界：仅便利分发，不是安全边界；产物仍与构建 minor/ABI 绑定
import os
import runpy
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass

ENTRY = __ENTRY__
HERE = os.path.dirname(os.path.abspath(__file__))
ANY = os.path.join(HERE, "any", ENTRY)          # rft-only 产物（与解释器无关）
CUR = os.path.join(HERE, "py%d%d" % (sys.version_info[0], sys.version_info[1]),
                   ENTRY)
TARGET = NEXT = None
if os.path.isfile(ANY):
    TARGET = ANY
elif os.path.isfile(CUR):
    TARGET = CUR
if TARGET is None:
    avail = sorted(d for d in os.listdir(HERE)
                   if d.startswith("py") and os.path.isdir(os.path.join(HERE, d)))
    print("❌ 当前 Python %d.%d 没有对应产物目录；可用: %s"
          % (sys.version_info[0], sys.version_info[1],
             ", ".join(avail) or "（无）"))
    sys.exit(2)
# runpy.run_path(文件) 不会把文件目录写进 sys.path（只有传目录时才会），
# 但受保护 loader 的 `from apelock_runtime import apelockrt` 以及同目录明文
# 模块互相 import 都依赖从该目录解析。显式把目标目录置顶，避免 release 根
# 遮蔽导致 "缺少 apelock_runtime 运行包"。
_TARGET_DIR = os.path.dirname(TARGET)
if _TARGET_DIR not in sys.path:
    sys.path.insert(0, _TARGET_DIR)
runpy.run_path(TARGET, run_name="__main__")
'''
    return tmpl.replace("__ENTRY__", repr(entry)) + "\n"


def cmd_merge(args) -> int:
    """方案 D：把「各构建端各自的 pack/dir 产物」收纳成
    一棵可分发目录树 release/pyXY/...，并可选生成 run.py 分派器。

    **不解除**跨版本限制：每个 pyXY 目录仍只配同 minor（且同 ABI）的解释器。
    """
    import re as _re
    import shutil
    from apelock.manifest import (ANY_DIR_NAME, MANIFEST_NAME,
                           guess_build_version, read_manifest)

    inputs = [os.path.abspath(p) for p in args.inputs]
    release = os.path.abspath(args.output)
    seen_dirs = set()
    plan = {}                       # ver -> (indir, dstd, rt) ；ver=(major,minor) 或 "any"
    warned = []

    for p in inputs:
        if not os.path.isdir(p):
            print(f"❌ 不存在输入目录: {p}")
            return 1
        if p in seen_dirs or release == p:
            print(f"❌ 输入目录重复或与输出冲突: {p}")
            return 1
        seen_dirs.add(p)
        m = read_manifest(p)
        ver, lang, rt, rft_only = None, "auto", "py", False
        if m:
            lang = str(m.get("lang") or "auto")
            ver = None
            info = m.get("python_info")
            if isinstance(info, (list, tuple)) and len(info) >= 2:
                try:
                    ver = (int(info[0]), int(info[1]))
                except (TypeError, ValueError):
                    ver = None
            if ver is None:
                mm = _re.match(r"(\d)\.(\d{1,2})", str(m.get("python") or ""))
                if mm:
                    ver = (int(mm.group(1)), int(mm.group(2)))
            rt = str(m.get("rt") or "py")
            rft_only = bool(m.get("rft_only"))
        if ver is None:
            ver = guess_build_version(p)
            if ver is None:
                warned.append(f"无 manifest 且目录名不可解析 → 跳过（建议重"
                              f"新构建以生成 {MANIFEST_NAME}）: {p}")
                continue
        if lang in ("java", "csharp"):
            warned.append(f"{lang} 产物不进入 merge：{p}")
            continue
        key = ANY_DIR_NAME if (rft_only and lang == "python") else ver
        if key in plan:
            label = ANY_DIR_NAME if key == ANY_DIR_NAME else "py%d%d" % key
            print("❌ 同一构建版本出现在多个输入目录: %s（%s 与 %s）"
                  % (label, plan[key][0], p))
            return 1
        plan[key] = (p, os.path.join(release, key if key == ANY_DIR_NAME
                                     else "py%d%d" % key), rt)

    if not plan:
        print("❌ 没有可合并的输入（需要 apelock_manifest.json 或"
              "可解析的目录名，如 dist38/py313）")
        return 1

    os.makedirs(release, exist_ok=True)
    ok = True
    for key, (src, dst, _rt) in plan.items():
        try:
            if os.path.isdir(dst):
                shutil.rmtree(dst)
            shutil.copytree(src, dst, ignore=_merge_ignore(src))
            # v1.11.34：复制后再扫描，任何漏网机密都硬失败（不静默放过）
            _bad = _secret_entries(dst)
            if _bad:
                print("❌ 输入目录含构建端机密，已中止: %s（%s）"
                      % (src, ", ".join(_bad[:8])))
                ok = False
                continue
            label = ("py%d%d" % key) if key != ANY_DIR_NAME else "any"
            if not args.quiet:
                print(f"📦 {label}  ←  {src}")
        except OSError as e:        # noqa: BLE001
            print(f"❌ 合并失败 {src}: {e}")
            ok = False
    if not ok:
        return 1

    for w in warned:
        print(f"⚠️  {w}")
    rt_c = [key for key in plan if plan[key][2] == "c"]
    if rt_c and not args.quiet:
        print("ℹ️  含 --rt c 产物：请将对应 ABI 的 apelock_runtime/ "
              "放入相应版本目录（launcher 仍会运行，但 ABI 必须匹配）")

    launcher_written = None
    if getattr(args, "launcher", False):
        entry, err = _pick_launcher_entry(
            plan, getattr(args, "entry", "") or "", release)
        if err:
            print(f"❌ {err}")
            return 1
        lpath = os.path.join(release, "run.py")
        try:
            with open(lpath, "w", encoding="utf-8", newline="\n") as f:
                f.write(_launcher_source(entry))
        except OSError as e:
            print(f"❌ run.py 写入失败: {e}")
            return 1
        launcher_written = lpath
        if not args.quiet:
            print(f"🚀 分派器: run.py（入口 {entry}）")
        if "any" not in plan and not args.quiet:
            print("   说明: 运行端只需保证 run.py 所在解释器 minor "
                  "有对应 pyXY 目录（0.6.x: marshal 按 minor 绑定）")

    if not args.quiet:
        print(f"\n完成: {len(plan)} 个版本 → {release}"
              + ("（含 run.py）" if launcher_written else ""))
    if getattr(args, "ci", False):
        import json
        print(json.dumps({
            "status": "ok", "output": release,
            "versions": [("py%d%d" % k) if k != "any" else "any"
                         for k in sorted(plan.keys())],
            "launcher": bool(launcher_written),
        }, ensure_ascii=False))
    return 0


def cmd_genkeys(args) -> int:
    from apelock.license import generate_keypair
    # v1.11.87（对标 PythonProtect keygen）：默认拒绝覆盖既有密钥。
    # 重新生成会让「已发许可证 + 产物内嵌公钥」全部失效，属于不可逆的
    # 信任根轮换；必须由操作者显式 --force 确认。deliver 只在两个文件
    # 都不存在时调用本命令，因此不会误触发。
    keys_dir = args.dir or "apelock_keys"
    existing = [p for p in (os.path.join(keys_dir, "private.pem"),
                            os.path.join(keys_dir, "public.pem"))
                if os.path.exists(p)]
    if existing and not getattr(args, "force", False):
        print("❌ 密钥文件已存在，拒绝覆盖：")
        for path in existing:
            print("   %s" % path)
        print("   换新密钥会让既有许可证与产物内嵌公钥全部失效。")
        print("   确认轮换请先备份旧密钥，再加 --force。")
        return 1
    try:
        priv_path, pub_path, _raw = generate_keypair(keys_dir)
    except RuntimeError as e:
        print(f"❌ {e}")
        return 1
    print(f"🔑 密钥对已生成:")
    print(f"   私钥（构建端保管，切勿分发）: {priv_path}")
    print(f"   公钥（可随产物分发）      : {pub_path}")
    print(f"   混淆时: apelock pack app.py --license {pub_path}")
    return 0


def cmd_sign(args) -> int:
    from apelock.bcc import merge_bcc_features
    from apelock.license import load_private_key, sign_license
    try:
        priv = load_private_key(args.key)
        lic_text = sign_license(
            priv,
            product=args.product,
            expiry=args.expiry,
            machine_fp=args.bind,
            notes=args.notes,
            license_id=getattr(args, "license_id", ""),
            not_before=getattr(args, "not_before", ""),
            features=merge_bcc_features(
                getattr(args, "features", "") or "",
                getattr(args, "bcc_dir", "") or ""),
            version=getattr(args, "lic_version", 4) or 4,
        )
    except Exception as e:      # noqa: BLE001
        print(f"❌ 签发失败: {e}")
        return 1
    out = args.output or "license.lic"
    with open(out, "w", encoding="utf-8") as f:
        f.write(lic_text)
    # v1.11.69：插件 post_key 挂载点——对标 PyArmor 的
    # post_key(ctx, keyfile, **keyinfo)，让插件在密钥落盘后做后处理
    # （典型场景：给 .lic 头部加注释、把绑定信息回写到审计系统）。
    # 失败即返回非零：签发了一半却报成功，客户拿到的是坏许可证。
    try:
        from apelock.plugins import run_hook
        from apelock.cli_pkg._common import _load_plugins_cfg
        _pcfg = _load_plugins_cfg(getattr(args, "config", ""), os.getcwd())
        if _pcfg:
            run_hook("post_key", _pcfg,
                     {"product": getattr(args, "product", ""),
                      "output": out},
                     out,
                     expired=getattr(args, "expiry", "") or "",
                     bind=getattr(args, "bind", "") or "",
                     product=getattr(args, "product", "") or "",
                     license_id=getattr(args, "license_id", "") or "")
    except Exception as e:      # noqa: BLE001
        print(f"❌ post_key 插件执行失败: {e}")
        return 1
    print(f"📄 许可证已签发: {out}")
    if args.expiry:
        print(f"   有效期至: {args.expiry}")
    if args.bind:
        print(f"   绑定机器: {args.bind}")
    print("   与锁定产物一同分发，放在产物同目录即可")
    return 0


def cmd_fingerprint(args) -> int:
    from apelock.license import machine_fingerprint
    comps = getattr(args, "components", "base")
    fp = machine_fingerprint(comps)
    print(fp)                       # stdout 仅指纹，便于 $(...) 取用
    print(f"用法: apelock sign --bind {fp} ... 或 apelock pack --bind {fp} "
          f"--fp-components {comps} ...", file=sys.stderr)
    return 0


