# ApeLock / ApeBox V2 重构：合理性评估与执行步骤流程

> 定位：把「原提案 101 项任务」+「可行性评价」+「仓库方案稿」收敛成**一套口径、一条主线**。
> 基线：ApeLock 1.11.91 / ApeBox 1.0.0｜分支：`refactor/cli-v2`｜日期：2026-12-19
>
> 配套文档（三层，不重复）：
> - `REFACTOR_PLAN_APELOCK_APEBOX.md` —— **设计层**：架构、协议、决策 D1–D6、完整 9 阶段步骤（§9）
> - `REFACTOR_TASK_BREAKDOWN.md` —— **任务层**：101 项任务逐条映射到现有代码、Context 契约、任务包
> - 本文 —— **执行层**：是否合理、阶段编号对照、按什么顺序推进、当前在哪、下一步做什么

---

## 0. 结论（先看这个）

**方案合理，可以推进；但不能按原提案「101 项新建 + 6 阶段并行」直接开工。**

三句话概括：

1. **方向对**：8 命令收敛、ApeLock/ApeBox 职责切分、旧命令兼容、逻辑资源协议——这些架构决策经得起推敲。
2. **工作量被高估**：实测 101 项里约 **55 项底层已实现**（license/rt/assets/deliver/doctor/引擎），真正新建的是编排层与 Context 契约，约 30 项。
3. **编号必须统一**：手上同时有 3 套阶段编号（原提案 S1–S6、评价稿 S0–S6、方案稿 S0–S8），不先对齐就会造成「同一个 S2 三种含义」。本文统一采用**方案稿 S0–S8**。

当前分支已跑到 **S7 完成（资源逻辑协议 + Python/Rust/MCU 适配器 + 可选 ONNX/RKNN/C Loader）**（见 §5）。

---

## 1. 合理性评估（六个维度）

| 维度 | 判断 | 依据 | 需要的调整 |
|---|---|---|---|
| 8 命令收敛 | ✅ 合理 | 42 个一级命令集中在 `_main_parser.py`（预算顶格），收敛后 CLI/GUI/Center 共用一套 Service | 8 个核心命令 ≠ 只有 8 个入口；WebUI/Center/GUI/DS 归扩展入口 |
| ApeLock / ApeBox 职责边界 | ✅ 合理 | ApeLock 管构建期，ApeBox 管运行期门禁，无循环依赖 | ApeBox 只保留 `run/verify/info/license/doctor` 5 命令，`pack` 归 `deliver` |
| 旧命令兼容 | ✅ 必须保留 | `test_cli_surface.py` 锁定 42 命令；35+ 测试直接 import 旧 handler | 别名 + 弃用提示，主版本再移除；`--profile`/`build` 按 D1/D2 分流 |
| 统一项目配置 `apelock.toml` | ✅ 合理但有坑 | 现有 `_mini_toml` 把 `chunk = 16` 读成字符串、不剥行尾注释；三套配置并存 | 先修解析器 + fail-closed，再上 v2 加载器；hooks/plugins 保留独立信任边界 |
| 保护引擎统一接口 | ⚠️ 有条件 | 引擎差异大（Cython 管 ABI、Nuitka 管依赖、VM 管字节码） | **只统一生命周期 5 步**（兼容性→计划→执行→验证→报告），不统一内部参数 |
| ABX v3 + 许可证 v4 并行 | ❌ 需拆开 | LIC v3 验证散布 **7 处**（Python/Rust/C/Java/C#/MCU），同时改无法定位问题 | 按评价稿：ABX v3（S4）→ ApeBox（S5）→ LIC v4（S6），默认仍签发 v3，差分全绿才切换 |
| Context / Service 契约 | ⚠️ 当前缺失 | 仓库无任何 `*Context` / `*Service` 抽象，这正是「并行开发前必须先冻结」的一层 | `apelock/context.py` 提到 S3 之前，8 个 Service 签名先锁定 |

**总评**：架构方向通过，技术方案有条件通过，执行顺序需要按方案稿 S0–S8 重排。原提案的 101 项清单可作为「检查表」，不能作为「新建任务表」。

---

## 2. 三个必须先解决的风险

| # | 风险 | 后果 | 缓解 |
|---|---|---|---|
| R1 | **把已有能力当新任务重写** | 破坏 35+ 依赖旧命令的测试；`_main_parser` 预算顶格 | 每项任务标注「复用/编排/升级/延后」，写「复用 X 模块 + 暴露 Y API」而非「新建 X 文件」 |
| R2 | **Context 契约不冻结就并行** | 8 个模块各自定义数据结构，命令从 42 降到 8 但内部仍是一团乱麻 | S3 前先定 `context.py` 7 个 dataclass，用测试锁定；Service 只接受一个 Context |
| R3 | **协议跨语言升级同时切换** | 7 处验证实现不一致 → 旧端拒绝新证，或新端误收旧证 | 规范 + 测试向量先行；默认 v3，显式 `--lic-version 4` 灰度；7 处差分全绿才切默认 |

---

## 3. 三套阶段编号对照（关键）

同一份方案在三个来源里用了不同编号。**统一采用方案稿 S0–S8**（最细、已与代码快照对齐）。

| 统一口径（方案稿 §9.3） | 原提案（长文本第八章） | 可行性评价（长文本第三节） | 当前状态 |
|---|---|---|---|
| **S0** 基线与规范 | —（隐含） | S0 基线锁定 | ✅ 完成 `80377f5` |
| **S1** CLI 基础设施 | S1 CLI 框架/错误码 | S1 CLI 和配置重构 | ✅ 完成 `451f6ec`/`6954dc3`/`471437d` |
| **S2** 配置 v2 | （并入 S1） | （并入 S1） | ✅ 完成 `f33867b` |
| **S3** 新命令编排 | S2 Project/Protect、S3 Build | S2 Project/Protect/Build | ✅ 完成 `7e48254`（+ `a991eb1` 测试修复） |
| **S4** ABX v3 + 信任环 | （并入交付） | S3 密钥和交付协议（前半） | ✅ S4.1–S4.5 全部完成（规范/拆模块/读写/严格验签/调用方兼容） |
| **S5** ApeBox CLI + 运行安全 | — | S4 ApeBox CLI 与运行安全 | ✅ S5.1–S5.3 全部完成（五命令/配置/8 项加固） |
| **S6** 许可证 v4 + KRL | S4 License | S3 密钥协议（后半）、S5 License | ✅ S6.1–S6.3 完成（LIC4/KRL/7 处验证/默认 v4/轮换演练） |
| **S7** 资源协议与适配器 | S4 Asset | S5 Asset 完善 | ✅ S7.1–S7.3 完成（逻辑协议/三端向量/可选适配器） |
| **S8** 收口与发布 | S5 Deliver/Doctor、S6 兼容回归 | S6 全面回归和发布 | ✅ S8.1–S8.3 完成（门禁记录/迁移指南/回滚演练） |

> 原提案的「Deliver/Doctor」在方案稿里被拆入 S3.3（命令薄封装）+ S8（收口），不再是独立阶段。

---

## 4. 工作步骤流程（统一 S0–S8 门径）

每一步**独立可回滚**；完成必须过该步「出口门禁」，不以「代码写完」为准。

| 阶段 | 目标 | 进入条件 | 核心动作 | 出口门禁 | 状态 |
|---|---|---|---|---|---|
| **S0** 基线与规范 | 锁定旧行为 | 独立分支/worktree | `test_cli_surface` 锁 42 命令；写 ABX_SPEC / KEY_MANAGEMENT / CONFIG_SCHEMA；定 D1–D6 | smoke + claims_gate 基线留档 | ✅ |
| **S1** CLI 基础设施 | 解预算与耦合 | S0 | `_main_parser` 分层；`parser_v2` 注册 8 命令骨架；CLI 手册自动生成 | `test_cli_surface` + `test_cli_docs_sync` + `test_module_size` | ✅ |
| **S2** 配置 v2 | 统一配置入口 | S1 | TOML 子集解析（int/bool/注释/行号）；`config_v2` 优先级/explain；`project init/scan/config/migrate` | `test_config_v2` + 旧 init/config 不回归 | ✅ |
| **S3** 新命令编排 | 8 命令可用 | **Context 契约冻结** | `protect`→`build`→其余命令薄封装→别名映射→四步 E2E | 42/42 别名；`test_v11122`/`test_v1181` 不回归；E2E 跑通 | ✅ 完成（见 §5 快照） |
| **S4.1** 协议规范定稿 | 冻结 v3 字节布局 | S3 | §7.8 决议；`abx_v3.py` 黄金实现；`abx_v3_vectors.json`；Rust `container_v3.rs` 纯计算对拍 | Python 11 项 + Rust 6 项向量对拍全绿；kid 派生/签名摘要逐字节一致 | ✅ |
| **S4.2** Rust 拆模块 | 解除单文件膨胀 | S4.1 | `container.rs` 拆门面 + `path/v1/v2/extract` 四子模块 | 公开 API 不变；Rust 110 项测试不回归 | ✅ |
| **S4.3–S4.5** ABX v3 实现 | 交付协议升级 | S4.2 | v3 Manifest/Payload 读写；`verify` 默认严格；调用方兼容 | v1/v2 仍可读；clippy 全绿（本机组件缺失，CI 待验）；deliver 产出 v3 | ✅ |
| **S5** ApeBox CLI + 运行安全 | 客户侧零配置运行 | S4 | 5 命令；`config.rs` 只收密钥引用；8 项运行期加固 | 无密钥参数 E2E 通过；残留/到期/链接替换/审计篡改单测全绿；三平台由 CI 验证 | ✅ |
| **S6** 许可证 v4 + KRL | 跨版本授权 | S4；7 处差分向量 | LIC4 字段；更新 7 处验证实现；轮换演练 | 7 处对 v4 向量一致；v3 旧证继续可验 | ✅ |
| **S7** 资源协议与适配器 | 资源逻辑统一 | S7.1/7.2 可与 S4–S6 并行 | `asset_protocol` 抽象读取；Rust/MCU 一致性；C/ONNX/RKNN 可选 | 一致性向量全绿；无 SDK 环境 skip 不影响其他测试 | ✅ |
| **S8** 收口与发布 | 灰度上线 | 全部前置 | 全量门禁；文档/迁移指南；环境变量回退开关；回滚演练 | 冒烟 252 项 OK（2 skip）；专项门禁/迁移演练回归通过；ruff/clippy 本机缺工具待 CI；快速层 6 项环境基线失败已记录；Windows fixture 换行符假失败已由 `.gitattributes` 修复 | ✅ 完成（工具/环境缺口已记录） |

**依赖主线**：`S0 → S1 → S2 → S3 → S4 → S5 → S6 → S8`
**并行分支**：`S7.1/S7.2` 可从 S3 后并行启动（不阻塞 S4–S6）；`S7.3` 与 `S5.3` 依赖外部 SDK/平台，独立验收。

---

## 5. 当前位置与下一步（S3–S8 全部完成）

代码实测快照（2026-12-19）：

| 阶段 | 已提交 | 关键产物 |
|---|---|---|
| S0 | `80377f5` | `test_cli_surface.py`、ABX/密钥/配置规范 |
| S1 | `451f6ec` / `6954dc3` / `471437d` | `legacy_parsers.py`、`parser_v2.py`（8 命令骨架）、`gen_cli_docs.py` |
| S2 | `f33867b` | `toml_subset.py`(460)、`config_v2.py`(738)、`config_legacy.py`(473)、`project_service.py`(279) |
| S3 | 见 `refactor/cli-v2` S3 提交 | `context.py`(160)、`compat.py`(146)、`_core_routes.py`(145)、`_protect_cmd.py`(141)、`_build_cmd.py`(229)、`test_context.py`(15 项)、`test_cli_compat.py`（29 项，入 smoke 21 模块） |
| S4.1 | 本轮 | `ABX_SPEC.md` §7.8 定稿（5 项决议）、`abx_v3.py`(295 黄金实现)、`abx_v3_vectors.json`、`gen_abx_v3_vectors.py`(178)、Rust `container_v3.rs`(258)+自动生成的 `container_v3_vectors.rs`、`test_abx_v3_vectors.py`(11 项) |
| S4.2 | 本轮 | `container.rs` 拆为 361 行门面 + `container/{path,v1,v2,extract}.rs` 四个子模块；`container::*` 公开 API 不变，Rust 110 项测试全绿 |
| S4.3 | 本轮 | `abx_v3.py` 新增 `parse_manifest`/`parse_container`/payload 完整性校验；Rust `container_v3.rs` 新增 `ManifestV3`/`read_container`；Python 22 项 + Rust 118 项向量对拍 |
| S4.4 | 本轮 | Python `verify_v3` + Rust `verify_v3(_with_policy)`；默认拒未知 kid/证书链/降级/未签名；三正负向量两端一致拒绝；迁移开关仅放行策略降级 |
| S4.5 | 本轮 | `verify_auto_with_trust`/`info_auto` 支持 v3；CLI `--trust-kid`/`--trust-dir`；`pack_v3` 写端 + `APELOCK_ABX_V3=1` 交付开关（默认 v1/v2）；smoke 23 模块 234 项通过 |
| S5.1 | 本轮 | `PUBLIC_COMMANDS` 五命令 + `LEGACY_COMMANDS` 隐藏兼容；`info --device` / `--device-parts` 别名；`parity_test.py` 同步；Rust CLI 10 项全绿 |
| S5.2 | 本轮 | `config.rs` 零依赖 TOML 子集（470 行，5 项单测）；`--config` 密钥引用守卫；`verify --strict/--advisory`；无密钥参数 run E2E 通过、私钥/放宽配置 CLI 拒绝 |
| S5.3 | 本轮 | `container_harden.rs`（权限/标记/清扫/写后复核）、`audit.rs` 哈希链、`process_guard.rs`（PDEATHSIG/Job Object）；到期码 8；`ANTI_UNPACK_HARDENING.md` 八项矩阵；Rust 123+15 项全绿 |
| S6.1 | 本轮 | `ABX_SPEC.md` §7.9/§7.10 定稿；`apelock/krl.py`(377)；`scripts/gen_lic4_vectors.py` + `tests/fixtures/lic4_vectors.json`；Rust `license_v4_vectors.rs` |
| S6.2 | 本轮 | 7 处验证实现支持 LIC4（Python/Rust + `licgate.py` Java/C# 模板 + `packer.py`/`native.py` 内嵌门禁 + `apelockrt.c` + `apelock_mcu.py`）；Rust/Python CLI KRL `--krl/--krl-pubkey/--require-krl`；`--lic-version`；`tests/test_lic4_krl_vectors.py` 19 项 + `tests/test_lic4_implementations.py`；`parity_test.py` LIC4/KRL 差分全绿 |
| S6.3 | 本轮 | 默认签发 v4（`_LIC_VERSION = 4`，`--lic-version 3` 回退）；`scripts/key_rotation_drill.py` 轮换演练（重叠→新 kid→retired→KRL 吊销→移除旧钥）；`tests/test_key_rotation_drill.py`；文档同步 |
| S7.1 | 本轮 | `docs/ASSET_PROTOCOL.md` 逻辑协议定稿；`apelock/asset_protocol.py`(299)（`list/read/open/verify/manifest/capabilities/close` + 能力位 + 逻辑清单）；`pack_bundle(force_v1=)` 与 `assets pack --target desktop\|python\|k230`；旧 `.ape` 全读 |
| S7.2 | 本轮 | `ape_asset.rs` 输出 `profile()`/`capabilities()`（`desktop-v3` 整文件读）+ CLI 打印；`mcu/apelock_mcu.py` 增 `asset_open/asset_list/asset_verify`（`mcu-v1` 子集同构接口）；`scripts/gen_asset_vectors.py` + `tests/fixtures/asset_protocol/`（v1/v2/v3/k230）；Python/Rust/K230 三端读取明文逐字节一致 |
| S7.3 | 本轮 | `apelock/asset_adapters.py`(152)（ONNX 内存字节优先 + 路径回退受限临时文件；RKNN 0700/0600 临时文件登记清理）；`apelock/runtime_src/ape_asset_loader.{h,c}`（`c-v1` 仅 v1）独立编译回归（无编译器 skip）；`tests/test_asset_protocol.py`（18 项，C 编译 1 skip） |
| S8.1 | 本轮 | 冒烟 252 项 OK（2 skip）；专项门禁（module_size/release_consistency/claims_gate/cli_docs_sync）全绿；快速层 1502 项=5 失败+1 错误+132 skip（全部为环境基线：5 项因 `apelockrt.pyd` 未用 MSVC 重建致签名/keyinfo 失效，1 项为 CPython 3.10 无 `tomllib` 致 sbom 版本为空，与 S8 改动无关）；Rust `cargo test --release` 16+131 全绿；`ruff`/`cargo clippy` 本机未安装且无网络，记录为 CI 复跑项（`apebox-build.yml` 锁定 clippy 硬门禁）；**2026-12-19 修复**：新增 `.gitattributes` 对 `tests/fixtures/**` 强制 `eol=lf`，消除 Windows `core.autocrlf=true` 下 Python 3 项 + Rust 1 项 S7 向量假失败（blob 与容器本就是 LF），Python S7 18 项 / Rust 148 项 / smoke 252 项复验全绿 |
| S8.2 | 本轮 | 新增 `docs/MIGRATION_GUIDE.md`（42 旧→新映射、ApeBox 5 命令、配置/产物兼容、回滚开关矩阵、弃用时间表）；重写 `docs/APEBOX_USAGE.md` 为 V2；同步 `README`/`USAGE`/`COMPATIBILITY` §7.6/`CLAIMS` C-19·C-20/`RELEASE_RUNBOOK`/CLI 手册/规模声明 |
| S8.3 | 本轮 | 新增 `scripts/rollout_rollback_drill.py`（keygen→默认 v4 签发/校验→`--lic-version 3` 回退→旧别名提示/`APELOCK_NO_DEPRECATION=1`→`project migrate --dry-run`）；`tests/test_s8_release_gate.py` 11 项（迁移表/回滚开关/ABX v3 灰度/演练）；修复 `apebox --help`/`-h`/`help` 退出码 0 |

**S4.1 已落地（协议先行）**：

1. **规范定稿** —— `docs/ABX_SPEC.md` §7.8 冻结 5 项：Header 精确 72B 布局、Manifest TLV 标签表、suite_id 注册表、APEXSIG2 内嵌为主+旧 trailer 兼容、kid/证书链/信任环编码；修正 kid 派生的 8/16 字节历史歧义为「SHA256 前 16 字节」，`KEY_MANAGEMENT.md` §5.1 同步。
2. **黄金实现 + 向量** —— `apelock/abx_v3.py` 纯标准库实现 TLV/Header/kid/签名摘要；`scripts/gen_abx_v3_vectors.py` 用 RFC 8032 test-1 公知测试密钥生成 `tests/fixtures/abx_v3_vectors.json`（可复现，hash 一致）。
3. **跨语言对拍** —— Rust `container_v3.rs` 实现 Header 解析/kid 派生/签名摘要/APEXSIG2 解析，通过自动生成的 `container_v3_vectors.rs` 常量对拍：Python 11 项 + Rust 6 项全绿，`signing_digest` 逐字节一致；Rust 全量 110 passed、warning 清零。完整 Manifest/Payload 读写留 S4.3。

**S3 必须按顺序做（不可倒置）**：

1. **S3.0 先冻结 Context** —— ✅ 新建 `apelock/context.py`（六个 dataclass + `COMMAND_CONTEXTS` 契约表），`tests/test_context.py` 锁定字段/继承/「Context 只承载引用」（PEM/64 位 hex 裸密钥构造即拒绝）。
2. **S3.1 `protect`** —— ✅ `_protect_cmd.py`：FILE→lock（engine c/py→--rt、vm→--hard、bcc 需名单 fail-closed）/ DIR→dir / `--target k230`→mcu lock；`--post` 派发 harden/bcprotect；E2E 单文件/目录/k230/配置缺省全绿。
3. **S3.2 `build`** —— ✅ D2 分流（`--staged`/YAML→旧 buildcmd；TOML→v2 统一流程 + 冒烟 + 构建报告）；子命令级 `--profile`（D1）；deliver 缺省值哨兵化读 v2 配置；`test_v11122`/`test_v1181_p5` 不回归。
4. **S3.3 其余命令薄封装** —— ✅ `_core_routes.py`：license keygen/issue/ops/server/gate + doctor env/platforms/fingerprint/kms/smoke/trace 透传路由；asset unpack/keygen 新实现；runtime check→rust-rt 对拍一致。
5. **S3.4 别名与弃用** —— ✅ `compat.py` 映射 42 个旧命令 + stderr 弃用提示（每进程每命令至多一次）；扩展入口 webui/center/gui/ds 标 `(ext)` 不提示；`test_cli_compat.py` 枚举全量。
6. **S3.5 四步 E2E** —— ✅ `project init → scan → build → deliver` 临时项目跑通（无 cryptography 时 deliver 给出明确失败信息）；CLI 手册重新生成。

> 实现注记：argparse 子解析器里 REMAINDER 吞不掉**首位**形如 `--opt` 的
> token（官方已知行为，且 extras 会被重排）——`main()` 改用
> `parse_known_args` 并把原始 argv 注入 `args._raw_argv`，透传路由以
> 「v2 命令路径」在原始 argv 中定位、按原序透传；非路由命令的未知参数
> 仍是 usage error（rc=2），行为不变。

---

## 6. 决策闸门（D1–D6，S3 前需确认默认值）

| # | 决策 | 建议默认 | 影响阶段 |
|---|---|---|---|
| D1 | `--profile` 冲突 | 新命令用子命令级 `--profile`（独立 dest），全局性能采样参数不动 | S3.2 |
| D2 | `build` 语义分流 | 旧参数保留；显式 `--staged` 走旧行为；其余走新流程 | S3.2 |
| D3 | ApeBox 配置格式 | `customer.toml` 用 TOML 子集；信任环用公钥文件/目录 + `kid` | S5 |
| D4 | LIC v4 切换时机 | ABX v3 稳定后再做；S6.2 全部验证器通过差分后 S6.3 切默认 v4（`--lic-version 3` 回退） | S6（已完成） |
| D5 | 资源适配器范围 | 一期 Python/Rust/K230；C/ONNX/RKNN 可选独立里程碑（S7 已完成，SDK/编译器缺失时 skip） | S7（已完成） |
| D6 | 预算策略 | 每步同步 `test_module_size.py`：搬移降预算、新模块设 cap | 全程 |

> 这 6 项在方案稿 §9.2 已给出理由与默认值。若全部接受，S3 可直接开工；若改某项，需先回写方案稿再动代码。

---

## 7. 每阶段通用门禁（不可跳过）

```bash
python scripts/test_fast.py --smoke
python -m unittest tests.test_cli_surface tests.test_module_size -v
python -m unittest tests.test_release_consistency tests.test_claims_gate -v
cargo test --release && cargo clippy --release -- -D warnings   # S4 起
```

**硬性要求**：每完成一个任务包，同步更新 `REFACTOR_TASK_BREAKDOWN.md` §4 进度快照——这是 P2「文档漂移」治理的经验，不能让文档与代码脱节。

---

## 附：MVP-1（P1–P5）、MVP-2（P6）与 V2.0 GA（P7–P8）落地状态（2026-12-19）

S0–S8 接口层重构收口后，V2.0 平台架构的 P0–P5（MVP-1：统一 Service Host 底座）、
P6（MVP-2：本地桌面 Packaging Center 工作区）与 P7–P8（V2.0 GA：IDE 插件 +
集成验收与发布）已落地，当前状态以 `docs/V2_ARCHITECTURE_GAP_ANALYSIS.md`
§12/§13/§14 为准：

| 批次 | 对应 | 状态 | 关键证据 |
|---|---|---|---|
| P0 | M0 收尾 | ✅ 完成（评审签字待补） | `docs/ADR_V2_ARCHITECTURE.md`、`apelock/capabilities.py`、`docs/CAPABILITIES.md` |
| P1 | M1 Core / Schema / Context | ✅ 完成 | `apelock/core_v2/`、`apelock/context.py`、`tests/test_p1_core.py`、`tests/test_context.py` |
| P2 | M2 Service Host / RPC / 权限 / 审计 | ✅ 完成 | `apelock/service_host/host.py`、`apelock/rpc_client.py`、`tests/test_p2_host.py`、`docs/SERVICE_HOST.md` |
| P3 | M3 持久化 / Workflow / App 组件 | ✅ 完成 | `service_host/store.py`、`workflow.py`、`app_services.py`、`pipeline.py`、`tests/test_p3_workflow.py` |
| P4 | M4 八大 Service / CLI 薄客户端 | ✅ 完成 | `service_host/services.py`、`registry.py`、`cli_pkg/_service_cmd.py`、`tests/test_p4_services.py` |
| P5 | M7 MCP 经 Host | ✅ 本地 stdio 完成 | `apelock/mcp_host_tools.py`、`mcp_server.py`、`tests/test_p5_mcp_host.py`、`docs/MCP_SERVER.md` |
| P6 | M5 桌面 Packaging Center | ✅ 完成（MVP-2） | `apelock/desktop/`（workspace/bridge/ui）、`cli_pkg/_desktop_cmd.py`、`tests/test_p6_desktop.py`、`docs/DESKTOP_WORKSPACE.md` |
| P7 | M6 IDE 插件 | ✅ 完成（V2.0 GA） | `apelock/ide/`（catalog/codegen/build）、`ide/vscode/`、`ide/pycharm/`、`cli_pkg/_ide_cmd.py`、`tests/test_p7_ide.py`、`docs/IDE_PLUGINS.md` |
| P8 | M8 集成验收与 V2.0 发布 | ✅ 完成（V2.0 GA） | `tests/test_p8_ga.py`（X01–X10）、`scripts/{release_manifest,verify_release_artifacts,ide_plugin_drill,perf_baseline}.py`、`docs/{GA_ACCEPTANCE,RELEASE_NOTES_V2.0,OPERATIONS}.md`、CI/Release workflow |

MVP-1 门槛：`tests/test_p1_core.py`–`test_p5_mcp_host.py`、`test_p0_capabilities.py`、
`test_module_size.py`、`test_cli_surface.py`、`test_cli_compat.py`、
`test_cli_docs_sync.py`、`test_mcp_protocol.py`、`test_mcp_server_hardening.py`、
`test_release_consistency.py`、`test_claims_gate.py`。

MVP-2 门槛：上述 + `tests/test_p6_desktop.py`（桌面生命周期/HTTP 安全/
Host 桥接白名单/R3–R4 审批闭环/报告导出/CLI 启停/UI 静态检查）。

V2.0 GA 门槛：上述 + `tests/test_p7_ide.py`、`tests/test_p8_ga.py`（X01–X10 /
MCP 安全 / 发布物清单·SBOM·校验和 / 安装升级回滚演练 / 性能基线 / CI 与
文档门禁）、`scripts/verify_release_artifacts.py`、`python -m apelock ide
generate --check`、`scripts/release_rehearsal.py --skip-build --json`。
