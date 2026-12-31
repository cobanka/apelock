# ApeLock V2.0 架构决策记录（ADR 001–010）与 M0 冻结记录

> 状态：已冻结（P0 WP-0.1 落地；人工评审签字待补，见 §6）
> 设计基线：`docs/ApeLock_V2.0_统一总体架构基线与Milestone实施计划.docx`（V2.0-BL-1.0）
> 配套盘点：`docs/V2_ARCHITECTURE_GAP_ANALYSIS.md`（§6 D-A1–A9）
> 能力清单：`docs/CAPABILITIES.md` / `apelock/capabilities.py`（WP-0.2）
> 冻结日期：2026-12-19
> 适用：M0–M8 开发、接口评审、测试设计与发布验收

## 1. 生效与变更规则

1. 本文件是 V2.0 平台架构决策的冻结记录；`ADR 001–010` 与 `D-A1–A9` 均由
   本次 P0 给出结论，后续开发以此为默认实现，不得在产品入口、插件或
   Service 内另立同名不同义规则。
2. 已冻结结论的修改必须追加“修订记录”（编号、日期、提议人、原因、影响
   面、迁移/回滚办法），不得直接改写原结论；破坏性变更须同步更新契约测试
   与 `docs/MIGRATION_GUIDE.md`。
3. 涉及对外能力声明的，同步 `docs/CLAIMS.md`、`docs/CAPABILITIES.md`、
   `docs/COMPATIBILITY.md` 与 README；`planned` 不得写成已实现。
4. 签字栏由架构/研发/测试安全负责人补齐；签字前本记录作为开发依据，
   签字后作为正式冻结基线生效。

## 2. ADR 001–010（冻结结论）

| ADR | 决策事项 | 冻结结论 | 影响里程碑 |
|---|---|---|---|
| 001 | Service Host 语言 | Python（仅标准库，3.6+），复用既有引擎 | M1、M2、M4 |
| 002 | 本地通信协议 | JSON-RPC 2.0；本机 IPC 优先，loopback HTTP 仅作受控备选 | M2 |
| 003 | 任务持久化 | SQLite 存状态/元数据；日志与大产物独立文件存储 | M1、M3 |
| 004 | 项目配置 | 根目录 `apelock.toml` 为唯一项目配置；Profile 带版本；只存引用 | M1、M3 |
| 005 | Workflow 首期能力 | 串行阶段、条件跳过、取消、重试、恢复；并行阶段后置 | M3 |
| 006 | Packaging Center 形态 | 本地桌面工作区作为 Host 客户端；现有 Web 中心保留共存 | M5 |
| 007 | MCP 部署 | 本地 STDIO 起步；远程模式独立安全评审；经 Host 调用 | M2、M7 |
| 008 | IDE 插件顺序 | 共享 Schema/SDK 后 VS Code 先行，PyCharm 随后或并行 | M1、M6 |
| 009 | 协议升级 | kid/信任根先行（S6 已完成），分阶段升级 + 差分测试 + 回滚 | M0（已完成）、M4 |
| 010 | CapabilityRegistry | 统一登记能力；P0 先静态清单，运行时注册随之演进；不替代权限校验 | M1、M2、M4 |

### ADR-001：Service Host 语言

- **结论**：Service Host 首期用 Python 实现，只依赖标准库，兼容仓库最低
  Python 3.6；直接复用 `apelock` 既有保护/构建/许可/资源/Runtime/交付/
  诊断模块，不重写引擎。
- **理由**：现有引擎与测试资产全部是 Python；跨平台（Windows/Linux/macOS）
  无需额外运行时；避免把 Node/Go 运行时变成安装前提。
- **边界**：Host 负责生命周期、会话、权限中间件与事件分发；重计算或需要
  子进程的引擎调用通过受控进程边界隔离，不把业务规则塞进 Host 内核。
- **复审触发**：出现 Python 无法满足的并发/部署约束且经实测证明，另起
  新 ADR 修订，不在实现中静默替换。
- **负责人 / 日期**：架构组 / 2026-12-19

### ADR-002：本地通信协议与传输

- **结论**：RPC 协议使用 JSON-RPC 2.0；传输优先本机 IPC（Windows 命名
  管道 / Unix domain socket）；如首期为实现成本先走 loopback HTTP，只能
  绑定 `127.0.0.1`，并强制随机会话令牌、Host/Origin 来源校验、权限中间件；
  不监听 `0.0.0.0`。
- **理由**：与现有 MCP stdio 的 JSON-RPC 2.0 经验一致；本机 IPC 不暴露
  TCP 端口，减少本机其他用户/进程探测面。
- **边界**：远程访问不在 M2 范围；协议版本协商与不兼容拒绝是硬要求（M2
  出口验收）；认证失败/越权必须返回结构化错误并记审计。
- **负责人 / 日期**：架构组 / 2026-12-19

### ADR-003：任务与元数据持久化

- **结论**：SQLite（标准库 `sqlite3`）保存 Project/Profile/Workflow/Task/
  Artifact/Audit 的状态与元数据；日志与大产物独立文件存储，数据库只存
  路径/摘要/哈希/状态；Schema 带版本号与迁移脚本；任务更新以幂等键 +
  状态迁移校验写入。
- **理由**：零外部服务依赖、单机可部署、事务能覆盖“任务状态 + 产物登记”
  一致性；现有打包中心 JSON/内存台账保留为旧视图，不是新权威源。
- **边界**：不做多副本 HA；崩溃恢复只能恢复到已持久化的状态，未落盘阶段
  标记为需重试/需人工处理。
- **负责人 / 日期**：架构组 / 2026-12-19

### ADR-004：项目配置与 Profile 边界

- **结论**：项目根目录 `apelock.toml` 是唯一项目配置；沿用 schema v2 演
  进，不新增第二份项目配置文件。`PackagingProfile` 以 `profile_id` +
  `schema_version` 标识，由 `[profiles.*]` 或 Profile 库承载，只存
  `key_reference`（`file:` / `env:` / `kms:` 引用），不保存私钥、令牌明文。
  旧配置迁移提供报告、`--explain` 与 `--dry-run`；旧 hooks/plugins 必须显式
  确认（`--accept-hooks`）才启用。
- **理由**：避免多源配置漂移；与 S2 已落地的 `config_v2` 兼容；密钥引用
  约束与 `apelock/context.py` 一致。
- **边界**：Profile 组合策略的 CRUD/模板/导入导出在 M3 落地；配置档
  （`[profiles.*]`）与 `PackagingProfile` 的命名区分见 §3 D-A2 与 §4。
- **负责人 / 日期**：架构组 / 2026-12-19

### ADR-005：Workflow 首期能力

- **结论**：M3 首期支持串行阶段、条件跳过、取消、重试与取消/失败后恢复；
  状态以基线 `WorkflowRun` 为准：`created → validating → ready → running
  → succeeded`，期间可进入 `waiting_approval` / `failed` /
  `partial_failed` / `canceled`。并行阶段、复杂条件图后置（需单独评审）。
- **理由**：先覆盖代表项目从扫描到产物登记的主链路与恢复语义，控制 M3
  工期；审批暂停点先作为状态预留并接入 R3/R4 操作。
- **状态迁移约束**：见 §3 D-A4；旧打包中心状态只做单向适配映射，不反向
  写入新状态机。
- **负责人 / 日期**：架构组 / 2026-12-19

### ADR-006：Packaging Center 形态与命名

- **结论**：基线中的 Packaging Center 指本地桌面工作区（GUI 核心入口），
  作为 Service Host 的客户端运行，不内嵌引擎或业务规则。现有
  `apelock center` 保留为多租户 Web“打包分发中心（Center 运营台）”，两者
  分阶段共存，不在首期合并，也不把 Web 服务改造塞进 M5。新桌面工作区使用
  独立代码包/名称（M5 启动时登记），不复用 `apelock/packaging/` 作为业务
  内核。
- **理由**：SaaS 运营台与本地开发者工作区在权限模型、部署形态和交互上
  不同；强行合一会拖慢 M5 并破坏现有 SaaS 回归。
- **边界**：现有 `gui.py`（Tkinter 单文件）与 `webui.py`（本机 Web）保留
  为旧工具，不作为新工作区的基座；桌面端界面/包名与 Web 运营台在文档中
  必须区分。
- **负责人 / 日期**：架构组 / 2026-12-19

### ADR-007：MCP 部署与接入

- **结论**：MCP 首期只做本地 STDIO，经 Service Host 调用业务能力，不直连
  数据库/Engine/文件系统绕过 Host；远程 Streamable HTTP 不在首期，需独立
  安全评审 + 身份/隔离/审批/审计方案。现有 13 个工具保留兼容别名/薄包装
  并标注弃用期；新工具按业务意图重组，配套 Resources/Prompts；R3/R4 工具
  接入审批/二次确认，返回敏感值按服务端规则脱敏/过滤。
- **理由**：现有 WorkBuddy connector 依赖旧工具面，不能一次性破坏；本地
  stdio 攻击面最小，也是最早能验证 Host/权限/审计的真实客户端（P5 先于
  桌面 GUI）。
- **边界**：MCP/Agent 作为独立 principal 受角色与权限约束；Capability
  查询结果不替代每次执行的权限复核。
- **负责人 / 日期**：架构组 / 2026-12-19

### ADR-008：IDE 插件顺序与客户端生成

- **结论**：由 Core Schema/RPC 契约生成共享 TS/Kotlin 客户端后，VS Code
  插件先行；PyCharm 插件随后或并行（视人力），两者都只通过 Service Host
  RPC 工作，不内嵌引擎、不复制构建流程。最低 IDE 版本、连接协议版本与
  兼容矩阵在 M6 启动前登记；断连/协议不兼容必须给出可理解提示。
- **理由**：先验证一套共享 Schema 生成的客户端与连接恢复路径，再扩展到
  第二个 IDE，避免两套插件各自定义契约。
- **边界**：插件不承载任何业务规则；入口 UI（命令/面板/状态栏/日志）可
  独立实现。
- **负责人 / 日期**：架构组 / 2026-12-19

### ADR-009：协议升级与回滚

- **结论**：密钥标识 `kid` 与信任根机制先行；S6 已落地许可证 v4 默认签发
  （`--lic-version 3` 可回退）、KRL v1 与 ABX v3 容器代码（灰度开关
  `APELOCK_ABX_V3=1`，默认关闭）。后续容器/许可证升级分阶段进行，每阶段
  必须有差分测试、旧产物可读与回滚开关；旧 v2/v3 许可证与 ABX v1/v2 持续
  可验。Java/C# 门禁、内嵌门禁、C 运行时与 MCU loader 的 LIC4 支持边界以
  `docs/CLAIMS.md` C-20 为准（只做验签与 `kid` 一致性校验）。
- **理由**：已有用户产物不能因升级失效；灰度开关 + 回滚演练（S8）已经
  形成可复用流程。
- **边界**：协议实现为自研（未经外部密码学评审），不在本轮重开已收口的
  S4–S8 协议边界。
- **负责人 / 日期**：架构组 / 2026-12-19

### ADR-010：CapabilityRegistry 与能力状态

- **结论**：统一登记引擎/平台/许可证/权限可用性。P0 先落地静态清单
  `apelock/capabilities.py`（同时是 `docs/CAPABILITIES.md`、
  `doctor capabilities`、MCP `service_info.capability_registry` 的单一
  数据源）；运行时注册中心（Service/Adapter 启动登记、服务端复核、与
  LicenseService/Permission 联动）在 M1/M2/M4 演进。状态口径固定为
  `verified / implemented / partial / planned / skipped-env`；能力查询不
  替代权限校验，每次执行仍需服务端复核；`required_license` 当前统一
  `none`（无产品授权分档），字段由 LicenseService 在未来解释。
- **理由**：先让“对外能说什么/入口显示什么”有唯一可核对来源，避免文档
  把 planned 写成已实现；静态清单实现成本低，可随 M1/Schema 直接演进。
- **边界**：`available` = 当前主机可调用（平台 + 依赖探测 + 非 planned）；
  `enabled` = 当前默认启用（灰度开关关闭或不可用为 False）；环境缺失导致
  的跳过不得计为通过。
- **负责人 / 日期**：架构组 / 2026-12-19

## 3. 语义冲突裁决（D-A1–D-A9）

| 编号 | 冲突/问题 | 裁决 | 落点 |
|---|---|---|---|
| D-A1 | Packaging Center 同名不同物 | 现有 `apelock center` 保留为“打包分发中心（Center 运营台）”；基线桌面工作区另立名称与独立包，M5 实现，两者共存不合并 | ADR-006、§4 |
| D-A2 | Profile 三义 | `PackagingProfile` 专指组合策略（`profile_id`）；`config_v2` `[profiles.*]` 统一称“配置档（config profile）”，代码键兼容不改；全局 `--profile FILE` 为构建性能采样，不改名，新接口不再复用 `profile` 字样 | ADR-004、§4 |
| D-A3 | 角色体系不一致 | Host 采用基线四角色 Viewer/Developer/Release Manager/Administrator；现有 Web 5 角色保留并给出映射；`customer` 仅 SaaS 账号域；MCP/Agent 为独立 principal | §3.1、`capabilities.ROLE_PERMISSIONS` |
| D-A4 | 任务状态模型不一致 | `WorkflowRun` 9 状态为权威；打包中心旧状态仅单向适配映射，不反向污染 | §3.2、ADR-005 |
| D-A5 | 配置与 Profile 边界 | 不新增第二份项目配置文件；在 `apelock.toml` schema 演进中增加 `PackagingProfile` 引用/版本/校验；Profile 只存 `key_reference` | ADR-004 |
| D-A6 | Service Host 通信实现 | JSON-RPC 2.0；IPC 优先；loopback HTTP 必须 `127.0.0.1` + 随机会话令牌 + 来源校验 + 权限中间件 | ADR-002 |
| D-A7 | Packaging Center GUI 技术栈 | 桌面壳 = 本地进程 + Web 视图（`127.0.0.1` 随机令牌），不引入 Electron/Node 运行时；GUI 只是 Host 客户端；`gui.py`/`webui.py` 保留为旧工具 | ADR-006 |
| D-A8 | MCP 旧工具兼容 | 旧 13 工具保留兼容别名/薄包装并标弃用期（不早于主版本移除，至少跨两个次版本），新工具按业务意图重组 | ADR-007 |
| D-A9 | 能力状态口径 | 五级状态 `verified/implemented/partial/planned/skipped-env`；静态清单/`CapabilityRegistry` 为单一真源；文档声明与之对齐；跳过不计通过 | ADR-010、`docs/CAPABILITIES.md` |

### 3.1 角色映射（D-A3）

| 现有 Web 中心角色 | Host 基线角色 | 说明 |
|---|---|---|
| `admin` | `administrator` | 平台范围；含密钥引用管理、许可证签发/撤销、系统配置 |
| `tenant_admin` | `administrator` | 限定租户作用域；不自动获得跨租户平台权限 |
| `operator` | `developer` | 扫描、诊断、保护、构建、资源验证 |
| `viewer` | `viewer` | 只读：项目/配置摘要、任务与报告 |
| `customer` | 无（`None`） | 仅保留在 SaaS 账号域，不作为 Host principal 角色 |

MCP/Agent 作为独立 principal，按显式分配的角色 + 作用域受同一权限矩阵
约束（见 `docs/CAPABILITIES.md` §权限矩阵）。现有 Web 账号体系不搬迁；
Host 角色校验与 Web 中心 RBAC 在 M2/M7 通过中间件与适配器衔接。

**运行时落地（2026-12-20）**：`apelock/service_host/web_rbac.py` 以
`capabilities.LEGACY_ROLE_MAP` 为唯一真源，在 `session.handshake` 阶段把 Web
角色解析为 Host 角色 + 作用域（web principal 忽略客户端传入的 `role`）；
`RpcClient.from_web_session()` 为 Web 侧入口。`customer` 与未知角色拒绝，
`tenant_admin` 必须携带 `tenant_id`。证据：`tests/test_p2_web_rbac.py`。

### 3.2 任务状态映射（D-A4）

| 旧打包中心状态 | 新 `WorkflowRun` 视图 | 说明 |
|---|---|---|
| `queued` | `ready` | 等待执行，尚未开始 |
| `building` | `running` | 执行中的构建阶段 |
| `completed` | `succeeded` | 终态（成功） |
| `failed` | `failed` | 终态失败；重试产生新 attempt 并进入 `running` |
| `retry`（动作） | `attempt + 1` | 不新增状态枚举；重试历史保留在事件中 |

新状态机完整枚举：`created / validating / ready / running /
waiting_approval / succeeded / failed / partial_failed / canceled`。
旧状态只读适配，任何入口不得直接写回旧状态源。

**运行时落地（2026-12-20）**：`apelock/status_adapter.py` 提供单向纯函数
`map_legacy_status()` / `legacy_build_view()` 与 `retry → attempt+1` 动作适配；
未知状态（含把新状态反向塞回）显式拒绝。Host 只读方法
`system.map_legacy_status` 暴露同一适配逻辑，不写回旧状态源。
证据：`tests/test_p3_status_adapter.py`。

## 4. 术语冻结表

| 术语 | 冻结含义 | 禁止混用 |
|---|---|---|
| Packaging Center（本地 Packaging Center 工作区） | 基线定义的本地桌面工作区，Host 的 GUI 客户端 | 不指 `apelock center` Web SaaS |
| 打包分发中心（Center 运营台） | 现有 `apelock center` 多租户 Web 服务 | 不称“Packaging Center” |
| `PackagingProfile` | 保护/构建/资源/Runtime/授权/交付组合策略，带 `profile_id` 与 `schema_version` | 不指 `[profiles.*]` 配置档或 `--profile FILE` |
| 配置档（config profile） | `apelock.toml` 中 `[profiles.*]` 的配置覆盖档 | 不称 PackagingProfile |
| 构建性能采样 | 全局 `--profile FILE` 输出构建流水线函数计数/耗时 | 不称 Profile 策略 |
| `WorkflowRun` | 一次工作流执行实例（含状态、阶段、attempt） | 不指旧打包中心构建记录 |
| `Task` / `Attempt` | 工作流内任务单元 / 同一任务的重试序号 | — |
| `Artifact` | 构建/交付产物登记（路径、哈希、来源 Build、Profile、验证状态） | 不泛指源码文件 |
| `Capability` | 能力是否可用/启用/受许可与权限约束的描述 | 不等于权限，不替代权限校验 |
| 静态能力清单 / 运行时 `CapabilityRegistry` | P0 的 `apelock/capabilities.py` / 后续服务端登记与复核中心 | 两者不得互称已实现 |
| `Preflight` | 按 `PackagingProfile` 聚合的统一预检（`ValidationIssue` 列表） | 不指零散 `project scan` 输出 |
| `key_reference` | `file:` / `env:` / `kms:` 形式的密钥引用 | 禁止私钥/令牌明文 |
| APE-ASSET Protocol v1 | 资源逻辑协议（list/read/open/verify/manifest/close 与 adapter 契约） | 不指物理容器格式 `APEASSET1/2/3` |
| LIC4 / KRL v1 / ABX v3 | 许可证 v4 / 吊销列表 v1 / 容器 v3（灰度） | 见 `docs/ABX_SPEC.md`、`docs/KEY_MANAGEMENT.md` |
| R0–R4 | 操作风险等级（只读 → 不可逆高风险） | 不与许可证/安全等级 S1–S4 混用 |

## 5. 与现有 S0–S8 实现的边界

- S0–S8 已收口的接口与协议（8 核心命令 + 42 兼容别名、`apelock.toml` v2、
  LIC v4/KRL、APE-ASSET v1、ABX v3 灰度、ApeBox 5 命令）冻结为**已实现
  基线**，P0 不改变其行为，也不重开协议设计。
- P0（WP-0.1/WP-0.2）只新增：本 ADR 记录、静态能力清单模块、`doctor
  capabilities` 子命令、MCP `service_info` 附加的 `capability_registry`
  字段，以及对应测试与文档；不改 CLI 既有命令输出、不改 MCP 旧字段。
- 现有 Web 打包分发中心（`apelock/packaging/`）继续独立演进；M5 的本地
  Packaging Center 不改造它，两者边界见 ADR-006。

## 6. 评审与签字记录

| 角色 | 负责人 | 签字 | 日期 | 备注 |
|---|---|---|---|---|
| 架构负责人 | （待指定） | 待签 | | 冻结结论复核 |
| 研发负责人 | （待指定） | 待签 | | 实施可行性确认 |
| 测试/安全负责人 | （待指定） | 待签 | | 验收与安全边界确认 |

> P0 落地版本已由实现侧于 2026-12-19 完成；上表签字为人工评审确认项。
> 签字前本记录作为开发依据；签字后转为正式冻结基线。

## 7. 修订记录

| 修订 | 日期 | 内容 | 影响 |
|---|---|---|---|
| R1 | 2026-12-19 | 首次冻结 ADR 001–010 与 D-A1–D-A9，建立术语表 | P0 出口；P1 起按此实现 |
| R2 | 2026-12-20 | ADR-002 落地：新增 `service_host/ipc.py`（Windows 命名管道 / Unix domain socket），`RpcClient` 默认 IPC 优先、HTTP 备选；state 增 `ipc`/`transports`，握手上报双通道；不改动 JSON-RPC 方法契约 | 补齐 ADR-002 的“IPC 优先”，原 loopback HTTP 约束不变；`tests/test_p2_ipc.py`、`docs/SERVICE_HOST.md` |
| R3 | 2026-12-20 | ADR-007 / D-A8 落地：旧 13 个 MCP 工具在 `tools/list` 标注 `deprecated`/`deprecated_since`/`remove_after`/`migrate_to`，`tools/call` 结果附 `_deprecation`，工具名与调用契约不变 | 迁出期至 V2.1（不早于 2027-06-30）；`tests/test_p5_mcp_deprecation.py`、`docs/MCP_SERVER.md` |
| R4 | 2026-12-20 | D-A3/D-A4 落地：新增 `service_host/web_rbac.py`（Web→Host 角色/作用域运行时适配器，握手消费）与 `status_adapter.py`（旧状态→新状态单向只读适配）；Host 增加 `system.map_legacy_status` 只读方法 | 映射表不改 ADR 语义；`tests/test_p2_web_rbac.py`、`tests/test_p3_status_adapter.py`、`docs/SERVICE_HOST.md` |
| R5 | 2026-12-20 | ADR-008 客户端语言偏差登记：结论原文为“共享 TS/Kotlin 客户端”，P7 实际由 `export_schemas()` 生成 TS/JS/Java 客户端（PyCharm 插件用 Java 而非 Kotlin）。属非破坏性偏差，协议契约/命令语义不变 | 按 §1 规则补记偏差、不改写原结论；已在 `docs/GA_ACCEPTANCE.md` §5、`docs/RELEASE_NOTES_V2.0.md` 列为公开已知限制；证据 `apelock/ide/codegen.py`、`ide/pycharm/`、`tests/test_p7_ide.py` |
