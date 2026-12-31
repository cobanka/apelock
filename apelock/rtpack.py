# -*- coding: utf-8 -*-
"""runtime-pack（v1.11.21，对标 PyArmor `gen runtime` 的多平台运行时组装）。

从预编译运行时根目录（CI runtime-matrix 产物 / 本地多次 build_runtime
的汇集目录）挑选目标平台/Python 版本的 apelockrt 扩展，组装为一个
`apelock_runtime/` 目录：

    apelock_runtime/
      __init__.py
      apelockrt.cp39-win_amd64.pyd
      apelockrt.cp312-linux-x86_64.so
      manifest.json          ← 含标签清单与构建来源

多 Python 版本/平台可**共存于同一目录**——CPython 导入扩展模块时按
ABI 标签自动选择匹配项，无需按客户/机器切换目录。

用法：
    apelock runtime-pack --from RUNTIMES_ROOT -o dist/apelock_runtime \
        [--py 3.9 --py 3.12] [--platform win --platform linux]

    apelock pack app.py --rt c --use-runtime dist/apelock_runtime ...
        （构建机无需本地编译 C 运行时）

诚实边界：本命令只做**挑选与组装**，不做交叉编译——跨平台二进制
仍由 CI runtime-matrix 产出后放入 --from 根目录。
"""

import json
import os
import shutil

INIT_TEMPLATE = """\
# -*- coding: utf-8 -*-
# ApeLock v{version} 运行时分发包（runtime-pack 组装：{source}）
# 本目录随锁定产物一同分发； salt.bin 不在此目录（构建端机密）。
from . import apelockrt  # noqa: F401
"""


def _split_tag(fname):
    """apelockrt.cp39-win_amd64.pyd → (cp39-win_amd64, .pyd)。"""
    base = fname
    for ext in (".pyd", ".so"):
        if base.endswith(ext):
            stem = base[:-len(ext)]
            tag = stem[len("apelockrt."):]

            return tag, ext
    return None, None


def scan(runtimes_root: str) -> list:
    """扫描根目录，返回 [(path, tag, ext), ...]（按 tag 排序）。"""
    out = []
    for fn in sorted(os.listdir(runtimes_root)):
        p = os.path.join(runtimes_root, fn)
        if not os.path.isfile(p):
            continue
        tag, ext = _split_tag(fn)
        if tag:
            out.append((p, tag, ext))
    return out


def pack(runtimes_root: str, out_dir: str, py: tuple = (),
         platforms: tuple = (), version: str = "") -> dict:
    """组装 apelock_runtime 目录。py/platform 为子串过滤（可多值）。

    返回 {"ok", "out_dir", "tags": [...], "skipped": [...]}。
    """
    entries = scan(runtimes_root)
    if not entries:
        raise ValueError("运行时根目录没有 apelockrt.* 扩展: %s"
                         % runtimes_root)
    picked, skipped = [], []
    py_norm = [t.replace(".", "") for t in py]   # "3.9" → "39"（cp39）
    for path, tag, ext in entries:
        if py and not any(t in tag for t in py_norm):
            skipped.append((tag, "py"))
            continue
        if platforms and not any(t.lower() in tag.lower() for t in platforms):
            skipped.append((tag, "platform"))
            continue
        picked.append((path, tag, ext))
    if not picked:
        raise ValueError(
            "没有匹配的运行时（--py=%s --platform=%s）；可选: %s"
            % (list(py), list(platforms), [t for _, t, _ in entries]))
    os.makedirs(out_dir, exist_ok=True)
    tags = []
    has_any_sig = any(os.path.isfile(path + ".sig") for path, _, _ in picked)
    pub_src = os.path.join(runtimes_root, "apelockrt.pub")
    pub_dst = os.path.join(out_dir, "apelockrt.pub")
    signed = False
    if os.path.isfile(pub_src):
        from . import rtsig
        pub = rtsig.read_pubkey(runtimes_root)
        for path, tag, ext in picked:
            ok, reason = rtsig.verify_file(path, pub)
            if not ok:
                raise ValueError(
                    "运行时签名校验失败 [%s]: %s（签名目录必须整体一致）"
                    % (tag, reason))
        shutil.copyfile(pub_src, pub_dst)
        signed = True
    elif has_any_sig:
        raise ValueError(
            "运行时目录存在 .sig 但缺少 apelockrt.pub——请用 "
            "`apelock build-runtime --key` 或 rtsig.sign_runtime_dir 重新签名")
    for path, tag, ext in picked:
        shutil.copyfile(path, os.path.join(out_dir,
                                           "apelockrt.%s%s" % (tag, ext)))
        sig = path + ".sig"
        if os.path.isfile(sig):
            shutil.copyfile(sig, os.path.join(
                out_dir, "apelockrt.%s%s.sig" % (tag, ext)))
        tags.append(tag)
    with open(os.path.join(out_dir, "__init__.py"), "w",
              encoding="utf-8") as f:
        f.write(INIT_TEMPLATE.format(version=version or "?",
                                     source=os.path.abspath(runtimes_root)))
    with open(os.path.join(out_dir, "manifest.json"), "w",
              encoding="utf-8") as f:
        json.dump({"tags": tags, "source": runtimes_root, "signed": signed,
                   "filter": {"py": list(py), "platform": list(platforms)}},
                  f, ensure_ascii=False, indent=2)
    return {"ok": True, "out_dir": out_dir, "tags": tags,
            "signed": signed,
            "skipped": [t for _, t in skipped]}


def cmd_runtime_pack(args) -> int:
    from .packer import VERSION
    root = args.src
    if not os.path.isdir(root):
        print("错误: 运行时根目录不存在 %s" % root)
        return 2
    r = pack(root, args.output or "apelock_runtime",
             py=tuple(args.py or ()), platforms=tuple(args.platform or ()),
             version=VERSION)
    print("✅ 运行时组装: %s" % r["out_dir"])
    print("   标签: %s" % ", ".join(r["tags"]))
    if r.get("signed"):
        print("   签名: ✅ 已验签并复制 .sig / apelockrt.pub")
    else:
        print("   签名: ⚠️  未签名（建议 build-runtime --key private.pem）")
    if r["skipped"]:
        print("   跳过: %s" % ", ".join(r["skipped"]))
    print("   多 Python/平台可共存（CPython 按 ABI 标签自动选择）")
    return 0


# ================================================================ env / build（P2 工作流）

def cmd_env(args) -> int:
    """apelock env：构建环境摘要（doctor 的轻量子集，CI/脚本友好）。"""
    import json as _json
    import platform as _plat
    from .packer import VERSION
    info = {
        "apelock": VERSION,
        "python": _plat.python_version(),
        "platform": _plat.platform(),
    }
    try:
        import cryptography
        info["cryptography"] = cryptography.__version__
    except ImportError:
        info["cryptography"] = None
    from .rt import find_salt
    salt = find_salt()
    info["salt"] = salt or None
    rt_dir = os.path.join(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))), "apelock_runtime")
    if os.path.isdir(rt_dir):
        info["runtimes"] = sorted(
            n for n in os.listdir(rt_dir)
            if n.startswith("apelockrt.")
            and n.endswith((".pyd", ".so")))
    else:
        info["runtimes"] = []
    cfg = os.path.join(os.getcwd(), "apelock.yaml")
    info["config"] = cfg if os.path.isfile(cfg) else None
    if getattr(args, "json", False):
        print(_json.dumps(info, ensure_ascii=False, indent=2))
    else:
        for k, v in info.items():
            print("%-14s %s" % (k, v))
    return 0
