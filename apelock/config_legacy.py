# -*- coding: utf-8 -*-
"""旧配置适配与 v2 渲染/迁移（S2.2 / S2.3）。

* ``adapt_legacy_toml`` / ``adapt_legacy_deliver`` / ``adapt_legacy_json``：
  把 legacy ``apelock.toml``、``apelock.yaml/.yml``、``apelock.json`` 映射为
  schema v2 部分配置；
* ``render_v2``：带注释的 v2 TOML 输出（init / scan --write / migrate）；
* ``migrate_config``：生成 v2 ``apelock.toml``，覆盖前保留 ``.bak``，
  hooks/plugins 仅在 ``--accept-hooks`` 时启用。

公开入口仍从 ``apelock.config_v2`` 暴露（兼容门面）。
"""
import copy
import json
import os
import shutil

from apelock import toml_subset
from apelock.config_v2 import (ConfigError, default_config, load_toml_file,
                               merge_config, validate)

from apelock.config_v2 import SCHEMA_VERSION, _normalize

_LEGACY_DELIVER_KEYS = ("project", "level", "product", "customer",
                        "expiry", "license_id", "features", "assets",
                        "deliver")


def load_legacy_yaml_file(path):
    """读取旧 apelock.yaml/.yml 原始映射（不合并 DEFAULTS）。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        raise ConfigError(["无法读取配置文件: %s" % e], path)
    if path.lower().endswith(".json"):
        try:
            data = json.loads(text)
        except ValueError as e:
            raise ConfigError(["JSON 解析失败: %s" % e], path)
    else:
        try:
            import yaml
        except ImportError:
            try:
                data = json.loads(text)
            except ValueError as e:
                raise ConfigError([
                    "未安装 PyYAML，且文件不是 JSON: %s" % e], path)
        else:
            try:
                data = yaml.safe_load(text) or {}
            except Exception as e:  # noqa: BLE001 - yaml 异常类型不固定
                raise ConfigError(["YAML 解析失败: %s" % e], path)
    if not isinstance(data, dict):
        raise ConfigError(["配置文件顶层必须是映射"], path)
    return data

# ------------------------------------------------------------------ 旧配置适配

def adapt_legacy_toml(data):
    """旧 ``apelock.toml``（无 config_version）→ (v2 部分, 提示列表)。

    ``[pack]`` 映射到 project/build；``[protect.*]`` 原样保留为细粒度
    选择器段（旧命令继续可读）。
    """
    out = {}
    notes = []
    if not isinstance(data, dict):
        return out, notes
    pack = data.get("pack")
    if isinstance(pack, dict) and pack:
        out["pack"] = copy.deepcopy(pack)
        proj = {}
        if isinstance(pack.get("entry"), str) and pack["entry"].strip():
            proj["entry"] = pack["entry"].strip()
        if isinstance(pack.get("name"), str) and pack["name"].strip():
            proj["name"] = pack["name"].strip()
        if proj:
            out["project"] = proj
        build = {}
        if isinstance(pack.get("outdir"), str) and pack["outdir"].strip():
            build["output"] = pack["outdir"].strip()
        if build:
            out["build"] = build
        for key in ("onefile", "console"):
            if key in pack:
                notes.append("pack.%s 保留在 [pack] 段，schema v2 暂无对应字段"
                             % key)
    protect = data.get("protect")
    if isinstance(protect, dict) and protect:
        out["protect"] = copy.deepcopy(protect)
    return out, notes


def adapt_legacy_deliver(data, source=""):
    """旧 ``apelock.yaml/.yml/.json`` 交付编排 → (v2 部分, 提示列表)。"""
    out = {}
    notes = []
    if not isinstance(data, dict):
        return out, notes

    proj = {}
    if data.get("project"):
        proj["name"] = str(data["project"])
    if proj:
        out["project"] = proj

    prot = {}
    if data.get("level"):
        lv = str(data["level"])
        if lv in ("L1", "L2", "L3", "L4", "L5"):
            prot["level"] = lv
        else:
            notes.append("level=%r 非法，已忽略" % data["level"])
    if prot:
        out["protection"] = prot

    lic = {}
    if data.get("product"):
        lic["product"] = str(data["product"])
    if data.get("expiry"):
        lic["expiry"] = str(data["expiry"])
    if data.get("features"):
        lic["features"] = str(data["features"])
    if data.get("bind"):
        lic["binding"] = "machine"
    if any(k in data for k in ("product", "customer", "expiry",
                               "license_id", "bind", "features")):
        lic["enabled"] = True
    if lic:
        out["license"] = lic
    for key in ("customer", "license_id", "msg_lang"):
        if key in data:
            notes.append("%s=%r 在 schema v2 暂无对应字段，未迁移"
                         % (key, data[key]))

    a = data.get("assets")
    assets = {}
    if isinstance(a, dict) and a.get("dir"):
        assets["enabled"] = True
        assets["include"] = [str(a["dir"])]
        if a.get("chunk_mb") is not None:
            try:
                assets["chunk_size"] = int(a["chunk_mb"])
            except (TypeError, ValueError):
                notes.append("assets.chunk_mb=%r 非整数，已忽略"
                             % a.get("chunk_mb"))
        if a.get("chunk_compress") is not None:
            assets["compress"] = bool(a["chunk_compress"])
        if a.get("out"):
            notes.append("assets.out=%r 在 schema v2 暂无对应字段，未迁移"
                         % a["out"])
        if a.get("bind") and a.get("bind") != "same":
            notes.append("assets.bind=%r 未迁移" % a["bind"])
    elif isinstance(a, dict) and a:
        notes.append("assets 配置缺少 dir，未迁移")
    if assets:
        out["assets"] = assets

    d = data.get("deliver")
    delivery = {}
    build = {}
    if isinstance(d, dict):
        if d.get("out"):
            delivery["output"] = str(d["out"])
        if d.get("smoke") is not None:
            try:
                build["verify"] = float(d["smoke"]) > 0
            except (TypeError, ValueError):
                notes.append("deliver.smoke=%r 非数值，已忽略"
                             % d.get("smoke"))
    if delivery:
        out["delivery"] = delivery
    if build:
        out["build"] = build

    pl = data.get("plugins")
    if isinstance(pl, list) and pl:
        mods = []
        for item in pl:
            if isinstance(item, str) and item:
                mods.append(item)
            elif isinstance(item, dict) and item.get("path"):
                mods.append(str(item["path"]))
                if item.get("options"):
                    notes.append("plugins[%s].options 未迁移（需人工确认）"
                                 % item["path"])
        if mods:
            out["plugins"] = {"enabled": False, "modules": mods}
    return out, notes


def adapt_legacy_json(data, accept=False):
    """旧 ``apelock.json``（hooks/plugins，及可能的交付字段）→ (v2 部分, 提示)。

    ``accept=False`` 时 hooks/plugins 一律 ``enabled = false``，防止构建侧
    可执行代码被静默启用。
    """
    out = {}
    notes = []
    if not isinstance(data, dict):
        return out, notes

    def _as_list(v):
        if v is None:
            return []
        if isinstance(v, str):
            return [v] if v else []
        if isinstance(v, (list, tuple)):
            return [str(x) for x in v if x]
        return []

    pre = _as_list(data.get("pre_build"))
    post = _as_list(data.get("post_build"))
    if pre or post:
        out["hooks"] = {"enabled": bool(accept), "pre_build": pre,
                        "post_build": post}
        if not accept:
            notes.append(
                "检测到 apelock.json 构建钩子（构建侧可执行代码）："
                "默认 enabled=false；确认可信后设 [hooks] enabled = true "
                "或运行 project migrate --accept-hooks")
    mods = []
    for item in (data.get("plugins") or []) if isinstance(
            data.get("plugins"), list) else []:
        if isinstance(item, str) and item:
            mods.append(item)
        elif isinstance(item, dict) and item.get("path"):
            mods.append(str(item["path"]))
            if item.get("options"):
                notes.append("插件 %s 的 options 未迁移（需人工确认）"
                             % item["path"])
    ast_post = _as_list(data.get("ast_post"))
    if mods or ast_post:
        out["plugins"] = {"enabled": bool(accept), "modules": mods,
                          "ast_post": ast_post}
        if not accept:
            notes.append(
                "检测到 apelock.json 插件：默认 enabled=false；确认可信后设"
                " [plugins] enabled = true 或运行 project migrate "
                "--accept-hooks")
    if any(k in data for k in _LEGACY_DELIVER_KEYS):
        filtered = {k: v for k, v in data.items()
                    if k not in ("pre_build", "post_build", "plugins",
                                 "ast_post")}
        part, n2 = adapt_legacy_deliver(filtered)
        for k, v in part.items():
            out.setdefault(k, v)
        notes.extend(n2)
    return out, notes

# ------------------------------------------------------------------ 渲染/迁移

def render_v2(cfg, header=None, notes=None, hooks_hint="",
              plugins_hint=""):
    """把配置渲染为带注释的 schema v2 TOML 文本。"""
    c = _normalize(cfg)
    lines = []
    if header:
        for ln in header.splitlines():
            lines.append("# " + ln if ln else "#")
    lines.append("config_version = %d" % SCHEMA_VERSION)

    def sec(name, comment=""):
        lines.append("")
        if comment:
            lines.append("# " + comment)
        lines.append("[%s]" % name)

    def kv(key, val):
        lines.append("%s = %s" % (key, toml_subset.format_value(val)))

    proj = c.get("project") or {}
    sec("project")
    kv("name", proj.get("name", ""))
    kv("version", proj.get("version", "0.1.0"))
    kv("entry", proj.get("entry", ""))
    kv("language", proj.get("language", "python"))

    build = c.get("build") or {}
    sec("build")
    kv("target", build.get("target", ""))
    kv("mode", build.get("mode", "standalone"))
    kv("engine", build.get("engine", "auto"))
    kv("output", build.get("output", "dist"))
    kv("verify", bool(build.get("verify", True)))

    prot = c.get("protection") or {}
    sec("protection")
    kv("level", prot.get("level", "L3"))
    kv("engine", prot.get("engine", "auto"))
    kv("target", prot.get("target", "desktop"))
    mods = prot.get("modules") or {}
    sec("protection.modules")
    kv("include", list(mods.get("include") or []))
    kv("exclude", list(mods.get("exclude") or []))
    feats = prot.get("features") or {}
    sec("protection.features")
    for k in ("string_encrypt", "control_flow", "function_compile",
              "anti_debug"):
        kv(k, bool(feats.get(k, False)))
    for k in sorted(feats):
        if k in ("string_encrypt", "control_flow", "function_compile",
                 "anti_debug"):
            continue
        kv(k, feats[k])

    lic = c.get("license") or {}
    sec("license")
    kv("enabled", bool(lic.get("enabled", False)))
    kv("product", lic.get("product", ""))
    kv("binding", lic.get("binding", "machine"))
    kv("expiry", lic.get("expiry", ""))
    kv("features", lic.get("features", ""))
    if lic.get("key_id"):
        kv("key_id", lic["key_id"])
    if lic.get("revoke_file"):
        kv("revoke_file", lic["revoke_file"])

    assets = c.get("assets") or {}
    sec("assets")
    kv("enabled", bool(assets.get("enabled", False)))
    kv("encrypt", bool(assets.get("encrypt", True)))
    kv("include", list(assets.get("include") or []))
    kv("chunk_size", int(assets.get("chunk_size", 0) or 0))
    kv("compress", bool(assets.get("compress", False)))
    kv("target", assets.get("target", "desktop"))

    dl = c.get("delivery") or {}
    sec("delivery")
    kv("format", dl.get("format", "abx"))
    kv("runtime", dl.get("runtime", "apebox"))
    kv("sign", bool(dl.get("sign", True)))
    kv("strict", bool(dl.get("strict", True)))
    kv("output", dl.get("output", "dist"))

    rt = c.get("runtime") or {}
    sec("runtime")
    kv("platforms", list(rt.get("platforms") or []))

    hk = c.get("hooks") or {}
    sec("hooks", "构建侧可执行代码（信任边界）：默认关闭，需显式 enabled = true")
    kv("enabled", bool(hk.get("enabled", False)))
    if hooks_hint:
        lines.append("# " + hooks_hint)
    if hk.get("pre_build"):
        kv("pre_build", list(hk["pre_build"]))
    if hk.get("post_build"):
        kv("post_build", list(hk["post_build"]))

    pl = c.get("plugins") or {}
    sec("plugins", "构建侧可执行代码（信任边界）：默认关闭，需显式 enabled = true")
    kv("enabled", bool(pl.get("enabled", False)))
    if plugins_hint:
        lines.append("# " + plugins_hint)
    if pl.get("modules"):
        kv("modules", list(pl["modules"]))
    if pl.get("ast_post"):
        kv("ast_post", list(pl["ast_post"]))

    secrets = c.get("secrets") or {}
    sec("secrets", "只允许引用（env:/file:/kms:），禁止内联私钥/明文机密")
    for k in ("outer_key", "signing_key", "code_seed"):
        if secrets.get(k):
            kv(k, secrets[k])

    for name in ("protect", "pack"):
        block = c.get(name)
        if isinstance(block, dict) and block:
            lines.append("")
            lines.append("# 兼容旧命令（protect_config / packconfig）保留的"
                         "旧配置段")
            text = toml_subset.dumps({name: block}).strip("\n")
            lines.extend(text.splitlines())

    if notes:
        lines.append("")
        lines.append("# 迁移提示：")
        for n in notes:
            lines.append("# - %s" % n)
    return "\n".join(lines).rstrip("\n") + "\n"


def migrate_config(start=".", accept_hooks=False, dry_run=False):
    """把旧配置（legacy apelock.toml / yaml / json）迁移为 v2 apelock.toml。

    返回 ``{"ok", "path", "backup", "sources", "notes", "text"}``；
    覆盖已有文件前先备份为 ``apelock.toml.bak``。
    """
    root = os.path.abspath(start or ".")
    if os.path.isfile(root):
        root = os.path.dirname(root)
    toml_path = os.path.join(root, "apelock.toml")
    cfg = default_config()
    notes = []
    sources = []

    if os.path.isfile(toml_path):
        data = load_toml_file(toml_path)
        if "config_version" in data:
            return {"ok": False, "path": toml_path,
                    "error": "%s 已是 schema v2 配置，无需迁移" % toml_path}
        part, n = adapt_legacy_toml(data)
        cfg = merge_config(cfg, part)
        notes.extend(n)
        sources.append(toml_path)

    for name in ("apelock.yaml", "apelock.yml"):
        yp = os.path.join(root, name)
        if os.path.isfile(yp):
            try:
                raw = load_legacy_yaml_file(yp)
            except ConfigError as e:
                return {"ok": False, "path": yp, "error": str(e)}
            part, n = adapt_legacy_deliver(raw, source=yp)
            cfg = merge_config(cfg, part)
            notes.extend(n)
            sources.append(yp)
            break

    jp = os.path.join(root, "apelock.json")
    if os.path.isfile(jp):
        try:
            with open(jp, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, ValueError) as e:
            return {"ok": False, "path": jp,
                    "error": "apelock.json 解析失败: %s" % e}
        if not isinstance(raw, dict):
            return {"ok": False, "path": jp,
                    "error": "apelock.json 顶层必须是对象"}
        part, n = adapt_legacy_json(raw, accept=accept_hooks)
        cfg = merge_config(cfg, part)
        notes.extend(n)
        sources.append(jp)

    errs = validate(cfg)
    if errs:
        return {"ok": False, "path": toml_path,
                "error": "迁移结果未通过校验: " + "; ".join(errs)}

    hooks_hint = ""
    plugins_hint = ""
    hk = cfg.get("hooks") or {}
    if (hk.get("pre_build") or hk.get("post_build")) and \
            not hk.get("enabled"):
        hooks_hint = ("旧配置含构建钩子，默认未启用；确认可信后设 "
                      "enabled = true 或重新运行 project migrate "
                      "--accept-hooks")
    pl = cfg.get("plugins") or {}
    if (pl.get("modules") or pl.get("ast_post")) and \
            not pl.get("enabled"):
        plugins_hint = ("旧配置含插件，默认未启用；确认可信后设 "
                        "enabled = true 或重新运行 project migrate "
                        "--accept-hooks")
    text = render_v2(
        cfg, header="ApeLock 项目配置（apelock project migrate 生成，"
                    "schema v2）",
        notes=notes, hooks_hint=hooks_hint, plugins_hint=plugins_hint)
    res = {"ok": True, "path": toml_path, "backup": "",
           "sources": sources, "notes": notes, "text": text}
    if dry_run:
        res["dry_run"] = True
        return res
    res["dry_run"] = False
    if os.path.isfile(toml_path):
        backup = toml_path + ".bak"
        shutil.copy2(toml_path, backup)
        res["backup"] = backup
    with open(toml_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return res
