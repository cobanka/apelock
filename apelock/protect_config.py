# -*- coding: utf-8 -*-
"""函数保护清单（v1.4）：按模块/函数显式指定保护策略。

配置文件 `apelock.toml`（构建目录向上查找，或 --protect-config 指定）：

    [protect.dyn]
    exclude = ["*_internal", "mymod.py:helper"]     # 强制不动态加密

    [protect.vm]
    include = ["core.py:license_check", "core.py:fingerprint"]
    exclude = ["legacy_*"]
    require = true    # include 中的函数 VM 化失败 → 构建失败（对标
                      # Virbox 逐函数勾选的严格语义；缺省 false 仅告警）

    [protect.flatten]
    exclude = ["hot_loop_*"]

选择器语法：`名字`（任意模块）、`模块.py`（整模块）、`模块.py:名字`，
支持 fnmatch glob。语义安全边界不可被 include 覆盖（生成器/闭包等
仍会回退——require=true 时这类回退按失败处理）。

3.11+ 用 stdlib tomllib；低版本走 ``apelock.toml_subset``（表/字符串/
整数/浮点/数组/布尔/行尾注释；通用 TOML 请升级 Python）。
"""

import fnmatch
import os
import re

from apelock import toml_subset


def find_config(explicit: str = "", start: str = "") -> str:
    if explicit:
        return explicit if os.path.exists(explicit) else ""
    cur = os.path.abspath(start or os.getcwd())
    if os.path.isfile(cur):
        cur = os.path.dirname(cur)
    for _ in range(8):
        cand = os.path.join(cur, "apelock.toml")
        if os.path.exists(cand):
            return cand
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return ""


def _mini_toml(text: str) -> dict:
    """TOML 子集解析（S2.1 起委托 ``apelock.toml_subset``）。

    支持表/字符串/字符串数组/布尔，以及整数、浮点、行尾注释、嵌套表、
    跨行数组；解析失败抛 ``toml_subset.TomlError``（带行号）。
    """
    return toml_subset.loads(text)


def global_config_path() -> str:
    """全局配置路径（v1.11.69）：``~/.apelock/config.toml``。

    对齐 PyArmor 的 ``~/.pyarmor/config/global``：把「整个团队/整台机器
    都要用的排除项」放一份，项目里的 ``apelock.toml`` 只写差异。
    此前 ApeLock 只有项目级配置，同一个排除项要在每个仓库重抄一遍。

    ``APELOCK_GLOBAL_CONFIG`` 可指定其它路径；``APELOCK_NO_GLOBAL_CONFIG=1``
    彻底关掉（测试/复现时避免被开发机上的全局配置干扰）。
    """
    if os.environ.get("APELOCK_NO_GLOBAL_CONFIG", "").strip() in (
            "1", "true", "yes"):
        return ""
    env = os.environ.get("APELOCK_GLOBAL_CONFIG", "").strip()
    if env:
        return env if os.path.exists(env) else ""
    cand = os.path.join(os.path.expanduser("~"), ".apelock", "config.toml")
    return cand if os.path.exists(cand) else ""


def _read_toml(path: str) -> dict:
    """读取 TOML：3.11+ 用 tomllib，低版本回退 toml_subset。

    解析失败统一抛 ``toml_subset.TomlError``（带文件名/行号）。
    """
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    try:
        import tomllib
    except ImportError:
        return toml_subset.loads(text, filename=path)
    try:
        return tomllib.loads(text)
    except ValueError as e:
        m = re.search(r"at line (\d+), column (\d+)", str(e))
        lineno = int(m.group(1)) if m else 0
        col = int(m.group(2)) if m else 0
        raise toml_subset.TomlError("TOML 解析失败: %s" % e, lineno, col,
                                    path)


def _normalize(protect: dict) -> dict:
    """把 ``[protect.*]`` 原始表归一化成 {feature: {include,exclude,require}}。"""
    out = _empty()
    for feature in ("dyn", "vm", "flatten", "arith", "attrcrypt",
                    "strings"):
        cfg = protect.get(feature) or {}
        out[feature] = {
            "include": [str(x) for x in (cfg.get("include") or [])],
            "exclude": [str(x) for x in (cfg.get("exclude") or [])],
            "require": bool(cfg.get("require", False)),
        }
    return out


def load_config(path: str = "", start: str = "") -> dict:
    """读取并归一化保护清单。返回 {'dyn': {...}, 'vm': {...},
    'flatten': {...}}（缺省空规则）。

    v1.11.69：**全局配置作为底层，项目配置逐键覆盖**。合并发生在
    TOML 原始表层面（不是归一化之后），否则「显式写空列表」与
    「没写」无法区分——前者应当清空继承来的规则。
    """
    p = find_config(path, start)
    layers = []
    gp = global_config_path()
    if gp and os.path.abspath(gp) != os.path.abspath(p or ""):
        layers.append(gp)
    if p:
        layers.append(p)
    if not layers:
        return _empty()

    protect = {}
    for lp in layers:
        try:
            data = _read_toml(lp)
        except Exception:                                   # noqa: BLE001
            # S2.1：项目配置损坏 fail-closed（不再静默忽略）；全局配置
            # 仍跳过——坏掉的全局配置不该让所有项目构建失败。
            if p and os.path.abspath(lp) == os.path.abspath(p):
                raise
            continue
        for feature, cfg in (data.get("protect") or {}).items():
            if isinstance(cfg, dict):
                protect.setdefault(feature, {}).update(cfg)
    out = _normalize(protect)
    out["_path"] = p
    out["_sources"] = layers
    return out


def _empty():
    out = {k: {"include": [], "exclude": [], "require": False}
           for k in ("dyn", "vm", "flatten", "arith", "attrcrypt",
                     "strings")}
    out["_path"] = ""
    out["_sources"] = []
    return out


def matches(selector: str, name: str, module: str) -> bool:
    """选择器匹配：`名` / `模块.py` / `模块.py:名`（fnmatch glob）。"""
    if ":" in selector:
        mod, _, fname = selector.partition(":")
        return fnmatch.fnmatch(module, mod) and fnmatch.fnmatch(name, fname)
    if selector.endswith(".py"):
        return fnmatch.fnmatch(module, selector)
    return fnmatch.fnmatch(name, selector)


def selected(patterns, name: str, module: str) -> bool:
    return any(matches(p, name, module) for p in patterns or ())


def rule_for(cfg: dict, feature: str, name: str, module: str) -> str:
    """返回 'include' / 'exclude' / ''（未指定）。exclude 优先。"""
    f = (cfg.get(feature) or {})
    if selected(f.get("exclude"), name, module):
        return "exclude"
    if selected(f.get("include"), name, module):
        return "include"
    return ""


def coverage_report(cfg: dict, feature: str, covered,
                    module: str = "") -> list:
    """include 中未被 covered（函数名集合）覆盖的条目（未保护告警）。"""
    f = (cfg.get(feature) or {})
    missing = []
    for sel in f.get("include") or ():
        fname = sel.partition(":")[2] or sel
        if not fnmatch.filter(covered, fname):
            missing.append(sel)
    return missing
