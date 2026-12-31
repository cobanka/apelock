# -*- coding: utf-8 -*-
"""apelock.yaml 统一配置（v1.11.12，改进项 4）。

一个文件作为交付配置的单一事实源，`deliver` / `lock` / `assets pack`
都读它——CI 和本地共享同一份配置，命令行只剩 `apelock deliver`。

    # apelock.yaml
    project: OEC
    level: L4
    product: OEC
    customer: 客户A
    expiry: "2027-12-31"
    license_id: OEC-C1
    features: pro,lab
    msg_lang: en
    assets:
      dir: res/            # 打包这个目录
      out: assets.ape
      chunk_mb: 16
      chunk_compress: true
      bind: same           # same=沿用交付绑定指纹
    deliver:
      out: dist/
      smoke: 5
    protect:               # 透传 apelock.toml 的 [protect.*]（可选）
      dyn: {include: [], exclude: []}

YAML 缺失时回退 JSON（apelock.json 位置放 yaml 同格式也可读）。
依赖：PyYAML（可选）；未安装时仅支持 JSON 格式的 apelock.yaml。
"""

import json
import os


DEFAULTS = {
    "project": "APP",
    "level": "L4",
    "product": "APP",
    "customer": "",
    "expiry": "2030-12-31",
    "license_id": "",
    "features": "",
    "msg_lang": "zh",
    "bind": "",
    "assets": {},
    "deliver": {},
    "protect": None,
    "plugins": [],
}


def find_config(start: str = "") -> str:
    """向上查找 apelock.yaml（或 .yml / .json）。"""
    cur = os.path.abspath(start or os.getcwd())
    if os.path.isfile(cur):
        cur = os.path.dirname(cur)
    names = ("apelock.yaml", "apelock.yml", "apelock.json")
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


def load_config(path: str = "", start: str = "") -> dict:
    """读 apelock.yaml（合并 DEFAULTS）。找不到返回 {}。"""
    p = path or find_config(start)
    if not p or not os.path.isfile(p):
        return {}
    if p.endswith(".json"):
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
    else:
        try:
            import yaml
        except ImportError:
            # PyYAML 缺失：尝试 JSON 兼容解析（yaml 是 json 超集的一层）
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
        else:
            with open(p, encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ValueError("%s 顶层必须是映射" % p)
    cfg = dict(DEFAULTS)
    cfg.update({k: v for k, v in data.items() if v is not None})
    return cfg


def validate(cfg: dict) -> list:
    """校验配置。返回错误列表（空=通过）。"""
    errs = []
    if cfg.get("level") not in ("L1", "L2", "L3", "L4", "L5", None):
        errs.append("level 须为 L1-L5")
    a = cfg.get("assets") or {}
    if a.get("dir") and not a.get("dir", "").strip():
        errs.append("assets.dir 不能为空字符串")
    d = cfg.get("deliver") or {}
    if d.get("smoke") is not None and float(d.get("smoke", 0)) < 0:
        errs.append("deliver.smoke 不能为负")
    return errs


def config_summary(cfg: dict) -> str:
    """单行摘要（deliver / doctor 展示用）。"""
    parts = [cfg.get("project", "?"), "level=%s" % cfg.get("level")]
    a = cfg.get("assets") or {}
    if a.get("dir"):
        parts.append("assets=%s" % a["dir"])
    d = cfg.get("deliver") or {}
    if d.get("out"):
        parts.append("out=%s" % d["out"])
    return "  ".join(str(x) for x in parts)
