# ApeLock / ApeBox V2 重构任务分解与现状映射

> 状态：执行清单（配套 `docs/REFACTOR_PLAN_APELOCK_APEBOX.md` 的 12 章方案稿）
> 基线：ApeLock 1.11.91 / ApeBox 1.0.0｜分支：`refactor/cli-v2`
> 日期：2026-12-19
>
> 本文只回答一件事：**原提案 101 项任务里，哪些已有底层实现可直接复用，
> 哪些是真正要新建的编排层，哪些必须延后，以及按什么顺序分给谁。**
> 方案的方向、协议规范、决策 D1–D6 见 `REFACTOR_PLAN_APELOCK_APEBOX.md`，本文不重复。

---

## 0. 核心判断（先看这个）

原提案把 101 项任务按"目标模块"拆分，看起来像 101 件新建工作；实测仓库后**并非如此**：

| 类别 | 数量（约） | 含义 | 处理方式 |
|---|---|---|---|
| **已有底层实现** | ~55 项 | 算法/容器/签发/扫描/诊断/构建早已存在并有回归 | **只做薄封装 + Python API 暴露，禁止重写** |
| **需新建编排层** | ~30 项 | Service API、Context、配置 v2、命令路由、统一报告 | 本轮真正工作量，S1–S3 完成 |
| **协议升级** | ~10 项 | ABX v3、许可证 v4、kid/信任环/KRL、资源统一协议 | 独立阶段 S4–S5，必须先有跨语言向量 |
| **依赖外部条件** | ~6 项 | ONNX/RKNN SDK、K230 真机、C/C++ Loader、第三方审计 | 单独里程碑，本机无法验收的明确 SKIP |

一句话：**这不是"重写 ApeLock"，而是"给已存在的 100+ 能力装一套统一的门面和契约"。**
把已有能力当成新任务重写，是本方案最大的工程风险（方案稿 §9.4 已警告）。

### 0.1 现状验证（本文所有"已有"判断的依据）

| 域 | 现有模块 | 规模 | 已具备的能力 |
|---|---|---|---|
| 项目分析 | `project.py` / `project_config.py` / `depscan.py` / `packplan*` | 226/119/267 行 | 项目对象、配置加载/校验、依赖扫描、打包规划 |
| 保护引擎 | `packer.py` / `cython_tool.py` / `nuitka_tool.py` / `flatten.py` / `mixstr.py` / `dynenc.py` / `vmenc.py` / `aiwm.py` / `harden.py` | 单模块 4–20 个公开函数 | 加壳、Cython/Nuitka、平坦化、字符串/动态加密、VM、水印、编译后加固 |
| 授权 | `license.py`(898) / `license_offline.py` / `license_center.py` / `licauth.py` / `licclient.py` / `licgate.py`(854) / `licserver.py`(740) / `keyticket.py` / `kms.py` / `fingerprint.py` / `hwroot.py` | 11+ 模块 | Ed25519 签发验签、离线激活、授权中心、门禁、在线票据、KMS、硬件根 |
| 资源 | `assets.py`(878) / `asset_delta.py` / `asset_shim.py` | | v1/v2/v3 容器、分块/压缩/加密、增量、挂载 |
| 运行时 | `rt.py`(1063) / `rtpack.py` / `rtsig.py` / `rust_rt.py` | | C 运行时编译/签名/探测、Rust Runtime 校验、runtime-pack |
| 交付 | `deliver.py`(529) / `manifest.py`(371) / `smoke.py`(347) | | 交付清单签名校验、敏感文件检查、冒烟 |
| 诊断 | `doctor.py`(584) / `support_matrix.py` / `error_codes.py` | | 环境采集、修复建议、四层支持矩阵、错误码 |
| ApeBox | `apebox-core` / `apebox-cli`（Rust） | | ABX v1/v2、APEXSIG1、验签/受控运行/资源解锁/RASP-lite |
| CLI | `apelock/cli_pkg/` 17 个模块 + `_main_parser.py` | 42 个一级命令 | 全部旧命令可解析，`test_cli_surface.py` 锁定基线 |

**结论**：提案里的 `project_detector.py` / `license_issuer.py` / `asset_encryptor.py` /
`c_runtime.py` 等文件名，在当前仓库里几乎都能找到对应实现（名字不同、职责相同）。
任务分配时应写"复用 X 模块 + 暴露 Y API"，而不是"新建 X 文件"。

---

## 1. 101 项任务 → 现状映射总表

图例：**复用**=已有实现，只做 API/命令封装；**编排**=本轮新建 glue；
**升级**=协议/跨语言改动，独立阶段；**延后**=依赖外部 SDK/硬件/审计。

### 1.1 基础框架（6 项）

| 任务 | 现状 | 判定 | 落地方式 |
|---|---|---|---|
| CLI 命令注册框架 | `_main_parser.py` 已有 42 命令；S1.1 已拆 `legacy_parsers.py`，S1.2 `parser_v2.py` 骨架 | **编排** | `parser_v2.py` 补真实 handler；`build_parser()` 已是生成器 |
| 统一配置加载与校验 | `protect_config.py` / `packconfig.py` / `project_config.py` 三套并存 | **编排** | 新建 `config_v2.py` 统一；旧加载器保留兼容包装 |
| 统一任务执行中心 | 无 Context/Service 抽象 | **编排** | 新建 `apelock/context.py`（见 §2），这是最优先的接口契约 |
| 统一日志和报告 | `build_profile.py` / `tracehtml.py` / `deliver.py` 分散 | **复用+编排** | 抽 `report_manager.py`，复用 `doctor.dumps()` / `manifest.summary_files()` |
| 统一异常与错误码 | `error_codes.py` 已存在（86 行） | **复用** | 扩展错误码表，不新建 |
| 旧命令兼容层 | S0 `test_cli_surface.py` 锁定 42 命令；S1.1 已分层 | **编排** | 新建 `compat.py` 映射表 + 弃用提示 |

### 1.2 Project（8 项）

| 任务 | 现状 | 判定 | 落地方式 |
|---|---|---|---|
| 项目初始化 | `init` / `quickstart` 命令、`project.py` | **复用** | `project init` 委托旧 `cmd_init` |
| 项目类型识别 | `project.py::Project` | **复用** | 暴露 `detect()` |
| 入口自动识别 | `packplan` / `depscan` 已有入口推断 | **复用** | 整理为 `entry_detector` API |
| 项目文件扫描 | `depscan.py::DependencyScanner`(267 行) | **复用** | `project scan` 委托 |
| 依赖分析 | `depscan.py` | **复用** | 同上 |
| 模块关系图 | `symtab.py` / `modulehooks.py` | **复用** | 输出 graph 数据即可 |
| 项目风险分析 | `packdiag.py` / `hooks.py` 已有风险提示 | **复用+编排** | 汇总风险项为报告 |
| 项目报告 | `tracehtml.py` / `doctor.dumps()` | **复用** | JSON/HTML 复用现有渲染 |

### 1.3 Protect（14 项）

| 任务 | 现状 | 判定 | 落地方式 |
|---|---|---|---|
| 保护等级模型 | `protect_config.py` / `packconfig.py` 已有 L1–L5 配置 | **复用** | 定义 profile→现有 options 映射 |
| 模块级保护策略 | `protect_config.py` 函数清单 | **复用** | 包装为 `module_policy` |
| 引擎注册机制 | 无统一 registry | **编排** | 新建 `engine_registry.py`（统一生命周期，不统一内部参数） |
| Cython 适配 | `cython_tool.py`(15 函数) | **复用** | Adapter 包装 |
| Nuitka 适配 | `nuitka_tool.py`(16 函数) / `native.py` | **复用** | Adapter 包装 |
| 混淆引擎适配 | `packer.py` / `flatten.py` / `mixstr.py` / `rename.py` | **复用** | Adapter 包装 |
| 字符串保护 | `mixstr.py` / `attrcrypt.py` | **复用** | Adapter 包装 |
| 控制流保护 | `flatten.py` | **复用** | Adapter 包装 |
| 动态加密保护 | `dynenc.py` / `dynlink` 相关 | **复用** | Adapter 包装 |
| VM 保护接口 | `vmenc.py` / `vmrun.py` / C-VM | **复用** | 含 Py-VM 回退，Adapter 暴露 |
| 函数级保护 | `protect_config.py` 已支持函数清单 | **复用** | 包装 |
| 兼容性检查 | `support_matrix.py` / `doctor.py` | **复用** | 直接调用 |
| 保护计划生成 | `packplan*` 系列 | **复用** | `--plan` 委托 |
| 保护覆盖率报告 | `vm-coverage` 命令 / `build_profile.py` | **复用+编排** | 汇总 |

### 1.4 Build（12 项）

| 任务 | 现状 | 判定 | 落地方式 |
|---|---|---|---|
| 构建任务模型/计划/调度 | `buildcmd.py` / `buildscript.py` / `packplan` | **复用+编排** | 抽象 Task/Stage 状态机 |
| Cython/Nuitka/PyInstaller 构建 | `cython_tool.py` / `nuitka_tool.py` / `package.py` | **复用** | 三 Adapter |
| 依赖收集 | `depscan.py` / `packdeps.py`(packaging) | **复用** | 直接调用 |
| 运行时组装 | `rtpack.py` / `rt.py` | **复用** | 直接调用 |
| 构建缓存 | 无统一缓存 | **编排** | 新建，可用现有 hash 逻辑 |
| 构建日志 | `build_logger` 无独立模块，`build_profile.py` 有采样 | **编排** | 统一 logger |
| 冒烟测试 | `smoke.py`(347 行) | **复用** | `build` 末尾调用 |
| 构建报告 | `manifest.py` / `tracehtml.py` | **复用** | JSON 报告 |

### 1.5 License（13 项）

| 任务 | 现状 | 判定 | 落地方式 |
|---|---|---|---|
| 密钥管理/角色 | `license.py::generate_keypair` / `kms.py` / `hwroot_keys.py` | **复用** | `kid`/角色分离属 S4 升级 |
| 许可证 Schema | v3 已有（`APELOCK-LIC3`） | **复用 + 升级 v4** | v4 延后 S5 |
| 签发/验签 | `license.py::sign_license/verify_license_text` | **复用** | 薄封装 |
| 机器指纹 | `fingerprint.py` / `hwroot.py` | **复用** | 直接调用 |
| 设备授权 | `licclient.py` / `license_policy.py` | **复用** | 包装 |
| 离线激活 | `license_offline.py`（11 函数：request/response/install） | **复用** | 完整命令路由 |
| 在线授权 | `licserver.py` / `licclient.py` / `keyticket.py` | **复用** | 完整 |
| 吊销 | `ops revoke` / `keyticket` 在线门禁 | **复用** | KRL 属 S4 |
| 授权事件 | `license_center.py` / `build_events.py` | **复用** | 包装 |
| 授权服务适配 | `licbackend` 无统一接口 | **编排** | `license_backend.py` 统一本地/HTTP |
| 许可证迁移 | 无 | **编排** | 定义 v2/v3→v4 迁移路径 |

### 1.6 Asset（10 项）

全部 **复用**：`assets.py` 已覆盖扫描/打包/加密/完整性/绑定/加载/诊断，
`asset_delta.py` 覆盖增量更新；仅模型适配器（ONNX/RKNN/KModel）按目标 **延后**，
KModel 示例已在 `examples/` 存在。

### 1.7 Runtime（9 项）

| 任务 | 现状 | 判定 | 落地方式 |
|---|---|---|---|
| Runtime 数据模型/注册表 | `support_matrix.py` / `rt.py::probe_runtime` | **复用+编排** | 统一 registry |
| C Runtime 管理 | `rt.py::build_runtime` | **复用** | 包装 |
| Rust Runtime 管理 | `rust_rt.py` / `rtsig.py` | **复用** | 包装 |
| Python Guard 管理 | `rt.py::_rt_guard_src` | **复用** | 包装 |
| ABI 管理 | `support_matrix.py` / `rt.py::abi_tag` | **复用** | 包装 |
| Runtime 安装/验证 | `rt.py::load_salt_auto` / `rust_rt::verify_binary` | **复用** | 包装 |
| Runtime 兼容性 | `doctor.py` / `support_matrix.py` | **复用** | 包装 |

### 1.8 Deliver（10 项）

| 任务 | 现状 | 判定 | 落地方式 |
|---|---|---|---|
| 交付数据模型/清单/签名/审计/验证/测试 | `deliver.py` / `manifest.py` / `smoke.py` 已覆盖 | **复用** | 命令路由 |
| ABX 适配 | `center_release.py` 调用 `apebox pack` | **复用+编排** | `abx_adapter.py` 统一入口 |
| 平台合并 | `merge` 命令 | **复用** | 包装 |
| 交付报告 | `deliver` 报告 + `tracehtml.py` | **复用** | 汇总 |
| 交付版本管理 | 无独立模块 | **编排** | 新建，复用 `manifest.guess_build_version` |

### 1.9 Doctor（9 项）

全部 **复用**：`doctor.py` 已有环境采集、工具检测、兼容性、ABI、Runtime 诊断、
修复建议、报告；`smoke.py` 提供冒烟；`project_diagnosis` 由 `depscan` + `doctor` 组合。

### 1.10 协议升级（10 项，独立阶段）

| 任务 | 现状 | 阶段 |
|---|---|---|
| ABX v3 / APEXSIG2 | S4/S8 已实现：`apelock/abx_v3.py` 容器与 APEXSIG2 签名/验签，灰度开关 `APELOCK_ABX_V3=1`（默认关闭），差分与回滚见 `docs/MIGRATION_GUIDE.md` | S4/S8（已完成） |
| `kid` / 信任环 / KRL | `docs/KEY_MANAGEMENT.md` 规范已定稿，实现随 S4/S6 落地 | S4/S6 |
| 许可证 v4 + 7 处验证实现差分 | S6 已实现并默认签发 v4 | S6 |
| 资源统一逻辑协议 + 适配器 | S7 已实现：APE-ASSET Protocol v1 + Python/Rust/K230 适配器；C/ONNX/RKNN 可选适配器 | S7 |
| ApeBox CLI 收敛 5 命令 / 运行配置 / 运行安全增强 | Rust 手写解析，已有 RASP-lite | S4 |

### 1.11 延后项（外部依赖）

ONNX/RKNN 真实 SDK、K230 真机回归、MSVC/JDK 门禁、第三方安全审计——
本机无法完成真机/SDK 验收的部分 **明确标注 SKIP 条件**（S7.3 适配器代码已
落地，SDK/编译器缺失时测试 skip）；第三方审计不计入 V2.0 首发强制场景。

---

## 2. 最先要冻结的接口：Context 数据结构

这是原提案最后强调、当前仓库**完全缺失**的一层。接口不冻结，8 个模块各自定义
数据结构，命令数从 42 降到 8 也只是表面统一。建议新建 `apelock/context.py`：

```python
@dataclass
class ProjectContext:
    root: Path
    name: str
    entry: Path
    config: dict          # config_v2 校验后的对象
    modules: list         # depscan 结果
    risks: list

@dataclass
class ProtectionContext(ProjectContext):
    level: str            # L1..L5
    profile: str
    plan: dict            # packplan 输出
    policies: dict        # 模块/函数级策略

@dataclass
class BuildContext(ProtectionContext):
    target: str           # windows-x64 / linux-x64 / k230
    output_dir: Path
    stage: str
    artifacts: list
    logger: object

@dataclass
class LicenseContext:
    product: str
    customer: str
    keys: dict            # 只有引用（file:/env:/kms:），禁止私钥字面量
    license_files: list

@dataclass
class AssetContext:
    bundles: list
    crypto: dict          # 派生参数描述，不含明文密钥

@dataclass
class DeliveryContext(BuildContext):
    abx: dict
    manifest: dict
    signatures: list
```

**约束**：
1. 每个 Service 只接受一个 Context，不传十几个散参；
2. 每个 Service 提供 `独立调用`（直接构造 Context）和 `工作流调用`（由上层填充 Context）两种入口；
3. Context 只承载**引用**，私钥/明文密钥永不进入（与方案稿 §2.3 一致）。

---

## 3. 任务包与依赖顺序（可直接分配）

| 任务组 | 任务 | 依赖 | 可并行 | 完成标志 |
|---|---|---|---|---|
| **A. CLI/配置基座** | AL-CORE-01～05、CFG-01～07、MIG-01～06 | 无 | 否（其他组依赖其接口） | 新命令可注册、配置统一加载、42 旧命令不回归 |
| **B. Context 契约** | §2 全部 dataclass + Service 接口定义 | A（配置模型） | 与 A 后半段并行 | 8 个 Service 签名冻结，测试锁定 |
| **C. Project/Protect** | AL-01-01～09、AL-02-01～14 | A+B | 是 | 项目可扫描并生成保护计划 |
| **D. Build/Runtime** | AL-03-01～12、AL-06-01～09 | B+C | 与 E 并行 | 一个真实 PySide6 项目端到端构建 |
| **E. License/Asset** | AL-04-01～13、AL-05-01～10 | B | 与 D 并行 | 授权+资源保护 E2E |
| **F. Deliver/Doctor** | AL-07-01～10、AL-08-01～09 | C+D+E | 部分 | 交付包生成并通过审计 |
| **G. 协议升级** | ABX v3 / LIC v4 / 信任环 / 资源协议 | F + 跨语言向量 | 否（需统一冻结） | 差分测试全绿 |
| **H. 延后项** | ONNX/RKNN/C Loader/K230/审计 | G + 外部条件 | — | 各自里程碑 |

**单人/小团队按 A → B → C → D/E → F → G 顺序，不要同时启动 G。**

---

## 4. 当前分支进度（2026-12-19 快照）

| 阶段 | 方案稿计划 | 代码实际 | 状态 |
|---|---|---|---|
| S0.1 基线 | 新增 `test_cli_surface.py` | 已提交 `80377f5`，42 命令基线锁定 | ✅ 完成 |
| S0.2 规范文档 | ABX_SPEC / KEY_MANAGEMENT / CONFIG_SCHEMA | 已提交 `80377f5` | ✅ 完成 |
| S1.1 分层注册 | 搬 pack/package 到 legacy_parsers | 已提交 `451f6ec`；`_main_parser` 1004→940 行 | ✅ 完成 |
| S1.2 v2 命令骨架 | `parser_v2.py` 注册 8 命令 | 已提交 `6954dc3`；8 命令可 `--help`，handler 仍返回 1（提示旧命令） | ✅ 完成（骨架） |
| S1.3 CLI 手册自动生成 | `gen_cli_docs.py` + `test_cli_docs_sync.py` | 已提交 `471437d`；手册重新生成（109 条命令 / 917 参数，修正手写漂移），同步测试入 smoke（19 模块） | ✅ 完成 |
| S2.1 TOML 子集解析 | `toml_subset.py`；protect_config/packconfig 切换；坏项目 TOML fail-closed | 已落地；460 行解析/序列化，错误带行号；`test_config_v2` 覆盖 | ✅ 完成 |
| S2.2 配置 v2 加载器 | `config_v2.py` + `config_legacy.py`：schema 校验/优先级/explain/legacy 适配/hooks 信任边界 | 已落地；739+473 行；`[profiles.<name>]` 配置档；CLI > profile > 项目 > 全局 > 默认 | ✅ 完成 |
| S2.3 project 命令 | `project init/scan/config/migrate`；`project_service.py` Python API | 已落地；scan 默认只读/--write 写建议；migrate 保留 .bak 且 hooks/plugins 需 --accept-hooks；`test_config_v2.py` 入 smoke（20 模块） | ✅ 完成 |
| S3.0 Context 契约 | `apelock/context.py`（§2 六个 dataclass + 契约表） | `tests/test_context.py` 15 项锁定字段/继承/引用-only（PEM/裸 hex 拒绝） | ✅ 完成 |
| S3.1 protect | `_protect_cmd.py`：FILE→lock / DIR→dir / `--target k230`→mcu lock | `--level/--engine`（vm→--hard、bcc 需函数名单 fail-closed）+ `--post harden\|bcprotect`（`--post-arg` 透传）+ config/profile 缺省值；E2E 单文件/目录/k230/配置缺省 | ✅ 完成 |
| S3.2 build/deliver | `_build_cmd.py`：D2 分流 + deliver None 哨兵填充 | `--staged`/YAML→旧 buildcmd；TOML→v2 流程（lock + `build.verify` 冒烟 + `apelock_build_report.json`）；`--profile`（D1）选 `[profiles.*]`；deliver 缺省读 `[license]`/`[protection]`（L5→L4 提示）；`test_v11122`/`test_v1181_p5` 不回归 | ✅ 完成 |
| S3.3 薄封装 | `_core_routes.py`：license keygen/issue/ops/server/gate、doctor env/platforms/fingerprint/kms/smoke/trace（REMAINDER 透传，原始 argv 保序）；asset unpack/keygen 新实现；runtime check→rust-rt | bare doctor/原有 license 子命令不回归；透传 token 以 `_raw_argv` 定位（绕过 argparse extras 重排） | ✅ 完成 |
| S3.4 别名与弃用 | `compat.py`：`LEGACY_MAP` 42 项（附录 A）+ `warn_if_legacy`（stderr，`APELOCK_NO_DEPRECATION=1` 关闭，每进程每命令至多一次）+ `dispatch_legacy`/`route_legacy` | `tests/test_cli_compat.py`：42 映射完备性 + 扩展 `(ext)` 标记 + 路由对拍（rust-rt/rc 一致） | ✅ 完成 |
| S3.5 四步 E2E | `project init → project scan → build → deliver` 临时项目跑通 | 无 cryptography 环境给出明确失败信息；`--dry-run` 列步骤（HAS_CRYPTO）；手册/README/USAGE/计数同步；smoke 21 模块 | ✅ 完成 |
| S4.1 协议规范定稿 | `ABX_SPEC.md` §7.8 五决议 + `abx_v3.py` 黄金实现 + `abx_v3_vectors.json` + Rust `container_v3.rs` 对拍 | Python 11 项 + Rust 6 项向量对拍全绿；签名摘要逐字节一致；向量可复现 | ✅ 完成 |
| S4.2 Rust 拆模块 | `container.rs` 1362→361 行门面（公共类型 + 魔数分派 + `verify_auto`/`info_auto`）；`container/` 下拆 `path`(117)/`v1`(286)/`v2`(491)/`extract`(143)；公开 API 与 110 项 Rust 测试零回归 | 本轮 | ✅ 完成 |
| S4.3 v3 Manifest/Payload 读写 | Python `parse_manifest`/`parse_container`/payload 边界校验 + Rust `ManifestV3`/`read_container`；跨语言向量对拍，Python 22 项 / Rust 118 项全绿 | 本轮 | ✅ 完成 |
| S4.4 严格验签 | Python `verify_v3` + Rust `verify_v3(_with_policy)`：kid 与 Header/公钥一致、信任环、证书链默认拒绝、降级策略拒绝、逐文件 SHA-256；正/负向量对拍一致 | 本轮 | ✅ 完成 |
| S4.5 调用方兼容与交付 | v1/v2 仍可读（234 项中心/兼容测试不回归）；`verify_auto_with_trust`/`info_auto` 支持 v3；CLI `--trust-kid`/`--trust-dir`；`pack_v3` 写端 + `APELOCK_ABX_V3=1` 交付开关（默认仍 v1/v2） | 本轮 | ✅ 完成 |
| S5.1 CLI 五命令收敛 | 对外只暴露 `run/verify/info/license/doctor`；`fingerprint` 归为 `info --device`；旧命令隐藏兼容；`parity_test.py` 同步；Rust 10 项 CLI 测试全绿 | 本轮 | ✅ 完成 |
| S5.2 运行配置 | `config.rs` 零依赖 TOML 子集；密钥项只收 `env:/file:/keyring:/kms:` 引用；私钥/放宽强制项硬拒；`verify --strict/--advisory`；无密钥参数 run E2E 通过 | 本轮 | ✅ 完成 |
| S5.3 运行期加固 | 目录 0700/DACL、实例标记、崩溃残留清扫、PDEATHSIG/Job Object、到期码 8、审计哈希链、写后链接复核、三平台矩阵 | 本轮 | ✅ 完成（macOS/Linux 由 CI 验证） |
| S6.1 规范与向量 | LIC4/KRL 规范 + Python 黄金实现 + 跨语言向量（`tests/fixtures/lic4_vectors.json`、Rust `license_v4_vectors.rs`） | 本轮 | ✅ 完成 |
| S6.2 7 处验证实现 | LIC4 支持同步到 `license.py`/`licgate.py`(Java/C#)/`packer.py`/`native.py`/`apelockrt.c`/`license.rs`/`apelock_mcu.py`；KRL 完整校验落地 Python/Rust CLI；`--lic-version`；差分与向量测试 | 本轮 | ✅ 完成（Java/C#/C 需在具备 JDK/.NET/MSVC 的环境复跑编译门禁） |
| S6.3 默认切换与轮换演练 | 默认签发 v4（`--lic-version 3` 回退）；`scripts/key_rotation_drill.py`；三份重构文档与 `KEY_MANAGEMENT`/`ABX_SPEC` 同步 | 本轮 | ✅ 完成 |
| S7.1 逻辑协议与 Python 适配器 | `docs/ASSET_PROTOCOL.md`；`apelock/asset_protocol.py`(299) 包装 `AssetBundle`；`--target desktop\|python\|k230`（k230 强制 v1/拒绝分块压缩）；旧 `.ape` 全读 | 本轮 | ✅ 完成 |
| S7.2 Rust/MCU 一致性 | `ape_asset.rs` profile/capabilities + CLI 输出；`mcu/apelock_mcu.py` `asset_open/list/verify`；`tests/fixtures/asset_protocol` 夹具 + Python/Rust/K230 三端对拍 | 本轮 | ✅ 完成 |
| S7.3 可选适配器 | `apelock/asset_adapters.py`（ONNX/RKNN）；`ape_asset_loader.{h,c}` C 轻量 Loader 独立编译测试（无编译器 skip）；文档写明 RKNN 明文落盘边界 | 本轮 | ✅ 完成（SDK/编译器环境由 CI/本机可用性决定） |
| S8.1 全量门禁 | 冒烟 252 项 OK（2 skip）；专项门禁/Rust test 全绿；快速层 1502 项中 6 项环境基线失败（`apelockrt.pyd` 未重建 ×5、CPython 3.10 无 `tomllib` ×1）；`ruff`、`cargo clippy` 本机无工具且离线，记录为 CI 复跑项；新增 `.gitattributes` 锁定 fixtures 为 LF，修复 Windows 换行符假失败 | 本轮 | ✅ 完成（工具链/环境缺口已记录，CI 复跑 ruff/clippy） |
| S8.2 文档与迁移 | `docs/MIGRATION_GUIDE.md`（42 旧命令映射/配置与产物兼容/回滚矩阵/弃用时间表）；`APEBOX_USAGE.md` V2 重写；README/USAGE/COMPATIBILITY §7.6/CLAIMS C-19·C-20/RELEASE_RUNBOOK/CLI 手册/规模声明同步 | 本轮 | ✅ 完成 |
| S8.3 灰度与回滚 | `scripts/rollout_rollback_drill.py` 发布演练；`tests/test_s8_release_gate.py` 11 项；ABX v3 开关默认旧路径/`=1` 灰度验证；`apebox --help` 退出码修复 | 本轮 | ✅ 完成 |

> 注意：方案稿 §9.3 的阶段描述是"计划"，本文本节才是"实际"。每次推进后应同步本节。

---

## 5. 验收门禁（每阶段必过，不能只以"代码写完"为准）

```bash
# 快速层（<30s，改完立刻跑）
python scripts/test_fast.py --smoke

# CLI 表面基线（旧命令 42/42 不回归）
python -m unittest tests.test_cli_surface -v

# 包体棘轮（搬代码必须降预算，新模块设 cap）
python -m unittest tests.test_module_size -v

# 版本/声明一致性
python -m unittest tests.test_release_consistency tests.test_claims_gate -v

# Rust（S4 起）
cargo test --release && cargo clippy --release -- -D warnings
```

阶段交付物清单见方案稿 §8；本文额外要求：**每完成一个任务包，在本文件 §4 表格更新一次状态**，
避免文档与代码脱节（这正是 P2 文档漂移治理的经验）。

---

## 6. 与原提案的口径差异（需要确认）

| # | 原提案 | 本文/方案稿 | 理由 |
|---|---|---|---|
| 1 | 101 项全部视为新建任务 | ~55 项标为复用 | 底层已存在，重写会破坏 35+ 依赖旧命令的测试 |
| 2 | 按 8 命令模块并行开工 | A/B 基座先行，再 C/D/E/F 并行 | 无 Context 契约会导致各模块自定义数据结构 |
| 3 | 同时升级 ABX v3 + LIC v4 | 分 S4/S5，默认仍写 v3 | 跨 7 处验证实现，需差分通过后才切默认 |
| 4 | 统一物理资源格式 | 统一逻辑协议，物理格式按 profile | K230/MCU 不能依赖 ApeBox Rust 壳 |
| 5 | ApeBox 也保留 pack | pack 归入 ApeLock `deliver`，Rust 保留内部库 | 避免两套 ABX 打包实现漂移 |

若以上 5 点确认，本文即可作为开发任务分配依据；否则先修订对应条目再开工。

---

## 附：MVP-1（P1–P5）落地状态（2026-12-19）

本文件是 S0–S8 接口重构任务的映射表；V2.0 平台架构的 P0–P5（MVP-1）已在同一
分支落地，与重构任务的关系如下：

- **Core 契约**：`apelock/core_v2/models.py`、`schemas.py`、`apelock/context.py`
  （9 Context）替代/补齐本文件 §2 的 Context 草案；字段映射见 `docs/CORE_MODELS.md`。
- **统一 Service Host**：`apelock/service_host/` 落地本地 Host / JSON-RPC /
  session / RBAC / R3-R4 审批 / 审计脱敏 / SQLite 工作流与事件；说明见
  `docs/SERVICE_HOST.md`。
- **八大 Service / CLI 薄客户端**：`service_host/services.py` 把本文件 101 项任务
  中已实现的引擎包装为 31 个业务方法；8 个核心命令经 Host `cli.run` 兼容通道，
  旧 42 别名与 `test_cli_surface`/`test_cli_compat` 语义不变。
- **MCP**：`apelock/mcp_host_tools.py` 13 业务意图工具 + 5 Resources + 3 Prompts
  经 Host；旧 13 工具保留兼容（共 26 工具）。
- **桌面工作区（P6 / M5，MVP-2）**：`apelock/desktop/`（`workspace.py` 本地
  进程 + loopback 随机端口/令牌 Web 视图，`bridge.py` 白名单 Host 桥接，
  `ui/` 零构建工作台）与 `cli_pkg/_desktop_cmd.py`（`desktop start/status/stop`）；
  说明见 `docs/DESKTOP_WORKSPACE.md`，测试见 `tests/test_p6_desktop.py`，
  能力项 `platform.packaging-center-desktop` 已转 `verified`。
- **IDE 插件（P7 / M6，V2.0 GA）**：`apelock/ide/`（catalog/codegen/build）、
  `ide/vscode/`（扩展 + Node harness）、`ide/pycharm/`（纯 JDK 核心 +
  PyCharm UI + `ApeLockCli` harness）与 `cli_pkg/_ide_cmd.py`（`ide
  generate|build|info`）；说明见 `docs/IDE_PLUGINS.md`，测试见
  `tests/test_p7_ide.py`，能力项 `platform.ide-vscode` / `platform.ide-pycharm`
  已转 `verified`。
- **集成验收与发布（P8 / M8，V2.0 GA）**：X01–X10 与安全/发布物/安装升级
  回滚/性能基线/CI 门禁见 `tests/test_p8_ga.py`、`docs/GA_ACCEPTANCE.md`、
  `docs/RELEASE_NOTES_V2.0.md`、`docs/OPERATIONS.md`。
- **状态**：P0 能力清单/ADR 冻结 + P1–P5（MVP-1）+ P6（MVP-2 桌面 Packaging
  Center）+ P7（IDE 插件）+ P8（集成验收与 V2.0 发布）已完成；进度以
  `docs/V2_ARCHITECTURE_GAP_ANALYSIS.md` §12/§13/§14 为准。
