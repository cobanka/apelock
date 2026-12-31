# ApeLock 本地桌面 Packaging Center 工作区（P6 / M5）

> 状态：已落地（`platform.packaging-center-desktop` = `verified`）
> 决策依据：`docs/ADR_V2_ARCHITECTURE.md`（ADR-006 / D-A7）、
> `docs/V2_ARCHITECTURE_GAP_ANALYSIS.md`（D-A1 / D-A3 / D-A7）
> 单一真源：`apelock/capabilities.py`、`docs/CAPABILITIES.md`
> 代码入口：`apelock/desktop/`、`apelock/cli_pkg/_desktop_cmd.py`
> 回归：`tests/test_p6_desktop.py`

## 1. 定位与边界

桌面工作区是 **V2.0 基线定义的本地 Packaging Center**：一个本地进程提供的
Web 视图（浏览器打开 `http://127.0.0.1:<随机端口>/?token=...`），不是新的
引擎或第二套业务实现。

- **只是 Service Host 的客户端**：页面所有业务调用经 `POST /api/rpc` →
  `DesktopBridge` → `RpcClient` → Service Host JSON-RPC；权限、R3/R4 审批、
  审计脱敏、事件、工作流持久化全部由 Host 执行。
- **不引入 Electron / Node 构建链**：页面为仓库内静态 HTML/CSS/JS
  （`apelock/desktop/ui/`），零外链、零第三方依赖、无 localStorage 凭据。
- **不内嵌引擎/业务规则**：`apelock/desktop/` 不导入 `packer`/`deliver`/
  `license` 等业务引擎，也不直接读写 Host SQLite 或工作区文件。
- **与现有 Web 打包分发中心共存不合并**（D-A1）：`apelock/packaging/`
  （多租户 SaaS 运营台）保持独立；`gui.py` / `webui.py` 保留为旧工具，
  不改造、不删除。

## 2. 快速开始（CLI）

```bash
# 启动（默认后台守护 + 自动打开浏览器；--no-open 关闭）
apelock desktop start --workspace . --role developer --no-open

# 查看状态与访问 URL（--json 机器可读；Host 不可用时返回非 0）
apelock desktop status --home ~/.apelock --json

# 优雅停止（幂等）
apelock desktop stop
```

| 子命令 | 关键选项 | 说明 |
|---|---|---|
| `desktop start` | `--home DIR --host-home DIR --workspace DIR --role {viewer,developer,release_manager,administrator} --principal-id ID --port N --foreground --no-open --timeout S --json` | 默认后台拉起 `python -m apelock.desktop`；`--foreground` 前台运行 Ctrl+C 停止 |
| `desktop status` | `--home DIR --json` | 读状态文件并向工作区查询 `/api/desktop/info`；状态 `running / host_unavailable / unresponsive / stopped` |
| `desktop stop` | `--home DIR --timeout S` | 调用 `/api/desktop/shutdown` 并等待状态文件清除 |

环境变量：

| 变量 | 作用 |
|---|---|
| `APELOCK_DESKTOP_HOME` | 桌面工作区状态目录（默认回落 `APELOCK_HOST_HOME`，再回落 `~/.apelock`） |
| `APELOCK_HOST_HOME` | Service Host 状态目录（默认与桌面 home 相同） |
| `APELOCK_DESKTOP_ROLE` | `--role` 缺省时的默认角色（非法角色退出码 2） |
| `APELOCK_DESKTOP_NO_OPEN=1` | 与 `--no-open` 等价，不自动打开浏览器 |

状态文件：`<home>/desktop_workspace.json`（0600），字段含 `pid / host /
port / token / role / principal_id / workspace / home / host_home /
started_at / version / protocol / api_version / schema_version`。

## 3. 架构与数据流

```text
浏览器工作台（ui/index.html + app.js + app.css）
        │  X-ApeLock-Desktop-Token + JSON POST /api/rpc
        ▼
DesktopWorkspace（127.0.0.1 随机端口，Host/Origin 校验，静态白名单）
        │  DesktopBridge.rpc（方法白名单 + 错误信封/hint）
        ▼
RpcClient（session.handshake，principal_type=desktop，client=apelock-desktop）
        │  JSON-RPC 2.0（Host token + session）
        ▼
Service Host：RBAC → R3/R4 审批 Gate → 八大 Service / Workflow / Audit / Events
```

### 3.1 桥接白名单（`apelock/desktop/bridge.py`）

| 类别 | 方法 |
|---|---|
| 精确允许 | `system.health` `system.info` `session.info` `service.list` `capability.list` `event.list` `event.subscribe` `audit.list` |
| 前缀允许 | `project.` `protect.` `build.` `license.` `asset.` `runtime.` `deliver.` `doctor.` `workflow.` `profile.` `preflight.` `artifact.` `approval.` |
| 明确禁止 | `host.shutdown` `cli.run` `session.handshake`（Host 生命周期/递归 CLI/会话握手只能由 CLI·脚本显式发起） |

非白名单方法在工作区 HTTP 层返回 **403 `METHOD_NOT_ALLOWED`**；即使直接调用
`DesktopBridge.rpc()` 也会被拒绝（`ok=false` 信封），不触达 Host。

### 3.2 错误信封与审批提示

`error_envelope(err, role)` 统一输出 `{ok:false,error:{code,message,
details,retryable,trace_id}}`，并附加可操作提示：

| 错误码 | 附加字段 / 提示 |
|---|---|
| `APPROVAL_REQUIRED` | `approval_required=true`，`hint` 指向 `approval.request` 与 `_meta.approval_id` |
| `CONFIRMATION_REQUIRED` | `confirmation_required=true`，`hint` 说明 R4 需 Administrator + `_meta.confirm=true` |
| `APPROVAL_INVALID` | `hint` 说明审批单须已通过、方法与调用方一致 |
| `PERMISSION_DENIED` | `hint` 指出当前角色与“启动时固定、页面不可提权” |

## 4. 安全边界（`apelock/desktop/workspace.py`）

| 项 | 实现 |
|---|---|
| 监听地址 | 仅 loopback（`127.0.0.1` / `::1` / `localhost`），其他地址构造即 `ValueError`；默认端口 0（随机） |
| 访问令牌 | 每次启动 `secrets.token_hex(32)`（256-bit）；状态文件 0600 写入；`hmac.compare_digest` 常量时间比较 |
| 令牌携带 | 页面引导 `GET /?token=...`；`/static/*` 支持 `?token=` 或 header；`/api/*` **必须** header `X-ApeLock-Desktop-Token` |
| 来源校验 | 校验 `Host` 头（仅 `127.0.0.1:<port>` / `localhost:<port>`）与 `Origin` 头，防 DNS rebinding / 跨站调用，违规 403 |
| 静态资源 | 仅白名单 `app.js` / `app.css`（含 `..`、`/`、隐藏名一律 404），无目录列举 |
| 请求体 | `POST` 上限 2 MiB，非 JSON/非对象/非法 `params·meta` 返回 400；超限 413 |
| 角色固定 | 角色只在 `desktop start --role` 指定并写入状态；页面请求中的 `role` 字段被忽略，不能切换/提权 |
| 响应头 | `Cache-Control: no-store`、`X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY` |
| 凭据存储 | 页面不使用 localStorage/sessionStorage/cookie；token 仅注入启动页配置并在内存中使用 |

## 5. HTTP 端点

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/`（`?token=` 或 header） | 注入 `__APELOCK_DESKTOP_CONFIG__`（token/role/workspace/home/versions）的工作台页面 |
| GET | `/static/app.js`、`/static/app.css` | 白名单静态资源（需令牌） |
| GET | `/api/desktop/info` | 桌面信息 + Host 健康 + `system.info` + principal/session |
| GET | `/api/desktop/methods` | 白名单内的可调用方法清单（名称/权限/风险/说明） |
| GET | `/api/desktop/overview` | 总览聚合：Host、工作流、审批、审计、能力（分区失败不拖垮整页） |
| GET | `/api/desktop/report[?workflow_id=]` | 导出报告 JSON（见 §7） |
| POST | `/api/rpc` | `{method,params?,meta?}` → 白名单 `DesktopBridge.rpc`，返回 `{ok,result}` 或错误信封 |
| POST | `/api/desktop/shutdown` | 延迟优雅停止工作区进程（仅 CLI stop / 状态清理用） |

## 6. 工作台界面（`apelock/desktop/ui/`）

- **向导模式**：5 步「项目 → 检测 → 保护/Profile → 工作流 → 交付与报告」，
  逐步调用 `project.inspect`、`profile.list`/`preflight.check`、
  `protect.capabilities`/`profile.create`、`workflow.create(run=true)` 并
  轮询 `workflow.get`、`deliver.plan`/`approval.request`/`deliver.create`/
  `deliver.verify`/`artifact.verify`，支持取消/重试/恢复与报告导出。
- **高级模式**：项目/检测/保护/构建/任务/Profile/资源/Runtime/许可/交付/
  诊断/原始调用 12 个中心；R3/R4 操作表单内置「申请审批」自动回填
  `approval_id`，R4 另显式勾选二次确认（`confirm`）。
- **任务中心**：工作流列表/详情/事件、运行/取消/重试/恢复、产物校验与
  报告 JSON 导出。
- **总览**：Host 健康、角色/主体/工作区、工作流/审批/审计/能力摘要。

## 7. 报告导出格式

`DesktopBridge.report(workflow_id="")` / `GET /api/desktop/report`：

- `kind = "desktop_workspace_report"`、`schema_version = 1`、`generated_at`；
- 基础：`desktop`（protocol/role/principal_id/workspace/host_home）、
  `host`（健康 + system.info 摘要）、`principal`；
- 无 `workflow_id`：附 `overview`（同 `/api/desktop/overview`）；
- 有 `workflow_id`：`workflow`、`events`、`artifacts`，以及
  `audits`（按 `workflow_id` 从 Host 审计记录的 `workflow_id` 字段过滤，
  `audit_scope="filtered_by_workflow_id"`）；当前角色无 `audit.read`
  （如 developer/viewer）时 `audits=[]` 且带 `audits_error`。

## 8. 角色与审批闭环

| 角色 | 工作台能力（经 Host 权限矩阵） |
|---|---|
| viewer | 项目查看/预检/能力/健康/验证类只读；写操作与审批被 `PERMISSION_DENIED`（无 `audit.read`） |
| developer | 项目/保护/构建/资源/工作流；无交付/许可签发/吊销/审计 |
| release_manager | 增加 `deliver.create`（R3，需审批）/交付审计/`audit.read`；可审批 R3 |
| administrator | 增加 `license.issue`（R3）/`license.revoke`（R4）/`license.keygen`（R4）；可审批 R3/R4 |

R3 交付示例：`deliver.create` 无审批 → `APPROVAL_REQUIRED`；`approval.request`
申请 → 另一主体 `approval.decide` 通过 → 携带 `_meta.approval_id` 执行。
R4 吊销另需 Administrator 执行且 `_meta.confirm=true`，否则
`CONFIRMATION_REQUIRED`。审批单要求 `requested_by` 与审批人/执行人
职责分离；审计参数由 Host 脱敏（许可证全文/私钥 PEM 不入明文）。

## 9. 能力与证据

- 能力项：`platform.packaging-center-desktop` 从 `planned` 转为 `verified`
  （`docs/CAPABILITIES.md`、`apelock/capabilities.py` 同步，plan 仅剩
  `platform.ide-vscode` / `platform.ide-pycharm`）。
- 证据路径：`apelock/desktop/workspace.py`、`apelock/desktop/bridge.py`、
  `apelock/desktop/ui/index.html`、`apelock/desktop/ui/app.js`、
  `apelock/cli_pkg/_desktop_cmd.py`、`tests/test_p6_desktop.py`。
- 回归覆盖：白名单/错误信封、生命周期（loopback/令牌/0600/幂等 stop）、
  HTTP 安全（令牌/Host/Origin/路径穿越/2MiB/403 白名单）、经 `/api/rpc`
  真调 Host（项目/预检/Profile/工作流幂等与事件/产物校验/报告/角色拒绝/
  R3 交付审批/R4 许可确认与审计脱敏）、CLI 解析与后台守护启停、UI 静态
  文件与零外链检查。

## 10. 已知边界

- 仅 loopback HTTP（不是远程服务，不提供 TLS；远程接入需另行安全评审）。
- 仅作为 Host 客户端：Host 未运行且无法自动拉起时，状态显示
  `host_unavailable`；不内嵌任何保护/构建/许可引擎。
- 角色在启动时固定，切换角色需 `desktop stop` 后以新 `--role` 重启。
- 状态文件仅以 0600 保护（依赖本机账户与文件权限），不是加密保险箱。
- 页面零构建、功能覆盖八大 Service 的主要工作台流程；IDE 插件（M6/P7）
  与 `export_schemas()` 客户端生成仍待启动。
- 与旧 Web 打包分发中心、`gui.py`、`webui.py` 共存，不合并、不替代。
