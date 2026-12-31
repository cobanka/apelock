# 打包平台 Web 界面 · 整体规划

> 版本：v0.4（2026-12-10，已落实 Web 需求评审意见）
> 决策：**SSR + vendored HTMX** / **原地升级 `/ui/`** / **首期做「打包向导 + 构建详情」**
> 管理台：**作为一等模块**，覆盖用户/租户/安全/合规/配置/运维（见 §2.4、§8.5）。
> v1.1 四项决策：客户 Web 自助构建 · 不提供 Web 备份/恢复入口 · 租户管理员可管本租户用户/品牌 · 中英双语。
> 详细需求以 `docs/PACKAGING_PLATFORM_WEBUI_REQUIREMENTS.md` 为准。
> 依据：现有打包分发中心（`apelock/packaging/`）与打包平台 M1–M7
> 关联：`docs/PACKAGING_CENTER.md`、`docs/PACKAGING_PLATFORM_REQUIREMENTS.md`、`docs/PACKAGING_PLATFORM_DEV_PLAN.md`

---

## 0. 结论先行

现状已有可用的服务端渲染 UI 与完整 REST 后端，本规划**不重写后端**，而是在 `/ui/` 上原地升级为
一套产品化前端，并把「零门槛打包」做成向导式主流程。

- 现有 UI：`apelock/packaging/webui.py`（总览/构建/许可/版本/报表/交付/客户/订单/用户/门户）。
- 现有后端：约 63 个 `/api/*` 端点（`server.py` 实测去重数；`docs/PACKAGING_CENTER.md`
  的端点表行数可能已漂移，以代码为准），分块上传、构建队列、Docker 沙箱、
  多租户**存储**、审计链齐备。
- 打包平台能力：`depscan` / `packmap` / `buildscript` / `packdiag` / `easy-pack` 已完成
  （`docs/PACKAGING_PLATFORM_DEV_PLAN.md:7-13`）。
- 缺口：无前端构建体系、无向导体验、无实时日志、无 OpenAPI 契约；
  **`tenant_admin` 角色与账户-租户绑定尚未实现**（`accounts.py:30` 仅
  `admin/operator/viewer/customer` 四角色，无 `tenant_id` 字段）——见新增 P0.5 前置阶段。

技术路线：**服务端渲染 + vendored HTMX（离线、零 Node 构建、随 `apelock center` 托管）**，
按页面增量替换，保持 URL 与 API 不变、可随时回滚。

---

## 1. 目标与边界

### 1.1 目标用户

| 角色 | 载体 | 主要任务 |
|---|---|---|
| admin | Web 会话 / `X-ApeLock-Token` | 全部 + 跨租户 + 用户/租户/品牌/支付/通知/审计 |
| tenant_admin（**P0.5 新增**） | Web 会话 | 本租户用户/品牌/构建/许可/交付（不可跨租户）；当前代码未实现 |
| operator | Web 会话 | 构建/签发/发版/交付/商业运营 |
| viewer | Web 会话 | 只读看板 |
| customer | Web 会话 | 门户：自助构建 + 自己的许可/交付/订单 |
| 机器 | `X-ApeLock-Key` | CI 构建/签发/校验/交付 |

### 1.2 核心目标

- 「不会配 Nuitka」的用户可完成：上传项目 → 依赖扫描 → 参数/保护策略 → 构建 → 实时日志 →
  产物下载/失败诊断。
- 运营侧：许可全生命周期、发版、交付、客户/订单/报表闭环。
- 中英双语：UI/错误/诊断/通知模板可切换 `zh-CN` / `en-US`。

### 1.3 本期不做

- 自研编译引擎、跨平台交叉编译矩阵、复杂计费/税务、SSO/第三方登录。
- Web 备份/恢复入口（备份/恢复走运维流程，`/api/backup` 仅 API）。

---

## 2. 信息架构与路由

### 2.1 运营台（admin / tenant_admin / operator / viewer）

| 页面 | 路由 | 角色 | 关键动作 |
|---|---|---|---|
| 登录 / 激活 | `/ui/login`、`/ui/activate` | 公开 | 登录、激活、租户选择 |
| 总览 | `/ui/` | 全 | 今日构建/成功率/到期许可/交付 |
| **新建打包向导** | `/ui/new` | admin/tenant_admin/op | 上传→扫描→参数→保护→提交 |
| 构建列表 | `/ui/builds` | 全 | 过滤/分页/重试 |
| 构建详情 | `/ui/build/{id}` | 全 | 依赖卡片/诊断/日志/产物 |
| 许可 | `/ui/licenses` | 全 | 签发/吊销/试用 |
| 版本/发版 | `/ui/releases` | 全 | 固化版本、ABX 打包 |
| 交付 | `/ui/deliveries` | admin/tenant_admin/op | 下载令牌、通知 |
| 客户 | `/ui/customers` | admin/tenant_admin/op | 开通/套餐/API key/续费 |
| 订单 | `/ui/orders` | admin/tenant_admin/op | 创建/收款/发票/优惠券 |
| 报表 | `/ui/reports` | 全 | 到期/月度/CSV/邮件 |
| 用户 | `/ui/admin/users` | admin / tenant_admin（本租户） | 角色/禁用/删除 |
| 管理 | `/ui/admin/*` | admin（tenant_admin 仅用户/品牌） | 租户/品牌/审计/支付/通知 |

### 2.2 客户平台（customer）

| 页面 | 路由 | 内容 |
|---|---|---|
| 我的门户 | `/ui/portal` | 配额、提醒、最近构建/交付/订单 |
| **新建构建** | `/ui/portal/builds/new` | Web 自助打包（配额内） |
| 我的构建 | `/ui/portal/builds` | 自己的构建/日志/下载 |
| 我的许可/交付/订单 | `/ui/portal/*` | 只读自己的记录 |
| 公开目录 | `/`、`/api/catalog` | 产品展示、试用入口 |

### 2.3 打包向导（首期重点）

1. **上传项目**：zip/分块上传，进度条 + 断点续传。
2. **扫描预览**：`depscan` 结果（GUI 框架 / 第三方库 / 标准库 / 动态导入）。
3. **参数与保护**：onefile/standalone、console、icon、目标平台、S1–S4、`--rt c`、
   strings/flatten/vm、许可/到期/绑定。
4. **预检**：`doctor`（Nuitka/MSVC/ABI）。
5. **提交构建** → 跳转详情。
6. **详情**：实时日志（SSE）、依赖卡片、诊断码、产物 sha256/大小、下载/重试。

### 2.4 管理台详细设计（Management Console）

管理台是平台的**一等模块**，不是附属页。覆盖「人、租户、安全、合规、配置、运维」六类，
所有写操作强制 CSRF + 审计 + 角色校验。

#### 2.4.1 页面与路由

| 分组 | 页面 | 路由 | 角色 | 关键动作 | 现有/新增接口 |
|---|---|---|---|---|---|
| 用户与权限 | 用户 | `/ui/admin/users` | admin / tenant_admin（本租户） | 列表/新建/改角色/重置口令/禁用/删除 | `accounts`（现有 `/ui/users`） |
| 会话 | 活跃会话 | `/ui/admin/sessions` | admin | 查看/强制下线 | **新增** `/api/admin/sessions*` |
| 租户 | 租户 | `/ui/admin/tenants` | admin | 创建/禁用/列表/切换租户 | `/api/tenant/create|list|disable` |
| 品牌 | 品牌定制 | `/ui/admin/branding` | admin / tenant_admin（本租户） | 站点名/Logo/主色/页脚 | `/api/branding`、**新增** `/api/tenant/branding` |
| 法律 | 条款 | `/ui/admin/legal` | admin | EULA/服务条款编辑（公开只读） | `/api/legal`（`/api/legal/eula|terms` 公开 GET） |
| 审计 | 审计台 | `/ui/admin/audit` | admin | 过滤/分页/导出/链校验 | `/api/audit`、`/api/audit/verify` |
| 备份 | —（不提供 UI） | — | — | 备份/恢复走运维流程，Web 不暴露 | `/api/backup`（仅 API） |
| 支付 | 支付配置 | `/ui/admin/payment` | admin | 渠道配置（secret 脱敏） | `/api/payment/config` |
| 通知 | 通知配置 | `/ui/admin/notify` | admin | SMTP/IM、发信自检、即时到期扫描 | `/api/notify/config|test|run` |
| 合规 | GDPR | `/ui/admin/gdpr` | admin | 删除客户数据（危险、需二次确认） | `/api/gdpr/delete` |
| 监控 | 系统状态 | `/ui/admin/system` | admin | 健康/版本/指标/队列/存储用量 | `/api/health`、`/api/info`、`/metrics`、**新增**队列/存储 |
| 构建运维 | 构建队列 | `/ui/admin/builds` | admin/op | 取消/重试/优先级/清理过期产物 | **新增** `/api/build/{id}/cancel|retry`、`/api/admin/storage*` |
| 密钥 | 密钥状态 | `/ui/admin/keys` | admin | 只读展示密钥路径/指纹/签名状态；轮换仍走 CLI | `doctor`（只读） |

#### 2.4.2 管理端新增接口（建议）

| 方法 | 路径 | 说明 | 约束 |
|---|---|---|---|
| GET | `/api/admin/sessions` | 活跃会话列表（用户/角色/创建时间/来源） | admin-only |
| POST | `/api/admin/sessions/{sid}/revoke` | 强制下线 | admin-only + 审计 |
| GET | `/api/admin/queue` | 队列/worker 状态（queued/building 数、并发） | admin-only |
| POST | `/api/build/{id}/cancel` | 取消排队或运行中的构建 | admin/op + 审计 |
| POST | `/api/build/{id}/retry` | 以原参数重试 | admin/op + 审计 |
| GET | `/api/admin/storage` | 存储用量、过期产物、可清理量 | admin-only |
| POST | `/api/admin/storage/cleanup` | 按保留策略清理产物 | admin-only + 审计 |
| GET | `/api/admin/keys` | 密钥/信任根只读状态 | admin-only，**不返回私钥内容** |
| GET/POST | `/api/tenant/users*` | 本租户用户列表/新建/改角色/禁用 | tenant_admin + 审计（禁 admin 角色） |
| POST | `/api/tenant/branding` | 本租户品牌定制 | tenant_admin + 审计 |
| GET | `/api/portal/quota` | 客户配额用量 | customer/key（仅自己） |

#### 2.4.3 危险操作防护（统一规范）

- **二次确认**：删除用户/租户、GDPR 删除、清理产物必须弹确认框。
- **输入名称确认**：删除租户/用户、GDPR 删除要求输入目标名称（防误点）。
- **不可逆默认关闭**：GDPR 删除默认不在 UI 直接执行；备份/恢复完全走 CLI/运维流程。
- **前后端双重校验**：admin 专用路由在 `server.py` 与 `webui.py` 各校验一次。
- **全量审计**：所有写操作记录 actor/ip/时间/目标/结果，进入现有 HMAC 审计链。
- **密钥零暴露**：后台只展示路径/公钥指纹/签名是否通过，绝不回传私钥或盐。

#### 2.4.4 管理台验收要点

- 五角色（admin/tenant_admin/operator/viewer/customer）导航与按钮按权限显隐，越权请求返回 403。
- `tenant_admin` 仅见本租户用户/品牌，跨租户请求 403。
- 中英切换后管理台无硬编码文案残留。
- 审计页可校验 HMAC 链并定位首条异常。
- 租户切换后，构建/签发/交付/审计均落到对应租户目录。
- 会话强制下线后原 cookie 立即失效。
- 队列/存储面板数据与 `/api/stats`、磁盘实际用量一致。

---

## 3. 关键流程与接口映射

| 步骤 | 前端动作 | 复用/新增 API |
|---|---|---|
| 上传初始化 | 选择 zip，声明大小/哈希 | `POST /api/upload/init` → `upload_id` |
| 上传分块 | 逐块发送，显示进度 | `POST /api/upload/{id}/{index}` |
| 上传完成 | 校验整包哈希 | `POST /api/upload/{id}/complete` |
| 扫描预览 | 不落构建，先看依赖/参数 | **新增** `POST /api/packplan/preview` |
| 提交构建 | 选定保护策略 | `POST /api/build`（`upload_id`） |
| 构建详情 | 状态/产物 | `GET /api/build/{id}` |
| 实时日志 | 流式追加 | **新增** `GET /api/build/{id}/events`（SSE） |
| 日志兜底 | 轮询 | `GET /api/build/{id}/log` |
| 下载产物 | 单文件/整包 | `GET /api/download/{id}/{fn}` |

**构建状态机**：`queued → building → done | failed`（台账 `status.json`）。
**诊断**：复用 `apelock/packdiag.py` 的诊断码，详情页给「原因 + 建议」。

---

## 4. 技术架构

### 4.1 前端（SSR + HTMX）

```
apelock/packaging/
├── webui.py              # 现有 SSR：抽布局/组件，保留兼容
├── ui/
│   ├── __init__.py       # 静态资源与模板辅助
│   ├── static/
│   │   ├── vendor/htmx.min.js   # vendored，离线
│   │   ├── app.css              # 设计令牌 + 组件样式
│   │   └── app.js               # API client / SSE / 上传进度
│   └── templates.py             # 页面片段与组件函数
```

- **交互**：HTMX（局部刷新 + SSE 扩展）+ 少量原生 JS；无需 Node 构建。
- **设计系统**：沿用现有深色主题（`webui.py:45-77`），抽象 CSS 变量
  （主色/背景/边框/状态色）、统一表格/表单/徽章/空态。
- **可访问性**：键盘导航、焦点态、`aria-*`、对比度。

### 4.2 后端最小改动

1. 静态资源托管：`/ui/static/*`（`Content-Type`、`ETag`/`Cache-Control`、防穿越）。
2. SSE 日志：`GET /api/build/{id}/events`（每连接一线程 + 心跳/超时；前端降级轮询）。
   **连接上限/心跳/空闲超时/超限 503 降级等工程约束见需求文档 §3.10**，P2 必须落地，
   否则 `ThreadingHTTPServer`（`server.py:6290`）会被长连接耗尽线程。
3. 扫描预览：`POST /api/packplan/preview`（`upload_id` 或文件 → `depscan` + `packmap`，不落构建）。
4. OpenAPI：从路由表生成 `docs/openapi.json`，前端/CI 复用。
5. CSRF：写请求统一带 `X-CSRF-Token`（复用 per-session 令牌）。
6. 分页/过滤：`/api/builds`、`/api/licenses`、`/api/deliveries` 增加 `page/limit/q/status`（向后兼容）。

### 4.3 安全

| 层面 | 措施 |
|---|---|
| XSS | 语言层默认转义（现有 `_e`），静态资源 CSP |
| CSRF | 写操作令牌；登录 double-submit cookie（已有） |
| 上传 | 大小/数量/类型限制、zip-slip 防护、路径穿越、临时目录清理 |
| 鉴权 | Cookie 会话 / `X-ApeLock-Token` / `X-ApeLock-Key` 三通道统一 |
| 限流 | 复用 `server.py` 的 `_RATE_LIMITS` / `_RATE_LIMITS_GET` |
| 审计 | 复用 `audit.jsonl` + HMAC 链 |

### 4.4 RBAC 矩阵（摘要）

| 能力 | admin | tenant_admin | operator | viewer | customer |
|---|---|---|---|---|---|
| 总览/构建列表 | ✓ 全部 | ✓ 本租户 | ✓ | ✓ | 仅自己 |
| 新建/提交构建 | ✓ | ✓ 本租户 | ✓ | — | 配额内 |
| 签发/吊销许可 | ✓ | ✓ 本租户 | ✓ | — | 续费 |
| 发版/交付 | ✓ | ✓ 本租户 | ✓ | — | 只读 |
| 客户/订单/套餐 | ✓ | ✓ 本租户 | ✓ | — | 只读自己 |
| 构建取消/重试/清理 | ✓ | ✓ 本租户 | ✓ | — | **仅本人失败构建重试，不可取消**（与需求 §5.3/§10 一致） |
| 用户 / 会话 | ✓ 全部 | 用户仅本租户；会话只读本租户 | — | — | — |
| 租户创建/禁用 | ✓ | — | — | — | — |
| 品牌 | ✓ 平台默认 | ✓ 本租户 | — | — | — |
| 法律 | ✓ | — | — | — | — |
| 审计 / 合规(GDPR) | ✓ | — | — | — | — |
| 备份 | API-only（无 UI） | — | — | — | — |
| 支付 / 通知 / 系统监控 / 密钥 | ✓ | — | — | — | — |
| 客户门户 | — | — | — | — | ✓ |

> 数据域：`admin` / `operator` 可跨租户（受当前租户上下文约束）；`tenant_admin` 仅本租户；
> `customer` 仅自己的记录。

---

## 5. 数据模型（复用现有落盘）

- 构建：`builds/<id>/{status.json, job.json, build.log, 产物}`。
- 许可/发版/交付/客户/订单/套餐/优惠券/令牌：`data/packaging/*.json`。
- 多租户：`data/packaging/tenants/<tid>/…`。
- 审计：`audit.jsonl` + `audit.head.json`（HMAC 链）。

前端不新增数据库；一切以现有 JSON 台账为准。

---

## 6. 分阶段路线图

| 阶段 | 范围 | 产出 | 验收 | 估时 |
|---|---|---|---|---|
| **P0 设计定稿** | IA/线框、设计令牌、API 契约、SSE/上传协议、中英文案表初稿 | 本文档 + 需求文档 + 原型（线框/原型图） | 页面/路由/接口映射评审通过 | 2–3 人日 |
| **P0.5 租户角色改造（新增前置）** | `ROLES` 加 `tenant_admin`、`users.json` 加 `tenant_id`/`lang`、会话携带租户、GEN-TENANT-01~06、现有 63 端点鉴权核对 | 角色模型 + 租户绑定代码 | `tenant_admin` 可创建并绑定租户；跨租户 403；单租户模式不创建该角色 | 3–5 |
| **P1 骨架** | 布局/导航（含管理台入口）/登录/总览、静态托管、API client、CSRF、**i18n 框架**（角色模型依赖 P0.5） | 可登录可看板 | 登录/登出/角色视图/总览数据正确 | 5–6 |
| **P2 打包向导** | 上传、扫描预览、参数/保护、提交、详情、SSE、诊断；含 upload_id 绑定/TTL、SSE 连接上限 | 端到端零门槛打包 | 样例项目「上传→下载」跑通；失败有诊断码；SSE 超限降级轮询 | 7–9 |
| **P3 许可/发版/交付** | 三页 + 交互 | 商业化闭环 | 签发→交付→下载闭环；权限正确 | 4–5 |
| **P4 商业运营** | 客户/订单/套餐/优惠券/发票/报表 | 运营页组 | CRUD、导出、邮件通过 | 5–6 |
| **P5 管理台** | 用户/会话/租户/品牌/法律/审计/支付/通知/GDPR/监控/构建运维/密钥（**无备份入口**）+ `/ui/users` 302 迁移 | 管理台页组 | 越权 403、审计链校验、租户隔离、危险操作确认、旧路径 302 | 8–10 |
| **P5b 客户平台** | 门户 + **自助构建** + 许可/交付/订单/配额/API Key/账号 | 客户平台 | 自助构建闭环、配额/限流、租户隔离 | 6–8 |
| **P6 打磨** | E2E/契约测试、性能、可访问性、文档、双语校对 | 发布候选 | 冒烟+回归全绿 | 4–5 |

合计约 **44–57 人日**（较 v0.2 的 39–50 上调，增量来自 P0.5 租户角色改造、P2 SSE/upload 加固、
P5 迁移与双角色页）。每阶段保持 `/ui/` 可用，增量替换、可回滚。
**P0.5 为开工前置**，不可与 P1 并行。

---

## 7. P1 详细任务（骨架）

| # | 文件 | 变更 |
|---|---|---|
| 1 | `apelock/packaging/ui/__init__.py` | 新增：静态目录定位、资源版本号 |
| 2 | `apelock/packaging/ui/static/app.css` | 新增：设计令牌 + 组件样式 |
| 3 | `apelock/packaging/ui/static/vendor/htmx.min.js` | 新增：vendored HTMX |
| 4 | `apelock/packaging/ui/static/app.js` | 新增：API client、CSRF 注入、表单增强 |
| 5 | `apelock/packaging/webui.py` | 抽 `_layout()`；导航/主题切换/语言切换；引入静态资源 |
| 6 | `apelock/packaging/i18n.py` | 新增：`zh-CN`/`en-US` 文案目录与取词函数、`apeui_lang` Cookie |
| 7 | `apelock/packaging/accounts.py` | **角色改造已在 P0.5 完成**；P1 仅验证 `tenant_admin` 角色视图与会话租户字段正确渲染，不重复实现 |
| 8 | `apelock/packaging/server.py` | `/ui/static/*` 托管 + 安全头（CSP/`X-Content-Type-Options`） |
| 9 | `tests/test_vNNNN_webui_static.py` | 静态托管、鉴权、CSRF、总览渲染、中英切换、tenant_admin 403 |

**验收**：登录后总览可用；静态资源 200 且有缓存头；未登录访问 `/ui/` 跳登录；CSP 不阻断页面。

---

## 8. P2 详细任务（打包向导 + 构建详情）

| # | 文件 | 变更 |
|---|---|---|
| 1 | `apelock/packaging/server.py` | 新增 `POST /api/packplan/preview`（upload_id → `depscan`/`packmap`，不落构建） |
| 2 | `apelock/packaging/server.py` | 新增 `GET /api/build/{id}/events`（SSE，心跳/超时） |
| 3 | `apelock/packaging/server.py` | `/api/builds` 增加 `page/limit/q/status`（兼容默认） |
| 4 | `apelock/packaging/webui.py` | `/ui/new` 五步向导；`/ui/build/{id}` 依赖卡片/诊断/SSE 日志 |
| 5 | `apelock/packaging/ui/static/app.js` / `wizard.js` | 分块上传进度、SSE 订阅、失败重试（实际新增独立 `wizard.js`，不动旧页面脚本） |
| 6 | `tests/test_vNNNN_webui_wizard.py` | 预览契约、上传校验、SSE 冒烟、向导渲染 |

**实施状态（v1.11.77 P2，2026-12-11）**：

- `POST /api/packplan/preview`、`GET /api/build/{id}/events`、`/api/builds`
  分页均已接入 `server.py`；具体逻辑在 `packplan_preview.py`、`build_events.py`、
  `buildquery.py`，巨型文件只保留路由与鉴权胶水。
- 向导/详情渲染在 `wizard.py`，前端交互在 `ui/static/wizard.js`；SSE 槽位满额
  返回 503，前端自动降级 `/api/build/{id}/log?live=1` 轮询。
- GEN-UPLOAD-05/06：`uploads.py` 增加 owner/customer 绑定与 TTL 清理；
  重试优先复用 `upload_ref` 并复现原 `requirements`，源码已脱敏时提示重新上传。
- 无 JS 环境在向导页显示 `<noscript>` 指引（改用 CLI/REST），避免“按钮无反应”。
- 回归：`tests/test_v11177_webui_wizard.py` 31 项；与 P1/打包/上传/SSE 相关的
  定向回归 343 项通过（skipped=16）。

**验收**：
- 用最小样例工程完成「上传 → 扫描 → 参数 → 提交 → 详情 → 下载」。
- 构建失败时详情页显示诊断码与建议，且可重试。
- SSE 不可用时自动降级轮询，功能不受影响。

---

## 8.5 P5 管理台详细任务

| # | 文件 | 变更 |
|---|---|---|
| 1 | `apelock/packaging/webui.py` | 新增 `/ui/admin/*`：users/sessions/tenants/branding/legal/audit/payment/notify/gdpr/system/builds/keys（**无 backup**）；旧路径 302（路由层实现，非反代）：`GET|POST /ui/users`→`/ui/admin/users`、`/ui/users/manage`→`/ui/admin/users/manage`，保留一个版本，重定向本身不写审计 |
| 2 | `apelock/packaging/server.py` | 新增 `/api/admin/sessions*`、`/api/admin/queue`、`/api/build/{id}/cancel|retry`、`/api/admin/storage*`、`/api/admin/keys`、`/api/tenant/users*`、`/api/tenant/branding`；admin/tenant_admin 作用域 + 审计 |
| 3 | `apelock/packaging/accounts.py` | `SessionStore` 补 `list`；用户删除联动 `drop_user`（已有）；`tenant_admin` 强制本租户 |
| 4 | `apelock/packaging/ui/static/app.js` | 危险操作二次确认/输入名称确认、异步任务轮询/SSE |
| 5 | `apelock/packaging/i18n.py` | 管理台全部文案走 `zh-CN`/`en-US` 目录，无硬编码 |
| 6 | `tests/test_vNNNN_webui_admin.py` | 权限矩阵、越权 403、审计链校验、租户切换、危险操作确认、会话吊销、双语渲染 |

**验收**：
- admin 可见全部管理菜单；tenant_admin 仅见用户/品牌且限本租户；operator/viewer/customer 不可见，直连 URL 也返回 403。
- 中英切换后管理台无硬编码文案残留。
- 删除用户后其会话立即失效；强制下线后原 cookie 失效。
- 审计页可校验 HMAC 链，损坏时定位首条异常。
- 取消/重试构建状态正确流转且写审计。
- 存储清理按保留策略执行，不误删在用构建。

---

## 9. 测试与交付

- **契约测试**：现有 `unittest` 覆盖 API；新增 OpenAPI 快照（含每个端点的鉴权列核对结果）。
- **UI 冒烟**：断言关键页面 HTML/状态为**必需**；Playwright E2E 为 **CI 可选**（仅 CI 拉 Node/浏览器，不进产品依赖、不违反零 Node 路线）。
- **lint**：`ruff` 为 CI 必需（本机未安装不放宽门禁）；i18n 增加"键集合一致 + 无硬编码中文"扫描。
- **安全回归**：XSS/CSRF/穿越/限流/上传。
- **部署**：随 `apelock center` 托管；生产建议 Nginx 反代 + TLS + `--trusted-proxy`；
  Docker 复用 `Dockerfile.center`。

---

## 10. 主要风险

1. `server.py` 体积大（~303 KB）——新增路由按现有 `_api_*` 约定集中放置，避免散落。
2. SSE 与 `ThreadingHTTPServer`——需连接上限/心跳/超时，防线程耗尽；保留轮询降级。
3. 多租户下载——前端必须正确携带 `?tenant=`（`webui.py:34-42` 已有教训）。
4. 零依赖 vs 现代前端——默认 HTMX 规避 Node；若改 SPA 需引入构建流水线。
5. 大项目上传——分块、断点、清理策略在 P2 定死。

---

## 11. 变更记录

| 版本 | 日期 | 说明 |
|---|---|---|
| v0.1 | 2026-12-09 | 初稿：确立 SSR + HTMX、原地升级 `/ui/`、首期打包向导 |
| v0.2 | 2026-12-09 | 纳入管理台（用户/会话/租户/品牌/法律/审计/备份/支付/通知/GDPR/监控/构建运维/密钥），补接口与权限矩阵 |
| v0.3 | 2026-12-09 | 同步 v1.1 决策：客户自助构建、无备份入口、`tenant_admin`、中英双语 |
| v0.4 | 2026-12-10 | 按 `docs/REVIEW_WEBUI_REQUIREMENTS_20261210.md` 修正：端点数 54→63、明确 `tenant_admin` 未实现并新增 P0.5 前置阶段、RBAC 矩阵 customer 重试口径对齐需求、302 迁移规则细化、SSE 约束引用需求 §3.10、测试策略与工期重估（44–57 人日） |
| v0.5 | 2026-12-10 | P1 骨架落地（v1.11.77）：i18n/静态资源/布局/管理台入口/`tenant_admin`/静态托管；**`tenant_admin` 已由 P1 实现**，v0.4 中「未实现」的表述以本行为准 |

---

## 12. P1 实施记录（v1.11.77）

| 项 | 落地文件 | 说明 |
|---|---|---|
| i18n 目录 | `apelock/packaging/i18n.py` | `zh-CN`/`en-US` 双语目录、`apeui_lang` Cookie、`Accept-Language` 回退 |
| 静态资源 | `apelock/packaging/ui/` | `app.css`、`app.js`、vendored `htmx.min.js`；`asset()` 带 mtime 版本号 |
| 静态托管 | `server.py` | `/ui/static/*` 白名单 + 目录穿越/软链拒绝 + 一年 immutable 缓存 |
| 布局/导航 | `webui.py` | `_page()` 统一 chrome：语言切换、角色导航、CSRF meta、静态资源引用 |
| 管理台入口 | `webui.py` | `/ui/admin` 按角色显示卡片；`/ui/admin/users` 复用用户页；P5 模块占位页 |
| 角色模型 | `accounts.py` | 新增 `tenant_admin`；用户/会话携带 `tenant_id`；租户管理员禁建 admin |
| 测试 | `tests/test_v11177_webui_skeleton.py` | 24 项：i18n/静态/HTTP/角色/语言/CSRF/租户绑定/跨租户隔离 |

**P1 验收对照**

- 登录后总览可用：`GET /ui/` 200，中英切换生效。
- 静态资源 200 + 缓存头：真实 HTTP 断言 `text/css`、`immutable`、`nosniff`。
- 未登录访问 `/ui/` → 303 `/ui/login`。
- CSP 不阻断页面：静态资源均为 `'self'`；保留现有内联策略。
- `tenant_admin` 可管本租户用户/品牌；平台模块 403；operator 不可进管理台。
- 租户隔离：`tenant_admin` 的用户列表按 `tenant_id` 过滤，跨租户账户不可
  禁用/删除/重置口令；客户/订单/交付/报表等平台级页面直接 403。
- 写权限拆分：`_is_writer`（admin/tenant_admin/operator，可提交表单）与
  `_is_staff`（admin/operator，平台级客户/订单/交付）分离，避免租户管理员
  误触全局写操作。
