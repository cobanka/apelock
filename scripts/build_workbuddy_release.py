# -*- coding: utf-8 -*-
"""生成可发布的 WorkBuddy Skill + Connector 发布包。

按 WorkBuddy 插件 1.0.0 规范，Skill 与 Connector 位于同一个插件目录：
    skills/apelock-protect/SKILL.md   # Skill
    mcp.json + .codebuddy-plugin/plugin.json  # Connector
本脚本基于 scripts/build_offline_connector.py 生成两种可分发形态，
并补齐本地市场清单、发布说明、上架清单与 zip 归档。

用法：
    python scripts/build_workbuddy_release.py [--out DIR] [--full] [--zip PATH]

默认：
    --out  <ROOT>/release/workbuddy
    --zip  <ROOT>/release/apelock-workbuddy-skill-connector-<VERSION>.zip
"""
import argparse
import json
import os
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_offline_connector  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSION = "1.0.1"
AUTHOR_EMAIL = "13621002310@139.com"
TICKET_URL = "https://lock.apetour.cn/ticket?fp=<fp>"
TICKET_PUB = "c4e93533d8c03a8f260e310aebe691c4676ba46886c1f64571771bc133d8d526"  # pragma: allowlist secret（公开票据验签公钥）

PLUGINS = [
    ("apelock-code-protection-offline", False,
     "自带源码离线版：无需 pip install apelock，仅需本机 python，S1-S3 可用"),
    ("apelock-code-protection-center-offline", True,
     "自带源码离线版 + 中心代理：需填写中心地址与令牌，团队共享构建/发版/交付状态"),
]

FORBIDDEN_NAMES = ("private.pem", "product.key", "id_rsa", ".env", "token.json")


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _write_json(path, data):
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _scan_secrets(base):
    """禁止私钥/令牌/密钥文件进入发布包。"""
    hits = []
    for dp, dns, fns in os.walk(base):
        dns[:] = [d for d in dns if d not in ("__pycache__", ".pytest_cache")]
        for fn in fns:
            low = fn.lower()
            if any(bad in low for bad in FORBIDDEN_NAMES) or low.endswith(".lic"):
                hits.append(os.path.relpath(os.path.join(dp, fn), base))
    return hits


def _readme_text(full):
    mode = "--full（含 vendored Nuitka 4.4.1，S1-S4，AGPL-3.0）" if full \
        else "--slim（S1-S3，不含 vendored Nuitka）"
    return f"""# ApeLock WorkBuddy Skill + Connector 发布包 v{VERSION}

发布 / 联系邮箱：**{AUTHOR_EMAIL}**
上游仓库：`https://github.com/apelock/apelock`（MIT）

本包按 WorkBuddy 插件 1.0.0 规范组织：**每个插件目录同时包含 Skill 与 Connector**。
Skill 负责场景引导与产物处理，Connector 负责调用本机 MCP Server，两者不可拆开单独工作。

## 包内容

| 目录 / 文件 | 说明 |
|---|---|
| `apelock-code-protection-offline/` | **推荐对外交付**：自带 `vendor/apelock` 离线源码，无需 pip install，本机 python 在 PATH 即可，26 个工具 |
| `apelock-code-protection-center-offline/` | 离线 + 中心代理：安装时填中心地址与令牌（`X-ApeLock-Token`，非 Bearer），团队共享构建/发版/交付状态 |
| `.codebuddy-plugin/marketplace.json` | 本地市场清单，供 WorkBuddy 插件面板「添加市场」或目录型市场注册 |
| `PUBLISH_CHECKLIST.md` | 上架 WorkBuddy 开放平台前的材料与审核要点 |
| `README.md` | 本文件 |

每个插件目录结构：
```
.codebuddy-plugin/plugin.json   # 插件元数据（含 author.email）、Skill/Connector 展示信息
mcp.json                        # stdio MCP Server 配置，26 个工具
skills/apelock-protect/SKILL.md # Skill：工具选择、字段契约、危险操作确认
ai.workbuddy/assets/icon.svg    # 图标
ai.workbuddy/token-schema.json  # 仅 center-offline 含授权表单
README.md                       # 安装前提、用法、配置、能力边界
vendor/                         # 自带 apelock 源码 + 第三方许可证
```

生成形态：`{mode}`。

## 安装前提（必须告知用户）

- 本机 `python` 在 PATH 中（WorkBuddy 不托管 Python 运行时）。
- 签名 / 加密 / 许可证类工具需要 `cryptography`（`pip install cryptography`）。
- S2+ 保护等级需要 C 运行时 `apelock_runtime/*.pyd`，首次编译需本机 MSVC + Windows SDK。
- 本地进程类连接器进入更严格审核；源码仅在用户本机处理，不上传。

## 安装与验证

1. 本地分发：把本目录作为本地市场注册，或在插件面板安装上述任一插件目录。
2. 启用后**新开会话**，直接说「查一下 ApeLock 环境」验证；应回显 `version=1.11.91`、`center_mode=local`（或 `proxy → URL`）。
3. 工具共 **26 个**（`protect_python`、`issue_license`、`pack_model`、`get_machine_fp`、`service_info`、`list_builds`、`get_build`、`release_build`、`deliver_release`、`issue_trial`、`validate_license`、`revoke_license`、`center_stats`、`service_host_status`、`inspect_project`、`protect_source`、`build_project`、`package_workflow`、`manage_workflow`、`manage_license`、`manage_asset`、`deliver_package`、`manage_build_node`、`diagnose_environment`、`manage_approval`、`read_audit`）。
4. 产物字段契约：`protect_python` 返回 `artifacts_base64` / `artifact_sha256`；`pack_model` 返回单文件 `filename` + `model_base64`。不要将 base64 贴回对话。
5. `revoke_license` 与 `deliver_release` 属不可逆/外发操作，执行前必须向用户确认。

## 高安全档（L5 在线票据）

已部署独立票据服务（仅签发 + 裁决，不跑构建、不存源码、不托管 Python）：

- 票据端点：`{TICKET_URL}`
- 公钥（hex）：`{TICKET_PUB}`
- 部署与运营手册：上游仓库 `docs/KEYTICKET_SERVER_DEPLOY.md`

打包示例：
```
apelock lock app.py -o locked.py --level L5 \\
  --license keys/public.pem \\
  --outer-key-url '{TICKET_URL}' \\
  --ticket-pub {TICKET_PUB} --ticket-product ApeLock
```

## 诚实边界

- 离线版包含 ApeLock 引擎明文源码（MIT 开源设计）；**不包含客户项目源码、私钥、中心令牌**。
- 客户端保护只能抬高逆向成本，不能防已授权机器的 root + 内存 dump；需要真吊销请用 L5 在线票据，需要根治请把核心判定下沉服务端。
- 若要「引擎不以源码形式出现」，需另做 Nuitka 二进制化构建（当前发布包为源码离线版）。
"""


def _checklist_text():
    return f"""# WorkBuddy 上架检查清单（ApeLock Skill + Connector）

联系邮箱：**{AUTHOR_EMAIL}**

## 1. 包体自检（发布前必做）

- [ ] `validate_plugin.py <插件目录>` 两个形态均 0 error（本地进程审核提示为预期内）
- [ ] `python scripts/verify_connector_config.py` PASS（握手 / 工具数 25 / service_info）
- [ ] 密钥扫描无任何 `private.pem`、`product.key`、`.lic`、令牌文件
- [ ] `plugin.json` 的 `name` 与目录名一致，`connectors[].id` 与 `mcp.json` 服务名匹配
- [ ] `author.email` = `{AUTHOR_EMAIL}`，`version` 与发布说明一致
- [ ] Skill / README 工具数统一为 25，产物字段契约（`artifacts_base64` / `model_base64`）一致

## 2. 上架材料

| 材料 | 内容 |
|---|---|
| 插件中文名 | ApeLock 猿锁代码保护 |
| 插件英文名 | ApeLock Code Protection |
| 插件标识 | `apelock-code-protection-offline`（或 `-center-offline`） |
| 版本 | `{VERSION}` |
| 一句话描述 | Python/Java/C# 源码混淆、加密、许可证与一机一码交付 |
| 联系邮箱 | `{AUTHOR_EMAIL}` |
| 主页 / 仓库 | `https://github.com/apelock/apelock` |
| 许可证 | MIT（若选 `--full` 需附 vendored Nuitka AGPL-3.0 许可与源码获取方式） |
| 分类关键词 | obfuscator, code-protection, licensing, packer |
| 图标 | `ai.workbuddy/assets/icon.svg` |

## 3. 审核要点（本地进程类连接器）

- 说明 `command` 为何需要本机 `python`、平台不托管运行时。
- 说明源码仅在本机处理，不上传远端；center 形态需用户主动填写地址与令牌。
- 说明本地进程连接器更严格审查，包内无任何密钥/令牌/证书。
- 如选择二进制化形态，需额外说明 exe 来源、构建可复现性与杀软误报处理。

## 4. 发布渠道

1. **本地 / 私域分发**：直接交付 zip 或目录，用户通过插件面板安装；无需服务器、无需 PyPI。
2. **WorkBuddy 官方市场**：走开放平台审核流程，提交上述材料与 zip；上架与本包生成解耦。
3. **后续升级**：修改 `version` 才会触发更新；修改 `name` / `connectors[].id` 会破坏用户授权关联，不要改。
"""


def build_release(out_dir, full=False, zip_path=None):
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)

    built = []
    for name, center, desc in PLUGINS:
        plugin_dir = build_offline_connector.build(out_dir, full=full, center=center)
        built.append((name, desc, plugin_dir))

    # 本地市场清单（不依赖外部市场根是否存在）
    manifest = {
        "name": "workbuddy-plugins-local",
        "description": "ApeLock WorkBuddy Skill + Connector release marketplace",
        "plugins": [
            {"name": name, "source": "./" + name,
             "description": desc, "version": VERSION}
            for name, desc, _ in built
        ],
    }
    _write_json(os.path.join(out_dir, ".codebuddy-plugin", "marketplace.json"),
                manifest)
    _write(os.path.join(out_dir, "README.md"), _readme_text(full))
    _write(os.path.join(out_dir, "PUBLISH_CHECKLIST.md"), _checklist_text())

    hits = _scan_secrets(out_dir)
    if hits:
        raise SystemExit("发布包含敏感文件，已中止: " + ", ".join(hits))

    total = 0
    for dp, dns, fns in os.walk(out_dir):
        dns[:] = [d for d in dns if d not in ("__pycache__", ".pytest_cache")]
        for fn in fns:
            total += os.path.getsize(os.path.join(dp, fn))

    print("RELEASE dir :", out_dir)
    print("  plugins    :", ", ".join(n for n, _, _ in built))
    print("  mode       :", "full" if full else "slim")
    print("  author     :", AUTHOR_EMAIL)
    print("  version    :", VERSION)
    print("  size       : %.2f MB" % (total / (1024 * 1024)))
    print("  secrets    : 0")

    if zip_path:
        zip_path = os.path.abspath(zip_path)
        os.makedirs(os.path.dirname(zip_path), exist_ok=True)
        if os.path.exists(zip_path):
            os.remove(zip_path)
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED,
                             compresslevel=6) as zf:
            for dp, dns, fns in os.walk(out_dir):
                dns[:] = [d for d in dns
                          if d not in ("__pycache__", ".pytest_cache")]
                for fn in sorted(fns):
                    fp = os.path.join(dp, fn)
                    arc = os.path.join(os.path.basename(out_dir),
                                       os.path.relpath(fp, out_dir))
                    zf.write(fp, arc.replace("\\", "/"))
        print("RELEASE zip :", zip_path, "%.2f MB" %
              (os.path.getsize(zip_path) / (1024 * 1024)))
    return out_dir


def main():
    ap = argparse.ArgumentParser(description="生成 WorkBuddy Skill + Connector 发布包")
    ap.add_argument("--out", default=os.path.join(ROOT, "release", "workbuddy"),
                    help="发布目录（默认 <ROOT>/release/workbuddy）")
    ap.add_argument("--full", action="store_true",
                    help="含 vendored Nuitka 4.4.1（约 40MB，AGPL-3.0）")
    ap.add_argument("--zip", default=None, help="zip 归档路径（默认 <ROOT>/release/apelock-workbuddy-skill-connector-<ver>.zip）")
    args = ap.parse_args()
    zip_path = args.zip or os.path.join(
        ROOT, "release", "apelock-workbuddy-skill-connector-%s.zip" % VERSION)
    build_release(args.out, full=args.full, zip_path=zip_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
