# ApeLock V2.0 GA 发布说明

> 范围：V2.0 GA = MVP-2（P6 桌面工作区）+ P7（VS Code / PyCharm 插件）+
> P8（集成验收与发布收口）
> 验收矩阵：`docs/GA_ACCEPTANCE.md`（X01–X10）
> 运维与回滚：`docs/OPERATIONS.md`；插件细节：`docs/IDE_PLUGINS.md`
> 能力清单：`docs/CAPABILITIES.md`（全部能力已落地，无 planned 项）
> 授权（2026-12-31 起）：双轨授权——非商业免费 / 商业用途付费，见 `LICENSE`

## 1. 核心交付

- **统一 Service Host**（`apelock/service_host/`）：ADR-002 本机 IPC 优先
  （Windows 命名管道 / Unix domain socket）+ loopback HTTP 备选，共用同一
  JSON-RPC dispatch；Host token + session、协议/API 版本协商（api `2.0` / protocol `2.0.0` /
  schema `1.0`）、四角色 RBAC（viewer / developer / release_manager /
  administrator）、R0–R4 风险分级、R3/R4 审批（职责分离 + R4 二次确认）、
  审计脱敏、SQLite WAL 持久化、WorkflowEngine 状态机与恢复/重试/取消/幂等。
- **Web/旧中心运行时适配（D-A3/D-A4）**：`service_host/web_rbac.py` 在握手阶段
  把 Web 中心 5 角色单向解析为 Host 四角色 + 作用域（`customer` 拒绝、
  `tenant_admin` 强制租户），`RpcClient.from_web_session()` 为 Web 侧入口；
  `status_adapter.py` + Host `system.map_legacy_status` 把旧中心状态单向只读
  适配为新 9 状态（`queued→ready` 等），反向与未知状态显式拒绝，不写回旧源。
- **八大业务 Service**：project / protect / build / license / asset /
  runtime / deliver / doctor；CLI 8 核心命令 + 42 兼容别名走 Host
  `cli.run` 兼容通道。
- **MCP 经 Host**（`apelock/mcp_host_tools.py` + `mcp_server.py`）：25 个
  工具（旧 13 兼容但已标注弃用期 + 13 业务意图）、5 Resources、3 Prompts；
  R3/R4 审批与审计脱敏；旧工具迁移窗口 V2.1（不早于 2027-06-30），
  远程 MCP 不在本次发布范围（需独立安全评审）。
- **Desktop 桌面工作区**（P6，`apelock/desktop/`）：本地进程 + loopback
  随机端口/令牌 Web 视图，`apelock desktop start|status|stop`，经
  DesktopBridge 统一走 Host；向导 5 步 + 高级模式任务中心。
- **VS Code 插件**（P7，`ide/vscode/`）：零构建扩展，8 个命令、任务
  TreeView、状态栏、日志、断连与协议不兼容提示；`apelock ide build` 生成
  确定性 `.vsix`。
- **PyCharm 插件**（P7，`ide/pycharm/`）：`idea-plugin` 工具窗口 + 8 个
  Action，纯 JDK 核心 + 可选 PyCharm 平台 UI 编译。
- **共享协议客户端生成**：`apelock ide generate` 由 Core `export_schemas()`
  生成 TS/JS/Java 客户端；`--check` 作为 CI 漂移门禁。
- **发布物治理**（P8，`scripts/`）：`release_manifest.py` 生成
  `release-manifest.json`、CycloneDX `sbom.cdx.json`、`SHA256SUMS`；
  `verify_release_artifacts.py` 校验大小/摘要/zip/SBOM 一致性；
  `ide_plugin_drill.py` 执行 Host/插件安装升级回滚演练；
  `perf_baseline.py` 性能基线采样。

## 2. 发布物与校验值

GA 发布包包含：

| 文件 | 说明 |
|---|---|
| `apelock-vscode-2.0.0.vsix` | VS Code 扩展（确定性 zip） |
| `apelock-pycharm-2.0.0.zip` | PyCharm 插件包（含 `ApeLock/lib/apelock-ide.jar`，需本机 PyCharm 平台 jars 编译） |
| `release-manifest.json` | 发布清单：版本、协议常量、产物大小与 SHA-256、已知限制、文档链接 |
| `sbom.cdx.json` | CycloneDX 1.4 SBOM（根组件 + vendored 组件 + 每个产物文件组件） |
| `SHA256SUMS` | 所有发布物（含清单/SBOM）的 SHA-256 校验行 |

校验命令：

```bash
python scripts/verify_release_artifacts.py <manifest_dir> --dir <artifacts_dir> --strict --json
python scripts/ide_plugin_drill.py --out .tmpcheck/drill --require-complete --json
```

校验范围：清单 schema/版本/协议常量、`SHA256SUMS` 与清单互相覆盖、实际
大小与摘要、zip 容器合法性、SBOM 根组件与文件组件摘要一致性、未登记文件
（`--strict`）。工具链缺失的构建/演练项记录为 `skipped-env`，不冒充通过。

## 3. 安装、升级与回滚

- **安装/升级**：见 `docs/OPERATIONS.md`（Service Host、桌面工作区、
  VS Code、PyCharm、MCP）。Python 包按现有发布流程安装；插件通过
  `apelock ide build` 产出后安装到对应 IDE。
- **回滚**：
  - Host：停止 → 恢复 `home` 目录备份（SQLite 库/状态文件/吊销列表）→
    重启并验证工作流与产物。
  - VS Code：卸载当前版本并重新安装上一版本 VSIX（或回滚扩展目录与
    `extensions.json`）。
  - PyCharm：以备份的 `apelock-ide.jar` 对应插件包回滚并核对 SHA-256。
  - 演练覆盖：安装、升级、损坏包拒绝（不破坏当前安装）、回滚与内容校验
    （`scripts/ide_plugin_drill.py`）。
- 卸载：停止 Host/桌面进程 → 移除 IDE 插件 → 视需要清理状态目录
  （`--home` 指定的 Host/桌面目录、`~/.apelock`）。

## 4. 验收与测试证据

- 跨入口验收 X01–X10：`tests/test_p8_ga.py`（定义见 `docs/GA_ACCEPTANCE.md`）。
- 工具链/契约/插件：`tests/test_p7_ide.py`。
- 核心回归：`tests/test_p1_core.py` … `tests/test_p6_desktop.py`；
  `tests/test_p2_host.py`、`test_p3_workflow.py`、`test_p4_services.py`、
  `test_p5_mcp_host.py`。
- 门禁：`tests/test_p0_capabilities.py`（能力清单无 planned）、
  `tests/test_cli_docs_sync.py`、`tests/test_cli_surface.py`、
  `tests/test_module_size.py`、`tests/test_release_consistency.py`、
  `tests/test_claims_gate.py`、`scripts/release_rehearsal.py --skip-build --json`。
- CI：`.github/workflows/ci.yml` 新增 `ide-ga` 任务（Node/Java 工具链、
  `apelock ide generate --check`、`node --check`、`test_p7_ide`、
  `test_p8_ga`）；`.github/workflows/release.yml` 新增 `ide-plugins` 与
  `release-manifest` 任务（构建、清单/SBOM/校验和、校验与演练、上传
  `ga-release` 产物）。
- 跳过策略：Node/JDK/PyCharm 平台缺失、`cryptography` 缺失等显式标
  `skipped-env` 并写明复跑环境，不计入通过。

## 5. 已知限制（公开）

1. 远程 MCP（Streamable HTTP）不在 V2.0 GA 范围，需独立安全评审。
2. 桌面 Packaging Center 与现有 Web 打包分发中心共存不合并（D-A1）。
3. PyCharm 完整插件（工具窗口/Action）编译需本机 PyCharm 平台 jars；
   仅有 JDK 时仅验证纯 JDK 核心并记 `skipped-env`。
4. VS Code 扩展要求 VS Code >= 1.85。
5. Python 3.6 / 3.7 仅源码级支持；CI 必需回归矩阵覆盖 3.8–3.15。
6. PyCharm 插件使用 Java 实现而非 Kotlin。
7. 性能基线阈值是单机宽松回归门限，不构成容量承诺。
8. IDE 插件仅连接本机 loopback Host，不提供远程 IDE 接入。

## 6. 兼容性

- Host API 版本 `2.0`、协议版本 `2.0.0`、Schema 版本 `1.0`；
  不兼容客户端在 `session.handshake` 被拒绝（`VERSION_INCOMPATIBLE`，
  含 `supported` 列表），IDE 插件显示未连接与升级提示。
- CLI 8 核心命令 + 42 兼容别名保持原语义；`APELOCK_CLI_LOCAL=1` 本地
  直调与 Host 通道差分测试保持通过。
- 旧 13 个 MCP 工具保留兼容别名与本地/代理语义。

---

> 关联：`docs/GA_ACCEPTANCE.md`、`docs/OPERATIONS.md`、
> `docs/IDE_PLUGINS.md`、`docs/SERVICE_HOST.md`、`docs/MCP_SERVER.md`、
> `docs/DESKTOP_WORKSPACE.md`、`docs/CAPABILITIES.md`。
