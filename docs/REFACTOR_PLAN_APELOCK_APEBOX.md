# ApeLock / ApeBox 接口重构方案

> 状态：方案稿（待评审）｜日期：2026-12-19｜基线：ApeLock 1.11.91 / ApeBox 1.0.0
>
> 依据：当前仓库代码与文档实测（CLI 帮助、配置加载器、ABX / APE-Asset / 许可证实现），
> 以及 `docs/CLI参数完整手册.md`、`docs/APEBOX_ABX容器架构说明.md`、`docs/APEBOX_USAGE.md`。
> 本文是**实施计划**，不是能力声明；标注“新增 / 目标 / 待实现”的内容均为后续工作项，
> 不代表当前版本已经具备。
>
> 配套执行清单：[REFACTOR_TASK_BREAKDOWN.md](REFACTOR_TASK_BREAKDOWN.md) —— 把原提案 101 项任务
> 对齐到现有代码（复用 / 编排 / 升级 / 延后），并给出任务包、依赖顺序与进度快照。
> 方案稿 §9.3 是“计划”，执行清单 §4 是“实际进度”。
>
> 配套执行流程：[REFACTOR_EXECUTION_FLOW.md](REFACTOR_EXECUTION_FLOW.md) —— 合理性评估、
> 三套阶段编号对照（本文 §9.3 为统一口径 S0–S8）、每阶段进入/出口门禁与当前位置（S8）。

## 0. 结论摘要

方向采纳：**保留底层能力，重构上层接口；ApeLock 负责保护与构建，ApeBox 负责交付与运行；
两者之间收敛为一套带签名、可验证、可演进的交付协议。**

结合仓库现状，对原提案做五点校正后再落地：

1. **签名语义分命令，不是全部 advisory。** 当前 `run` 与自解压 exe 已是 fail-closed
   （未签名/验签失败拒绝执行）；advisory 只适用于 `verify` / `info` / `extract`。
   因此“严格模式”的重点是把 `verify` 默认改为严格校验，`info` / `extract` 保持诊断语义，
   `--allow-unsigned` 收敛为仅测试可见的隐藏开关。
2. **签名密钥与内容加密密钥在算法上已经分离，问题在身份与生命周期。** 当前 Ed25519
   用于许可证、构建清单、容器签名；内容加密走 `bind_fp` / `outer_key` / `code_seed`
   派生的 PRF + HMAC。真正缺的是 `kid`（密钥标识）、多公钥信任环、轮换/吊销流程，
   以及许可证签名密钥与发布签名密钥的职责拆分。
3. **配置文件不是简单重复，而是三种语义。** `apelock.toml` 承载保护清单与打包配置，
   `apelock.yaml` 承载交付编排，`apelock.json` 承载构建钩子与插件（属于构建侧可执行代码，
   有明确信任边界）。统一到 `apelock.toml` 时必须保留 `[hooks]` / `[plugins]` 的显式
   授权语义与迁移告警，不能静默合并或静默执行。
4. **8 个核心命令 + 扩展命令，不是只留 8 个入口。** 当前 42 个一级命令（含子命令 93 条）
   全部保留兼容别名；`webui` / `center` / `gui` / 实验性 `ds` 等归入扩展入口，
   不占核心命令位，也不在默认帮助里干扰普通用户。
5. **资源保护统一的是逻辑协议与适配器契约，不是所有平台共用同一种物理格式。**
   PC 端 APE-Asset v3、MCU 端 APEASSET1 的差异来自内存、文件系统与运行时能力；
   统一“清单语义 + 密钥派生描述 + 读取接口 + 能力位”，物理编码按 profile 落地，
   不要求 K230 / 嵌入式依赖 ApeBox Rust 壳。

另外，上一轮已收口的事项（`apebox-build.yml` 的 clippy 硬门禁、测试代码 3.6 兼容、
3.9+ 特性门控、`docs/COMPATIBILITY.md` §7 已知边界）不在本轮重开；本轮方案不改写
这些边界，只在其上做接口层重构。

---

## 1. 现状盘点

### 1.1 ApeLock CLI

| 项目 | 现状 | 问题 |
|---|---|---|
| 一级命令 | 42 个（`apelock --help` 实测） | 命令按历史迭代叠加，普通用户难以判断入口 |
| 含子命令总数 | 93 条（手册 v1.11.89 统计） | 手册由 argparse 生成但未随版本自动重生成，已落后于 1.11.91 |
| 参数定义 | 845 个 | 大量引擎/密码学/运行时参数直接暴露在一级命令 |
| 典型重叠 | `packplan` / `easy-pack`；`pack` / `dir` / `lock`；`build` / `package` / `deliver`；`genkeys` / `sign` / `licgate` / `licserver` / `ops`；`assets` / `watermark`；`build-runtime` / `runtime-pack` / `rust-rt` | 同一任务需要跨多个命令拼参数 |
| 参数命名冲突 | 全局 `--profile FILE` 当前表示**构建进程性能采样** | 与原提案 `build --profile production`（配置档）冲突，需先改名 |
| 命令语义冲突 | 现有 `build` 表示“读 `apelock.yaml` → lock 的分阶段构建” | 与原提案“统一构建工作流”的 `build` 语义不同，需明确取代关系 |

### 1.2 配置入口

| 文件 | 读取模块 | 当前职责 | 重叠/风险 |
|---|---|---|---|
| `apelock.toml` | `apelock/protect_config.py`、`apelock/packconfig.py` | `[protect.dyn/vm/flatten]` 函数保护清单；`[pack]` 入口/图标/onefile 等 | 与 yaml 的 `protect`、`deliver` 字段部分重叠 |
| `apelock.yaml` / `.yml` | `apelock/project_config.py`（JSON 回退） | 交付单一事实源：`project/level/product/customer/expiry/assets/deliver/protect/plugins` | 与 toml 并存；缺 PyYAML 时只支持 JSON 形式 |
| `apelock.json` | `apelock/hooks.py`、`apelock/plugins.py` | `pre_build` / `post_build` 钩子、`plugins` / `ast_post` | 构建侧可执行代码，属于信任边界；与 yaml 的 `plugins` 重名 |

现状结果：一个完整项目可能需要同时维护三份配置；同名键（`protect`、`plugins`）
在不同文件中的优先级没有统一解释；`apelock config` 虽能看合并结果，但缺少“某个值来自哪个文件”
的逐键解释。

### 1.3 ApeBox CLI 与 ABX 协议

| 项目 | 现状 |
|---|---|
| 子命令 | `pack`、`verify`、`run`、`extract`、`info`、`fingerprint`、`assets`（unlock/list）、`runtime`（install/fetch）、`license`（verify）、`guard`（status/install/uninstall）、`doctor`、`verify-self`、`sign`、`verify-sign` |
| 容器 | ABX v1（`APEBOX1\n`，明文 + 清单 HMAC + 逐文件 sha256）；ABX v2（`APEBOX2\n`，PRF 流加密 + encrypt-then-MAC，ctx 与 APE-Asset 同源） |
| 签名 | `APEXSIG1\n` trailer：Ed25519 裸公钥 + 签名，覆盖容器起始到 trailer 魔数前的全部字节 |
| 验签语义 | `run` / 自解压 self-run：未签名、无公钥、验签失败一律拒绝；`verify` / `info` / `extract`：未签名告警但继续；`--allow-unsigned` 仅 `run` 可用 |
| 协议文档 | `docs/APEBOX_ABX容器架构说明.md` 描述了代码事实，但尚无规范性规范（字段、编码、签名范围、版本兼容、降级策略） |
| 交付清单 | `deliver` 产出 `DELIVERY_MANIFEST.json` + detached `.sig`，与 ABX 清单相互独立，存在双清单漂移风险 |
| 密钥参数 | `pack` / `run` 需要反复传 `--bind`、`--outer-key-env`、`--code-seed`、`--bind-license-id`、`--revoke-file`、`--rasp-interval`、`--pubkey`、`--license` 等 |

### 1.4 密钥、资源与运行期现状

| 领域 | 现状 | 缺口 |
|---|---|---|
| 签名密钥 | 许可证、构建清单、ABX 容器共用同一把 Ed25519 密钥；ApeBox 只验签、不持私钥 | 无 `kid`；无多公钥信任环；无签名密钥轮换/吊销清单；许可证签名与发布签名未拆分 |
| 内容加密 | `outer_key`（环境变量/文件/KMS）、`code_seed`（构建随机量）、`bind_fp`（设备绑定）→ `ctx` 派生 PRF 密钥 | 密钥类型、存放位置、轮换/泄露处置未在规范中集中定义；`apelock/kms.py` 当前只管理 salt |
| 许可证 | v3（`APELOCK-LIC3\n`，Ed25519，Python/C/Rust 等多实现差分）；支持机器绑定、功能位、`wrap` 授权信封 | 无 `kid` / 最低容器版本等字段；新字段需要 v4 或兼容扩展方案 |
| 资源容器 | APE-Asset v1/v2/v3（v3 加密清单）+ Python `AssetBundle` + ApeBox Rust 解锁；MCU 侧为 APEASSET1 + `mcu/apelock_mcu.py` | 无统一逻辑协议与适配器 API；ONNX/RKNN 适配器、C/C++ 轻量 Loader 尚未提供；PC 与嵌入式接口割裂 |
| 运行期防护 | 随机临时目录 + `create_dir`（已存在即失败）+ 逐文件 0600 + 符号链接检查 + 尽力覆写擦除 + 用户态 RASP-lite 周期复检 + 进程组终止 | 临时目录权限未显式 0700；无崩溃残留清扫；多实例隔离未成体系；运行日志完整性未定义；Windows reparse point / ACL 需补齐；许可证运行中到期的语义需明确；三平台一致性矩阵缺失 |
| 对外措辞 | 代码注释已写“尽力擦除，非安全删除保证” | 手册/宣传口径需统一，不能把擦除描述成不可恢复 |

---

## 2. 目标架构与职责边界

### 2.1 产品职责

| 维度 | ApeLock（保护与构建端） | 交付协议（中间层） | ApeBox（交付与运行端） |
|---|---|---|---|
| 使用者 | 开发者、构建机、CI、发布工程师 | 双方共同遵守的规范 | 客户设备、运维/支持人员 |
| 核心职责 | 项目分析、代码保护、编译打包、资源加密、授权签发、交付包生成与签名、构建/交付报告 | ABX v3 容器、许可证 v4、资源协议、签名清单、运行配置 | 容器验签、许可证验签与门禁、设备绑定、受控解密、启动、资源加载、完整性监控、运行审计 |
| 密钥 | 持签名私钥、内容加密密钥、构建随机量；只做签名与加密 | 只携带公钥/`kid`/密文/策略，不携带私钥 | 只持受信任公钥环与密钥引用；只验签、解密、校验 |
| 不做 | 不承担客户机运行期门禁与监控 | 不承载业务逻辑 | **不做代码混淆/代码变换**（继续由 ApeLock 承担） |
| 边界 | 不收集客户运行数据（除非显式接入授权中心/APM） | 不定义具体 UI/CLI 文案 | 不内置构建端能力；不提供“客户可改安全策略”的入口 |

### 2.2 端到端数据流

```
开发者环境
   │
   ▼
ApeLock（project → protect → build → asset → license → deliver → doctor）
   │  生成：受保护产物 + 资源容器 + 许可证 + 运行配置 + 签名清单
   ▼
交付协议（ABX v3 容器 + 许可证 v4 + 资源引用 + 运行配置 + 签名）
   │
   ▼
ApeBox（verify → 授权/设备绑定 → 受控解密 → 启动 → 资源加载 → 完整性监控 → 审计）
   │
   ▼
客户设备
```

### 2.3 设计原则

1. **单一事实源**：每个安全参数只在一个地方定义；命令行只是覆盖入口。
   交付包内以**受签名清单**为准，ApeBox 不要求用户重复输入密钥参数。
2. **密钥不出构建侧**：签名私钥、内容加密密钥永不进入 ABX、运行配置或客户命令行；
   客户侧只出现公钥、密钥引用（env/file/keyring/KMS）与 `kid`。
3. **默认安全**：默认流程产出已签名容器、已绑定许可证策略、已开启严格校验；
   降级/放宽必须显式、可见、可审计（开发测试开关不出现在普通帮助中）。
4. **兼容期渐进**：旧命令、旧配置、旧容器、旧许可证在兼容窗口内继续工作；
   移除只发生在主版本，且有自动映射与测试锁定。
5. **诚实边界**：所有安全能力继续按 `docs/CLAIMS.md` 与 `docs/COMPATIBILITY.md` §7
   的口径表述；接口重构不放大任何安全承诺。

---

## 3. 交付协议：ABX v3 与统一交付清单

### 3.1 目标

把 ABX 从“压缩/加密容器 + 可选签名 trailer”升级为**独立、稳定、可演进的交付协议**：
规范文档 + 测试向量 + 版本兼容策略 + 降级防护 + 严格验签语义。

### 3.2 ABX v3 规范要点（新增，待实现）

保留 v1/v2 读取兼容；写端在开关打开后默认输出 v3。建议使用新魔数 `APEBOX3\n`
而非在 v2 上叠 flag，避免旧解析器误读新语义。

| 区块 | 内容 |
|---|---|
| Header | 魔数、协议版本、关键/可选标志、密码套件 ID、头长度、`container_id`、创建时间、`signer_kid` |
| Manifest | 确定性编码（固定字段顺序、长度前缀，不依赖 JSON 解析器）；字段见下表 |
| Payload | 逐文件密文（沿用 v2 的 PRF + encrypt-then-MAC 思路，套件可扩展）；分块/压缩作为条目属性 |
| Signature | `APEXSIG2` 块：`kid`、算法、签名值、可选产品密钥证书链；签名覆盖规范化清单 + 策略 + 文件摘要 |

清单字段（逻辑定义，字节级布局在 `docs/ABX_SPEC.md` 锁定）：

| 字段 | 说明 |
|---|---|
| `format_version` | 容器格式版本（3） |
| `container_id` / `build_id` | 本次构建唯一标识，用于溯源与可选许可证绑定 |
| `created_at` | 构建时间（UTC） |
| `entry` | 入口路径、启动类型（python / native / self）、默认参数 |
| `runtime` | 目标 OS/架构、Python ABI 范围、运行时包 ID/哈希 |
| `files[]` | 路径、明文大小、明文 SHA-256、密文套件、nonce/seed、tag、分块参数、压缩算法 |
| `assets[]` | 资源 ID、引用路径、大小、SHA-256、资源 profile/版本、解锁所需的密钥上下文引用（不是密钥值） |
| `license` | 产品名、可选 `license_id`、绑定策略（机器指纹/设备 uid/无）、功能位、`min_abx_version` |
| `policy` | `require_signature`、`min_version`、降级下限/策略纪元、`allow_unsigned=false`、运行期防护默认值（RASP 周期、反调试开关等） |
| `signature` | `kid`、算法、签名值；可选根密钥→产品密钥证书链 |

### 3.3 签名范围与严格模式

- **签名范围**：规范化清单（含 `policy`、`license`、`assets` 引用、文件摘要）+ 头关键字段；
  文件内容通过清单中的哈希/标签间接覆盖。禁止“只签 payload 不签 policy”。
- **命令语义矩阵**（目标）：

| 命令 | 未签名 | 已签名但验签失败 | 未知 `kid` | 低于策略下限 |
|---|---|---|---|---|
| `apebox run` / 自解压 | 拒绝 | 拒绝 | 拒绝（除非显式导入信任） | 拒绝 |
| `apebox verify`（默认） | 拒绝 | 拒绝 | 拒绝 | 拒绝 |
| `apebox verify --advisory` | 告警，退出码 0 | 拒绝 | 拒绝 | 告警/按策略 |
| `apebox info` | 显示“未签名” | 显示失败原因，不执行 | 显示未知 | 显示 |
| `apebox extract`（仅开发诊断） | 告警 | 拒绝 | 拒绝 | 告警 |
| `apelock deliver` | 不产出（除非 `--dev-unsigned`） | — | — | — |

- `--allow-unsigned` 仅保留为测试/开发隐藏开关：不出现在默认帮助、自解压 exe 永不接受、
  打印醒目告警并写入运行审计。
- `apelock deliver` 默认签名；缺签名密钥时失败而非降级为未签名产物。

### 3.4 防降级与重放边界

- 清单内签名的 `policy.min_version` + 验证端受信任下限（嵌入或信任配置）+
  许可证中的 `min_abx_version` 三者取最大值；低于下限的 v1/v2/v3 容器拒绝。
- 可选：许可证 v4 绑定 `container_id`/`build_id`，防止把旧版已签名包配新许可证重放。
- **诚实边界**：纯离线场景无法彻底阻止“旧版合法签名包重放”；通过许可证绑定、
  受信任下限随版本更新、在线吊销/短期票据提高门槛，不宣称离线绝对防回滚。

### 3.5 交付包与清单权威

```
dist/
  app.abx                  # ABX v3，内嵌签名清单（唯一权威）
  app.abx.lic              # 许可证 v4（或由清单引用）
  assets/*.ape             # 可选，清单记录哈希与资源 profile
  DELIVERY_MANIFEST.json   # 由内嵌清单导出的可读报告（非权威，禁止手改后当事实源）
  DELIVERY_MANIFEST.sig    # 可选 detached 签名，供 CI/客户快速核验
```

规则：ABX 内嵌清单是权威；`DELIVERY_MANIFEST.json` 若存在，ApeBox `verify` 必须校验其与
内嵌清单一致，不一致即拒绝。这样既保留客户/CI 的可读报告，又消除双清单漂移。

---

## 4. 密钥体系

### 4.1 密钥分类与存放

| 密钥类型 | 用途 | 存放位置 | 当前状态 | 目标 |
|---|---|---|---|---|
| 根信任公钥 | 验证签发体系/产品密钥证书/密钥吊销清单 | ApeBox 内置或受信任配置 | 当前直接使用签发公钥，无根/产品分层 | 支持根密钥 + 可选产品密钥证书链 |
| 许可证签发私钥 | 签发 `.lic` | 开发者安全环境、CI secret、HSM/KMS | 与容器/清单签名共用一把 Ed25519 | 独立 `kid`；建议与发布签名密钥拆分 |
| 发布/容器签名私钥 | 签 ABX 清单、交付清单、构建清单 | 构建机/发布流水线安全环境 | 同上 | 独立 `kid`；私钥不进 ApeBox |
| 内容加密密钥（outer key） | 资源/容器内容加密 | 独立密钥管理（env/Vault/KMS/文件引用） | 已有 `--outer-key` / `--outer-key-env` | 明确生命周期与轮换；绝不用于签名 |
| 代码种子（code seed） | 关联代码与资源、每构建随机量 | 构建产物内受保护载荷 / 清单 | 已有 | 保持非长期机密定位；每构建轮换 |
| 设备绑定信息 | 约束授权设备 | 许可证、运行期派生 | 已有机器指纹/uid | 统一命名与绑定策略描述 |
| 运行期盐（salt） | C 运行时载荷加密 | 构建机 KMS/文件，永不分发 | `apelock/kms.py` 已支持 file/env/http/vault | 纳入密钥清单与轮换文档 |
| CI 计数密钥 | `features ci=N` 本地计数 HMAC | CI 机器 | 已有 `ci-keygen` | 保持独立，不与签发密钥混用 |

**硬规则**：Ed25519 签名密钥只用于签名；PRF/HMAC 内容密钥只用于加密与完整性；
两类密钥的配置项、API 与文件格式不得互相接受。运行配置中出现私钥字段一律拒绝。

### 4.2 `kid`、信任环与轮换

- `kid = hex(SHA-256(公钥原始字节))[:16]`，写入许可证 v4、ABX v3 清单、交付清单与签名块。
- ApeBox 信任配置（公钥环，仅公钥）：

```toml
[[keys]]
kid = "3f2a..."
algorithm = "ed25519"
purpose = ["license", "release"]
public_key = "keys/release-2026.pub"
status = "active"        # active | retired | revoked
not_after = "2028-12-31"
```

- 验证规则：按 `kid` 选钥；`revoked` 直接拒绝；`retired` 仅接受 `not_after` 之前签发的产物；
  未提供 `kid` 的旧格式按旧逻辑使用默认公钥并给出兼容提示。
- 轮换流程：信任环同时放入新旧公钥 → 新产物用新 `kid` 签发 → 旧公钥转 `retired`
  → 超过最长许可证有效期后移除。全过程不需要同时更换内容加密密钥。
- 吊销：新增**签名密钥吊销清单（KRL）**，由根密钥签名，字段含 `kid`、原因、生效时间、
  清单纪元；支持文件导入、授权中心在线下发、短期票据服务侧校验。高安全策略可要求
  “必须提供未过期 KRL”。
- 恢复：根密钥离线备份；产品/发布密钥丢失时用根密钥重签或重新签发公钥环并重签产物；
  内容密钥泄露时重新加密并轮换 outer key；不提供“找回私钥”后门。

### 4.3 许可证 v4（S6 已实现）

- 新魔数 `APELOCK-LIC4\n`，独立域分隔签名消息，新增字段：`kid`、`min_abx_version`、
  可选 `container_binding`（绑定 `container_id`/`build_id`）。
- 现有 v3 验证路径全部保留；v4 需要同步更新所有验证实现：
  Python（`license.py`、`licgate.py` 生成的门禁源码、授权中心/离线激活）、
  C 运行时、Rust（`apebox-core/src/license.rs`）、MCU loader、Java/C# 门禁模板；
  以 `apebox/tools/parity_test.py` 与 RFC 向量锁定跨实现一致。
- 嵌入式/MCU loader 已同步支持 v4；S6.3 起默认签发 v4，`--lic-version 3` 可回退。

---

## 5. ApeLock CLI v2

### 5.1 核心命令（8 个）与扩展入口

| 新命令 | 核心职责 | 合并的旧能力 |
|---|---|---|
| `project` | 项目初始化、扫描分析、配置查看/解释、迁移 | `init`、`config`、`packplan`（扫描/规划）、`quickstart`（向导） |
| `protect` | 代码保护与保护引擎配置（文件/目录/目标维度） | `lock`、`pack`、`dir`、`harden`、`bcprotect`；`mcu lock` 归入 `--target k230`；`ds` 作为实验扩展 |
| `build` | 统一构建工作流：编译/打包/产物验证/报告 | `build`、`package`、`easy-pack`、`native`、`smoke`（默认验证）、`packplan` 的计划输出 |
| `license` | 密钥、签发、激活、吊销、门禁生成、授权服务、运营 | `genkeys`、`sign`、`licserver`、`licgate`、`ops`、`license`、`mcu issue`（`--target k230`） |
| `asset` | 资源加密、校验、水印、资源密钥管理 | `assets`、`watermark`、`mcu assets`、`mcu asset-key`（`--target k230`） |
| `runtime` | 运行时构建、多平台组装、Rust 运行时检查 | `build-runtime`、`runtime-pack`、`rust-rt` |
| `deliver` | 交付包生成（ABX 打包+签名）、配套核对、多版本收纳、交付报告 | `deliver`、`deliver-check`、`merge`、`manifest`（清单签名/校验）、`sign-exe`（交付签名） |
| `doctor` | 环境自检、兼容性、平台清单、指纹、KMS 连通性、诊断报告 | `doctor`、`env`、`list-platforms`、`fingerprint`、`kms`、`trace-html`、`vm-coverage` |

扩展入口（保留一级入口或 `apelock ext <name>`，不计入 8 个核心）：
`webui`、`center`（打包分发中心）、`gui`、`ds`（实验）、以及未来插件。
旧命令全部保留为兼容别名（见附录 A），打印弃用提示，映射到新命令。

### 5.2 参数分层

| 层级 | 面向对象 | 暴露方式 | 典型参数/字段 |
|---|---|---|---|
| 基础 | 普通用户 | 默认 `--help` 与 `apelock.toml` 基础段 | 项目路径、`-o/--output`、`--config`、`--profile`、`--level L1..L5`、`--target` |
| 高级 | 有经验开发者 | `--help --advanced`、配置文件高级段 | 引擎选择（`--engine`）、模块 include/exclude、许可证策略（`expiry/features/binding`）、资源策略（`chunk/compress/exclude`）、运行时选择（`--rt c|py`、`--platform`） |
| 专家 | 内部开发、CI、安全工程师 | `--help --all` 或 `--expert` / `[protection.expert]`；默认帮助隐藏 | `--cipher`、`--rounds`、`--payload-mode`、`--keybind`、`--fp-components`、`--outer-key-url`、`--ticket-*`、`--high-security`、`--obf-code`、`--flatten-min-blocks`、`--proc-mitigation`、`--hook-check-interval`、`--runtime-patch`、`--seed`、`--no-verify`、`--trace` |

规则：

- 常规任务不需要专家参数；专家参数一旦使用，写入构建报告与 trace，便于审计复现。
- 安全相关配置键（如 `function_compile`、`string_encrypt`、`control_flow`）若当前目标/解释器
  不支持，必须**显式报错**而非静默忽略，避免用户误以为已获得该保护。
- 命名冲突处理：
  - 现有全局 `--profile FILE`（性能采样）暂不改名；新命令的 `--profile` 作为**子命令级参数**
    （独立 dest，如 `config_profile`），因此 `apelock --profile perf.json fingerprint` 与
    `apelock build ./app --profile production` 可并存。后续再把性能采样改名为 `--perf-profile`
    并保留旧名别名。
  - 现有 `build`（`apelock.yaml` 分阶段构建）语义并入新 `build`：保留原参数与旧分支，
    当 `--config` 指向 YAML 或仅存在 `apelock.yaml` 时走旧路径；旧行为也可用 `build --staged` 显式调用。
  - `mcu` 从一级命令收敛为**目标维度**（`--target k230`），横跨 `protect` / `license` / `asset`。

### 5.3 统一配置 `apelock.toml`（schema v2，目标格式）

```toml
config_version = 2

[project]
name = "MyVisionApp"
version = "1.0.0"
entry = "main.py"
language = "python"            # python | java | csharp

[build]
target = "windows-x64"         # 统一平台名（映射到现有 --platform / 运行时矩阵）
mode = "standalone"            # source | standalone | native | wheel
engine = "auto"                # auto | launcher | nuitka | pyinstaller | ...
output = "dist"
verify = true                  # 构建后自动 smoke / 自验证

[protection]
level = "L3"                   # L1..L5，对应现有 --level
engine = "auto"                # auto | c | py | vm | bcc ...
target = "desktop"             # desktop | k230

[protection.modules]
include = ["src/**"]
exclude = ["tests/**"]

[protection.features]
string_encrypt = true          # -> --strings（更强可用 --mix-str）
control_flow = true            # -> --flatten
function_compile = false       # -> --bcc-functions（3.9+；不支持时显式报错）
anti_debug = false             # -> --anti-debug
# 可选：anti_dump / private / assert_call / proc_mitigation / wrap_mode / vm / dyn ...

[license]
enabled = true
product = "MyVisionApp"
binding = "machine"            # none | machine（构建时绑定）| machine-envelope（lic-wrap 逐机签发）
expiry = "2028-12-31"
features = "pro"
# key_id = "..."               # 指定签发密钥 kid
# revoke_file = "revoked.txt"

[assets]
enabled = true
encrypt = true
include = ["models/**", "data/**"]
chunk_size = 16                # MB；>0 触发分块
compress = true
target = "desktop"             # desktop | python | k230 | c

[delivery]
format = "abx"                 # abx（v3）；后续可扩展
runtime = "apebox"
sign = true
strict = true
output = "dist"

[runtime]
platforms = ["windows-x64"]

[hooks]                        # 迁移自 apelock.json；构建侧可执行代码，需显式启用
enabled = false
# pre_build = "..."
# post_build = "..."

[plugins]
# modules = []

[secrets]                      # 只允许引用，禁止内联私钥/明文机密
outer_key = "env:APELOCK_OUTER_KEY"
# signing_key = "file:keys/private.pem"
```

字段映射与实现状态（“现有能力”均可在当前版本找到对应实现）：

| 配置字段 | 映射到现有能力 | 状态 |
|---|---|---|
| `project.name` / `entry` | `--product` / 输入文件、`[pack] entry` | 已有能力，新字段名 |
| `build.target` | `--platform`、`list-platforms` 标准名 | 需统一命名与校验 |
| `build.mode` | `package` 的 PyInstaller / Nuitka / 原生启动器 / wheel | 需定义模式枚举 |
| `protection.level` | `lock --level L1..L5` | 已有 |
| `protection.engine` | `--rt c|py`、`--vm`、`--dyn`、`--bcc-functions` | 需定义 `auto` 解析规则 |
| `protection.modules.include/exclude` | `[protect.dyn/vm/flatten]` 选择器 | 新统一 schema，映射到现有选择器 |
| `protection.features.string_encrypt` | `--strings` / `--mix-str` | 已有 |
| `protection.features.control_flow` | `--flatten` | 已有 |
| `protection.features.function_compile` | `--bcc-functions`（Nuitka；3.9+） | 已有，需 3.8 fail-closed 提示 |
| `protection.features.anti_debug` | `--anti-debug` | 已有 |
| `license.binding` | `--bind` / `--lic-wrap` / `--keybind` | 需明确三种模式语义 |
| `license.expiry/features/product` | `sign` / `lock --expiry` / `ops issue` | 已有 |
| `assets.*` | `assets pack`（chunk/compress/exclude/seed） | 已有，目标 profile 扩展 |
| `delivery.*` | `deliver` + `apebox pack` + 签名 | 目标：ABX v3 + 严格签名 |
| `hooks` / `plugins` | `apelock.json` 的钩子/插件 | 迁移保留信任边界 |
| `secrets.*` | `--outer-key-env`、`APELOCK_KMS_BACKEND`、密钥文件引用 | 新引用语法，禁止内联私钥 |

配置规则：

- **优先级**：命令行显式参数 > 选中 `--profile` > 项目 `apelock.toml` > 用户全局配置 > 默认值。
- **可解释**：`apelock project config --explain` 逐键输出“生效值 + 来源文件/键 + 被覆盖值”；
  现有 `apelock config` 升级为该命令的别名。
- **校验**：`config_version` 必须匹配；未知的安全相关字段/非法组合报错；
  旧文件 `apelock.yaml` / `apelock.yml` / `apelock.json` 继续可读但打印弃用告警，
  提示运行 `apelock project migrate`。
- **迁移**：`project migrate` 生成 v2 `apelock.toml` 并保留 `.bak`；`apelock.json` 中的
  `hooks`/`plugins` 仅在显式确认（如 `--accept-hooks`）时写入 `[hooks] enabled = true`，
  否则只保留注释提示，防止构建侧代码被静默启用。

### 5.4 普通用户路径

```bash
apelock project init ./MyVisionApp     # 生成 apelock.toml（可选向导）
apelock project scan ./MyVisionApp     # 依赖/入口/打包规划分析，输出建议
apelock build ./MyVisionApp            # 按配置保护 + 构建 + 验证
apelock deliver ./MyVisionApp          # 资源 + 许可证 + ABX v3 打包签名 + 核对 + 报告
```

高级用户路径：

```bash
apelock protect ./MyVisionApp --level L4
apelock build ./MyVisionApp --profile production
apelock doctor --deep
```

`deliver` 内部顺序固定并写入报告：读取并校验配置 → 保护（必要时先 build）→
资源打包 → 许可证签发/绑定（若启用）→ ABX v3 打包 → 签名 → 交付清单导出 →
`deliver check` → 产物验证。任何一步失败即中止，不产出“半成品交付包”。

---

## 6. ApeBox CLI v2

### 6.1 核心命令（5 个）

| 新命令 | 用途 | 说明 |
|---|---|---|
| `run BUNDLE [--config FILE]` | 验证并运行交付包 | 默认只接受交付包；自动读取内嵌清单、许可证、公钥环与运行配置；密钥只从可信来源/引用解析 |
| `verify BUNDLE [--config FILE] [--advisory]` | 严格校验容器、签名、许可证、设备绑定与策略 | 默认严格；`--advisory` 仅诊断用 |
| `info BUNDLE [--device] [--assets]` | 查看交付包信息、设备信息 | `--device` 取代 `fingerprint`；`--assets` 显示资源清单 |
| `license <verify|status|inspect>` | 查看/验证许可证状态 | 保留现有 `license verify`，新增 `status`/`inspect` |
| `doctor [--deep] [--config FILE]` | 运行环境自检 | 含容器格式、下载器、签名能力、公钥环、指纹、运行时安装辅助 |

### 6.2 旧命令处置

| 旧命令 | 目标归属 | 说明 |
|---|---|---|
| `pack` | 移至 ApeLock `deliver` | ApeBox 内部保留隐藏命令供 ApeLock 调用（或改为库调用）；不面向客户文档 |
| `extract` | 开发诊断工具 | 隐藏/`--dev`；不默认提供给客户 |
| `fingerprint` | `info --device` | 兼容别名保留一个周期 |
| `fingerprint-parts` | `doctor --fingerprint-parts`（开发） | 仅诊断 |
| `assets list` | `info --assets` | 资源清单展示 |
| `assets unlock` | 运行时内部资源加载接口 | 不作为普通用户命令 |
| `runtime install/fetch` | 安装器 / `doctor --runtime` 辅助 | 保留隐藏入口供 CI/运维 |
| `sign` / `verify-sign` | 移至交付签名工具（ApeLock `deliver sign-exe` 等） | 客户侧不暴露代码签名能力 |
| `guard` | 运行时内部模块 | 驱动安装由管理员工具/内部命令完成 |
| `verify-self` | `doctor --self` 或内部更新校验 | 保留内部调用 |

### 6.3 运行配置（`customer.toml`，仅必要覆盖）

```toml
[runtime]
python = "python"              # 可选；缺省按清单/环境探测
args = []

[license]
path = "MyVisionApp.abx.lic"   # 缺省自动发现 <bundle>.lic
product = "MyVisionApp"

[secrets]
outer_key = "env:APEBOX_OUTER_KEY"
bind = "auto"                  # 设备指纹自动获取
code_seed = "manifest"         # 从签名清单/容器读取

[security]
rasp_interval_ms = 2000
anti_debug = true
strict_signature = true

[keys]
trusted = "keys/trusted.toml"  # 仅公钥环
```

规则：

- 安全默认值来自**受签名清单**；`customer.toml` 只做部署级覆盖（解释器路径、密钥引用、
  运维参数），且不能放宽清单强制项（如 `require_signature=true` 时不能通过配置关闭）。
- 配置中的密钥项只接受引用语法（`env:` / `file:` / `keyring:` / `kms:`），
  解析到私钥材料（含 `private`、`pfx`、私钥 PEM 块）直接拒绝。
- `apebox run MyVisionApp.abx` 为默认路径：自动发现许可证、读取内嵌清单与可信公钥环，
  用户无需重复输入 `--bind` / `--outer-key-env` / `--code-seed` / `--pubkey` / `--license`。
- 实现上把 `apebox-cli/src/main.rs` 的手写分派拆为命令模块与参数表，
  保持零第三方依赖与现有 clippy 硬门禁；`cargo test` 与跨语言差分同步更新。

---

## 7. 资源保护统一协议与适配器（S7 已实现）

### 7.1 两层设计

- **逻辑协议（APE-ASSET Protocol v1，新增规范）**：所有平台一致的清单语义与读取契约。
- **物理 profile**：按目标能力选择编码，不要求跨平台字节级相同，但必须能由同一逻辑模型描述。

逻辑清单字段：

| 字段 | 说明 |
|---|---|
| `protocol_version` | 逻辑协议版本 |
| `profile` | `desktop-v3` / `python` / `mcu-v1` / `c-v1` 等 |
| `asset_set_id` / `version` | 资源集标识与版本 |
| `entries[]` | 资源 ID、媒体类型、明文大小、明文 SHA-256、分块、压缩、加密套件 |
| `kdf` | 密钥派生 profile：参与因子（`bind_fp` / `outer_key` / `code_seed` / `device_uid`）与上下文标签 |
| `binding` | 绑定策略（机器指纹 / 设备 uid / 无） |
| `capabilities` | 流式、随机访问、压缩、加密清单、签名必需等 |
| `signature` | 可选清单签名与 `kid`（正式交付建议必需） |

### 7.2 适配器与能力矩阵

| 运行环境 | 适配器 | 加载方式 | 备注 |
|---|---|---|---|
| Windows / Linux / macOS | ApeBox Runtime（Rust） | 解密进受控目录或内存；与代码产物同域 | 桌面主路径；复用现有 `apebox` 解锁逻辑 |
| Python 应用 | Python Asset Loader（`apelock.assets.AssetBundle`） | `read()` 返回 bytes / `open()` 返回 BytesIO | 现有 v1/v2/v3 继续可读；新增 profile 选择 |
| ONNX / RKNN | 模型加载适配器 | ONNX Runtime 支持内存字节；RKNN 若只接受路径则写入受限临时文件并登记擦除 | 路径型 SDK 的明文落盘边界需在文档写明 |
| K230 / CanMV | MCU Asset Loader（`mcu/apelock_mcu.py`） | MicroPython 流式/整文件解密到 RAM；沿用 APEASSET1 兼容子集 | 不依赖 ApeBox；内存上限决定分块与压缩策略 |
| 其他嵌入式 | 轻量 C/C++ Loader | 单文件/可链接实现，按 profile 解密读取 | 只实现逻辑协议子集，能力位声明 |

统一读取接口（Python 语义示例，其他语言同构）：

```python
reader = open_asset_set(path, key_refs=...)
reader.list()                 # -> [AssetInfo]
reader.read(asset_id)         # -> bytes
reader.open(asset_id)         # -> 流式读取
reader.verify()               # -> bool / 抛出异常
reader.close()
```

兼容与落地顺序：

1. 保留 APEASSET1 / v2 / v3 读取；写端按 `--target` 选择 profile。
2. 先抽出逻辑清单与适配器接口，再让 Python / Rust 共用同一套一致性测试向量。
3. 随后实现 C/C++ Loader、ONNX/RKNN 适配器与 K230 loader 对齐；
   K230 保持 `APEASSET1` 兼容，不强行支持 v3 加密清单。

---

## 8. 运行安全增强（ApeBox）

当前已有基础：随机临时目录 + `create_dir`（已存在即失败）+ 逐文件 0600 +
路径符号链接检查 + 尽力覆写擦除 + 用户态 RASP-lite 周期复检 + 进程组终止。
以下为需要补齐/规范化的项：

| # | 项目 | 目标设计 | 验证方式 |
|---|---|---|---|
| 1 | 临时目录创建与权限 | 目录显式 0700（Windows 限制 DACL）；校验属主；拒绝符号链接/reparse point；随机名 + 独占创建；限制父目录可写风险 | 单测：预创建同名路径、符号链接、权限断言（三平台） |
| 2 | 多实例运行隔离 | 每次运行独立目录与实例 ID；不共享可变缓存；清理只针对本实例目录 | 并发 N 实例互不干扰测试 |
| 3 | 异常终止清理 | 正常路径 Drop + 显式清理；信号处理（SIGINT/SIGTERM）；进程组/Windows Job Object 终止；父进程看门狗 | 注入崩溃/强杀后检查残留与进程组 |
| 4 | 运行中许可证到期 | 周期复检到期即终止（默认无宽限，可配置）；退出码 8；记录审计事件；检测时钟回拨 | 运行中过期、换证、时钟回拨测试 |
| 5 | 崩溃残留处理 | 启动时清扫超龄且属主匹配、带实例标记的残留目录；不删除活跃实例；有界清理并记录 | 强杀后再次启动验证清扫 |
| 6 | 运行日志完整性 | 结构化事件（JSONL）+ 单调序号 + 哈希链/HMAC（每次运行密钥）；可选只追加文件；不记录密钥 | 篡改/截断日志可检测 |
| 7 | 文件替换与符号链接攻击 | 清单路径规范化（拒绝绝对路径、`..`、符号链接/reparse 条目）；提取不跟随链接；执行前校验哈希；周期复检；减少 TOCTOU 窗口（内存执行或私有目录） | 符号链接/硬链接替换、路径穿越测试 |
| 8 | 跨平台行为一致性 | 明确 Windows / Linux / macOS 在临时目录权限、进程组/Job Object、信号、反调试、页保护上的差异矩阵；三平台 CI 覆盖 | 三平台测试矩阵 + 文档差异表 |

**措辞边界**：擦除只能描述为“用户态尽力覆写并删除”，SSD 磨损均衡、写时复制文件系统、
日志、页缓存、交换区、崩溃转储都可能保留副本；不得表述为不可恢复。该口径同步更新
`docs/APEBOX_USAGE.md`、ABX 规范与 `docs/CLAIMS.md` 的相关边界说明。

---

## 9. 可行性确认与重构步骤

### 9.1 可行性结论

**总体可行。** 底层能力（`lock`/`pack`/`dir`、`assets`、`license`、`deliver`、ABX v1/v2、
ApeBox 验签/受控运行）已经存在且有回归覆盖；本轮主要是新增编排层、规范与兼容层，
不需要推翻现有实现。但按当前仓库的硬约束，直接照提案动手会撞门禁或回归，需按以下
评估调整做法：

| 领域 | 可行性 | 代码依据 | 约束与调整 |
|---|---|---|---|
| ApeLock 8 命令 + 旧命令别名 | **可行（低风险）** | 42 个一级命令集中在 `_main_parser.py`（1004 行，预算已顶格）；35+ 测试直接调用旧命令；`test_v1159_format_bin` monkeypatch `_main_parser.cmd_pack/cmd_package`；`test_v11112` 从 `_main_parser` 导入 `cmd_quickstart/cmd_deliver` | 不重写旧注册；先移出少量注册块释放 `_main_parser` 预算，再用新模块注册 v2 命令；旧 handler 运行时从 `_main_parser` 解析，保留 monkeypatch 语义 |
| 配置统一 `apelock.toml` | **可行（中风险）** | `_mini_toml` 实测把 `config_version = 2` 读成 `"2"`、`chunk = 16` 读成 `"16"`、行尾注释不剥离；`protect_config.load_config` 对坏 TOML `except Exception: continue`；三份配置各有测试 | 先扩展 TOML 子集解析（整数/浮点/行尾注释/严格报错）并加单测；新 v2 加载器 fail-closed；旧加载器保留为兼容包装，不破坏 `test_v11112`/`test_v11122`/`test_v11169` |
| 包体棘轮 | **可行（流程约束）** | `tests/test_module_size.py` 的 `TOTAL_BUDGET = 56299` 已顶格；`_main_parser.py` 1004 行顶格 | 每步提交同步预算：搬旧代码优先于加新代码；新模块设 cap；总预算按实测上调并写理由，不能绕过门禁 |
| ABX v3 + 严格验签 + 信任环 | **可行（工作量最大）** | Rust `container.rs` 1362 行、`main.rs` 1523 行；v1/v2 + `APEXSIG1` 已稳定；Rust 零第三方依赖、clippy 已是硬门禁；`center_release.py` 仍调用 `apebox pack`，`parity_test.py` 调用 `fingerprint`/`fingerprint-parts` | 先拆 Rust 模块再加 v3；保留 v1/v2 读取；`apebox pack` 与 `fingerprint*` 保留隐藏/兼容入口并同步调用方；`verify` 默认严格，`run` 语义不变（本就 fail-closed） |
| 许可证 v4 | **可行（跨实现，需分批）** | v3 验证分布在 7 处：`license.py`、`licgate.py`（Java/C# 生成模板）、`packer.py` 与 `native.py` 的内嵌门禁源码、`runtime_src/apelockrt.c`、Rust `license.rs`、`mcu/apelock_mcu.py` | 先规范+向量，再 Python/Rust/C 桌面端，再生成门禁与 MCU；默认写 v3，7 处差分全部通过后再切默认 v4；ABX v3 可先于 v4 落地 |
| ApeBox CLI v2 + 运行配置 | **可行（需先决策配置格式）** | `main.rs` 手写解析；零第三方依赖，仓库只有 `ape_asset.rs` 里的 mini JSON，没有 TOML 解析器；`TempExtract` 已有随机目录/独占创建/0600 文件/符号链接检查/尽力擦除；`rasp_check_once` 已周期复验许可证 | 配置格式二选一：写约 200 行 TOML 子集解析器（推荐，与 ApeLock 一致）或复用 mini JSON；信任环用公钥文件/目录 + `kid` 派生，避免 `[[keys]]` 数组表；运行期加固在现有实现上增量补 |
| 资源协议与适配器 | **部分可行（依赖外部 SDK/硬件）** | APE-Asset v1/v2/v3 与 MCU `APEASSET1` 已有；无 ONNX/RKNN/C Loader；K230 真机与第三方 SDK 不在本机 | Python/Rust/MCU 子集先行并可本机验证；C/C++、ONNX/RKNN 作为可选适配器阶段（SDK 缺失 skip、mock 测试）；文档写明路径型 SDK 的明文落盘边界 |

### 9.2 必须先确认的决策（建议默认值）

| # | 决策 | 建议默认 | 理由 |
|---|---|---|---|
| D1 | `--profile` 冲突 | 新命令使用**子命令级** `--profile`（独立 dest `config_profile`）；暂不改全局性能采样 `--profile FILE` | `test_v1181_p5_build_profile` 依赖全局 `--profile`；argparse 子命令可单独定义同名参数，互不覆盖 |
| D2 | `build` 语义分流 | 保留旧参数；`--config` 为 YAML 或仅存在 `apelock.yaml` 且无 v2 配置时走旧路径；显式 `--staged` 走旧行为；其余走新流程 | `test_v11122::test_build_command_reads_yaml` 需继续通过 |
| D3 | ApeBox 运行配置格式 | `customer.toml` 用 TOML 子集解析器（表、键值、字符串/整数/布尔、字符串数组、注释）；信任环为公钥文件/目录 + `kid` 派生，KRL 用行文本/JSON | 保持与 ApeLock 配置一致；避免在零依赖 Rust 中实现完整 TOML/数组表 |
| D4 | 许可证 v4 切换时机 | ABX v3 与严格验签稳定后再做；默认写 v3，`--lic-version 4` 显式开启，全部验证器通过差分后切默认 | 旧验证端遇到未知 `LIC4` 会拒绝，必须所有端同步 |
| D5 | 资源适配器范围 | 第一阶段只做 Python / ApeBox Rust / K230 子集；C/C++、ONNX/RKNN 独立里程碑 | 后两者依赖外部编译器/SDK/硬件，本机无法完整验收 |
| D6 | 预算策略 | 每阶段提交同步 `tests/test_module_size.py`：搬移降预算、新模块设 cap、总预算按实测上调并说明 | 当前总预算与 `_main_parser` 均已顶格 |

### 9.3 重构步骤（按执行顺序）

> 每一步独立可回滚；完成后至少跑该步“验收”列出的测试。除特别说明外，旧命令行为不变。

#### 阶段 0：基线与规范（无行为变化）

- **S0.1 建分支与基线**：从当前主干建独立分支/worktree；记录 `scripts/test_fast.py --smoke`、
  `ruff`、`cargo test --release`、`cargo clippy --release -- -D warnings` 基线；新增
  `tests/test_cli_surface.py`，锁定 42 个旧命令可解析、`pack --help`/`license --help` 关键行、
  旧 `apelock --help` 命令集合。
  - 验收：新增测试通过；基线结果留档。
- **S0.2 规范文档**：新增 `docs/ABX_SPEC.md`（先写 v1/v2 代码事实，再写 v3 草案：Header/Manifest/
  Payload/APEXSIG2、规范化编码、签名范围、错误码、兼容与降级策略）、`docs/KEY_MANAGEMENT.md`
  （`kid`、信任环、KRL、轮换）、`docs/CONFIG_SCHEMA.md`（v2 字段与旧字段映射）；把 D1–D6
  写入本方案。
  - 验收：文档评审通过；`claims_gate` 通过。

#### 阶段 1：CLI 基础设施（先解预算与耦合）

- **S1.1 释放 `_main_parser.py` 预算并分层注册**：把 `pack`（或 `pack`+`package`）注册块移到
  新模块 `apelock/cli_pkg/legacy_parsers.py`；注册函数通过运行时导入
  `apelock.cli_pkg._main_parser` 解析 handler（如 `lambda a: __import__(
  "apelock.cli_pkg._main_parser", fromlist=["x"]).cmd_pack(a)`），保留
  `test_v1159_format_bin` 的 `mp.cmd_pack`/`mp.cmd_package` monkeypatch；`_main_parser.py`
  继续导出 `main`、`cmd_quickstart`、`cmd_deliver` 等测试依赖符号；下调其预算，新模块设 cap。
  - 验收：`test_v1159_format_bin`、`test_v11112`、`test_v1188_cli_py36_compat`、
    `test_support_matrix`、`test_v11170_build_reliability`、`test_v11172_module_hooks_keep_names`、
    `test_v1134_security`、`test_module_size` + smoke；旧帮助输出与 S0.1 快照一致。
- **S1.2 新增 v2 命令注册模块**：新建 `apelock/cli_pkg/parser_v2.py`，注册 8 个核心命令骨架
  （`project`/`protect`/`build`/`license`/`asset`/`runtime`/`deliver`/`doctor`），
  `_main_parser.main` 只加 1–2 行调用 `register_v2(sub)`；旧命令仍在，帮助中标 `(legacy)`；
  新命令支持 `--help --advanced/--all`。
  - 验收：`apelock --help` 显示 8 个核心命令 + 旧命令；旧命令 help 不变；
    `test_cli_surface` 通过。
- **S1.3 CLI 手册自动生成**：新增 `scripts/gen_cli_docs.py`，遍历 argparse 树生成
  `docs/CLI参数完整手册.md`（保留 ApeLock/ApeBox 两段结构）；新增
  `tests/test_cli_docs_sync.py`（重新生成并比对，版本号行归一化）。
  - 验收：生成结果替换手写漂移内容；测试纳入 smoke。

#### 阶段 2：配置 v2

- **S2.1 增强 TOML 子集解析**：新增 `apelock/toml_subset.py`（或扩展 `_mini_toml` 并保留旧
  入口）：支持整数/浮点、引号外行尾注释、嵌套表、字符串数组、布尔；解析失败抛异常并带行号；
  `protect_config`/`packconfig` 切到该实现；`protect_config.load_config` 对坏项目 TOML 不再静默
  忽略（v2 路径 fail-closed，旧路径保持兼容）。
  - 验收：`config_version = 2` → int、`chunk = 16` → int、`target = "windows-x64" # c` → 字符串；
    `test_v11169`、`test_packconfig` 相关用例与新增单测通过。
- **S2.2 新增 `apelock/config_v2.py`**：实现 schema v2 默认值、类型/枚举校验、未知安全字段报错、
  优先级（CLI > profile > 项目 > 全局 > 默认）与 `explain()` 来源追踪；支持 `apelock.toml` v2；
  legacy 适配：`[protect.*]`/`[pack]`、`apelock.yaml`/`.yml`、`apelock.json` 的 hooks/plugins；
  `[hooks]` 默认 `enabled = false`，必须显式开启。
  - 验收：新增 `tests/test_config_v2.py`（优先级、迁移、非法值、hooks 信任边界、explain）；
    `test_v11112`、`test_v11122` 通过。
- **S2.3 实现 `project` 命令**：`init`（生成 v2 模板）、`scan`（复用 `depscan`/`packplan` 分析，
  默认只输出不改文件，`--write` 才写建议）、`config --explain`、`migrate`（yaml/json/legacy toml
  → v2 toml，保留 `.bak`；hooks/plugins 需 `--accept-hooks`）；旧 `init`/`config`/`packplan`/
  `quickstart` 委托到新实现或保持原实现。
  - 验收：E2E `project init/scan/config/migrate`；旧 `init`/`config`/`packplan`/`quickstart`
    相关测试不回归。

#### 阶段 3：ApeLock 新命令编排

- **S3.1 `protect`**：解析 `--level/--target/--engine/--mode/--post`，组装现有
  `lock`/`pack`/`dir` 调用；`--target k230` 转发 `mcu lock`；`harden`/`bcprotect` 作为
  `--post`；旧 `lock`/`pack`/`dir` 不变。
  - 验收：`protect` 对单文件/目录/`k230` 的 E2E；旧 `pack --help`、`lock` 用例不回归。
- **S3.2 `build` 统一入口**：按 D2 分流旧/新路径；新流程调用 `protect`/`package`/`native`/
  `smoke`；子命令级 `--profile`（`dest="config_profile"`）；`--staged` 显式旧行为；构建报告 JSON。
  - 验收：`test_v11122::test_build_command_reads_yaml`、`test_v1181_p5_build_profile` 通过；
    新 E2E `build ./project --profile production`。
- **S3.3 其余核心命令薄封装**：`license`（`keygen`/`issue`/`ops`/`server`/`gate` 路由到现有
  handler）、`asset`（`pack`/`info`/`verify`/`watermark`/`keygen` 路由到 `cmd_assets`/
  `cmd_watermark`）、`runtime`（`build`/`pack`/`check` 路由到 `build-runtime`/`runtime-pack`/
  `rust-rt`）、`doctor`（`env`/`platforms`/`fingerprint`/`kms`/`smoke`/`trace` 路由到现有函数）、
  `deliver`（新流程 + 旧 `deliver` 兼容）。
  - 验收：各子命令至少 1 条 E2E；旧命令回归。
- **S3.4 旧命令别名与弃用提示**：新增 `apelock/cli_pkg/compat.py` 映射表与运行时警告；
  `mcu` 子命令映射到 `--target k230` 维度；`webui`/`center`/`gui`/`ds` 归扩展；
  `tests/test_cli_compat.py` 枚举附录 A 的 42 个旧命令全部可解析并路由到预期实现。
  - 验收：42/42 映射测试；`--profile` 新旧用法均可用。
- **S3.5 默认四步流程 E2E 与文档**：在临时测试项目跑通
  `project init → project scan → build → deliver`；更新 `docs/USAGE.md`、README 摘要；
  手册重新生成。
  - 验收：E2E 通过（无签名密钥时 `deliver` 明确失败或按 dev 模式提示）；文档门禁通过。

#### 阶段 4：ABX v3 + 严格验签 + 信任环

- **S4.1 规范与向量**：定稿 `docs/ABX_SPEC.md`（v3 字节布局、规范化编码、签名范围、错误码、
  版本兼容/降级策略）；新增 `tests/fixtures/abx_v3_vectors.json`。
  - 验收：规范评审；向量被后续 Rust/Python 测试共用。
- **S4.2 Rust 模块拆分（行为不变）**：`apebox-cli/src/main.rs` 拆为 `cli/` 子模块
  （args/help/pack/run/verify/info/license/assets/runtime/guard/doctor）；`container.rs` 拆出
  v1/v2 公共与 v3 新文件（如 `container_v3.rs`）；保持 `cargo clippy --release -- -D warnings`
  与现有 `cargo test --release` 全绿。
  - 验收：clippy/test 通过；`apebox/tools/parity_test.py` 通过（需先 cargo build）。
- **S4.3 实现 ABX v3 读写与签名**：新增 `container_v3.rs`（Header/Manifest/文件/资源引用/
  `policy`/`license` 字段）、`sig_trailer` 增加 `APEXSIG2`（`kid` + 可选证书链）、
  `keyring.rs`（公钥文件/目录、`kid` 派生、active/retired/revoked、KRL 文件）；Python 侧新增
  `apelock/abx.py`（清单导出/校验/签名调用，或调用隐藏 `apebox` 内部命令）；`deliver` 产出
  ABX v3 + 签名，`DELIVERY_MANIFEST.json` 由内嵌清单导出。
  - 验收：Python/Rust 向量互验；v1/v2 仍可读；`deliver` 产出 v3 且 `apebox verify` 通过。
- **S4.4 严格模式**：`verify` 默认严格、`--advisory` 诊断；`run` 接入 `require_signature`/
  策略下限/信任环；`--allow-unsigned` 隐藏仅测试；`info` 显示 `kid`/签名状态；错误码区分
  unsigned / invalid / unknown-kid / downgrade。
  - 验收：新增 `tests/test_abx_v3.py`、`tests/test_keyring.py`：未签名/篡改/未知 `kid`/
    低于下限/移除 policy 均被拒；`--advisory` 行为符合矩阵；`test_v1148_hardening`、
    `test_v1190_apebox_ticket_gate` 相关用例通过。
- **S4.5 调用方兼容**：`apelock/packaging/center_release.py` 继续调用隐藏 `apebox pack`
  （或切到新的内部入口，二者择一并测试）；`apebox/tools/parity_test.py` 同步新命令/别名；
  `test_v1151_build_center_hardening` 回归。
  - 验收：中心 ABX 发布链路测试通过；parity 全绿。

#### 阶段 5：ApeBox CLI v2 与运行安全

- **S5.1 CLI v2 入口**：新增 `run`/`verify`/`info`/`license`/`doctor` 五个核心命令；
  旧命令保留隐藏/兼容：`pack` 内部保留、`fingerprint` 作为 `info --device` 别名、
  `fingerprint-parts` 隐藏、`extract`/`assets`/`runtime`/`guard`/`sign`/`verify-sign`/
  `verify-self` 迁移或隐藏；帮助与文档更新；`parity_test.py` 同步。
  - 验收：`apebox run app.abx` 默认路径可运行；旧命令兼容/隐藏符合映射；`doctor` 正常。
- **S5.2 运行配置**：新增 `config.rs`（按 D3 的 TOML 子集或 JSON）；`--config` 只接受密钥引用
  （`env:`/`file:`/`keyring:`），拒绝私钥字段；`run` 从签名清单自动读取默认值、自动发现
  `<bundle>.lic` 与公钥环；`verify --strict/--advisory`。
  - 验收：无密钥参数运行 E2E；配置含私钥/放宽强制项被拒；`run` 仍 fail-closed。
- **S5.3 运行期 8 项加固**：在现有 `TempExtract`/`rasp_check_once` 上补齐：
  目录 0700/属主/Windows DACL；实例标记/并发隔离；崩溃残留清扫；信号/Job Object/进程组清理；
  运行中到期语义与退出码/审计事件（复用现有周期验权）；日志哈希链；符号链接/reparse/
  路径穿越测试；三平台差异矩阵与 CI。
  - 验收：新增安全测试（并发、强杀残留、运行中到期、日志篡改、链接替换）；本机 Windows
    腿通过，Linux/macOS 由 CI 验证；文档措辞同步“尽力擦除”。

#### 阶段 6：许可证 v4 与 KRL

- **S6.1 规范与向量**：`APELOCK-LIC4\n` 字段（`kid`、`min_abx_version`、可选
  `container_binding`）与域分隔签名消息；KRL 格式（`kid`、原因、生效时间、纪元、根签名）。
- **S6.2 更新 7 处验证实现**：`license.py`、`licgate.py`（Java/C# 模板）、`packer.py` 与
  `native.py` 的内嵌门禁源码、`runtime_src/apelockrt.c`、`apebox-core/src/license.rs`、
  `mcu/apelock_mcu.py`；新增 `--lic-version`（默认 3，显式 4）；差分/向量/负向测试。
  - 验收：7 处对 v4 向量一致；v3 旧证继续可验；篡改/错 `kid` 被拒。
- **S6.3 切换默认与轮换演练**：所有端通过后按支持矩阵切默认 v4；执行信任环重叠→新 `kid`
  签发→旧钥 retired→KRL 吊销演练；文档更新。
  - 验收：轮换演练脚本化通过；`parity_test.py` 全绿。

#### 阶段 7：资源协议与适配器

- **S7.1 逻辑协议与 Python 适配器**：新增 `docs/ASSET_PROTOCOL.md`；新增
  `apelock/asset_protocol.py` 抽象读取接口（`list/read/open/verify/close`）包装现有
  `AssetBundle`；`asset` 命令支持 `--target desktop|python|k230`；旧 `.ape` 全读。
  - 验收：接口/能力位测试；旧 `assets` 测试不回归。
- **S7.2 Rust/MCU 一致性**：`ape_asset.rs` 输出 profile/capabilities；Python↔Rust↔K230
  一致性向量；`mcu/apelock_mcu.py` 保持 `APEASSET1` 兼容子集并补齐接口语义。
  - 验收：一致性向量全绿；K230 现有回归通过。
- **S7.3 可选适配器（独立里程碑）**：C/C++ 轻量 Loader（独立编译测试）、ONNX/RKNN 适配器
  （SDK 缺失 skip、mock 测试；路径型 SDK 写受限临时文件并登记清理）；文档写明明文落盘边界。
  - 验收：有 SDK/编译器的环境跑通；无环境时 skip 且不影响其他测试。

#### 阶段 8：收口与发布（S8 已完成）

- **S8.1 全量门禁**：smoke、快速/慢测、ruff、`cargo clippy`/`cargo test`、
  `test_module_size`、`test_release_consistency`、`test_claims_gate`、`test_cli_docs_sync`；
  三平台 CI（环境允许时）。
- **S8.2 文档与迁移**：更新 `USAGE.md`、`APEBOX_USAGE.md`、`CLI参数完整手册.md`、
  `COMPATIBILITY.md` §7、`CLAIMS.md`、README；发布迁移指南与弃用时间表（主版本再移除别名）。
- **S8.3 灰度与回滚**：新命令默认可用、旧命令兼容；保留环境变量开关回退到旧行为；
  发布演练与回滚验证。

### 9.4 与 P0–P7 阶段及里程碑的对应

| 原阶段 | 对应步骤 | 说明 |
|---|---|---|
| P0 基线与规范 | S0.1–S0.2、S4.1、S6.1、S7.1 规范部分 | 规范先行，按模块分批定稿 |
| P1 配置统一 | S2.1–S2.3 | 先解析器与 v2 加载器，再 `project` 命令 |
| P2 ApeLock CLI v2 | S1.1–S1.3、S3.1–S3.5 | 先解预算/注册分层，再命令编排与别名 |
| P3 交付协议与密钥 | S4.1–S4.5（ABX v3/严格/信任环）、S6.1–S6.3（许可证 v4/KRL） | 拆成两步：先 v3，再 v4 |
| P4 ApeBox CLI v2 | S5.1–S5.2 | 依赖 S4 |
| P5 运行安全增强 | S5.3 | 可在 S5.1 后并行补 |
| P6 资源协议与适配器 | S7.1–S7.3 | S7.1/S7.2 可与 S4–S6 并行；S7.3 独立 |
| P7 收口与发布 | S8.1–S8.3 | 最后执行 |

里程碑（版本号由发布流程决定）：

- **里程碑 A（接口层）**：阶段 0–3（P0–P2）——8 个核心命令可用，旧命令全部兼容，配置统一到
  `apelock.toml` v2，手册自动生成。
- **里程碑 B（协议与运行）**：阶段 4–5 与 6（P3–P5）——交付包默认 ABX v3 严格签名，ApeBox
  收敛到 5 条命令并完成运行期加固；许可证 v4 在验证器全部就绪后切换。
- **里程碑 C（资产生态与收口）**：阶段 7–8（P6–P7）——资源逻辑协议与桌面/Python/MCU 适配器
  落地，可选适配器按环境推进，旧别名按弃用策略在主版本清理。

依赖关系：

```
S0 → S1 → S2 → S3 → S4 → S5 → S6
                    └→ S7.1/S7.2（可与 S4–S6 并行）→ S7.3
S8 依赖全部前置步骤
```

---

## 10. 兼容、迁移与文档策略

- **命令兼容**：旧命令全部映射为新命令的别名，stderr 打印一行弃用提示（含替代命令）；
  仅当主版本发布时才移除，且至少跨越两个次版本。设置环境变量可静默提示，但不改变映射。
- **配置兼容**：`apelock.toml` v2 为主；`apelock.yaml` / `.yml` / `apelock.json` 在兼容期双读并告警；
  `project migrate` 负责转换与备份；`hooks`/`plugins` 迁移必须显式确认。
- **产物兼容**：
  - ABX：读 v1/v2/v3，写默认 v3；v1/v2 在严格策略下可按下限拒绝。
  - 许可证：读 v2/v3/v4；写默认按产品目标选择（MCU 可暂留 v3）。
  - 资源：读 APEASSET1/v2/v3；写端按目标 profile 选择。
- **Python API 稳定**：`apelock.core`、`apelock.assets`、`apelock.license` 等公开模块保持兼容；
  内部辅助函数迁移时保留转发（参照 `packaging/server.py` 拆分后的 facade 做法）。
- **文档单一来源**：
  - `docs/CLI参数完整手册.md` 由解析器自动生成并纳入一致性测试，禁止手改漂移。
  - 版本、支持矩阵继续从 `apelock/support_matrix.py` 与 `pyproject.toml` 取数。
  - 新规范（ABX、密钥、配置、资源协议）各自成文，并与 `docs/COMPATIBILITY.md` §7 边界互相引用。
- **声明管理**：任何“默认严格/默认签名/资源统一”等表述先在 `docs/CLAIMS.md` 补证据与边界，
  再进入 README/手册；`claims_gate` 继续作为门禁。

---

## 11. 验收标准与测试矩阵

### 11.1 可度量目标

| 维度 | 目标 |
|---|---|
| 一级核心命令 | 8 个（`project` / `protect` / `build` / `license` / `asset` / `runtime` / `deliver` / `doctor`）+ 扩展入口 |
| 旧命令覆盖 | 42 个一级命令 100% 有映射与兼容别名测试 |
| 默认流程 | `project init` → `project scan` → `build` → `deliver` 四步完成交付包 |
| 默认流程密钥参数 | 0 个（密钥仅通过配置引用/环境/KMS 提供） |
| ApeBox 默认流程 | `apebox run app.abx` 无需显式密钥参数；`verify` 默认拒绝未签名 |
| 配置入口 | 项目配置仅 `apelock.toml` 一个事实源；旧文件可读并告警 |
| 交付包 | ABX v3 签名清单为唯一权威；无双重清单漂移 |
| 资源协议 | 桌面/Python/MCU 共用同一逻辑清单；旧 `.ape` 全量可读 |

### 11.2 测试矩阵

| 层 | 测试内容 |
|---|---|
| CLI | 命令表面快照；42 个旧命令→新命令映射；帮助分层；弃用提示；`--profile` 新旧行为 |
| 配置 | schema 校验；优先级；`config --explain` 来源；yaml/json/toml 迁移；未知安全字段报错；hooks 信任边界 |
| 协议 | ABX v3 字段/规范向量；v1/v2 兼容读；签名范围（改 policy/license/asset 引用均失败）；严格/诊断模式；降级策略；未知 `kid` |
| 密钥 | 信任环多钥；轮换重叠期；KRL 吊销；许可证 v4 跨实现差分（Python/C/Rust/MCU/门禁模板）；拒绝配置内私钥 |
| 运行期 | 临时目录权限/抢占；并发多实例；强杀残留与清扫；运行中到期；日志篡改检测；符号链接/reparse/路径穿越；三平台差异 |
| 资源 | 逻辑清单一致性；Python/Rust/C/MCU 解锁对拍；分块/压缩/加密清单；ONNX/RKNN 路径型适配器清理；K230 回归 |
| 既有门禁 | `smoke_modules.txt`、快速层/慢测、ruff、`cargo clippy --release -- -D warnings`、`cargo test --release`、`test_module_size`、`test_release_consistency`、`test_claims_gate`、`test_py38_compat` |

---

## 12. 风险与待决策项

| # | 风险/决策 | 建议 |
|---|---|---|
| 1 | 现有 `build` 与提案 `build` 语义冲突 | 新 `build` 统一工作流；按 `--config` 是否 YAML / 是否存在 `apelock.yaml` 分流旧路径；旧行为可用 `build --staged` 显式调用（见 §9.2 D2） |
| 2 | 全局 `--profile FILE` 性能采样与 `build --profile production` 冲突 | 新命令使用子命令级 `--profile`（独立 dest），不改全局性能采样参数；后续再将性能采样改名为 `--perf-profile` 并保留别名（见 §9.2 D1） |
| 3 | ApeBox `pack` 归属 | 产品面移至 ApeLock `deliver`；Rust 侧保留隐藏内部命令/库调用，避免两套打包实现；`center_release.py` 仍调用 `apebox pack`，需保留或同步改造 |
| 4 | ABX v3 编码方式 | 采用确定性、零依赖可解析的编码（长度前缀/固定顺序），规范中锁定规范化字节，避免 JSON 解析器与键序歧义 |
| 5 | 许可证 v4 影响面 | 独立魔数与域分隔签名，保留 v3 验证；同步 7 处验证实现（Python `license.py`/`licgate.py`/`packer.py`/`native.py`、C 运行时、Rust、MCU loader）与差分测试；默认写 v3，全部通过后再切 v4 |
| 6 | 密钥层级复杂度 | 第一阶段先做 `kid` + 扁平信任环 + KRL；根→产品证书链作为第二阶段可选能力 |
| 7 | `hooks`/`plugins` 进 `apelock.toml` 的安全边界 | 默认 `enabled = false`；迁移需显式确认；CI 中显式开启并记录到构建报告 |
| 8 | 严格 `verify` 默认可能影响既有脚本 | 提供 `--advisory` 迁移出口；发布说明列出行为变化；`run` 语义不变（本就 fail-closed） |
| 9 | K230/MCU 能力限制 | 保持 APEASSET1 兼容子集，不强制 v3 加密清单；分块/压缩策略按内存上限单独评估 |
| 10 | 重构期与并行开发冲突 | 每阶段独立提交与回归；大拆分优先在独立 worktree 完成；保持 facade 与别名，避免破坏现有测试 monkeypatch 与外部脚本 |
| 11 | 已知边界被误解为已解决 | 在 `docs/COMPATIBILITY.md` §7 与本方案附录 D 明确：信创 6 目标仍 `untested`、C-VM 停在 3.14、free-threading 仅实验腿、TPM quote 仅 swtpm 覆盖、无第三方安全审计结论、授权中心单进程、fuzz crypto/vm ASAN 仍为 `continue-on-error` |

---

## 附录 A：旧命令 → 新命令映射（42 个一级命令）

| # | 旧命令 | 新归属 | 说明 |
|---|---|---|---|
| 1 | `packplan` | `project scan` / `build --plan` | 扫描分析与打包规划 |
| 2 | `easy-pack` | `build` | 默认零门槛构建 |
| 3 | `vm-coverage` | `protect report --coverage`（或 `build --report coverage`） | VM 归属报告 |
| 4 | `init` | `project init` | 生成 `apelock.toml` |
| 5 | `config` | `project config` | 保留 `--explain` 能力；旧名别名 |
| 6 | `deliver-check` | `deliver check` | 交付目录配套核对 |
| 7 | `trace-html` | `build report --trace-html`（或 `doctor trace`） | 诊断报告 |
| 8 | `watermark` | `asset watermark` | 水印 embed/detect |
| 9 | `ops` | `license ops` | issue/list/revoke/challenge/activate/check/ci-keygen |
| 10 | `license` | `license` | 子命令保留并归组（离线激活/设备/中心/用量） |
| 11 | `mcu` | `protect` / `license` / `asset --target k230` | lock→protect；issue→license issue；assets→asset pack；asset-key→asset keygen；batch→protect --batch |
| 12 | `lock` | `protect` | 推荐组合；`--level` 保留 |
| 13 | `pack` | `protect --mode file` | 单文件保护（`protect FILE` 默认） |
| 14 | `ds` | 扩展 `ds`（实验） | Java 动态解密 spike，不进核心 8 命令 |
| 15 | `dir` | `protect --mode dir` | 目录批量（`protect DIR` 默认） |
| 16 | `genkeys` | `license keygen` | 生成密钥对，支持 `--kid` |
| 17 | `manifest` | `deliver manifest sign|verify` | 构建清单签名/校验 |
| 18 | `sign` | `license issue` | 签发 `.lic` |
| 19 | `sign-exe` | `deliver sign-exe`（或 `build --sign-exe`） | Authenticode 签名 |
| 20 | `licserver` | `license server` | License Server |
| 21 | `runtime-pack` | `runtime pack` | 多平台运行时组装 |
| 22 | `env` | `doctor env` | 构建环境摘要 |
| 23 | `kms` | `doctor kms` | KMS 后端连通性检查 |
| 24 | `build` | `build` | 新语义统一；旧分阶段构建走 `build --staged` 兼容 |
| 25 | `webui` | 扩展 `webui` | 本地 WebUI，保留一级扩展入口 |
| 26 | `center` | 扩展 `center` | 打包分发中心服务 |
| 27 | `fingerprint` | `doctor fingerprint` | ApeLock 侧机器指纹；ApeBox 侧为 `info --device` |
| 28 | `native` | `build --engine native` | Nuitka 原生编译 |
| 29 | `package` | `build --package`（按引擎/模式） | PyInstaller / Nuitka / 启动器 / wheel |
| 30 | `rust-rt` | `runtime check` | Rust 运行时自检/fail-closed 校验 |
| 31 | `gui` | 扩展 `gui` | 旧 Tkinter GUI |
| 32 | `build-runtime` | `runtime build` | 编译 C 运行时 |
| 33 | `doctor` | `doctor` | 环境/兼容性/深度自检 |
| 34 | `list-platforms` | `doctor platforms` | 平台标准名列表 |
| 35 | `smoke` | `build --verify` / `doctor smoke` | 产物冒烟；构建后默认执行 |
| 36 | `deliver` | `deliver` | 一键交付（含 ABX v3 打包与签名） |
| 37 | `quickstart` | `project init --wizard` | 交互式向导 |
| 38 | `licgate` | `license gate` | 生成 Java/C# 门禁源码 |
| 39 | `harden` | `protect --post harden` | Java/C# 编译后加固 |
| 40 | `bcprotect` | `protect --post bcprotect` | 外部字节码保护适配器 |
| 41 | `merge` | `deliver merge` | 多解释器产物收纳 |
| 42 | `assets` | `asset` | pack/info/verify/unpack/keygen/watermark |

## 附录 B：原提案配置字段与本仓库能力对照

| 提案字段 | 对应现有能力 | 说明 |
|---|---|---|
| `[project] name/version/entry` | `--product`、`[pack] entry`、输入文件 | `version` 为应用版本（新增元数据） |
| `[build] target/mode/output` | `--platform`、`package --format`、`-o` | 需定义平台名与 mode 枚举 |
| `[protection] level/engine` | `lock --level`、`--rt`/`--vm`/`--dyn`/`--bcc-functions` | `auto` 解析规则需规范并写入报告 |
| `[protection.modules] include/exclude` | `[protect.dyn/vm/flatten]` 选择器 | 新统一规则，映射到各变换 pass |
| `[protection.features] string_encrypt/control_flow/function_compile/anti_debug` | `--strings`/`--mix-str`、`--flatten`、`--bcc-functions`、`--anti-debug` | 不支持的目标/版本必须显式报错 |
| `[license] enabled/product/binding/expiry` | `--license`/`--product`/`--bind`/`--lic-wrap`/`--expiry` | 绑定模式语义需固定 |
| `[assets] enabled/encrypt` | `assets pack`（含 chunk/compress/exclude/seed） | 目标扩展 profile |
| `[delivery] format/runtime` | `deliver` + `apebox pack` + 签名 | 目标为 ABX v3 + 严格签名 |

## 附录 C：预计涉及的模块

| 方向 | 模块/文件 |
|---|---|
| CLI 路由与兼容 | `apelock/cli_pkg/_main_parser.py`（拆分/减重）、`apelock/cli_pkg/_*_cmd.py`、新增 `apelock/cli_pkg/commands/*` 与 `compat_map.py` |
| 配置 | `apelock/project_config.py`、`protect_config.py`、`packconfig.py`（保留转发）、新增统一 `apelock/config.py` 或 `apelock/config/` |
| 构建/交付 | `apelock/deliver.py`、`apelock/package.py`、`apelock/buildcmd.py`、`apelock/manifest.py`、`apelock/packaging/*` |
| 许可证 | `apelock/license.py`、`apelock/licgate.py`、`apelock/license_center.py`、`apelock/license_offline.py`、`apelock/ops.py` |
| 资源 | `apelock/assets.py`、`apelock/mcu.py`、`mcu/apelock_mcu.py`、`apebox/crates/apebox-core/src/ape_asset.rs` |
| ApeBox | `apebox/crates/apebox-cli/src/main.rs`（拆分）、`apebox-core/src/{container,sig_trailer,license,self_extract,crypto_stream}.rs`、`apebox/tools/parity_test.py` |
| 测试与门禁 | 新增 CLI/配置/ABX v3/密钥/运行期/资源一致性测试；同步 `tests/test_module_size.py` 预算、`tests/smoke_modules.txt`、`docs/COMPATIBILITY.md` §7 |

## 附录 D：非目标与持续边界

- 不把 ApeBox 变成代码保护/变换工具；不把 ApeLock 变成客户机运行时。
- 不引入内核级 RASP/驱动作为核心依赖；现有可选 Windows 内核守卫定位不变。
- 不要求所有平台共用同一物理资源格式；不要求嵌入式设备依赖 ApeBox。
- 不改变既有安全边界：信创 6 个目标仍为 `untested`；C-VM 声明停在 3.14（3.15 走 Py-VM 兜底）；
  free-threading 仅实验腿；TPM quote 仅由 swtpm 覆盖；无第三方安全审计结论；
  授权中心仍为单进程部署；fuzz 的 crypto/vm ASAN 仍为 `continue-on-error`。
- 不把“尽力擦除”表述为不可恢复；不新增无法由测试或证据支撑的对外声明。
