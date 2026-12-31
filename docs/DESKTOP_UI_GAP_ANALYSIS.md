# 打包中心 UI 原型 vs 桌面工作区现状 · 差距对比分析

> 对比对象：
> - **原型**：`docs/V1 打包中心界面设计原型.html`（V1 静态高保真原型，11 页 + 7 步向导浮层 + 底部任务栏，数据为占位演示）
> - **现状**：`apelock/desktop/ui/`（index.html 54 行 / app.css 154 行 / app.js 1199 行）+ `apelock/desktop/bridge.py` + Service Host 方法面
> - 日期：2026-12-20 ｜ 分支：`refactor/cli-v2`（V2.0 GA 后）

---

## 0. 总体结论

**原型的信息架构与现状高度同构（九大中心一一对应），可平滑演进；但原型隐含了 4 个后端尚不存在的能力假设，直接照搬会做出"漂亮但不通"的界面。**

| 维度 | 判断 | 说明 |
|---|---|---|
| 信息架构 | ✅ 基本一致 | 原型 9 中心 + Profile ≈ 现状 13 个高级视图 + 向导，仅分组/命名差异 |
| 交互深度 | ⚠️ 中差距 | 原型是"状态驱动型工作台"（列表/卡片/流水线/实时流），现状是"表单驱动型工具"（RPC 表单 + JSON 结果） |
| 视觉 | ⚠️ 明显差距 | 原型有完整设计系统（深色侧栏/徽章/进度条/时间线/矩阵/KPI 卡）；现状是朴素白底表单页 |
| 后端支撑 | ❌ 4 处硬缺口 | ①十阶段流水线 ②多项目注册表与切换 ③逐模块/逐资源策略 ④密钥引用/许可证策略实体 |
| 数据实时性 | ⚠️ 中差距 | Host 已有 `event.subscribe` 且桌面白名单已放行，但前端完全没用，全靠手动刷新 |

---

## 1. 信息架构对比

| 原型（11 页） | 现状（14 视图） | 对应关系 |
|---|---|---|
| 概览看板 home | overview 总览 | ✅ 同构 |
| 项目中心 project | project 项目中心 | ✅ 同构 |
| 检测中心 detect | preflight 检测中心 + diagnostics 诊断与审计 | ⚠️ 原型把「项目检测」与「环境诊断」合并在一页分栏呈现 |
| 保护中心 protect | protect 保护中心 | ✅ 同构 |
| 构建中心 build | build 构建中心 | ✅ 同构 |
| 资源中心 asset | assets 资源中心 | ✅ 同构 |
| Runtime 中心 runtime | runtime Runtime 中心 | ✅ 同构 |
| 授权中心 license | license 授权中心 | ✅ 同构 |
| 交付中心 deliver | deliver 交付中心 | ✅ 同构 |
| 任务与诊断 task | tasks 任务中心 + diagnostics 诊断与审计 | ⚠️ 原型合并；现状拆分（诊断含 doctor + audit + capability） |
| Profile 管理 profile | profiles Profile 中心 | ✅ 同构 |
| —（无） | raw 通用调用、wizard 打包向导（独立模式） | ⚠️ 原型向导是**浮层**（与高级模式共享 Profile），raw 为调试工具不必上原型 |

**框架层差距**（原型有、现状无）：

1. **顶栏项目切换器**：原型可在多项目间切换并联动 Profile；现状桌面进程 `workspace` 在 `desktop start` 时固定，页面不可切换。
2. **底部全局任务栏**：运行中任务进度 + 可展开实时日志（TaskEvent 流）；现状底部是**本地 RPC 响应日志**（非业务事件流）。
3. **导航徽章**：检测中心风险数 3、任务中心进行中 2（需聚合查询）。
4. **侧栏服务健康脚注** + **顶栏 Host 连接状态/头像**：现状有 host-badge 但信息密度低。
5. **模式切换方向相反**：原型默认高级模式、向导是浮层；现状默认向导模式、高级是平铺列表。

---

## 2. 逐页差距明细

图例：🟢 现有 Host 方法可直接支撑 ｜ 🟡 需前端聚合/小改 ｜ 🔴 需新建后端能力

### 2.1 概览看板
- 原型：KPI 四卡（已导入项目 / 待处理风险 / 进行中任务 / 近 24h 成功构建交付）、**十阶段管道可视化**（W-105 RUNNING 52%）、快捷入口四卡。
- 现状：Host/角色/能力清单/工作流数四 stat + 最近工作流/待审批/审计/能力四表。
- 差距：
  - 🔴 KPI「近 24h 成功数」「待处理风险数」需统计查询（可由 `workflow.list` + `preflight` 前端聚合，但无专用 API，量大时低效）。
  - ✅ 十阶段管道图——`DEFAULT_STAGES` 已切十阶段真实 handler，前端按十阶段渲染（skipped/pending 独立样式），见 §4.1。
  - 🟢 快捷入口、最近工作流、待审批：现数据齐备，改布局即可。

### 2.2 项目中心
- 原型：**项目卡片列表**（多项目、最近构建 B-2101/最近交付 D-087/风险徽章）、详情三 Tab（基本信息 / **apelock.toml 只读展示** / **配置版本历史 v1→v4**）、新建/导入/扫描/一键推荐配置。
- 现状：5 个 RPC 表单（inspect / config / scan / init / migrate），无项目列表、无历史。
- 差距：
  - 🔴 **项目注册表与多项目列表**——Host 无 `project.list`；桌面单 workspace（§4.2）。
  - 🔴 配置版本历史（操作人/时间/变更摘要）——无实体，需 store 层新增。
  - 🟢 apelock.toml 只读视图：`project.config`（含 explain）直接支撑。
  - 🟡 最近构建/交付徽章：可用 `workflow.list` 按 project 过滤聚合。

### 2.3 检测中心
- 原型：项目检测（依赖/入口/模块/兼容性四项）与环境诊断（Doctor）分栏；**依赖扫描报告树**（逐依赖徽章：纯 Python ✓ / C 扩展 ⚠ / 平台不兼容 ✗）；**修复建议 + 一键修复**；**Python 版本 × 平台兼容性矩阵**。
- 现状：preflight.check（ValidationIssue 表）、project.scan、doctor.report 三个表单。
- 差距：
  - 🟡 依赖级明细：`project.scan` 返回 ScanReport，需核对是否含逐依赖兼容性判定；前端需树形渲染。
  - 🟢 **兼容性矩阵 API**（P2-7 已落地）：`doctor.compatibility_matrix`（源自 `support_matrix.matrix()`，四层 × Python 3.6–3.15），诊断/Runtime 视图已渲染矩阵。
  - 🔴 一键修复方案生成——无对应 Service 能力（scan 有建议文本，无执行通道）。
  - 🟢 环境/诊断分栏：doctor.report/env 直接支撑。

### 2.4 保护中心
- 原型：**L0–L4 全局档位条**（含推荐标记）、**逐模块清单**（勾选 + 每模块 L 等级 pill）、**逐模块策略表单**（引擎/编译模式/覆盖等级/标识符混淆/字符串加密/反调试）、**保护计划预览卡**（12 模块 / 3 引擎 / 预计 +4min / validate_plan ✓）。
- 现状：protect.plan / execute / capabilities 三个表单。
- 差距：
  - 🔴 **逐模块保护策略**——Host `protect.plan` 只有 input/level/engine/target 粒度；`apelock.toml [protection]` 也无逐模块段（最接近的是 `--bcc-functions` 函数名单）。需协议 + 引擎双侧扩展。
  - 🔴 预计构建时长估算——无。
  - ⚠️ **等级语义冲突**：原型 L0–L4（L0=不保护），现状引擎 L1–L5（§4.3），照搬会造成两套口径。
  - 🟢 计划预览卡：`protect.plan` 结果 + `validate` 可支撑。

### 2.5 构建中心
- 原型：构建配置（平台 / **Release|Debug 模式** / Profile / 输出目录）、Preflight ✓ 8/8 门禁徽章、**构建队列**（实时进度 %、失败重试 retry_stage、查看日志）、**构建详情**（实时日志流、产物 sha256、smoke 状态）。
- 现状：build.plan / execute / verify_artifacts 表单；队列类视图在任务中心（无进度百分比、无实时日志）。
- 差距：
  - 🔴 **进度百分比与实时日志**——Host 事件只有 `task.started/failed/succeeded`、`workflow.status_changed` 等，**无 stage_progress 百分比事件**（§4.4）。
  - 🟡 构建队列：`workflow.list` 可拼，但需区分「单次构建」与「完整工作流」（原型 Build 与 Workflow 分离的口径现状已具备：`build.execute` 独立于 workflow）。
  - 🔴 Release/Debug 构建模式——现有配置无此概念。
  - 🟢 Preflight 门禁徽章、产物 sha256：`preflight.check` / `artifact.list` 支撑。

### 2.6 资源中心
- 原型：**AssetManifest 树表**（逐资源类型标签 模型/数据/配置、**逐资源保护策略**：MCU 模型保护 / AES-256 / 字段级脱敏 / 不加密、绑定版本、完整性）、**asset_bind 绑定关系链**（资源 → 应用版本 → 交付）、asset_scan。
- 现状：asset.capabilities / pack / list / verify / manifest 表单。
- 差距：
  - 🔴 **逐资源策略管理**——现状是整包策略（pack 一次定型），无逐文件策略下发；APE-ASSET 协议按容器级设计。
  - 🟡 绑定关系链：manifest 有 asset_set_id / version，可渲染简化版；「资源 ↔ 交付」关联需 artifact/deliver 数据拼接。
  - 🔴 asset_scan 独立扫描 API——现状仅 project.scan 兼任。

### 2.7 Runtime 中心
- 原型：三类 Runtime 卡（Desktop / Python / MCU + **工具链缺失徽章与安装引导**）、**ABI 兼容矩阵**（get_compatibility）、构建验证时间线。
- 现状：runtime.detect / validate / build 表单。
- 差距：
  - 🟢 ABI 兼容矩阵 API（P2-7 已落地）：`doctor.compatibility_matrix` 提供四层 × 版本矩阵，Runtime 视图已渲染。
  - 🟡 工具链缺失徽章：`doctor.report`（include_tools）可支撑数据。
  - 🟢 构建/验证记录时间线：workflow/artifact 事件可拼。

### 2.8 授权中心
- 原型：**密钥引用卡**（KR-001 → `vault://prod/sign-rsa2048`、最后轮换/过期徽章）、**许可证策略列表**（LP-标准商业版：设备数 / 期限 / 功能权限 / 状态 / 吊销入口）、R3/R4 **风险确认弹窗**。
- 现状：license.inspect / verify / issue / revoke / keygen + approval.* 表单；Profile 内只存 `key_reference` 字符串（Host 校验禁止明文）。
- 差距：
  - 🔴 **密钥引用生命周期实体**——现状 key_reference 只是不透明字符串，无 vault 协议、无轮换/过期元数据、无可用性校验 API。
  - 🔴 **许可证策略（LP）实体**——现状签发是逐张 issue（product/machine_fp/expiry/features），无策略模板（设备数上限/期限模板/功能位组合）。
  - 🟡 R3/R4 确认弹窗：现状 approval 流程完整（request → decide → `_meta.confirm`），但交互埋在表单「高级选项」里；原型是显式弹窗，纯前端改造。

### 2.9 交付中心
- 原型：交付配置（**容器类型选择**：ApeBox 容器 / 裸目录+校验清单、签名密钥引用下拉、**幂等键**输入）、路径/密钥可用性预检徽章、交付审计时间线、**发布记录表**（已发布 / 已归档）。
- 现状：deliver.plan / create / verify / audit 表单。
- 差距：
  - 🟢 幂等键、交付审计：`_meta.idempotency_key` 与 `deliver.audit` 已支撑。
  - 🟡 容器类型：Profile 模板有 `delivery.format = "abx"`，需确认 deliver.create 是否暴露裸目录选项。
  - 🔴 **发布记录 / 归档状态机**——无实体（artifact 有 status 但无「发布/归档」语义）。
  - 🟡 密钥引用可用性校验：依赖 §2.8 的 KR 实体。

### 2.10 任务与诊断
- 原型：任务卡列表（**入口标签：GUI / MCP / VS Code / PyCharm**）、**十阶段 stage-flow 可视化**、**WAITING_APPROVAL 内联批准/拒绝卡**、失败诊断卡（错误码 E-1203 + trace_id + 恢复点 + retry_stage）、状态筛选 chips、「Host 重启后从恢复点继续」徽章。
- 现状：任务中心已有 workflow.list / get / events + run / cancel / retry / resume + 报告导出；诊断独立成页。
- 差距：
  - 🟡 入口标签：Host 记录 principal（principal_type=desktop/mcp/cli…），IDE 插件走同一 Host，可渲染；需确认 workflow 数据是否回传入口。
  - 🟡 内联审批卡：approval.list/request/decide 数据齐备，纯前端交互重组。
  - 🟢 失败定位 / retry / 恢复：workflow.events + `workflow.recovery_required` 事件 + retry/resume 已支撑（现状是亮点，原型要求全部满足）。
  - ⚠️ 阶段流水图受 3 阶段限制（§4.1）。

### 2.11 Profile 管理
- 原型：表格含**预设档五分类**（Development / Standard / Advanced / Production / Custom）、**版本列 v1–v4**、**被引用项目数**、校验状态；「被历史构建引用的版本不可变，修改生成新版本并保留迁移链」。
- 现状：profile.templates（**实际 3 个模板**：desktop-default / desktop-license / k230-mcu）/ list / get / create / **update（原地覆盖，无版本化）** / delete / export / import。
- 差距：
  - 🔴 **Profile 版本链与不可变性**——`ProfileService.update` 直接覆盖 `existing["data"]`，无版本号递增、无迁移链、无「被引用版本锁定」。原型此条是硬需求（审计与可复现构建），需 store 层改造。
  - 🔴 被引用计数（哪些项目/工作流引用了此 Profile）——无 API。
  - 🟡 预设档分类：模板仅 3 个且无五档分类法，需对齐命名或扩充模板。

---

## 3. 前端工程形态差距

| 项 | 原型 | 现状 | 改造量 |
|---|---|---|---|
| 渲染方式 | 静态多 section + 内联 onclick，演示数据硬编码 | JS 动态渲染，全部数据来自 Host RPC | 原型数据全部需改为 RPC 驱动 |
| 样式 | 完整设计令牌（CSS 变量/徽章/进度/时间线/矩阵） | 154 行朴素样式 | app.css 需整体升级（可平移原型 token） |
| 交互反馈 | toast / 确认弹窗 / 抽屉 | 行内错误块 + JSON pre | 需补 toast 与确认弹窗组件 |
| 实时性 | TaskEvent 流推送 | 手动刷新 + 向导内 1s 轮询 | 接 `event.subscribe`（白名单已放行） |
| 路由 | data-page class 切换 | state.view + renderView | 现状结构更好，保留 |
| 体积 | 单文件 1181 行（演示） | index/app.css/app.js 分离 | 保留分离；app.js 将显著增长，注意模块体量棘轮是否纳入 ui/ |

---

## 4. 后端硬缺口（照搬原型前必须决策/新建）

### 4.1 十阶段工作流（P2-1 已落地，旧三阶段兼容）
原型假设 `PROJECT_SCAN → PREFLIGHT → PROTECTION_PLAN → ASSET_PROCESS → RUNTIME_BUILD → CODE_BUILD → LICENSE_CONFIG → DELIVERY_PACK → DELIVERY_VERIFY → DELIVERY_AUDIT` 十阶段。P2-1 已把 `DEFAULT_STAGES` 切到同名十阶段真实 handler（`pipeline_stages.py` 复用既有 Service；未配置资源/运行时构建/授权/交付的阶段做真实检查后以 skipped 登记 `data/issues/result`，不伪造签发或交付产物）。
旧 `("preflight", "protect", "artifact")` 仍注册：显式传入旧列表可执行，旧 SQLite 工作流可继续 retry/resume/recover；前端 `PIPELINE_STAGES` 按十阶段渲染并兼容展示旧三阶段记录。

### 4.1.1 远程构建节点（第 3 项已落地，仅 loopback）
`build_protocol.py` / `build_agent.py` / `build_nodes.py` 提供真实可本地端到端测试的 loopback HTTP Build Agent 与 Host `buildnode.*` 10 个方法（注册/更新/删除/列表/查询/心跳/测试连接/能力上报/任务下发/下发记录）：
- 令牌只存引用 `env:/file:/kms:`，拒绝明文/PEM/裸 hex；`kms:` 当前无内置解密，调用 fail-closed；
- 节点平台标签与目标平台经 `env_matches` 双向匹配；目标平台依次取显式 `target_platform` → `options.target_platform` → `profile_id` → 工作区 `apelock.toml`，缺失报 `BUILD_NODE_TARGET_REQUIRED`；
- 任务经 `POST /v1/tasks` 下发，Agent 以 TaskEvent（started/progress/log/succeeded/failed）回调临时 loopback 回调服务，Host 校验身份/序号并脱敏发布；产物重算 SHA-256/大小后登记 `ArtifactRegistry`，非法产物不登记；
- 权限沿用 Host：读 R0（`project.read`）、注册/更新 R1（`project.write`）、删除 R2、下发 R2（`build.execute`），审计/事件/库内不出现令牌明文；
- 边界：仅 loopback HTTP，无非 loopback TCP/TLS 远程传输；Agent 默认无执行器时显式 `NO_EXECUTOR` 失败，仅 `allow_subprocess=True` 才执行受限子进程；桌面节点中心已提供节点视图与表单（`update`/`capabilities`/`heartbeat` 已于第 1–5 项补齐）。工作流远程 `CODE_BUILD` 产物未接 `deliver.create`：配置 `delivery` 时 `DELIVERY_PACK` 显式失败 `DELIVERY_REMOTE_ARTIFACT_UNSUPPORTED`；`LICENSE_CONFIG` 仅校验授权配置、不签发许可证（`issued=false` + `LICENSE_NOT_ISSUED`）；未经 Host 回调重算校验的远程回执产物不标 `verified`。

### 4.2 多项目注册表与切换
现状桌面进程单 workspace、无 `project.list`。原型的项目卡片/切换器/跨项目 KPI 都依赖它。需新增项目注册（Host store）+ `project.list/register` 方法 + 桌面 workspace 语义改为「当前选中项目」。**这是最大的一项后端工程。**

### 4.3 保护等级口径冲突
原型 L0–L4（L0=不保护、L4=最高）；现状引擎与 CLI 均为 L1–L5，统一口径为 **L1 读取保护 / L2 源码级 / L3 进程加固 / L4 授权发版 / L5 高安全**（与 `lock --level` 预设、`docs/USAGE.md` 一致）。**已按现有 L1–L5 改齐桌面 UI、WebUI i18n 与能力清单文案**，不引入原型 L0–L4（不提供“不保护”档），也不反向改引擎。

### 4.4 进度百分比事件
原型到处是进度 %（stage_progress · runtime_build · 52%）。Host 事件无百分比。需 WorkflowEngine 各 stage 上报 progress（引擎执行进度难以精确，可先做阶段级 done/now/pending + 粗粒度百分比）。

### 4.5 新实体清单
| 实体 | 用途（原型） | 现状 |
|---|---|---|
| 项目注册表 + 配置版本历史 | 项目卡片 / 版本历史 Tab | 无 |
| 逐模块保护策略 | 保护中心模块清单 | 无（仅 bcc-functions 函数名单） |
| 兼容性/ABI 矩阵 | 检测中心 / Runtime 中心 | 已落地：`support_matrix.matrix()` + Host `doctor.compatibility_matrix`（doctor.run/R0） |
| 密钥引用 KR 生命周期 | 授权中心 KR 卡、交付签名引用 | 仅字符串引用 + 禁明文校验 |
| 许可证策略 LP | 授权中心策略列表 | 无（逐张签发） |
| 发布记录（发布/归档） | 交付中心发布表 | 无 |
| Profile 版本链 + 被引用计数 | Profile 管理表格 | update 原地覆盖、无引用统计 |
| 逐资源保护策略 | 资源中心逐文件策略 | 无（整包策略） |
| stage_progress 百分比事件 | 全局任务栏 / 管道图 | 无 |

### 4.6 已就绪、可直接被原型视图消费的能力
`event.subscribe`（桌面白名单已放行但前端未用）、approval 全流程、workflow retry/resume/恢复点、artifact sha256 校验、deliver.audit、幂等键、preflight ValidationIssue、protect.plan、doctor.report、capability.list（引擎可用性）、profile.templates/CRUD/导入导出、key_reference 禁明文校验。

---

## 5. 建议落地路径

**P0 · 纯前端换装（不动后端，UI 达到原型观感）**
1. 平移原型设计令牌与组件（侧栏/徽章/进度/时间线/卡片），保留现有 RPC 驱动架构。
2. 顶部连接状态、侧栏服务健康、toast、R3/R4 确认弹窗（对接现有 approval 流程）。
3. 任务中心加 stage-flow（按十阶段渲染，兼容旧三阶段记录）+ 内联审批卡 + 入口标签；接 `event.subscribe` 替换手动刷新。
4. 概览 KPI 用 workflow.list/preflight 前端聚合。
5. 等级文案对齐 L1–L5（§4.3）。

**P1 · 小型后端增量（Host 增方法，不改协议）**
6. `project.list`（按已 inspect 过的项目聚合）+ 项目卡片页。
7. `event.list`/`workflow.list` 聚合 KPI API（可选）。
8. 构建队列聚合视图；Runtime 工具链徽章（doctor.report 数据源）。

**P2 · 结构性后端工程（需立项，对应 §4.5）**
9. ~~十阶段流水线扩展（pipeline.py 注册新 stage）~~ ✅ P2-1 已落地（`pipeline_stages.py` + 前端十阶段渲染）；~~远程构建节点（loopback HTTP Build Agent + `buildnode.*`）~~ ✅ 第 3 项已落地（`build_protocol.py`/`build_agent.py`/`build_nodes.py`，仅 loopback、令牌只存 `env:/file:/kms:` 引用）。
10. 多项目注册表 + 桌面项目切换。
11. Profile 版本链与不可变性。
12. 逐模块/逐资源策略协议（牵动 apelock.toml schema 与引擎）。
13. KR/LP 实体与 vault 协议（涉密钥管理，需安全评审）。
14. 进度百分比事件、发布记录状态机（兼容性/ABI 矩阵已随 P2-7 落地，移出待办）。

---

## 6. 结论

- **可以做**：P0 一轮即可让桌面工作区在外观与交互上达到原型水准，且全部数据真实、经 Host 权限/审批/审计，不破坏 D-A1/D-A7 安全边界。
- **已补后端（P2-1 / 第 3 项）**：十阶段工作流与真实 loopback HTTP 构建节点（`buildnode.*`，令牌仅 `env:/file:/kms:` 引用、平台双向匹配、TaskEvent/产物回传）已落地。
- **不能照搬**：多项目切换、逐模块/逐资源策略、KR/LP 实体、Profile 版本链在现状后端**均不存在**；需按 §5 P2 立项，或先在 UI 中隐藏/降级呈现（如单项目模式）；远程构建节点仅 loopback，不承诺非 loopback 远程传输/内置 KMS 解密。
- **必须先对齐**：L0–L4 vs L1–L5 档位口径；向导步骤数（原型 7 步含授权配置，现状 5 步无授权步）——建议授权作为第 6 步并入向导（`license.issue` R3 审批流已就绪）。
