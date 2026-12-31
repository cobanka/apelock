# ApeLock V2.0 架构基线差距盘点与开发计划

> 状态：盘点稿 / 开发计划（P0 WP-0.1/WP-0.2、MVP-1：P1–P5、MVP-2：P6、V2.0 GA：P7–P8 已落地；人工评审签字待补）
> 架构基线：`docs/ApeLock_V2.0_统一总体架构基线与Milestone实施计划.docx`（V2.0-BL-1.0，设计基线，待评审签字）
> 代码基线：分支 `refactor/cli-v2` @ `e8b2bc1`（含 S0–S8 接口重构、协议升级与 P6–P8 落地）+ 2026-12-20 收口修复
> 日期：2026-12-19（P0–P8 盘点）；2026-12-20 收口复跑与验证债更新见 §7/§14
> P0 交付物：`docs/ADR_V2_ARCHITECTURE.md`（ADR 001–010 / D-A1–A9 冻结）、`docs/CAPABILITIES.md`、`apelock/capabilities.py`、`doctor capabilities`、MCP `service_info.capability_registry`
> 性质：本文只做**差距盘点和实施计划**，不是能力声明。文中“已具备”均以当前代码/测试/文档为依据；“规划/缺失”不代表已实现。

---

## 0. 结论摘要

> 口径：第 1–6 条为 **P0 盘点时点**结论（保留原始差距判断）；第 7–11 条为
> P1–P8 落地后的更新。§2–§4 的状态列同为 P0 时点快照，最新实现状态见 §12–§15。

1. **已经完成的是“CLI 与协议层”的 V2**：S0–S8 收敛了 8 个核心命令 + 42 个兼容别名，落地 `apelock.toml` schema v2、ABX v3（灰度）、许可证 v4（默认签发）+ KRL、APE-ASSET Protocol v1，并把 ApeBox 收敛为 5 个核心命令。这部分与基线中的 CLI 兼容、配置统一、协议升级方向一致，且协议进度快于基线安排。
2. **架构基线的核心平台层基本没有开工**：Service Host、RPC、Session、统一 Service API、Application 编排（Workflow/Task/Artifact/Profile/Event/Preflight）、统一权限与 CapabilityRegistry、本地桌面 Packaging Center、VS Code / PyCharm 插件均缺失或只是零散雏形。
3. **最大差距不是业务能力，而是“服务化 + 编排 + 统一权限/审计”**：保护、构建、许可、资源、Runtime、交付、诊断的底层实现都已存在（约 55 项原提案任务可复用），但它们目前由 CLI handler、Web 打包中心、MCP Server 三条路径各自直接调用；没有统一 Request/Response 契约，没有跨入口共享的任务与状态。
4. **关键语义冲突需要先裁决**：基线里的 “Packaging Center” 是**本地桌面工作区**，而当前 `alepock center` 是**多租户 Web 打包分发 SaaS**；基线里的 “Profile” 是 `Packaging Profile`，与 `config_v2` 的 `[profiles.*]` 配置档及全局 `--profile` 性能采样同名不同义；“Task/Workflow 状态”“角色体系（RBAC）”也与现有打包中心模型不一致。
5. **推荐推进顺序**：`M0 收尾（决策/术语/能力清单）→ M1 Core 契约 → M2 Service Host → M3 Application/Workflow → M4 八大 Service 化 →（M7 MCP/安全 与 M5 桌面工作区并行，M7 先行验证权限）→ M6 IDE 插件 → M8 集成验收发布`。
6. **最小可交付平台（MVP-1）**：M0–M4 + M7。完成后 CLI 与 MCP 都通过统一 Service Host 工作，具备任务持久化、工作流恢复、统一权限/审计；桌面 GUI 与 IDE 插件可作为紧随其后的客户端增量交付。
7. **P0 已落地（2026-12-19）**：ADR 001–010 与 D-A1–A9 已形成冻结记录（`docs/ADR_V2_ARCHITECTURE.md`）；静态能力清单 `apelock/capabilities.py` 与 `docs/CAPABILITIES.md` 成为单一真源，提供 `apelock doctor capabilities [--all|--json]` 与 MCP `service_info.capability_registry`，planned 与已实现分离；人工评审签字栏待补。
8. **MVP-1（P1–P5）已落地（2026-12-19）**：Core v2 模型/Schema/9 Context；本地 Service Host（loopback HTTP JSON-RPC + token/session + 四角色权限 + R3/R4 审批 + 审计脱敏 + 事件游标）；SQLite 持久化（WAL）与 WorkflowEngine/Preflight/Profile/Artifact/Packaging/Event 组件；八大 Service（31 业务方法）与 10 个 Adapter + CapabilityRegistry；CLI 8 核心命令经 Host `cli.run` 兼容通道（`service` 子命令为薄客户端，`APELOCK_CLI_LOCAL=1` 本地直调差分）；MCP 新增 13 业务意图工具 + 5 Resources + 3 Prompts 全部经 Host（旧 13 工具兼容，共 26 工具）。验证见 §12。
9. **MVP-2（P6）已落地（2026-12-19）**：本地桌面 Packaging Center 工作区（`apelock/desktop/` + `apelock desktop start|status|stop`）：本地进程 + loopback 随机端口/随机令牌 Web 视图，`DesktopBridge` 白名单 + `RpcClient` 统一走 Host（权限/审批/审计/事件由 Host 执行）；向导 5 步 + 高级模式 12 中心 + 任务中心 + 报告导出；不引入 Electron/Node、不内嵌引擎、不改造现有 Web 打包分发中心（D-A1 共存）。验证见 §13；`platform.packaging-center-desktop` 转为 `verified`。
10. **V2.0 GA（P7–P8）已落地（2026-12-19）**：P7（M6）由 `export_schemas()` 生成 TS/JS/Java 协议客户端（`apelock ide generate`/`build`/`info`），VS Code 与 PyCharm 插件均为统一 Host 薄客户端（命令/TreeView 或工具窗口/状态栏/日志/断连与协议不兼容提示/审批提示；不内嵌引擎、不访问 SQLite、无直接 Engine 调用）；P8（M8）补齐 X01–X10 跨入口验收、并发/幂等/恢复/兼容回归、MCP 安全回归、Host/插件安装升级回滚演练、发布清单/CycloneDX SBOM/SHA256SUMS 生成与校验、轻量性能基线、CI 矩阵与发布文档/运维文档/已知限制/回滚。验证见 §14；`platform.ide-vscode`、`platform.ide-pycharm` 转为 `verified`，能力清单 planned 清零。
11. **2026-12-20 收口复跑**：全量测试由 11 failed 收口为 **2223 passed / 140 skipped / 0 failed**；`ruff`、Rust clippy/fmt、Java/C# LIC4 与本机 Python 3.9/3.12 `tomllib` 路径已实测通过，剩余仅为 MSVC、C 编译器、PyCharm jars、ONNX·RKNN SDK、K230 真机等环境项与 M0 人工评审签字（详见 §7、§14）。
12. **2026-12-21 环境验证债收口（MSVC/C/Rust 运行时）**：本机 MSVC 14.44.35207（`E:\Dev\VSBuildTools`，`cl.exe` 19.44）+ Windows SDK 10.0.26100 + Rust（cargo/rustc 1.99.1）已就绪；用 `keys/private.pem` 经 `build-runtime` 重建 `apelockrt.cp310-win_amd64.pyd` 并整目录重签，`apelockrt.pub` 与 C 运行时全部分支一致；`cargo build --release` 构建 `apelock-rt.exe` 并用同一密钥签名，`rust_rt.py` 默认 pinned 公钥对齐到 `9fc424…`（C/Rust 统一信任根）。`--rt c` 端到端 `test_v11115::TestLicWrapRtC` 与签名链/运行时健康/Rust 共 63 tests 全绿（1 skip），默认 `runtime check` exit 0；同时给 `TestCLoader` 补 MSVC 探测与 `cl.exe` 编译分支，C Loader 容器编译/读取/篡改拒绝用 MSVC 真正执行通过（详见 §7）。

---

## 1. 盘点口径与现状基线

### 1.1 两份 V2 文档的关系

| 文档 | 关注点 | 当前状态 |
|---|---|---|
| `docs/ApeLock_V2.0_统一总体架构基线与Milestone实施计划.docx` | 平台架构：七层逻辑架构、八大 Service、Application 编排、Service Host、四种产品入口、M0–M8 | 设计基线，待评审冻结 |
| `docs/REFACTOR_PLAN_APELOCK_APEBOX.md` / `REFACTOR_TASK_BREAKDOWN.md` / `REFACTOR_EXECUTION_FLOW.md` / `MIGRATION_GUIDE.md` | 接口层重构：CLI 命令面、配置 v2、ABX v3、LIC v4/KRL、资源协议、ApeBox 5 命令 | 已完成 S0–S8 并推送 |

两者不是替代关系：前者是**目标平台架构**，后者是**已完成的接口层重构**。本盘点只比较前者与当前代码，并把后者作为可复用资产计入。

### 1.2 状态图例

| 状态 | 含义 |
|---|---|
| 已具备 | 代码、测试/文档均可证明已落地；不等于已满足基线最终验收 |
| 部分具备 | 有可复用实现或局部能力，但缺少统一接口/契约/状态模型 |
| 未实现 | 代码库中没有对应实现 |
| 语义不一致 | 有同名或相似能力，但定位、数据模型或交互形态不同，需裁决 |
| 需决策 | 基线留有 ADR 空间，进入开发前必须冻结 |

> 本盘点基于代码与文档静态核对；P0 盘点时未重新执行全量测试，P1–P8 的验证
> 结果见 §12–§14 与 `docs/GA_ACCEPTANCE.md`。测试基线引用 S8 收口记录与
> `docs/COMPATIBILITY.md` §7.6、`docs/RELEASE_RUNBOOK.md`。

### 1.3 当前可复用资产（不要重写）

| 资产 | 位置 | 可复用内容 |
|---|---|---|
| CLI v2 命令面 | `apelock/cli_pkg/parser_v2.py`、`_main_parser.py`、`compat.py`、`_core_routes.py` | 8 核心命令 + 42 兼容别名、弃用提示开关、`_raw_argv` 原序透传 |
| 配置 v2 | `apelock/config_v2.py`、`config_legacy.py`、`toml_subset.py` | `apelock.toml` schema v2、分层合并、`--explain`、`migrate --dry-run`、`[profiles.*]`、hooks/plugins 信任门 |
| Context 契约 | `apelock/context.py` + `tests/test_context.py` | 已有 6 个 Context 与“只承载引用”约束，可作为 Core 模型起点 |
| 项目扫描 | `apelock/project_service.py`、`depscan.py`、`packmap.py` | 项目初始化、入口识别、依赖扫描、风险/建议报告 |
| 保护/构建引擎 | `packer.py`、`core.py`、`flatten.py`、`dynenc.py`、`vmenc.py`、`native.py`、`nuitka_tool.py`、`cython_tool.py`、`package.py`、`buildcmd.py` | 保护等级 L1–L5、引擎与运行时构建、冒烟、构建报告 |
| 许可/密钥 | `license.py`、`license_center.py`、`license_offline.py`、`licgate.py`、`licserver.py`、`krl.py`、`ops` 相关 | LIC v2/v3/v4、KRL、离线/在线激活、Java/C# 门禁生成 |
| 资源与 Runtime | `assets.py`、`asset_protocol.py`、`asset_adapters.py`、`rt.py`、`rtpack.py`、`rtsig.py`、`rust_rt.py`、`mcu/apelock_mcu.py` | APE-ASSET v1/v2/v3、逻辑协议适配器、C 运行时、K230 适配 |
| 交付 | `deliver.py`、`manifest.py`、`abx_v3.py`、`apebox/`（Rust） | 交付清单签名/校验、ABX v1/v2/v3 读写、ApeBox 5 命令与运行期加固 |
| 打包分发中心（Web SaaS） | `apelock/packaging/` | 多租户、Web 向导、构建队列/Docker 沙箱、许可/发版/交付/订单/报表/审计链/RBAC 雏形 |
| MCP Server | `apelock/mcp_server.py` | JSON-RPC 2.0 over stdio、协议版本协商、13 个工具、双模式（中心 HTTP 代理 / 本地直连存储） |
| 测试与门禁 | `tests/test_*.py`（P8 后 166 个）、`tests/smoke_modules.txt`（25 个）、`scripts/test_fast.py` 等 | 快速层、冒烟层、模块预算、发布一致性、CLI 手册同步、迁移/回滚演练、P0 能力清单与 ADR 门禁 |

---

## 2. 差距总览（P0 盘点时点快照）

| 基线领域 | 当前状态 | 已有基础 | 主要差距 | 关联里程碑 |
|---|---|---|---|---|
| CLI / 兼容层 | 已具备 | 8 核心命令 + 42 别名、迁移指南、弃用开关 | 命令 handler 仍直接调用旧模块，不是统一 Service API 的薄客户端 | M4 |
| 配置 | 已具备 | `apelock.toml` schema v2、`[profiles.*]`、explain/migrate | 没有 `PackagingProfile` 版本/CRUD/模板/导入导出；Profile 命名冲突 | M0、M3 |
| Core 模型 / 契约 | 部分具备 | `context.py` 6 个 Context、`error_codes.py`、`config_v2` | 缺 `RuntimeContext/UserContext/TaskContext`；缺统一 `Result[T]`、`ServiceError`、ID 规则、Request/Response Schema、API 版本与契约测试 | M1 |
| Service Host / 通信 | 未实现 | Web 中心的 HTTP 服务与认证、`licserver` | 无本地 Service Host、无 RPC/Session/握手/事件网关/服务注册；入口之间不能共享任务 | M2 |
| Application 编排 | 部分具备 | `ProjectService`、`project scan`、`packplan_preview`、`packdeps`、打包中心构建队列/SSE/重试 | 无 WorkflowEngine、TaskManager、PreflightService、ProfileService、ArtifactRegistry、EventDispatcher；无跨阶段编排、取消、审批、恢复 | M3 |
| 八大 Service | 部分具备 | 8 个领域的底层模块与 CLI 命令均已存在 | 仅 `ProjectService` 是服务类；其余是函数/CLI handler/Web 路由，无统一 Service 接口、适配器生命周期、Engine 注册表 | M4 |
| Adapter / 引擎 | 部分具备 | 各引擎可用；资源 ONNX/RKNN/C Loader 适配器已有 | 无统一的 Adapter 契约和 CapabilityRegistry；`support_matrix` 是能力矩阵但未接入入口 | M4 |
| Packaging Center | 语义不一致 | 现有 Web 打包分发中心功能较完整（构建/许可/发版/交付/租户/审计/报表） | 目标形态是本地桌面工作区（9 个中心、向导+高级双模式、连接 Service Host）；当前没有桌面 GUI、项目中心、保护中心、Runtime/资源中心、Profile 管理、统一任务中心 | M5 |
| MCP Server | 已具备（P5/M7 本地） | `mcp_server.py` + `mcp_host_tools.py`：26 工具（旧 13 兼容 + 13 业务意图经 Host）、5 Resources、3 Prompts、R3/R4 审批/脱敏/审计 | 远程 Streamable HTTP 不在 GA（独立安全评审） | M7（P5 已完成） |
| VS Code / PyCharm | 已具备（P7/M6） | `apelock/ide/`（契约/生成/构建）、`ide/vscode/`（扩展+Node harness）、`ide/pycharm/`（纯 JDK 核心+PyCharm 平台 UI+`ApeLockCli`） | 仅连接本机统一 Host 的轻量入口；远程 IDE 不在 GA 范围 | M6（P7 已完成） |
| 权限 / 安全 / 审计 | 部分具备 | Web 中心有账号/RBAC/租户/CSRF/限流/审计哈希链 | 基线 4 角色与现有 5 角色不一致；无 R0–R4 风险分级、人工审批、CapabilityRegistry；CLI/MCP 无统一权限与审计 | M2、M7 |
| 持久化 | 部分具备 | `apelock.toml`；打包中心 JSON 文件 + 内存台账 | 无统一 Project/Task/Workflow/Artifact/Audit 存储（基线 ADR 倾向 SQLite）；无崩溃恢复模型 | M1、M3 |
| 协议与容器 | 已具备（领先） | ABX v3（`APELOCK_ABX_V3=1` 灰度）、LIC v4（默认）、KRL、APE-ASSET v1 + Python/Rust/K230 适配器 | 仅剩环境/工具链复验债（见 §7）；需冻结为“已实现基线”，不再重复建设 | M0 |
| 测试与发布 | 已具备（P8/M8） | 166 个测试文件（P8 后）、S4–S8 专项门禁、P0 能力清单/ADR 门禁、P6 桌面回归、P7/P8 IDE 与跨入口/发布物/回滚/性能基线测试 | 工具链缺失项显式 skipped-env（Node/JDK/PyCharm 平台），在具备环境复跑（见 §7） | M8（P8 已完成） |

---

## 3. 分层差距（L1–L7，P0 盘点时点快照）

### L1 产品接入层

| 组件 | 当前状态 | 差距 |
|---|---|---|
| CLI | 已具备 | 8 核心 + 42 别名完成；当前是“进程内直接调模块”，不是 Service Host 客户端；基线允许过渡期使用进程内 Application API，但最终应收敛到统一 Service API |
| Packaging Center | 语义不一致 | 现有 `packaging/` 是**多租户 Web 打包分发中心**（SaaS 形态）；基线要求的是**本地桌面工作区**，且通过本地 RPC 连接 Service Host；无桌面窗口、9 个功能中心、向导/高级模式、Profile 管理 |
| MCP Server | 部分具备 | 已有 13 个任务型工具；未接入 Service Host，未按业务意图分组，缺 Resources/Prompts/审批/审计/脱敏 |
| VS Code 插件 | 未实现 | 仓库无任何扩展工程 |
| PyCharm 插件 | 未实现 | 仓库无任何插件工程 |
| 现有 GUI / WebUI | 语义不一致 | `gui.py` 是 v1.3 Tkinter 单文件保护器；`webui.py` 是本机单机 Web（构建/签发/doctor）；均不是基线的 Packaging Center |

### L2 通信与接入层

| 基线组件 | 当前状态 | 说明 |
|---|---|---|
| Service Host | 未实现 | 无本地常驻服务、依赖注入/服务注册/健康检查/生命周期管理 |
| RPC Server/Client | 未实现 | 无 JSON-RPC 2.0 本地 RPC；当前只有各模块自带的 HTTP 服务（打包中心）与 CLI 进程内调用 |
| Session Manager | 未实现（中心有独立 session） | 打包中心有 Web 会话，但不跨入口、不能用于本地 Service Host |
| Access Control | 部分具备 | 仅打包中心 Web 有角色校验；非统一权限中间件，无风险等级与审批 |
| Event Gateway | 部分具备 | 打包中心有构建日志 SSE（`build_events.py`），仅限 Web 构建详情；无跨入口事件订阅/游标/重放 |
| Service Registry | 未实现 | 无服务/适配器/能力注册中心 |

### L3 应用编排层

见 §4.2 组件逐项差距。关键结论：当前只有**单阶段构建队列**和零散的项目扫描/预检函数，没有跨阶段工作流引擎。

### L4 业务服务层

见 §4.1。八个领域能力都有底层实现，但只有 `ProjectService` 有服务类；其余领域不是统一 Service API。

### L5 适配层与 L6 引擎层

- 引擎层（L6）已具备且是本项目最强资产：Cython/Nuitka/VM/dyn/harden/编码变换、许可签发与门禁、资源容器、Runtime 构建、签名与交付。
- 适配层（L5）只完成了资源协议适配器（`asset_protocol.py`、`asset_adapters.py`、`mcu/apelock_mcu.py`、Rust `ape_asset.rs`）和 CLI 路由封装。
- 缺口：统一 Adapter 生命周期（兼容性检查 → 计划 → 执行 → 验证 → 报告）、Engine Registry、各 Service 的 Adapter 包装、CapabilityRegistry。

### L7 基础设施层

| 基线能力 | 当前状态 | 差距 |
|---|---|---|
| 配置 | 已具备（schema v2） | 需增加 PackagingProfile 与版本；迁移旧 `apelock.yaml`/`apelock.json` 已有；`secrets` 已是引用形式 |
| 持久化 | 部分具备 | 打包中心用 JSON 文件 + 内存 `_BUILDS`；无统一 SQLite/仓库层保存 Project/Profile/Workflow/Artifact/Audit |
| 文件系统 / 路径校验 | 部分具备 | 打包中心有上传/产物路径校验；交付/运行时各有校验；基线的“服务端统一规范化 + 根目录限制”未形成统一入口 |
| 进程管理 / 日志 | 部分具备 | 打包中心有构建 worker/日志轮转；无 Host 生命周期与统一日志 |
| 密钥引用 | 已具备（局部） | `context.py` 强制 `file:/env:/kms:` 引用；`config_v2` 有 `SECRET_REF_RE`；需统一到 Keystore 抽象并在 Profile/Service 层贯通 |
| 任务存储 | 部分具备 | 打包中心磁盘 `status.json` + 内存台账；无统一任务表/恢复语义 |

---

## 4. 八大 Service 与 Application 组件差距（P0 盘点时点快照）

### 4.1 八大业务 Service

| Service（基线） | 当前可复用实现 | 当前状态 | 差距 |
|---|---|---|---|
| ProjectService | `project_service.py`、`depscan.py`、`packmap.py`、`config_v2.py`；CLI `project init/scan/config/migrate` | 部分具备 | 已有服务类，但接口只覆盖 init/scan/config/migrate；缺独立 `inspect_project`、`analyze_dependencies`、`check_compatibility`、`get_config` 的稳定契约；无项目注册/持久化 |
| ProtectService | `protect_config.py`、`packer.py`、`core.py`、`flatten.py`、`dynenc.py`、`vmenc.py`、`harden.py`；CLI `protect` | 部分具备 | 无 Service 类；`create_plan/validate_plan/execute_protection/get_capabilities` 未形成统一 API；无 Engine Registry |
| BuildService | `buildcmd.py`、`native.py`、`nuitka_tool.py`、`cython_tool.py`、`package.py`、`buildscript.py`；打包中心构建 worker | 部分具备 | 无 Service 类；CLI `build` 与 Web 中心构建是两套入口；缺 `verify_artifacts`、取消、统一状态/报告；无构建计划模型 |
| LicenseService | `license.py`、`license_center.py`、`license_offline.py`、`licgate.py`、`licclient.py`、`licserver.py`、`krl.py`、`ops` | 部分具备 | LIC4/KRL 协议已落地；无 Service 类；`issue/verify/activate/revoke/get_status` 分散在 CLI handler、中心 API 与 `ops` 存储；密钥引用与审计未统一 |
| AssetService | `assets.py`、`asset_protocol.py`、`asset_delta.py`、`asset_shim.py`、`asset_adapters.py`、`mcu/apelock_mcu.py` | 部分具备 | 逻辑协议和适配器已完成；无 Service 类；`scan/package/verify/bind/get_manifest` 未作为统一 API 暴露；ONNX/RKNN 依赖外部 SDK |
| RuntimeService | `rt.py`、`rtpack.py`、`rtsig.py`、`rust_rt.py`、`mcu.py`；CLI `runtime`；ApeBox Rust | 部分具备 | 无 Service 类；`detect/build/validate/get_compatibility` 未统一；Desktop 与 MCU/K230 适配边界有实现但无统一注册/能力输出 |
| DeliverService | `deliver.py`、`manifest.py`、`abx_v3.py`；打包中心 release/delivery；ApeBox | 部分具备 | 无 Service 类；`create_plan/validate/create/verify/audit` 分散在 `deliver` CLI 与中心发版/交付；ABX v3 写端仍为灰度开关 |
| DoctorService | `doctor.py`、`smoke.py`、`support_matrix.py`、`error_codes.py`；CLI `doctor` | 部分具备 | 无 Service 类；环境/项目诊断、冒烟、报告生成是函数级能力；无统一 `get_report` 契约 |

### 4.2 Application 组件

| 组件（基线） | 当前对应实现 | 当前状态 | 差距 |
|---|---|---|---|
| PackagingService | CLI `build`/`deliver` handler；打包中心 `_api_submit_build` | 部分具备 | 无“创建/校验 Profile → 创建工作流 → 执行/查询/取消/重试”的编排入口；Profile 校验仅有配置校验 |
| WorkflowEngine | 无；打包中心只有 queued→building→completed/failed 单阶段状态 | 未实现 | 缺完整状态机（created/validating/ready/running/waiting_approval/succeeded/failed/partial_failed/canceled）、阶段依赖、条件阶段、审批暂停、失败恢复、取消 |
| PreflightService | `project scan`、`packplan_preview`、`packdeps`、`deliver-check`、`doctor` | 部分具备 | 检查器分散，输出非统一 `ValidationIssue` 列表；未按 PackagingProfile 聚合 |
| TaskManager | 打包中心内存 `_BUILDS` + 磁盘 `status.json`、`retry` | 部分具备 | 无统一任务表/队列/并发策略/取消/历史查询；无 `task_id` 与 `trace_id` 贯穿；重启恢复只有构建队列的局部处理 |
| ArtifactRegistry | 构建状态/发版记录中的产物与 SHA-256 | 部分具备 | 无通用产物登记（类型、来源 Build、Profile、验证状态、存储位置）；跨资产/许可/交付物不统一 |
| ProfileService | `config_v2` 的 `[profiles.*]`、`--explain` | 部分具备 | 只是项目保护配置档；无 PackagingProfile 的 CRUD、Schema 版本、预设模板、复制、导入导出、迁移 |
| EventDispatcher | `packaging/build_events.py`（SSE 日志/状态） | 部分具备 | 仅 Web 构建详情；无统一事件类型、订阅/游标/重放/断线恢复；CLI/MCP/GUI 无共享事件通道 |

### 4.3 Core 数据模型与 Context

`apelock/context.py` 当前有 6 个 Context：`ProjectContext`、`ProtectionContext`、`BuildContext`、`LicenseContext`、`AssetContext`、`DeliveryContext`。对照基线需要的 8 个 Context：

| 基线 Context | 当前情况 | 需补/需对齐 |
|---|---|---|
| ProjectContext | 已有 | 字段需对齐 `project_id`、`config_path`、`python_version`、`entry_points`、源码/依赖摘要等；当前是 root/name/entry/config/modules/risks |
| BuildContext | 已有 | 缺 `build_id`、`target_platform`、`target_arch`、`build_mode`、`profile_id`、`runtime` 等 |
| LicenseContext | 已有 | 缺 `product_id`、`license_type`、`machine_limit`、`expiry_policy`、`feature_permissions`、`key_reference` 等语义字段 |
| AssetContext | 已有 | 缺 `asset_set_id`、`source_roots`、`include/exclude`、`encryption_profile`、`binding_policy` |
| RuntimeContext | 缺失 | 新建：`runtime_id/type/target_platform/target_arch/abi/version/capabilities` |
| DeliveryContext | 已有 | 需对齐 `delivery_id/format/manifest_policy/signing_key_ref/output_path/verification_policy` |
| UserContext | 缺失 | 新建：`principal_id/type/roles/permissions/session_id/scope` |
| TaskContext | 缺失 | 新建：`task_id/workflow_id/stage/attempt/cancel_token_ref/trace_id` |

其他 Core 缺口：
- 无统一 `Result[T]`、`ServiceError`、`ValidationIssue`、`Report`、`TaskInfo`、`TaskEvent`、`ArtifactInfo`、`CapabilityInfo` 模型。
- 有 `error_codes.py` 的 `ExitCode`（CLI 退出码），但没有面向 Service API 的错误码/分类/可重试标记/脱敏规则。
- 无显式 ID 生成与校验规则（`project_id`、`profile_id`、`workflow_id`、`task_id`、`build_id`、`artifact_id`、`trace_id`）。
- 无 JSON Schema/OpenAPI 等契约源，也无 Schema 版本兼容测试。

---

## 5. 基线 Milestone 对照

| Milestone（基线） | 基线核心交付物 | 当前证据 | 状态 | 剩余工作 |
|---|---|---|---|---|
| M0 现状盘点与架构冻结 | 基线文档、现状清单、Schema 草案、ADR | S0–S8 已有 CLI/配置/协议盘点；基线文档 V2.0-BL-1.0 已纳入仓库；协议规范已定稿；P0 已落地 `docs/ADR_V2_ARCHITECTURE.md`（ADR 001–010 / D-A1–A9）、`docs/CAPABILITIES.md` 与 `apelock/capabilities.py`（`doctor capabilities` / MCP `service_info.capability_registry`） | 已完成（P0；人工评审签字待补） | 补齐 §6 评审签字栏；后续阶段按 ADR 修订规则追加记录 |
| M1 Core 与 Service API | Core 包、Schema 仓库、Service Protocol、契约测试 | `apelock/core_v2/models.py`、`schemas.py`（`export_schemas`/`validate_payload`/`negotiate_api_version`）、`context.py` 9 Context、`tests/test_p1_core.py`、`tests/test_context.py` | ✅ 完成（MVP-1） | 后续字段变更随 API/SCHEMA 版本演进；OpenAPI/Typed SDK 生成由 P7 IDE 插件按 `export_schemas()` 产出 |
| M2 Service Host 与通信层 | Service Host、RPC SDK、认证/权限中间件、事件通道、健康检查 | `apelock/service_host/host.py`（loopback 127.0.0.1 随机端口 + Host token + session）、`rpc_client.py`、`cli_pkg/_service_cmd.py`、`tests/test_p2_host.py`、`docs/SERVICE_HOST.md` | ✅ 完成（MVP-1，loopback HTTP 备选） | Named Pipe / Unix socket IPC 作为后续传输插件；远程访问不在本地 Host 范围 |
| M3 Application 与 Workflow | Workflow Engine、Packaging API、Preflight、Profile 管理、Task Repository、Artifact Registry | `service_host/{store,workflow,app_services,pipeline,events}.py`（SQLite WAL、状态机/CAS/恢复/重试/幂等、Preflight/Profile/Artifact/Packaging/Event）、`tests/test_p3_workflow.py` | ✅ 完成（MVP-1，串行阶段） | 并行阶段/条件分支/自动审批暂停恢复按后续演进；当前 R3/R4 审批由方法调用前 Gate 强制 |
| M4 八大 Service 适配与兼容迁移 | 八大 Service 实现、Adapter 注册表、旧 CLI 兼容层、迁移报告、回归测试 | `service_host/services.py` 八大 Service（31 方法）、`registry.py`（10 Adapter/EngineRegistry/CapabilityRegistry）、CLI 核心命令经 Host `cli.run` 兼容通道、`tests/test_p4_services.py`、`docs/SERVICE_HOST.md` | ✅ 完成（MVP-1） | 已有 Web 打包中心内部处理器保持独立产品形态（D-A1），不强行改为本地 Host 客户端；新入口统一走 Host |
| M5 Packaging Center | 完整可视化打包工作台、向导/高级模式、任务/Profile/报告管理 | `apelock/desktop/{workspace,bridge}.py`（本地进程 + loopback 随机端口/令牌 Web 视图 + 方法白名单）、`apelock/desktop/ui/`（零构建静态页：向导 5 步 + 高级 12 中心 + 任务中心）、`cli_pkg/_desktop_cmd.py`（`desktop start/status/stop`）、`docs/DESKTOP_WORKSPACE.md`、`tests/test_p6_desktop.py`；与现有 `packaging/` Web 中心按 D-A1 共存不合并 | ✅ 完成（MVP-2/P6） | 中心页面随新 Service 方法增量接入；IDE 插件（M6）与远程接入另立安全评审 |
| M6 VS Code 与 PyCharm 插件 | 两个插件包、共享 RPC SDK/Schema、IDE 兼容矩阵 | `apelock/ide/{catalog,codegen,build}.py`（共享契约/生成 TS·JS·Java 客户端/确定性构建）、`ide/vscode/`（扩展 + Node harness）、`ide/pycharm/`（插件 + `ApeLockCli` harness）、`docs/IDE_PLUGINS.md`、`tests/test_p7_ide.py` | ✅ 完成（P7/M6） | 完整 PyCharm UI 编译需平台 jars（缺则 skipped-env）；远程 IDE 接入另立安全评审 |
| M7 MCP Server 与安全体系 | MCP Server、Tools/Resources/Prompts、权限/审批/审计、安全测试 | `mcp_server.py` + `mcp_host_tools.py`：26 工具（旧 13 兼容 + 新 13 经 Host）、5 Resources、3 Prompts、R3/R4 审批/脱敏/审计、`tests/test_p5_mcp_host.py`、`tests/test_p8_ga.py` 安全回归、`docs/MCP_SERVER.md` | ⏳ 部分完成（本地 stdio 已落地） | 远程 Streamable HTTP 不在 MVP-1/GA（ADR-007 独立安全评审）；持续补充恶意参数/路径穿越安全测试 |
| M8 集成验收与 V2.0 发布 | RC、安装包、插件包、MCP 部署包、测试报告、升级运维文档 | X01–X10（`tests/test_p8_ga.py`）、`scripts/{release_manifest,verify_release_artifacts,ide_plugin_drill,perf_baseline}.py`、`docs/{GA_ACCEPTANCE,RELEASE_NOTES_V2.0,OPERATIONS,IDE_PLUGINS}.md`、CI `ide-ga` 与 release `ide-plugins`/`release-manifest` 任务 | ✅ 完成（P8/M8） | 发布物校验/SBOM/已知限制/回滚演练全落地；远程 MCP 与 Web 中心合并仍为公开范围外 |

> 结论：基线 M0–M8 中，**M1–M8 已随 MVP-1（P1–P5）、MVP-2（P6）与 V2.0 GA（P7–P8）落地**（M0 评审签字待补；M7 远程模式不在范围内）。S0–S8 覆盖的 CLI/配置/协议重构与 V2.0 平台服务化、工作流编排、统一权限审计、四入口接入（CLI/MCP/Desktop/IDE）已闭环；验收见 `docs/GA_ACCEPTANCE.md`。

---

## 6. 语义冲突与必须冻结的决策

| 编号 | 冲突/问题 | 现状 | 建议基线 | 影响 |
|---|---|---|---|---|
| D-A1 | **Packaging Center 同名不同物** | 基线：本地桌面工作区，GUI 核心入口；现有：`apelock center` 多租户 Web 打包分发 SaaS（`docs/PACKAGING_CENTER.md`） | 现有 Web 产品保留为“打包分发中心（Center 运营台）”；新桌面端使用基线定义，文档/界面/代码包名区分；不在首期合并两者 | M5、M7、文档 |
| D-A2 | **Profile 三义** | 基线 `PackagingProfile`（保护/构建/资源/Runtime/授权/交付组合策略）；`config_v2` `[profiles.*]` 是保护配置档；全局 `--profile FILE` 是构建性能采样（`build_profile.py`） | 基线组合策略统一称 `PackagingProfile`（`profile_id`）；`config_v2` 配置档在文档中称“配置档（config profile）”；旧 CLI 参数不改名，新接口不再复用 `profile` 字样 |
| D-A3 | **角色体系不一致** | 打包中心：`admin / tenant_admin / operator / viewer / customer`（`packaging/accounts.py`）；基线：`Viewer / Developer / Release Manager / Administrator` | 不破坏现有 Web 账号；Service Host 用基线四角色，并给出映射表和权限矩阵；`customer` 仅保留在 SaaS 账号域；MCP/Agent 作为独立 principal 受权限约束 | M2、M7 |
| D-A4 | **任务状态模型不一致** | 打包中心：`queued / building / completed / failed`（+ retry）；基线：`created / validating / ready / running / waiting_approval / succeeded / failed / partial_failed / canceled` | 以基线 WorkflowRun 状态为权威；打包中心构建状态作为旧视图/适配器做映射，不反向污染新状态机 | M3、M5 |
| D-A5 | **配置与 Profile 边界** | 已有 `apelock.toml` schema v2 且包含 `[profiles.*]`、`protection/build/assets/delivery/...` | 不新增第二份项目配置文件；在 schema 版本演进中增加 `PackagingProfile` 引用/版本/校验规则；Profile 不保存私钥明文，只存 `key_reference` | M0、M1、M3 |
| D-A6 | **Service Host 通信实现** | 基线 ADR-002：JSON-RPC 2.0，IPC 优先、localhost HTTP 受控备选 | M0 评审冻结具体传输：优先 Windows Named Pipe/Unix Domain Socket；首期若用 loopback HTTP，必须绑定 127.0.0.1、随机会话令牌、来源校验与权限中间件 | M2 |
| D-A7 | **Packaging Center GUI 技术栈** | 现有 `gui.py` 是 Tkinter 单文件工具；`packaging/` 是服务端渲染 HTMX Web UI | M0 冻结桌面壳方案；原则：GUI 只是 Service Host 客户端，不嵌入引擎与业务规则；可复用现有 Web UI 资产但不得让 Web 中心成为上级控制器 | M5 |
| D-A8 | **MCP 旧工具兼容** | 现有 13 个工具被 `MCP_SERVER.md` 与 WorkBuddy connector 依赖 | 新 MCP 工具按业务意图分组；旧 13 个工具保留为兼容别名/薄包装并标注弃用期，避免已有接入一次性失效 | M7、文档 |
| D-A9 | **能力状态口径** | 现有 README/CLAIMS 与基线“规划能力”混在一起容易被误读 | 能力必须标注 `implemented / verified / partial / planned / skipped-env`；`CapabilityRegistry` 成为运行时单一真源，文档声明与之对齐 | M0、M1、M8 |

---

## 7. 验证债与环境依赖（不是架构缺口，但必须收口）

以下项已在 S8 记录，属于“代码已写但本机无法完全验证”，不应在新架构推进中被误当作通过。2026-12-20 收口复跑更新了各行状态（仍未具备的环境继续保持跳过，不计入通过）：

| 项 | 现状 | 需要的环境/动作 |
|---|---|---|
| `apelock_runtime/apelockrt.pyd`（C 运行时 + Rust 运行时） | **已收口（2026-12-21）**：本机 MSVC 14.44.35207 + Windows SDK 10.0.26100 就绪，用 `keys/private.pem` 经 `build-runtime` 重建 `apelockrt.cp310-win_amd64.pyd` 并整目录重签（含 `apelockrt.pub`），`verify_runtime_dir=True`；`cargo build --release` 构建 `apelock-rt.exe`（0.1.0）并同密钥签名，`rust_rt.py` pinned 对齐 `9fc424…` 实现 C/Rust 统一信任根。`test_v11115::TestLicWrapRtC`、`test_v11127`、`test_v1158_runtime_health`、`test_v1161_rust_rt` 共 63 tests 全绿（1 skip），默认 `runtime check` exit 0。旧裸名 `apelockrt.pyd`（abi_match=False）保留但 import 优先选中新 ABI 版本，不影响验证 | 其它 Python ABI（3.9/3.11/3.12/3.13/3.14）在本机无对应解释器，仍按设计 skip；在具备多版本与 MSVC 的 CI runner 复跑矩阵 |
| CPython 3.10 无 `tomllib` | **已收口**：`scripts/audit_bundle.py` 在 `<3.11` 回退 `apelock.toml_subset`；本机 Python 3.9 回退路径与 Python 3.12 `tomllib` 路径均实测 `sbom.json` 含 Python 版本 | 保留 CI 多版本复跑 |
| `ruff` / `cargo clippy` | **本机已复跑通过**（2026-12-20）：ruff 0.14.5 `ruff check apelock tests benchmarks scripts` exit 0；cargo 1.99.1 对 `apebox` 与 `rust` 两 workspace `clippy --release -- -D warnings` exit 0，`cargo fmt --check` 通过 | CI 继续作为权威门禁；`apebox-build.yml` clippy 保持硬门禁 |
| Java/C#/C LIC4 门禁 | **Java/C# 本机已复跑通过**：`javac/java 1.8.0_302` + `dotnet 10.0.100-rc.1`，`tests/test_lic4_implementations.py` + `tests/test_lic4_krl_vectors.py` 36 passed（无 skip）；C Loader 编译仍因无编译器 skip（见下行） | 在具备编译器/SDK 的 CI runner 复跑完整矩阵 |
| C Loader 编译测试 | **已收口（2026-12-21）**：本机 MSVC 14.44 + Windows SDK 10.0.26100 就绪；`tests/test_asset_protocol.py::TestCLoader` 补 MSVC 探测分支（`msvc_env.ensure_msvc_env()` + `cl.exe /TC /utf-8 /Fe:`），`test_loader_compiles_and_reads_container` 用 MSVC 真正编译并执行通过（不再 skip） | CI 继续在 gcc/clang 与 MSVC 双腿复跑 |
| ONNX/RKNN 适配器 | 本机无 ONNX Runtime/RKNN SDK，相关用例仍 skip | 专有环境或 mock + 真机复验 |
| K230/MCU 真机 | 本机无设备，协议适配器与夹具已对拍，真机回归仍 skip | 真机环境执行 MCU 门禁 |
| PyCharm 完整 UI 编译 | 本机无 PyCharm 平台 jars，编译用例记 skipped-env | 设置 `APELOCK_PYCHARM_HOME` 的 CI/本机复跑 |

> 推进原则：新增里程碑的出口验收必须区分“通过 / 跳过（原因）/ 失败”，跳过不能计入通过；每个新阶段在 CI 矩阵中固化。

---

## 8. 开发计划

### 8.1 实施原则

1. **复用引擎，不重写引擎**：保护、构建、许可、资源、Runtime、交付、诊断的既有实现是资产；新架构只做 Service 包装、编排和契约。
2. **兼容面冻结**：42 个旧 CLI 命令别名、8 个核心命令、`apelock.toml` schema v2、既有 LIC/ABX/APE 产物可读性不得回归；新增能力优先加开关/灰度，默认路径改变前必须有差分测试。
3. **契约先行**：M1/M2 的模型、Schema、错误码、权限模型先冻结，再并行开发 M5/M6/M7；不允许各入口私建任务状态或 Profile Schema。
4. **每阶段可验收**：每个工作包都同步更新能力清单、文档状态与测试；文档不得把 planned 写成已实现。
5. **边界保持**：ApeBox 仍是用户态交付运行壳，不承担代码变换/构建；K230/MCU 不依赖 Rust ApeBox；现有 Web 运营台与本地 Packaging Center 分阶段共存，不强行合并。
6. **兼容仓库约束**：新模块遵守测试预算（`tests/test_module_size.py`）、Python 支持范围（`support_matrix.py`）、零/少第三方依赖取向；每新增模块同步预算与测试清单。

### 8.2 阶段总表（对应基线 M0–M8）

| 阶段 | 对应基线 | 目标 | 主要工作包 | 规模（单人粗估） | 前置 | 出口验收 |
|---|---|---|---|---|---|---|
| P0 | M0 收尾 | 冻结架构决策、术语与能力清单 | ADR 001–010 与 D-A1–A9 裁决；能力清单单一真源；基线评审签字；文档状态口径 | S（约 1–2 周） | 无 | 无未决 P0 决策；ADR/清单/本文合并；基线状态更新为已冻结。**状态：已完成（2026-12-19）；人工评审签字待补** |
| P1 | M1 Core 与 Service API | 统一模型、Context、Schema、契约测试 | 新建 Core 模型与结果/错误/ID；补齐 8 个 Context；JSON Schema 源；版本协商与契约测试 | M（约 2–4 周） | P0 | 契约测试通过；现有 `test_context` 不回归；入口无需 Engine 内部对象即可表达请求/结果 |
| P2 | M2 Service Host 与通信层 | 本地常驻服务与安全 RPC | Host 进程/服务注册/会话/握手/健康检查；JSON-RPC 2.0 传输；RPC 客户端 SDK；权限中间件雏形；Event Gateway；CLI `service` 扩展命令 | L（约 4–8 周） | P1 | 两个独立客户端同时连接；越权被拒；事件可订阅/游标；Host 重启可恢复；不兼容版本被拒绝 |
| P3 | M3 Application 与 Workflow | 可持久化、可恢复的工作流编排 | SQLite 存储层；TaskManager；WorkflowEngine 状态机；PreflightService；ProfileService；ArtifactRegistry；EventDispatcher；PackagingService | XL（约 8–12 周） | P1、P2（可先用内存适配启动） | 代表性项目从扫描走到产物登记；取消/重试/重启恢复通过；状态迁移与幂等测试通过 |
| P4 | M4 八大 Service 适配 | 把已有能力收敛到统一 Service API | 8 个 Service 类 + Adapter 生命周期 + Engine Registry + CapabilityRegistry；CLI handler 改为薄客户端；差分测试 | XL（约 8–12 周，可按 Service 并行） | P1–P3 | 8 个 Service 契约测试通过；42 命令兼容回归全绿；关键旧流程无回归 |
| P5 | M7 MCP 与安全体系 | 受控 AI/自动化入口 | MCP 改接 Service Host；业务意图工具；Resources/Prompts；角色/风险/审批；脱敏；审计；旧 13 工具兼容别名；stdio 优先 | L（约 4–8 周） | P1、P2、P3；建议先于 GUI | MCP 无法绕过 Host；敏感信息脱敏测试通过；R3/R4 审批生效；所有调用可审计 |
| P6 | M5 Packaging Center | 本地桌面可视化工作区 | 桌面壳 + Host 客户端；项目/检测/保护/构建/任务中心；Profile 管理；向导与高级模式；逐步接入资源/Runtime/授权/交付；报告导出 | XL（约 8–12 周） | P3；P4 可增量接入 | 代表项目用向导与高级模式完成构建和交付验证；跨入口任务状态一致。**状态：已完成（2026-12-19，MVP-2）** |
| P7 | M6 VS Code 与 PyCharm 插件 | IDE 内轻量开发入口 | 由 Schema 生成 TS/Kotlin 客户端；VS Code 插件；PyCharm 插件；命令/TreeView/工具窗口/状态栏/日志/交付验证；断连与协议不兼容提示 | XL（约 8–12 周，两插件可并行） | P1、P2、P3 | 两插件均可连接同一 Host；任一方创建的任务可在 GUI/其他入口查询；无直接 Engine 调用。**状态：已完成（2026-12-19，V2.0 GA/P7）** |
| P8 | M8 集成验收与发布 | V2.0 RC 与正式发布 | X01–X10 跨入口用例；并发/幂等/恢复/兼容回归；Host/插件安装升级回滚；MCP 安全；性能基线；SBOM/校验值/发布说明/运维文档；CI 矩阵补齐 | L（约 4–8 周） | P4–P7 | P0/P1 问题关闭；关键回归通过；发布物可校验；兼容矩阵与已知限制公开；回滚演练通过。**状态：已完成（2026-12-19，V2.0 GA/P8）** |

> 规模为按当前代码复用程度做的**相对量级**（单人、不含外部工具链等待与评审等待），不是日历承诺；P0 评审后再按实际人力与范围重估。

### 8.3 依赖与并行关系

```text
P0(M0) → P1(M1) → P2(M2) → P3(M3) → P4(M4) ──→ P8(M8)
                          │        │
                          │        ├─→ P5(M7 MCP/安全) ──┐
                          │        ├─→ P6(M5 桌面工作区) ──┼─→ P8(M8)
                          │        └─→ P7(M6 IDE 插件) ────┘
                          └──────────────────────────────→（P7 可在 P3 任务接口稳定后启动）
```

建议排期策略：
- **P0→P1→P2 不可并行后置**：接口、Schema、Host 是其他所有工作的前置。
- **P3 与 P4 可部分重叠**：P3 先做 Project/Protect/Build 链路；P4 的其余 Service 包装可随接口稳定逐步开展。
- **P5（MCP）建议先于 P6（桌面 GUI）**：MCP 现有 13 个工具是可立即改造的真实客户端，能最早验证 Host、权限、审批、审计和事件通道，投入小于桌面 GUI；完成后再把同一套 Service API 暴露给 GUI。
- **P6 与 P7 可并行**：两者都只依赖 Core Schema + RPC SDK + 任务/工作流接口；若人力有限，先 VS Code（基线 ADR-008 建议顺序）。
- **P8 必须等所有入口落地**，不接受“单入口演示代替跨入口验收”。

### 8.4 首批可开工任务包（P0–P2）

| 编号 | 任务包 | 具体产出 | 依赖 | 验收标准 |
|---|---|---|---|---|
| WP-0.1 | 架构决策与术语冻结 | 新增 ADR 记录（存放 `docs/ADR_V2_ARCHITECTURE.md` 或并入本文 §6）：ADR 001–010 + D-A1–A9 结论 | 无 | 10 项 ADR 均有决定/负责人/日期；Packaging Center、Profile、角色、任务状态命名无歧义 |
| WP-0.2 | 能力清单与状态治理 | 新增静态能力清单模块（建议 `apelock/capabilities.py`，后续演进为 CapabilityRegistry 的数据源）＋能力矩阵文档/测试 | WP-0.1 部分 | 能力项包含 `id/name/available/enabled/platforms/required_license/required_permission/status`；`doctor`/`service_info` 可输出；planned 与 implemented 分离 |
| WP-1.1 | Core 数据模型 | `apelock/core/`（或独立模块）中的 ID 规则、`Result[T]`、`ServiceError`、`ValidationIssue`、`Report`、`TaskInfo`、`TaskEvent`、`ArtifactInfo`、`CapabilityInfo`、状态枚举 | WP-0.1 | 必填/枚举/未知字段/错误结构/版本字段有契约测试；兼容 Python 支持范围与模块预算 |
| WP-1.2 | Context 补齐与对齐 | 在 `apelock/context.py` 增加 `RuntimeContext`、`UserContext`、`TaskContext`，对齐已有 6 个 Context 字段；保留引用-only 校验 | WP-1.1 | `tests/test_context.py` 扩展通过；PEM/裸 hex 仍被拒绝；字段映射表写入文档 |
| WP-1.3 | Schema 源与版本协商 | JSON Schema（或等效机器可读 Schema）＋校验/兼容测试；API 版本与不兼容变更规则 | WP-1.1 | Schema 单一真源；未知字段/必填/枚举/版本协商测试通过；文档引用 Schema 而非手写副本 |
| WP-2.1 | Service Host MVP | 新包 `apelock/service_host/`：服务注册、Host 启动、健康检查、Session/握手/版本、JSON-RPC 2.0 服务端；`apelock/rpc_client.py` Python SDK；CLI 扩展命令 `service start/status/stop` | WP-1.1–1.3 | 两个独立测试客户端同时连接；握手/版本不兼容拒绝；Host 重启后可重新连接；健康检查可用 |
| WP-2.2 | 权限中间件雏形 | 角色/风险等级 R0–R4 校验、权限矩阵、`trace_id` 与基础审计记录 | WP-2.1、WP-0.1 | 越权请求返回结构化 `ServiceError`；R3/R4 预留审批门；审计记录含 principal/trace_id/脱敏参数 |
| WP-2.3 | Event Gateway 雏形 | 事件发布/订阅、游标、断线重连、重复事件幂等处理 | WP-2.1 | 事件订阅/重连测试通过；不丢不重（或可去重）；事件与任务/trace 关联 |
| WP-3.1 | 任务持久化与状态机 | SQLite 存储层（Project/Profile/Task/Artifact/Audit 最小表）＋ TaskManager/WorkflowRun 状态迁移表 | WP-1.1、WP-2.1 | 状态迁移测试全绿；非法迁移被拒；模拟崩溃后可恢复或标记需处理；幂等键有效 |

**P0 执行状态（2026-12-19）**

- **WP-0.1 架构决策与术语冻结 — 完成**：`docs/ADR_V2_ARCHITECTURE.md` 记录 ADR 001–010
  的冻结结论、理由、边界与负责人/日期（架构组 / 2026-12-19），以及 D-A1–A9 裁决、
  角色映射、任务状态映射、术语冻结表与修订规则；人工评审签字栏在 §6 待补。
- **WP-0.2 能力清单与状态治理 — 完成**：`apelock/capabilities.py` 登记 35 项能力
  （26 项已实现/受限实现 + 9 项 planned；字段 `id/name/available/enabled/platforms/
  required_license/required_permission/status` 及扩展字段），`docs/CAPABILITIES.md`
  表格由 `tests/test_p0_capabilities.py` 锁定与模块一致；`apelock doctor capabilities
  [--all|--json]` 与 MCP `service_info.capability_registry` 同源输出，planned 与
  已实现分区展示；`apelock/cli_pkg/_capabilities_cmd.py` 为输出层，`_core_routes.py`
  仅增 2 行接线、`mcp_server.py` 仅增能力清单字段，旧字段与 13 工具不变。
- **验收证据**：`tests/test_p0_capabilities.py`（能力字段/状态口径/证据路径/权限矩阵/
  运行时 available·enabled/planned 分区/CLI JSON 与文本/MCP service_info/ADR 与
  文档同步）、`tests/test_module_size.py`、`tests/test_release_consistency.py`、
  `tests/test_claims_gate.py`、`tests/test_cli_docs_sync.py`、`tests/test_s8_release_gate.py`。
- **下一步**：人工评审签字后进入 P1（WP-1.1 Core 数据模型 → WP-1.2 Context 补齐 →
  WP-1.3 Schema 源与版本协商）。

**P7/P8 执行状态（2026-12-19，V2.0 GA）**

- **P7（M6 IDE 插件）— 完成**
  - 共享契约：`apelock/ide/catalog.py`（协议常量、方法白名单、8 个插件命令、
    角色表）；`apelock/ide/codegen.py` 由 `export_schemas()` 生成
    `ide/vscode/src/generated/rpcClient.ts|js` 与
    `ide/pycharm/.../generated/RpcClient.java`，`apelock ide generate --check`
    作为漂移门禁。
  - VS Code：`ide/vscode/{package.json,src/rpc.js,src/extension.js,test/harness.js}`
    （8 命令、任务 TreeView、状态栏、日志、断连/协议不兼容/审批提示；
    Node harness 驱动真实 Host）。
  - PyCharm：`ide/pycharm/`（`idea-plugin` + 工具窗口 + 8 Action + 纯 JDK
    核心 + `ApeLockCli` 无头 harness；完整 UI 编译需 `APELOCK_PYCHARM_HOME`
    平台 jars，缺则 skipped-env）。
  - 构建：`apelock/ide/build.py`（确定性 VSIX/插件 zip、工具链探测、
    `ToolchainMissing`/`BuildError`）、`apelock/cli_pkg/_ide_cmd.py` 与
    `parser_v2.py`（`ide generate|build|info`）。
  - 验收：`tests/test_p7_ide.py`（契约/生成/漂移/harness/打包/Java 安全扫描/
    CLI）。
- **P8（M8 集成验收与发布）— 完成**
  - 跨入口验收 X01–X10 + MCP 安全/发布物/安装升级回滚/性能基线/CI 门禁：
    `tests/test_p8_ga.py`、`docs/GA_ACCEPTANCE.md`。
  - 发布物：`scripts/release_manifest.py`（`release-manifest.json`、
    `sbom.cdx.json`、`SHA256SUMS`）、`scripts/verify_release_artifacts.py`、
    `scripts/ide_plugin_drill.py`、`scripts/perf_baseline.py`。
  - 文档：`docs/IDE_PLUGINS.md`、`docs/GA_ACCEPTANCE.md`、
    `docs/RELEASE_NOTES_V2.0.md`、`docs/OPERATIONS.md`、
    `ide/pycharm/README.md`。
  - CI：`.github/workflows/ci.yml` `ide-ga`（Node/Java/`ide generate --check`/
    `node --check`/`test_p7_ide`/`test_p8_ga`）；`release.yml` `ide-plugins` +
    `release-manifest`（清单/SBOM/校验/演练/`ga-release` 上传与 GitHub Release）。
  - 并发修复：`WorkflowEngine.create` 幂等查重+创建+记录加锁（X10 并发同键
    仅一次真实创建）；Host HTTP 服务器 backlog 提升（`request_queue_size`）。

### 8.5 每阶段统一门禁（Definition of Done）

- 代码：新增/修改模块遵循既有 CLI 分层与模块预算（`tests/test_module_size.py`），不得把大段逻辑塞进 `_main_parser.py`。
- 测试：新增功能必须有单元/契约测试；涉及 CLI 的更新 `docs/CLI参数完整手册.md` 并跑 `tests/test_cli_docs_sync.py`；涉及能力声明同步 `docs/CLAIMS.md`、`docs/COMPATIBILITY.md`、README 与能力清单。
- 回归：至少执行 `scripts/test_fast.py --smoke`、`tests.test_module_size`、`tests.test_release_consistency`、`tests.test_claims_gate`、`tests/test_cli_compat.py`、`tests/test_s8_release_gate.py`；触及 Rust 时跑 `cargo test --release`，CI 跑 clippy `-D warnings`。
- 文档：每完成一个工作包，更新本文 §5/§8 状态或单独任务台账；不把未验证项写成已通过。
- 跳过策略：工具链/设备缺失导致的 skip 必须记录原因与复跑环境，不能视为通过。

### 8.6 MVP 切分建议

| 交付批次 | 包含 | 用户可获得的能力 | 不包含 |
|---|---|---|---|
| **MVP-1（平台底座）** | P0–P4 + P5（MCP） | CLI 与 MCP 通过统一 Service Host 调用八大 Service；任务/工作流持久化、恢复、取消、重试；统一权限/风险/审计；旧 42 命令兼容 | 桌面 GUI、IDE 插件、远程 MCP |
| **MVP-2（可视化工作区）** | MVP-1 + P6（M5） | 本地桌面 Packaging Center：项目/检测/保护/构建/任务/Profile 管理，向导+高级模式 | IDE 插件 |
| **V2.0 GA** | MVP-2 + P7（M6）+ P8（M8） | 桌面、CLI、MCP、VS Code、PyCharm 五入口协同；集成验收与发布包（已完成，2026-12-19） | 远程 MCP（独立安全评审）、Web 运营台合并（不合并） |

---

## 9. 风险与应对

| 风险 | 表现 | 应对 |
|---|---|---|
| 把已有引擎能力当新任务重写 | 重复实现保护/构建/许可，破坏现有回归 | 每个工作包先列“复用模块 + 暴露 API”；只做 Service/Adapter 包装 |
| 新旧两套状态源并存 | 打包中心 `_BUILDS` 与新 Task 库各记一套，入口读到不同状态 | 新 WorkflowRun 为权威；旧中心状态只做适配视图；迁移期明确只读/单向同步 |
| Service API 过早冻结或频繁破坏 | 客户端/SDK/插件反复改 | M1 先稳定核心模型与版本策略；新增字段兼容，破坏性变更走新版本；契约测试锁行为 |
| 并行开发各自定义任务/Profile Schema | IDE/GUI/MCP 数据不一致 | M1/M2 统一 Schema 与 RPC SDK 后再启动 M5/M6/M7；共享契约测试 |
| 权限体系后置导致越权面 | MCP/GUI 先上线，无统一角色/审批/审计 | 权限中间件与 Host 同期落地；MCP 的 R3/R4 操作强制审批；审计贯穿 `trace_id` |
| 范围膨胀（桌面 GUI + 两个 IDE 插件） | 入口工作量吞掉平台底座 | 按 MVP 切分；MCP 先行验证；VS Code 先行；PyCharm 可并行/后置；不把 Web SaaS 改造塞进 M5 |
| 术语混用导致实现/测试对不上 | “Packaging Center”“Profile”“Task”在文档和代码中指向不同对象 | P0 先冻结术语（§6）；代码包名/接口名/文档表更新；评审记录 |
| 工具链与 CI 缺口被忽略 | 跳过项长期变“假通过” | §7 环境矩阵纳入 CI；skip 必须可见并跟踪；每阶段复跑工具链门禁 |
| 文档漂移与能力夸大 | 规划能力被外部当成已交付 | 能力清单单一真源 + 状态标签；`claims_gate` / 文档同步测试覆盖；发布说明区分 implemented/verified/planned |

---

## 10. 边界与不做清单

- 不重写保护、构建、许可、资源、Runtime、交付、诊断引擎；不为统一接口破坏现有 CLI 行为与产物格式。
- 不把现有 `apelock center` 多租户 Web 运营台强行改造成本地桌面 Packaging Center；两者按 D-A1 共存，分别定位。
- 不在首期实现 MCP 远程 Streamable HTTP；如需要，作为独立安全评审与部署项（基线 ADR-007）。
- 不把 `apelock.toml` 拆成第二套配置文件；Profile 只存 `key_reference`，不存私钥/令牌明文。
- 不让 MCP 直接访问 Engine、数据库或文件系统绕过 Service Host；IDE 插件不内嵌引擎或复制构建流程。
- 不承诺绝对防复制/不可恢复：临时目录清理、反调试、完整性检查只降低攻击面（基线 §1.3）。
- K230/MCU Runtime 不依赖 Rust ApeBox；ApeBox 不承担 ApeLock 的构建/代码变换职责。
- 不在本轮重启已收口的 S4–S8 协议边界；只补环境复验与文档状态，不重复设计。

---

## 11. 证据索引（P0 时点快照，2026-12-19）

> 说明：以下为 P0 完成时（MVP-1 之前）的核对清单；MVP-1（P1–P5）落地后的最新证据见 §12。

| 结论 | 证据 |
|---|---|
| CLI 8 核心命令 + 42 兼容别名 | `apelock/cli_pkg/parser_v2.py`、`compat.py`、`tests/test_cli_surface.py`、`tests/test_cli_compat.py`、`docs/MIGRATION_GUIDE.md` |
| 配置 v2 / 迁移 / explain | `apelock/config_v2.py`、`docs/CONFIG_SCHEMA.md`、`tests/test_config_v2.py` |
| Context 仅有 6 个 | `apelock/context.py`（Project/Protection/Build/License/Asset/Delivery）、`tests/test_context.py` |
| 仅 ProjectService | `apelock/project_service.py`；全仓检索无其他 `*Service` 业务服务类 |
| 无 Service Host/RPC/Workflow 等 | 全仓无 `ServiceHost/service_host/WorkflowEngine/TaskManager/ArtifactRegistry/PreflightService` 实现；仅有 `packaging` Web 服务与构建队列 |
| 打包中心形态与能力 | `apelock/packaging/server.py`、`center_http*.py`、`center_build_exec.py`、`center_build_store.py`、`build_events.py`、`wizard.py`、`accounts.py`、`docs/PACKAGING_CENTER.md` |
| MCP 13 个任务型工具 | `apelock/mcp_server.py`（`TOOLS` 列表、`tools/list`/`tools/call`）、`docs/MCP_SERVER.md` |
| 无 VS Code / PyCharm 插件 | 仓库根目录与子目录无 VS Code/PyCharm 扩展工程（无 `package.json`/Gradle 插件工程） |
| 协议进展（S4–S7） | `apelock/abx_v3.py`、`apelock/krl.py`、`apelock/license.py`、`apelock/asset_protocol.py`、`apelock/asset_adapters.py`、`docs/ABX_SPEC.md`、`docs/KEY_MANAGEMENT.md`、`docs/ASSET_PROTOCOL.md` |
| 测试与环境基线 | `tests/test_*.py` 共 154 个；`tests/smoke_modules.txt` 25 个；`docs/COMPATIBILITY.md` §7.6、`docs/RELEASE_RUNBOOK.md` |
| P0 冻结记录与能力清单 | `docs/ADR_V2_ARCHITECTURE.md`、`docs/CAPABILITIES.md`、`apelock/capabilities.py`、`apelock/cli_pkg/_capabilities_cmd.py`、`tests/test_p0_capabilities.py` |
| 基线与阶段记录 | `docs/ApeLock_V2.0_统一总体架构基线与Milestone实施计划.docx`、`docs/REFACTOR_EXECUTION_FLOW.md`、`docs/REFACTOR_TASK_BREAKDOWN.md` |

---

---

## 12. MVP-1（P1–P5）落地证据（2026-12-19）

| 交付 | 核心文件 | 测试证据 |
|---|---|---|
| P1 Core 模型与 Context | `apelock/core_v2/models.py`(353)、`schemas.py`(356)、`apelock/context.py`(319，9 Context)、`docs/CORE_MODELS.md`、`docs/CORE_SCHEMA.md` | `tests/test_p1_core.py`、`tests/test_context.py` |
| P2 Service Host/RPC/权限/审计 | `apelock/service_host/host.py`(912)、`rbac.py`、`events.py`、`apelock/rpc_client.py`、`cli_pkg/_service_cmd.py`、`service_host/__main__.py`、`docs/SERVICE_HOST.md` | `tests/test_p2_host.py` |
| P3 SQLite/Workflow/App 组件 | `service_host/store.py`、`workflow.py`、`app_services.py`、`pipeline.py` | `tests/test_p3_workflow.py` |
| P4 八大 Service/Adapter/CLI 薄客户端 | `service_host/services.py`（31 方法）、`registry.py`（10 Adapter + CapabilityRegistry）、`cli_pkg/parser_v2.py`（`service` 子命令）、`cli_pkg/_main_parser.py`（核心命令走 Host） | `tests/test_p4_services.py`（含 CLI 经 Host 与 `APELOCK_CLI_LOCAL=1` 差分） |
| P5 MCP 经 Host | `apelock/mcp_host_tools.py`（13 工具/5 Resources/3 Prompts）、`mcp_server.py`（共 26 工具 + resources/prompts 协议）、`docs/MCP_SERVER.md` | `tests/test_p5_mcp_host.py`、`tests/test_mcp_protocol.py` |
| 能力清单与文档同步 | `apelock/capabilities.py`（39 项：33 verified + 6 implemented + 0 planned）、`docs/CAPABILITIES.md`、`docs/CLI参数完整手册.md`（`scripts/gen_cli_docs.py` 重新生成） | `tests/test_p0_capabilities.py`、`tests/test_cli_docs_sync.py`、`tests/test_module_size.py` |

> 下一步（V2.0 GA 后）：按公开已知限制另行立项——远程 MCP 独立安全评审、
> 完整 PyCharm UI 在带平台 jars 环境复跑（当前 skipped-env）、工具链门禁
> 环境补齐（见 §7/§14）；P7/P8 已落地，见 §14。

---

## 13. MVP-2（P6）落地证据（2026-12-19）

| 交付 | 核心文件 | 测试证据 |
|---|---|---|
| 桌面工作区进程与安全边界 | `apelock/desktop/workspace.py`（loopback-only、256-bit 令牌、state 0600、Host/Origin 校验、静态白名单、2MiB 上限、`ensure_workspace`/`stop_workspace`）、`apelock/desktop/__main__.py` | `tests/test_p6_desktop.py`（`TestWorkspaceLifecycle`、`TestWorkspaceHttpSecurity`） |
| Host 桥接白名单与错误信封 | `apelock/desktop/bridge.py`（精确/前缀允许清单，禁止 `host.shutdown`/`cli.run`/`session.handshake`；`APPROVAL_REQUIRED`/`CONFIRMATION_REQUIRED`/`APPROVAL_INVALID`/`PERMISSION_DENIED` 提示；`info/methods_catalog/overview/report`） | `tests/test_p6_desktop.py`（`TestBridgePolicy`、`TestWorkspaceRpcIntegration`） |
| 工作台页面（向导 + 高级模式） | `apelock/desktop/ui/{index.html,app.css,app.js}`（零构建、零外链、无 localStorage 凭据、审批申请自动回填 `approval_id`、R4 二次确认） | `tests/test_p6_desktop.py`（`TestUiStaticFiles`） |
| CLI 与文档/能力同步 | `apelock/cli_pkg/_desktop_cmd.py`、`cli_pkg/parser_v2.py`（`desktop start/status/stop`）、`docs/DESKTOP_WORKSPACE.md`、`docs/CAPABILITIES.md`（`platform.packaging-center-desktop` → `verified`）、`docs/CLI参数完整手册.md`（重新生成） | `tests/test_p6_desktop.py`（`TestDesktopCli`）、`tests/test_cli_surface.py`、`tests/test_cli_docs_sync.py`、`tests/test_p0_capabilities.py` |

---

## 14. V2.0 GA（P7–P8）落地证据（2026-12-19）

| 交付 | 核心文件 | 测试证据 |
|---|---|---|
| P7 共享契约与生成 | `apelock/ide/catalog.py`、`codegen.py`（`export_schemas()` → TS/JS/Java）、`ide/vscode/src/generated/rpcClient.{ts,js}`、`ide/pycharm/src/main/java/com/apelock/ide/generated/RpcClient.java`、`cli_pkg/_ide_cmd.py`、`parser_v2.py`（`ide generate|build|info`） | `tests/test_p7_ide.py`（`TestIdeCatalog`、`TestIdeCodegen`、`TestIdeCli`） |
| P7 VS Code 插件 | `ide/vscode/package.json`、`src/extension.js`、`src/rpc.js`、`test/harness.js`、`README.md` | `tests/test_p7_ide.py::TestVscodeHarness`、`tests/test_p8_ga.py::TestX04VscodeHostFlow` |
| P7 PyCharm 插件 | `ide/pycharm/src/main/java/com/apelock/ide/*.java`（`ApeLockHostClient`/`ApeLockCore`/`ApeLockCli`/`ApeLockPanel`/8 Actions）、`resources/META-INF/plugin.xml`、`README.md` | `tests/test_p7_ide.py::TestPycharmHarness`、`TestPluginPackaging`、`tests/test_p8_ga.py::TestX05PycharmHostFlow` |
| P7 构建 | `apelock/ide/build.py`（确定性 VSIX/插件 zip、工具链探测、skipped-env） | `tests/test_p7_ide.py::TestPluginPackaging`、`TestIdeCli` |
| P8 跨入口验收 X01–X10 | `tests/test_p8_ga.py`（CLI/MCP/Desktop/VS Code/PyCharm × Host；安全/审批/并发/恢复/兼容/交付） | 同文件各 `TestX01`–`TestX10`、`TestMcpSecurityRegression` |
| P8 发布物治理 | `scripts/release_manifest.py`（清单/SBOM/SHA256SUMS）、`verify_release_artifacts.py`（摘要/大小/zip/SBOM/严格未登记文件）、`ide_plugin_drill.py`（Host/插件安装升级回滚）、`perf_baseline.py` | `tests/test_p8_ga.py::TestReleaseArtifacts`、`TestInstallUpgradeRollback`、`TestPerformanceBaseline` |
| P8 文档与门禁 | `docs/IDE_PLUGINS.md`、`docs/GA_ACCEPTANCE.md`、`docs/RELEASE_NOTES_V2.0.md`、`docs/OPERATIONS.md`、`docs/CAPABILITIES.md`（两台 `platform.ide-*` → verified，planned=0）、`.github/workflows/{ci,release}.yml`（`ide-ga`、`ide-plugins`、`release-manifest`） | `tests/test_p8_ga.py::TestCiAndDocsGates`、`tests/test_p0_capabilities.py`、`tests/test_release_consistency.py`、`scripts/release_rehearsal.py --skip-build --json` |
| 稳定性修复 | `apelock/service_host/workflow.py`（幂等创建加锁）、`apelock/service_host/host.py`（HTTP backlog 128） | `tests/test_p8_ga.py::TestX10ConcurrencyDelivery` |
| 2026-12-20 收口复跑 | 修复全量回归失败与竞态：`deliver.py` 透传 `lic_version`、Host/CLI 输出换行统一 LF、`_deny` 先消费受限请求体再关闭连接、`scripts/audit_bundle.py` 在 `<3.11` 回退 `toml_subset`、`ide/build.py` 文本资源 LF 归一、缺失/失效运行时用例按设计 skip 或断言真实 fail-closed 诊断 | Python 3.9.13 全量 `pytest tests -q`：2223 passed / 140 skipped / 0 failed（1 warning，494.75s）；Python 3.12.10 定向复跑：104 passed / 1 skipped；ruff 0.14.5、`cargo clippy --release -- -D warnings`、`cargo fmt --check`、Java 1.8.0_302 + .NET 10.0.100-rc.1 LIC4（36 passed）通过；体量预算未上调（总计 70910 ≤ 70912） |

---

## 15. P0–P8 收口后的残留项（2026-12-20 复核）

> 结论：P0–P8 的**功能与自动化验收已完成**，下列为流程性签字、明确范围外
> 事项与环境验证债；均不阻塞 V2.0 GA 的已交付范围，但不能记为“已解决”。

| 残留项 | 性质 | 当前状态 | 后续动作 |
|---|---|---|---|
| 架构/基线人工评审签字 | 流程 | ADR §6 与基线 docx 仍为“待签”（架构、研发、测试/安全负责人） | 由对应负责人签字；签字后转正式冻结基线，不影响 P1–P8 已交付 |
| 远程 MCP（Streamable HTTP） | 范围外 | GA 仅交付本机 loopback MCP；远程接入未实现 | 单独立项，先做认证/授权/网络边界安全评审 |
| Web 打包分发中心与桌面工作区合并 | 范围外 | 按 D-A1 共存，不合并 | 保持边界；如需合并另立迁移 ADR |
| 工具链与环境验证债 | 环境 | **基本收口（2026-12-21）**：ruff 0.14.5、`cargo clippy`/`cargo fmt`、Java 1.8 + .NET 10 LIC4、Python 3.9/3.12 `tomllib` 路径已复跑通过；本机 MSVC 14.44 + Windows SDK 10.0.26100 就绪，C 运行时 `apelockrt.cp310-win_amd64.pyd` 与 Rust `apelock-rt.exe` 已用 `keys/private.pem` 重建重签、C/Rust 统一信任根 `9fc424…`，C Loader 编译测试用 MSVC 真正执行通过（§7、§0 第 12 条）。仍缺 ONNX/RKNN SDK、K230 真机 | 在多 Python ABI + MSVC/LLVM 的 CI runner 复跑矩阵；专有 SDK/真机在对应环境复验 |
| 可选 SDK / 真机 | 环境 | ONNX/RKNN/K230 适配器已实现，缺 SDK/设备时 `available=false` | 在专有环境或真机复验；跳过项不计入通过 |
| Python 3.6/3.7 仅源码级支持、PyCharm 插件用 Java | 公开限制 | 已写入 GA 验收与发布说明；不阻塞 | 无；如需改变另立范围 |
| 单机性能基线 | 公开限制 | 阈值为宽松回归门限，不是容量承诺 | 需要容量结论时另做跨机压测 |
| 未跟踪工作区文件 | 交付卫生 | `.wbapp_*.genie`、`generated-images/` 未按约定纳入版本库 | 由用户自行保留或清理；不随 P7/P8 发布 |

> 本轮（2026-12-20）已补齐此前 ADR 核对中的四项实现缺口：ADR-002 的
> IPC 首选通道（`apelock/service_host/ipc.py` + `tests/test_p2_ipc.py`，
> ADR §7 R2）、ADR-007 / D-A8 的旧 13 MCP 工具弃用标注
> （`tests/test_p5_mcp_deprecation.py`，ADR §7 R3）、D-A3 的 Web→Host
> 运行时 RBAC 适配器（`apelock/service_host/web_rbac.py` +
> `tests/test_p2_web_rbac.py`）与 D-A4 的旧状态单向只读适配器
> （`apelock/status_adapter.py` + `tests/test_p3_status_adapter.py`，
> 后两项见 ADR §7 R4）；四项不再是残留项。远程 MCP 仍为范围外（见上表）。
>
> 裁决编号对应关系（避免误读状态表）：**D-A6「通信实现」即 ADR-002 的落地**，
> 裁决表（§2）记的是 P0 时点“首期可用 loopback HTTP 备选”的原始口径；
> 当前实现为 IPC 优先 + loopback HTTP 备选（R2），故 D-A6 已解决。
> **D-A8「MCP 旧工具兼容」** 同名裁决表记的是“需标注弃用期”的要求，
> 当前 13 个旧工具已带 `deprecated`/`deprecated_since`/`remove_after`/
> `migrate_to`（R3），故 D-A8 已解决。两者的 ⚠️ 仅存在于 P0 时点快照。

> 本机复验：`APELOCK_PYCHARM_HOME=D:/Dev/PyCharm` 下 P7 全量测试（含完整
> PyCharm 插件 jar 编译）与 P8 全量测试均通过；无 `skipped-env`。换到无
> Node/JDK/PyCharm 平台的环境时，相关项按 GA 文档记 `skipped-env`，不得计为通过。
> 2026-12-20 本次全量复跑环境未设置 `APELOCK_PYCHARM_HOME`（`D:/Dev/PyCharm`
> 不存在），完整 PyCharm UI 编译不计入本轮通过，仍按 skipped-env 记录。
