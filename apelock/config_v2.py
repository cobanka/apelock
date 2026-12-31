# -*- coding: utf-8 -*-
"""``apelock.toml`` schema v2 统一配置（S2.2）。

职责：
  * 默认值、类型/枚举校验、未知配置项报错、机密只允许引用；
  * 分层合并与来源追踪：CLI > profile > 项目 > 全局 > 默认；
  * ``explain_config()`` 逐键输出生效值 / 来源 / 被覆盖值；
  * 旧配置适配：``[protect.*]`` / ``[pack]``（legacy ``apelock.toml``）、
    ``apelock.yaml`` / ``.yml``（交付编排）、``apelock.json``（hooks/plugins）；
  * 渲染 v2 TOML（``project init/scan --write/migrate`` 使用）。

信任边界：``[hooks]`` / ``[plugins]`` 属于构建侧可执行代码，默认
``enabled = false``；只有显式开启（或 ``project migrate --accept-hooks``）
才会被 ``active_hooks()`` / ``active_plugins()`` 返回。

文档契约见 ``docs/CONFIG_SCHEMA.md`` 第 4–6 节。
"""
import copy
import json
import os
import re
import sys

from apelock import toml_subset

SCHEMA_VERSION = 2

# 平台名：兼容 schema 短名（windows-x64）与现有 PyArmor os.arch 标准名
# （windows.x86_64，见 support_matrix.STANDARD_PLATFORMS）。
_PLATFORM_SHORT = (
    "windows-x64", "windows-x86", "linux-x64", "linux-x86",
    "linux-arm64", "linux-armv7", "macos-x64", "macos-arm64", "k230",
)
try:
    from apelock.support_matrix import STANDARD_PLATFORMS as _STD_PLATFORMS
except Exception:  # pragma: no cover - 支持矩阵缺失时仍可校验短名
    _STD_PLATFORMS = ()
PLATFORMS = tuple(_PLATFORM_SHORT) + tuple(_STD_PLATFORMS)

DEFAULTS = {
    "config_version": SCHEMA_VERSION,
    "project": {
        "name": "", "version": "0.1.0", "entry": "", "language": "python",
    },
    "build": {
        "target": "", "mode": "standalone", "engine": "auto",
        "output": "dist", "verify": True,
    },
    "protection": {
        "level": "L3", "engine": "auto", "target": "desktop",
        "modules": {"include": [], "exclude": []},
        "features": {
            "string_encrypt": False, "control_flow": False,
            "function_compile": False, "anti_debug": False,
        },
    },
    "license": {
        "enabled": False, "product": "", "binding": "machine",
        "expiry": "", "features": "", "key_id": "", "revoke_file": "",
    },
    "assets": {
        "enabled": False, "encrypt": True, "include": [],
        "chunk_size": 0, "compress": False, "target": "desktop",
    },
    "delivery": {
        "format": "abx", "runtime": "apebox", "sign": True,
        "strict": True, "output": "dist",
    },
    "runtime": {"platforms": []},
    "hooks": {"enabled": False, "pre_build": [], "post_build": []},
    "plugins": {"enabled": False, "modules": [], "ast_post": []},
    "secrets": {"outer_key": "", "signing_key": ""},
}

_TOP_KEYS = frozenset((
    "config_version", "project", "build", "protection", "license",
    "assets", "delivery", "runtime", "hooks", "plugins", "secrets",
    "profiles", "protect", "pack",
))
_SECTION_KEYS = {
    "project": frozenset(("name", "version", "entry", "language")),
    "build": frozenset(("target", "mode", "engine", "output", "verify")),
    "protection": frozenset(("level", "engine", "target", "modules",
                             "features")),
    "license": frozenset(("enabled", "product", "binding", "expiry",
                          "features", "key_id", "revoke_file")),
    "assets": frozenset(("enabled", "encrypt", "include", "chunk_size",
                         "compress", "target")),
    "delivery": frozenset(("format", "runtime", "sign", "strict",
                           "output")),
    "runtime": frozenset(("platforms",)),
    "hooks": frozenset(("enabled", "pre_build", "post_build")),
    "plugins": frozenset(("enabled", "modules", "ast_post")),
    "secrets": frozenset(("outer_key", "signing_key", "code_seed")),
}
_FEATURE_BOOL = ("string_encrypt", "control_flow", "function_compile",
                 "anti_debug", "anti_dump", "private", "assert_call",
                 "proc_mitigation", "vm")
_FEATURE_ENUM = {"dyn": ("off", "cache", "strict")}
_FEATURE_STR = ("wrap_mode",)
_PROTECT_FEATURES = ("dyn", "vm", "flatten", "arith", "attrcrypt",
                     "strings")
_PACK_KEYS = frozenset(("entry", "name", "icon", "outdir", "onefile",
                        "console"))
_SECRET_REF_RE = re.compile(
    r"^(env:[A-Za-z_][A-Za-z0-9_]*|file:.+|kms:.+)$")
_LEGACY_DELIVER_KEYS = ("project", "level", "product", "customer",
                        "expiry", "license_id", "features", "assets",
                        "deliver")


class ConfigError(ValueError):
    """配置解析/校验失败；``errors`` 为逐条错误消息列表。"""

    def __init__(self, errors, path=""):
        self.errors = list(errors)
        self.path = path
        msg = "配置错误"
        if path:
            msg += "（%s）" % path
        if self.errors:
            msg += ":\n" + "\n".join("  - %s" % e for e in self.errors)
        ValueError.__init__(self, msg)


def default_config():
    """返回 schema v2 默认配置的深拷贝。"""
    return copy.deepcopy(DEFAULTS)


def merge_config(base, over):
    """深合并两份配置（dict 递归合并，其余值整体替换）。"""
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge_config(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


# ------------------------------------------------------------------ 解析

def _parse_toml_text(text, path=""):
    try:
        import tomllib
    except ImportError:
        try:
            return toml_subset.loads(text, filename=path)
        except toml_subset.TomlError as e:
            raise ConfigError(["TOML 解析失败: %s" % e], path)
    try:
        return tomllib.loads(text)
    except ValueError as e:
        m = re.search(r"at line (\d+), column (\d+)", str(e))
        if m:
            msg = "TOML 解析失败（第 %s 行）: %s" % (m.group(1), e)
        else:
            msg = "TOML 解析失败: %s" % e
        raise ConfigError([msg], path)


def load_toml_file(path):
    """读取并解析 TOML 文件；失败抛 ``ConfigError``（带行号）。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        raise ConfigError(["无法读取配置文件: %s" % e], path)
    data = _parse_toml_text(text, path)
    if not isinstance(data, dict):
        raise ConfigError(["配置文件顶层必须是表"], path)
    return data


# ------------------------------------------------------------------ 校验

def _err(errors, where, field, msg):
    prefix = (where + ".") if where else ""
    errors.append("%s%s: %s" % (prefix, field, msg))


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _check_protect(block, errors, where=""):
    if not isinstance(block, dict):
        _err(errors, where, "protect", "必须是表")
        return
    for feature, cfg in block.items():
        field = "protect.%s" % feature
        if feature not in _PROTECT_FEATURES:
            _err(errors, where, field, "未知保护特性（可选: %s）"
                 % ", ".join(_PROTECT_FEATURES))
            continue
        if not isinstance(cfg, dict):
            _err(errors, where, field, "必须是表")
            continue
        for k in cfg:
            if k not in ("include", "exclude", "require"):
                _err(errors, where, "%s.%s" % (field, k), "未知配置项")
        for k in ("include", "exclude"):
            if k in cfg:
                v = cfg[k]
                if not isinstance(v, list) or not all(
                        isinstance(x, str) for x in v):
                    _err(errors, where, "%s.%s" % (field, k),
                         "必须为字符串数组")
        if "require" in cfg and not isinstance(cfg["require"], bool):
            _err(errors, where, "%s.require" % field, "必须为布尔值")


def _check_pack(block, errors, where=""):
    if not isinstance(block, dict):
        _err(errors, where, "pack", "必须是表")
        return
    for k in block:
        if k not in _PACK_KEYS:
            _err(errors, where, "pack.%s" % k, "未知配置项")
    for k in ("entry", "name", "icon", "outdir"):
        if k in block and not isinstance(block[k], str):
            _err(errors, where, "pack.%s" % k, "必须为字符串")
    for k in ("onefile", "console"):
        if k in block and not isinstance(block[k], bool) and \
                block[k] not in ("true", "false"):
            _err(errors, where, "pack.%s" % k, "必须为布尔值")


def _check_section(section, val, errors, where=""):
    def bad(field, msg):
        _err(errors, where, "%s.%s" % (section, field), msg)

    def expect_str(field):
        if field in val and not isinstance(val[field], str):
            bad(field, "必须为字符串")

    def expect_bool(field):
        if field in val and not isinstance(val[field], bool):
            bad(field, "必须为布尔值")

    def expect_enum(field, choices, allow_empty=False):
        if field not in val:
            return
        v = val[field]
        if not isinstance(v, str):
            bad(field, "必须为字符串")
            return
        if allow_empty and v == "":
            return
        if v not in choices:
            bad(field, "非法取值 %r（可选: %s）" % (v, ", ".join(choices)))

    def expect_str_list(field):
        if field not in val:
            return
        v = val[field]
        if not isinstance(v, list) or not all(
                isinstance(x, str) for x in v):
            bad(field, "必须为字符串数组")

    if section == "project":
        for f in ("name", "version", "entry"):
            expect_str(f)
        expect_enum("language", ("python", "java", "csharp"))
    elif section == "build":
        expect_str("target")
        expect_str("output")
        if isinstance(val.get("target"), str) and val["target"]:
            if val["target"] not in PLATFORMS:
                bad("target", "未知平台名 %r（可选短名: %s；或标准名如 "
                    "windows.x86_64）" % (val["target"],
                                          ", ".join(_PLATFORM_SHORT)))
        expect_enum("mode", ("source", "standalone", "native", "wheel"))
        expect_enum("engine", ("auto", "launcher", "nuitka",
                               "pyinstaller", "cython", "native"))
        expect_bool("verify")
    elif section == "protection":
        expect_enum("level", ("L1", "L2", "L3", "L4", "L5"))
        expect_enum("engine", ("auto", "c", "py", "vm", "bcc"))
        expect_enum("target", ("desktop", "k230"))
        mods = val.get("modules")
        if "modules" in val:
            if not isinstance(mods, dict):
                bad("modules", "必须是表")
            else:
                for k in mods:
                    if k not in ("include", "exclude"):
                        bad("modules.%s" % k, "未知配置项")
                for k in ("include", "exclude"):
                    if k in mods and (not isinstance(mods[k], list) or
                                      not all(isinstance(x, str)
                                              for x in mods[k])):
                        bad("modules.%s" % k, "必须为字符串数组")
        feats = val.get("features")
        if "features" in val:
            if not isinstance(feats, dict):
                bad("features", "必须是表")
            else:
                known = set(_FEATURE_BOOL) | set(_FEATURE_ENUM) | set(
                    _FEATURE_STR)
                for k in feats:
                    if k not in known:
                        bad("features.%s" % k, "未知保护特性")
                for k in _FEATURE_BOOL:
                    if k in feats and not isinstance(feats[k], bool):
                        bad("features.%s" % k, "必须为布尔值")
                for k, choices in _FEATURE_ENUM.items():
                    if k in feats:
                        v = feats[k]
                        if not isinstance(v, str):
                            bad("features.%s" % k, "必须为字符串")
                        elif v and v not in choices:
                            bad("features.%s" % k, "非法取值 %r（可选: %s）"
                                % (v, ", ".join(choices)))
                for k in _FEATURE_STR:
                    if k in feats and not isinstance(feats[k], str):
                        bad("features.%s" % k, "必须为字符串")
                # 安全相关能力：当前构建端不支持时显式报错，不静默忽略
                if feats.get("function_compile") is True and \
                        sys.version_info[:2] < (3, 9):
                    bad("features.function_compile",
                        "需要 Python 3.9+ 构建端（当前 %d.%d）"
                        % sys.version_info[:2])
    elif section == "license":
        expect_bool("enabled")
        for f in ("product", "expiry", "features", "key_id", "revoke_file"):
            expect_str(f)
        expect_enum("binding", ("none", "machine", "machine-envelope"))
    elif section == "assets":
        expect_bool("enabled")
        expect_bool("encrypt")
        expect_bool("compress")
        expect_str_list("include")
        if "chunk_size" in val and (not _is_int(val["chunk_size"]) or
                                    val["chunk_size"] < 0):
            bad("chunk_size", "必须为非负整数（MB）")
        expect_enum("target", ("desktop", "python", "k230", "c"))
    elif section == "delivery":
        expect_enum("format", ("abx",))
        expect_enum("runtime", ("apebox",))
        expect_bool("sign")
        expect_bool("strict")
        expect_str("output")
    elif section == "runtime":
        if "platforms" in val:
            plats = val["platforms"]
            if not isinstance(plats, list) or not all(
                    isinstance(x, str) for x in plats):
                bad("platforms", "必须为字符串数组")
            else:
                for p in plats:
                    if p not in PLATFORMS:
                        bad("platforms", "未知平台名 %r" % p)
    elif section == "hooks":
        expect_bool("enabled")
        for f in ("pre_build", "post_build"):
            if f in val:
                v = val[f]
                if isinstance(v, str):
                    continue
                if not isinstance(v, list) or not all(
                        isinstance(x, str) for x in v):
                    bad(f, "必须为字符串或字符串数组")
    elif section == "plugins":
        expect_bool("enabled")
        expect_str_list("modules")
        expect_str_list("ast_post")
    elif section == "secrets":
        for k, v in val.items():
            if not isinstance(v, str):
                bad(k, "必须为字符串引用（env:/file:/kms:）")
                continue
            if not v:
                continue
            if "PRIVATE KEY" in v.upper() or not _SECRET_REF_RE.match(v):
                bad(k, "只允许引用（env:NAME / file:PATH / kms:...），"
                    "禁止内联私钥/明文机密")


def _check_layer_keys(data, errors, where="", allow_profiles=True):
    if not isinstance(data, dict):
        _err(errors, where, "顶层", "必须是表")
        return
    for k in data:
        if k == "_meta":
            continue
        if k not in _TOP_KEYS:
            _err(errors, where, k, "未知配置项（schema v2 不允许）")
    if "config_version" in data:
        v = data["config_version"]
        if not _is_int(v) or v != SCHEMA_VERSION:
            _err(errors, where, "config_version",
                 "必须为整数 %d（当前 %r）" % (SCHEMA_VERSION, v))
    for section in ("project", "build", "protection", "license",
                    "assets", "delivery", "runtime", "hooks", "plugins",
                    "secrets"):
        if section not in data:
            continue
        val = data[section]
        if not isinstance(val, dict):
            _err(errors, where, section, "必须是表")
            continue
        for k in sorted(val):
            if k not in _SECTION_KEYS[section]:
                _err(errors, where, "%s.%s" % (section, k), "未知配置项")
        _check_section(section, val, errors, where)
    if "protect" in data:
        _check_protect(data["protect"], errors, where)
    if "pack" in data:
        _check_pack(data["pack"], errors, where)
    if "profiles" in data:
        if not allow_profiles:
            _err(errors, where, "profiles", "只能定义在项目配置中")
        elif not isinstance(data["profiles"], dict):
            _err(errors, where, "profiles", "必须是表")
        else:
            for pname, pdata in data["profiles"].items():
                if not isinstance(pdata, dict):
                    _err(errors, where, "profiles.%s" % pname, "必须是表")
                    continue
                _check_layer_keys(pdata, errors,
                                  where="profiles.%s" % pname,
                                  allow_profiles=False)


def validate(cfg):
    """校验完整配置，返回错误列表（空=通过）。"""
    errors = []
    if not isinstance(cfg, dict):
        return ["配置顶层必须是表"]
    _check_layer_keys(cfg, errors)
    if not _is_int(cfg.get("config_version")) or \
            cfg.get("config_version") != SCHEMA_VERSION:
        errors.append("config_version: 必须为整数 %d" % SCHEMA_VERSION)
    return errors


def _normalize(cfg):
    c = copy.deepcopy(cfg)
    hk = c.get("hooks")
    if isinstance(hk, dict):
        for k in ("pre_build", "post_build"):
            v = hk.get(k)
            if isinstance(v, str):
                hk[k] = [v] if v else []
            elif v is None:
                hk[k] = []
    pl = c.get("plugins")
    if isinstance(pl, dict):
        for k in ("modules", "ast_post"):
            if not isinstance(pl.get(k), list):
                pl[k] = []
    return c


# ------------------------------------------------------------------ 分层加载

def _normalize_cli(cli):
    out = {}
    if not isinstance(cli, dict):
        return out
    for k, v in cli.items():
        if isinstance(k, str) and "." in k:
            parts = k.split(".")
            cur = out
            for p in parts[:-1]:
                cur = cur.setdefault(p, {})
            cur[parts[-1]] = v
        else:
            out[k] = v
    return out


def _find_up(start, names):
    cur = os.path.abspath(start or os.getcwd())
    if os.path.isfile(cur):
        cur = os.path.dirname(cur)
    for _ in range(8):
        for n in names:
            p = os.path.join(cur, n)
            if os.path.isfile(p):
                return p
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return ""


def _legacy_project_layers(root, notes, legacy_files):
    """读取 root 向上的旧 yaml/yml 与 apelock.json，返回合并后的部分配置。"""
    from apelock.config_legacy import (adapt_legacy_deliver,
                                       adapt_legacy_json,
                                       load_legacy_yaml_file)
    part = {}
    yp = _find_up(root, ("apelock.yaml", "apelock.yml"))
    if yp:
        raw = load_legacy_yaml_file(yp)
        p, n = adapt_legacy_deliver(raw, source=yp)
        part = merge_config(part, p)
        notes.extend(n)
        legacy_files.append(yp)
    jp = _find_up(root, ("apelock.json",))
    if jp:
        try:
            with open(jp, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, ValueError) as e:
            raise ConfigError(["apelock.json 解析失败: %s" % e], jp)
        if not isinstance(raw, dict):
            raise ConfigError(["apelock.json 顶层必须是对象"], jp)
        p, n = adapt_legacy_json(raw, accept=False)
        part = merge_config(part, p)
        notes.extend(n)
        legacy_files.append(jp)
    return part


def _collect(path="", start="", cli=None, profile_name="",
             global_path=None):
    errors = []
    notes = []
    legacy_files = []
    meta = {
        "path": "", "global": "", "legacy": False,
        "legacy_files": legacy_files, "profile": profile_name or "",
        "notes": notes,
    }
    root = os.path.dirname(os.path.abspath(path)) if path else os.path.abspath(
        start or os.getcwd())
    if not path and os.path.isfile(root):
        root = os.path.dirname(root)

    from apelock.config_legacy import adapt_legacy_toml
    project_layer = {}
    profiles = {}
    if path:
        if not os.path.isfile(path):
            raise ConfigError(["配置文件不存在: %s" % path], path)
        p = path
    else:
        from apelock.protect_config import find_config
        p = find_config("", start or os.getcwd())

    if p:
        data = load_toml_file(p)
        meta["path"] = p
        if "config_version" in data:
            ver = data.get("config_version")
            if not _is_int(ver) or ver != SCHEMA_VERSION:
                raise ConfigError([
                    "config_version: 必须为整数 %d（当前 %r）"
                    % (SCHEMA_VERSION, ver)], p)
            _check_layer_keys(data, errors, allow_profiles=True)
            raw_profiles = data.get("profiles")
            if isinstance(raw_profiles, dict):
                profiles = raw_profiles
            project_layer = {k: v for k, v in data.items()
                             if k != "profiles"}
        else:
            meta["legacy"] = True
            part, n = adapt_legacy_toml(data)
            project_layer = part
            notes.extend(n)
            legacy_part = _legacy_project_layers(root, notes,
                                                 legacy_files)
            project_layer = merge_config(project_layer, legacy_part)
    else:
        legacy_part = _legacy_project_layers(root, notes, legacy_files)
        if legacy_part:
            meta["legacy"] = True
            project_layer = legacy_part

    global_layer = {}
    gp = global_path if global_path is not None else None
    if gp is None:
        from apelock.protect_config import global_config_path
        gp = global_config_path()
    if gp and os.path.isfile(gp):
        try:
            gdata = load_toml_file(gp)
        except ConfigError as e:
            notes.append("全局配置解析失败已跳过: %s" % e)
            gdata = None
        if isinstance(gdata, dict):
            if "config_version" in gdata:
                _check_layer_keys(gdata, errors, allow_profiles=False)
                global_layer = {k: v for k, v in gdata.items()
                                if k != "profiles"}
            else:
                global_layer, n = adapt_legacy_toml(gdata)
                notes.extend(n)
            meta["global"] = gp

    profile_layer = {}
    if profile_name:
        if profile_name not in profiles:
            avail = ", ".join(sorted(profiles)) or "（无）"
            raise ConfigError([
                "未知配置档 %r（可用: %s）" % (profile_name, avail)],
                meta["path"])
        pdata = profiles[profile_name]
        if not isinstance(pdata, dict):
            raise ConfigError([
                "profiles.%s: 必须是表" % profile_name], meta["path"])
        profile_layer = pdata

    cli_layer = _normalize_cli(cli) if cli else {}
    if cli_layer:
        _check_layer_keys(cli_layer, errors, where="cli",
                          allow_profiles=False)

    if errors:
        raise ConfigError(errors, meta["path"])

    layers = [("default", default_config()),
              ("global:%s" % gp if meta["global"] else "global",
               global_layer),
              ("project:%s" % p if p else "project", project_layer)]
    if profile_name:
        layers.append(("profile:%s" % profile_name, profile_layer))
    if cli_layer:
        layers.append(("cli", cli_layer))

    merged = {}
    for _label, layer in layers:
        merged = merge_config(merged, layer)
    if not _is_int(merged.get("config_version")) or \
            merged.get("config_version") != SCHEMA_VERSION:
        errors.append("config_version: 必须为整数 %d" % SCHEMA_VERSION)
    _check_layer_keys(merged, errors, allow_profiles=False)
    if errors:
        raise ConfigError(errors, meta["path"])
    merged = _normalize(merged)
    return merged, layers, meta


def load_config(path="", start="", cli=None, profile_name="",
                global_path=None):
    """加载并校验 schema v2 配置（含 legacy 适配与分层合并）。

    返回合并后的 dict，``_meta`` 键记录来源信息（path/global/legacy/
    legacy_files/profile/notes）。
    """
    merged, _layers, meta = _collect(path, start, cli, profile_name,
                                     global_path)
    merged["_meta"] = meta
    return merged


def _flatten(d, prefix=""):
    out = {}
    if isinstance(d, dict):
        for k, v in d.items():
            if isinstance(k, str) and k.startswith("_"):
                continue
            key = "%s.%s" % (prefix, k) if prefix else k
            if isinstance(v, dict):
                if v:
                    out.update(_flatten(v, key))
                else:
                    out[key] = {}
            else:
                out[key] = v
    return out


def explain_config(path="", start="", cli=None, profile_name="",
                   global_path=None):
    """返回 ``(entries, meta)``：逐键的生效值/来源/被覆盖值。"""
    _merged, layers, meta = _collect(path, start, cli, profile_name,
                                     global_path)
    flat_layers = [(label, _flatten(layer)) for label, layer in layers]
    keys = []
    for _label, flat in flat_layers:
        for k in flat:
            if k not in keys:
                keys.append(k)
    entries = []
    for key in sorted(keys):
        present = [(label, flat[key]) for label, flat in flat_layers
                   if key in flat]
        if not present:
            continue
        eff_label, eff_val = present[-1]
        overridden = [{"source": label, "value": val}
                      for label, val in present[:-1]]
        entries.append({"key": key, "value": eff_val,
                        "source": eff_label, "overridden": overridden})
    return entries, meta


def format_explain(entries):
    """把 explain 条目格式化为可读文本。"""
    lines = []
    for e in entries:
        lines.append("%s = %r  [%s]" % (e["key"], e["value"],
                                        e["source"]))
        for o in e["overridden"]:
            lines.append("    ← 被覆盖: %r  [%s]"
                         % (o["value"], o["source"]))
    return "\n".join(lines)


def active_hooks(cfg):
    """返回生效的 (pre_build, post_build) 命令列表；未显式启用时为空。"""
    hk = cfg.get("hooks") or {}
    if not hk.get("enabled"):
        return [], []

    def _as_list(v):
        if not v:
            return []
        if isinstance(v, str):
            return [v]
        return list(v)

    return _as_list(hk.get("pre_build")), _as_list(hk.get("post_build"))


def active_plugins(cfg):
    """返回生效的 (modules, ast_post)；未显式启用时为空。"""
    pl = cfg.get("plugins") or {}
    if not pl.get("enabled"):
        return [], []
    return list(pl.get("modules") or []), list(pl.get("ast_post") or [])

def render_v2(*args, **kwargs):
    """兼容门面：渲染 v2 TOML（实现见 ``config_legacy.render_v2``）。"""
    from apelock.config_legacy import render_v2 as _render
    return _render(*args, **kwargs)


def migrate_config(*args, **kwargs):
    """兼容门面：旧配置迁移（实现见 ``config_legacy.migrate_config``）。"""
    from apelock.config_legacy import migrate_config as _migrate
    return _migrate(*args, **kwargs)
