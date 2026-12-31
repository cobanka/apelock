# ApeLock / ApeBox V2 迁移指南与弃用时间表（S8）

> 适用版本：ApeLock v1.11.x（重构 S0–S8 收口）、ApeBox 1.0。
> 本指南说明 V2 命令面、旧命令兼容映射、配置/产物兼容、回滚开关与弃用时间表。
> 规范来源：`docs/REFACTOR_PLAN_APELOCK_APEBOX.md`、`docs/ABX_SPEC.md`、
> `docs/KEY_MANAGEMENT.md`、`docs/ASSET_PROTOCOL.md`、`docs/COMPATIBILITY.md` §7。

## 1. 变化总览

| 维度 | V1（旧） | V2（当前） | 兼容方式 |
|---|---|---|---|
| ApeLock 命令面 | 42 个一级命令各自为政 | 8 个核心命令：`project / protect / build / license / asset / runtime / deliver / doctor` | 42 个旧命令保留为兼容别名：顶层帮助标 `(legacy)`，执行时 stderr 给弃用提示（`APELOCK_NO_DEPRECATION=1` 关闭提示，**不改变映射**） |
| ApeBox 命令面 | pack/verify/run/extract/info/assets/runtime/sign/... | 5 个核心命令：`run / verify / info / license / doctor` | 旧命令仍可调用但不再出现在帮助中（`LEGACY_COMMANDS`）；`fingerprint` 收敛为 `info --device` |
| 项目配置 | `apelock.yaml` / `.yml` / `apelock.json` 多套入口 | `apelock.toml` v2 单一主格式（schema v2） | 旧 YAML/JSON 在兼容期双读并告警；`apelock project migrate` 转换并备份；`hooks`/`plugins` 默认关闭，启用需显式 `--accept-hooks` |
| ABX 交付容器 | v1/v2 + `APEXSIG1` | 读 v1/v2/v3；v3 写端为灰度开关 | 交付默认仍是 v1/v2 + `APEXSIG1`；`APELOCK_ABX_V3=1` 显式开启 v3 + `APEXSIG2`（取消设置即回退旧路径） |
| 许可证 | v2/v3，默认签发 v3 | 读 v2/v3/v4；**默认签发 v4**（LIC4：`kid`/`min_abx_version`/`container_binding`） | 旧 v2/v3 证继续可验；`--lic-version 3` 或 `sign_license(..., version=3)` 回退签发 v3 |
| 资源容器 | `APEASSET1/2/3`，`assets` 命令 | 逻辑协议 APE-ASSET Protocol v1（`asset` 命令），`--target desktop\|python\|k230` | 旧 `.ape` 全量可读；`k230` 强制 `APEASSET1`；旧 `assets` 作为别名保留 |
| 密钥与吊销 | 单密钥、无 `kid`、无吊销清单 | `kid` + 扁平信任环 + KRL v1 + `retired.txt` | 新字段只出现在 LIC4/ABX v3；旧资产/旧证不受影响；KRL 由 `--krl/--krl-pubkey/--require-krl` 显式启用 |

## 2. ApeLock 42 个旧命令 → 新命令映射

> 单一真源：`apelock/cli_pkg/compat.py` 的 `LEGACY_MAP`（测试
> `tests/test_cli_compat.py` 与 `tests/test_s8_release_gate.py` 双向校验本表）。
> 同名映射（`license`/`build`/`deliver`/`doctor`）与扩展入口
> （`webui`/`center`/`gui`/`ds`）不打印弃用提示；其余旧命令执行时在 stderr
> 打印一行弃用提示（含替代命令）。

| 旧命令 | 新形式 | 备注 |
|---|---|---|
| `packplan` | `project scan` | 依赖扫描与打包规划 |
| `easy-pack` | `build` | 一键构建走统一入口 |
| `vm-coverage` | `protect report --coverage` | 函数级 VM 归属报告 |
| `init` | `project init` | 生成 `apelock.toml` v2 模板 |
| `config` | `project config` | 查看生效配置与来源 |
| `deliver-check` | `deliver check` | 交付配套核对 |
| `trace-html` | `doctor trace` | trace → HTML 报告 |
| `watermark` | `asset watermark` | AI 水印 embed/detect |
| `ops` | `license ops` | 授权运营台 |
| `license` | `license` | 同名保留，子命令归组（`request/sign-req/verify/...` + 新 `keygen/issue/ops/server/gate`） |
| `mcu` | `protect --target k230` | K230/CanMV 目标保护 |
| `lock` | `protect` | 推荐保护组合 |
| `pack` | `protect --mode file` | 单文件保护 |
| `ds` | `ds` | 扩展入口（不提示弃用） |
| `dir` | `protect --mode dir` | 目录保护 |
| `genkeys` | `license keygen` | 生成 Ed25519 密钥对 |
| `manifest` | `deliver manifest` | 构建清单签名/校验 |
| `sign` | `license issue` | 签发 `.lic`（默认 v4） |
| `sign-exe` | `deliver sign-exe` | Authenticode 签名 |
| `licserver` | `license server` | License Server |
| `runtime-pack` | `runtime pack` | 多版本运行时组装 |
| `env` | `doctor env` | 构建环境摘要 |
| `kms` | `doctor kms` | KMS 连通性测试 |
| `build` | `build` | 同名保留；`--staged`/YAML 走旧分阶段路径 |
| `webui` | `webui` | 扩展入口（不提示弃用） |
| `center` | `center` | 扩展入口（不提示弃用） |
| `fingerprint` | `doctor fingerprint` | 机器指纹（ApeBox 对应 `info --device`） |
| `native` | `build --engine native` | Nuitka 原生编译 |
| `package` | `build --package` | 一步打包 |
| `rust-rt` | `runtime check` | Rust 运行时校验 |
| `gui` | `gui` | 扩展入口（不提示弃用） |
| `build-runtime` | `runtime build` | 编译 C 运行时 |
| `doctor` | `doctor` | 同名保留，新增 `env/platforms/fingerprint/kms/smoke/trace` |
| `list-platforms` | `doctor platforms` | 列出标准平台名 |
| `smoke` | `doctor smoke` | 产物冒烟 |
| `deliver` | `deliver` | 同名保留，缺省值可读 v2 配置 |
| `quickstart` | `project init --wizard` | 交互式向导 |
| `licgate` | `license gate` | Java/C# 门禁源码生成 |
| `harden` | `protect --post harden` | Java/C# 编译后加固 |
| `bcprotect` | `protect --post bcprotect` | 字节码级外接加固 |
| `merge` | `deliver merge` | 多版本产物合并 |
| `assets` | `asset` | 资源容器（`pack/info/verify/watermark` 透传，`unpack/keygen` 新增） |

## 3. ApeBox 命令面迁移（5 命令）

| 旧命令 | V2 用法 | 说明 |
|---|---|---|
| `apebox run B.abx` | `apebox run B.abx [--config customer.toml]` | 新增零配置 `customer.toml`、`--trust-dir/--trust-kid`、`--krl/--krl-pubkey/--require-krl`、`--audit-file`、`--guard=auto\|require\|off` |
| `apebox verify B.abx` | `apebox verify B.abx [--strict\|--advisory]` | 显式选择签名门禁强度；支持 v3 信任环与 KRL |
| `apebox info B.abx` / `apebox fingerprint` | `apebox info B.abx` / `apebox info --device` | 指纹公式不变，与 `apelock fingerprint` 逐字节一致 |
| `apebox license verify L.lic` | 同名，新增 `--krl` 等 | 仍验 LIC2/LIC3/LIC4 |
| `apebox doctor` | 同名，新增 `--harden` | 容器/下载器/签名能力/附加前加固 |
| `pack` / `extract` / `assets` / `runtime` / `sign` / `verify-sign` / `verify-self` / `fingerprint-parts` / `guard` | 仍可调用（隐藏兼容） | 不出现在帮助中，不作为对外用户接口；中心发布/历史脚本不回归 |

ApeBox 帮助：`apebox --help`（或 `-h`/`help`）现在打印用法并返回退出码 0；
未知子命令仍打印用法并返回退出码 1。

## 4. 配置迁移

1. 先备份并查看差异（不写文件）：

   ```bash
   apelock project migrate <项目目录> --dry-run
   ```

2. 正式转换（生成 `apelock.toml`，原 YAML/JSON 保留并备份）：

   ```bash
   apelock project migrate <项目目录>
   ```

3. 旧配置含 `hooks` / `plugins` 时默认 **enabled = false**；确认信任其可执行
   内容后再显式启用：

   ```bash
   apelock project migrate <项目目录> --accept-hooks
   ```

4. 验证生效值与来源：

   ```bash
   apelock project config --explain
   ```

兼容期规则：
- `apelock.toml` v2 为主格式；`apelock.yaml` / `.yml` / `apelock.json` 仍可读并提示旧配置。
- 优先级固定为：CLI > `[profiles.NAME]` 配置档 > 项目配置 > 全局配置 > 默认值。
- 全局层 `~/.apelock/config.toml`；`APELOCK_GLOBAL_CONFIG` 可改路径，
  `APELOCK_NO_GLOBAL_CONFIG=1` 关闭全局层。
- 密钥项只接受引用（`env:`/`file:`/`keyring:`/`kms:`），配置内联私钥/明文机密硬拒。

## 5. 产物兼容与签发默认值

### 5.1 许可证

- 读：v2 / v3 / v4 全部可验；v4 需按 §7.9 校验 `kid` 与公钥一致性、
  `min_abx_version` 与 `container_binding` 格式。
- 写：**S6.3 起默认签发 v4**（`apelock/license.py::_LIC_VERSION = 4`；
  CLI `--lic-version` 默认 4）。
- 回退：`apelock sign ... --lic-version 3`、`license issue --lic-version 3`、
  `ops issue --lic-version 3`、`license sign-req --lic-version 3`、
  `deliver --lic-version 3`，或 Python API `sign_license(..., version=3)`。
  回退仅影响**新签发**的证，已签发 v4 证不会自动降级。
- KRL 与信任环默认不启用；需要吊销能力时显式传 `--krl`/`--krl-pubkey`，
  生产建议同时加 `--require-krl`（缺 KRL 即拒绝）。

### 5.2 ABX 交付容器

- 读：v1/v2（`APEXSIG1`）与 v3（`APEXSIG2` + 信任环）均支持。
- 写：中心交付默认仍走 v1/v2 + `APEXSIG1`；设置 `APELOCK_ABX_V3=1` 时
  `/api/release/<rid>/abx` 走 v3 写端（ApeBox 严格验签）。
- 回退：取消 `APELOCK_ABX_V3`（或设为非 `1`）即回到旧路径，无需改数据。

### 5.3 资源容器

- 读：`APEASSET1/2/3` 全部可读（旧 `.ape` 不迁移即可用）。
- 写：`apelock asset pack --target desktop|python|k230`（旧 `assets pack`
  透传仍可用）；`k230` 强制 `APEASSET1` 并拒绝 `--chunk-size`/`--compress`/
  `--chunk-compress`。
- 新代码建议使用 `apelock.asset_protocol.open_asset_set(...)`，旧
  `AssetBundle` API 保持兼容。

## 6. 灰度与回滚开关矩阵

| 开关 / 参数 | 默认 | 作用 | 回滚/切换方式 | 边界 |
|---|---|---|---|---|
| `--lic-version {3,4}` | `4` | 新签发许可证版本 | 设 `3` 回退 v3；`sign_license(version=3)` 等价 | 不影响验证端：v2/v3/v4 始终可验 |
| `APELOCK_ABX_V3=1` | 未设置（旧 v1/v2） | 中心交付改走 ABX v3 写端 | 取消该环境变量即回退旧路径 | 仅灰度写端；读端同时支持 v1/v2/v3 |
| `apebox verify --strict` / `--advisory` | 按配置/默认严格 | 签名门禁强度 | `--advisory` 仅报告不阻断（迁移排障用） | 不改变 `run` 的 fail-closed 语义 |
| `APELOCK_NO_DEPRECATION=1` | 未设置（打印提示） | 关闭旧命令 stderr 弃用提示 | 取消即恢复提示 | 只静默提示，**不改变**新旧命令映射 |
| `APELOCK_NO_GLOBAL_CONFIG=1` | 未设置（读全局层） | 关闭 `~/.apelock/config.toml` | 取消即恢复 | `APELOCK_GLOBAL_CONFIG` 可改路径 |
| `--krl` / `--krl-pubkey` / `--require-krl` | 不启用 KRL | 启用吊销清单校验；`--require-krl` 缺 KRL 即拒 | 去掉参数即回到无 KRL 行为 | LIC4 的 `kid` 必须命中信任环（`--trust-dir`） |
| `--staged` / `apelock.yaml` | 不启用 | 走旧分阶段构建路径 | 显式传 `--staged` 或继续用 YAML | `apelock.toml` 走 v2 统一流程 |
| `APELOCK_KRL_STATE` | `~/.apelock/krl_epoch.state` | KRL epoch 单调状态文件 | 指定独立路径即可切换 | 回退 epoch 一律拒绝 |

## 7. 弃用与移除时间表

| 阶段 | 版本窗口 | 旧命令 | 旧配置 | 旧产物 | 说明 |
|---|---|---|---|---|---|
| 兼容提示期（当前） | v1.11.x（S3 起，S8 收口） | 42 个别名全部可调用；顶层帮助标 `(legacy)`，stderr 提示可关 | YAML/JSON 双读并告警，`project migrate` 可转换 | ABX v1/v2、LIC v2/v3、APEASSET1/2/3 全部可读 | 新能力默认开启，旧路径保留 |
| 主版本移除窗口 | 最早 V2.0（下一个主版本） | 仅在主版本发布时允许移除，且**至少跨越两个次版本**的提示期 | 旧配置迁移入口保留到主版本 | 读兼容继续保留（产物读取不随主版本移除） | 扩展入口 `webui/center/gui/ds` 不在移除范围 |
| 移除后 | V2.x 起 | 旧命令从解析器删除；错误信息指向新命令 | 旧配置不再双读（`project migrate` 仍可从备份迁移） | 旧产物继续可读 | 任何提前移除都属于破坏性变更，必须走主版本 |
| MCP 旧工具弃用期 | V2.0 GA → V2.1（不早于 2027-06-30） | 旧 13 工具可调用，`tools/list` 带 `deprecated`/`migrate_to`，调用结果带 `_deprecation`；映射见 `docs/MCP_SERVER.md` §2.0 | 不适用 | 不适用 | 迁移验收通过后方可移除；不改动工具名与参数契约 |
| RPC 传输升级 | V2.0 GA 起 | 不适用 | 不适用 | 不适用 | `RpcClient` 默认 IPC 优先、HTTP 备选；需固定通道时设 `APELOCK_RPC_TRANSPORT=ipc|http`，方法契约不变 |

**Web→Host 运行时适配（D-A3/D-A4，V2.0 GA 起）**

- Web 中心账号调用 Host：`session.handshake` 带 `principal_type:"web"` +
  `web_role`（+ `tenant_id`），角色与作用域由 `service_host/web_rbac.py`
  按 `LEGACY_ROLE_MAP` 单向解析，客户端传入的 `role` 被忽略；Python 侧
  用 `RpcClient.from_web_session(web_role, tenant_id)`。`customer` 与未知
  角色直接拒绝，`tenant_admin` 必须携带 `tenant_id`。
- 旧中心构建状态只读适配：`apelock/status_adapter.py` 的
  `map_legacy_status()` / `legacy_build_view()` 与 Host 方法
  `system.map_legacy_status`；`queued→ready`、`building→running`、
  `completed→succeeded`、`failed→failed`，`retry` 是动作（attempt+1）。
  反向适配与未知状态显式拒绝，不写回旧状态源。

执行规则：
1. 旧别名只做路由转发，不改变旧命令参数语义；修复旧命令行为仍需同步其新命令。
2. 每次发布必须在 `README.md` 版本史与 `docs/COMPATIBILITY.md` §7 写明兼容状态。
3. 主版本移除前至少提前一个次版本在 release notes 中公告。

## 8. 升级与回滚检查单（发布演练）

```bash
# 1) 新链路：密钥 → 默认 v4 签发 → 校验
apelock license keygen -d keys
apelock license issue --key keys/private.pem --product APP \
  --expiry 2030-01-01 --license-id L-V4 -o app_v4.lic
apelock license verify app_v4.lic --pubkey keys/public.pem --product APP --bound

# 2) 回滚签发 v3（旧验证端兼容）
apelock license issue --key keys/private.pem --product APP \
  --expiry 2030-01-01 --license-id L-V3 --lic-version 3 -o app_v3.lic
apelock license verify app_v3.lic --pubkey keys/public.pem --product APP --bound

# 3) 旧别名仍可用（弃用提示可关）
apelock sign --key keys/private.pem --product APP --expiry 2030-01-01 -o legacy.lic
APELOCK_NO_DEPRECATION=1 apelock sign --key keys/private.pem \
  --product APP --expiry 2030-01-01 -o legacy2.lic

# 4) 旧配置迁移预演
apelock project migrate . --dry-run
```

一键演练脚本（全流程在临时目录执行，不触碰真实密钥）：

```bash
python scripts/rollout_rollback_drill.py
```

## 9. 常见问题

- **升级后脚本报「未知命令」？** 不会：旧命令仍可路由；若 stderr 出现
  「弃用提示」，按提示换成新命令即可，或设 `APELOCK_NO_DEPRECATION=1`
  临时静默（CI 日志用）。
- **旧验证端验不了新签发的证？** 默认已切 v4：给旧验证端签发时加
  `--lic-version 3`。
- **ApeBox 验旧证失败？** 先确认使用对应公钥与 `--product`；v4 证按 `kid`
  选择信任环公钥；需要吊销校验时再给 `--krl/--krl-pubkey`。
- **想回到 ABX v1/v2 交付？** 不要设置 `APELOCK_ABX_V3`（或移除后重启
  中心进程）。
