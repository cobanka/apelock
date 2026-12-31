# -*- coding: utf-8 -*-
"""目标平台选择（对齐 PyArmor ``gen --platform`` 的「选而不编译」语义）。

PyArmor 自带各平台预编译运行时，``--platform`` 直接挑一个；ApeLock
**不提供预编译二进制**（刻意边界，见 docs/COMPARISON_PYARMOR.md），但把
同一条流水线拆成可复现的三步后，能力是等价的：

    apelock build-runtime          # 各目标机 / CI 腿各编一次
    apelock runtime-pack --from R # 汇成一个多 ABI 的 apelock_runtime/
    apelock pack app.py --rt c --use-runtime R/apelock_runtime \
        --platform linux-aarch64

本模块只负责最后一步的**挑选与裁剪**：给定运行时目录与目标平台描述，
返回匹配的二进制名；一个都匹配不上就 **fail-closed**（构建期报错），
而不是产出一份端机加载不了的产物——后者只会在客户机上以「缺少
apelock_runtime 运行包」收场，报错点离病因很远。

平台描述写法（大小写不敏感，``-``/``_``/`,` 等价，可多段组合）：

    linux-aarch64       → cpython-312-aarch64-linux-gnu.so
    win-amd64           → cp313-win_amd64.pyd
    3.12-win_amd64      → cp312-win_amd64.pyd
    darwin              → cpython-313-darwin.so

注意：macOS 的扩展后缀里**不含架构**（``cpython-312-darwin.so``）。v1.11.73
起 ``build-runtime`` 在 Darwin 上写 ``apelockrt.platform.json`` sidecar
记录 arch，``--platform darwin.arm64`` / ``darwin.x86_64`` 据此区分；
没有 sidecar 的旧运行时仍只能用 ``darwin``（fail-closed，不猜架构）。
"""

import os
import re
import shutil

__all__ = ["PlatformMissing", "EXT", "runtime_bins", "tag_of", "tokens",
           "standard_tokens", "standard_names", "print_supported_names",
           "sidecar_path", "read_sidecar", "abi_arch", "canonical_bin_name",
           "select", "copy_runtime"]

EXT = (".pyd", ".so", ".dylib")

# 同一含义的不同写法归为一类：命中任一成员即算命中该段。
_CLASSES = (
    ("x64", "amd64", "x86_64", "x86-64", "win64"),
    ("arm64", "aarch64"),
    ("win", "windows", "win32"),
    ("darwin", "macos", "osx"),
    # musl / gnu 是互斥 ABI，不能当等价类：否则 alpine.x86_64 会命中 glibc 产物。
    ("linux", "manylinux", "gnu"),
)

# v1.11.73：PyArmor 标准名是 ``os.arch``。这里只做**词元归一**，
# 不承诺目录里有对应二进制——无匹配仍走 PlatformMissing fail-closed。
# 32 位 x86 单独成词（x8632），避免 ``x86`` 子串误命中 ``x86_64``。
_ALIASES = {
    "windows": "win", "win32": "win", "cygwin": "win",
    "macos": "darwin", "osx": "darwin",
    "centos": "linux", "alpine": "musl",
    "x86_64": "x64", "x86-64": "x64", "amd64": "x64", "win64": "x64",
    "aarch64": "arm64", "arm64": "arm64",
    "x86": "x8632", "i386": "x8632", "i686": "x8632",
    "armv7l": "armv7",
}

# 构建端材料：绝不随产物分发（与 pack / deliver 的剔除规则保持一致）。
_SKIP_NAMES = ("salt.bin",)
_SKIP_SUFFIX = (".pyc", ".pyo")


class PlatformMissing(RuntimeError):
    """运行时目录里找不到目标平台的二进制（fail-closed）。"""

    def __init__(self, spec, available, hint=""):
        self.spec = spec
        self.available = list(available)
        avail = ", ".join(self.available) if self.available else "（目录里没有运行时二进制）"
        RuntimeError.__init__(
            self,
            "运行时目录里没有匹配 --platform %r 的二进制。现有 ABI：%s。"
            "请先在目标平台执行 apelock build-runtime，或用 "
            "apelock runtime-pack 把 CI 各腿产物汇入该目录后重试。%s"
            % (spec, avail, hint))


def runtime_bins(rt_dir):
    """目录里的运行时二进制名（按名字排序）。"""
    try:
        names = os.listdir(rt_dir)
    except OSError:
        return []
    return sorted(n for n in names
                  if n.startswith("apelockrt") and n.endswith(EXT))


def tag_of(name):
    """``apelockrt.cp313-win_amd64.pyd`` → ``cp313-win_amd64``。"""
    for ext in EXT:
        if name.endswith(ext):
            stem = name[:-len(ext)]
            if stem.startswith("apelockrt."):
                return stem[len("apelockrt."):]
            return stem
    return name


# v1.11.73：Darwin 扩展名不带架构，靠 build-runtime 写的 sidecar 区分。
SIDECAR = "apelockrt.platform.json"


def sidecar_path(rt_dir):
    return os.path.join(rt_dir, SIDECAR)


def read_sidecar(rt_dir):
    """读取 ABI sidecar；缺失/损坏一律返回空 dict（fail-closed 由调用方做）。"""
    import json
    try:
        with open(sidecar_path(rt_dir), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def abi_arch(rt_dir, binary):
    """查某个二进制的架构标签；无 sidecar / 无记录返回空串。"""
    entry = (read_sidecar(rt_dir).get("binaries") or {}).get(binary) or {}
    return str(entry.get("arch") or "").lower()


# runtime-pack 汇入两份 Darwin 二进制时，文件名带架构后缀避免互相覆盖；
# 交付时必须还原成 CPython 认得的规范扩展名，否则 import 不到。
_DARWIN_ARCH_IN_NAME = re.compile(r"(?<=darwin)\.(x86_64|arm64)(?=\.(?:so|dylib)$)")


def canonical_bin_name(name):
    """``apelockrt.cp312-darwin.arm64.so`` → ``apelockrt.cp312-darwin.so``。"""
    return _DARWIN_ARCH_IN_NAME.sub("", name)


_ARCH_WORDS = {
    "x64": ("x86_64", "amd64"),
    "arm64": ("arm64", "aarch64"),
    "x8632": ("x86", "i386", "i686"),
    "armv7": ("armv7", "armv7l"),
}


def _norm_token(tok):
    """版本段归一：``3.12`` / ``cp312`` / ``py3.12`` → ``312``。"""
    t = tok.strip().lower()
    if not t:
        return ""
    m = re.fullmatch(r"(?:cp|py)?(?:thon)?[-_]?(\d)\.?(\d+)", t)
    if m:
        return m.group(1) + m.group(2)
    return t


def tokens(spec):
    """把平台描述拆成归一化后的词元（空段丢弃）。"""
    raw = re.split(r"[-_,/\s]+", spec or "")
    return [t for t in (_norm_token(x) for x in raw) if t]


def standard_tokens(spec):
    """在 tokens() 基础上归一 PyArmor ``os.arch`` 标准名与旧写法。

    ``tokens()`` 刻意不拆 ``.``（让 ``3.12`` 保留成一个版本词），而
    ``os.arch`` 恰用 ``.`` 分段。这里先保护版本词里的点、再拆 os.arch 的
    点；复合架构词必须在 ``tokens()`` 按 ``_`` 切分**之前**合并，否则
    ``windows.x86_64`` 会被拆成 ``x86`` + ``64``，被 32 位守护误判。
    """
    s = (spec or "").lower()
    s = re.sub(r"\b((?:cp|py)?(?:thon)?\d)\.(\d+)\b", r"\1@\2", s)
    s = re.sub(r"x86[-_]64|amd64|win64", "x64", s)
    s = re.sub(r"aarch64", "arm64", s)
    s = re.sub(r"\bi[36]86\b", "x8632", s)
    s = s.replace(".", " ").replace("@", ".")
    return [_ALIASES.get(t, t) for t in tokens(s)]


def standard_names():
    """PyArmor 标准平台名（可识别；不代表本仓库已有对应二进制）。"""
    from .support_matrix import STANDARD_PLATFORMS
    return list(STANDARD_PLATFORMS)


def print_supported_names():
    """供 ``--list-platforms`` 打印：可识别名 + 语义提示。"""
    lines = ["可识别的平台名（PyArmor os.arch 标准写法；"
             "能否选中取决于运行时目录里是否有对应 ABI）："]
    lines += ["  " + n for n in standard_names()]
    lines += ["旧写法仍可用：win-amd64 / linux-aarch64 / 3.12-win_amd64 / "
              "darwin（不带架构的旧 Darwin 运行时）"]
    lines += ["提示：ApeLock 不分发预编译二进制；缺失时 fail-closed，"
              "请先在目标平台 build-runtime 并 runtime-pack。"]
    return "\n".join(lines)


def _hit(tok, tag):
    """词元是否命中标签：先按等价类展开，再退回子串匹配。"""
    if tok == "x8632":
        # 32 位必须整词匹配：x86_64 里的 x86 不算。
        return re.search(
            r"(?:^|[^a-z0-9_])(?:x86|i386|i686)(?:$|[^a-z0-9_])", tag) \
            is not None
    for cls in _CLASSES:
        if tok in cls:
            return any(m in tag for m in cls)
    return tok in tag


def select(rt_dir, specs):
    """返回匹配 ``specs`` 的二进制名；``specs`` 为空则返回全部。

    多个 spec 取并集；任一 spec 无命中即抛 :class:`PlatformMissing`。
    """
    bins = runtime_bins(rt_dir)
    specs = [s for s in (specs or []) if str(s).strip()]
    if not specs:
        return bins
    got = []
    for spec in specs:
        toks = standard_tokens(spec)
        if not toks:
            continue
        # Darwin 扩展名不带架构：先把架构词从 tag 匹配里摘出来，再用
        # sidecar（或文件名里显式写的 arch）过滤。canonical 名无标注时
        # 命中集合为空 → fail-closed，绝不靠解释器猜 x86_64 / arm64。
        arch_tok = (next((t for t in toks if t in _ARCH_WORDS), None)
                    if "darwin" in toks else None)
        match_toks = [t for t in toks if t != arch_tok] if arch_tok else toks
        hit = [b for b in bins
               if all(_hit(t, tag_of(b).lower()) for t in match_toks)]
        if arch_tok:
            meta = read_sidecar(rt_dir).get("binaries") or {}
            want = _ARCH_WORDS[arch_tok]

            def _arch_ok(b):
                arch = str((meta.get(b) or {}).get("arch") or "").lower()
                if arch:
                    return arch in want
                return arch_tok in tag_of(b).lower()   # 文件名自带架构

            hit = [b for b in hit if _arch_ok(b)]
            if not hit:
                raise PlatformMissing(
                    spec, bins,
                    hint=" Darwin 架构靠 apelockrt.platform.json 标注"
                         "（v1.11.73 起 build-runtime 自动生成）；"
                         "旧运行时无标注，请用 --platform darwin。")
        if not hit:
            raise PlatformMissing(spec, bins)
        got.extend(hit)
    return sorted(set(got))


def _is_build_material(name):
    return (name in _SKIP_NAMES or ".bak" in name
            or name.endswith(_SKIP_SUFFIX))


def copy_runtime(src, dst, specs=None):
    """把运行时目录复制到 ``dst``（剔除构建端材料；给了 specs 就裁剪 ABI）。

    返回保留下来的二进制名列表。``src`` 与 ``dst`` 相同时只做选择、不复制。

    孤儿签名（``apelockrt.*.sig`` 对应的二进制不在目录里）一并剔除：签了
    却没分发既误导排障，也会让 ``doctor`` 的签名统计看起来比实际覆盖更多。
    """
    keep = select(src, specs) if specs else None
    if os.path.abspath(src) == os.path.abspath(dst):
        return keep if keep is not None else runtime_bins(src)
    live = set(keep) if keep is not None else set(runtime_bins(src))
    # 两份 Darwin 架构文件在源目录可以共存，但交付只能留一份规范名；
    # 未指定 --platform 时拒绝合并，避免静默覆盖其中一份。
    planned = {}
    for name in sorted(live):
        dest = canonical_bin_name(name)
        if dest in planned:
            raise ValueError(
                "运行时目录里 %s 与 %s 交付后会撞成同一个 ABI 名 %s；"
                "请用 --platform darwin.x86_64 / darwin.arm64 单选其一"
                % (planned[dest], name, dest))
        planned[dest] = name
    if os.path.isdir(dst):
        shutil.rmtree(dst)
    os.makedirs(dst)
    for name in sorted(os.listdir(src)):
        p = os.path.join(src, name)
        if not os.path.isfile(p) or _is_build_material(name):
            continue
        if name == SIDECAR and keep is not None:
            continue                      # 下面按裁剪结果重写
        is_bin = name.startswith("apelockrt") and name.endswith(EXT)
        if is_bin and name not in live:
            continue
        if (name.startswith("apelockrt") and name.endswith(".sig")
                and name[:-len(".sig")] not in live):
            continue
        dest = (canonical_bin_name(name[:-len(".sig")]) + ".sig"
                if name.endswith(".sig") else canonical_bin_name(name))
        shutil.copy2(p, os.path.join(dst, dest))
    # sidecar 必须跟二进制一起走，且只保留实际分发的条目——否则裁剪后
    # 目录里残留别架构的记录，doctor / 下次 select 会被误导。
    if keep is not None:
        import json
        smeta = read_sidecar(src)
        bmeta = smeta.get("binaries") or {}
        if bmeta:
            trimmed = dict(smeta)
            trimmed["binaries"] = {
                canonical_bin_name(k): v
                for k, v in bmeta.items() if k in live}
            with open(os.path.join(dst, SIDECAR), "w", encoding="utf-8") as f:
                json.dump(trimmed, f, ensure_ascii=False, indent=2)
    return keep if keep is not None else runtime_bins(dst)
