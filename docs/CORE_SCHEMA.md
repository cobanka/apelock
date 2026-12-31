# ApeLock V2.0 Core 契约 Schema（机器可读单一真源）

> 状态：P1（WP-1.3）已落地
> 实现：`apelock/core_v2/schemas.py`
> 测试：`tests/test_p1_core.py`（Schema 与模型一一对应、未知字段/必填/枚举校验、
> 版本协商）
> 模型口径：`docs/CORE_MODELS.md`

本文说明 Service API 的机器可读 Schema 来源、支持的关键字子集、校验 API 与
版本协商规则。Schema 不另存手写 JSON 副本：`schemas.py` 是唯一真源，
外部工具/文档/后续 IDE SDK 通过 `export_schemas()` 导出，避免文档与代码漂移。

---

## 1. 真源与导出

```python
from apelock.core_v2 import schemas

errs = schemas.validate_payload("RpcMeta", {"trace_id": "trc_..."})  # [] = 通过
doc = schemas.export_schemas()
# {"$schema": "https://json-schema.org/draft-07/schema#",
#  "api_version": "2.0", "schema_version": "1.0",
#  "definitions": {...}, "schemas": {...}}
```

- `export_schemas()` 返回可 JSON 序列化 dict，包含 `$schema`（draft-07）、
  `api_version`、`schema_version`、`definitions` 与命名 `schemas`。
- `SCHEMAS` 是命名 Schema 字典；`SCHEMAS["definitions"] = _DEFS` 保留引用定义。
- 唯一第三方依赖：无（不使用 `jsonschema`），兼容 Python 3.6+。

## 2. 校验 API

| 函数 | 行为 |
|---|---|
| `check(value, schema, path="$")` | 按 Schema 递归校验，返回错误字符串列表（空=通过）；`path` 仅用于报错定位 |
| `validate_payload(name, data)` | 按 `SCHEMAS[name]` 校验；未知 `name` 抛 `KeyError`；返回错误列表 |
| `negotiate_api_version(requested)` | 返回 `(True, requested)` 或 `(False, 原因)`；缺失/空、不在 `SUPPORTED_API_VERSIONS` 均拒绝 |

错误信息格式示例：`$.project_path: 期望类型 string，实际 int`、
`$: 缺少必填字段 api_version`、`$.role: 取值不在枚举 [...] 中`。

## 3. 支持的关键字子集（draft-07）

| 关键字 | 说明 |
|---|---|
| `$ref` | 仅支持内部引用 `#/definitions/<name>` |
| `type` | `object / array / string / integer / number / boolean / null`（可为数组表示联合类型）；`integer` 明确排除 `bool` |
| `properties` / `required` | 对象字段与必填项 |
| `additionalProperties` | 默认 `False`（严格模式，未知字段报错）；`_obj()` 默认关闭额外字段 |
| `enum` | 枚举值约束 |
| `pattern` / `minLength` | 字符串正则/最小长度（`pattern` 使用 `re.match`） |
| `minimum` / `maximum` | 数值边界（`bool` 不参与） |
| `items` | 数组元素 Schema |
| `oneOf` | 必须且只能匹配一个分支（如 `Result.error`: null | ServiceError） |
| `description` | 文档说明，不参与校验 |

未实现/不支持的关键字（如 `anyOf`/`allOf`/`format`/`$id`）不得在 Schema 中使用；
需要时先扩展 `check()` 并补契约测试。

## 4. 命名 Schema 清单

| Schema | 对应模型 / 用途 | 关键约束 |
|---|---|---|
| `Result` | `models.Result` | `ok`、`error` 必填；`error` 为 null 或 `ServiceError` |
| `ServiceError` | `models.ServiceError` | 结构化错误（`code/message/details/retryable/trace_id`） |
| `ValidationIssue` | `models.ValidationIssue` | `code/message/severity`，`severity ∈ error/warning/info` |
| `Report` | `models.Report` | `report_id/kind/status/issues/...`，`issues` 引用 `ValidationIssue` |
| `TaskInfo` | `models.TaskInfo` | 阶段/状态/`attempt`/`order_index` |
| `TaskEvent` | `models.TaskEvent` | 事件类型/任务/工作流/`trace_id` |
| `ArtifactInfo` | `models.ArtifactInfo` | 产物 `kind/path/sha256/size/status` |
| `WorkflowRun` | 工作流运行（对应 `WorkflowInfo`；阶段任务/产物经独立 RPC 查询） | 状态枚举与 `models.WORKFLOW_STATUSES` 一致 |
| `CapabilityInfo` | 能力清单项（`apelock.capabilities` / `CapabilityRegistry`） | 与 `docs/CAPABILITIES.md` §1.1 字段口径一致 |
| `PackagingProfile` | PackagingProfile 数据（6 分区 + 引用型密钥） | `name`/`data` 必填；分区/引用校验同时由 `app_services.validate_profile_data` 执行 |
| `UserContext` | `context.UserContext` | `principal_id/principal_type/roles/...` |
| `RuntimeContext` | `context.RuntimeContext` | 运行时/平台/ABI/版本/能力 |
| `TaskContext` | `context.TaskContext` | 任务/工作流/阶段/`attempt`/`trace_id` |
| `RpcRequest` | JSON-RPC 2.0 请求 | `jsonrpc="2.0"`、`method` 非空、`id` 可空 |
| `RpcResponse` | JSON-RPC 2.0 响应 | `jsonrpc="2.0"`；`result` 或 `error` |
| `RpcMeta` | `params._meta` | `trace_id / approval_id / idempotency_key / confirm / client` |
| `HandshakeParams` | `session.handshake` 参数 | `api_version` 必填；`role ∈ ROLES`；`principal_type ∈ PRINCIPAL_TYPES` |
| `WorkflowCreateParams` | `workflow.create` 参数 | `project_path / project_id / profile_id / stages / options` |
| `CompleteParams` | 完成/等待查询参数 | `workflow_id` 必填且匹配 `wf_[0-9a-f]{16}`；`wait` 布尔 |

ID 字段正则集中在 `_ID_PATTERNS`（`project/profile/workflow/task/artifact/
trace/report/delivery/approval/session`），与 `models.ID_PREFIXES` 一一对应。
`_DEFS` 还提供 3 个基础枚举引用：`RiskLevel`、`WorkflowStatus`、`TaskStatus`。

## 5. 版本协商

- 常量来自 `models`：`API_VERSION="2.0"`、`SUPPORTED_API_VERSIONS=("2.0",)`、
  `PROTOCOL_VERSION="2.0.0"`、`SCHEMA_VERSION="1.0"`。
- `session.handshake` 必须带 `api_version`（Schema `HandshakeParams` 必填）；
  Host 调 `negotiate_api_version()`，失败返回 `VERSION_INCOMPATIBLE`
  （JSON-RPC `-32010`），响应带 `supported` / `requested`。
- `protocol_version` 由 Host 校验必须以 `2.` 开头，否则同样拒绝。
- 兼容规则：新增可选字段必须向后兼容（旧客户端忽略新字段不报错由调用方决定；
  Host 严格 Schema 仅用于入口参数校验的显式白名单处）；删除/改语义/收窄枚举
  必须提升 `API_VERSION` 或 `SCHEMA_VERSION`。

## 6. 变更门禁

1. 修改 `models.py` 字段/枚举 → 同步 `schemas.py`、`tests/test_p1_core.py`、
   `docs/CORE_MODELS.md`；
2. 新增命名 Schema → 加入 `SCHEMAS` 并在本文 §4 表格登记；
3. 任何 `check()` 新关键字 → 扩展本文 §3 并补单测；
4. 运行 `python -m unittest tests.test_p1_core tests.test_p2_host tests.test_p5_mcp_host`。
