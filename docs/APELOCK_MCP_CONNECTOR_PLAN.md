# ApeLock MCP Server → WorkBuddy Connector 规划

> 版本：v0.3（2026-12-16）
> 状态：**P0–P4 全部落地**；D1/D2/D3 按推荐值定稿，P4 三种形态齐备
> 基线：代码 HEAD 见 `git log`（P4 提交后），本地与远端 0/0 一致
> 依据：WorkBuddy Agent Plugins 1.0.0 + `ai.workbuddy` 扩展规范（plugin-creator skill）

## 落地结果速览（v0.2）

| 阶段 | 状态 | 证据 |
|---|---|---|
| P0 决策 | done | D1=**A 轻壳+pip 依赖** / D2=**本地免授权** / D3=**apelock-code-protection**（服务名 `apelock`） |
| P1 骨架 | done | 插件生成于 `~/.workbuddy/plugins/marketplaces/workbuddy-plugins-local/apelock-code-protection/`；`validate_plugin.py` 0 error（1 条本地进程审核提示，预期内） |
| P2 文档测试 | done | 新增 `docs/MCP_SERVER.md`、README 文档导航 2 行、`tests/test_mcp_protocol.py`（16 项） |
| P3 注册联调 | done | `register_plugin.py` 注册本地市场成功；`scripts/verify_mcp_connector.py` 走 stdio 完成握手→13 工具→S1 保护→产物解码落盘→sha256 全匹配（RESULT=PASS）；`service_info` 实测 `v1.11.83` / local 模式。**注**：注册到市场≠安装启用，`list_installed_plugins` 当前仅显示两个官方 connector；插件需在 WorkBuddy 插件面板本地安装启用后才生效 |
| P4 增强 | done | G-3 协议版本协商 + G-5 stdio 健壮性（协议测试 22 passed）；D2 中心代理形态（`token-schema.json` 授权，validate 0 error）；D1-B 离线版生成脚本（`--slim` 2.6MB / `--full` 40MB，从 `vendor/apelock` 独立启动实测 PASS）。三种形态源统一到 `deploy/workbuddy-connector/`，详见 §10 |

插件包内文件：`.codebuddy-plugin/plugin.json`、`mcp.json`、`skills/apelock-protect/SKILL.md`、`ai.workbuddy/assets/icon.svg`、`README.md`；中心形态另含 `ai.workbuddy/token-schema.json`。无密钥、无令牌写死（中心令牌仅空占位）；仅 D1-B 离线版含 ApeLock 源码（按需生成、不入库）。

---

## 1. 现状评估（关键发现）

**ApeLock 已经是 MCP Server，不需要从零开发。** 这一点决定了整个规划的性质：不是"做 MCP"，而是"给现成的 MCP 套一层 WorkBuddy connector 分发壳"。

| 能力 | 现状 | 位置 |
|---|---|---|
| MCP 协议实现 | JSON-RPC 2.0 over stdio，手写主循环 | `apelock/mcp_server.py:815-897` |
| 工具数量 | **13 个**，覆盖代码保护→许可→构建→发版→交付全生命周期 | `apelock/mcp_server.py:52` |
| 握手 | `initialize` 声明 `protocolVersion: 2024-11-05`、`tools` capability | `apelock/mcp_server.py:824-833` |
| 双模式 | 本地模式（直连本地存储）/ 中心代理（`APELOCK_CENTER_URL` + `APELOCK_CENTER_TOKEN`） | `apelock/mcp_server.py:14-24` |
| 与 HTTP 层复用 | 打包中心 `server.py` / `worker_main.py` 直接 import `_tool_*`，MCP 是唯一构建引擎 | `apelock/packaging/server.py:1594`、`worker_main.py:210,290` |
| 零依赖 | 纯标准库，3.9+（`cryptography` 仅在签名类工具必需） | `pyproject.toml` |
| 文档 | **README 无 MCP 章节**，`docs/` 无 MCP 专文 | 缺口 G-1 |
| 测试 | 无独立的 MCP 协议/工具契约测试（仅安全测试间接 import） | 缺口 G-2 |

13 个工具清单：`protect_python`、`issue_license`、`pack_model`、`get_machine_fp`、`service_info`、`list_builds`、`get_build`、`release_build`、`deliver_release`、`issue_trial`、`validate_license`、`revoke_license`、`center_stats`。

### 1.1 发布 connector 前必须确认的三个现实约束

1. **`command` 只能是单个可执行文件**，不能带空格参数——ApeLock 的启动方式是 `python -m apelock.mcp_server`，要拆成 `command: "python"` + `args: ["-m", "apelock.mcp_server"]`。这要求**用户本机已安装 Python 且已 pip install apelock**（或插件自带源码，见 §3 决策 D1）。
2. **本地进程类连接器会进入更严格审核**，且平台不提供托管运行时——`python` 依赖用户环境，交付说明必须写清。
3. **包内不得出现任何密钥/令牌**——ApeLock 的 `keys/private.pem` 绝不能进插件包；授权只能通过 connector 的 token 机制注入。

---

## 2. 目标与非目标

**目标**：产出一个可安装、可分享的 WorkBuddy 插件，让用户在对话里直接说"把这段 Python 保护成 S3 交付包"就能调用 ApeLock 能力。

**非目标**（本期不做）：
- 不改 `mcp_server.py` 的 13 个工具契约（避免破坏 HTTP 中心复用）。
- 不做 OpenAPI/图形后台；Web UI 是另一条独立路线（见 `PACKAGING_PLATFORM_WEBUI_*`）。
- 不做插件市场上架/商业授权，本期只做**本地插件市场注册 + 可分发包**。

---

## 3. 决策（已按推荐值定稿，v0.2）

### D1：分发型态（最关键）

| 方案 | 做法 | 优点 | 代价 |
|---|---|---|---|
| **A. 轻壳 + pip 依赖**（推荐起步） | `command: python`, `args: ["-m", "apelock.mcp_server"]`，README 要求 `pip install apelock` | 包体极小，升级 apelock 即升级能力 | 用户必须先装 apelock；`python` 解释器路径依赖环境 |
| **B. 自带源码** | 插件内置 apelock 包，`args: ["-m", "apelock.mcp_server"]`, `cwd: ${PLUGIN_ROOT}` | 开箱即用，版本锁定 | 内置 1734 文件（含 51 万行 vendor Nuitka），包体积大；AGPL vendor 需随包合规 |
| **C. 远程 MCP** | 中心加 `streamable-http` transport，connector 只配 `url`（HTTPS） | 零本机依赖，适合团队/客户 | 需公网 HTTPS 部署中心；本期中心是本机 Gitea/Docker，未上公网 |

**决议（v0.2）**：采用 **A**。P1 已按 A 落地；B 留作离线交付增强，C 单独立项。

### D2：授权方式

- **本地模式**：无需授权，不写 `auth`（ApeLock 私钥是本机文件，不是 connector token）。
- **中心代理模式**：需要 `token` 授权，字段 `APELOCK_CENTER_URL` + `APELOCK_CENTER_TOKEN`（对应现有 `X-ApeLock-Token`）。**不要默认套 Bearer**——现有代码是自定义头 `X-ApeLock-Token`，需按实测填写。

**决议（v0.2）**：本期只做本地模式（无授权，`plugin.json` 不写 `auth`），中心代理推到 P4 增强。

### D3：插件命名与展示

- 目录名（不可改）：`apelock-code-protection`
- 服务名（出现在工具前缀）：`apelock`
- 展示名：中文「ApeLock 猿锁代码保护」/ 英文「ApeLock Code Protection」
- 一句话简介：中文「Python/Java/C# 源码混淆、加密、许可证与一机一码交付」/ 英文「Obfuscate, encrypt, license and deliver Python/Java/C# code」

**决议（v0.2）**：沿用此组命名，插件已按此注册。

---

## 4. 目标包结构

```
apelock-code-protection/
├── .workbuddy-plugin/plugin.json       # 清单 + connectors[] 元数据
├── mcp.json                            # stdio 运行配置
├── skills/
│   └── apelock-protect/SKILL.md        # 教助手何时/如何用 13 个工具
├── ai.workbuddy/
│   └── assets/icon.svg                 # 图标（需生成或用户提供）
└── README.md                           # 安装前提、用法、授权说明
```

`mcp.json` 草案（对应 D1-A、D2 本地模式）：

```json
{
  "$schema": "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
  "mcpServers": {
    "apelock": {
      "type": "stdio",
      "command": "python",
      "args": ["-m", "apelock.mcp_server"],
      "env": { "APELOCK_KEYS_DIR": "${PLUGIN_DATA}/keys" }
    }
  }
}
```

要点：
- `command` 只写 `python`，参数放 `args`（规范硬性要求）。
- `APELOCK_KEYS_DIR` 指向 `${PLUGIN_DATA}`，密钥由用户放进持久化目录，**绝不进包**。
- `connectors[].id` 固定 `apelock-code-protection.apelock`，确定后不改（关联用户授权）。
- `plugin.json` 只写 `extensions["ai.workbuddy"]` 表内字段，不加顶层 `displayName`。

---

## 5. 工具面与体验设计

13 个工具全部暴露会淹没模型上下文，建议 SKILL.md 按场景分组引导：

| 场景 | 推荐工具链 | 典型说法 |
|---|---|---|
| 源码保护 | `protect_python` →（可选）`issue_license` | "把 main.py 保护成 S3 一机一码包" |
| 模型加密 | `pack_model` → `issue_license` | "把 model.npz 绑定设备 uid 加密" |
| 构建运维 | `list_builds` → `get_build` → `release_build` → `deliver_release` | "查最新构建，发版并生成下载链接" |
| 许可运营 | `issue_trial` / `validate_license` / `revoke_license` / `center_stats` | "给这台机器发 14 天内试用许可（提供 machine_fp，产品已入中心白名单）" |
| 环境自检 | `service_info` / `get_machine_fp` | "看看 ApeLock MCP 连的是本地还是中心" |

**体验风险（需在 P1 处理）**：
- `protect_python` 返回 base64 产物，内容大，直接进对话上下文会爆 token。SKILL.md 要引导"产物落盘 + 只汇报路径/sha256"，而非把 base64 贴回对话。
- `revoke_license`、`deliver_release` 是不可逆/外发操作，SKILL.md 要要求**执行前向用户确认**。

---

## 6. 缺口清单（代码侧需补）

| 编号 | 缺口 | 优先级 | 处理建议 |
|---|---|---|---|
| G-1 | 无 MCP 用户文档 | P1 | README 新增 MCP 章节 + `docs/MCP_SERVER.md`（工具表/环境变量/双模式/安全边界） |
| G-2 | 无 MCP 协议契约测试 | P1 | 新增 `tests/test_mcp_protocol.py`：initialize/tools/list/tools/call/error/双模式路由断言 |
| G-3 | `protocolVersion` 硬编码 2024-11-05 | P2 | 实测 WorkBuddy 握手兼容性；必要时协商返回客户端请求的版本 |
| G-4 | 工具无 `isError` 以外的结构化错误码 | P2 | 保持契约不变，SKILL.md 定义错误解读规则即可 |
| G-5 | stdio 无并发/超时保护 | P2 | 单请求同步执行；构建类工具本身有 timeout，连接层暂不加 |
| G-6 | 插件包体与 apelock 版本耦合（D1-A） | P2 | README 声明最低 apelock 版本 `>=1.11.91`（PyPI 已发布） |

---

## 7. 分阶段路线图

| 阶段 | 范围 | 产出 | 验收 | 状态 |
|---|---|---|---|---|
| **P0 决策定稿** | D1/D2/D3 拍板；确认本机 Python/pip 环境 | 本文档定稿 | 三项决策有结论 | **done** |
| **P1 插件骨架** | `init_plugin.py` 生成骨架；填 `plugin.json`/`mcp.json`/SKILL.md；生成图标 | 可校验的插件目录 | `validate_plugin.py` 通过（0 error） | **done** |
| **P2 文档与测试** | G-1/G-2 落地；SKILL.md 场景引导与危险操作确认；产物落盘约定 | README/MCP 文档 + 协议测试 | 协议测试 16 passed / 体量门禁通过；全量基线 33 项遗留失败与本次无关（见 §9） | **done** |
| **P3 注册与联调** | `register_plugin.py` 注册本地市场；在 WorkBuddy 里实连 13 工具 | 本地市场条目 + 联调报告 | `service_info` 返回正确；一次 `protect_python` 真实产物落盘 | **done** |
| **P4 增强** | D1-B 自带源码离线版；D2 中心代理 token 授权；G-3/G-5（G-4/G-6 已在 P1/P2 落地） | 三种形态源 + 生成脚本 + 协议加固 | 协议测试 22 passed；三形态 validate 0 error；离线包独立启动 PASS | **done** |

合计 **P0–P4 约 2.5–4 人日**（P4 实际约 1 人日）。

---

## 8. 开放问题

1. ~~D1 选 A 还是 B？~~ **已定 A（轻壳+pip 依赖）**；B 已在 P4 以「按需生成离线版」落地，不替代默认 A。
2. ~~中心代理模式是否进 P0？~~ **已在 P4 落地**（D2 形态，token 授权）。
3. ~~图标来源？~~ **已自动生成 SVG**（`ai.workbuddy/assets/icon.svg`，锁形，可替换）。
4. 是否要一并发布到插件市场（需开放平台流程）？——本期仅本地市场注册，上架另议。
5. ~~WorkBuddy 实机是否接受 `protocolVersion: 2024-11-05`？~~ **P4/G-3 已缓解**：initialize 现在在支持集合（2024-10-07/2024-11-05/2025-03-26/2025-06-18）内回显客户端请求版本，未知版本回退默认；实机启用仍待用户确认。

---

## 9. 诚实边界

- 本规划基于**现有 MCP Server 已可用**的前提；若握手实测发现 WorkBuddy 不接受 `protocolVersion: 2024-11-05`，需回退 G-3 修协议，属于 P1 阻塞项。
- 本地进程连接器依赖用户本机 Python，平台不托管运行时——这会影响"零门槛"体验，是 D1 决策的核心权衡。
- ApeLock 的真正的"保护能力"依赖 C 运行时（S2+ 需要 `apelockrt.pyd`，需 MSVC 本机编译）；connector 只是调用入口，**不消除 MSVC 与构建机前提**。
- 上一轮遗留的 `apelockrt.pyd` 陈旧问题（缺 `keyinfo`）仍在，与 connector 规划独立，需在构建机重编解决。

### 9.1 全量回归基线说明（2026-12-16 实测）

本次 connector 改动完成后跑全量 `pytest`，结果 **10 failed / 23 errors / 1729 passed / 167 skipped**。失败集中在远端 v1.11.76–v1.11.83 提交引入的测试，与本次 MCP connector 改动**无关**（本次只新增文档 + `tests/test_mcp_protocol.py` + `scripts/verify_mcp_connector.py`，未触碰这些模块）：

| 类别 | 数量 | 根因 | 归属 |
|---|---|---|---|
| `test_v11115/11119/11120/11167` 的 `rt_c` 用例 | 5 | 本机 `apelockrt.pyd` 陈旧（缺 `keyinfo`）→ C 运行时探测失败静默降级 | 构建产物，需重编 pyd |
| `test_v11178_webui_portal` 全套 | 23 error | 远端提交的是空壳测试，用了仓库不存在的 `client` / `sess_customer` pytest fixture（只有 `unittest`，无 flask client） | 远端测试缺陷 |
| `test_v11177` i18n catalog ×2、`test_v11179` sbom ×1 | 3 | 远端新提交的断言与当前产物不一致 | 远端测试缺陷 |
| `test_v1153/v1154` upload cleanup ×2 | 2 | 远端新增 `owner` 参数（upload_id 归属绑定）后旧测试 mock 签名没同步 | 远端测试缺陷 |

**本次改动相关测试全绿**：`tests/test_mcp_protocol.py` 22 passed（P3 时 16，P4 新增 6 项协商/健壮性/类型守卫用例）、`tests/test_module_size.py` 通过、`scripts/verify_mcp_connector.py` 端到端 RESULT=PASS。不在上述失败列表。

---

## 10. P4 落地详情（v0.3）

### 10.1 代码加固（`apelock/mcp_server.py`）

- **G-3 版本协商**：新增 `SUPPORTED_PROTOCOL_VERSIONS`（2024-10-07 / 2024-11-05 / 2025-03-26 / 2025-06-18）。`initialize` 时客户端在集合内声明的版本原样回显，未知/缺失回退 `DEFAULT_PROTOCOL_VERSION`。解决"硬编码 2024-11-05 可能被实机拒绝"的开放问题——实测请求 `2025-06-18` 正确回显。
- **G-5 stdio 健壮性**：单行上限 `MAX_LINE_CHARS=1MiB`（超限丢弃整行并回 Invalid Request，剩余片段排空避免误解析）；`_handle_request` 入口校验顶层结构与 `jsonrpc=="2.0"`；主循环对单请求加异常兜底（`-32603`），坏请求不中断会话。保持单请求同步语义与 13 工具契约不变。
- **G-4 / G-6**：错误解读规则已在 P2 的 SKILL.md 定义；最低版本 `>=1.11.91` 已在 README/SKILL.md 声明——本次复核仍有效，无新增改动。

### 10.2 三种形态源（`deploy/workbuddy-connector/`）

| 形态 | 目录 | 授权 | 关键差异 |
|---|---|---|---|
| D1-A 轻壳 | `apelock-code-protection/` | 免授权 | `python -m apelock.mcp_server`，pip 依赖 |
| D2 中心代理 | `apelock-code-protection-center/` | token | 新增 `ai.workbuddy/token-schema.json`；`mcp.json` env 空占位 `APELOCK_CENTER_URL` / `APELOCK_CENTER_TOKEN`；`connectors[].auth.type=token` |
| D1-B 离线版 | 生成脚本产出 | 随基础形态 | 内置 `vendor/apelock`，`cwd=${PLUGIN_ROOT}/vendor`，无需 pip install |

D2 令牌注入遵循 WorkBuddy 官方机制：`token-schema.json` 的 `fields[].key` 同时是环境变量名，用户填写值覆盖 `mcp.json` 同名空占位；令牌 `type=password` 加密存储不回显。`X-ApeLock-Token` 是自定义头（非 Bearer），由 `mcp_server.py` 读取 env 后自行设置。

### 10.3 D1-B 生成脚本（`scripts/build_offline_connector.py`）

- `--out <dir>` 指定输出目录（默认系统临时目录，产物不入库）；`.gitignore` 增加防御性忽略防误提交。
- `--slim`（默认）：排除 vendored Nuitka，约 2.6MB，S1-S3 可用。
- `--full`：含 vendored Nuitka 4.4.1（约 40MB），S4/BCC 可用；AGPL-3.0 随包附 `vendor/nuitka-LICENSE.txt` 与 `THIRD_PARTY_NOTICES.md`。
- `--center`：离线 + 中心代理组合（D1-B + D2）。
- 脚本自动令 `plugin.json.name` 等于目录名（满足校验硬性要求）。

### 10.4 P4 验收证据

| 项 | 命令 / 结果 |
|---|---|
| 协议与健壮性 | `python -m pytest tests/test_mcp_protocol.py -q` → **22 passed**（含 tools/call params/arguments 类型守卫） |
| 端到端联调 | `python scripts/verify_mcp_connector.py` → **RESULT=PASS**，握手/13 工具/S1 保护/sha256 全匹配 |
| 两形态合规 | `validate_plugin.py apelock-code-protection` 与 `...-center` → 均 **0 error**（本地进程审核提示为预期内） |
| 离线包合规 | 生成的 `-offline` / `-center-offline` 两包 validate → **0 error** |
| 离线独立启动 | 从 `vendor/` 目录 `python -m apelock.mcp_server` → 从 `vendor/apelock/__init__.py` 导入，握手正常，版本协商回显 `2025-06-18` |

### 10.5 P4 诚实边界

- 注册到市场仍 ≠ 安装启用；三形态需在 WorkBuddy 插件面板安装/配置后才生效，实机启用待用户确认。
- D1-B 离线版**仍需本机 python 在 PATH**（平台不托管运行时）；仅免除 pip 安装 apelock。
- `--full` 形态含 AGPL-3.0 的 vendored Nuitka，对外分发须履行 AGPL 义务（随包附源码获取方式与许可证）——脚本已附许可证文件，但合规责任在使用者。
- 中心代理令牌由中心管理员签发；包内只有空占位，不含任何真实令牌/私钥。

### 10.6 P4 后续完善轮次（同 v1.11.84）

P4 落地后做了一轮配置/代码自查，发现并修复以下薄弱点（均已回归）：

| 项 | 问题 | 修复 |
|---|---|---|
| tools/call params 类型 | `"params": null` / 字符串会触发 `AttributeError`，仅靠 stdio 外层兜底返回 -32603 | 入口加 isinstance 守卫，返回规范 -32602（Invalid Params / Invalid Arguments），并补 2 项协议测试 |
| 生成脚本版本兼容 | `shutil.copytree(dirs_exist_ok=...)` 需 Python 3.8+，与 `requires-python>=3.6` 不符 | 移除该参数（目标已预先清空），`ast.parse(feature_version=(3,6))` 验证通过 |
| 配置一致性 | 需人工保证 name=目录名、token-schema 字段与 env 占位一一对应、cwd 合法 | 一轮自查脚本核验三形态 0 问题；README 固化约束 |

修复后：协议测试 22 passed、模块体量 ratchet 同步至 970 行 / 总量 55178、`ast.parse(3.6)` 通过、离线包重新生成并 validate 0 error。版本仍为 v1.11.84（同版本内完善，不单独升号）。

### 10.7 收尾三项（v1.11.89 基线）

针对"MCP Server / Skill 还差什么"梳理出的前三项，逐项闭环：

| 项 | 核实结果 | 处理 |
|---|---|---|
| ① Skill 产物字段名错 | `protect_python` 实返 `artifacts_base64`/`artifact_sha256`，Skill 却教 `files`/`content_b64`；`pack_model` 更是单文件 `model_base64`，且参数名写成不存在的 `model_name`（实为 `model_path`/`device_uid`） | 仓库 local/center 两份 + 已安装市场包一份全部改正，明确区分两种返回结构；新增 `tests/test_connector_skill_consistency.py`（5 项门禁：过期字段名、字段契约、工具名注册、已安装包一致性），防文档与实现再漂移 |
| ② 中心形态未注册 | 市场清单只注册轻壳版，center/离线版装不到 | 仓库新建 `deploy/workbuddy-connector/marketplace.json` 作单一真源（local+center），同步到市场；离线版生成脚本在 `--out` 指向市场根时自动注册，生成即可发现 |
| ③ 真机启用未验证 | 从市场包目录按 mcp.json 启动，**确认失败**：本机 anaconda python 未装 apelock（`ModuleNotFoundError`）；light/center 的 mcp.json 还缺 cwd | `pip install -e . --no-deps` 补齐前置；三形态 mcp.json 显式 `cwd`（light/center=`${PLUGIN_ROOT}`，offline=`${PLUGIN_ROOT}/vendor`）；新增 `scripts/verify_connector_config.py` 按真实 command/args/cwd/env 拉起并握手；`deploy/workbuddy-connector/README.md` 补"真机启用验证清单" |

**验证**：一致性/协议/体量 **29 passed**；端到端联调 RESULT=PASS；配置层验证 **3/3 PASS**（light/center/offline 均握手成功、13 工具、版本回显 2024-11-05）；两形态 + 离线包 validate 均 0 error。

**仍待用户实机确认**：WorkBuddy 插件面板的安装/启用点击、中心授权表单的令牌注入与 `center_mode` 回显——脚本已把配置层不确定性收敛到 0，但 UI 层动作无法替代。`verify_connector_config.py` 可作为换机/换环境后的可重复自检。
