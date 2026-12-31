# ApeLock V2.0 运维手册（安装 / 升级 / 卸载 / 回滚 / 故障排查）

> 适用：V2.0 GA（Service Host、Desktop 桌面工作区、CLI、MCP、VS Code /
> PyCharm 插件、发布物校验）。发布说明见 `docs/RELEASE_NOTES_V2.0.md`，
> 验收见 `docs/GA_ACCEPTANCE.md`，插件细节见 `docs/IDE_PLUGINS.md`。

## 1. 安装

### 1.1 Python 包与 CLI

```bash
python -m pip install apelock-<版本>.whl   # 或按团队流程安装 sdist/whl
apelock --version
apelock doctor --json
```

CLI 8 个核心命令（project / protect / build / license / asset / runtime /
deliver / doctor）与 42 个兼容别名在 V2.0 中经本地 Service Host 的
`cli.run` 兼容通道执行（`APELOCK_CLI_LOCAL=1` 可本地直调，用于差分与
应急）。

### 1.2 启动 Service Host

```bash
apelock service start --home <HOME> --workspace <WS>   # 后台守护（默认）
apelock service status --home <HOME> --json            # 健康检查
apelock service stop --home <HOME>                     # 停止（需 administrator）
```

- 状态文件：`<HOME>/service_host.json`（0600，含随机端口与 Host token）；
  数据：`<HOME>/service_host.sqlite3`（SQLite WAL）。
- 默认仅绑定 `127.0.0.1`/`::1`；RpcClient 可在未启动时按需拉起（auto-start）。
- 常用环境变量：`APELOCK_HOST_HOME`、`APELOCK_CLI_ROLE`、
  `APELOCK_CLI_PRINCIPAL`、`APELOCK_CLI_LOCAL`。

### 1.3 桌面 Packaging Center 工作区

```bash
apelock desktop start --home <DESKTOP_HOME> --host-home <HOME> \
  --workspace <WS> --role developer --no-open
apelock desktop status --home <DESKTOP_HOME> --json
apelock desktop stop --home <DESKTOP_HOME>
```

- 本地进程 + loopback 随机端口/随机令牌 Web 视图，经 `DesktopBridge`
  白名单调用 Host；角色启动时固定，页面不可提权。
- 不引入 Electron/Node，不内嵌引擎；与现有 Web 打包分发中心共存不合并。

### 1.4 VS Code 插件

```bash
python -m apelock ide generate --check
python -m apelock ide build --vscode-only --out dist/ide
code --install-extension dist/ide/apelock-vscode-2.0.0.vsix
```

安装后先启动 Service Host，在命令面板执行 `ApeLock: 连接 Host`；状态栏
显示 `ApeLock: 已连接 (<role>)` / `ApeLock: 未连接`。要求 VS Code >= 1.85。

### 1.5 PyCharm 插件

```bash
# 需要 JDK 17；完整 UI 编译另需 PyCharm 平台 jars
set APELOCK_PYCHARM_HOME=D:/Dev/PyCharm      # Windows 示例
python -m apelock ide build --pycharm-only --out dist/ide
# Settings → Plugins → Install Plugin from Disk → apelock-pycharm-2.0.0.zip
```

打开 `View → Tool Windows → ApeLock` 连接 Host。工具链缺失时构建记录
`skipped-env`，不产出冒名包。

### 1.6 MCP 接入

```bash
apelock service start --home <HOME>
set APELOCK_HOST_HOME=<HOME>
set APELOCK_MCP_ROLE=developer
set APELOCK_MCP_PRINCIPAL_ID=mcp:client
apelock mcp   # stdio 模式，26 工具 / 5 Resources / 3 Prompts 全部经 Host
```

远程 MCP 不在 GA 范围，不要将 stdio 入口暴露到非 loopback 网络。

### 1.7 发布物校验（安装前）

```bash
python scripts/verify_release_artifacts.py <ga_dir> --dir <artifacts_dir> --strict --json
# 或手工核对
sha256sum -c SHA256SUMS
```

## 2. 升级

1. 停止正在执行的桌面工作区与 Host（`service stop` / `desktop stop`）；
   升级前备份 Host `home` 目录（SQLite 库、状态文件、`revoked_ids.txt`）。
2. 升级 Python 包并重新 `apelock doctor --json` 检查环境。
3. 重新生成/构建插件并覆盖安装（`apelock ide generate --check` 必须通过；
   `apelock ide build` 产出新版本包）。
4. 启动 Host，确认 `service status --json` 健康、`schema_db_version`
   符合预期；启动桌面工作区并验证。
5. 执行冒烟：`python -m apelock service call system.health --home <HOME>`、
   创建工作流、校验产物。

## 3. 卸载

1. 停止桌面工作区与 Host（`desktop stop`、`service stop`）；确认无残留
   进程。
2. 在 VS Code / PyCharm 中卸载 `ApeLock` 插件（或删除扩展目录）。
3. 按需清理状态目录：Host `home`、桌面 `home`、MCP 环境变量配置。
4. 卸载 Python 包：`python -m pip uninstall apelock`。

> 状态目录含历史工作流/审计与吊销列表；除非确认不再需要，卸载前先备份。

## 4. 回滚

### 4.1 Host 回滚

1. `apelock service stop --home <HOME>`。
2. 恢复备份的 `home` 目录（SQLite 库、`service_host.json`、吊销列表）。
3. `apelock service start --home <HOME>`。
4. 验证：`system.health`、`workflow.list`、`workflow.get`（恢复后的工作流
   应为 `running` + `needs_attention` 或可 `resume`）、`artifact.verify`、
   `service status --json` 的 `schema_db_version`。

### 4.2 VS Code 插件回滚

1. `code --uninstall-extension apelock.apelock-vscode`（或扩展面板卸载）。
2. 重新安装升级前备份的 VSIX：`code --install-extension <旧>.vsix`；
   或恢复演练中备份的扩展目录与 `extensions.json`。
3. 重载窗口，确认状态栏版本与连接正常。

### 4.3 PyCharm 插件回滚

1. 插件管理器卸载当前 `ApeLock`。
2. 安装升级前备份的 `apelock-pycharm-<旧版本>.zip`（内含备份的
   `ApeLock/lib/apelock-ide.jar`），核对 jar 的 SHA-256。
3. 重启 IDE，确认工具窗口与连接正常。

### 4.4 自动演练

```bash
python scripts/ide_plugin_drill.py --out .tmpcheck/drill --require-complete --json
```

覆盖：VS Code 构建→清单校验→解包安装→升级→损坏包拒绝（不破坏现有安装）
→回滚校验；PyCharm 安装/升级/回滚（缺平台工具链记 `skipped-env`）；
Host 种子→停止→重启恢复→恢复备份回滚验证。`--require-complete` 下存在
跳过项即退出 1（不冒充通过）。

## 5. 故障排查

| 现象 | 可能原因 | 处理 |
|---|---|---|
| `HOST_UNAVAILABLE` | Host 未启动/状态文件丢失 | `apelock service start --home <HOME>`；检查 `<HOME>/service_host.json` 权限 0600 |
| `UNAUTHENTICATED` | 会话失效或直接调用业务方法未握手 | 重新 `session.handshake`；确认使用 RpcClient/插件客户端而非裸 HTTP |
| `VERSION_INCOMPATIBLE` | 插件/客户端与 Host 协议或 API 版本不一致 | 升级插件并重新 `apelock ide generate --check`；确认 Host 与客户端同版本 |
| `PERMISSION_DENIED` | 角色缺少权限、审批人角色不足或职责分离 | 检查错误 `hint`，按角色矩阵（`docs/CAPABILITIES.md`）调整 principal 角色 |
| `APPROVAL_REQUIRED` | 调用 R3/R4 方法未携带 `approval_id` | 先 `approval.request`，由另一主体 `approval.decide`，再在 `_meta.approval_id` 引用 |
| `CONFIRMATION_REQUIRED` | R4 操作缺少二次确认 | 重试时在 `_meta.confirm=true`（仅 administrator） |
| `APPROVAL_INVALID` | 审批单未通过/不匹配/伪造/已处理 | 核对申请人=调用主体、方法一致、状态 approved |
| `IDEMPOTENCY_CONFLICT` | 同幂等键被用于不同参数 | 更换幂等键或还原参数 |
| `METHOD_NOT_ALLOWED` | IDE/桌面调用了白名单外方法（如 `host.shutdown`/`cli.run`） | 生命周期操作改用 `apelock service`/`desktop` 命令 |
| 工作流停在 `needs_attention` / 任务 `interrupted` | Host 重启/崩溃恢复 | 以 administrator 调 `workflow.recover` 后由任务主体 `workflow.resume` |
| 构建跳过 `skipped-env` | 缺 Node/JDK/PyCharm 平台或 cryptography | 按提示安装工具链并重跑；缺失项不计入通过 |
| 发布校验失败 | 产物被篡改/缺失/未登记/清单或 SBOM 不一致 | 重新构建并经 `release_manifest.py` 生成清单；`verify_release_artifacts.py --strict` 复核 |
| 插件连接失败 | IDE 无法访问 loopback/端口变更 | 确认 Host `service status` 正常；插件会重读状态并重连一次；检查本机防火墙/代理 |

日志与证据位置：

- Host 审计：`audit.list`（经 CLI/桌面/MCP，受 `audit.read` 权限约束，敏感
  参数已脱敏）；事件：`event.list` / `workflow.events`。
- 插件日志：VS Code 输出通道 `ApeLock`；PyCharm 工具窗口日志区（不含
  Host token、会话 id、许可证全文）。
- 性能基线：`python scripts/perf_baseline.py --quick --json`。

## 6. 巡检清单（升级/发布后）

- `apelock doctor --json` 与 `apelock doctor capabilities --json`（无 planned 项）。
- `apelock service status --home <HOME> --json` 健康。
- `python -m apelock ide generate --check` 通过。
- `python scripts/perf_baseline.py --quick --json` 达标。
- `python scripts/release_rehearsal.py --skip-build --json` workflow 图全绿。
