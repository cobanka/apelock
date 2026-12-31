# 桌面工作区缺口整改任务清单

> 来源：`docs/DESKTOP_UI_GAP_ANALYSIS.md`（V1 原型 vs `apelock/desktop/ui/` 现状差距分析）
> 目标：把缺口分析里的 P0/P1/P2 建议拆成可勾选、可验收、可分配的任务。
> 日期：2026-12-20 ｜ 分支：`refactor/cli-v2`
> 状态图例：⬜ 待办 ｜ 🔄 进行中 ｜ ✅ 完成 ｜ ⏸ 暂缓（需立项/安全评审）

## 0. 分层原则（来自差距分析 §5）

| 层 | 定义 | 本轮处理 |
|---|---|---|
| **P0** | 纯前端换装，不动后端，数据全部经 Host RPC（真实、鉴权、审计） | ✅ 本轮完成 |
| **P1** | 小型后端增量 / 前端聚合，不改协议 | ✅ 本轮完成（前端聚合部分） |
| **P2** | 结构性后端工程，牵动 schema / 引擎 / 密钥管理，需立项与安全评审 | ⏸ 暂缓，列清单待立项 |

**硬边界**：所有改造保留「页面只是 Service Host 客户端」架构——业务调用一律走 `/api/rpc`，权限 / R3-R4 审批 / 审计脱敏 / 事件由 Host 执行；页面不内嵌引擎、不写浏览器持久化存储（localStorage/sessionStorage/cookie）。零外链（无 CDN / 远程字体 / 远程脚本）。

---

## 1. P0 · 前端换装（本轮完成）

### P0-1 设计令牌与组件库 ✅
- [x] 平移原型设计令牌到 `app.css`（保留现有 RPC 驱动架构，扩展深色主题变量）
- [x] KPI 卡、徽章、进度条、时间线、矩阵、`stage-flow` 管道组件样式
- [x] 保留 `--bg` 等既有变量与 `test_ui_files_present_and_self_contained` 全部断言

### P0-2 框架层改造 ✅
- [x] 顶栏：连接状态点 + Host 版本 + 角色/主体/工作区 chips（增强 `renderHeader`）
- [x] 侧栏：服务健康脚注（Host 在线/服务数）、导航徽章（检测风险数 / 运行任务数）
- [x] toast 提示组件（替换纯行内错误块，保留行内错误）
- [x] R3/R4 风险确认弹窗（对接现有 approval 流程，不绕过 Host 审批）

### P0-3 概览看板 KPI 聚合 ✅
- [x] 四张 KPI 卡：已导入项目 / 待处理风险 / 进行中任务 / 近 24h 成功构建交付
- [x] 数据源：`workflow.list` + `approval.list` + `preflight` 前端聚合（无专用 API，量大时降级）
- [x] 十阶段管道可视化：按 Host 默认十阶段（PROJECT_SCAN→…→DELIVERY_AUDIT）渲染；旧 SQLite 三阶段记录按 wf.data.stages 兼容展示

### P0-4 任务中心 stage-flow 与审批 ✅
- [x] `stage-flow`：按十阶段真实 handler 渲染（阶段级 done/now/skip/fail/pending），旧三阶段列表仍兼容
- [x] 入口标签：principal_type 渲染（desktop/mcp/cli/ide）
- [x] 内联审批卡：WAITING_APPROVAL 状态下提供批准/拒绝入口（对接 approval.decide）
- [x] 失败诊断卡：错误码 + trace_id + retry/resume 入口（现状已具备，纳入统一组件）

### P0-5 实时事件流 ✅
- [x] 接 `event.subscribe`（桌面白名单已放行），增量事件拉取替换手动刷新
- [x] 底部全局任务栏：运行中任务进度 + 可展开实时日志区
- [x] 事件驱动刷新：任务状态变化时自动更新列表/详情，失败时降级为手动刷新

### P0-6 等级口径对齐 ✅
- [x] 保护等级文案统一为 L1–L5（现状引擎/CLI 口径：L1 读取保护 / L2 源码级 / L3 进程加固 / L4 授权发版 / L5 高安全），不引入原型 L0–L4
- [x] 向导第 6 步并入授权配置（原型 7 步 vs 现状 5 步的对齐，采用不破坏现有流程的渐进方式）

---

## 2. P1 · 小型增量（本轮完成前端聚合部分）

### P1-1 项目列表聚合视图 ✅
- [x] 项目卡片页：`project.list` 未实现，改用「已 inspect / 已用于 workflow 的项目」前端聚合
- [x] 项目详情三 Tab：基本信息 / apelock.toml 只读（`project.config`/`explain`）/ 配置说明

### P1-2 KPI 聚合 API ⏸
- [ ] 复用 P0-3 前端聚合，暂不新增后端专用 API（量大时再立项；见差距分析 §5 P1-7「可选」）

### P1-3 构建队列与工具链徽章 ✅
- [x] 构建队列聚合视图：`workflow.list` 按 build 阶段过滤 + 进度（阶段级）
- [x] Runtime 工具链缺失徽章：`doctor.report`(include_tools) 数据源渲染

---

## 3. P2 · 结构性工程（⏸ 暂缓，需立项 / 安全评审）

> 这些项在差距分析 §4.5 明确标注为新实体，牵动 `apelock.toml` schema、引擎、密钥管理。
> 照搬原型会造成「漂亮但不通」的界面，且部分涉及安全边界（密钥 vault 协议），必须单独立项。

| 编号 | 任务 | 依赖 / 风险 | 建议 |
|---|---|---|---|
| P2-1 | 十阶段流水线扩展（pipeline.py 注册新 stage） | ✅ 已落地：pipeline_stages.py 十阶段复用既有 Service，旧三阶段兼容 | 未配置阶段真实检查后 skipped 登记 data/issues/result，不伪造产物 |
| P2-1b | 远程构建节点（真实 loopback HTTP Build Agent） | ✅ 已落地（第 3 项）：`build_protocol.py`/`build_agent.py`/`build_nodes.py` + `buildnode.*` 10 个 Host 方法 | 注册/心跳/测试连接/能力上报、平台标签双向匹配、任务下发与 TaskEvent 回传、产物重校验后登记 `ArtifactRegistry`；令牌仅允许 `env:/file:/kms:` 引用（`kms:` 当前无内置解密 fail-closed），仅 loopback，不提供非 loopback 远程传输；桌面节点中心已含节点视图与 `update`/`capabilities`/`heartbeat` 表单；工作流远程 `CODE_BUILD` 产物未接 `deliver.create`（配置 `delivery` 时 `DELIVERY_PACK` 显式失败 `DELIVERY_REMOTE_ARTIFACT_UNSUPPORTED`），`LICENSE_CONFIG` 仅校验不签发（`issued=false` + `LICENSE_NOT_ISSUED`），回执产物不伪标 `verified`；测试在 `tests/test_p2_host.py`、`tests/test_v1196_buildnode_integration.py` |
| P2-2 | 多项目注册表 + 桌面项目切换 | 最大后端工程；单 workspace 语义需改 | 立项，改 store + Host 方法面 |
| P2-3 | Profile 版本链与不可变性 | `ProfileService.update` 原地覆盖需改造 | 立项，涉及审计可复现构建 |
| P2-4 | 逐模块 / 逐资源保护策略协议 | 牵动 apelock.toml schema 与保护引擎 | 立项，协议先行 |
| P2-5 | 密钥引用 KR 生命周期 + vault 协议 | **涉密钥管理，需安全评审** | 立项 + 安全评审，保持 key_reference 禁明文 |
| P2-6 | 许可证策略 LP 实体 | 同上，逐张签发 → 策略模板 | 立项 + 安全评审 |
| P2-7 | 兼容性 / ABI 矩阵 API ✅ | 已落地：`support_matrix.matrix()` 单一真源 + Host `doctor.compatibility_matrix`（doctor.run/R0）；桌面诊断/Runtime 视图渲染四层矩阵 | 完成（2026-12-24，`tests/test_p4_compat_matrix.py`） |
| P2-8 | stage_progress 百分比事件 | WorkflowEngine 各 stage 上报 | 立项，先做阶段级粗粒度 |
| P2-9 | 发布记录（发布/归档）状态机 | artifact 新增语义 | 立项 |

---

## 4. 验收门禁（本轮）

```bash
# P0/P1 前端改造专项（11 项：组件 / 边界 / 安全约束）
python -m unittest tests.test_p6_desktop_ui_p0 -v

# 后端 / 桥接不回归（16 项，含 UI 自包含性断言）
python -m unittest tests.test_p6_desktop -v

# JS 语法
node --check apelock/desktop/ui/app.js

# 文档一致性
python -m unittest tests.test_release_consistency tests.test_claims_gate
```

**本轮实测**：上述合计 39 项全绿（2026-12-20，`refactor/cli-v2`）；JS `node --check` 通过；零外链 / 无凭据持久化 / 9 个关键 RPC token 全部保留。

**改动的 UI 文件**：`apelock/desktop/ui/app.css`（设计令牌 + 组件）、`index.html`（任务栏 / toast / 确认弹窗容器）、`app.js`（KPI 聚合 / stage-flow / 实时事件 / 风险确认 / 项目与工具聚合）；新增测试 `tests/test_p6_desktop_ui_p0.py`。所有改造保持「页面只是 Host 客户端」——业务调用仍走 `/api/rpc`，权威状态与审批/审计仍在 Host。

## 5. 完成标准回顾（来自差距分析 §5）

每阶段交付必须包含：源代码、接口文档、单元测试、集成测试、测试日志、示例配置、CLI 使用示例、旧功能迁移说明、已知问题列表——不以「代码写完」作为完成标准。
