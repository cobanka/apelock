# ApeLock IDE 插件（P7 / M6）：VS Code 与 PyCharm

> 状态：P7 已落地；`platform.ide-vscode` / `platform.ide-pycharm` 为 `verified`
> 依据：`docs/V2_ARCHITECTURE_GAP_ANALYSIS.md` §8.4（P7）、`docs/ADR_V2_ARCHITECTURE.md`
> 单一契约源：`apelock/ide/catalog.py`（方法白名单、命令表、协议常量）

## 1. 定位与边界

两个 IDE 插件都只是**统一 Service Host 的薄客户端**：

- 不内嵌保护/构建/许可/交付引擎，不访问 SQLite，不复制构建流程；
- 全部业务调用经 loopback HTTP JSON-RPC（Host token + session）进入 Host，
  权限、R3/R4 审批、审计脱敏与事件游标由 Host 每次执行复核；ADR-002 的
  IPC 首选通道已由 Python SDK（CLI/MCP/桌面桥接）默认启用，JS/Java 插件
  保留 loopback HTTP 受控备选，方法契约完全一致；
- 插件方法与桌面工作区共享同一白名单（`METHOD_NOT_ALLOWED` 拒绝
  `host.shutdown` / `cli.run` / `session.handshake` 等生命周期与透传方法）；
- 连接协议常量来自 Core Schema（api `2.0` / protocol `2.0.0` / schema `1.0`），
  不兼容时握手返回 `VERSION_INCOMPATIBLE`，插件保持未连接并给出提示；
- 角色在客户端启动/配置时固定，参数里伪造 `role` 不能提权。

## 2. 共享契约与客户端生成

`apelock ide generate` 由 Core `export_schemas()` 生成三个跨语言协议客户端
（确定性输出，`--check` 只校验不写文件）：

| 生成文件 | 作用 |
|---|---|
| `ide/vscode/src/generated/rpcClient.ts` | TypeScript 类型：方法与参数定义、白名单谓词、`HostApi` 调用形状 |
| `ide/vscode/src/generated/rpcClient.js` | JS 运行时：`HostApi.call` 信封、方法白名单 |
| `ide/pycharm/src/main/java/com/apelock/ide/generated/RpcClient.java` | Java 协议层：`COMMAND_SPECS`、`isAllowedMethod`、`Transport` 接口 |

```bash
python -m apelock ide generate            # 重新生成
python -m apelock ide generate --check    # CI 门禁：过期则退出 1
python -m apelock ide info [--json]       # 协议常量/命令表/白名单/工具链探测
```

方法白名单与 `apelock/ide/catalog.py`、桌面 `DesktopBridge` 共享；新增 Host
方法须同步契约并重新生成，三处均由 `tests/test_p7_ide.py` 锁定。

## 3. 构建与工具链

```bash
python -m apelock ide build --out dist/ide              # VSIX + PyCharm 插件包
python -m apelock ide build --vscode-only --out dist/ide
python -m apelock ide build --pycharm-only --out dist/ide
```

- **VS Code**：零依赖、零构建，纯 Python 确定性生成 `.vsix`（zip + manifest +
  `extension/` 源文件，时间戳/顺序固定，可复现）。
- **PyCharm**：核心协议/命令/CLI 层用纯 JDK 17 `javac` 编译（可在任意 JDK
  上验证）；完整插件（工具窗口 + 8 个 Action）需要 PyCharm 平台 jars，设置
  `APELOCK_PYCHARM_HOME` 指向 PyCharm 安装目录（含 `lib/` 与自带 `jbr/`）。
  产出 `apelock-pycharm-<版本>.zip`（内含 `ApeLock/lib/apelock-ide.jar`）。
- **工具链缺失**：缺少 Node / JDK / PyCharm 平台时对应项记入 `skipped`（
  `skipped-env`，不冒充通过）；全部产物缺失才退出 1。真实编译错误使构建失败。
- 环境变量：`APELOCK_NODE` / `APELOCK_JAVAC` / `APELOCK_JAVA` /
  `APELOCK_JDK_HOME` / `APELOCK_PYCHARM_HOME`。

## 4. 连接 Service Host

```bash
python -m apelock service start --home <HOME>
python -m apelock service status --home <HOME>
```

插件读取 `<HOME>/service_host.json`（0600，含端口与 Host token）并发起
`session.handshake`；断连/会话失效时自动重读状态并重试一次；协议/API 不兼容
时显示 `VERSION_INCOMPATIBLE` 提示并保持未连接。

## 5. VS Code 扩展（`ide/vscode/`）

- 位置：`package.json`（扩展清单，8 个命令、视图容器 `explorer` 下
  `apelockTasks` TreeView、状态栏项）、`src/rpc.js`（`HostTransport` +
  `HostError`/`hintFor`）、`src/extension.js`（`TaskTreeProvider` 与
  `ApeLockController`）。
- 命令：连接 Host、刷新任务、检查项目、预检、创建工作流（携带幂等键）、
  取消任务、校验产物、显示日志。
- 状态栏显示 `ApeLock: 已连接 (<role>)` / `ApeLock: 未连接`；未连接错误带
  `hint`（启动 Host、检查 token、升级插件/协议）。
- 拒绝提示：`METHOD_NOT_ALLOWED`、`PERMISSION_DENIED`、`APPROVAL_REQUIRED`、
  `CONFIRMATION_REQUIRED`、`APPROVAL_INVALID` 均带可操作提示。
- Headless harness（Node 子进程驱动真实 Host）：
  `node ide/vscode/test/harness.js --scenario inspect|workflow|tree|cancel|verify|unavailable|protocol --home <HOME> --workspace <WS>`。

## 6. PyCharm 插件（`ide/pycharm/`）

- `META-INF/plugin.xml`：`idea-plugin` id `com.apelock.ide`，依赖
  `com.intellij.modules.platform` + `com.intellij.modules.python`；右侧
  `ApeLock` 工具窗口；8 个 Action（连接/刷新/检查项目/预检/创建工作流/
  取消任务/校验产物/显示日志），注册到 `ToolsMenu` 的 `ApeLock.Group`。
- `ApeLockHostClient`（HTTP + 会话重连）、`ApeLockCore`（统一 `{ok, result}`
  / `{ok:false, error}` 信封、错误提示、日志缓冲、契约描述）、`ApeLockPanel`
  （Swing 面板）、`ApeLockBaseAction` 及 8 个 Action 子类。
- 无头验证入口：`ApeLockCli`（`--scenario tree|inspect|workflow|cancel|
  verify|unavailable|protocol|info`，输出单行 JSON）；完整 UI 编译需
  PyCharm 平台 jars。详见 `ide/pycharm/README.md`。

## 7. 审批、角色与安全

- R3/R4 操作返回 `APPROVAL_REQUIRED` 时，先经 `approval.request` 取得
  `approval_id`，由另一主体审批后，在后续调用的 `_meta.approval_id` 中携带；
  R4 另需 `_meta.confirm=true` 且执行者为 `administrator`。
- 申请人、审批人与执行者职责分离由 Host 强制，客户端只透传 `_meta`。
- Java 源码静态扫描禁止 `Runtime.getRuntime` / `ProcessBuilder` / SQLite /
  `System.loadLibrary` / ScriptEngine，外链仅允许 `127.0.0.1`。
- 插件日志不回显 Host token、会话 id 与许可证全文。

## 8. 兼容矩阵与已知限制

- VS Code：`engines.vscode >= 1.85.0`；需要本机 Node 运行 harness/测试。
- PyCharm：目标 2023.1+（JDK 17）；完整 UI 编译依赖本机 PyCharm 平台 jars，
  该环境缺失时相关构建/测试记 `skipped-env`（不得计入通过）。
- 插件仅连接本机 loopback Host；远程 MCP/远程 IDE 接入不在 V2.0 GA 范围。
- 首期插件只承载 8 个常用命令；不复制宿主代码编辑/调试能力。

## 9. 测试证据

- `tests/test_p7_ide.py`：契约一致性、代码生成/确定性/漂移、VS Code harness
  （真实 Host 闭环/幂等/viewer 拒绝/协议不兼容/`rpc.js` 白名单）、PyCharm
  harness（JDK 可用时）、打包确定性、Java 安全扫描、CLI 子命令。
- `tests/test_p8_ga.py`：X04（VS Code）、X05（PyCharm）、X06/X09 跨入口与协议、
  发布清单/插件包校验、安装升级回滚演练（`scripts/ide_plugin_drill.py`）。
