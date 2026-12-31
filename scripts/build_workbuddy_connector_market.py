# -*- coding: utf-8 -*-
"""生成 WorkBuddy 开放平台「连接器市场」提交包。

依据 https://open.workbuddy.cn/docs/connector：
    connector-meta.json   # 必须，根目录
    mcp.json              # 必须，仅一个 MCP Server
    icon.svg              # 必须，根目录
    token-schema.json     # auth_mode=token 时需要
    README.md             # 可选说明

与「插件市场 / 本地插件包」不同，连接器市场要求 zip 根目录平铺元数据文件；
本生成器采用**离线自包含形态**：随包附带 `vendor/apelock/`，`mcp.json`
设 `cwd=${PLUGIN_ROOT}/vendor`，用户只需本机 python 3.9+ 在 PATH，
**无需 PyPI**（PyPI 已发布官方包 `apelock==1.11.91`，轻壳/自定义 MCP
形态可直接 pip 安装；私钥仍不进包）。

用法：
    python scripts/build_workbuddy_connector_market.py
"""
import json
import os
import re
import shutil
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_offline_connector  # noqa: E402
import build_workbuddy_release  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_ICON = os.path.join(ROOT, "deploy", "workbuddy-connector",
                        "apelock-code-protection", "ai.workbuddy", "assets", "icon.svg")
RELEASE = os.path.join(ROOT, "release")
OUT = os.path.join(RELEASE, "connector-market")
# 与合包/拆包脚本共享版本与作者邮箱单一真源，避免多份硬编码漂移
VERSION = build_workbuddy_release.VERSION
EMAIL = build_workbuddy_release.AUTHOR_EMAIL

SOURCE_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def _write_json(path, data):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _meta(source, center=False):
    suffix = "（中心代理版）" if center else ""
    name_zh = "ApeLock 猿锁代码保护" + suffix
    name_en = "ApeLock Code Protection" + (" (Center)" if center else "")
    desc_zh = ("通过 MCP 调用本机 ApeLock 引擎，完成 Python/Java/C# 源码混淆、"
               "加密、许可证签发与一机一码交付，共 26 个工具。"
               + ("中心代理版需填写中心地址与令牌。" if center else ""))
    desc_en = ("Protect Python/Java/C# code with obfuscation, encryption, licensing "
               "and machine-bound delivery via 26 local MCP tools."
               + (" Requires center URL and token." if center else ""))
    d = {
        "name": name_zh,
        "name_zh": name_zh,
        "name_en": name_en,
        "description": desc_zh,
        "description_zh": desc_zh,
        "description_en": desc_en,
        "source": source,
        "type": "mcp",
        "version": VERSION,
        "minWorkbuddyVersion": "4.24.0",
        "examples_zh": [
            "把这段 Python 保护成 S3 一机一码包",
            "给这台机器发 30 天试用许可",
            "查一下 ApeLock 环境和机器指纹",
        ],
        "examples_en": [
            "Protect this Python code as an S3 machine-bound package",
            "Issue a 30-day trial license for this machine",
            "Check ApeLock environment and machine fingerprint",
        ],
    }
    if center:
        d["auth_mode"] = "token"
    return d


def _mcp(source, center=False):
    server = {
        "type": "stdio",
        "command": "python",
        "args": ["-m", "apelock.mcp_server"],
        "cwd": "${PLUGIN_ROOT}/vendor",
    }
    if center:
        server["env"] = {
            "APELOCK_CENTER_URL": "${APELOCK_CENTER_URL}",
            "APELOCK_CENTER_TOKEN": "${APELOCK_CENTER_TOKEN}",
        }
    return {"mcpServers": {source: server}}


def _token_schema():
    return {
        "title": "ApeLock 打包中心配置",
        "title_en": "ApeLock Packaging Center",
        "description": "填写团队 ApeLock 打包中心地址与访问令牌。凭证仅存储在本机 ~/.workbuddy 目录下；令牌由中心管理员签发，使用 X-ApeLock-Token 请求头（非 Bearer）。",
        "description_en": "Enter your team ApeLock center URL and access token. Credentials are stored locally under ~/.workbuddy only.",
        "docUrl": "https://github.com/apelock/apelock/blob/main/docs/APELOCK_MCP_CONNECTOR_PLAN.md",
        "docLabel": "如何获取中心令牌？",
        "fields": [
            {
                "key": "APELOCK_CENTER_URL",
                "label": "中心地址",
                "label_en": "Center URL",
                "type": "text",
                "required": True,
                "placeholder": "http://<center-host>:port",
                "description": "不带尾部斜杠；中心须可从本机访问。",
            },
            {
                "key": "APELOCK_CENTER_TOKEN",
                "label": "访问令牌",
                "label_en": "Access Token",
                "type": "password",
                "required": True,
                "placeholder": "由中心管理员签发",
                "description": "用于 X-ApeLock-Token 请求头，不要泄露或提交到仓库。",
            },
        ],
    }


def _readme(source, center):
    return f"""# ApeLock 猿锁代码保护 Connector（WorkBuddy 连接器市场）

发布 / 联系邮箱：`{EMAIL}` · 版本：`{VERSION}` · 许可证：MIT
Connector ID (`source`)：`{source}`

## 安装前提

- 本机 `python` 3.9+ 在 PATH 中（WorkBuddy 不托管 Python 运行时）。
- **无需 PyPI / 无需 `pip install apelock`**：本连接器自带 `vendor/apelock/`
  引擎快照，`mcp.json` 以 `cwd=${{PLUGIN_ROOT}}/vendor` 启动 `python -m apelock.mcp_server`。
- PyPI 已发布官方包 `apelock==1.11.91`：仅轻壳/自定义 MCP 形态（`mcp.json` 无 `cwd`）
  需要 `pip install "apelock>=1.11.91"`。
- 可选：Ed25519 许可证签发/验签等加密工具另需 `pip install cryptography`；
  S2+ 保护等级需要 C 运行时 `apelock_runtime/*.pyd`，首次编译需本机 MSVC + Windows SDK。
""" + ("- 中心代理模式需填写中心地址与访问令牌（见安装弹窗表单），令牌由中心管理员签发。\n"
       if center else "") + f"""
## 用法

安装后在对话里直接说需求：

- "把这段 Python 保护成 S3 一机一码包"
- "给这台机器发 30 天试用许可"
- "查一下 ApeLock 环境和机器指纹"
- "查最新构建，发版并生成下载链接"

共 26 个工具，产物字段契约：`protect_python` 返回 `artifacts_base64` / `artifact_sha256`，
`pack_model` 返回单文件 `filename` + `model_base64`。`revoke_license` / `deliver_release`
属不可逆或外发操作，执行前请向用户确认。

## 配置与边界

- 本地模式直连本机存储，不上传源码到任何远端；私钥存于本机 `${{PLUGIN_DATA}}/keys`（或 `~/.apelock/keys`），不进包。
- 本连接器为离线自包含形态，包内自带 ApeLock 引擎源码（`vendor/apelock/`），但**不含任何私钥或令牌**；如需二进制引擎，请走私有分发/插件包。
- 高安全档 L5 在线票据：`https://lock.apetour.cn/ticket?fp=<fp>`（详见上游仓库 `docs/KEYTICKET_SERVER_DEPLOY.md`）。
"""


def _validate(pkg, center):
    meta = json.load(open(os.path.join(pkg, "connector-meta.json"), encoding="utf-8"))
    assert SOURCE_RE.match(meta["source"]), "source 非 kebab-case"
    for k in ("name", "name_en", "description", "description_zh", "description_en",
              "source", "examples_zh", "examples_en"):
        assert k in meta and meta[k], "缺少 " + k
    assert meta.get("type", "mcp") == "mcp"
    assert 2 <= len(meta["examples_zh"]) <= 5 and 2 <= len(meta["examples_en"]) <= 5
    if center:
        assert meta["auth_mode"] == "token"
        assert meta["minWorkbuddyVersion"] >= "4.23.0"
    mj = json.load(open(os.path.join(pkg, "mcp.json"), encoding="utf-8"))
    assert len(mj["mcpServers"]) == 1, "只能有一个 MCP Server"
    srv = next(iter(mj["mcpServers"].values()))
    assert srv["command"] == "python" and srv["args"] == ["-m", "apelock.mcp_server"]
    assert srv.get("cwd") == "${PLUGIN_ROOT}/vendor", "离线版 cwd 必须指向包内 vendor"
    assert os.path.isfile(os.path.join(pkg, "vendor", "apelock", "mcp_server.py"))
    assert os.path.isfile(os.path.join(pkg, "icon.svg"))
    if center:
        ts = json.load(open(os.path.join(pkg, "token-schema.json"), encoding="utf-8"))
        keys = {f["key"] for f in ts["fields"]}
        assert all(f["type"] == "password" for f in ts["fields"] if "TOKEN" in f["key"])
        for k, v in srv["env"].items():
            assert v.startswith("${") and v.endswith("}") and v[2:-1] in keys
    # 密钥扫描
    for fn in os.listdir(pkg):
        low = fn.lower()
        assert "private" not in low and not low.endswith((".pem", ".key", ".lic")), fn
    return meta["source"]


def _zip_flat(pkg, zip_path):
    """zip 根目录平铺元数据文件，并附带 vendor/ 子树（平台解析要求）。"""
    if os.path.exists(zip_path):
        os.remove(zip_path)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for fn in sorted(os.listdir(pkg)):
            fp = os.path.join(pkg, fn)
            if os.path.isfile(fp):
                zf.write(fp, fn)
                # 平台报错文案为大写 C 的 Connector-meta.json，官方文档为小写 c；
                # zip 内同时放两份内容一致的条目，兼容两种大小写解析。
                if fn == "connector-meta.json":
                    with open(fp, "rb") as f:
                        zf.writestr("Connector-meta.json", f.read())
            elif os.path.isdir(fp):
                for dp, dns, fns in os.walk(fp):
                    dns[:] = [d for d in dns
                              if d not in ("__pycache__", ".pytest_cache")]
                    for sub in sorted(fns):
                        sfp = os.path.join(dp, sub)
                        zf.write(sfp, os.path.relpath(sfp, pkg).replace("\\", "/"))


def _zip_plugin_form(plugin_dir, zip_path):
    """保留插件包形态备份（带顶层目录）。"""
    if os.path.exists(zip_path):
        os.remove(zip_path)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for dp, dns, fns in os.walk(plugin_dir):
            dns[:] = [d for d in dns if d not in ("__pycache__", ".pytest_cache")]
            for fn in sorted(fns):
                fp = os.path.join(dp, fn)
                arc = os.path.join(os.path.basename(plugin_dir),
                                   os.path.relpath(fp, plugin_dir))
                zf.write(fp, arc.replace("\\", "/"))


def build(out_dir=None, zip_dir=None):
    """生成连接器市场包；可选 out_dir/zip_dir 便于测试隔离，默认写 release/。"""
    out = out_dir or OUT
    zdir = zip_dir or RELEASE
    os.makedirs(out, exist_ok=True)
    os.makedirs(zdir, exist_ok=True)
    specs = [
        ("apelock-code-protection", False,
         "apelock-code-protection-connector"),
        ("apelock-code-protection-center", True,
         "apelock-code-protection-center-connector"),
    ]
    for source, center, plugin_name in specs:
        pkg = os.path.join(out, source)
        if os.path.exists(pkg):
            shutil.rmtree(pkg)
        os.makedirs(pkg)
        _write_json(os.path.join(pkg, "connector-meta.json"), _meta(source, center))
        _write_json(os.path.join(pkg, "mcp.json"), _mcp(source, center))
        shutil.copy2(SRC_ICON, os.path.join(pkg, "icon.svg"))
        if center:
            _write_json(os.path.join(pkg, "token-schema.json"), _token_schema())
        _write(os.path.join(pkg, "README.md"), _readme(source, center))
        # 离线自包含：复制 apelock 源码到 vendor/，避免依赖 PyPI 发布
        with tempfile.TemporaryDirectory(prefix="apelock_mkt_vendor_") as td:
            offline = build_offline_connector.build(td, full=False, center=center)
            shutil.copytree(os.path.join(offline, "vendor"),
                            os.path.join(pkg, "vendor"))
        _validate(pkg, center)
        # 市场上传 zip（覆盖同名旧插件包 zip，方便直接重新上传）
        zp = os.path.join(zdir, "%s-%s.zip" % (plugin_name, VERSION))
        _zip_flat(pkg, zp)
        # 原插件包形态另存备份
        old = os.path.join(zdir, "workbuddy-split", plugin_name)
        if os.path.isdir(old):
            _zip_plugin_form(old, os.path.join(zdir, "%s-plugin-%s.zip" % (plugin_name, VERSION)))
        print("MARKET connector:", source, "->", zp,
              "%.1f KB" % (os.path.getsize(zp) / 1024))


if __name__ == "__main__":
    build()
