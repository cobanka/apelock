# ApeLock 打包平台 Web 需求规格说明书
## 管理后台 + 客户操作平台

> 文档版本：v1.2（2026-12-10）
> 状态：评审修正稿（已落实 `docs/REVIEW_WEBUI_REQUIREMENTS_20261210.md` 全部 C/A/G/D 项）
> 关联文档：`docs/PACKAGING_CENTER.md`、`docs/PACKAGING_PLATFORM_REQUIREMENTS.md`、
> `docs/PACKAGING_PLATFORM_DEV_PLAN.md`、`docs/PACKAGING_PLATFORM_WEBUI_PLAN.md`
> 技术路线：服务端渲染 + vendored HTMX（离线、零 Node 构建）、原地升级 `/ui/`
> 需求编号：`GEN` 通用 / `ADM` 管理后台 / `CUS` 客户平台 / `SYS` 非功能

---

## 0. 修订记录

| 版本 | 日期 | 说明 |
|---|---|---|
| v1.0 | 2026-12-09 | 首版：整合管理后台与客户操作平台完整需求 |
| v1.1 | 2026-12-09 | 落实四项决策：客户 Web 自助构建、暂不提供备份恢复入口、租户管理员可管本租户用户/品牌、中英双语 |
| v1.2 | 2026-12-10 | 按 `docs/REVIEW_WEBUI_REQUIREMENTS_20261210.md` 评审修正：明确 `tenant_admin` 为 P1 新增角色（非现有）、补租户身份/会话绑定 §3.2.1、消解 3 处权限冲突、明确 302 迁移规则、修正端点数 54→63、补 SSE 连接上限/upload_id 生命周期/i18n 覆盖边界/端点鉴权基线、测试与工期重估（新增 P0.5 前置，44–57 人日） |

---

## 1. 概述

### 1.1 背景

ApeLock 已有：CLI 打包（`pack`/`dir`/`native`/`easy-pack`/`packplan`）、C 运行时、
内置 Nuitka、许可证体系、以及一个服务端渲染的「打包分发中心」（现有 63 个 `/api/*`
端点、构建队列、Docker 沙箱、多租户存储、审计链）。当前缺口是**产品化的 Web 体验**：

> **实现基线（2026-12-10 代码核对）**：多租户**存储**已落地（`server.py` 的
> `_CURRENT_TENANT` / `tenant_data_dir` / `_dl_link` 带 `?tenant=`），但多租户**账户与角色**
> 尚未打通——`accounts.py:30` 当前仅 `admin/operator/viewer/customer` 四角色，
> 无 `tenant_admin`、无 `tenant_id`/`lang` 字段。本需求中的 `tenant_admin` 角色、
> 账户-租户绑定、会话携带租户均为**P1 新增能力**，非"现有功能"，详见 §3.2 与 §3.2.1。

- 管理侧：功能分散、缺少统一的运营与运维后台。
- 客户侧：只有只读门户，缺少自助打包、续费、下载、配额等操作平台。
- 交互侧：无向导、无实时日志、无统一设计系统。

本需求定义一套 Web 界面，统一承载**管理后台**与**客户操作平台**。

### 1.2 目标

- **G1**：运营人员可在一个后台完成构建、许可、发版、交付、客户、订单、报表、系统管理。
- **G2**：客户可自助完成打包、授权续费、交付下载、订单发票。
- **G3**：零门槛打包：上传 → 扫描 → 参数/保护 → 构建 → 日志 → 下载/诊断。
- **G4**：安全合规：RBAC、CSRF、审计链、备份、GDPR、限流。
- **G5**：离线可部署、随 `apelock center` 托管、无需 Node 构建流水线。
- **G6**：中英双语：界面文案、错误/诊断、通知/邮件模板均可切换中文/英文，默认跟随浏览器。

### 1.3 术语

| 术语 | 说明 |
|---|---|
| 构建（Build） | 一次打包任务，状态 `queued→building→done/failed` |
| 交付（Delivery） | 生成带令牌的下载包并通知客户 |
| 发版（Release） | 将构建固化为产品版本快照 |
| 租户（Tenant） | 多租户隔离单元，独立数据目录/密钥/用户 |
| 许可证（License） | Ed25519 签名的 `.lic`，绑定产品/到期/机器 |
| 诊断码（PackDiag） | 构建失败的结构化原因与建议 |
| 配额（Quota） | 客户套餐内的构建/许可/交付上限 |
| 租户管理员（Tenant Admin） | 仅管理本租户用户/品牌/数据的受限管理员，归属单一租户 |
| i18n | 国际化：文案外部化，支持中/英切换（`zh-CN` / `en-US`） |

### 1.4 范围

**包含**：管理后台、客户操作平台（含 Web 自助构建）、公开站点、中英双语、通用能力（认证/权限/审计/通知/上传/日志）。

**不包含**：自研编译引擎、跨平台交叉编译矩阵、复杂税务、SSO/OAuth、移动端 App、Web 备份/恢复入口（走运维流程）。

### 1.5 用户画像与角色

| 角色 | 画像 | 核心诉求 |
|---|---|---|
| admin（平台管理员） | 平台负责人 | 全部权限、跨租户、安全/合规/配置 |
| tenant_admin（租户管理员，**P1 新增**） | 租户负责人 | 本租户用户/品牌/构建/许可/交付，不跨租户 |
| operator（运营） | 运营/交付人员 | 构建、签发、发版、交付、客户订单 |
| viewer（观察者） | 只读成员 | 看板与列表只读 |
| customer（客户） | 购买服务的开发者 | **Web 自助打包**、许可续费、下载、订单 |
| CI（机器） | 客户或内部流水线 | API Key 调用构建/签发/校验 |
| 匿名 | 访客 | 目录浏览、试用、购买 |

> 现状对照：前表中 `admin`/`operator`/`viewer`/`customer` 四角色已在 `accounts.py:30` 落地；
> `tenant_admin` 为**本需求 P1 新增角色**，当前代码不存在，`CI` 为 Token/Key 鉴权通道而非
> 独立账户角色。二者均须在 P1 实施，不可视为"复用现有"。

---

## 2. 总体设计

### 2.1 系统组成

```
浏览器
  ├─ 公开站点        /           产品目录、试用、购买、文档
  ├─ 管理后台        /ui/*        admin/tenant_admin/operator/viewer
  └─ 客户平台        /ui/portal   customer
        │
        ▼
 apelock center（Python 标准库 HTTP 服务）
  ├─ 会话/CSRF/RBAC/限流/审计
  ├─ REST API  /api/*（复用现有 54 端点 + 新增）
  ├─ 构建队列  build_worker（local / docker 沙箱）
  ├─ 数据落盘  data/packaging/*.json + builds/<id>/
  └─ 静态资源  /ui/static/*（vendored HTMX/CSS/JS）
```

### 2.2 访问入口

| 入口 | 路径 | 可见性 |
|---|---|---|
| 公开站点 | `/`、`/api/catalog`、`/api/health` | 公开 |
| 登录/激活 | `/ui/login`、`/ui/activate` | 公开 |
| 管理后台 | `/ui/`、`/ui/admin/*` | admin/tenant_admin/operator/viewer（按权限） |
| 客户平台 | `/ui/portal` | customer（含自助构建） |
| 下载 | `/dl/{token}` | 持令牌者 |
| REST API | `/api/*` | Token / Session / API Key |
| 监控 | `/metrics`、`/api/health` | Token / Session |

### 2.3 导航结构

**管理后台（左侧主导航）**
1. 总览
2. 打包：新建向导 / 构建列表 / 构建详情
3. 授权：许可证
4. 分发：版本 / 交付
5. 商业：客户 / 订单 / 套餐 / 报表
6. 管理：用户 / 会话 / 租户 / 品牌 / 法律 / 审计 / 支付 / 通知 / 合规 / 系统 / 构建运维 / 密钥
   （租户管理员仅见「用户 / 品牌」且限本租户；平台管理员可见全部；**无备份/恢复入口**）

**客户平台（顶部导航）**
1. 门户总览
2. 我的构建（Web 自助打包）
3. 我的许可证
4. 我的交付
5. 我的订单
6. 套餐与配额
7. API Key
8. 账号设置

> 客户平台复用与管理后台相同的打包向导（预设默认值），受套餐配额约束；
> 语言切换（中/英）位于顶栏，选择持久化到用户偏好。

### 2.4 技术约束

- SSR + vendored HTMX；无 Node 构建；随 `center` 托管；离线可用。
- 复用现有 REST 端点与落盘数据；不新增数据库。
- 保持 URL/接口向后兼容，逐页替换、可回滚。
- 设计系统：CSS 变量 + 组件类，沿用深色主题。
- 中英双语：服务端文案目录（`zh-CN` / `en-US`），后端与模板统一取词，禁止硬编码。

### 2.5 设计原则

- **单一事实源**：页面操作调用与 REST 相同的动作函数（`server._api_*`）。
- **最小惊讶**：危险操作强确认；失败给可操作的诊断。
- **渐进增强**：无 JS 时核心表单仍可用；SSE 不可用降级轮询。
- **零密钥暴露**：后台只展示公钥/指纹/状态，绝不回传私钥与盐。

---

## 3. 通用能力（GEN）

### 3.1 认证（GEN-AUTH）

| ID | 需求 | 优先级 | 验收 |
|---|---|---|---|
| GEN-AUTH-01 | 用户名 + 口令登录，PBKDF2 校验 | P0 | 正确口令登录成功；错误口令有提示并限流 |
| GEN-AUTH-02 | 三通道鉴权：会话 Cookie / `X-ApeLock-Token` / `X-ApeLock-Key` | P0 | 任一通道可用；越权返回 403 |
| GEN-AUTH-03 | 登录 CSRF（double-submit cookie） | P0 | 缺失/错误令牌登录被拒 |
| GEN-AUTH-04 | 账户激活链接 `/ui/activate?token=` | P1 | 有效令牌激活成功，失效令牌报错 |
| GEN-AUTH-05 | 登录限流（每 IP/分钟） | P0 | 超限返回 429 |
| GEN-AUTH-06 | 口令修改/重置（admin 重置、本人修改） | P1 | 修改后旧会话按策略失效 |

### 3.2 权限模型（GEN-RBAC）

- 角色：`admin` / `operator` / `viewer` / `customer`（**现有**，`accounts.py:30`）+
  `tenant_admin`（**P1 新增**，须扩展 `ROLES` 元组）。`CI` 走 API Key 通道，非账户角色。
- 数据域：租户（`X-Tenant-Id` / 会话绑定）+ 客户（API Key 仅自己的记录）。
- 租户边界：`tenant_admin` 的角色与数据域绑定单一租户；任何跨租户读写返回 403，服务端强制注入租户条件，不信任前端传参。
- 规则：**前端按权限显隐按钮，后端对每个写/敏感读端点再次校验**（双重校验）。

#### 3.2.1 租户身份与会话绑定（GEN-TENANT，P1 新增）

> 现状：`server.py` 已有多租户**存储**基础设施（`_CURRENT_TENANT`、`_switch_to_tenant`、
> `_build_visible`、`tenant_data_dir`、`_dl_link` 自动带 `?tenant=`），但 `accounts.py`
> **无 `tenant_id` 字段**，会话不携带租户，故 `tenant_admin` 无法落地。以下为 P1 必须补齐的绑定规则。

| ID | 需求 | 优先级 |
|---|---|---|
| GEN-TENANT-01 | `users.json` 增加 `tenant_id` 字段；`tenant_admin` 账户必须绑定且仅绑定一个租户 | P0 |
| GEN-TENANT-02 | 会话签发时把账户 `tenant_id` 固化进会话；会话创建后不可通过请求参数改写 | P0 |
| GEN-TENANT-03 | `tenant_admin` 的所有读写强制注入会话 `tenant_id` 过滤，忽略 `X-Tenant-Id` 与 `?tenant=`；越界 403 + 审计 | P0 |
| GEN-TENANT-04 | `X-Tenant-Id` 请求头仅对平台 `admin`/`operator` 生效，用于切换"当前租户上下文"；`tenant_admin`/`customer` 传入一律忽略 | P0 |
| GEN-TENANT-05 | `customer` 数据域绑定到所属 `customer_id` + 租户双重条件，API Key 与会话均继承 | P0 |
| GEN-TENANT-06 | 单租户模式（未启用 `--multi-tenant`）下 `tenant_admin` 不可创建；既有账户登录后按空租户处理，页面不展示租户切换 | P1 |

**冲突消解规则**：当"账户绑定租户"与"请求头/查询参数租户"不一致时，
以**账户绑定租户**为准（会话不可变），请求参数仅对 `admin`/`operator` 生效。
服务端统一在鉴权中间件注入租户条件，禁止各端点自行信任前端传参。

### 3.3 会话与 CSRF（GEN-SESSION）

| ID | 需求 | 优先级 |
|---|---|---|
| GEN-SESSION-01 | 会话 Cookie `HttpOnly` + `SameSite` | P0 |
| GEN-SESSION-02 | 每会话 CSRF 令牌，写请求校验 | P0 |
| GEN-SESSION-03 | 登出为 POST + CSRF（禁止 GET 强制登出） | P0 |
| GEN-SESSION-04 | 会话过期/口令变更后失效 | P1 |
| GEN-SESSION-05 | 管理员可查看/吊销活跃会话 | P1 |

### 3.4 审计（GEN-AUDIT）

| ID | 需求 | 优先级 |
|---|---|---|
| GEN-AUDIT-01 | 所有写操作记录 actor/ip/时间/目标/结果 | P0 |
| GEN-AUDIT-02 | 审计 append-only + HMAC 链 | P0 |
| GEN-AUDIT-03 | 审计可过滤/分页/导出 | P1 |
| GEN-AUDIT-04 | 管理员可校验链完整性并定位首条异常 | P0 |

### 3.5 通知（GEN-NOTIFY）

| ID | 需求 | 优先级 |
|---|---|---|
| GEN-NOTIFY-01 | 站内提示（操作成功/失败） | P0 |
| GEN-NOTIFY-02 | 邮件通知（SMTP），支持自检与即时到期扫描 | P1 |
| GEN-NOTIFY-03 | IM Webhook（可选） | P2 |

### 3.6 国际化 / 主题 / 可访问性（GEN-UX）

| ID | 需求 | 优先级 |
|---|---|---|
| GEN-UX-01 | 中英双语：`zh-CN` / `en-US` 文案目录，服务端渲染时取词 | P0 |
| GEN-UX-02 | 语言切换：顶栏切换 + 持久化（用户偏好 / `apeui_lang` Cookie），默认 `Accept-Language` | P0 |
| GEN-UX-03 | 文案零硬编码：页面、表单校验、错误码、诊断建议、通知/邮件模板均走文案目录 | P0 |
| GEN-UX-04 | 数字/日期/时区本地化；语言切换不丢失当前页面与表单状态 | P1 |
| GEN-UX-05 | 深色主题 + 设计令牌（主色/状态色/间距） | P0 |
| GEN-UX-06 | 键盘导航、焦点态、`aria-*`、对比度达标 | P1 |
| GEN-UX-07 | 响应式：≥1280 三栏、≥768 两栏、移动端单栏 | P1 |

**i18n 覆盖边界（P1 定稿，避免改动 6581 行 `server.py`）**：

| 文本类别 | 翻译策略 | 落地位置 |
|---|---|---|
| 页面标题/导航/按钮/表单标签 | 服务端模板按 `apeui_lang` 取词 | 新增 `packaging/i18n.py` 文案表 |
| 字段名/枚举显示名（状态、角色、平台） | 文案表按码取值 | `i18n.py` |
| 后端 REST 错误消息 | **后端保持稳定的机器码 + 中文默认 message**，Web 层按码重取词覆盖显示；不逐句翻译后端 | `webui.py` 展示层映射 |
| `PackDiag` 诊断码 | 复用现有诊断码（英文 code 稳定），Web 层按码取双语"原因 + 建议" | `i18n.py` + 诊断卡片 |
| 通知/邮件模板 | 按用户 `lang` 选择 `zh-CN`/`en-US` 模板 | `notifier.py`（P3/P5） |
| 日志原文 | 不翻译（保持排查一致性） | — |

> 原则：**后端只认稳定错误码，翻译一律在展示层**。新增文案必须同时进 `zh-CN`/`en-US`
> 两张表，CI 增加"键集合一致 + 页面无硬编码中文"扫描（见 §13）。

### 3.7 错误与诊断（GEN-ERR）

| ID | 需求 | 优先级 |
|---|---|---|
| GEN-ERR-01 | 统一错误页（4xx/5xx）+ 可操作建议 | P0 |
| GEN-ERR-02 | 构建失败映射 `PackDiag` 诊断码与建议 | P0 |
| GEN-ERR-03 | 表单校验即时反馈，服务端二次校验 | P0 |

### 3.8 列表/分页/导出（GEN-LIST）

| ID | 需求 | 优先级 |
|---|---|---|
| GEN-LIST-01 | 列表支持分页、排序、关键字过滤 | P1 |
| GEN-LIST-02 | 支持 CSV 导出（订单/许可/审计） | P1 |
| GEN-LIST-03 | 空态/加载态/错误态统一 | P1 |

### 3.9 上传（GEN-UPLOAD）

| ID | 需求 | 优先级 |
|---|---|---|
| GEN-UPLOAD-01 | 分块上传 `init → {index} → complete` | P0 |
| GEN-UPLOAD-02 | 进度条、断点续传、失败重试 | P1 |
| GEN-UPLOAD-03 | 大小/类型/数量限制，zip-slip 与路径穿越防护 | P0 |
| GEN-UPLOAD-04 | 临时文件定期清理 | P0 |
| GEN-UPLOAD-05 | `upload_id` 绑定会话用户 + 租户 + `customer_id`，跨会话/跨租户不可访问 | P0 |
| GEN-UPLOAD-06 | 生命周期：init 后 TTL 24h 未 complete 自动清理；complete 后关联到构建，产物保留期随构建保留策略；构建失败后临时包保留 7 天供重试 | P1 |

> 说明（v1.11.77 P2 已落地）：在分块上传与 zip-slip 防护基础上，`upload_id`
> 归属绑定与 TTL 清理均已补齐——meta 记录 `tenant/owner/customer`，所有 HTTP
> 端点按当前 actor（会话用户名或 `key:<customer_id>`）核对，跨会话/跨租户一律
> 按“不存在”处理（`apelock/packaging/uploads.py` 的 `_load`）；未完成上传
> 24h、已完成上传 7 天由 `cleanup()` 周期清理，构建失败后可用 `upload_ref`
> 在保留期内直接重试。测试见 `tests/test_v11177_webui_wizard.py`
> 的 `TestUploadOwnerBinding`。

### 3.10 实时日志（GEN-LOG）

| ID | 需求 | 优先级 |
|---|---|---|
| GEN-LOG-01 | 构建日志 SSE 流式追加 | P1 |
| GEN-LOG-02 | SSE 不可用时降级轮询 `/api/build/{id}/log` | P0 |
| GEN-LOG-03 | 日志可下载、可复制诊断片段 | P2 |

**SSE 工程约束（P2 必须落地）**：现有 `server.py:6290` 用 `ThreadingHTTPServer`，
每条 SSE 连接占用一线程且无上限。须同时满足：

| 约束项 | 取值 | 理由 |
|---|---|---|
| 最大并发 SSE 连接 | 每 worker ≤ 20，全 server ≤ 50 | 防线程耗尽 |
| 心跳间隔 | 15s 发送 `: keepalive\n\n` | 防代理/浏览器断连 |
| 空闲超时 | 单连接 10 min 无新日志则关闭 | 释放线程 |
| 构建结束后 | 推 `event: done` 后主动关闭 | 客户端停止重连 |
| 超限降级 | 达到连接上限时返回 `503`，前端自动切轮询 | 保证可用性 |
| 服务端配置 | `daemon_threads = True` + 连接数计数器（原子操作） | 进程退出不残留 |

> 轮询兜底（GEN-LOG-02）为 P0，SSE（GEN-LOG-01）为 P1：P2 先保证轮询可用，SSE 作为增强，
> 任一 SSE 故障不得阻断"看日志"主流程。

---

## 4. 管理后台需求（ADM）

> 通用交互：列表页含搜索/分页/空态；详情页含元信息与操作；写操作有成功/失败提示并写审计。

### 4.1 总览 Dashboard（ADM-DASH）

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-DASH-01 | 关键指标卡：今日构建数、成功率、进行中、失败数 | P0 |
| ADM-DASH-02 | 到期许可（7/30 天）与待交付数 | P0 |
| ADM-DASH-03 | 最近构建/最近订单/最近审计摘要 | P1 |
| ADM-DASH-04 | 快捷入口：新建打包、签发许可、发版、交付 | P1 |

接口：`GET /api/stats`、`GET /api/reports/expiring`、`GET /api/builds`。

### 4.2 打包与构建（ADM-BUILD）

#### 4.2.1 新建打包向导

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-BUILD-01 | 步骤1 上传项目（zip/分块，显示进度） | P0 |
| ADM-BUILD-02 | 步骤2 依赖扫描预览（GUI 框架/第三方/标准库/动态导入） | P0 |
| ADM-BUILD-03 | 步骤3 参数与保护（onefile/standalone、console、icon、平台、S1–S4、rt c、strings/flatten/vm、许可/到期/绑定） | P0 |
| ADM-BUILD-04 | 步骤4 预检（Nuitka/MSVC/ABI/平台可用性） | P1 |
| ADM-BUILD-05 | 步骤5 提交并跳转详情 | P0 |
| ADM-BUILD-06 | 参数非法/缺失时阻止提交并提示 | P0 |

接口：`/api/upload/*`、**新增** `/api/packplan/preview`、`POST /api/build`。

#### 4.2.2 构建列表

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-BUILD-10 | 列表：ID/来源/目标/级别/状态/耗时/操作 | P0 |
| ADM-BUILD-11 | 过滤：状态/关键字/时间；分页 | P1 |
| ADM-BUILD-12 | 操作：查看详情、下载、重试、取消 | P1 |

接口：`GET /api/builds`（新增 `page/limit/q/status`）、**新增** `/api/build/{id}/retry|cancel`。

#### 4.2.3 构建详情

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-BUILD-20 | 状态/进度/耗时/触发人/租户 | P0 |
| ADM-BUILD-21 | 依赖报告卡片（复用 M6） | P0 |
| ADM-BUILD-22 | 诊断码卡片（失败原因 + 建议 + 重试） | P0 |
| ADM-BUILD-23 | 实时日志（SSE）+ 下载 | P1 |
| ADM-BUILD-24 | 产物清单（文件名/大小/sha256/下载） | P0 |

接口：`GET /api/build/{id}`、`/log`、**新增** `/events`、`GET /api/download/{id}/{fn}`。

### 4.3 许可证（ADM-LIC）

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-LIC-01 | 签发：产品/到期/机器指纹/功能/生效日期 | P0 |
| ADM-LIC-02 | 列表：ID/产品/客户/到期/状态 | P0 |
| ADM-LIC-03 | 下载 `.lic`、复制内容 | P0 |
| ADM-LIC-04 | 吊销（写吊销清单，licserver 互通） | P0 |
| ADM-LIC-05 | 试用签发（14 天，限流） | P1 |
| ADM-LIC-06 | 续费（换发新 `.lic`） | P1 |
| ADM-LIC-07 | 批量导出/批量签发（模板） | P2 |

接口：`POST /api/license`、`GET /api/licenses`、`POST /api/revoke`、`POST /api/trial`、`POST /api/renew`。

### 4.4 版本与发版（ADM-REL）

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-REL-01 | 列表：版本/产品/来源构建/时间/ABX 状态 | P0 |
| ADM-REL-02 | 由构建创建发版（固化快照） | P0 |
| ADM-REL-03 | ABX 容器/自解压 EXE 打包 | P1 |
| ADM-REL-04 | 发版详情与下载 | P0 |

接口：`POST /api/release`、`GET /api/releases`、`POST /api/release/{rid}/abx`。

### 4.5 交付（ADM-DLV）

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-DLV-01 | 由发版创建交付，生成下载令牌 | P0 |
| ADM-DLV-02 | 交付列表：客户/产品/令牌/过期/计数 | P0 |
| ADM-DLV-03 | 复制下载链接（多租户带 `?tenant=`） | P0 |
| ADM-DLV-04 | 邮件通知客户 | P1 |
| ADM-DLV-05 | 令牌失效/重新生成 | P1 |

接口：`POST /api/deliver`、`GET /api/deliveries`、`GET /dl/{token}`、`POST /api/notify/run`。

### 4.6 客户（ADM-CUST）

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-CUST-01 | 客户档案：名称/联系人/套餐/配额用量/状态 | P0 |
| ADM-CUST-02 | 开通客户（账户 + 套餐） | P0 |
| ADM-CUST-03 | 变更套餐、设置自动续费 | P1 |
| ADM-CUST-04 | 发放/重置 API Key（仅展示一次） | P1 |
| ADM-CUST-05 | 客户详情：许可/交付/订单时间线 | P1 |

接口：`GET /api/customers`、`POST /api/customer`、`/customer/plan`、`/customer/key`、`/customer/auto-renew`。

### 4.7 订单 / 套餐 / 优惠券 / 发票（ADM-ORD）

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-ORD-01 | 订单创建/收款/列表 | P0 |
| ADM-ORD-02 | 套餐目录管理 | P1 |
| ADM-ORD-03 | 优惠券创建与校验 | P2 |
| ADM-ORD-04 | 发票申请/开具 | P2 |
| ADM-ORD-05 | 支付渠道配置（见 4.16） | P1 |

接口：`GET /api/plans`、`POST /api/order`、`/order/pay`、`GET /api/orders`、`POST /api/coupon`、`/order/invoice`、`/order/invoice/issue`。

### 4.8 报表（ADM-RPT）

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-RPT-01 | 到期许可报表（7/30 天） | P0 |
| ADM-RPT-02 | 月度时序（构建/许可/订单） | P1 |
| ADM-RPT-03 | CSV 导出、邮件发送、PDF 报表 | P2 |

接口：`GET /api/reports/expiring`、`/reports/monthly`、`/reports/export.csv`、`POST /api/reports/email`、`GET /api/reports/report.pdf`。

### 4.9 用户与权限（ADM-USER）

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-USER-01 | 用户列表（用户名/角色/创建/禁用） | P0 |
| ADM-USER-02 | 新建用户、设置角色 | P0 |
| ADM-USER-03 | 重置口令、禁用/启用、删除 | P0 |
| ADM-USER-04 | 删除/禁用后会话立即失效 | P1 |
| ADM-USER-05 | 角色变更写审计 | P0 |
| ADM-USER-06 | 租户管理员仅能管理本租户用户，且不能授予 `admin`/跨租户角色 | P0 |
| ADM-USER-07 | 平台管理员可跨租户查看/管理用户，支持按租户过滤 | P1 |

接口：`accounts.Users`（现有 `/ui/users`；迁移到 `/ui/admin/users`，旧路径 302）；
租户管理员走 **新增** `/api/tenant/users*`（服务端强制 `tenant_id`）。

### 4.10 会话（ADM-SESS）

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-SESS-01 | 活跃会话列表（用户/角色/创建/来源 IP） | P1 |
| ADM-SESS-02 | 强制下线单个/全部会话 | P1 |
| ADM-SESS-03 | 操作写审计 | P1 |

接口：**新增** `GET /api/admin/sessions`、`POST /api/admin/sessions/{sid}/revoke`。

### 4.11 租户（ADM-TEN）

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-TEN-01 | 租户列表（ID/名称/套餐/状态/用量） | P1 |
| ADM-TEN-02 | 创建租户（独立数据目录/密钥/管理员） | P1 |
| ADM-TEN-03 | 禁用/启用租户 | P1 |
| ADM-TEN-04 | 切换当前租户（`X-Tenant-Id` / 会话绑定） | P1 |
| ADM-TEN-05 | 租户管理员可在本租户内管理用户与品牌，但不可创建/禁用租户 | P0 |
| ADM-TEN-06 | 跨租户访问一律 403；租户上下文由会话/令牌绑定，前端传参无效 | P0 |

接口：`POST /api/tenant/create`、`/tenant/disable`、`GET /api/tenant/list`（平台 admin）；
本租户用户/品牌 **新增** `/api/tenant/users*`、`POST /api/tenant/branding`（tenant_admin）。

### 4.12 品牌（ADM-BRAND）

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-BRAND-01 | 站点名/Logo（emoji）/主色/页脚 | P1 |
| ADM-BRAND-02 | 预览与保存，前端即时生效 | P1 |
| ADM-BRAND-03 | 输入长度/颜色格式校验 | P0 |
| ADM-BRAND-04 | 租户管理员可定制本租户品牌，互不影响；平台品牌为默认 | P1 |

接口：`POST /api/branding`（平台 admin）；**新增** `POST /api/tenant/branding`（tenant_admin，限本租户）。

### 4.13 法律条款（ADM-LEGAL）

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-LEGAL-01 | 编辑 EULA / 服务条款 | P1 |
| ADM-LEGAL-02 | 公开只读展示 `/api/legal/eula|terms` | P1 |
| ADM-LEGAL-03 | 保存写审计 | P1 |

接口：`POST /api/legal`、`GET /api/legal/eula`、`GET /api/legal/terms`。

### 4.14 审计（ADM-AUDIT）

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-AUDIT-01 | 按 kind/actor/时间过滤，分页 | P0 |
| ADM-AUDIT-02 | 校验 HMAC 链，定位首条异常 | P0 |
| ADM-AUDIT-03 | 导出 CSV | P1 |
| ADM-AUDIT-04 | 显示轮转文件与锚点状态 | P2 |

接口：`GET /api/audit`、`GET /api/audit/verify`。

### 4.15 备份边界：不提供 Web 入口（ADM-BAK）

> 决策（v1.1）：**本期不提供 Web 备份/恢复入口**。备份与恢复统一走运维流程
> （CLI / 主机快照 / 对象存储生命周期），避免在 Web 暴露高权限数据导出与不可逆恢复。

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-BAK-01 | Web 界面不提供备份下载与恢复入口，导航不展示 | P0 |
| ADM-BAK-02 | `GET /api/backup` 保留但仅限平台 admin 令牌调用，UI 不调用、不暴露链接 | P1 |
| ADM-BAK-03 | 恢复永久走离线流程，任何 Web 路由不得触发 | P0 |
| ADM-BAK-04 | 系统页仅展示「备份由运维负责」说明与文档链接 | P2 |

接口：无新增；`GET /api/backup` 维持现状（API-only）。

### 4.16 支付配置（ADM-PAY）

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-PAY-01 | 渠道配置（secret 脱敏，掩码回传不覆盖真实值） | P1 |
| ADM-PAY-02 | Webhook 密钥/回调地址展示 | P1 |
| ADM-PAY-03 | 保存写审计 | P0 |

接口：`GET/POST /api/payment/config`。

### 4.17 通知配置（ADM-NOTIFY）

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-NOTIFY-01 | SMTP/IM 配置（口令脱敏） | P1 |
| ADM-NOTIFY-02 | 发信自检、即时到期扫描 | P1 |
| ADM-NOTIFY-03 | 通知日志查看 | P2 |

接口：`GET/POST /api/notify/config`、`POST /api/notify/run`、`/notify/test`。

### 4.18 合规 / GDPR（ADM-GDPR）

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-GDPR-01 | 删除客户数据（二次确认 + 输入名称） | P1 |
| ADM-GDPR-02 | 默认只在显式确认后执行，写审计 | P0 |
| ADM-GDPR-03 | 展示影响范围（许可/交付/订单） | P1 |

接口：`POST /api/gdpr/delete`。

### 4.19 系统监控（ADM-SYS）

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-SYS-01 | 健康状态、版本、连接模式 | P0 |
| ADM-SYS-02 | 关键指标（构建数/失败率/队列/存储） | P1 |
| ADM-SYS-03 | Prometheus `/metrics` 暴露说明 | P2 |
| ADM-SYS-04 | 组件可用性：Docker/编译器/密钥/磁盘 | P1 |

接口：`GET /api/health`、`/api/info`、`/metrics`、**新增** `/api/admin/queue`、`/api/admin/storage`。

### 4.20 构建运维（ADM-OPS）

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-OPS-01 | 队列状态：queued/building/worker 并发 | P1 |
| ADM-OPS-02 | 取消排队/运行中构建 | P1 |
| ADM-OPS-03 | 以原参数重试 | P1 |
| ADM-OPS-04 | 存储用量与过期产物，按保留策略清理 | P1 |
| ADM-OPS-05 | 所有操作写审计 | P0 |

接口：**新增** `/api/admin/queue`、`/api/build/{id}/cancel|retry`、`/api/admin/storage`、`/api/admin/storage/cleanup`。

### 4.21 密钥与信任根（ADM-KEY）

| ID | 需求 | 优先级 |
|---|---|---|
| ADM-KEY-01 | 只读展示许可证密钥路径、公钥指纹 | P1 |
| ADM-KEY-02 | 展示 C 运行时/Rust 二进制签名状态 | P1 |
| ADM-KEY-03 | 轮换引导（指向 CLI `genkeys`/`build-runtime`），UI 不直接轮换 | P0 |
| ADM-KEY-04 | 绝不回传私钥/盐内容 | P0 |

接口：`doctor` 只读；**新增** `GET /api/admin/keys`（仅状态）。

---

## 5. 客户操作平台需求（CUS）

> 客户平台面向 `customer` 角色与 API Key；数据域仅限自己，写操作受套餐配额约束。
> 客户可通过 Web 自助提交构建（完整向导），无需仅依赖 API Key。

### 5.1 注册 / 登录 / 激活（CUS-AUTH）

| ID | 需求 | 优先级 |
|---|---|---|
| CUS-AUTH-01 | 注册（可选：邀请/开放注册） | P1 |
| CUS-AUTH-02 | 邮件激活链接 | P1 |
| CUS-AUTH-03 | 登录/登出 | P0 |
| CUS-AUTH-04 | 忘记口令/重置 | P2 |

接口：`POST /api/register`、`/api/activate`、`/ui/activate`。

### 5.2 门户总览（CUS-DASH）

| ID | 需求 | 优先级 |
|---|---|---|
| CUS-DASH-01 | 配额卡：构建/许可/交付已用与上限 | P0 |
| CUS-DASH-02 | 到期提醒：许可证、套餐 | P0 |
| CUS-DASH-03 | 最近构建/交付/订单摘要 | P1 |
| CUS-DASH-04 | 快捷入口：新建构建、续费、下载 | P1 |

接口：`GET /api/stats`、`/api/licenses`、`/api/deliveries`、`/api/orders`。

### 5.3 我的构建（CUS-BUILD）

| ID | 需求 | 优先级 |
|---|---|---|
| CUS-BUILD-01 | **Web 自助提交构建**：复用五步向导（上传→扫描→参数→预检→提交） | P0 |
| CUS-BUILD-02 | 套餐配额校验：超限阻止提交并提示升级；配额以服务端为准 | P0 |
| CUS-BUILD-03 | 构建列表（仅自己的，按客户/租户隔离） | P0 |
| CUS-BUILD-04 | 构建状态/实时日志/产物下载 | P0 |
| CUS-BUILD-05 | 失败诊断与重试（**仅本人失败构建**，走 `/api/build/{id}/retry`） | P1 |
| CUS-BUILD-06 | 客户可选保护策略受限集（由套餐/运营配置白名单决定） | P1 |
| CUS-BUILD-07 | 提交频率限流与审计，防滥用 | P0 |

> 权限澄清：customer 可**重试本人失败构建**，但**不可取消**构建（取消属管理侧运维操作，见
> ADM-OPS-02）。重试必须在服务端二次校验 `actor == 构建.owner` 且状态为 `failed`，
> 防止越权重试他人构建。规划文档 §4.4 RBAC 矩阵同步采用本口径。

接口：`POST /api/build`（API Key/会话）、`GET /api/builds`（作用域）、`GET /api/build/{id}`、
`/log`、**新增** `/events`、`/download`、**新增** `GET /api/portal/quota`。

### 5.4 我的许可证（CUS-LIC）

| ID | 需求 | 优先级 |
|---|---|---|
| CUS-LIC-01 | 许可证列表（产品/到期/状态） | P0 |
| CUS-LIC-02 | 下载 `.lic` | P0 |
| CUS-LIC-03 | 续费（生成订单/换发） | P1 |
| CUS-LIC-04 | 机器指纹绑定引导 | P1 |
| CUS-LIC-05 | 吊销申请（提交工单/自助） | P2 |

接口：`GET /api/licenses`、`POST /api/renew`、`GET /api/fingerprint`、`POST /api/revoke`（受限）。

### 5.5 我的交付（CUS-DLV）

| ID | 需求 | 优先级 |
|---|---|---|
| CUS-DLV-01 | 交付列表与下载令牌 | P0 |
| CUS-DLV-02 | 单文件/整包下载 | P0 |
| CUS-DLV-03 | 令牌过期提示与重新获取 | P1 |

接口：`GET /api/deliveries`、`GET /dl/{token}[/{fn}]`。

### 5.6 我的订单 / 发票（CUS-ORD）

| ID | 需求 | 优先级 |
|---|---|---|
| CUS-ORD-01 | 订单列表与状态 | P0 |
| CUS-ORD-02 | 发票申请/查看 | P2 |
| CUS-ORD-03 | 优惠券使用 | P2 |

接口：`GET /api/orders`、`POST /api/order/invoice`。

### 5.7 套餐与配额（CUS-PLAN）

| ID | 需求 | 优先级 |
|---|---|---|
| CUS-PLAN-01 | 当前套餐/用量/续费入口 | P0 |
| CUS-PLAN-02 | 自动续费开关 | P1 |
| CUS-PLAN-03 | 套餐对比/升级 | P2 |

接口：`GET /api/plans`、`POST /api/customer/auto-renew`、`POST /api/order`。

### 5.8 API Key 与 CI 集成（CUS-KEY）

| ID | 需求 | 优先级 |
|---|---|---|
| CUS-KEY-01 | 查看/重置 API Key（仅创建时展示一次） | P1 |
| CUS-KEY-02 | 提供 CI 调用示例（curl/脚本） | P1 |
| CUS-KEY-03 | Key 作用域仅自己的记录，配额绑定 | P0 |

接口：`POST /api/customer/key`；CI 走 `X-ApeLock-Key`。

### 5.9 公开站点（CUS-PUB）

| ID | 需求 | 优先级 |
|---|---|---|
| CUS-PUB-01 | 产品目录（公开） | P0 |
| CUS-PUB-02 | 试用申请（14 天，限流） | P1 |
| CUS-PUB-03 | 购买/下单入口 | P2 |
| CUS-PUB-04 | 文档/下载/更新检查 | P2 |

接口：`GET /`、`GET /api/catalog`、`POST /api/trial`、`GET /api/updates/check`。

### 5.10 账号与安全（CUS-ACCT）

| ID | 需求 | 优先级 |
|---|---|---|
| CUS-ACCT-01 | 修改口令 | P1 |
| CUS-ACCT-02 | 通知偏好 | P2 |
| CUS-ACCT-03 | 数据导出/删除申请（GDPR） | P2 |

---

## 6. 端到端业务流程

### 6.1 内部打包交付（operator）

上传项目 → 扫描预览 → 选择保护策略 → 构建 → 查看日志/诊断 → 下载产物 →
创建发版 → 创建交付（令牌 + 邮件）→ 客户下载。

### 6.2 客户自助打包（customer）

登录门户 → 新建构建（服务端配额校验）→ 上传/扫描 → 参数/保护（受限集）→ 构建 →
实时日志 → 下载；失败时查看诊断并重试。全流程与运营端共用同一套向导与 API。

### 6.3 许可证生命周期

签发（admin/op）→ 下载/交付 → 客户续费（订单）→ 换发 `.lic` → 吊销（写吊销清单）。

### 6.4 试用 → 购买 → 开通

匿名试用（14 天）→ 下单 → 收款 → 开通客户/套餐 → 发放 API Key → 正式构建。

### 6.5 多租户开通（admin）

创建租户（独立数据目录/密钥/管理员）→ 租户管理员登录 → 本租户用户/品牌管理 →
独立构建/签发/交付/审计；跨租户访问一律 403。

---

## 7. 页面与路由总表

| 区域 | 页面 | 路由 | 角色 |
|---|---|---|---|
| 公开 | 落地页 | `/` | 匿名 |
| 公开 | 目录 | `/api/catalog` | 匿名 |
| 认证 | 登录 | `/ui/login` | 匿名 |
| 认证 | 激活 | `/ui/activate` | 匿名 |
| 管理 | 总览 | `/ui/` | admin / tenant_admin / op / viewer |
| 管理 | 新建向导 | `/ui/new` | admin / tenant_admin / op |
| 管理 | 构建列表 | `/ui/builds` | admin / tenant_admin / op / viewer |
| 管理 | 构建详情 | `/ui/build/{id}` | admin / tenant_admin / op / viewer |
| 管理 | 许可 | `/ui/licenses` | admin / tenant_admin / op / viewer |
| 管理 | 版本 | `/ui/releases` | admin / tenant_admin / op / viewer |
| 管理 | 交付 | `/ui/deliveries` | admin / tenant_admin / op |
| 管理 | 客户 | `/ui/customers` | admin / tenant_admin / op |
| 管理 | 订单 | `/ui/orders` | admin / tenant_admin / op |
| 管理 | 报表 | `/ui/reports` | admin / tenant_admin / op / viewer |
| 管理 | 用户 | `/ui/admin/users` | admin / tenant_admin（本租户） |
| 管理 | 会话 | `/ui/admin/sessions` | admin |
| 管理 | 租户 | `/ui/admin/tenants` | admin |
| 管理 | 品牌 | `/ui/admin/branding` | admin / tenant_admin（本租户） |
| 管理 | 法律 | `/ui/admin/legal` | admin |
| 管理 | 审计 | `/ui/admin/audit` | admin |
| 管理 | 支付 | `/ui/admin/payment` | admin |
| 管理 | 通知 | `/ui/admin/notify` | admin |
| 管理 | 合规 | `/ui/admin/gdpr` | admin |
| 管理 | 系统 | `/ui/admin/system` | admin |
| 管理 | 构建运维 | `/ui/admin/builds` | admin / tenant_admin / op |
| 管理 | 密钥 | `/ui/admin/keys` | admin |
| 客户 | 门户 | `/ui/portal` | customer |
| 客户 | 新建构建 | `/ui/portal/builds/new` | customer（配额内） |
| 客户 | 我的构建 | `/ui/portal/builds` | customer |
| 客户 | 我的许可 | `/ui/portal/licenses` | customer |
| 客户 | 我的交付 | `/ui/portal/deliveries` | customer |
| 客户 | 我的订单 | `/ui/portal/orders` | customer |
| 客户 | 套餐配额 | `/ui/portal/plan` | customer |
| 客户 | API Key | `/ui/portal/key` | customer |
| 客户 | 账号 | `/ui/portal/account` | customer |
| 下载 | 令牌下载 | `/dl/{token}[/{fn}]` | 持令牌者 |

> 租户管理员仅可见 `/ui/admin/users` 与 `/ui/admin/branding`，且数据限本租户；
> Web 端不提供备份/恢复页面（`/api/backup` 仅 API）。

---

## 8. 接口清单

> **鉴权边界基线**：现有 63 个端点中，`/`、`/api/catalog`、`/api/health`、
> `/ui/login`、`/ui/activate`、`/dl/{token}` 为公开；其余均需会话/Token/Key 三通道之一。
> `GET /api/fingerprint`、`GET /api/updates/check`、`/api/catalog` 维持现状鉴权，
> P1 实施前须逐条核对 `server.py` 实际行为（不得想当然标"公开"），核对结果写入 OpenAPI
> 快照；新增端点一律在 §8.2 权限列显式声明，缺省 `admin-only`。

### 8.1 复用（现有）

打包：`POST /api/build`、`GET /api/builds`、`GET /api/build/{id}`、`GET /api/build/{id}/log`、
`GET /api/download/{id}/{fn}`、`POST /api/model`、`GET /api/fingerprint`、
`POST /api/upload/init`、`POST /api/upload/{id}/{index}`、`POST /api/upload/{id}/complete`。

授权：`POST /api/license`、`POST /api/trial`、`POST /api/validate`、`GET /api/licenses`、
`POST /api/revoke`、`POST /api/renew`。

分发：`POST /api/release`、`GET /api/releases`、`POST /api/deliver`、`GET /api/deliveries`、
`GET /dl/{token}`、`POST /api/release/{rid}/abx`。

商业：`GET /api/plans`、`GET /api/customers`、`POST /api/customer`、`/customer/plan`、
`/customer/key`、`/customer/auto-renew`、`POST /api/order`、`/order/pay`、`GET /api/orders`、
`POST /api/coupon`、`/order/invoice`、`/order/invoice/issue`、`GET /api/reports/*`、`POST /api/reports/email`。

管理：`GET /api/stats`、`GET /api/backup`（仅 API，UI 不暴露）、`GET/POST /api/payment/config`、
`GET/POST /api/notify/config`、`/notify/run`、`/notify/test`、`POST /api/branding`、
`GET/POST /api/legal`、`GET /api/legal/eula|terms`、`GET /api/audit`、`/audit/verify`、
`POST /api/gdpr/delete`、`POST /api/tenant/create|disable`、`GET/POST /api/tenant/list`、
`GET /api/health`、`GET /api/info`、`GET /metrics`、`POST /api/register`、`/api/activate`。

### 8.2 新增（本需求）

| 方法 | 路径 | 说明 | 权限 |
|---|---|---|---|
| POST | `/api/packplan/preview` | 上传后扫描 + 参数预览，不落构建 | admin/op/tenant_admin/key/customer（配额内） |
| GET | `/api/build/{id}/events` | 构建日志 SSE | 作用域内 |
| GET | `/api/admin/sessions` | 活跃会话列表 | admin |
| POST | `/api/admin/sessions/{sid}/revoke` | 强制下线 | admin |
| GET | `/api/admin/queue` | 队列/worker 状态 | admin |
| POST | `/api/build/{id}/cancel` | 取消构建 | admin/op/tenant_admin（本租户）；**customer 不可取消** |
| POST | `/api/build/{id}/retry` | 重试构建 | admin/op/tenant_admin（本租户）/customer（**仅本人失败构建**，见 CUS-BUILD-05） |
| GET | `/api/admin/storage` | 存储用量/可清理 | admin |
| POST | `/api/admin/storage/cleanup` | 清理过期产物 | admin |
| GET | `/api/admin/keys` | 密钥/签名只读状态 | admin |
| GET | `/api/portal/quota` | 客户配额用量（构建/许可/交付） | customer/key（仅自己） |
| GET | `/api/tenant/users` | 本租户用户列表 | tenant_admin |
| POST | `/api/tenant/users` | 本租户新建用户/设角色（禁 admin） | tenant_admin |
| POST | `/api/tenant/users/{uid}/role` | 本租户改角色（禁 admin） | tenant_admin |
| POST | `/api/tenant/users/{uid}/disable` | 本租户禁用/启用 | tenant_admin |
| POST | `/api/tenant/branding` | 本租户品牌定制 | tenant_admin |

### 8.3 兼容性

- **`/ui/users` 迁移规则**：`GET /ui/users` → `302 /ui/admin/users`；
  `POST /ui/users`（创建/管理动作）→ `302 /ui/admin/users` 并保留原表单字段；
  `/ui/users/manage` → `302 /ui/admin/users/manage`。迁移由 `webui.py` 路由层实现
  （后端 302，非前端跳转、非反代），在 P5 落地；保留旧路径至少一个版本，302 时不写审计
  （避免重定向刷审计），目标页的正常写操作照常写审计。
- 列表接口新增查询参数均为可选，缺省行为不变。
- 新增接口全部 admin/作用域校验，失败返回 403/404，不泄露存在性。
- `tenant_admin` 调用任何接口时，服务端强制 `tenant_id` 过滤；越界返回 403。

---

## 9. 数据模型（复用落盘）

| 实体 | 存储 | 关键字段 |
|---|---|---|
| 构建 | `builds/<id>/status.json` | id/status/artifacts/log/params/actor |
| 用户 | `users.json` | username/ph/salt/role/tenant_id/disabled/lang |
| 会话 | `sessions.json` | sid/user/role/csrf/pwv/created |
| 客户 | `customers.json` | name/plan/quota/status/key_hash |
| 订单 | `orders.json` | id/customer/plan/amount/status/invoice |
| 套餐/优惠券 | `plans.json`/`coupons.json` | 价格/配额/规则 |
| 许可 | `licenses`（记录） | id/product/expiry/machine_fp/status |
| 发版/交付 | `releases.json`/`tokens.json` | rid/product/build/令牌/过期 |
| 审计 | `audit.jsonl` + `audit.head.json` | kind/actor/ip/ts/mac |
| 租户 | `tenants/<tid>/…` | 隔离数据目录/密钥/品牌/用户 |

---

## 10. 权限矩阵

| 能力 | admin | tenant_admin | operator | viewer | customer |
|---|---|---|---|---|---|
| 总览/构建列表 | ✓ 全部 | ✓ 本租户 | ✓ | ✓ | 仅自己 |
| 新建/提交构建 | ✓ | ✓ 本租户 | ✓ | — | 配额内 |
| 构建取消/重试/清理 | ✓ | ✓ 本租户 | ✓ | — | 仅自己失败构建重试，不可取消 |
| 许可签发/吊销 | ✓ | ✓ 本租户 | ✓ | — | 续费 |
| 发版/交付 | ✓ | ✓ 本租户 | ✓ | — | 只读 |
| 客户/订单/套餐 | ✓ | ✓ 本租户 | ✓ | — | 只读自己 |
| 报表 | ✓ | ✓ 本租户 | ✓ | ✓ | — |
| 用户 / 会话 | ✓ 全部 | 用户仅本租户；会话只读本租户 | — | — | — |
| 租户创建/禁用 | ✓ | — | — | — | — |
| 品牌 | ✓ 平台默认 | ✓ 本租户 | — | — | — |
| 法律 | ✓ | — | — | — | — |
| 审计 / GDPR | ✓ | — | — | — | — |
| 备份 | API-only（无 UI） | — | — | — | — |
| 支付 / 通知 / 系统 / 密钥 | ✓ | — | — | — | — |
| 客户门户 | — | — | — | — | ✓ |

> 数据域：`admin` / `operator` 可跨租户（受当前租户上下文约束）；`tenant_admin` 仅本租户；
> `customer` / API Key 仅自己的记录。任何越界请求由服务端返回 403 并写审计。

---

## 11. 非功能需求（SYS）

| ID | 类别 | 需求 | 优先级 |
|---|---|---|---|
| SYS-SEC-01 | 安全 | 所有写操作 CSRF + 角色校验 + 审计 | P0 |
| SYS-SEC-02 | 安全 | 上传 zip-slip/路径穿越/大小限制 | P0 |
| SYS-SEC-03 | 安全 | 私钥/盐/支付密钥零回传 | P0 |
| SYS-SEC-04 | 安全 | 登录/试用/校验限流 | P0 |
| SYS-PERF-01 | 性能 | 列表首屏 < 1s（本地/内网） | P1 |
| SYS-PERF-02 | 性能 | 构建日志 SSE 延迟 < 2s | P1 |
| SYS-PERF-03 | 性能 | 分页默认 50，最大 200 | P1 |
| SYS-AVAIL-01 | 可用性 | 队列重启自动恢复 | P0 |
| SYS-AVAIL-02 | 可用性 | SSE 失败降级轮询 | P0 |
| SYS-COMPAT-01 | 兼容 | Python 3.8–3.14（**3.14 为前瞻支持，当前 CI 仅覆盖 3.8–3.13**）；主流浏览器 | P1 |
| SYS-OFFLINE-01 | 部署 | 无外网依赖，vendor 静态资源 | P0 |
| SYS-A11Y-01 | 可访问性 | 键盘/对比度/aria | P1 |
| SYS-PRIV-01 | 隐私 | GDPR 删除、审计留痕 | P1 |
| SYS-OBS-01 | 可观测 | health/metrics/审计可查 | P1 |
| SYS-I18N-01 | 国际化 | 中英双语覆盖 UI/错误/诊断/通知，切换无硬编码残留 | P0 |
| SYS-TEN-01 | 隔离 | `tenant_admin` 强制本租户过滤，跨租户 403 并审计 | P0 |

---

## 12. 里程碑

| 阶段 | 范围 | 估时 |
|---|---|---|
| P0 | 设计定稿/原型/接口契约/中英文案表初稿 | 2–3 |
| **P0.5（新增前置）** | **租户角色改造**：`ROLES` 扩展 `tenant_admin`、`users.json` 加 `tenant_id`/`lang`、会话携带租户、GEN-TENANT-01~06、现有 63 端点鉴权核对 | **3–5** |
| P1 | 骨架：布局/导航/登录/总览/静态托管/CSRF/i18n 框架（依赖 P0.5 的角色模型） | 5–6 |
| P2 | 打包向导 + 构建详情（SSE/诊断；含 upload_id 绑定与 TTL、SSE 连接上限） | 7–9 |
| P3 | 许可/发版/交付 | 4–5 |
| P4 | 客户/订单/套餐/报表 | 5–6 |
| P5 | 管理台（用户/会话/租户/品牌/法律/审计/支付/通知/GDPR/系统/构建运维/密钥；**无备份入口**；含 `/ui/users` 302 迁移） | 8–10 |
| P5b | 客户操作平台（门户/**自助构建**/许可/交付/订单/配额/API Key/账号） | 6–8 |
| P6 | 打磨：E2E/契约/性能/可访问性/文档/双语校对 | 4–5 |

合计约 **44–57 人日**（较 v1.1 的 39–50 上调，增量来自 P0.5 租户角色改造 3–5、
P2 的 SSE/upload 加固 1、P5 的迁移与双角色页 1–2）。

> 注：P0.5 为**开工前置**——`tenant_admin` 与账户-租户绑定是 P1~P5b 全链路的前提，
> 不可与 P1 并行。P1 先落地管理入口、只读看板、i18n；P5 完成管理台写操作
> （备份/恢复不在 Web 暴露）；P5b 的客户自助构建与 P2 共用向导，仅收敛可选策略与配额。

---

## 13. 验收与测试

- **功能验收**：每个需求 ID 至少一条用例；关键闭环见 §6。
- **权限验收**：五角色（admin/tenant_admin/operator/viewer/customer）导航/按钮显隐正确；直连越权 URL 返回 403。
- **安全验收**：CSRF/XSS/穿越/上传/限流/密钥零回显。
- **审计验收**：HMAC 链校验通过；篡改可定位。
- **多租户验收**：切换租户后数据与下载链接正确隔离；`tenant_admin` 跨租户请求返回 403。
- **双语验收**：中/英切换后页面无硬编码残留，错误/诊断/通知模板均正确取词。
- **客户自助验收**：customer 完成「上传→构建→下载」，配额上限与限流生效。
- **备份边界验收**：Web 导航与页面不存在备份/恢复入口，`/api/backup` 仅 API 可用。
- **回归**：`ruff` + 目标 pytest 模块 + `scripts/test_fast.py --smoke`。
  `ruff` 为 **CI 必需依赖**（`scripts/verify_ruff.py`）；开发机未安装时 CI 仍须通过，
  不得因本机缺失放宽门禁。
- **UI**：关键页面 HTML/状态断言为**必需**；Playwright E2E 为 **CI 可选**
  （仅 CI 拉取 Node/浏览器，不进产品依赖、不违反"零 Node 构建"技术路线）。

---

## 14. 风险与开放问题

| 风险 | 说明 | 对策 |
|---|---|---|
| `server.py` 体量大 | 路由分散易冲突 | 按 `_api_*` 约定集中，新增独立 `admin` 路由段 |
| SSE 线程 | `ThreadingHTTPServer` 连接上限 | 心跳/超时/连接上限，轮询降级 |
| 多租户下载 | 令牌需带 `?tenant=` | 统一 `_dl_link` 生成，禁止裸链 |
| 危险操作误触 | 删除/清理/GDPR | 二次确认 + 输入名称 + 审计 |
| 客户构建配额 | 滥用风险 | 配额校验 + 限流 + 审计 |
| 租户管理员越权 | 跨租户读写 | 服务端强制 `tenant_id` + 403 + 审计 |
| 双语遗漏 | 新增文案硬编码 | 文案目录 + CI 扫描硬编码 + 双语校对环节 |
| 零依赖 vs UX | 交互丰富度 | HTMX 局部刷新，避免重型前端 |

**已决策（v1.1）**

| # | 问题 | 决策 | 落地位置 |
|---|---|---|---|
| 1 | 客户能否 Web 自助提交构建 | **允许**，走完整向导，受套餐配额 + 限流 + 审计 | §5.3、§6.2、§8.2 |
| 2 | 是否提供 Web 备份/恢复入口 | **不提供**，备份/恢复走运维流程；`/api/backup` 仅 API | §4.15、§7 |
| 3 | 租户管理员权限边界 | 可管**本租户**用户与品牌；不可创建/禁用租户、不可跨租户 | §1.5、§3.2、§4.9–4.12、§10 |
| 4 | 是否中英双语 | **必须支持** `zh-CN`/`en-US`，文案零硬编码 | §3.6、§11、§13 |

**遗留开放问题**
1. 客户可选保护策略白名单的具体集合（由运营/套餐配置，待定）——**P2 前定稿**。
2. 中英文案由谁维护、是否引入翻译平台（默认仓库内 JSON 文案表）——**文案表归仓库，P1 建表**。
3. 租户管理员是否可查看本租户审计（当前默认不可见，仅平台 admin）——**维持默认不可见**，如需开放另立需求。
4. 单租户模式下 `tenant_admin` 的账户创建入口（默认禁止，见 GEN-TENANT-06）——**P0.5 确认**。

---

## 附录 A · 构建状态机

```
queued ──▶ building ──▶ done
   │            │
   │            └────▶ failed ──▶ (retry) ──▶ queued
   └────(cancel)────▶ cancelled
```

## 附录 B · 主要错误码（界面映射）

| 场景 | 处理 |
|---|---|
| 401/403 | 跳登录或提示无权限，保留原路径 |
| 404 | 资源不存在/已删除 |
| 409 | 状态冲突（重复吊销/重复发版） |
| 413 | 上传过大 |
| 429 | 触发限流，提示稍后再试 |
| 5xx | 展示诊断 ID，记录日志，可重试 |
| 构建失败 | 按 `PackDiag` 显示原因 + 建议 + 重试 |
