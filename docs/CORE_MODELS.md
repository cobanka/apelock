# ApeLock V2.0 Core 数据模型与 Context 契约

> 状态：P1（WP-1.1 / WP-1.2）已落地并冻结
> 实现：`apelock/core_v2/models.py`、`apelock/core_v2/schemas.py`、`apelock/context.py`
> 契约测试：`tests/test_p1_core.py`、`tests/test_context.py`
> 相关决策：`docs/ADR_V2_ARCHITECTURE.md`（ADR-003 / ADR-010 / D-A3 / D-A4 / D-A5 / D-A9）

本文是 Service API 共用数据模型的单一口径：ID、状态枚举、错误码、结果包装、
任务/产物/报告/工作流/配置档模型，以及编排层 9 个 Context 的字段映射。
字段/枚举的任何变更必须同步 `apelock/core_v2/models.py`、
`apelock/core_v2/schemas.py`（见 `docs/CORE_SCHEMA.md`）、`apelock/context.py` 与
对应契约测试，不得只改一边。

---

## 1. 版本常量

| 常量 | 值 | 含义 |
|---|---|---|
| `API_VERSION` | `2.0` | Service API 版本（`session.handshake` 协商字段 `api_version`） |
| `SUPPORTED_API_VERSIONS` | `("2.0",)` | 当前 Host 接受的 API 版本集合 |
| `PROTOCOL_VERSION` | `2.0.0` | RPC 协议版本（`protocol_version` 需以 `2.` 开头） |
| `SCHEMA_VERSION` | `1.0` | JSON Schema 契约版本（`export_schemas()` 输出，独立于数据库 schema 版本） |

版本不兼容由 `schemas.negotiate_api_version()` 返回 `(False, 原因)`，Host 映射为
`VERSION_INCOMPATIBLE`（JSON-RPC `-32010`）。破坏性字段变更必须提升
`API_VERSION` / `SCHEMA_VERSION` 并保留旧版本兼容分支，不得原地改语义。

---

## 2. ID 规则

`ID_PREFIXES` 固定前缀，主体为 16 位小写 hex（`secrets.token_hex(8)`），
正则 `^[a-z]{2,4}_[0-9a-f]{16}$`。`new_id(kind)` 生成；`is_valid_id(kind, value)`
校验；`validate_id(kind, value, field=None)` 非法抛 `ValueError`；
`new_trace_id()` 等价 `new_id("trace")`。

| 类型 `kind` | 前缀 | 示例 |
|---|---|---|
| `project` | `prj` | `prj_0123456789abcdef` |
| `profile` | `prf` | `prf_...` |
| `workflow` | `wf` | `wf_...` |
| `task` | `tsk` | `tsk_...` |
| `artifact` | `art` | `art_...` |
| `trace` | `trc` | `trc_...` |
| `session` | `ses` | `ses_...` |
| `event` | `evt` | `evt_...` |
| `audit` | `aud` | `aud_...` |
| `report` | `rpt` | `rpt_...` |
| `approval` | `apr` | `apr_...` |
| `delivery` | `dlv` | `dlv_...` |

`utc_now()` 统一输出 UTC ISO-8601 秒精度（`YYYY-MM-DDTHH:MM:SSZ`）。

---

## 3. 状态与枚举

| 常量 | 取值 | 说明 |
|---|---|---|
| `WORKFLOW_STATUSES` | `created, validating, ready, running, waiting_approval, succeeded, failed, partial_failed, canceled` | 工作流权威状态（D-A4） |
| `TERMINAL_WORKFLOW_STATUSES` | `succeeded, failed, partial_failed, canceled` | 终态不可再迁移 |
| `TASK_STATUSES` | `queued, running, succeeded, failed, skipped, canceled, interrupted` | `interrupted` 用于崩溃恢复标记 |
| `ARTIFACT_STATUSES` | `registered, verified, failed, superseded` | 产物登记状态 |
| `RISK_LEVELS` | `R0, R1, R2, R3, R4` | R0 只读 → R4 不可逆（R3/R4 需审批） |
| `SEVERITIES` | `error, warning, info` | `ValidationIssue.severity` |
| `PRINCIPAL_TYPES` | `user, cli, mcp, agent, service, system` | 调用主体类型 |
| `ROLES` | `viewer, developer, release_manager, administrator` | 基线四角色（权限矩阵见 `docs/CAPABILITIES.md` §3） |

工作流状态迁移表与任务状态机实现在 `apelock/service_host/workflow.py`，
说明见 `docs/SERVICE_HOST.md`。

---

## 4. 错误码

`ServiceError` 为面向 Service API 的结构化异常：`code` / `message` / `details` /
`retryable` / `trace_id`，`to_dict()` 输出同构 JSON。Host 将其映射为 JSON-RPC
错误对象的 `data` 字段（映射表见 `docs/SERVICE_HOST.md` §4）。

| 错误码常量 | 值 | 典型语义 |
|---|---|---|
| `E_INVALID_PARAMS` | `INVALID_PARAMS` | 参数缺失/类型非法/Schema 校验失败 |
| `E_PERMISSION_DENIED` | `PERMISSION_DENIED` | 角色缺权限 / 职责分离 / R4 非管理员 |
| `E_APPROVAL_REQUIRED` | `APPROVAL_REQUIRED` | R3/R4 缺 `_meta.approval_id` |
| `E_APPROVAL_INVALID` | `APPROVAL_INVALID` | 审批单不存在/未通过/方法或主体不匹配 |
| `E_CONFIRMATION_REQUIRED` | `CONFIRMATION_REQUIRED` | R4 缺 `_meta.confirm=true` |
| `E_INVALID_TRANSITION` | `INVALID_TRANSITION` | 工作流非法状态迁移 / CAS 冲突 |
| `E_NOT_FOUND` | `NOT_FOUND` | 项目/Profile/工作流/产物等不存在 |
| `E_CONFLICT` | `CONFLICT` | 资源已存在/状态冲突 |
| `E_IDEMPOTENCY_CONFLICT` | `IDEMPOTENCY_CONFLICT` | 同幂等键不同参数 |
| `E_VERSION_INCOMPATIBLE` | `VERSION_INCOMPATIBLE` | api/protocol 版本不兼容 |
| `E_CANCELED` | `CANCELED` | 操作被取消 |
| `E_INTERNAL` | `INTERNAL_ERROR` | 未分类内部错误 |
| `E_UNAUTHENTICATED` | `UNAUTHENTICATED` | 缺会话或会话失效 |
| `E_NOT_SUPPORTED` | `NOT_SUPPORTED` | 平台/环境不支持 |
| `E_APPROVAL_INVALID` 之外，业务层另有：`PROTECT_FAILED`、`BUILD_FAILED`、`TIMEOUT`、`PREFLIGHT_FAILED` 等 | — | 由具体 Service 在失败时抛出，Host 映射 `-32000` |

所有模型与 Context 兼容 Python 3.6+（普通类 + `__slots__`，不使用 dataclasses /
f-string）。

---

## 5. 数据模型

| 模型 | 关键字段（`to_dict()` 同构） | 说明 |
|---|---|---|
| `ServiceError` | `code, message, details, retryable, trace_id` | 结构化错误，`retryable=True` 表示可重试 |
| `Result` | `ok, data, error, trace_id` | 构造约束：`ok=True` 不能带 `error`；`ok=False` 必须带 `ServiceError`；提供 `Result.success(data, trace_id)` / `Result.failure(error, trace_id)` |
| `ValidationIssue` | `code, severity, message, path, source, hint` | 统一预检/Profile 校验/Schema 诊断输出；`severity` 必须在 `SEVERITIES` |
| `Report` | `report_id, kind, status, summary, issues, artifacts, workflow_id, task_id, trace_id, created_at, data` | `kind` 示例：`preflight` / `doctor`；`report_id` 自动生成 `rpt_*` |
| `TaskInfo` | `task_id, workflow_id, stage, status, attempt, order_index, created_at, updated_at, data` | 阶段任务；`attempt` 从 1 递增（重试/恢复） |
| `TaskEvent` | `event_id, type, task_id, workflow_id, trace_id, ts, data` | 模型级任务事件（运行期事件走 `EventDispatcher` 游标） |
| `ArtifactInfo` | `artifact_id, kind, path, sha256, size, status, workflow_id, task_id, build_id, profile_id, verified, created_at, data` | 产物登记；大文件留在文件系统，库内只记路径与 SHA-256 |
| `WorkflowInfo` | `workflow_id, project_id, profile_id, status, trace_id, created_at, updated_at, data` | `status ∈ WORKFLOW_STATUSES` |
| `ProfileInfo` | `profile_id, name, schema_version, data, created_at, updated_at` | PackagingProfile；`data` 只允许 6 个分区与引用型密钥（见 §6.2 说明与 `app_services.py`） |

构造示例：

```python
from apelock.core_v2.models import (
    Result, Report, ValidationIssue, TaskInfo, WorkflowInfo, new_id)

wf = WorkflowInfo(status="created", project_id=new_id("project"))
task = TaskInfo(wf.workflow_id, stage="preflight", order_index=0)
rep = Report(kind="preflight", status="ok", issues=[
    ValidationIssue("CONFIG_MISSING", "缺少 apelock.toml", severity="warning",
                    source="preflight")])
ok = Result.success({"workflow_id": wf.workflow_id})
```

---

## 6. 编排层 Context（9 个）

实现位于 `apelock/context.py`，用于 8 核心命令与编排层共用数据结构（每个
Service 只接受一个 Context）。字段集合由 `__slots__` 冻结，拼写错误立即暴露。

### 6.1 字段映射表（P1 对齐后）

| Context | 字段 | 说明 |
|---|---|---|
| `ProjectContext` | `root, name, entry, config, modules, risks, project_id, config_path, python_version` | 项目根/入口/生效配置（`config_v2.load_config()` 结果）/扫描结果 |
| `ProtectionContext(ProjectContext)` | `level, profile, plan, policies` | 保护等级 L1–L5、配置档、保护计划与模块策略 |
| `BuildContext(ProtectionContext)` | `target, output_dir, stage, artifacts, logger, build_id, target_platform, target_arch, build_mode, profile_id, runtime` | 构建目标/阶段/产物/运行环境；`profile_id` 指 PackagingProfile |
| `LicenseContext` | `product, customer, keys, license_files, product_id, license_type, machine_limit, expiry_policy, feature_permissions, key_reference` | 授权上下文；`keys` 每个值与 `key_reference` 只收引用（见下） |
| `AssetContext` | `bundles, crypto, asset_set_id, source_roots, include, exclude, encryption_profile, binding_policy` | 资源打包上下文；`crypto.outer_key` / `crypto.code_seed` 只收引用 |
| `RuntimeContext` | `runtime_id, runtime_type, target_platform, target_arch, abi, version, capabilities` | 运行时/ABI/平台/版本/能力（P1 新增；`runtime_id` 未传时默认用 `new_id("profile")` 生成，传入值原样保留） |
| `DeliveryContext(BuildContext)` | `abx, manifest, signatures, delivery_id, format, manifest_policy, signing_key_ref, output_path, verification_policy` | 交付格式/清单/签名密钥引用/验证策略 |
| `UserContext` | `principal_id, principal_type, roles, permissions, session_id, scope` | 调用主体、角色/权限、会话（P1 新增；Host `Principal` 映射来源） |
| `TaskContext` | `task_id, workflow_id, stage, attempt, cancel_token_ref, trace_id` | 任务执行上下文（P1 新增；与 `TaskInfo`/Host `trace_id` 对齐） |

> 说明：`ProjectContext` 及子类构造函数对 `root`/`output_dir` 做绝对路径化；
> `LicenseContext`/`DeliveryContext` 等引用字段由 `tests/test_context.py` 锁定只收
> `file:` / `env:` / `kms:` 引用。

### 6.2 硬约束（测试锁定）

1. **一 Service 一 Context**：调用方通过构造 Context 传参，不直接传十几个散参。
2. **两种入口**：独立调用（直接构造 Context）与工作流调用（上层/工作流填充
   `TaskContext` 等字段）。
3. **只承载引用**：`key_ref`、`signing_key_ref` 等字段禁止 PEM 字面量
   （含 `-----BEGIN`）与 64 位 hex 裸密钥，只允许 `file:` / `env:` / `kms:`
   引用；违规抛 `ContextError`（`ValueError` 子类）。
4. **字段契约冻结**：修改字段必须同步本表、`tests/test_context.py` 及引用该
   Context 的 `tests/test_p1_core.py`。

---

## 7. 与 Schema / Service Host 的关系

- `apelock/core_v2/models.py` 是 Python 模型真源；`apelock/core_v2/schemas.py`
  是 JSON Schema 真源（`docs/CORE_SCHEMA.md`），二者由 `tests/test_p1_core.py`
  一对一校验。
- Service Host 返回结果不直接依赖 Python 模型对象，全部为可 JSON 序列化 dict
  （模型通过 `to_dict()` 输出）；`ServiceError` 由 Host 转换为 JSON-RPC error。
- 能力项模型 `CapabilityInfo` 的运行时字段与 `apelock/capabilities.py`、
  `CapabilityRegistry.snapshot()` 对齐，口径见 `docs/CAPABILITIES.md`。
- 新增/修改字段的 Definition of Done：更新模型 + Schema + 契约测试 + 本文
  映射表；涉及 Host 协议时同步 `docs/SERVICE_HOST.md`。
