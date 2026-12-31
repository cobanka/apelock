# WorkBuddy Skill + Connector 发布包

联系 / 发布邮箱：`13621002310@139.com`

## 产物入口

| 路径 | 说明 |
|---|---|
| `release/apelock-workbuddy-skill-connector-1.0.1.zip` | 可直接分发的 zip 归档（2.23 MB，454 项） |
| `release/workbuddy/` | 解压后的发布目录，含两个插件目录、市场清单、README、上架清单 |
| `scripts/build_workbuddy_release.py` | 一键再生成脚本（`--full` 可含 vendored Nuitka） |

按 WorkBuddy 插件 1.0.0 规范，Skill 与 Connector 位于**同一个插件目录**：`skills/apelock-protect/SKILL.md` + `mcp.json` + `.codebuddy-plugin/plugin.json`。

## 两形态

| 插件目录 | 依赖 | 授权 | 适用 |
|---|---|---|---|
| `apelock-code-protection-offline` | 自带 `vendor/apelock`，仅需本机 python（签名类另需 `cryptography`） | 无 | 对外交付、离线环境（推荐） |
| `apelock-code-protection-center-offline` | 同上 + 可达中心 | 授权表单填中心地址与令牌（`X-ApeLock-Token`） | 团队共享构建/发版/交付 |

两形态均 **26 个工具**，`author.email` 均为 `13621002310@139.com`，`version=1.0.1`。

## 分离发布（Skill 与 Connector 各自独立成包）

如需在 WorkBuddy 的 Skill 市场与连接器市场分别上架，用 `scripts/build_workbuddy_split_release.py` 生成 `release/workbuddy-split/` 与 3 个独立 zip：

| 包 / zip | 内容 | 独立可用 |
|---|---|---|
| `apelock-protect-skill` / `apelock-protect-skill-1.0.1.zip` | 仅 `skills/apelock-protect/SKILL.md`（4 项），无 `mcp.json`、无 `connectors[]` | ❌ 需另装 Connector |
| `apelock-code-protection-connector` / `...-1.0.1.zip` | `mcp.json` + `vendor/` + 图标，无 `skills/` | ✅ 26 工具可调用，缺 Skill 引导 |
| `apelock-code-protection-center-connector` / `...-1.0.1.zip` | 同上 + 中心代理授权表单 | ✅ 26 工具可调用，缺 Skill 引导 |

Skill 包正文已改为引导先安装独立 Connector；Connector 包 README 已改为引导另装 `apelock-protect-skill`。三个包 `validate_plugin.py` 均 valid，两 Connector 按各自 `mcp.json` 握手 26 工具，密钥扫描 0 命中。推荐组合：`apelock-protect-skill` + 对应 Connector。

**技能市场上架 zip 形态（实测踩坑）**：WorkBuddy「配置技能 → 上传压缩包」按根目录解析 `SKILL.md`，不接受套一层插件目录（`apelock-protect-skill/skills/apelock-protect/SKILL.md` 会报「未找到 SKILL.md，请确保该路径文件存在」）。因此 `apelock-protect-skill-1.0.1.zip` 已改为**根目录直接放 `SKILL.md`**（仅 1 项，无插件壳）；插件目录形态另存 `apelock-protect-skill-plugin-1.0.1.zip` 供本地插件市场使用。

**技能市场 frontmatter 必填字段**（平台二次报错后补齐）：除 `name` / `description` 外还需 `version`、`display_name`、`display_name_en`、`description_zh`、`description_en`。这些字段由 `_zip_skill_upload()` 在打上传 zip 时注入，插件包内 `SKILL.md` 保持标准两字段，避免影响 `validate_plugin.py`。

## 连接器市场上架包（WorkBuddy 开放平台）

依据 `https://open.workbuddy.cn/docs/connector`，连接器市场与插件市场格式不同：要求 zip **根目录平铺** `connector-meta.json` + `mcp.json` + `icon.svg`（`auth_mode: token` 另需 `token-schema.json`），且 `connector-meta.json` 必须含 `name`/`name_en`/`description`/`description_zh`/`description_en`/`source`(kebab-case)/`examples_zh`/`examples_en`/`version`。

| zip | `source` | 认证 | 说明 |
|---|---|---|---|
| `release/apelock-code-protection-connector-1.0.1.zip` | `apelock-code-protection` | 无 | 本地 stdio 轻壳，26 工具 |
| `release/apelock-code-protection-center-connector-1.0.1.zip` | `apelock-code-protection-center` | `token` | 中心代理，表单注入 `APELOCK_CENTER_URL` / `APELOCK_CENTER_TOKEN` |

- 由 `scripts/build_workbuddy_connector_market.py` 生成到 `release/connector-market/`。
- 平台报错文案为大写 `Connector-meta.json`，官方文档为小写 `connector-meta.json`；zip 内同时放两份内容一致的条目兼容两种解析。
- 市场上传包为**离线自包含**：随包附带 `vendor/apelock/`，`mcp.json` 设 `cwd=${PLUGIN_ROOT}/vendor`，**无需 PyPI**；PyPI 已发布官方包 `apelock==1.11.91`，轻壳/自定义 MCP 形态可直接 `pip install "apelock>=1.11.91"`。原插件包形态另存 `*-plugin-<版本>.zip` 供私域交付。
- 已按市场 `mcp.json` 实测握手 `2024-11-05` / 26 工具 / `service_info 1.11.91`；自测环境需能 `import apelock`。

## 生成与校验

```bash
python scripts/build_workbuddy_release.py
python <plugin-creator>/scripts/validate_plugin.py release/workbuddy/apelock-code-protection-offline
python <plugin-creator>/scripts/validate_plugin.py release/workbuddy/apelock-code-protection-center-offline
python scripts/verify_connector_config.py
```

已验证结果：
- `validate_plugin.py` 两形态均 `valid`（本地进程更严格审核提示为预期内）。
- 两形态按各自 `mcp.json` 原样 stdio 握手：`initialize=2024-11-05`、`tools=25`、`service_info version=1.11.91 / center_mode=local`。
- `verify_connector_config.py` 2/2 PASS；`tests/test_connector_skill_consistency.py` 4 passed / 1 skipped。
- 密钥扫描 0 命中（无 `private.pem`、`product.key`、`.lic`、令牌文件）；zip `testzip()` 为 None。

## 高安全档与诚实边界

- L5 在线票据服务已部署在 `lock.apetour.cn`：`https://lock.apetour.cn/ticket?fp=<fp>`，公钥 `c4e93533d8c03a8f260e310aebe691c4676ba46886c1f64571771bc133d8d526`，详见 `docs/KEYTICKET_SERVER_DEPLOY.md`。
- 离线包自带 ApeLock 引擎明文源码（MIT 开源），不含客户项目源码、私钥与中心令牌。
- 「引擎不以源码形式出现」的 Nuitka 二进制化构建尚未完成：Python 3.13 + zig 编译 `libzigc` 失败，切 Python 3.12 + `--mingw64` 时卡死在 ccache（已终止该编译进程）。当前发布包为源码离线版；如需纯二进制 Connector，需另以 `--disable-ccache` 或干净缓存重编后再出包。
