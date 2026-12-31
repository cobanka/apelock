# -*- coding: utf-8 -*-
"""``apelock.toml [pack]`` 段读取（打包平台 M5）。

配置示例::

    [pack]
    entry = "src/app.py"
    name = "myapp"
    icon = "assets/logo.ico"
    onefile = true
    console = false
    outdir = "dist"

查找规则复用 ``apelock.protect_config.find_config``（从 start 向上 8 层
找 apelock.toml）；3.11+ 用 tomllib，低版本走 apelock.toml_subset；项目 TOML 损坏
时抛异常（fail-closed），不再静默当作空配置。
"""

import os

from apelock.protect_config import _read_toml, find_config


def load_pack_config(start=""):
    """返回归一化后的 [pack] 配置 dict（缺省空 dict）。"""
    path = find_config("", start or os.getcwd())
    if not path:
        return {}
    try:
        data = _read_toml(path)
    except OSError:
        return {}
    pack = data.get("pack") or {}
    if not isinstance(pack, dict):
        return {}
    out = {}
    for key in ("entry", "name", "icon", "outdir"):
        val = pack.get(key)
        if isinstance(val, str) and val.strip():
            out[key] = val.strip()
    for key in ("onefile", "console"):
        if key in pack:
            val = pack.get(key)
            if isinstance(val, bool):
                out[key] = val
            elif isinstance(val, str) and val.lower() in ("true", "false"):
                out[key] = val.lower() == "true"
    out["_path"] = path
    return out
