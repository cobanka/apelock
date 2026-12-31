# ApeLock V2.0 GA 验收矩阵（X01–X10）

> 状态：P8（M8）已落地；自动化验收与发布门禁的单一入口为
> `tests/test_p8_ga.py`（每项 X01–X10 均有对应 `test_xNN…` 方法），
> 跨入口测试辅助见 `tests/test_p7_ide.py`。
> 依据：`docs/V2_ARCHITECTURE_GAP_ANALYSIS.md` §8.4（P8）、
> `docs/GA_ACCEPTANCE.md`（本文）。

## 1. 验收范围

V2.0 GA = MVP-2（桌面工作区 P6）+ P7（VS Code / PyCharm 插件）+ P8（集成
验收与发布）。五个产品入口：CLI、MCP、Desktop、VS Code、PyCharm，全部经
统一 Service Host（loopback HTTP JSON-RPC，token + session + 四角色 RBAC +
R3/R4 审批 + 审计脱敏 + 事件游标 + SQLite WAL 持久化）。

不在 GA 范围（公开的已知限制）：远程 MCP（独立安全评审）、Web 打包分发
中心与桌面工作区合并（按 D-A1 共存不合并）、PyCharm 完整 UI 在无平台 jars
环境的编译验证（记 skipped-env）、Python 3.6/3.7 仅源码级支持、PyCharm
插件使用 Java 而非 Kotlin。

## 2. X01–X10 验收项

| 编号 | 验收目标 | 覆盖入口/路径 | 自动化测试（`tests/test_p8_ga.py`） |
|---|---|---|---|
| X01 | CLI 经统一 Host 完成 项目检查→预检→工作流创建（含幂等重放）→任务状态→产物校验→事件读取→健康检查 | CLI `service call` / `service events` | `TestX01CliHostFlow::test_x01_cli_full_flow` |
| X02 | MCP 业务意图工具与 Resources 经 Host 闭环；无权限工具被拒；异常 action 结构化 `INVALID_PARAMS` | MCP stdio (`tools/call`, `resources/read`) | `TestX02McpHostFlow::test_x02_mcp_workflow_and_resources` |
| X03 | 桌面工作区桥接：调用/概览/报告、viewer 拒绝且带提示、禁止方法在桥接层 `METHOD_NOT_ALLOWED`、参数伪造 role 不可提权 | DesktopBridge (`rpc/overview/report`) | `TestX03DesktopHostFlow::test_x03_desktop_flow_and_report` |
| X04 | VS Code 插件 headless harness：连接/检查/工作流幂等/跨入口确认/产物校验/TreeView/角色拒绝/协议不兼容提示 | VS Code 扩展 (`ide/vscode`) | `TestX04VscodeHostFlow::test_x04_vscode_inspect_workflow_verify` |
| X05 | PyCharm 插件核心 harness：info/inspect/workflow 幂等/cross-entry get/tree/verify/cancel/角色拒绝 | PyCharm 插件 (`ide/pycharm`) | `TestX05PycharmHostFlow::test_x05_pycharm_inspect_workflow_verify` |
| X06 | 跨入口状态一致（Desktop/CLI/MCP 同见 created/canceled）；同主体同键同参 `reused=true`；同键不同参 `IDEMPOTENCY_CONFLICT` | Desktop + CLI + MCP + VS Code | `TestX06ConsistencyIdempotency::test_x06_cross_entry_state_and_idempotency_conflict` |
| X07 | 角色拒绝一致；R3（license.issue）与 R4（license.revoke）审批闭环（职责分离/管理员审批/二次确认/伪造审批单 `APPROVAL_INVALID`）；审计脱敏不落许可证全文/敏感串 | MCP + CLI + Desktop | `TestX07SecurityApproval::test_x07_cross_entry_approval_and_redaction` |
| X08 | Host 重启恢复：崩溃现场（running + running 任务）→ `recover` 标记 interrupted + `recovery_required` 事件 → `resume` 成功；事件游标分页跨 CLI/桌面/MCP 不丢不重、`after_cursor` 过滤有效 | CLI + Desktop + MCP | `TestX08RecoveryEvents::test_x08_recover_resume_and_event_cursor` |
| X09 | 协议/API 版本兼容：旧 api_version / 旧 protocol_version → `VERSION_INCOMPATIBLE`（带 supported 详情）；缺省字段兼容当前版本；未认证 `UNAUTHENTICATED`；未知方法 `NOT_FOUND`；拒绝不兼容后各入口仍正常；IDE 插件保持未连接 | 直连 Host HTTP + CLI + MCP + Desktop + VS Code | `TestX09ProtocolCompatibility::test_x09_version_negotiation_and_rejection` |
| X10 | 并发/幂等/隔离（同键并发仅一次真实创建、不同键独立、viewer 并发全拒）；交付 R3 审批闭环与伪造审批单拒绝；产物校验；发布物清单/SBOM/校验和可校验 | CLI + Desktop + Host 并发 + 发布脚本 | `TestX10ConcurrencyDelivery::test_x10_concurrent_idempotent_create_and_isolation`、`TestX10ConcurrencyDelivery::test_x10_delivery_approval_and_artifact_verification` |

其余 P8 回归（同文件）：

- **MCP 安全回归**：`TestMcpSecurityRegression::test_mcp_tool_surface_and_hardening`
  （固定 26 工具/5 Resources/3 Prompts 面、未知工具/非法参数拒绝、不暴露
  `host.shutdown`/`cli.run`/`session.handshake`、viewer 写操作与审计拒绝、
  viewer 仅见本人审批单）。
- **发布物可校验**：`TestReleaseArtifacts`（`release-manifest.json` /
  `sbom.cdx.json` / `SHA256SUMS` 确定性生成；篡改产物、缺失产物、未登记
  文件 `--strict`、坏 SBOM、坏 SHA256SUMS、缺清单全部可检出；构建插件纳入
  GA 包时字节一致）。
- **安装升级回滚演练**：`TestInstallUpgradeRollback`（`scripts/ide_plugin_drill.py`：
  VS Code 安装→升级→损坏包拒绝且不破坏现有安装→回滚；PyCharm 安装/升级/
  回滚；Host 种子→停止→重启恢复验证→回滚，工具链缺失记 skipped-env）。
- **性能基线**：`TestPerformanceBaseline`（`scripts/perf_baseline.py --quick`，
  见 `docs/BENCHMARKS.md` 与脚本阈值）。
- **CI 与文档门禁**：`TestCiAndDocsGates`（`ci.yml` 的 `ide-ga` 任务、`release.yml`
  的 `ide-plugins`/`release-manifest` 任务、`scripts/release_rehearsal.py --skip-build`
  workflow 图校验、发布说明/运维/IDE 文档与能力清单同步）。

## 3. 运行方式

```bash
# 全量 P8 验收（含真实 Host/CLI/MCP/桌面/IDE harness/发布脚本/演练）
PYTHONPATH=. python -m unittest tests.test_p8_ga -v

# 指定 X 项
PYTHONPATH=. python -m unittest tests.test_p8_ga.TestX07SecurityApproval -v

# P7 插件与契约
PYTHONPATH=. python -m unittest tests.test_p7_ide -v
```

环境说明：

- X04 需要 Node（`APELOCK_NODE` 或 PATH）；缺失时显式 `skipped-env`。
- X05 / PyCharm 安装演练需要 JDK 17（`JAVA_HOME` / `APELOCK_JDK_HOME` /
  `APELOCK_PYCHARM_HOME` 的 jbr）；完整插件编译另需设置
  `APELOCK_PYCHARM_HOME` 指向 PyCharm 安装目录。缺失项显式 `skipped-env`，
  不计入通过。
- X07 需要 `cryptography`（Ed25519 签发/验签）。
- 跳过策略：任何因环境缺失跳过的用例必须记录原因与复跑环境；CI 矩阵在
  具备工具链的 runner 上复跑（见 `.github/workflows/ci.yml` 的 `ide-ga`）。

## 4. 发布物与校验流程

```bash
# 1) 构建插件（VS Code VSIX + PyCharm 插件包；缺工具链记 skipped-env）
python -m apelock ide build --out dist/ide

# 2) 生成 GA 发布清单 + CycloneDX SBOM + SHA256SUMS（确定性）
python scripts/release_manifest.py --dir dist/ide --out dist/ga

# 3) 校验发布物（大小/摘要/zip 容器/SBOM 根组件与文件组件一致性）
python scripts/verify_release_artifacts.py dist/ga --dir dist/ide --strict --json

# 4) 安装/升级/回滚演练（--require-complete：有跳过项则退出 1）
python scripts/ide_plugin_drill.py --out .tmpcheck/drill --require-complete --json

# 5) 性能基线（宽松阈值，回归即失败）
python scripts/perf_baseline.py --quick --json
```

发布清单字段：`schema`、`product`、`version`、`channel(ga)`、`protocol`
（api/protocol/schema/ide_protocol/plugin_version）、`artifacts[]`
（path/kind/size/sha256）、`known_limitations[]`、`docs` 链接。SBOM 为
CycloneDX 1.4，根组件为 `pkg:pypi/apelock@<VERSION>`，并包含 vendored
Nuitka / ApeBox 组件与每个发布物的文件组件（带 SHA-256）。

## 5. 已知限制（公开）

1. 远程 MCP（Streamable HTTP）不在 GA 范围，需独立安全评审。
2. 桌面 Packaging Center 为本地工作区，与现有 Web 打包分发中心按 D-A1
   共存不合并。
3. PyCharm 完整插件编译依赖本机 PyCharm 平台 jars；缺失时仅验证纯 JDK
   核心并记 `skipped-env`。
4. VS Code 扩展要求 VS Code >= 1.85。
5. Python 3.6 / 3.7 仅源码级支持，不作为 CI 必需回归腿。
6. PyCharm 插件使用 Java 实现而非 Kotlin。
7. 性能基线为单机宽松阈值采样，不是跨机器容量承诺。

## 6. 回滚

- **Host**：停止 Host → 恢复演练备份的 `home` 目录（SQLite 库/状态文件/
  吊销列表）→ 重新启动并验证 `workflow.get` / `artifact.verify` /
  `schema_db_version`。
- **VS Code 插件**：卸载新版本 VSIX 并重新安装上一版本（或使用演练中
  备份的扩展目录与 `extensions.json` 回滚），重启后确认版本与功能。
- **PyCharm 插件**：在插件管理器中回滚到备份的 `ApeLock/lib/apelock-ide.jar`
  对应包，确认 SHA-256 与版本。
- **发布物**：按 `SHA256SUMS`/`release-manifest.json` 校验回滚后的产物。
- 完整操作步骤见 `docs/OPERATIONS.md`，发布说明见
  `docs/RELEASE_NOTES_V2.0.md`。

## 7. 验收结论口径

- 自动化项以真实退出码/断言为准；环境缺失项标记 `skipped-env` 并在
  `docs/GA_ACCEPTANCE.md` / 发布说明中公开，不计入通过。
- 发布前必须满足：`tests/test_p7_ide.py` 与 `tests/test_p8_ga.py` 通过（允许
  显式 skipped-env），`scripts/verify_release_artifacts.py` 通过，
  `scripts/release_rehearsal.py --skip-build --json` 全绿，CI 快速层冒烟通过。
