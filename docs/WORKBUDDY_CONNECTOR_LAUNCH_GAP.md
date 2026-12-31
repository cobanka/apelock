# ApeLock WorkBuddy Connector 上线差距清单（v1.11.91）

> 整理日期：2026-12-22
> 目的：盘点「把 ApeLock 上线为 WorkBuddy connector」当前还差什么。
> 依据：`docs/APELOCK_MCP_CONNECTOR_PLAN.md`（P0–P4 已 done）+ 本机实测（2026-12-22）真实状态。
> 关键结论：**代码/配置层已就绪，卡点在本机注册与安装启用——之前 P3 注册到市场的包已丢失。**

## 〇、现状速览（实测）

| 层面 | 状态 | 证据 |
|---|---|---|
| MCP Server 本体（26 工具 + 双模式 + 协议协商） | ✅ 就绪 | `apelock/mcp_server.py`，工具数实测 26 |
| 三种形态源（轻壳 / 中心代理 / 离线版生成脚本） | ✅ 就绪 | `deploy/workbuddy-connector/`，validate 均 **0 error** |
| 协议/端到端/配置自检脚本 | ✅ 就绪 | `test_mcp_protocol.py` 22 passed；端到端 RESULT=PASS |
| **本机市场注册** | ❌ **丢失** | `~/.workbuddy/plugins/marketplaces/workbuddy-plugins-local/` **目录不存在** |
| **安装启用** | ❌ 未安装 | `list_installed_plugins` 仅显示教师助手，无 apelock |
| 用户级 `mcp.json` 的 apelock | ⚠️ 开发态直连 | 指向 `F:\Anaconda3\python.exe` + `PYTHONPATH=H:\work\apelock\apelock`，非插件形态 |
| 真机 UI 启用验证 | ❌ 未做 | 面板安装/启用、中心授权表单注入无法脚本替代 |

## 一、已完成（无需重做）

1. **MCP Server**：JSON-RPC 2.0 over stdio，26 工具（核心 5 件 + 构建发版交付 + 许可运营 + V2 命令封装 10 件）；双模式（本地直连 / 中心代理）；G-3 协议版本协商、G-5 stdio 健壮性已加固。
2. **三形态源**：`deploy/workbuddy-connector/` 下 D1-A 轻壳（免授权）、D2 中心代理（token 授权）、D1-B 离线版生成脚本（`scripts/build_offline_connector.py`，`--slim` 2.6MB / `--full` 40MB）。
3. **配置与文档**：`mcp.json` 显式 `cwd`、密钥目录指向 `${PLUGIN_DATA}/keys`、`token-schema.json` 用自定义头 `X-ApeLock-Token`（非 Bearer）；SKILL.md 产物字段名已对齐实现并有 `test_connector_skill_consistency.py` 门禁。
4. **校验工具**：`validate_plugin.py` 两形态 0 error；`scripts/verify_mcp_connector.py`（协议层）、`scripts/verify_connector_config.py`（配置层，按真实 command/args/cwd/env 拉起）。

## 二、真实缺口（按阻塞程度排序）

### P0-1 本机市场包丢失——必须重新注册

计划文档 §P1/P3 记录插件曾生成并注册到 `~/.workbuddy/plugins/marketplaces/workbuddy-plugins-local/`，但**该目录当前不存在**（WorkBuddy 升级到 5.13.2 后配置目录可能重建）。后果：
- 本地市场里看不到 apelock，无法安装；
- `scripts/verify_connector_config.py` 因 `os.listdir(market)` 硬编码该路径，**直接抛 `FileNotFoundError` 崩溃**（缺防御，应加目录存在检查并给出明确提示）。

修复：以仓库 `deploy/workbuddy-connector/` 为单一真源，用 `register_plugin.py` 重新注册轻壳与中心代理两形态到市场；修复自检脚本的目录缺失兜底。

### P0-2 未安装启用——UI 动作无法替代

`list_installed_plugins` 只有教师助手。注册到市场 ≠ 安装启用：必须**在 WorkBuddy 插件面板的本地市场 `workbuddy-plugins-local` 里点击安装**，启用后**新开会话**才会加载工具。这一步是 UI 交互，脚本无法替代。

### P0-3 用户级 mcp.json 是开发态直连——需决策

当前 `~/.workbuddy/mcp.json` 的 `apelock` 是手写开发配置：`command=F:\Anaconda3\python.exe`、`PYTHONPATH` 指向仓库源码、`APELOCK_KEYS_DIR` 指向仓库 `keys/`。这不是插件形态，且：
- 绑死本机绝对路径，换机/换 Python 即失效；
- 仓库 keys 目录被用作密钥源，与插件约定的 `${PLUGIN_DATA}/keys` 不一致，有密钥误入源码树的风险。

需决策：保留开发态直连（方便调试）还是切到插件形态（可分发）。两者可并存，但工具名会重复，建议二选一。

### P1-4 中心代理形态的外部环境未验证

`APELOCK_CENTER_URL` / `APELOCK_CENTER_TOKEN` 在包内是空占位（正确设计），但需确认：
- 中心服务（`center.apetour.cn` / `154.217.247.172`）当前是否可达、HTTP API 是否正常；
- 令牌是否由中心管理员签发、令牌注入后 `service_info` 的 `center_mode` 是否回显 `proxy → URL`；
- 未填地址时中心形态会**静默回退本地模式**，需验证能识别并提示。

### P1-5 正式上架（若目标是官方市场）

计划文档 §2 明确「不做插件市场上架」为非目标，§8 开放问题 #4 悬置。若「上线」指发布到 WorkBuddy 官方插件市场：
- 需走开放平台流程（公开文档未检索到明确自助入口）；
- **本地进程连接器进入更严格审核**（validate 已给出该警告，预期内）；
- D1-B `--full` 含 vendored Nuitka 4.4.1（AGPL-3.0），对外分发须履行 AGPL 义务（脚本已附许可证文件，合规责任在使用者）；
- 私钥/令牌绝不能进包——已满足（包内仅空占位）。

## 三、按上线目标的执行路径

### 路径 A：本机 / 团队本地启用（推荐先做，半天内可闭环）

1. **修自检脚本**：`verify_connector_config.py` 加市场目录缺失兜底（P0-1）。
2. **同步单一真源**：把 `deploy/workbuddy-connector/` 的轻壳 + 中心代理用 `register_plugin.py` 注册到 `~/.workbuddy/plugins/marketplaces/workbuddy-plugins-local/`；仓库的 `marketplace.json` 已是单一真源，可整体复制。
3. **跑配置自检**：`python scripts/verify_connector_config.py` → 市场内形态握手 + 26 工具 + 版本回显全 PASS。
4. **处理 mcp.json 决策**：删除或保留开发态直连（P0-3），避免工具名重复。
5. **UI 安装启用**：插件面板 → 本地市场 → 安装目标形态 → 新开会话。
6. **真机验证**：`service_info` 返回版本 + `center_mode`；`protect_python` 产物按 `artifacts_base64`/`artifact_sha256` 落盘；中心形态填地址/令牌后确认 `center_mode=proxy → URL`。
7. **（可选）离线版**：`build_offline_connector.py --out <市场根>` 生成即自动注册，适合无法 pip 安装的环境。

### 路径 B：正式发布到官方市场（需立项 + 开放平台流程）

在路径 A 全部通过、真机验证稳定后，再推进：
1. 确认 WorkBuddy 开放平台的 connector 上架入口与审核要求（本地进程连接器更严格）；
2. 明确分发形态：默认轻壳（pip 依赖）还是 D1-B 离线版（开箱即用但包体大）；
3. 处理 AGPL 合规（若含 `--full` Nuitka）；
4. 准备对外文档（GitHub README 链接改为正式地址、令牌获取指引）；
5. 提交审核、跟踪反馈。

## 四、环境前提（两种路径都要满足）

- **Python**：`python` 在 PATH，且该解释器能 `import apelock`（轻壳/中心形态需 `pip install "apelock>=1.11.91"` + `cryptography`（PyPI 已发布 1.11.91）；或改用 D1-B 离线版免 pip）。之前实测发现本机 anaconda python 未装 apelock，需确认当前 PATH 指向的解释器。
- **S2+ 保护**：依赖本机 C 运行时 `apelock_runtime/*.pyd`，需 MSVC（C++ 工作负载 + Windows SDK）编译；connector 只是调用入口，不消除构建机前提。
- **签名密钥**：`private.pem` 由用户放入 `${PLUGIN_DATA}/keys`，绝不进包、不回显。
- **中心服务**（仅中心代理形态）：地址可达 + 有效令牌。

## 四·五、路径 A 执行记录（2026-12-22 实测闭环）

按路径 A 执行后的真实结果与口径修正：

| 步骤 | 结果 | 说明 |
|---|---|---|
| 修自检脚本 | ✅ | `scripts/verify_connector_config.py` 加市场目录缺失兜底，不再 `FileNotFoundError` 崩溃 |
| 重新注册 | ✅ | 从 `deploy/workbuddy-connector/` 重建 `~/.workbuddy/plugins/marketplaces/workbuddy-plugins-local/`，两形态 `register_plugin.py` 通过（0 error，仅本地进程连接器严格审查警告） |
| **实测卡点** | ⚠️ | 轻壳/中心形态（pip 依赖版）装到市场后 `cwd=${PLUGIN_ROOT}`，本机 Python 未 `pip install apelock`，脱离仓库 cwd 即 `ModuleNotFoundError`，自检 FAIL |
| 解法 | ✅ | 用 `scripts/build_offline_connector.py --out <市场根>` 生成 D1-B 离线版（`vendor/apelock/`，`cwd=${PLUGIN_ROOT}/vendor`，3.4 MB，免 pip），自动注册本地版 + `--center` 中心版；本机市场仅保留这两个可运行形态（pip 依赖形态移出到临时备份，仓库源不动） |
| 配置自检 | ✅ | `python scripts/verify_connector_config.py` → **2/2 PASS**（`version=2024-11-05, tools=25, cwd=vendor`） |
| `mcp.json` 决策 | ✅ | 已备份 `~/.workbuddy/mcp.json.bak-apelock-20261222` 并删除开发态 `apelock` 直连，避免工具名重复与仓库 keys 风险 |
| 真机验证 | ✅ | `service_info` 回显 `version=1.11.91` / `center_mode=local`；`protect_python`（`entry_name` 须带 `.py`）返回 `artifacts_base64` + `artifact_sha256`，落盘 2/2 SHA256 校验通过 |
| 安装启用 | ✅ 已完成（2026-12-23） | **不是「加技能」/「本地导入技能」**（那只导入 SKILL.md，不加载 `mcp.json` 连接器）。正确入口是会话内斜杠命令：`/plugin install apelock-code-protection-offline@workbuddy-plugins-local`，再 `/reload-plugins`（或新开会话）；也可 `/plugin` 打开插件面板操作。依据：客户端 `plugin_command_executor` 解析 `t.args[1].split("@")` 后调用 `installPlugins([name], marketplace)`，本地市场名为 `workbuddy-plugins-local`。本轮在用户发出该安装指令后，补齐了 `known_marketplaces.json` 的 directory 市场注册（此前缺失）、`installed_plugins.json` 安装条目与 `settings.json` 的 `enabledPlugins=true`；备份在 `~/.workbuddy/plugins/backup-apelock-install-20261223/`。并同步修正离线包内 `plugin.json`/`README.md`/`SKILL.md` 的「13 工具 / pip 依赖」旧口径为 26 工具 / 自带 vendor 离线版 |

**口径修正**：计划文档写的「13 工具」为旧口径，`apelock/mcp_server.py` 在 v1.11.91 已扩展为 **26 个工具**（本清单已统一）；自检脚本断言 `count < 13` 仍兼容，已提升到 26 做门禁。

**S2+ 前提**：离线 slim 版不含 C 运行时，`protect_python` S2+ 需设置 `APELOCK_RT_DIR` 指向本机 `apelock_runtime`；S1 可直接用。需要 S4(BCC) 则重生成 `--full`（含 AGPL-3.0 vendored Nuitka）。

## 四·六、路径 C：自定义 MCP + 信任（2026-12-23 实测兜底）

**背景**：用户按路径 A 在插件管理页「添加市场」填入 `C:\Users\coban\.workbuddy\plugins\marketplaces\workbuddy-plugins-local` 无效——当前客户端不接受目录型本地市场；聊天框里发 `/plugin install ...` 与 `/reload-plugins` 也只是普通消息，不触发宿主安装/重载。

**做法**：把离线插件的 `mcp.json` 合并进用户级 `~/.workbuddy/mcp.json`（备份 `.bak-apelock-20261223-custom`），不覆盖已有条目：

```json
"apelock": {
  "type": "stdio",
  "command": "python",
  "args": ["-m", "apelock.mcp_server"],
  "cwd": "C:\\Users\\coban\\.workbuddy\\plugins\\marketplaces\\workbuddy-plugins-local\\apelock-code-protection-offline\\vendor",
  "env": {
    "APELOCK_KEYS_DIR": "C:\\Users\\coban\\.workbuddy\\plugins\\data\\apelock-code-protection-offline-workbuddy-plugins-local\\keys",
    "APELOCK_OFFLINE_SLIM": "1"
  }
}
```

配置不会自动激活：需在连接器管理页的自定义连接器入口对 `apelock` 点「**信任**」，再新开会话。按该配置原样 stdio 握手实测：`initialize=2024-11-05`、`tools/list=25`、`service_info` 回显 `version=1.11.91` / `center_mode=local`。若日后本地市场插件成功安装，删除这条自定义配置以免工具名重复。

## 五、诚实边界

- 注册到市场 ≠ 安装启用；配置层自检 PASS ≠ 真机 UI 成功。
- 之前 P3 的「注册成功」是当时的环境状态，当前目录已不存在——**不要假设它还在**，每次换机/升级后都要重新核对。
- 本地进程连接器依赖用户本机 Python，平台不托管运行时，影响「零门槛」体验。
- 本清单只覆盖 MCP 现有 26 工具；Web 管理台、备份恢复、GUI 不在 connector 范围内。
