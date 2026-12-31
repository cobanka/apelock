# ApeLock V2.0 能力清单与状态治理（Capability Catalog）

> 状态：P0 WP-0.2 已落地（与 `apelock/capabilities.py` 同步，受
> `tests/test_p0_capabilities.py` 锁定）
> 决策依据：`docs/ADR_V2_ARCHITECTURE.md`（ADR-010 / D-A9）、
> `docs/V2_ARCHITECTURE_GAP_ANALYSIS.md`
> 单一真源：`apelock/capabilities.py`（本表、`doctor capabilities`、
> MCP `service_info.capability_registry` 同源）
> 版本：随运行时 `VERSION`（当前 v1.11.91）

## 1. 字段与状态口径

### 1.1 能力项字段

| 字段 | 含义 |
|---|---|
| `id` | 能力唯一标识（`类别.名称`，全小写/连字符） |
| `name` | 中文说明（面向入口展示） |
| `available` | **运行时计算**：当前主机可调用（平台匹配 + 可选依赖探测 + 非 planned） |
| `enabled` | **运行时计算**：当前默认启用（灰度开关关闭或不可用为 False） |
| `platforms` | 支持的主机平台：`windows` / `linux` / `macos` |
| `required_license` | 所需产品授权位；当前无分档，统一 `none`（字段由 LicenseService 在未来解释） |
| `required_permission` | 调用所需的最低权限（见 §3） |
| `status` | 交付状态（见 §1.2） |
| `category` | 分类：`cli/config/project/protect/build/license/asset/runtime/deliver/doctor/mcp/platform` |
| `risk_level` | 操作风险等级 `R0–R4`（只读查询 → 不可逆高风险） |
| `provider_version` | 提供方版本（跟随运行时版本） |
| `evidence` | 仓库内可核对证据路径（模块/测试/文档） |
| `note` | 边界、灰度开关、外部依赖或环境限制说明 |
| `unavailable_reason` | 不可用原因（planned / 平台不匹配 / 缺少可选依赖） |

### 1.2 状态图例（D-A9，不得自造状态）

| 状态 | 定义 | 是否计入"已具备" |
|---|---|---|
| `verified` | 已实现，且有可复现测试证据 | 是 |
| `implemented` | 已实现，但受灰度开关、外部 SDK、真机或外部工具条件限制 | 是（附边界说明） |
| `partial` | 部分实现，存在明确未完成边界 | 部分（附差异） |
| `planned` | 规划中，尚未实现（见 §5） | 否 |
| `skipped-env` | 依赖环境缺失，本次验证跳过 | **否**（跳过不得计为通过） |

说明：静态清单的 `status` 描述交付成熟度；环境依赖导致的不可用通过
`available=false` + `unavailable_reason` 体现（例如本机缺 ONNX Runtime
SDK 时 `asset.onnx-adapter` 仍为 `implemented`，但不可用）。若一次验证
因环境缺失跳过，报告必须使用 `skipped-env` 并记录原因与复跑环境。

### 1.3 迁移与灰度能力的表达

- **灰度开关**：`deliver.abx-v3` 为 `implemented`，`available=true`，只有
  `APELOCK_ABX_V3=1` 时 `enabled=true`；默认关闭，回滚见
  `docs/MIGRATION_GUIDE.md`。
- **兼容别名**：`cli.core-commands` 包含 8 个核心命令 + 42 个旧命令兼容
  别名；旧别名提示弃用，`APELOCK_NO_DEPRECATION=1` 仅静默提示。
- **可选 SDK/工具**：`asset.onnx-adapter`、`asset.rknn-adapter`、
  `asset.c-loader` 依赖本机 `onnxruntime` / `rknnlite|rknn` / C 编译器；
  缺失时不可用但不计为失败。
- **能力 ≠ 权限**：`available/enabled` 只回答"能不能用"，是否允许当前
  用户/Agent 调用仍由服务端权限中间件在每次执行时复核（ADR-010）。

## 2. 查询方式

```bash
apelock doctor capabilities          # 文本报告：已实现/规划中分区
apelock doctor capabilities --all    # 追加权限/风险/平台/说明/证据
apelock doctor capabilities --json   # 机器可读（与 service_info 同构）
```

- MCP：`tools/call` → `service_info` 的 `capability_registry` 字段（原
  `capabilities` 文本列表保留兼容；新增结构化清单不改变旧字段语义）；
  MCP 工具/Resources/Prompts 经 Service Host（`apelock/mcp_host_tools.py`）。
- Service Host：`capability.list` / `system.info` 与 `apelock.capabilities.service_info()` 同源（含运行时登记）。
- Python：`from apelock import capabilities`，使用 `catalog()`、
  `get(id)`、`summary(caps)`、`service_info()`、`format_report()`。

## 3. 角色与权限矩阵

基线四角色（ADR D-A3）：`Viewer`（只读查看）、`Developer`（扫描/诊断/
保护/构建/资源验证）、`Release Manager`（交付计划/生成/验证/审计/发布）、
`Administrator`（密钥引用管理、许可证签发/撤销、系统配置、高风险管理）。
角色标识（代码与矩阵键）：`viewer` / `developer` / `release_manager` /
`administrator`。
风险等级：R0 只读查询、R1 扫描诊断/配置变更、R2 保护/构建/资源封装、
R3 正式交付与许可证签发（需确认/审批）、R4 密钥轮换/批量撤销/删除等
不可逆操作（管理员 + 二次确认）。

### 3.1 现有 Web 中心角色映射

| 现有角色（打包分发中心） | Host 基线角色 | 说明 |
|---|---|---|
| `admin` | `administrator` | 平台范围 |
| `tenant_admin` | `administrator` | 限定租户作用域 |
| `operator` | `developer` | 运营操作 |
| `viewer` | `viewer` | 只读 |
| `customer` | 无（`None`） | 仅保留在 SaaS 账号域，不作为 Host principal 角色 |

MCP/Agent 作为独立 principal，按显式分配的角色 + 作用域受同一矩阵约束。

### 3.2 权限矩阵（`capabilities.ROLE_PERMISSIONS`）

| 权限 | Viewer | Developer | Release Manager | Administrator |
|---|---|---|---|---|
| `cli.invoke` | ✓ | ✓ | ✓ | ✓ |
| `mcp.invoke` | ✓ | ✓ | ✓ | ✓ |
| `ide.connect` | ✓ | ✓ | ✓ | ✓ |
| `ui.access` | ✓ | ✓ | ✓ | ✓ |
| `project.read` | ✓ | ✓ | ✓ | ✓ |
| `project.write` | — | ✓ | ✓ | ✓ |
| `doctor.run` | ✓ | ✓ | ✓ | ✓ |
| `audit.read` | — | — | ✓ | ✓ |
| `protect.execute` | — | ✓ | ✓ | ✓ |
| `build.execute` | — | ✓ | ✓ | ✓ |
| `build.cancel` | — | ✓ | ✓ | ✓ |
| `asset.read` | ✓ | ✓ | ✓ | ✓ |
| `asset.pack` | — | ✓ | ✓ | ✓ |
| `runtime.build` | — | ✓ | ✓ | ✓ |
| `task.execute` | — | ✓ | ✓ | ✓ |
| `delivery.create` | — | — | ✓ | ✓ |
| `delivery.verify` | ✓ | ✓ | ✓ | ✓ |
| `delivery.audit` | — | — | ✓ | ✓ |
| `license.read` | ✓ | ✓ | ✓ | ✓ |
| `license.issue` | — | — | — | ✓ |
| `license.revoke` | — | — | — | ✓ |
| `license.keygen` | — | — | — | ✓ |
| `service.read` | ✓ | ✓ | ✓ | ✓ |
| `service.admin` | — | — | — | ✓ |

> `build.cancel`、`delivery.audit`、`audit.read` 等已登记但暂未绑定到
> 静态能力项（供 M2/M3 服务调用时使用）。审批/风险校验在 P2 权限中间件
> 接入；P0 只冻结权限词表与映射，不声称运行时已强制。

## 4. 已实现能力（verified / implemented / partial）

| ID | 能力 | 状态 | 平台 | 所需权限 | 风险 | 说明 |
|---|---|---|---|---|---|---|
| `cli.core-commands` | CLI v2 命令面（8 核心命令 + 42 兼容别名） | verified | windows/linux/macos | `cli.invoke` | R0 | 旧别名带弃用提示；APELOCK_NO_DEPRECATION=1 仅静默提示、不改映射 |
| `config.v2` | apelock.toml schema v2（分层合并 / explain） | verified | windows/linux/macos | `project.read` | R0 | 单一项目配置文件；[profiles.*] 为配置档，不等同 PackagingProfile |
| `config.migrate` | 旧配置迁移为 v2（--dry-run / hooks 显式确认） | verified | windows/linux/macos | `project.write` | R1 | 不静默执行旧 hooks/plugins；需 --accept-hooks 显式启用 |
| `project.scan` | 项目扫描与依赖/风险分析 | verified | windows/linux/macos | `project.read` | R1 | — |
| `project.init` | 项目初始化与 apelock.toml 模板 | verified | windows/linux/macos | `project.write` | R1 | — |
| `protect.python` | Python 保护（L1 读取保护 / L2 源码级 / L3 进程加固 / L4 授权发版 / L5 高安全） | verified | windows/linux/macos | `protect.execute` | R2 | — |
| `protect.harden` | 外接加固后处理（ProGuard/R8/ConfuserEx/Dotfuscator） | implemented | windows/linux/macos | `protect.execute` | R2 | 工具由用户自备；缺失时报错或仅生成配置（--dry-run/--config-only） |
| `build.pipeline` | 构建执行（native/cython/nuitka 与分阶段构建） | verified | windows/linux/macos | `build.execute` | R2 | — |
| `build.plan` | 打包规划与预检（依赖/模块/诊断） | verified | windows/linux/macos | `project.read` | R1 | — |
| `build.remote-node` | 远程构建节点（loopback HTTP Agent/任务下发/TaskEvent 回传） | verified | windows/linux/macos | `build.execute` | R2 | 真实 loopback HTTP Agent：注册/心跳/测试连接/能力上报/平台标签匹配/产物回传 ArtifactRegistry；令牌仅允许 env:/file:/kms: 引用 |
| `license.issue` | 许可证签发（LIC v4 默认，--lic-version 3 可回退） | verified | windows/linux/macos | `license.issue` | R3 | Java/C#/C 门禁仅做 LIC4 验签与 kid 一致性校验；签发属 R3，审批/二次确认已由 P2 权限中间件接入 |
| `license.verify` | 许可证验签 / 离线激活 / 运行时门禁 | verified | windows/linux/macos | `license.read` | R0 | — |
| `license.revoke` | 许可证吊销与状态（KRL v1 + 信任环） | verified | windows/linux/macos | `license.revoke` | R4 | 吊销为不可逆操作；批量撤销需管理员权限与二次确认（P2 权限中间件已接入） |
| `license.keygen` | Ed25519 密钥生成与轮换演练 | verified | windows/linux/macos | `license.keygen` | R4 | 轮换与恢复演练见 scripts/key_rotation_drill.py |
| `asset.protocol` | APE-ASSET v1 逻辑协议与 Python 适配器 | verified | windows/linux/macos | `asset.read` | R0 | list/read/open/verify/manifest/close；物理容器仍为 APEASSET1/2/3 |
| `asset.pack` | 资源打包与容器 v1/v2/v3（分块/压缩/绑定/外部密钥） | verified | windows/linux/macos | `asset.pack` | R2 | assets pack --target desktop/python/k230；k230 强制 APEASSET1 |
| `asset.onnx-adapter` | ONNX Runtime 资源加载适配器（可选） | implemented | windows/linux/macos | `asset.read` | R0 | SDK 缺失时抛 ImportError/跳过；优先内存字节，回退受限临时文件 |
| `asset.rknn-adapter` | RKNN 资源加载适配器（可选） | implemented | windows/linux/macos | `asset.read` | R0 | 只接受路径；0700 目录 + 0600 临时文件，加载后覆写删除 |
| `asset.c-loader` | C 轻量资源 Loader（APEASSET1） | implemented | windows/linux/macos | `asset.read` | R0 | 编译验证需 cc/gcc/clang/cl；不含 code_seed |
| `runtime.desktop` | 桌面运行时构建/自检（C 运行时与 Rust 运行时） | verified | windows/linux/macos | `runtime.build` | R2 | — |
| `runtime.mcu` | K230/MCU 资源适配器（mcu-v1：read/verify/path_unpack） | implemented | windows/linux/macos | `asset.read` | R1 | 夹具与 Python 协议对拍通过；真机回归需 K230 设备（见 COMPATIBILITY §7） |
| `deliver.package` | 交付容器 ABX v1/v2 与清单签名/打包 | verified | windows/linux/macos | `delivery.create` | R3 | 交付生成属 R3；交付前校验与审计另见 deliver.verify |
| `deliver.verify` | 交付清单与产物校验（SHA-256 / 签名状态） | verified | windows/linux/macos | `delivery.verify` | R0 | — |
| `deliver.abx-v3` | ABX v3 交付容器（灰度） | implemented | windows/linux/macos | `delivery.create` | R3 | 灰度开关 APELOCK_ABX_V3=1 启用，默认关闭；回滚与差分见 MIGRATION_GUIDE |
| `doctor.diagnostics` | 环境诊断与修复建议（doctor / env） | verified | windows/linux/macos | `doctor.run` | R0 | — |
| `mcp.server-tools` | MCP Server stdio 工具接口（旧 13 工具兼容 + 13 业务意图工具，本地/代理/Host） | verified | windows/linux/macos | `mcp.invoke` | R1 | 旧 13 工具保留兼容别名与本地/代理语义，自 V2.0 GA 起标注弃用期（V2.1 移除，不早于 2027-06-30）；业务意图工具经 Host |
| `platform.capability-catalog` | 静态能力清单与状态治理（doctor capabilities / service_info） | verified | windows/linux/macos | `doctor.run` | R0 | 静态清单为单一真源；运行时 CapabilityRegistry 见 platform.capability-registry（capability.list） |
| `platform.service-host` | 本地 Service Host（生命周期/服务注册/健康检查） | verified | windows/linux/macos | `service.read` | R0 | M2（P2）已落地：ADR-002 本机 IPC 优先（Windows 命名管道 / Unix domain socket）+ loopback HTTP 127.0.0.1 备选 + Host token + state 0600；start/status/stop 见 cli service |
| `platform.rpc` | JSON-RPC 2.0 本地 RPC 与会话/版本协商 | verified | windows/linux/macos | `service.read` | R0 | M2（P2）：RpcClient 默认 IPC 优先、失败降级 loopback HTTP（APELOCK_RPC_TRANSPORT）；session.handshake 协商 api/protocol 版本并上报 transports，自动拉起与断线重连 |
| `platform.workflow` | WorkflowEngine 状态机与任务持久化（十阶段/旧三阶段） | verified | windows/linux/macos | `task.execute` | R2 | M3（P3）：SQLite WAL 持久化、串行阶段、取消/重试/恢复与幂等键；skipped 阶段登记 data/issues/result |
| `platform.rbac-audit` | 统一权限中间件与审计（4 角色 / R0–R4 / 审批） | verified | windows/linux/macos | `service.admin` | R4 | M2/M5：权限中间件 + R3/R4 审批（职责分离/二次确认）+ 审计脱敏；Capability 不替代服务端每次执行的权限复核 |
| `platform.capability-registry` | 运行时 CapabilityRegistry（服务端登记与复核） | verified | windows/linux/macos | `service.admin` | R0 | M2/M4：RuntimeCapabilityRegistry 汇总静态清单与运行时服务/适配器登记（capability.list） |
| `service.lifecycle` | Host 生命周期（start/status/stop 与健康检查） | verified | windows/linux/macos | `service.admin` | R2 | cli service start|status|stop；stop 需 administrator；auto-start 由 RpcClient.ensure_host 拉起守护进程 |
| `service.rpc-sdk` | 统一 RPC 客户端 SDK（握手/版本协商/重连/事件） | verified | windows/linux/macos | `service.read` | R0 | Python SDK：RpcClient.call/health/events；显式 _meta 审批/幂等/追踪 |
| `service.workflow` | 十阶段打包工作流编排（PROJECT_SCAN→…→DELIVERY_AUDIT） | verified | windows/linux/macos | `task.execute` | R2 | workflow.create/run/cancel/retry/resume/recover；旧三阶段仍注册兼容；产物登记与workflow_manifest.json |
| `service.domain-services` | 八大业务 Service（project/protect/build/license/asset/runtime/deliver/doctor） | verified | windows/linux/macos | `service.read` | R0 | M4（P4）：统一 MethodSpec（权限/风险/Schema）；CLI 兼容通道经 Host cli.run；Adapter/Engine 登记与差分测试 |
| `platform.packaging-center-desktop` | 本地桌面 Packaging Center 工作区（向导 + 高级模式） | verified | windows/linux/macos | `ui.access` | R0 | M5（P6）：本地进程 + loopback 随机端口/随机令牌的 Web 视图（`apelock desktop start/status/stop`），经 DesktopBridge/RpcClient 统一走 Host；方法白名单、角色启动时固定、R3/R4 审批与审计由 Host 执行；不引入 Electron/Node、不内嵌引擎；与现有 Web 打包分发中心共存不合并 |
| `platform.mcp-host` | MCP 接入 Service Host（业务意图工具 / Resources / Prompts / 审批） | verified | windows/linux/macos | `mcp.invoke` | R1 | M7（P5）：12 个业务意图工具 + 5 Resources + 3 Prompts 经 Host；旧 13 工具保留兼容别名；远程模式仍需独立安全评审 |
| `platform.ide-vscode` | VS Code 插件 | verified | windows/linux/macos | `ide.connect` | R0 | M6（P7）：薄客户端经统一 Host（不内嵌引擎/不访问数据库）；8 命令/任务 TreeView/状态栏/日志/断连与协议不兼容提示；确定性 VSIX 构建 |
| `platform.ide-pycharm` | PyCharm 插件 | verified | windows/linux/macos | `ide.connect` | R0 | M6（P7）：共享 catalog/生成 Java 协议客户端；纯 JDK 核心 + PyCharm 平台 UI（缺平台 jars 记 skipped-env）；8 Action/工具窗口/状态栏/日志/审批提示 |

当前已实现/已实现受限项共 40 条（`verified` 34、`implemented` 6、`partial` 0）；`available/enabled` 因主机环境与灰度开关而异，以 `doctor capabilities --json` 运行时输出为准。


## 5. 规划中能力（planned）

当前无规划项（`planned = 0`）：静态清单全部能力均已落地并附证据路径。
后续新增能力仍须先在 `apelock/capabilities.py` 登记状态与证据，不得在
README、对外材料或演示中描述未登记/未实现的能力。

计划项 `available/enabled` 恒为 `false`；如后续重新出现 planned 项，
完成后须更新 `status`、`evidence`、本表与对应测试。

## 6. 治理规则

1. **新增能力**：先在 `apelock/capabilities.py` 登记（含 `evidence`），
   再补本表行与 `tests/test_p0_capabilities.py` 可验证的证据路径；涉及
   对外声明的同步 `docs/CLAIMS.md` 与 README。
2. **变更状态**：`planned → verified` 必须附可复现测试/演练；无法在本机
   验证的依赖用 `available=false` 表达，验证跳过标 `skipped-env` 并写明
   复跑环境；不得把跳过计入通过。
3. **文档同步**：本表由测试校验 `id/status/required_permission` 与模块
   一致；`docs/MCP_SERVER.md`、`docs/USAGE.md` 与 CLI 手册随命令输出更新。
4. **权限边界**：能力可用不等于有权调用；R3/R4 运行前必须经过确认/审批，
   服务端每次执行复核权限（P2 起强制）。
5. **环境验证债**：当前主机仍无法验证的项（MSVC 重建 `apelockrt.pyd`
   与 Rust 运行时签名、C Loader 编译、ONNX/RKNN SDK、K230 真机、PyCharm
   平台 jars）见 `docs/V2_ARCHITECTURE_GAP_ANALYSIS.md` §7 与
   `docs/COMPATIBILITY.md` §7.6；ruff/clippy、Java/C# LIC4 门禁与
   Python 3.9/3.12 `tomllib` 路径已在 2026-12-20 本机复跑通过，CI 在具备
   工具链的 runner 上继续复跑其余项。

---

> 关联：`docs/ADR_V2_ARCHITECTURE.md`（ADR-010 / D-A9）、
> `docs/V2_ARCHITECTURE_GAP_ANALYSIS.md`（P0 WP-0.2）、
> `docs/CLAIMS.md`、`docs/COMPATIBILITY.md`。
