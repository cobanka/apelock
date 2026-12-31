# ApeLock 猿锁 v1.11.92

**Python / Java / C# 源码混淆与原生编译工具** —— Python 支持字节码加壳、C 原生运行时、Nuitka 整脚本原生编译、项目级 RFT、字符串过滤加密、控制流平坦化、运行时断言、许可证 v4（兼容 v2/v3）、外部时间/外部密钥、多组件机器绑定；Java / C# 仍是源码级混淆（注释剥离 + 字符串加密 + 保守局部变量重命名），并新增 ProGuard/R8/ConfuserEx 编译后加固适配。

> 名字由来：猿（码先生）之锁。给你的代码上把锁。
> 设计目标：离线构建、许可证自主可控、零订阅；同时明确区分“提高逆向成本”和“不可逆保护”。

> **授权（2026-12-31 起）**：ApeLock 采用**双轨授权**——非商业用途（个人学习、
> 教学研究、非营利组织、非盈利开源项目、评估测试）免费；**用本软件打包/保护/交付
> 用于盈利的产品或服务，以及营利性主体的经营性使用，须事先取得商业授权并付费**
> （联系 `cobank@163.com`）。完整条款见 [LICENSE](LICENSE)，2026-12-31 前发布的
> 版本仍按 MIT 有效（见 [LICENSE-MIT-LEGACY](LICENSE-MIT-LEGACY)）；内置第三方
> 组件按各自原始许可证独立授权，见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

---

## 一、多语言支持

```bat
:: Java：保留原文件名（public class 与文件名绑定），默认输出 locked\Foo.java
apelock pack src\Foo.java --strings --rename

:: C#：默认输出 locked\Program.cs
apelock pack src\Program.cs --strings --rename

:: 混合目录：自动按扩展名分派，Java/C# 忽略 Python 加载器选项
apelock dir src -d locked --strings --rename

:: 只处理某一种语言
apelock dir src --lang java --strings --rename
apelock dir src --lang csharp --strings --rename
```

| 能力 | Python | Java | C# |
|---|---|---|---|
| 注释剥离 | ✅ AST 级 | ✅ 保留换行 | ✅ 保留换行（`#if` 原样保留） |
| 字符串常量加密 | ✅ AST 级 + 过滤器 | ✅ 普通字符串 → Base64+XOR 解码类 | ✅ 普通字符串 → Base64+XOR 解码类 |
| 局部变量重命名 | ✅ AST 级 | ✅ 保守词法级 | ✅ 保守词法级 |
| 方法参数重命名 | ✅ | `--rename-params` 可选 | `--rename-params` 可选 |
| 项目级 RFT | ✅ | ❌（仅本地重命名） | ❌（仅本地重命名） |
| 字节码 / IL 级加壳 | ✅ marshal+PRF/AES | ❌ | ❌ |
| 原生编译 | ✅ `native` / `--rt c` | ❌ | ❌ |
| 有效期 / 机器绑定 / 许可证 | ✅ | ❌ | ❌ |

**Java/C# 的安全跳过规则**（宁可少改，不可改错）：

- 字符串：注解/特性参数、`case`/`switch` 体、`final`/`const`、C# 可选参数默认值、`synchronized`、`ReferenceEquals`、`is` 模式、插值/逐字/raw/text block 字符串一律跳过。
- Java 检测到字符串 `==`/`!=` 引用比较时，**整个文件放弃字符串加密**，避免改变 intern 语义。
- 重命名只改方法体内的局部变量；方法参数默认不改（跨文件命名参数、Spring MVC / ASP.NET Core 参数绑定可能依赖参数名，需要时显式 `--rename-params`）。
- `for (String item : items)` 的循环变量、`catch`/`using`/`try` 资源变量可以改；`nameof(...)`、C# 插值字符串、`#if` 中出现的名字会被保守跳过。
- record 主构造器组件（Java 16 `record` / C# `record`）不重命名，避免改变属性/访问器与序列化结果。
- `--clike-arith`：表达式 AST 判定后才改写整数字面量；`case` 标签、`static final`/`const`、注解/特性参数保持明文。
- `--clike-flatten`：只平坦化方法体内无 `return`/`break`/`continue`/嵌套声明的 `if/else` 链，每文件最多一条；不改变谓词本身。

> 详细设计与边界见 [`MULTILANG_改进说明.md`](MULTILANG_改进说明.md)。

### Java/C# 编译后加固（P2）

源码级混淆不是终点。ApeLock 提供 `harden` 子命令，把编译后的产物接到成熟工具上：

```bat
:: Java：生成 ProGuard 配置并调用（先 javac/jar 编译）
apelock harden build\app.jar --lang java --tool proguard -o dist\app-hardened.jar

:: 只生成配置，不要求本机安装 ProGuard（适合 CI 构建机）
apelock harden build\app.jar --tool proguard --dry-run --config-out proguard.pro

:: Java：R8（设置 R8_JAR 或把 r8 加入 PATH）
apelock harden build\app.jar --tool r8 -o dist\app-r8.jar

:: C#：生成 ConfuserEx 项目并调用（输出目录）
apelock harden bin\Release\App.dll --lang csharp --tool confuserex -o dist\hardened
```

- ProGuard/R8 配置采用保守规则：保留 `main`、注解成员、`serialVersionUID`，默认 `-dontshrink -dontoptimize`，先保证行为不变，再由用户按框架补规则。
- ConfuserEx 配置默认启用 `rename/ctrl flow/constants/anti tamper/anti debug/anti dump` 等保护；.NET Core/单文件发布可能需要调整。
- `dotfuscator` 现在也会生成保守 XML 骨架（默认 `<input>.dotfuscator.xml`，含 ApeLock 注入类排除规则），`--config-only` 无需安装工具；schema 随版本有差异，生产前需复核。自研工具仍用 `--tool-cmd "..."`（支持 `{input}`、`{output}`、`{config}` 占位符）。
- ProGuard/R8/ConfuserEx/Dotfuscator 的注入类 keep 规则统一来自 `apelock/harden_keep.py`，新增解码器/门禁类只改一处。
- 工具缺失时 `harden` 会明确报错并给出安装提示；`--dry-run`/`--config-only` 可在没有工具的机器上先生成配置。

## 一b、文档导航

| 文档 | 内容 |
|---|---|
| [docs/USAGE.md](docs/USAGE.md) | **使用手册**：安装、10 分钟上手、8 类场景工作流、子命令/选项速查、FAQ |
| [docs/MCP_SERVER.md](docs/MCP_SERVER.md) | **MCP Server**：26 个工具（旧 13 兼容 + 新 12 经 Service Host）、Resources/Prompts、R3/R4 审批、stdio/双模式、环境变量、WorkBuddy connector 用法 |
| [docs/APELOCK_MCP_CONNECTOR_PLAN.md](docs/APELOCK_MCP_CONNECTOR_PLAN.md) | MCP Server 发布为 WorkBuddy connector 的规划（决策/包结构/缺口/路线） |
| [docs/ASSETS.md](docs/ASSETS.md) | 资源保护指南：威胁模型、大模型/压缩/代码侧种子、AI 专项 |
| [docs/LICENSE_SYSTEM.md](docs/LICENSE_SYSTEM.md) | **许可体系**：无云离线激活 / 软许可策略 / 硬件锁 / 私有化授权中心 / APM 闭环 |
| [docs/BUILD_MANIFEST_INTEGRITY.md](docs/BUILD_MANIFEST_INTEGRITY.md) | **构建清单签名/校验**：`manifest sign/verify`、逐文件 SHA-256、信任边界 |
| [docs/PYTHONPROTECT_REVIEW.md](docs/PYTHONPROTECT_REVIEW.md) | **PythonProtect V1.0 借鉴评审**：已采纳项与未采纳原因 |
| [docs/COMPARISON_VIRBOX.md](docs/COMPARISON_VIRBOX.md) | Virbox Protector（商业壳类）对标：品类定位差异与组合策略 |
| [docs/COMPARISON_APEBOX_VIRBOX.md](docs/COMPARISON_APEBOX_VIRBOX.md) | **ApeBox 单独** vs Virbox：壳层交集对比与 apebox 专属差距清单 |
| [docs/ALIGNMENT_PATH.md](docs/ALIGNMENT_PATH.md) | **功能对齐路径**：已对齐清单 / 短中期批次（路径+验收+估时） / 不对齐决策 / 完成度度量 |
| [docs/REFACTOR_PLAN_APELOCK_APEBOX.md](docs/REFACTOR_PLAN_APELOCK_APEBOX.md) | **接口重构方案（方案稿）**：ApeLock/ApeBox 职责边界、ABX v3 交付协议、密钥体系、8+5 命令收敛、资源协议与分阶段实施 |
| [docs/MIGRATION_GUIDE.md](docs/MIGRATION_GUIDE.md) | **V1→V2 迁移指南与弃用时间表**：42 旧命令→8 核心命令映射、ApeBox 5 命令、配置/产物兼容、回滚开关矩阵与升级检查单 |
| [docs/V2_ARCHITECTURE_GAP_ANALYSIS.md](docs/V2_ARCHITECTURE_GAP_ANALYSIS.md) | **V2.0 架构基线差距盘点与开发计划**：代码 vs 架构基线（七层/八大 Service/M0–M8）逐项差距、语义冲突裁决项、P0–P8 开发计划与首批任务包 |
| [docs/ADR_V2_ARCHITECTURE.md](docs/ADR_V2_ARCHITECTURE.md) | **V2.0 架构决策记录（ADR 001–010）与 M0 冻结记录**：Host 语言/协议/持久化/配置/Workflow/Packaging Center/MCP/插件/协议升级/能力注册，D-A1–A9 裁决与术语表 |
| [docs/CAPABILITIES.md](docs/CAPABILITIES.md) | **能力清单与状态治理**：能力状态口径（verified/implemented/partial/planned/skipped-env）、角色权限矩阵、`doctor capabilities` 与 MCP `service_info` 同源清单 |
| [docs/SERVICE_HOST.md](docs/SERVICE_HOST.md) | **统一 Service Host**：本地常驻服务/JSON-RPC/会话、RBAC 与 R3/R4 审批、审计脱敏、SQLite 工作流/事件、八大 Service 与 CLI/MCP 统一入口 |
| [docs/DESKTOP_WORKSPACE.md](docs/DESKTOP_WORKSPACE.md) | **本地桌面 Packaging Center 工作区（P6 / M5）**：`apelock desktop start/status/stop`、DesktopBridge 方法白名单、向导/高级模式、安全边界、报告导出与已知边界 |
| [docs/CORE_MODELS.md](docs/CORE_MODELS.md) | **Core 数据模型与 Context**：ID/状态枚举/错误码/Result/Report/Task/Artifact/Workflow/Profile 模型与 9 个 Context 字段映射 |
| [docs/CORE_SCHEMA.md](docs/CORE_SCHEMA.md) | **Core 契约 Schema**：JSON Schema draft-07 子集单一真源、`export_schemas()`/`validate_payload()`/版本协商与命名 Schema 清单 |
| [docs/ABX_SPEC.md](docs/ABX_SPEC.md) | **ABX 容器协议规范**：v1/v2 代码事实字节布局、APEXSIG1/自解压布局、v3 草案（Header/Manifest/Payload/APEXSIG2） |
| [docs/KEY_MANAGEMENT.md](docs/KEY_MANAGEMENT.md) | **密钥管理规范**：现状密钥分类与许可证/吊销格式；目标 `kid`、信任环、KRL、轮换与恢复 |
| [docs/CONFIG_SCHEMA.md](docs/CONFIG_SCHEMA.md) | **配置 Schema**：现有三套配置入口与字段映射；`apelock.toml` schema v2 目标字段与优先级 |
| [apebox/](apebox/README.md) | **ApeBox（Rust 用户态轻壳框架）**：交付容器 + 许可证验签 + 受控运行，与 apelock 同信任根 |
| [docs/FEATURES_ROADMAP.md](docs/FEATURES_ROADMAP.md) | **产品全景**：功能清单 / 已知边界 / 路线图（近中远 + 明确不做） / 发版检查单 |
| [docs/PACKAGING_PLATFORM_REQUIREMENTS.md](docs/PACKAGING_PLATFORM_REQUIREMENTS.md) | **打包平台需求规格 v1.0**：零门槛自动化打包（通用依赖扫描 / Nuitka 参数映射 / 脚本模板 / 测试用例 / 错误处理策略 / 三阶段行动计划） |
| [docs/PACKAGING_PLATFORM_DEV_PLAN.md](docs/PACKAGING_PLATFORM_DEV_PLAN.md) | **打包平台开发实施计划**：需求拆解为 M1-M7 里程碑（文件落点 / 函数签名 / 验收标准 / 测试矩阵 / 排期风险） |
| [docs/FEATURES.md](docs/FEATURES.md) | **功能总览**（v1.9.0）：七大子系统现状 + 可升级项分级清单（2026-10 刷新） |
| [docs/AUDIT_BRIEF.md](docs/AUDIT_BRIEF.md) | 独立安全审计委托包（冻结范围/重点问题/自测基线） |
| [docs/CASE_STUDIES.md](docs/CASE_STUDIES.md) | 生产案例收录（模板+规范，待真实案例） |
| [docs/APEBOX_USAGE.md](docs/APEBOX_USAGE.md) | **ApeBox 使用手册（V2 / 1.0）**：安装、5 核心命令、配置/信任环/KRL、资源与运行期加固 |
| [docs/DELIVERY_STACK.md](docs/DELIVERY_STACK.md) | **三层叠加交付 + 指纹获取 + 升级路线**（最终操作手册） |
| [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) | Python/Java/C# 兼容性矩阵、预编译运行时矩阵 |
| [docs/V07/V09/V11 设计稿](.) | 函数级动态加密 / VMC / 跨平台矩阵设计细节 |

**入门与教程**

| 文档 | 内容 |
|---|---|
| [docs/TUTORIAL_5MIN.md](docs/TUTORIAL_5MIN.md) | **5 分钟教程 + 决策树**：30 秒选定保护方案（你要保护什么 → 选哪档） |

**部署与运营（打包分发中心）**

| 文档 | 内容 |
|---|---|
| [docs/PACKAGING_CENTER.md](docs/PACKAGING_CENTER.md) | 打包分发中心部署与使用（v1.11.41）：安装、租户、构建队列、下载链路 |
| [docs/COMMERCIAL_OPERATIONS.md](docs/COMMERCIAL_OPERATIONS.md) | 商业运营手册：套餐/订单/优惠券/交付/客服/财务报表 SOP |
| [docs/DEPLOYMENT_GUIDE.md](docs/DEPLOYMENT_GUIDE.md) | **部署与运营完整指南**：资源清单 → 部署 → 运营 → 备份 → 升级 |
| [docs/DEPLOYMENT_TARGET_SERVER.md](docs/DEPLOYMENT_TARGET_SERVER.md) | 目标服务器（154.217.247.172）实测部署方案与只读探查结论 |
| [docs/RELEASE_RUNBOOK.md](docs/RELEASE_RUNBOOK.md) | 发布 Runbook：打 tag / PyPI 发布的可执行清单与脚本化校验 |

**安全与加固**

| 文档 | 内容 |
|---|---|
| [docs/HIGH_SECURITY_TICKET.md](docs/HIGH_SECURITY_TICKET.md) | **高安全档短期票据**（v1.11.55）：禁本地 key、服务端 Ed25519 票据协议与部署要求 |
| [docs/ANTIHACK_HARDENING_v1154.md](docs/ANTIHACK_HARDENING_v1154.md) | 反破解加固 v1.11.54：盐多分享 XOR 派生、`volatile`/strip |
| [docs/ANTIHACK_HARDENING_v1157.md](docs/ANTIHACK_HARDENING_v1157.md) | 反破解加固 v1.11.56/v1.11.57：wrap 纳入签名、FP 覆盖默认关闭、层表编码 |
| [docs/VALIDATION_OEC_2026-10.md](docs/VALIDATION_OEC_2026-10.md) | OEC 真实项目（1327 行 PyQt5+pyserial）全流程验证记录 |

**运行时与性能**

| 文档 | 内容 |
|---|---|
| [docs/RUST_RUNTIME.md](docs/RUST_RUNTIME.md) | **Rust 在 ApeLock 中的边界与落地**（v1.11.61）：运行时 CLI、票据核心、公钥 pin 与信任链 |
| [docs/NATIVE_BACKEND_DECISION.md](docs/NATIVE_BACKEND_DECISION.md) | 「能否摆脱 Nuitka」审计与决策：Nuitka-free 启动器路线与实测数据 |
| [docs/VM_C_COMPLETION_PLAN.md](docs/VM_C_COMPLETION_PLAN.md) | VM 全集 C 化 + opcode 适配收口方案 |
| [docs/VM_PERFORMANCE.md](docs/VM_PERFORMANCE.md) | C-VM 性能剖析报告：对标商业壳的构建/启动/体积实测 |

**硬件（MCU）**

| 文档 | 内容 |
|---|---|
| [docs/MCU_K230.md](docs/MCU_K230.md) | K230（CanMV MicroPython）使用指南：上板流程与兼容边界 |
| [docs/MCU_ESP32.md](docs/MCU_ESP32.md) | ESP32 全系列兼容指南（目标无关设计说明） |

**复盘**

| 文档 | 内容 |
|---|---|
| [docs/混淆重命名捕获绑定变量陷阱复盘.md](docs/混淆重命名捕获绑定变量陷阱复盘.md) | 重命名漏改「捕获绑定变量」导致 NameError 的复盘（对应 v1.11.47 守门） |

## 二、快速上手

> **v2 核心命令（重构 S3 起可用）**：8 个统一入口 `project / protect /
> build / license / asset / runtime / deliver / doctor`——42 个旧命令保留为
> 兼容别名并给弃用提示；`protect` 统一单文件/目录/k230 保护，`build` 统一
> TOML 配置构建（含冒烟与 `apelock_build_report.json`），`license` 组新增
> `keygen/issue/ops/server/gate` 薄封装。详见 `docs/USAGE.md` §五a、
> `docs/MIGRATION_GUIDE.md`（旧→新映射/弃用时间表/回滚开关）与
> `docs/REFACTOR_EXECUTION_FLOW.md`。许可证自 S6.3 起默认签发 v4，
> `--lic-version 3` 可回退；旧别名仅主版本可移除。下面的旧命令示例仍然有效。

```bat
pip install apelock-0.6.1-py3-none-any.whl

:: 混淆器本体支持 Python 3.6+（3.6/3.7 为源码级支持，未做安装/C 运行时验证，
:: 见 docs/COMPATIBILITY.md 的诚实声明）；Python 产物必须与构建端同一
:: CPython minor 版本
:: （--rt c 还要求同 ABI / 架构，例如 cp38-win_amd64 的 .pyd 不能给 3.9 用）

:: ⓪ 先自检：Python 版本、C 运行时 ABI、Nuitka/Java/C# 工具是否就绪
apelock doctor

:: ① 一次性：生成密钥对（私钥自己保管，绝不分发）
apelock genkeys

:: ② 一次性：编译本机的 C 运行时（Windows 用 build_runtime.bat）
apelock build-runtime

:: ③ 拿到客户机器指纹（可组合 disk/ip/domain）
apelock fingerprint --components base,disk,ip,domain

:: ④ 硬保护：C 运行时 + 字符串 + 平坦化 + 断言 + 许可证
apelock pack 工具.py -o 工具_locked.py --rt c --strings --flatten ^
  --assert-call --private --anti-dump ^
  --expiry 2026-12-31 --license apelock_keys\public.pem ^
  --product 工具

:: ④b 项目级 RFT：跨文件重命名函数/类/方法/属性
apelock dir src -d locked --keep-names --rft --rft-all ^
  --rft-methods --rft-attributes --assert-import --private

:: ⑤ 签发许可证（v3 默认，绑定指纹、产品、生效日期）
apelock sign --key apelock_keys\private.pem --product 工具 ^
  --expiry 2026-12-31 --bind 客户指纹 --license-id L-001 ^
  --not-before 2026-01-01 -o 工具_locked.py.lic

:: ⑥ 分发：工具_locked.py + 工具_locked.py.lic + apelock_runtime\（不含 salt.bin）

:: ⑦ 或者：Nuitka 整脚本原生编译（门禁合并进源码）
apelock native 工具.py --onefile --output-dir dist --strings --flatten --license apelock_keys\public.pem

:: ⑧ 敏感模块单独拆出为原生扩展模块（模块级不可逆，交付树无 .py 源）
apelock dir src -d out --keep-names --native-modules src\secret.py
apelock native --module secret.py --module keybox.py --output-dir dist

:: ⑨ 审计可读版：只重命名、不加壳（可逆，防读不防改；3.9+ 构建端）
apelock pack 工具.py -o 工具_rft.py --rft-only --rename
apelock dir src -d audit --rft-only --rename-global --keep-names

:: ⑩ 多解释器分发：各 minor 各自 pack 一次，再合并成 release/pyXY 树
::    （pack/dir 会在产物目录自动写 apelock_manifest.json）
set PY=3.8 && python3.8 -m apelock.cli pack 工具.py -o dist38\工具_locked.py
set PY=3.13 && python3.13 -m apelock.cli pack 工具.py -o dist13\工具_locked.py
apelock merge dist38 dist13 -o release --launcher
::    运行端：python release\run.py（按当前解释器 minor 自动分派 py38/py313;
::    无对应目录时列出可用目录并退出 2）。merge 是收纳不是跨版本兼容，
::    详见"诚实边界"第 19 条

:: ⑪ 发布前给构建清单签名；交付/CI 侧可独立核对每个文件的 SHA-256
apelock manifest sign dist13 --key apelock_keys\private.pem
apelock manifest verify dist13 --pubkey apelock_keys\public.pem
::    清单带 .sig 时未给 --pubkey 会 fail-closed；边界见
::    docs\BUILD_MANIFEST_INTEGRITY.md
```

### 常用选项（Python）

```
--lang auto|python|java|csharp  源码语言（默认按扩展名）
--rt py|c          加载器：py=纯 Python；c=C 原生运行时（仅 Python）
--cipher prf|aes   prf=SHA256-CTR+HMAC（默认）；aes=AES-256-GCM（仅 Python，rt=c 仅 prf）
--rounds N         PRF 加壳轮数（默认 2）
--strings          字符串常量加密（别名 --mix-str）
--strings-include  REGEX  只加密匹配的字符串
--strings-exclude  REGEX  不加密匹配的字符串（优先）
--strings-min-len  N      最短加密长度
--rename           保守本地变量重命名
--rft              完整项目级 RFT（模块/方法/类属性/__all__；目录模式）
--rft-methods      RFT 处理方法名
--rft-attributes   RFT 处理类属性
--rft-all          连 __all__ 导出名一起重命名，并展开 * 导入
--rename-global    旧版跨模块符号重命名（目录模式；保留兼容）
--rft-exclude NAME 不参与 RFT 的名字/正则（可重复）
--rft-only         只输出纯重命名源码（零加载器/零运行时，可逆防读不防改；3.9+ 构建端；与门禁/变换选项互斥）
--jobs N           dir 并行构建进程数（0 = CPU 数，上限 8；默认 1 = 串行；产物与串行逐字节一致；大文件重变换项目提速明显，小文件受 spawn 固定成本影响可能变慢）
--flatten          函数级控制流平坦化
--assert-call      函数入口令牌 + 模块内直接调用点 guard
--assert-import    项目模块只能从锁定目录导入
--private          清理加载器内部变量并隐藏 dir()
--restrict         assert-call + assert-import + private 的严格组合
--anti-debug       反调试（C 运行时内建 IsDebuggerPresent / TracerPid）
--anti-dump        解密后擦除中间缓冲（C 运行时 + 加载器）
--anti-vm          拒绝常见虚拟机/沙箱（可能误报，默认关闭）
--bind 指纹        机器绑定（直连模式）；许可证 machine_fp 支持逗号分隔多指纹
                        （v1.1 多机绑定；C 运行时暂只支持单指纹）
--fp-components    base,disk,ip,domain（默认 base）
--expiry 日期      有效期
--time-source      system|ntp|http（默认 system）
--time-url URL     HTTP 时间源
--time-server HOST NTP 服务器
--time-fallback    fail|system（外部时间失败策略）
--license 公钥.pem 启用 Ed25519 许可证（v3 默认）
--lic-name NAME    许可证文件名（默认 <产物名>.lic）
--product NAME     许可证产品名校验
--revoke-file FILE 吊销 ID 列表（每行一个）
--outer-key 文件   32B 外部密钥（构建期读入；运行端用环境变量或 .key）
--outer-key-env   外部密钥环境变量名（默认 APELOCK_OUTER_KEY）
--outer-key-file  运行端密钥文件名（默认 <产物名>.key）
--dyn off|cache|strict  函数级动态加解密（v0.7）：函数明文仅在调用瞬间存在；
                        cache=首调解密+缓存，strict=每次解密+用后擦除（3.9+ 构建端）
--lic-check-interval SEC  周期验权（v1.1）：运行中每 SEC 秒重校验有效期/生效日期/
                        机器绑定，并检测许可证文件被更换（命中即 exit 9；
                        需 --license，仅 --rt py）
--java-release VER      Java 编译自验证传给 javac 的 --release（JDK8 无此参数时回退）
--vm              v0.9：把 --dyn 白名单函数翻译为 per-build 随机化自定义 ISA，
                  Python 栈机解释执行（仅 3.12/3.13 构建端；不支持自动回退 marshal）
```

### 子命令

```
pack / dir            单文件 / 目录批量混淆
native                Nuitka 整脚本原生编译（门禁 + 用户源码合并）；
                      --module 则为模块级扩展模块拆分（无门禁）
package               一步打包：PyInstaller / Nuitka / launcher（原生启动器）/ wheel
genkeys               生成 Ed25519 密钥对
sign                  签发许可证 .lic（v3 默认，v2 兼容）
fingerprint           打印本机指纹（可组合组件）
build-runtime         编译 C 运行时 → apelock_runtime/
harden                Java/C# 编译后加固：ProGuard/R8/ConfuserEx 配置与调用
merge                 多构建端产物合并 → release/pyXY/...（+ 可选 run.py 分派器；
                      只收纳不解除同 minor 限制；rft-only 产物进 any/）
manifest              构建清单签名/校验（sign/verify；Ed25519 + 逐文件 SHA-256）
assets                APE-Asset 资源加密容器（pack/verify/info；v2 分块、压缩、
                      --code-seed 代码侧种子）
webui                 本地 WebUI（127.0.0.1：构建/签发/doctor，v1.0）
doctor                环境自检：Python 矩阵 / C 运行时 ABI / 可选工具
gui                   极简 Tkinter 图形界面
```

## 三、三条 Python 保护路线

| 路线 | 命令 | 用户代码形态 | 门禁位置 | 适用 |
|---|---|---|---|---|
| 纯加载器 | `--rt py` | 加密字节码 | 明文加载器 | 零依赖、快速 |
| C 运行时 | `--rt c` | 加密字节码 | C 原生二进制 | 商业级离线保护 |
| 原生编译（内置） | `pack --rt c`（默认 `--format bin`） | Nuitka 机器码 | C 门禁 + 内嵌运行时 | 目标机零 Python、开箱即用 |
| 原生编译（外部） | `apelock native` | Nuitka 机器码 | 合并进源码的门禁 | 不想暴露 .pyc/加载器 |

### v1.11.59：`--rt c` 默认产出原生 EXE（`--format bin`）

> **行为变更**：v1.11.59 起 `apelock pack --rt c` 默认用**随包内置的 Nuitka 4.4.1**
> 把已锁定加载器编译成原生 EXE；目标机**无需 Python、无需 `pip install nuitka`**。
> 旧行为（`.py` 存根 + `apelock_runtime/` 目录）用 `--format py` 显式保留。

```bat
:: 默认：单文件 EXE（内含 C 门禁运行时 + 签名链）
apelock pack app.py --rt c -o dist/app.py
:: 产物：dist/app.exe（仍给 .py 后缀也无妨，格式由 --format 决定）

:: 目录分发：EXE + apelock_runtime/ 同目录（便于替换运行时/排障）
apelock pack app.py --rt c --no-onefile -o dist/app.py

:: 旧行为：.py 存根 + apelock_runtime/ 目录（审计/排障/CI 逃生舱）
apelock pack app.py --rt c --format py -o dist/app_locked.py
```

**前置要求**：构建机需 MSVC（VS Build Tools 的 C++ 工作负载 + Windows SDK）。
`msvc_env` 三级自动探测：继承已有 `INCLUDE/LIB` → 抓 `vcvars64.bat` → 手工补 SDK 路径；
也可设 `APELOCK_VCVARS` 精确指定、`APELOCK_NUITKA_SKIP_MSVC_CHECK=1` 在已配好环境里跳过检查。
检查就绪状态：

```bat
apelock doctor        :: 报告内置 Nuitka 版本 + MSVC 就绪状态
```

**CI 逃生舱**：设 `APELOCK_PACK_FORMAT=py` 可让所有经 CLI 的 pack 用例保持旧链路，
避免回归套件触发数十秒级的原生编译；真实编译用 `APELOCK_TEST_FORMAT_BIN_E2E=1` 单独开启。

**合规**：内置 Nuitka 源码采用 AGPL-3.0，完整许可证与声明见
`apelock/_vendor/nuitka-4.4.1/` 与 `THIRD_PARTY_NOTICES.md`；
用户代码经其编译产出的 EXE 不受 AGPL 约束（与 gcc 同理）。

### v1.11.63：C-VM 覆盖推导式 / try-finally，并修掉两处内存安全缺陷

- **覆盖**：PEP 709（3.12+）把推导式**内联**进宿主函数，于是宿主函数里
  出现 `LOAD_FAST_AND_CLEAR`/`LIST_APPEND`/`SET_ADD`/`MAP_ADD`/`BUILD_SET`，
  `try/finally` 还会发 `LOAD_FAST_CHECK`。C-VM 补齐这 8 条指令后，含推导式
  或 try-finally 的函数不再整体掉回 Py-VM/marshal——这类函数在真实业务代码
  里占大头。实测 17 种函数形态中 C-VM 由 5 种升到 11 种。
- **内存安全 ①**：`LOAD_FAST_AND_CLEAR` 需要把「C NULL（未绑定）」搬上值栈，
  早期实现用一个存在 file-static 的哨兵对象。实测该 static 在首次调用
  `vm_exec` 之前就被别处覆盖成野指针，`Py_INCREF` 直接段错误（`test_vm_fuzz`
  的 `xs = [a + i for i in range(2)]` 100% 复现）。改为 **`vm_exec` 内的调用级
  惰性局部对象**：天然属于当前解释器（跨 sub-interpreter 安全）、不会被野写
  波及，且只有真用到推导式的函数才付一次分配成本。
- **内存安全 ②**：CPython 3.13+ 的 `opcode.opmap` 混有**伪指令**
  （`JUMP=256` … `STORE_FAST_MAYBE_NULL=267`，含 `LOAD_CLOSURE=258`、
  `LOAD_METHOD=259`）。C 端 `ensure_opnums()` 只做了下界检查，把 258 当
  opcode 写 `g_vm_cls[256]` **越界**；`vmenc._CVM_SET` 也把 `LOAD_CLOSURE`
  当真实指令收录。现两端都按「真实 opcode（<256）」过滤。
- **`--format bin` 修复**：`packbin._runtime_dir` 写死检查 `apelockrt.pyd`，
  而 `build-runtime` 只产出**带 ABI 后缀**的名字
  （`apelockrt.cp313-win_amd64.pyd` / `…aarch64-linux-gnu.so`）。于是全新
  构建的运行时被判成「缺失」，`--format bin` 一律报「内置编译需要 C 运行时」
  ——功能整体不可用。现改为 ABI 感知探测，与运行端 `rt._apRtLocate`
  （本来就是扫描 `apelockrt.*` 并优先匹配 `EXT_SUFFIX`）口径一致。
- **ARM64/Linux**：CI 矩阵加 arm64 腿；`apelock doctor` 新增
  `c_runtime.arch`（`machine`/`abi_tag`/`libc`），跨架构时给出「在目标机
  本机编译」而不是误导性的「换个解释器」；新增
  `scripts/build_runtime_matrix.py`（任意架构上一条命令完成工具链体检 →
  编译 → 冒烟 → 报告 ABI 标签），供自托管/离线/国产化 arm64 环境使用。
- 回归 `tests/test_v11163_vm_comprehension.py`（9 项）、
  `tests/test_v11163_arch_diag.py`（10 项）、
  `tests/test_v11163_packbin_runtime.py`（9 项）。

### v1.11.62：合并外部工具链与内置后端

- 合并 v1.11.60/61 的外部 Nuitka 版本闸门、构建清单、Rust 运行时核心与
  Cython 模块引擎；这些能力保留为**可选路线**，默认行为不变。
- `apelock native` / `native --module` 在未安装外部 Nuitka 时自动回退到
  随包内置 4.4.1（vendor 完整性自检通过才回退）；已安装时仍按外部工具处理。
- `apelock doctor` 同时报告内置 Nuitka/MSVC 与 Rust 运行时状态。
- 构建清单写入 `<product>.apelock-build.json`；范围外版本仍 `fail-closed`，
  可用 `--allow-untested-nuitka` 或 `APELOCK_NUITKA_ALLOW_UNTESTED=1` 放行。

### v1.11.63：所有 CLI 编译路径免安装 Nuitka

| 路径 | 外部 Nuitka 缺失时 | 状态 |
|---|---|---|
| `pack --rt c`（默认 `--format bin`） | 用内置 4.4.1 | done |
| `native` / `native --module` | 回退内置 4.4.1 | done |
| `apelock easy-pack` | 回退内置 4.4.1（预检/闸门/命令同后端） | done |
| `--format py` + `--bcc-functions` | 回退内置 4.4.1（此前要 `pip install nuitka`） | done |
| `package --format nuitka` 生成的 `.bat/.sh` | 调 `python -m apelock.buildscript` 驱动，固定用内置 4.4.1 | done |

构建机仍需 MSVC（C++ 工作负载 + Windows SDK）与首次联网缓存 dependency walker；
"免安装"仅指无需单独 `pip install nuitka`。生成的 `.bat/.sh` 不再写
`python -m nuitka`，统一调用 `python -m apelock.buildscript` 驱动，由驱动在内部
完成版本闸门、内置编译与构建清单。

### C 运行时（--rt c）安全模型

```
存根 .py（明文，无敏感信息）           apelockrt 原生二进制（编译期嵌盐）
┌──────────────────────────┐          ┌────────────────────────────────┐
│ import apelockrt          │          │ ① 反调试（TracerPid/IsDebugger）│
│ cfg = {掩码密钥, 载荷,    │ ───────▶ │ ② 外部时间 / 有效期              │
│         公钥, 门禁参数}   │          │ ③ 机器指纹（base/disk/ip/domain）│
└──────────────────────────┘          │ ④ 许可证 v3/v2 + 吊销/产品      │
                                       │ ⑤ 外部密钥（可选）              │
                                       │ ⑥ real_key 派生（盐在二进制内） │
                                       │ ⑦ HMAC 完整性 → PRF 解密        │
                                       │ ⑧ 反 VM / 擦除中间缓冲          │
                                       │ ⑨ marshal → exec               │
                                       └────────────────────────────────┘
```

- 验签方程 `[S]B − [k]A == R`，k=SHA512(R‖A‖M) 512 位不约减，S<L 规范检查
- Ed25519 C 实现与 cryptography 做过差分测试，含 RFC 8032 官方向量
- 许可证 v3：`format/product/license_id/not_before/expiry/machine_fp/features/notes/issued`
- v2 INI 仍可验签，便于老客户平滑升级
- 许可证路径默认与产物同目录的 `<产物名>.lic`；改产物名需同步改证

### 原生编译（apelock native）

```bat
apelock native app.py --standalone --output-dir dist --seed 1
apelock native app.py --onefile --output-dir dist --strings --flatten --assert-call
```

- 把“门禁源码 + 用户源码”合并后交给 Nuitka，`if __name__ == "__main__"` 语义保持
- 支持许可证、有效期、绑定、外部密钥、anti-VM、字符串/平坦化/断言
- 原生产物的许可证放在**可执行文件同目录**；默认接受 `<exe 文件名>.lic` 或 `<exe 去扩展名>.lic`（也可用 `--lic-name` 指定）
- Nuitka 会做常量折叠，`--assert-call` 的令牌在原生产物里可能消失；ApeLock 用函数属性做等价标记。嵌套函数只保留入口检查，模块外替换仍是边界
- `--private`、`--anti-dump`、`--anti-debug`、`--restrict`、`--rounds`、`--salt` 只适用于 `pack/dir` 加载器路线，`native` 会明确拒绝，避免“看起来启用了其实没生效”
- 依赖 Nuitka 编译器（外部缺失时自动回退随包内置 4.4.1，无需安装）；只能编译**当前平台 / 当前 CPython**
- Python 3.8 没有 `ast.unparse`：`native` 只支持“门禁文本插入”；`--strings/--flatten/--assert-call` 需要 Python 3.9+
- 保留合并源码排障用 `--keep-source`（会暴露门禁，不要随产品分发）

## 三b、v0.7–v1.1 新能力

### 函数级动态加解密（--dyn，v0.7）

```bat
apelock pack app.py -o app_locked.py --dyn strict --strings
```

- 白名单内的模块级函数从主 code 树抽出、逐函数独立加密成条目，原位置替换为存根；调用瞬间才解密重建真实函数体
- `cache` 首调解密并缓存；`strict` 每次解密、用后擦除（缩小明文窗口）
- 威胁对齐：整包版外层解开后整棵 code 树同时存在（hook `marshal.loads` 可一次性 dump）；动态版内存常驻的只有骨架+密文函数表
- 白名单外（类方法/装饰器/生成器/闭包/非常量默认值）自动回退整包路径，语义不变
- 条目级 HMAC + 函数表完整性校验，篡改即 fail-closed
- 构建/运行端均可调度到 C 运行时（`dyn_unlock`/`decrypt_blob`）；旧版运行时自动回退 Python 路径

### 自定义虚拟机（--vm，v0.9，需 3.12/3.13 构建端）

```bat
apelock pack app.py -o app_locked.py --dyn strict --vm
```

- 函数体 CPython 字节码 → per-build 随机化自定义 ISA（opcode 全置换、索引池置换），`dis`/`uncompyle6`/`pycdc` 全部失效
- 运行端为 Python 栈机解释器（vmrun，构建时同源注入产物）；纯计算子集可调度到 C 解释器
- 不支持的函数（含 try/except 等）自动回退 dyn marshal 条目
- 诚实边界：Python 解释器慢 50–100×、为可逆档保护；详见 `docs/V09_VMC设计.md`

### 资源加密容器（assets，APE-Asset）

```bat
apelock assets pack 资源目录 -o assets.ape --bind <指纹> --outer-key-env APELOCK_OUTER_KEY
apelock assets pack bigres/ -o big.ape --chunk-size 64 --compress   :: v2 分块+压缩
apelock assets info assets.ape          :: 只读清单（不解锁密文；交付核对）
apelock assets verify assets.ape --bind <指纹>

:: 代码侧种子（v1.2）：资源只能被被保护代码解锁
apelock pack app.py -o app_locked.py --asset-seed-file app_seed.bin --rt c ...
apelock assets pack res/ -o assets.ape --code-seed @app_seed.bin --bind <指纹>

# 运行端（零明文落盘）：
from apelock.assets import AssetBundle
b = AssetBundle("assets.ape", bind_fp=fp, outer_key=key, code_seed=_APELOCK_ASSET_SEED)
b.read("model.onnx")      # 解密到内存；v2 可 read_chunk(n, i) 单块随机访问
b.verify_weights({"model.onnx": raw})   # AI 权重指纹校验（泄露溯源）
with b.temp_file("model.onnx") as p:    # 受控临时文件（用后覆写删除）
    ...
```

- 与代码保护同信任根（机器指纹 ‖ 外部密钥 ‖ code_seed），逐文件 encrypt-then-MAC，清单整体 HMAC 防增删
- 每次构建随机 seed/nonce，产物天然多态；内嵌 build_id 溯源
- **code_seed 加密在被保护代码载荷内**——`.ape`+`.key` 单独泄露无法解资源（详见 `docs/ASSETS.md`）
- `--exclude` 排除（`.git/`、`*.pyc`、glob）；`--compress` 文本类 zlib（指纹仍为原始明文）；WebUI 已接入

### AI 输出水印（aiwm，需 numpy：pip install apelock[ai]）

```python
from apelock import aiwm
out = aiwm.embed(logits, key=b"...")
aiwm.detect(out, key=b"...")          # (True, ~1.0)；未嵌入 ~0.5
```

- float32 张量尾数最低 2 位嵌入密钥派生伪随机序列，相对误差 ≤ 2.4e-7，argmax/概率排序不变
- v1.2 图像水印：`embed_image`/`detect_image` 对 uint8 图像数组低 2 位嵌入（视觉影响 ≤3/255，适用无损链路）
- 概率性溯源证据，非密码学证明；知密钥者可剥离，防御目标是"不知密钥的下游无法否认来源"

### 本地 WebUI（webui，v1.0）

```bat
apelock webui --port 8686   →  http://127.0.0.1:8686
```

- 构建（pack/dir 全选项）/ 许可签发（v3）/ doctor 自检；仅监听 127.0.0.1，Host 头校验防 DNS rebinding，服务端不落盘密钥

### 跨平台运行时矩阵（v1.1）

各平台 build-runtime 产出的 `apelockrt.*` 可放入**同一个** `apelock_runtime/` 目录（须同一 salt.bin），CPython 按「平台+ABI」自动选择——单目录全平台分发，配合 `merge` 做版本×平台全矩阵。详见 `docs/V11_Windows矩阵.md`。

## 四、验证记录（v1.1.0）

- **门禁矩阵（--rt c）**：正确证=运行✅ / 无证=拒✅ / 错指纹=拒✅ / 过期证=拒✅ / 未生效=拒✅ / 产品不符=拒✅ / 吊销=拒✅ / 篡改证=拒✅ / 篡改载荷=拒✅ / 外部密钥缺失=拒✅
- **Python 加载器门禁矩阵**：v3/v2 正确证、过期、未生效、产品不符、外部密钥、组合指纹、外部时间 fail/fallback ✅
- **RFT 目录集成**：方法/类属性/`__all__`/`*` 导入/`--assert-import`/`--private` 端到端运行 ✅
- **字符串过滤**：include/exclude/min-len、f-string 字面段加密后运行 ✅
- **断言**：模块内直接调用点 guard 能发现函数替换；模块外直接替换的边界已在文档中说明
- **原生编译**：Nuitka `--standalone --strings --flatten --assert-call` 实际编译并运行 `hello native` ✅
- **一步打包**：PyInstaller 单文件 exe、wheel 安装导入 ✅
- **多版本产物合并**：双解释器 pack → `merge` → `run.py` 分派运行 stdout 与原脚本对拍一致，缺对应目录的解释器 exit 2，rft-only 产物进 `any/` 且分派器优先使用 ✅
- **Python 版本矩阵**：3.8–3.15 全量回归通过（3.15 于 v1.11.73 由实验腿转正，CI 必需腿）；3.9–3.15 的 C 运行时由 `runtime-matrix.yml` 编译。3.6/3.7 为**源码级支持**（`dataclasses_compat` + `compat.run_proc`），CI 用 `Dockerfile.legacy` 的 3.6/3.7 slim 镜像跑单文件 pack→运行冒烟（continue-on-error），仍无全量回归与 C 运行时验证。四层声明（源码 / C 运行时 / C-VM / free-threading）以 `apelock/support_matrix.py` 为单一真源，`apelock doctor` / 文档均从它取数
- **Java/C# 编译后加固**：ProGuard/R8/ConfuserEx 配置生成、命令构造、CLI dry-run 回归通过；实际工具需本机安装
- **测试**：`tests/` 下 171 个 `test_*.py`（27 个慢测模块见 `tests/slow_modules.txt`，快速层 146 模块），全量 `python -m unittest discover -s tests` 当前加载约 2k 项（随新增用例增长，精确数以 CI 实跑为准）；覆盖 dyn / vm / assets v2 分块·压缩·代码种子 / webui / aiwm 图像水印 / CLI / hooks / NTP / 多机绑定·周期验权·类方法·switch / trace / rft-only / native-modules / jobs / merge 套件；3.9 + 3.12 + 3.13 三解释器全绿（资源保护详见 docs/ASSETS.md）；Java/C# 编译验证依赖本机 `javac`/`dotnet`
- **C 运行时**：Windows MSVC 重新编译并通过冒烟测试（含 `dyn_unlock` / `decrypt_blob` / `vm_exec` / `asset_unlock` 接口）；C 门禁矩阵实际运行通过；C-VM 解释器有独立 ASAN/libFuzzer harness（`scripts/fuzz/fuzz_vm.c`，`run_fuzz.py --vm`，CI `vm-asan`）
- **v0.7–v1.1 新模块**：dyn（cache/strict/async/防篡改/CLI 端到端）、vm（3.12 对拍 11 项，覆盖算术/循环/kwargs/方法/容器/f-string/多态/回退）、assets（往返/绑定/防篡改/多态）、webui（冒烟+Host 头防护）、aiwm（嵌入/检测/精度/不可变性）均有专项回归
- **环境自检**：`apelock doctor` / `--json` 覆盖 Python 矩阵、C 运行时 ABI、可选工具

## 五、诚实边界

1. **C 运行时的门禁是“商业级抵抗”而非“密码学不可破”**：逆向者可用 IDA/Ghidra 分析 .pyd，但门槛从“改两行明文 Python”提升到“逆向原生二进制+重新实现密钥派生”。
2. `--rt py`（默认）门禁在明文加载器里，仅防君子；要硬保护请 `--rt c` 或 `native`。
3. **`native` 不是函数级 BCC/VM**：Nuitka 是源到 C 编译器，能消除直接反编译 .pyc 的路径，但不能保证字符串、常量、运行时元数据完全不出现。需要更强保护时叠加 `--rt c`、许可证和外部密钥。
4. **预编译跨平台运行时矩阵由 CI 提供**：`.github/workflows/runtime-matrix.yml` 在 tag/手动/每周例行触发时编译 Windows/Linux/macOS（**v1.11.63 起含 Linux arm64**）× CPython 3.9–3.15 的 `apelockrt.*`（固定盐可合并单目录）并挂到 Release 附件；也可在目标平台`build-runtime` 本机编译（可传同一个 `salt`），自托管/离线机用 `scripts/build_runtime_matrix.py` 一条命令完成体检+编译+冒烟。仓库内不随包分发预编译二进制。源码层是零第三方依赖，硬保护层**要求构建机能访问目标平台编译器或 CI 产物**——这是刻意边界，不会为了对齐 PyArmor 而把二进制塞进 wheel。
5. marshal 跨 Python 大版本不兼容：用哪个版本运行，就用哪个版本混淆。
6. C 运行时目前仅支持 `--cipher prf`（AES 模式请用 `--rt py --cipher aes`）。
7. `--assert-call` 的调用点 guard 只覆盖**被保护模块内部的直接调用**；模块外直接 `mod.f(...)` 替换不会被本模块拦截。它不是不可绕过的密码学边界。原生编译下 Nuitka 可能折叠令牌常量，ApeLock 改用函数属性标记；嵌套函数只保留入口检查。
8. `--anti-vm` 可能误报（尤其是 Hyper-V/WSL/云桌面），默认关闭；生产环境先小范围验证。
9. `--private` / `--anti-dump` 是提高动态分析成本，不是内存取证级不可提取；解密后的 Python 对象仍可能被调试器捕获。
10. **Java/C# 是源码级混淆，不是字节码/IL 级保护**。`--clike-arith` 在词法器之上做表达式 AST 判定，`--clike-flatten` 把简单 `if/else` 链改成 `while+switch` 状态机；两者都只作用于源码，**不是 BCE/VME 式字节码加密或虚拟化**。编译后的 `.class`/`.dll` 仍可用反编译器还原出接近源码的结构；生产环境应叠加 ProGuard/R8（Java）、ConfuserEx/dotfuscator（C#）或 NativeAOT。`apelock harden` 只负责生成保守配置并调用外部工具，**不代替**这些工具的规则调优与回归。
11. Java/C# 不支持 Python 加载器门禁：`--rt c`、`--license`、`--expiry`、`--bind`、`--keybind`、`--flatten`、`--assert-call`、`--assert-import`、`--private`、`--restrict`、`--anti-dump`、`--anti-vm`、`--rename-global`、非 `prf` cipher。Java/C# 的源码级平坦化请用 `--clike-flatten`（`--flatten` 是 Python AST 专用）。`pack` 单文件以及显式 `dir --lang java|csharp` 会明确报错；混合目录（`--lang auto`）只对非 Python 文件忽略并提示一次。
12. `native` 的 AST 变换依赖 `ast.unparse`（Python 3.9+）；Python 3.8 只能用门禁文本插入。
13. wheel 路线是“逐文件加载器混淆”，不是把整个包编译成原生代码；动态 import 需显式加入打包参数。它不支持 `--rt c`、许可证/有效期/绑定/外部密钥/外部时间/anti-VM/anti-dump/private/restrict/assert-import，CLI 会明确拒绝，而不是静默忽略。
14. **Python 3.8–3.15 已回归，3.16+ 未测试**：C-VM 声明仍停在 3.11–3.14（3.15 走 Py-VM 兜底）；free-threaded 3.13t/3.14t 是实验腿，过测前 `apelock doctor` 一律标“未测试（不声明支持）”。C 运行时仍需按目标 ABI 本机编译。完整的构建端版本 / 环境 / 安全证据 / CI 门禁边界见 [`docs/COMPATIBILITY.md` §7](docs/COMPATIBILITY.md)。
15. **Python 3.6/3.7 是源码级支持**：`dataclasses` 兼容层与 `run_proc` 已就位，兼容层的 3.6 fallback 路径被回归套件实测（屏蔽 stdlib `dataclasses` 的子进程测试），测试代码的 subprocess 参数已统一为 3.6 可用的 `stdout/stderr=PIPE` + `universal_newlines=True`，依赖 3.9+ `ast.unparse` 的用例已加版本门控 skip；CI `legacy-docker` 用 `python:3.6-slim` / `python:3.7-slim` 跑单文件 pack→运行冒烟（continue-on-error），但**仍没有全量回归和 C 运行时验证**；`doctor` 会把它标为“源码级（未进测试矩阵）”。
16. **`--rft-only` 是可逆改名，防读不防改**：产物为纯重命名源码（零加载器/零解码器/零门禁），只抬高阅读成本；想要不可逆保护请用完整加壳或 `native`。与加载器/门禁/变换类选项组合会**显式报错**（`native` / `package` 子命令直接拒绝 `--rft-only`）。构建端需要 3.9+（`ast.unparse`）。Java/C# 的 `--rft-only` 等价于"strings 关闭"的既有管线。
17. **模块级 native 拆分（`native --module` / `dir --native-modules`）依赖 Nuitka**，是**模块级**不可逆，不是函数级 BCC；模块本体**不带任何许可证/绑定门禁**（门禁应放在入口程序，由 pack/dir 加壳执行）；`dir` 集成要求 `--keep-names` 且拒绝 `__init__.py`；冒烟导入失败只告警不阻断（常见原因是兄弟模块未同时交付）。真实 Nuitka 端到端已在 3.9.13 + Nuitka 4.2.2 验证；未装 Nuitka 的环境由 doctor 标出。
18. `apelock doctor` 是只读环境探测，不代表目标机一定可运行；最终以构建自验证和实际回归为准。CI 矩阵见 `.github/workflows/ci.yml`，兼容性细节见 [`docs/COMPATIBILITY.md`](docs/COMPATIBILITY.md)。
19. **`merge` 是收纳，不是跨版本兼容**：它把"各构建端各自的 pack/dir 产物"组织成 `release/pyXY/...` 目录树并（可选）生成 `run.py` 分派器；每个 `pyXY/` 目录仍只能用同 minor（`--rt c` 时还须同 ABI）的解释器运行——marshal 限制原地保留。`run.py` 不是安全边界（它运行的是已保护产物），仅便利分发；无 manifest 的输入目录按目录名 best-effort 猜测构建版本，猜不出即跳过。`--rft-only` 产物（与解释器无关）进 `any/` 并被分派器优先使用。合并时不含 `apelock_runtime/`：`--rt c` 产物需自行把对应 ABI 的 `apelock_runtime/` 放入相应版本目录。
20. **`--dyn` 缩小明文窗口，不是消除明文**：函数明文 code 在调用瞬间仍完整存在于内存（strict 的"用后擦除"非真重加密，密钥同驻内存）；运行端 Python 层的派生/校验逻辑与整包版同源，`--rt c` + 新版 C 运行时可把调度下沉到原生层。
21. **`--vm` 是"提高逆向成本"而非不可逆**：随机化 ISA 的解释器本身随产物分发，逆向者可分析解释器还原语义；Python 栈机慢 50–100×，仅 3.12/3.13 构建端可用，白名单外函数自动回退 dyn 条目。
22. **多机绑定与周期验权的边界**：许可证 machine_fp 逗号分隔多指纹仅 Python 加载器/构建端门禁支持，C 运行时仍按单指纹等值比较（多机绑定请走 `--rt py`，或为每台机器单独签发）；`--lic-check-interval` 是守护线程软防护——能检测许可证文件被更换和时钟推进过期，但进程被强杀/调试器接管时不受其约束，硬约束仍由启动时门禁与 C 运行时承担。
22b. **加载器纯 Python 验签的边界（v1.3.1 修复后）**：`--rt py --license` 产物在无 cryptography 的机器上走内嵌纯 Python Ed25519 验签（RFC 8032 向量回归保障）；它不做常时化硬化，验签路径存在理论上的时序侧信道，高对抗场景请用 `--rt c`（C 实现经独立差分）或 apebox。
23. **明确不对齐（平台/版本对齐决策，v1.11.73）**：①**预编译运行时 wheel 不做**（供应链零依赖是刻意选择，替代为 Release 附件 + `runtime-pack` + 目标机 `build-runtime`）；②**PyArmor 8/7 的宽架构硬保护不做**（mips/ppc64le/riscv64/loongarch64/android/alpine/freebsd——源码级 `--rt py` 本就可用，硬保护按目标机个案支持）；③**JIT / Themida 不做**（闭源商业壳/需随包分发解释器，见 COMPARISON §六）。三条都不是遗漏，详见 `docs/COMPARISON_PYARMOR.md` §十 P2 与 `docs/COMPATIBILITY.md` 的 C-VM 成本评估。
24. **macOS 架构须靠 sidecar**：Darwin 扩展名不带 x86_64/arm64，`build-runtime` 写 `apelockrt.platform.json` 后 `--platform darwin.arm64` 才能区分；旧运行时无标注时请写 `--platform darwin`，写具体架构会 fail-closed，不猜。`apelock list-platforms` 列出全部可识别名。

## 六、项目结构

```
apelock/                 （当前版本 1.11.92，与 pyproject.toml version、packer.VERSION、__init__.__version__ 保持一致）
├── apelock/
│   ├── cli.py           # 命令行（pack/dir/native/package/harden/doctor/gui/...）
│   ├── core.py          # 引擎编排（Python 字节码 / Java·C# 源码分派）
│   ├── packer.py        # PRF/AES 加壳 + Python 加载器生成
│   ├── rt.py            # C 运行时编排：build-runtime / 密钥派生 / 存根生成
│   ├── native.py        # Nuitka 整脚本原生编译（门禁 + AST 合并）
│   ├── package.py       # PyInstaller / Nuitka / launcher / wheel 一步打包
│   ├── harden.py        # Java/C# 编译后加固（ProGuard/R8/ConfuserEx）
│   ├── doctor.py        # 环境自检 / 版本矩阵 / 工具探测
│   ├── license.py       # Ed25519 密钥/签发(v3)/验签 + 许可证门禁
│   ├── fingerprint.py   # base/disk/ip/domain 组合指纹
│   ├── timecheck.py     # system/NTP/HTTP 时间源
│   ├── flatten.py       # 函数级控制流平坦化
│   ├── assertions.py    # --assert-call / --assert-import
│   ├── symtab.py        # 项目级 RFT（模块/方法/属性/__all__/* 导入）
│   ├── transforms.py    # docstring 剥离 / 字符串加密 / 过滤器
│   ├── rename.py        # Python 保守本地变量重命名
│   ├── dynenc.py        # v0.7 函数级动态加解密（--dyn）
│   ├── vmenc.py         # v0.9 VMC 编码端（字节码 → 随机化 ISA）
│   ├── vmrun.py         # v0.9 VM 栈机解释器（单一事实来源）
│   ├── assets.py        # APE-Asset 资源加密容器
│   ├── aiwm.py          # v1.1 AI 输出水印（numpy 可选）
│   ├── webui.py         # v1.0 本地 WebUI（127.0.0.1）
│   ├── manifest.py      # 构建产物清单（apelock_manifest.json）与 merge 数据契约
│   ├── hooks.py         # apelock.json pre_build/post_build 钩子
│   ├── gui.py           # 极简 Tkinter GUI
│   ├── verify.py        # 构建自验证（Python / javac / Roslyn）
│   └── langs/           # Java / C# 源码级后端
├── tests/
│   ├── test_multilang.py     # Python/Java/C# 回归
│   ├── test_py38_compat.py   # 3.8 兼容
│   ├── test_v060.py          # P0/P1 回归（RFT/平坦化/断言/许可证/原生/打包）
│   ├── test_p2.py            # P2 回归（版本矩阵 / doctor / harden）
│   ├── test_v11.py           # v0.7–v1.1 回归（dyn/vm/assets/webui/aiwm）
│   ├── test_cli_extra.py     # CLI 补充（genkeys/sign/fingerprint/hooks/NTP）
│   ├── test_ast_compat.py    # 3.6–3.14 双代 AST 兼容层
│   ├── test_trace.py         # trace / 门禁矩阵
│   ├── test_rft_only.py      # rft-only 纯重命名
│   ├── test_native_modules.py# native --module 拆分
│   ├── test_jobs.py          # 并行构建
│   └── test_merge.py         # merge / manifest / 多解释器分派
│   ├── slow_modules.txt      # 慢测清单：test_fast.py 默认跳过（工具链/纯耗时）
│   └── smoke_modules.txt     # 冒烟清单：test_fast.py --smoke 只跑这组
├── scripts/
│   ├── test_fast.py          # 分层跑回归：冒烟 ~20s / 快速层 ~4min / --all 全量
│   ├── git_sync.py           # 绕开 .git 写保护的 fetch/push/commit（见文件头注释）
│   ├── check_secrets.py      # 机密扫描（CI lint 门禁，支持 # noqa: secret）
│   ├── verify_ruff.py        # ruff 汇总检查（默认扫 apelock/）
│   ├── audit_round46_report.py   # 历史审计缺口报告（归档脚本，纯文本输出）
│   └── deploy_deployment_report.py # 部署流程输出（归档脚本，纯文本输出）
├── docs/
│   ├── COMPATIBILITY.md # Python/Java/C# 兼容性矩阵与 doctor 说明
│   ├── BENCHMARKS.md    # 构建/启动基准说明
│   ├── V07_函数级动态加密设计.md
│   ├── V09_VMC设计.md
│   └── V11_Windows矩阵.md # 跨平台运行时矩阵操作指引
├── benchmarks/
│   └── benchmark.py     # 构建耗时 / 启动耗时 / 产物体积
├── .github/workflows/ci.yml  # Python 3.8–3.15 CI 矩阵（3.13t/3.14t 实验腿）
├── apelock/runtime_src/
│   └── apelockrt.c      # C 运行时源码（随包分发，pip 安装后 build-runtime 开箱即用）
├── build_exe.bat        # 工具本体 Nuitka 编译（Windows）
├── build_runtime.bat    # C 运行时一键编译（Windows，MSVC）
├── LICENSE              # MIT
└── dist/                # wheel + 验证用二进制
```

## 七、CI / 钩子 / GUI

### CI 模式

```bat
apelock pack app.py -o out.py --ci --seed 1
```

- `--ci` 不改变保护语义，只追加一行 JSON 摘要，便于流水线解析。
- 构建失败返回非 0；`--quiet` 可进一步减少人类可读输出。
- 推荐在 CI 中固定 `--seed` 以便复现问题；生产构建不要固定 seed。
- 构建前跑 `apelock doctor --json` 可提前发现 Python/C 运行时 ABI/工具链不匹配。
- Java/C# 流水线可用 `apelock harden --config-only` 先生成 ProGuard/R8/ConfuserEx 配置，再交给安装了工具的构建阶段执行。

### apelock.json 钩子

在项目根或当前目录放 `apelock.json`：

```json
{
  "pre_build": ["python tools/gen_version.py"],
  "post_build": ["python tools/upload_artifacts.py"]
}
```

`pack` / `dir` 会在构建前后执行；失败即中止。`--no-hooks` 可禁用，`--config` 可指定文件。复杂扩展请直接调用 `apelock.core.obfuscate_source`。

### trace 报告（HTML）

```bat
apelock pack app.py --trace
apelock trace-html apelock.trace.log -o report.html
```

`trace-html` 把 `--trace` 日志转成单页 HTML：变换统计、VM 归属（C-VM/Py-VM/回退）、
排除项与警告。旧入口 `python scripts/trace_html.py ...` 保留为兼容 shim。

### KMS / salt 来源

构建端默认读 `apelock_runtime/salt.bin`；CI/容器可用环境变量切换来源，
命令行无需改动：

```bat
set APELOCK_KMS_BACKEND=env
set APELOCK_SALT_HEX=<64 位 hex>
apelock pack app.py --rt c -o out.py

apelock kms   :: 打印当前后端 + 盐指纹（不输出盐本身）
```

支持 `file`（默认）/ `env` / `http` / `vault` / `模块.类` 自定义插件；
HTTP 字段约定与 Vault KV v2 快捷方式见 `apelock/kms.py` 顶部注释。
显式 `--salt PATH` 始终优先于 KMS 后端。轮换与泄露应急见
[`docs/SALT_ROTATION.md`](docs/SALT_ROTATION.md)。

### GUI

```bat
apelock gui
```

只包装单文件 Python 的常用流程（字符串/本地重命名/平坦化/断言/许可证/有效期/绑定）；批量、RFT、打包仍建议用 CLI。

### 许可体系（v1.11.78）

五种形态共用一套底座：**Ed25519 签名许可证 + 机器指纹绑定**，签发端持私钥、
运行端只嵌公钥。详见 [`docs/LICENSE_SYSTEM.md`](docs/LICENSE_SYSTEM.md)。

```bat
:: 无云许可：三个文本文件走完，全程不联网（nonce 绑定防挪用）
apelock license request -o req.txt
apelock license sign-req req.txt --key keys\private.pem --id L-1 ^
    --expiry 2027-12-31 --features "seats=5,grace=7,ai" -o L-1.lic
apelock license install L-1.lic --request req.txt --pubkey keys\public.pem

:: 软许可策略：kind/seats/grace/interval/功能授权
apelock license inspect L-1.lic --pubkey keys\public.pem [--json]
apelock license verify  L-1.lic --pubkey keys\public.pem

:: 硬件锁：U 盘签名令牌 / 厂商 SDK 桥 / PKCS#11
apelock license dongle provision --key keys\private.pem --dest E:\ --serial AC0001
apelock license dongle probe --spec file:E:\ --pubkey keys\public.pem
apelock license verify L-2.lic --pubkey keys\public.pem --dongle file:E:\

:: 私有化授权中心：密钥/令牌/TLS/交付资产一条命令
apelock license center init   --dir /opt/apelock-center --product APP
apelock license center assets --dir /opt/apelock-center
apelock license center serve  --dir /opt/apelock-center

:: APM 运营闭环：埋点 → spool → 上报 → 闭环报表
apelock license usage record --event start --license-id L-1 --spool ./spool
apelock license usage flush  --server https://license.example.com --token <client>
apelock license usage apm    --dir /opt/apelock-center

:: 硬件密钥根：绑本机 TPM EK / DPAPI / Keychain，密钥可密封进 TPM
apelock license hwroot probe
apelock license hwroot seal   --in app_seed.bin -o seed.sealed.json
apelock license hwroot unseal seed.sealed.json -o app_seed.bin
apelock license verify L-3.lic --pubkey keys\public.pem --dongle hwroot
```

**边界**：`seats` 是签发/校验期的声明式约束（绑定指纹数 ≤ 席位），不是
运行期分布式计数；`file` 硬件锁是**移动介质绑定**（令牌可复制，靠卷序列号
防换盘），要真正防复制需接 `cmd`/`pkcs11` 的真实加密狗；`hwroot` 防的是
「拷到另一台机器」，不是「同一台机器上的管理员/root」，也没有 CC/EAL 认证；
v1.11.81 起可按许可证 PCR/akhash 策略验 TPM quote（swtpm 覆盖协议，实机另验），
macOS SE 只走自带 helper 协议、**不内置**；授权中心是单进程 SQLite/JSONL 实现，
多副本 HA 不在范围；APM 埋点只采 8 个字段（指纹加盐哈希），**不参与授权判定**；
Java/.NET 的 BCE/VME/IL 虚拟化走 `apelock bcprotect` 外接用户自备工具，
ApeLock 不自带虚拟化能力，也不分发外部工具、许可证或运行时 agent。

## 八、版本史

- **v1.11.92**（2026-12-31）：**公开分发收口为客户端/打包工具**——在线证书签发/验证服务、
  打包中心 Web UI、Service Host 等服务端代码不再随 PyPI 包分发，改由私有服务端
  独立部署；`licserver` / `center` / `webui` / `service` / `license server` 等
  命令给出明确降级提示，核心打包与本地验签命令在缺少 Host 时自动进程内执行。
  授权同步改为双轨（非商业免费 / 商业付费，见 `LICENSE`）。

> 注：下列历史条目中提及的 `MIT LICENSE` 仅描述当时（2026-12-31 前）的授权；
> 当前授权见文首说明与 [LICENSE](LICENSE)。

- **重构 S8 收口（v1.11.91，2026-12-19）**：**V2 迁移与发布收口**——新增
  `docs/MIGRATION_GUIDE.md`（42 旧命令→8 核心命令映射、ApeBox 5 命令、
  配置/产物兼容、回滚开关矩阵、弃用时间表与升级检查单）；`docs/APEBOX_USAGE.md`
  重写为 V2 五命令 + 隐藏兼容命令参考；`docs/COMPATIBILITY.md` §7.6 记录
  弃用时间表与 S8.1 门禁边界；`docs/CLAIMS.md` 增补 C-19（V2 兼容与回滚
  开关）/C-20（LIC4+KRL 边界）声明；新增 `scripts/rollout_rollback_drill.py`
  演练（默认 v4 签发 → `--lic-version 3` 回退 → 旧别名提示/静默 →
  `project migrate --dry-run`）；修复 `apebox --help`/`-h`/`help` 先报用法
  再报未知子命令（现退出码 0）；新增 `tests/test_s8_release_gate.py`。
  ruff/cargo-clippy 本机未安装且无网络，需在 CI 复跑（`apebox-build.yml`
  已锁定 clippy 硬门禁）；快速层 1502 项中 5 失败 + 1 错误均为环境基线
  （`apelockrt.pyd` 未用 MSVC 重建 ×5、CPython 3.10 无 `tomllib` ×1），
  详见 `docs/COMPATIBILITY.md` §7.6。
- **v1.11.91**（2026-12-18）：**代码体检修复**——票据服务空授权名单改为
  fail-closed；补齐按 sid 撤销与服务端 nonce 唯一性登记，验签侧强制 nonce
  存在；审计写失败改为可见；`cryptography` 缺失时 Rust 运行时测试安全跳过；
  Windows launcher 的 shell 参数做危险字符校验；新增「文档/测试版本不得
  领先版本文件」门禁。同步完成 `packaging/server.py` 拆分（6774→399 行）：
  handler/audit/tenant/build/release/commercial/ops 按职责迁入 `center_*.py`，
  server 保留全局状态与兼容 re-export，测试 monkeypatch 语义不变。
  **已知边界收口**：测试代码的 subprocess 参数统一为 3.6 可用的
  `stdout/stderr=PIPE` + `universal_newlines=True`，依赖 3.9+ `ast.unparse`
  的用例（`test_v1117` L2、BCC、MCU、`--rft-only`、注解剥离等）全部加版本
  门控，BCC/MCU/`--rft-only` 在无 `ast.unparse` 的构建端显式报错；
  `apebox-build.yml` 的 `cargo clippy --release -- -D warnings` 从 `|| true`
  改为硬门禁（修掉 apebox-core / apebox-cli 的 clippy 告警后通过）；
  `docs/COMPATIBILITY.md` 新增 §7 已知边界（构建端版本 / 环境 / 安全证据 /
  CI 门禁），如实列明信创 untested、C-VM 停在 3.14、free-threading 实验腿、
  TPM 仅 swtpm 覆盖、无第三方审计、授权中心单进程、fuzz crypto/vm ASAN
  仍为 continue-on-error 等边界；补齐缺 cryptography 门控的存量用例。
- **v1.11.89**（2026-12-16）：**3.8–3.14 全矩阵测试收口**——用 7 个解释器
  （3.8.9-32 / 3.9 / 3.10 / 3.11 / 3.12 / 3.13 / 3.14rc1）跑完整 pytest，
  修掉与 v1.11.87/88 无关但会长期污染信号的存量缺陷：①英文文案缺 8 个
  `nav.portal_*` 键（英文门户导航回退成键名），补齐后 `catalogs_have_same_keys`
  转绿；②清理 10 处存量 ruff 问题（`bcprotect`/`build_profile`/
  `hwroot_attest`/`adminconsole`/`portal`，外加 `scripts/fuzz`），`TestRuffClean`
  与 CI 的 `ruff check apelock tests benchmarks scripts` 同时转绿；③上传
  清理用例的 `FakeUploads.payload_path` 补 `owner` 形参，跟上 server 现签名；
  ④`test_v11162` 的 CALL 布局断言按版本分支：3.12 及以前是
  `[NULL, callable, args]`，3.13 起反转，3.14 又改名为 `LOAD_FAST_BORROW`；
  ⑤`test_v11163` 的伪指令门槛由 3.13 修正为 3.12（3.12 的 opmap 已有
  256–266，3.13 才把 `LOAD_CLOSURE` 提到 258）；⑥干净克隆没有
  `apelock_runtime/salt.bin` 时 `test_v11115` 会在**收集期**抛
  `FileNotFoundError` 中断整条 pytest，改为跳过；⑦`test_v11178_webui_portal.py`
  写的是 Flask 风格 `client` 夹具，而 server 是 stdlib `http.server`，该模块
  从未真正执行过，且 unittest 主矩阵没装 pytest 时 `import pytest` 会让
  `discover` 直接失败——现改为 pytest 可选 + 显式 skip，不再用 23 个
  “fixture 不存在”淹没真实回归；⑧`hwroot_attest` 的
  `str.removeprefix`（3.9+）改为 `startswith` 切片，3.8 上 `checkquote`
  解析不再 `AttributeError`；⑨`test_v11163` 的“空运行时”断言在
  `got=""` 时被 `got or empty` 误判，改为仅在有值时才比较；
  ⑩`test_v1151` 的续期用例改为自造临时私钥并还原 `_keys_dir`，
  不再依赖别的用例是否在仓库根留下 `keys/`。边界不变：3.8 上
  `--dyn`/BCC/native 仍按设计 fail-closed（需 3.9+ 的 `ast.unparse`），
  这些用例尚未加版本门控，故 3.8 腿仍有预期失败；本机也没有 3.8 的
  C 运行时产物，`--rt c` 用例只能记为环境未覆盖。两者都不计为
  v1.11.87/88 的回归。
- **v1.11.88**（2026-12-15）：**3.6 上 CLI 起不来的兼容修复**——`add_subparsers`
  的 `required` 关键字 3.7 才加入，此前 8 处直接传参，Python 3.6 会在**构建
  解析器时** `TypeError`，任何子命令（含 v1.11.87 的 `manifest`）都跑不了；
  Docker 冒烟只调 API，CI 一直未暴露。现统一走 `compat.subparsers()`（创建后
  设 `action.required`，bpo-26510 官方 workaround）：3.7+ 行为与错误文案不变，
  3.6 仅在“缺子命令”时文案退回 `too few arguments`。新增
  `tests/test_v1188_cli_py36_compat.py` 防复发（含 CLI 目录的 3.6 语法门禁）。
  边界不变：3.6/3.7 仍是源码级支持；个别子命令路径上的 3.7+/3.9+ 调用
  （`cython_tool`/`launcher` 的 `capture_output`、`hwroot_attest` 的
  `removeprefix`）仍需按子命令单独收口，不代表 3.6 全功能已实测。
- **v1.11.87**（2026-12-15）：**构建清单签名 + 密钥防误覆盖（借鉴 PythonProtect V1.0）**
  ——①`apelock manifest sign DIR --key private.pem` 用 Ed25519 给
  `apelock_manifest.json` 写 detached `apelock_manifest.sig`（规范 JSON 字节 +
  摘要 + build_id）；`apelock manifest verify DIR --pubkey public.pem` 验签并
  逐文件重算 SHA-256，缺失/哈希不符逐条列出；带 `.sig` 未给公钥时
  **fail-closed**，未签名清单仍可只核哈希。`lock`/`dir`/`native --module`
  此前只有无签名清单，中间人可同时替换产物与清单——本项补齐交付侧核对。
  ②`genkeys` 默认**拒绝覆盖**已有 `private.pem`/`public.pem`（对标
  PythonProtect keygen），必须显式 `--force` 才轮换，避免误操作让已发许可证
  与产物内嵌公钥全部失效；`deliver` 仅在密钥缺失时调用，行为不变。
  ③`pack -o <输入源文件>` 与 `dir -d <源目录>` 现在直接拒绝（退出码 2），
  不再静默把加载器/混淆结果写回原文件覆盖源码（对标 PythonProtect
  `build_protected.py` 的输出隔离检查）；默认的 `<srcdir>/locked` 不受影响。
  边界不变：签名只防替换/改写，不防掌握私钥者伪造；运行期门禁仍在入口
  加载器；清单验签是发布/交付工具，不是新的信任根。
- **v1.11.86**（2026-12-13）：**P9 保护表可见性**——新增 `LIST` IOCTL
  （`0x80002010`，定长 2064B，只读遍历 128 槽保护表）：`apebox guard status`
  逐条显示 PID/owner/flags，`apebox doctor` 汇总显示当前受保护 PID。
  旧驱动未声明 `CAP_LIST` 时显示“列表不可用”，不影响 PROTECT/UNPROTECT；
  协议 v1 与 build 2 保持兼容，边界不变。
- **v1.11.85**（2026-12-13）：**P9 启动竞态收口**——Windows 驱动可用时，
  `apebox run` 以 `CREATE_SUSPENDED` 创建入口进程，完成 `guard::protect`
  后再用 Toolhelp32 `ResumeThread` 恢复主线程，Python 不会在登记前执行；
  恢复失败立即终止进程，避免永久挂起。`--trace` 新增 `guard_resumed_threads`。
  其余边界不变：管理员/内核/DMA 仍不在防御范围。
- **v1.11.84**（2026-12-16）：**MCP Connector P4 增强**——①**G-3 协议协商**：
  `initialize` 在支持集合（2024-10-07/2024-11-05/2025-03-26/2025-06-18）内
  回显客户端 `protocolVersion`，未知版本回退默认，提升 WorkBuddy 实机握手兼容性；
  ②**G-5 stdio 健壮性**：单行 1MiB 上限 + 请求级异常隔离，畸形输入不中断会话；
  ③**三种 connector 形态**：`deploy/workbuddy-connector/` 统一源（轻壳/中心代理 token 授权/
  离线版），离线版由 `scripts/build_offline_connector.py` 生成（`--slim` 2.6MB / `--full` 含
  AGPL Nuitka），`--center` 支持离线+中心组合。13 工具契约不变。
- **v1.11.84**（2026-12-12）：**P9 可选 Windows 伴生内核守卫（路径 B）**——
  新增 `apebox guard status|install|uninstall` 与 `apebox run --guard=auto|require|off`：
  用户在 Windows 上另行安装并签名 `ApeBoxGuard.sys` 后，驱动对已登记 PID 剥
  `PROCESS_VM_READ/WRITE/OPERATION` 与线程上下文/挂起权限，收窄“许可证持有者、
  非管理员用户自行 dump”的路径；未安装时 `auto` 静默退回 P7，`require` 拒启。
  边界：**可选、独立签名、非核心依赖**，仅 Windows；只保护登记入口 PID；
  管理员可停驱动/重启绕过；不防内核/DMA/hypervisor；子进程默认不保护；
  `spawn → protect` 有极短竞态窗口；不承诺绝对不可转储。
  协议与客户端：`apebox/guard/windows/`、`apebox/crates/apebox-core/src/guard.rs`；
  说明见 `docs/KERNEL_GUARD_WINDOWS.md`，口径见 `CLAIMS.md` C-18 / X-14。
- **v1.11.83**（2026-12-12）：**P8 字节码级外接加固闭环**——新增
  `apelock bcprotect`：按 Virbox 官方 CLI 口径生成 Java BCE / Java VME /
  .NET IL 虚拟化构建计划，执行外部工具、校验产物并写脱敏证据 JSON；
  密码不落盘，工具返回 0 但无产物时拒绝记成功。P3 自研 No-Go 不变。
- **v1.11.82**（2026-12-11）：**P7 用户态防脱壳加固（成本级收窄，非内核级）**——
  ApeBox 新增三块：①**解密页防 dump**：`VerifiedBundle.files` 改由 `SecretBuf`
  持有，Unix 对所在页 `madvise(MADV_DONTDUMP)`、Windows `VirtualProtect(PAGE_NOCACHE)`，
  `Drop` 时 volatile 覆写清零；②**内存自校验**：`apebox run` 在入口进程启动前
  对关键函数前 16 字节与导入符号地址建基线，RASP 周期复检，变化即终止；
  ③**注入面检测**：Linux `/proc/self/maps`、macOS dyld、Windows
  `EnumProcessModules` 与已知 dump/插桩工具黑名单比对，命中拒启。
  共用 `--no-anti-debug` 开关，`doctor` 与 `--trace` 可观测。
  边界：**不是内核级防脱壳**——同权限 root/管理员仍可读进程内存，黑名单可绕过，
  只覆盖登记函数/符号，Windows 无按页禁 dump 开关；**防脱壳内存镜像转储未覆盖**，
  C15（第三方审计）仍 ❌ 不变。详见 `docs/ANTI_UNPACK_HARDENING.md`。
- **v1.11.81**（2026-12-10）：**Virbox 对齐 P2–P5 收口**——①**P2 硬件根**：新增 TPM2 `attest/verify_quote`（PCR + AK 指纹 + nonce 防重放，许可证 `features` 新增 `pcr`/`akhash` 保留键）、三级密钥派生 `hwroot derive`、外部 Secure Enclave helper 协议；hwroot CLI 增 `attest/verify/derive/helper`；CI 用 swtpm 跑通验签与篡改拒绝（缺模拟器明确 SKIP）。②**P3 决策门**：Java DS 原型可运行（`apelock ds pack`，JDK 实测 +72ms 冷启动），附可复现绕过演示与 Go/No-Go 备忘录——**自研字节码级保护 No-Go，生产继续外接专业工具**。③**P4 可审计性**：fuzz 扩至 hwroot 参数、SSE/租户鉴权与 lic_parse（固定 seed，4000 轮 ≈3 万次调用），鉴权抽成可测纯函数；审计仍未委托、C15 不变。④**P5**：opt-in `--profile` 记录 ApeLock **构建进程自身**的函数计数/耗时，WebUI 本地图表复用阶段组件；代表性构建开销 +4.8%，纯 Python 密集 worst case +568% 已披露。边界：不内置 Secure Enclave、不做被保护代码函数级 profile、不声称第三方审计结论。
- **v1.11.80**（2026-12-10）：**Virbox 对齐 P0/P1 落地**——①**P0 口径门禁**：`scripts/claims_gate.py` 以 `docs/CLAIMS.md` 为唯一白名单源扫描 `docs/` 与 `README.md`，只拦第一人称能力声明、放行「Virbox 有内核级防护」这类竞品描述，CI 已接入；版本四处一致性进入 smoke（`test_release_consistency`）。②**P1 授权运营平台化**：新增 `license_store.py`（SQLite 默认 + JSONL 兼容导出/导入，tenants/licenses/events/revocations/usage/audit_chain 六表，WAL 聚合）、`license_stream.py`（租户级 SSE 事件总线）；`licserver` 新增 `GET /api/stream` 与 `/ui/apm` 看板（EventSource 订阅取代轮询）、租户隔离（跨租户 403）、按租户限流、事件推送；`license center` 增加 `rotate-token`、`backup`、`restore`，`status` 默认校验证书（调试用 `--insecure`）。1 万许可证 `/api/stats` 实测 p95 **83 ms**（`benchmarks/license_center_bench.py`）。③同时修复 `native --smoke` 产物路径判定（standalone 编译成功却 rc=1）。边界：仍是单进程中心，SQLite 的多进程 HA / 审计机构报告不在本版范围。
- **v1.11.79**（2026-12-10）：**macOS 反调试补齐 + 硬件密钥根 + 审计准备度**——
  ①**先纠正一处文档事实**：`antidebug.rs` 的 macOS 分支自 v1.11.75 起已实现
  （`sysctl(KERN_PROC_PID)` 读 `P_TRACED`），并非空实现；本轮补的是它真正缺的
  三块：**附加前加固** `harden()`（macOS `PT_DENY_ATTACH` / Linux
  `PR_SET_DUMPABLE=0` / Windows `NtSetInformationThread(HideFromDebugger)`，
  `apebox run` 在未给 `--no-anti-debug` 时调用一次）、**macOS 反 VM**
  （`hw.model` + `kern.hv_vmm_present`，此前直接落 `_ => false`）、**CI 实机
  验证**（三平台 `apebox doctor --harden` + `pflag_traced`/`model_is_vm` 纯函数
  单测——位偏移写错是这类代码最常见的缺陷，不能只靠「编译通过」）。②**硬件
  密钥根**：新增 `apelock/hwroot.py`——TPM 2.0（`tpm2-tools`，EK 公钥哈希做
  硬件身份，seal/unseal 让密钥材料留在 TPM）、Windows DPAPI（机器作用域）、
  macOS Keychain；`apelock license hwroot {probe,id,seal,unseal}` 与
  `--dongle hwroot[:tpm2|dpapi|keychain]` 打通许可绑定。**不可用时明确报错，
  绝不静默降级成明文文件**；密封块校验 `provider/context/hwid`，换机即拒。
  ③**审计准备度**：新增 `scripts/audit_bundle.py`（SBOM + 逐文件哈希 + 文档
  快照 + `--verify` 复核 + CI artifact）、`docs/AUDIT_READINESS.md`（范围/流程/
  选型/验收/客户问答）与 `docs/CLAIMS.md`（可用/禁止表述登记表，禁止把自评估
  说成审计）。**第三方审计仍未进行**——这只能靠委托，不能靠代码补。
- **v1.11.78**（2026-12-10）：**许可体系补全（无云 / 软许可 / 硬件锁 / 私有化授权中心 / APM）**——五项能力全部落在新模块，未继续膨胀巨型文件。①**无云许可**：`apelock/license_offline.py` 定义 `APELOCK-REQ1` 激活请求（带 `check=<sha256 前 32 位>` 自校验，转录损坏即拒），供应商 `sign_response` 把 `req=<nonce>` 写进许可证 `notes`，`install` 要求 nonce 与本地请求一致——**别人的证装不上**。②**软许可策略**：`apelock/license_policy.py` 把 v3 的 `features` 串解释成 `kind`（soft/dongle/node/floating）、`seats`（= 允许绑定的指纹个数上限）、`grace`、`interval`、功能授权；**许可证格式零变更**，老证照旧按 soft/1 席位解释。修掉一个真缺陷：纯数字的 dongle ID 会被整数化（前导零丢失 → 绑定校验被绕过），现保留字符串。③**硬件锁**：`apelock/dongle.py` 抽象 provider——`file:`（U 盘签名令牌 + 卷序列号，Windows 卷序列号 / Linux UUID / macOS Volume UUID）、`cmd:`（厂商 SDK CLI 桥，Sentinel/Rockey/Virbox 通用）、`pkcs11:`（经 pkcs11-tool，密钥不出卡）；`enforce()` 校验 `dongle=`/`dvol=`，未插狗/换狗/换盘一律拒绝。④**私有化授权中心**：`apelock/license_center.py` 一条命令生成密钥对、admin/client 双令牌、状态目录、吊销表、TLS 自签证书与 `center.json`，并输出 systemd / Dockerfile / docker-compose / nginx TLS / 交付 README 五件套；`licserver` 新增 `--tls-cert/--tls-key` 与 `/api/usage`、`/api/stats`。⑤**APM 闭环**：`apelock/telemetry.py` 白名单埋点（仅 8 字段，指纹加盐哈希 16 位，其余键一律丢弃）→ 本地 spool → `flush`（**成功才删**，失败保留）→ 中心 `usage.jsonl` → `license usage apm` 输出签发/续期/吊销/活跃/流失/功能采用/日趋势；`licclient.heartbeat` 增加重试与三态降级（网络不可达按宽限放行、**4xx 拒绝绝不放行**、默认带客户端本机指纹避免跨机误判）。CLI 新增 `apelock license {request,sign-req,install,inspect,verify,dongle,center,usage}`。新增 `tests/test_v11178_license_suite.py`（59 项，含 nonce 复用/篡改请求/错公钥/换狗/令牌脱敏/埋点白名单/离线 flush 保留等负路径）；ruff 零告警；体量预算 46842 → 49710（+2868，六个新模块逐项注明并冻结单文件上限）。

- **v1.11.77**（2026-12-10）：**打包中心 Web UI P1 + Java/C# 源码层增强**——
  Web UI：i18n 中英目录、静态资源托管、统一布局/导航、tenant_admin 租户隔离；
  Java/C#：`--clike-arith` 表达式 AST 整数混淆、`--clike-flatten` 保守
  if/else 链状态机、Dotfuscator 配置生成与 keep 规则单一真源；修复
  `pack -o` 无扩展名输出导致的自验证 `javac: invalid flag`。Java/C# 仍是
  源码级预处理，不是 BCE/VME。
- **v1.11.76**（2026-12-09）：**信创兼容性矩阵 P0**——`support_matrix`
  新增 6 个麒麟/统信目标（x86_64 + aarch64）与 not-planned 列表；新增
  `scripts/xinchuang_compat_check.py` 目标机自检（目标匹配 fail-closed、
  doctor / build-runtime / `pack --rt c` / 关键单测）；新增
  `.github/workflows/xinchuang-compat.yml` 自托管 runner 手动入口与报告归档。
  全部目标保持 `untested`，详见 docs/COMPATIBILITY.md §6。
- **v1.11.75**（2026-12-09）：**ApeBox 运行期防护对齐（P0/P1）**——
  P0：`verify`/`run` 接入 `--revoke-file`（显式文件不可读即硬失败，不再
  传空吊销表），macOS `debugger_present()` 改为 sysctl `KERN_PROC_PID`
  读 `kp_proc.p_flag & P_TRACED`（零第三方 crate），CLI 横幅已在上版对齐。
  P1：`pack --bind-license-id` 把许可证 ID 写进 ABX 清单并被 APEXSIG1
  覆盖，`verify`/`run` 对「绑定不一致 / 绑定但无许可证」fail-closed；
  `run` 增加 RASP-lite 监督线程（默认 2s，`--rasp-interval MS` 可调），
  周期复检容器、许可证门禁、受控目录文件与调试器，失败即杀进程组并擦除。
  实测：正常长跑不误杀，篡改受控文件后 100ms 内终止并写 trace。
  **边界**：仍是用户态，不等价 Virbox 内核级 RASP。Rust 测试 65+ 项通过。
- **v1.11.74**（2026-12-09）：**ApeBox GUI + 壳层性能可视化**——
  `apelock webui` 新增 ApeBox 面板（verify/info/run、许可证/公钥/密钥参数、
  受控运行选项），`/api/apebox` 调用本机 apebox 并回传 `--trace` 阶段数据，
  页面以横向条形图展示签名/容器校验/授权门禁/受控提取/资产解锁/子进程/
  擦除耗时与最近 20 次均值；CLI 侧新增零依赖 `--trace FILE`（默认输出不变，
  JSON 落盘且含失败原因），CLI 横幅版本与 Cargo 1.0.0 对齐。
  **边界**：只统计壳层阶段，不是被保护代码的函数级 profile（Virbox 的性能
  分析仍属代码层，不宣称对齐）。新增 `tests/test_apebox_gui_trace.py`；
  体量预算 45473 → 45586。
- **v1.11.73**（2026-12-09）：**平台 / Python 版本支持对齐 PyArmor，P0→P1→P2 顺序收口**。P0-1 新增 `apelock/support_matrix.py` 作为四层支持声明（source / c_runtime / c_vm / free_threading）的**单一真源**，`compat.python_support` 与 `doctor` 全部改为从它取数；P0-2 `targetplat` 接受 `os.arch` 标准名（`windows.x86_64` / `linux.aarch64` / `darwin.arm64` / `alpine.*` / `android.*`），32 位 x86 单独成词不再误命中 x86_64，`musl` 与 `gnu` 拆成互斥 ABI（原等价类会把 alpine 产物错配到 glibc），新增 `apelock list-platforms [--json] [--runtime-dir DIR]`；P0-3 Darwin `build-runtime` 写 `apelockrt.platform.json` sidecar，`--platform darwin.arm64` / `darwin.x86_64` 可区分双架构，无 sidecar 的旧运行时 fail-closed，`copy_runtime` 交付时还原 CPython 认得的规范名并裁剪 sidecar。P1：3.15 实验腿转正（CI 必需腿 + runtime-matrix），C-VM 明确停在 3.14、3.15 走 Py-VM 兜底，`scripts/check_vm_opcode_parity.py` 做 opcode 白名单不变量 + 原生/VM 差分，3.13t/3.14t 仅实验腿且矩阵恒为 `untested`；C-VM 扩 3.9/3.10 的成本评估与「保留兜底」决策写入 COMPATIBILITY。P2：三条不对齐边界（预编译 wheel / 宽架构硬保护 / JIT-Themida）写进 README、COMPATIBILITY、FEATURES、COMPARISON。新增 `tests/test_support_matrix.py`、`tests/test_free_threading.py`；体量预算 45132 → 45473（+341，新真源模块 118 行、targetplat +152、rt +36，逐项注明）。
- **v1.11.72**（2026-12-09）：**PyArmor 对标 backlog #9/#10 收口**——①**按模块脚本补丁**：新增 `apelock/modulehooks.py`，支持项目根 `.hooks/` 自动发现（或 `--hooks-dir DIR` / `APELOCK_HOOKS_DIR`）。`pkg/card.py` 匹配 `.hooks/pkg.card.py`（也认 `.hooks/pkg/card.py` 与 `.hooks/card.py`），`pkg/__init__.py` 另认 `.hooks/pkg.py`；钩子源码在 docstring / `__future__` 之后注入**对应模块**的模块体，加壳路线进 marshal、rft-only 路线进源码，与 `--runtime-patch` 共存且 hook 在前。语法错、future import、显式目录不存在、路径越界一律 fail-closed。pack/dir 均生效，native 路线显式拒绝。②**`dir --keep-names` 包级语义**：此前该开关只保留文件名；现在 `keep_names` 传入 symtab，`__all__` 导出名与包 `__init__.py` 的 re-export 名**不参与 RFT**（即使同时给 `--rft-all`，显式告警并保持 `--keep-names` 优先），外部 `from pkg import X` / `from pkg import *` 稳定。其余名字照常重命名。③新增 `tests/test_v11172_module_hooks_keep_names.py`（10 项：匹配/越界/future fail-closed/注入位置/只命中目标模块/打包后可运行/公开名稳定性）；快速层 79 模块 904 tests exit 0，ruff 零告警；体量预算 44912 → 45132（+220，新模块拆出并逐项注明）。
- **v1.11.71**（2026-12-09）：**VMware Ubuntu 22.04 真机验证收口**——本机 VMware Workstation 新建 Ubuntu 22.04.5 虚拟机（NAT、2 vCPU、60 GB、autoinstall 关自动更新），gcc 11.4 / Python 3.10.12。①**真实 gcc 编译**：`build-runtime` 产出 `apelockrt.cpython-310-x86_64-linux-gnu.so`（`file` 确认 x86-64 ELF、stripped），签名与冒烟全通过；`pack --format py --rt c --use-runtime` 端到端运行输出 `LINUX_E2E_OK`。②**arm64 路径**：`aarch64-linux-gnu-gcc` 交叉编译（用真实 x86_64 `pyconfig.h` 桥接缺的 arm64 头文件）产出 `file` 确认为 **ARM aarch64** 的 `.so`，`targetplat.select('linux-aarch64')` 命中、`linux-armv7` fail-closed，`pack --platform linux-aarch64` 成功裁剪到 1 个 ABI（宿主无法执行 ARM 二进制，验证到构建为止）。③**Linux 快速层 894 tests / 78 模块 / exit 0**（110 skip 均为 3.10 缺 `LOAD_FAST_LOAD_FAST` 等 opcode）。真机暴露并修掉三个跨平台缺陷：`_TempFile` 的 memfd/O_TMPFILE 路径 `_len` 未初始化（10 个资产/上传 ERROR）、`uploads._write_private` 直读 `os.O_BINARY`（6 个上传 ERROR）、`_proc_output` 在 POSIX 把 GBK 用 UTF-8+replace 解成乱码；测试侧修正 C-VM 用例在 3.10 的 skip 与 POSIX inode 复用断言。新增 `tests/test_v11171_linux_portability.py`（用 mock 模拟 Linux 分支，Windows 宿主同样可跑）；宿主快速层 78 模块 894 tests exit 0、ruff 零告警；体量预算 44901 → 44912（+11）。
- **v1.11.70**（2026-12-08）：**三个遗留问题全部收口（构建可用性 + bin 真机 E2E + gcc/arm64）**——①**构建永久挂死修复**：`run_proc` 的超时此前只 kill 直接子进程，Nuitka 派生的 cl.exe/link.exe 仍持有 stdout 管道，`communicate()` 等不到 EOF → **超时机制自己也会挂死**；现改为自管 Popen（POSIX 独立进程组 + `killpg`、Windows `taskkill /F /T`），杀树后带二次超时回收输出，新增 `fail_fast` 流式关键字（Nuitka 打 `FATAL:` 后**不退出**，实测 >15min 无输出，现在几秒内终止）。**「Windows SDK 缺失」是误判**：SDK 装着（10.0.26100.0），cl.exe 用探测到的 env 编译 rc=0；两层真因是 `native.build_native` 直接 `dict(os.environ)` **没调 `ensure_msvc_env()`**（`packbin` 一直调了，两条路径不一致），以及 `msvc_env` 只抓 INCLUDE/LIB/LIBPATH/PATH、**丢掉 `WindowsSDKVersion`**——Nuitka-Scons 的 `_detectWindowsSDK()` 读不到就打 WARNING 后卡在 C 编译。补上后真实 Nuitka 模块编译从 >15 分钟挂死变成 **22.9s 通过**。新增 `PackDiag.NO_COMPILER` 诊断码，失败信息直接给「装 VS Build Tools / `APELOCK_VCVARS` / apt install build-essential」建议；`APELOCK_BUILD_TIMEOUT` 可调上限。②**`--format bin` 真机 E2E 跑通并修掉三个只在真机暴露的缺陷**：onefile EXE 先报 exit 9「存根完整性校验失败」——Nuitka 把存根编成机器码，端机没有可读的 `__file__` 源文件；新增 `Options.no_self_bind` **只关自基线、不设 `freeze`**（避免连带把两层加壳降成单层）。再报 exit 4「运行时完整性校验失败」——Nuitka 把 `apelockrt.cp313-win_amd64.pyd` **改名成 `apelockrt.pyd`**（才能作为包内扩展 import），摘要表按原名索引；新增 `_apRtKey` 别名解析，只对 `apelockrt.<ext>` 开放、不放宽任意名匹配。`--no-onefile` 另报「编译成功但未找到 EXE」——Nuitka 的 `.dist` 目录按脚本 stem 命名、不受 `--output-filename` 影响，且 `--include-data-dir` 落在 `.dist` 而非 `--output-dir`；新增 `_find_bin_product` 并修正运行时落点。**最终 E2E**：onefile/standalone 两种形态都产出 EXE 且运行 rc=0、输出正确；`--runtime-name _apbin_7f3a` 后产物里 `apelock_runtime` 命中数为 0。完整性失败信息现在带定位路径 + 期望文件名。③**Linux gcc / arm64**：本机无 Linux 内核（Docker 引擎管道不存在、WSL 被安全策略拦、无 gcc/zig），无法做真机编译；改用**合成运行时 + 假 gcc** 跑通 `build_runtime` 的 gcc 分支（断言 `-O2`/`-fPIC`/`-shared`/`-fvisibility=hidden`/`-Wl,--strip-all`/`-ldl` 与 `.so` 落盘），并用真实 `targetplat.select` 验证 arm64/aarch64 等价类与缺失时 fail-closed；gcc 分支同样补了超时。**诚实边界**：Linux 真机编译仍未本地验证，待 CI 的 ubuntu/aarch64 腿。回归 `tests/test_v11170_build_reliability.py`（11 项，含一个 env-gated 真机 onefile E2E）；快速层 77 模块 889 tests exit 0，27 个慢测模块全绿，ruff 零告警；体量预算 44506 → 44901（+395，逐项注明理由）。
- **v1.11.69**（2026-12-08）：**PyArmor 第二轮盘点出的五个差距全部收口**——①**运行包名可改**（`--runtime-name NAME`，对齐 `package_name_format`）——固定 `apelock_runtime` 是最好用的指纹，一条 `grep -r` 就能确认保护器；现包名串起存根 import、`_apRtLocate`、`--include-data-dir`、manifest、deliver 落盘检查。校验为「合法标识符 + `find_spec` 不可解析」（避免与已装包撞名）；以 `_` 开头合法。**顺带修掉一个真实保护降级**：C 运行时自身完整性校验里写死 `PyImport_ImportModule("apelock_runtime.apelockrt")`，改名后必然 import 失败，而该段包在 `if (rt_mod)` 里 → **静默跳过自校验**（产物照跑，自校验没了）；改用 `self` 与包名解耦，E2E 后 `grep -rl apelock_runtime out/` 为空。②**时间源多源容错**（`--time-url`/`--time-server` 接受逗号分隔多值，对齐 `cfg nts`）——C 端把 `time_source_epoch` 拆成 `time_try_one()` + 外层多目标循环（`,`/`;`/`；` 均可、去重保序），单源失败只跳过、全失败才判验权失败；单源配置行为逐字节不变。这是**可用性**修复：单点挂掉 = 正常客户被锁在门外。③**插件 `post_runtime`/`post_key` 挂载点**——新增 `plugins.run_hook(hook, ...)`：插件没定义该属性就跳过、定义了抛异常就 fail-closed 让构建失败；`build-runtime` 在写完二进制后、**冒烟自测之前**调 `post_runtime`（签名失败可让构建直接失败而非产出跑不起来的包），`merge-lic` 在写完 `.lic` 后调 `post_key`。插件生命周期从 1 个挂载点补到 3 个。④**运行时 keyinfo API**——C 端新增 `keyinfo()`（`METH_NOARGS`，返回 `armed`/`expired`/`not_before`/`bind`/`fp_components`），并在 `PyInit_apelockrt` 里**注入 `builtins.apelock_keyinfo`**，让受保护代码不必知道运行包名（包名可能被改名）就能读回授权信息——对齐 PyArmor 把 `__pyarmor__` 注入内建的做法；注入失败吞异常，绝不让模块初始化整体失败。只返回授权**结论**，不返回密钥/盐/明文许可证。⑤**全局配置层**——新增 `~/.apelock/config.toml`（`APELOCK_GLOBAL_CONFIG` 改路径、`APELOCK_NO_GLOBAL_CONFIG=1` 关闭），`load_config` 在**原始 TOML 表级**合并（子表逐键覆盖，显式 `[]` 能清空继承来的列表，不被上层"粘住"），并记录 `_sources`；新增 `apelock config [--json]` 报告全局/项目/生效来源/合并结果。**重要更正**：§3.3 原判定「无按模块整体覆盖」是**误判**——`protect_config.matches(module_path, ...)` 一直支持按模块路径匹配，`[protect.dyn] match = ["pkg/*"]` 早就能做整模块覆盖；实际缺的只有全局层，已在文档更正留痕。**新发现并留档的可用性缺陷（未修）**：Nuitka 在缺 Windows SDK 时打 `FATAL: cannot locate suitable C compiler` 后**不退出**，`run_proc` 无超时 → 构建永久挂起且无输出（实测 >15 min），已列为 `docs/COMPARISON_PYARMOR.md` §八 #8「下一优先」。回归 `tests/test_v11169_five_gaps.py`（25 项，按差距分 5 类，行为级断言）；`tests/test_module_size.py` 预算按新增代码量上调并注明理由。快速层 76 模块全绿（878 tests），PERF-GATE C-VM 2.68× native。
- **v1.11.68**（2026-12-08）：**PyArmor 第二轮对比（补齐 `gen` 之外的面）**——上一轮只对齐了 `gen` 的 24 个选项，本轮补查**子命令**（`gen key`/`gen runtime`/`cfg`/`reg`）、**三层配置**（全局/项目/模块私有）、**插件生命周期**（`post_runtime`/`post_key`）、**按模块脚本补丁**、**运行时 keyinfo API**、**时间源多源容错**、**运行包命名**七个面，写进 `docs/COMPARISON_PYARMOR.md` §三。结论：`gen` 的参数表已不是差距所在，真正的差距在 `gen` 之外——按「价值÷成本」重排为 10 项 backlog（§八），其中两项本轮直接补齐：①**`--expiry .30`**——PyArmor 的 `-e` 文档只写了「数字=天数」和 `YYYY-MM-DD`，但它自己的示例用**点号前缀**（`pyarmor gen -e .30`、`gen runtime -e .10`），用户会照抄，而 ApeLock 此前把 `.30` 当日期解析失败直接报错；现支持 `30`/`+30`/`.30`/`30d` 四种相对写法。②**`vm-coverage --json [-o FILE]`**——此前只有人类可读表格，CI 想卡「C-VM 覆盖率」只能正则抓 stdout（易被告警行干扰）；现输出结构化结果（`counts`/`c_vm_ratio`/`functions`），CI 可一条 `json.load` 判阈值。**未做的三项按价值排序留档**：运行包名可改（固定 `apelock_runtime` 是最好用的指纹，一条 grep 即可确认保护器）、时间源多源容错（单点挂掉=正常客户被误锁，属可用性问题）、插件 `post_runtime`/`post_key` 挂载点。回归 `tests/test_v11168_pyarmor_round2.py`（10 项）。
- **v1.11.67**（2026-12-08）：**PyArmor 9 差距收口（`--platform` / `--expiry` 相对天数 / `dir --exclude`）+ 对标矩阵文档化**——本轮先按官方文档（`features.html` 表-1/2/4 与 `gen` 手册）把 PyArmor 9 的**八种脚本类型**和 **24 个 `gen` 选项**逐条落到本仓库的实际参数上，得出「✅ 等价/更强 15 项、⚠️ 近似但语义有别 6 项、❌ 不对齐 3 项」，写进新增的 `docs/COMPARISON_PYARMOR.md`（每行可回指源码文件），再补齐其中真正可补的三项：①**`--platform`**（新文件 `apelock/targetplat.py`）——对齐 PyArmor「选而不编译」的语义：按等价类归一平台名（`x64/amd64/x86_64`、`arm64/aarch64`、`win/windows`、`darwin/macos/osx`、`linux/manylinux/musl/gnu`），从 `runtime-pack` 合并好的运行时目录里**裁剪**出目标 ABI，目标缺失时 fail-closed 报 `PlatformMissing` 并给出可操作信息，**绝不**回退到构建机 ABI；同时剔除失去宿主的孤儿 `.sig`，且永不拷贝 `salt.bin`/`.bak`/`.pyc`。与 `--rt py`/`--rft-only` 互斥（无原生载荷可裁）。②**`--expiry` 相对天数**——`--expiry 30`/`+7d` 转 ISO 日期（对齐 `pyarmor gen -e 30`），并把非法日期（`2026-13-45`）的校验从**运行时**提前到**构建期**抛 `ValueError`。③**`dir --exclude`**——fnmatch 语义、可重复，同时匹配相对路径与 basename，目录额外试 `dir/` 形式，被排除目录计入跳过统计（早期实现静默跳过不计数）。另：`manifest.protection` 增记 `platform`；`--vm` 帮助文本从「仅 3.12 构建端」修正为「构建端 3.11–3.14」（陈旧文案）；`lock` 在 `--rt py` 降级时清空 `platform` 并显式说明。**不对齐项写入决策记录**：交叉编译（需分发预编译二进制矩阵，与零依赖冲突）、`--enable jit`（`--jit` 保持诚实占位）、`--enable-themida`（商业闭源壳）、8 平台 × 多架构宽度。回归 `tests/test_v11167_pyarmor_parity.py`（22 项）。
- **v1.11.66**（2026-12-08）：**C-VM 未绑定局部变量语义 + 降级策略一致性 + 两处诊断**——①C-VM 的 `LOAD_FAST`/`LOAD_FAST_LOAD_FAST`/`STORE_FAST_LOAD_FAST`（以及 3.14 的 `LOAD_FAST_BORROW*`）在局部槽为 NULL 时压 `Py_None`，而 CPython 与 Py-VM 都抛 `UnboundLocalError`。3.12+ 编译器对「可能未绑定」的读发 `LOAD_FAST_CHECK`（C 端本来就抛错），所以本地全绿；但 **3.11 没有 `LOAD_FAST_CHECK`**，`def f(c):\n    if c:\n        x = 1\n    return x` 这类函数在 3.11 上 C-VM 返回 `None`、Py-VM 抛异常——同一份产物两种行为。现统一为抛 `UnboundLocalError`（走异常表 unwind，用户 `except UnboundLocalError` 仍可捕获）；同一批还把 `DELETE_FAST` 对齐——`del x` 删未绑定局部变量时 CPython 抛错，两个 VM 此前都静默放过（`def f():\n    del x` 在 CPython 报错、在 VM 返回 1）。②`probe_runtime` 的 gate 因子此前是 `build_cstub` 默认值的**手抄副本**，正是 v1.11.65 静默降级事故的成因未除根；改为从函数签名推导（`_stub_default_gate_cfg`），存根生成成为唯一真源。③`dir` 此前无论 `--rt c` 是否用户显式传入都会降级，与 `pack`（显式即尊重）语义相反；现对齐，显式 `--rt c` 不降级。④`build-runtime` 写 `__init__.py` 未固定换行，Windows 上产出 CRLF、与仓库 LF 不一致（破坏逐字节一致）；⑤`--format bin` 在运行时目录缺当前解释器 ABI 二进制时构建仍会过、端机才报「缺少 apelock_runtime 运行包」，现于构建期告警并指出需要哪个 ABI。另把 `test_cvm_whitelist_consistency` 从「名字在 C 源里出现过」收紧为**解析真实注册表**（VMRES/VMKIND/VMCLS），回归 `tests/test_v11166_vm_unbound_parity.py`（11 项，含手工构造 VM 字节流的版本无关复现）。
- **v1.11.65**（2026-12-08）：**C 运行时自测假阴性（保护静默降级）修复 + 清单可审计**——①`rt.probe_runtime` 用默认 `gate_cfg=b""` 造自测载荷，而存根 cfg 的 `"gates":"1"` 是**无条件写死**的、运行端总会折入 `|gates|` 因子，两端密钥必然不同 → 自测一律报「完整性校验失败（载荷被篡改）」。后果是 `pack`/`dir` 的 `--rt c`（默认值）**静默回退 `--rt py`**，用户拿到弱一个量级的保护；更隐蔽的是大量 `--rt c` 测试以 `skipTest` 收场，原生测试组"绿"得毫无意义（该缺陷因此躲过一整个版本）。现按存根 cfg 默认值同构传入 gate 因子。②`apelock_manifest.json` 新增 `protection` 字段，把**实际生效**的保护档位（`rt`/`cipher`/`rounds`/`dyn`/`vm`/`strings`/`flatten`/`bcc`/`obf_code` 等，不含盐/密钥/指纹）汇总成一处——此前清单只有 `rt`/`rft_only` 两项，字符串加密、平坦化、VM、BCC 是否真的生效无从判断。回归 `tests/test_v11165_probe_gate.py`（9 项，含"运行时齐备时自测不许报失败"与"默认 pack 不得降级"两条硬门禁）。
- **v1.11.64**（2026-12-07）：**构建脚本去外部 Nuitka**——`packplan`/`package` 生成的 `.bat/.sh` 不再写 `python -m nuitka`，改为调用 `python -m apelock.buildscript` 驱动；驱动在包内完成版本闸门、固定走随包内置 4.4.1 编译、写构建清单，vendor 缺失 fail-closed，目标机无需 pip install nuitka。新增 `tests/test_buildscript.py` 驱动回归。
- **v1.11.63**（2026-12-07）：**C-VM 覆盖推导式/try-finally + 三处缺陷修复**——①C-VM 补齐 `LOAD_FAST_AND_CLEAR`/`LOAD_FAST_CHECK`/`LIST_APPEND`/`SET_ADD`/`MAP_ADD`/`BUILD_SET`/`LIST_EXTEND`/`DICT_UPDATE`，含推导式或 try-finally 的函数不再整体退回 Py-VM（17 种形态中 C-VM 由 5 升至 11）；②`LOAD_FAST_AND_CLEAR` 的「未绑定」哨兵从 file-static 指针改为 `vm_exec` 内的调用级惰性局部对象，根因是 3.13+ opmap 伪指令 `LOAD_CLOSURE=258` 让 `VMCLS` 越界写 `g_vm_cls[256]`，正好改掉哨兵指针第 2 个字节（实测 `0x…8A1080` → `0x…071080`，新值 `0x07`）；③`packbin._runtime_dir` 写死 `apelockrt.pyd`，而 `build-runtime` 只产出带 ABI 后缀的名字，导致 `--format bin` 一律报「内置编译需要 C 运行时」、功能整体不可用——改为 ABI 感知；④CI 矩阵加 Linux arm64 腿，`doctor` 新增架构诊断，新增 `scripts/build_runtime_matrix.py`。回归 `tests/test_v11163_*.py`（28 项）。
- **v1.11.63**（2026-12-07）：**CLI 编译路径全免安装 Nuitka**——`easy-pack` 的环境预检、版本闸门与编译命令统一支持外部缺失时回退随包 4.4.1；`--format py` + BCC 也走同一回退闸门，编译命令与后端保持一致；更新失败提示与文档，新增 `tests/test_v1163_no_install.py` 回归。
- **v1.11.62**（2026-12-07）：**VM CALL 栈布局纠正 + 运行时重建不再换盐**——①修正 CPython **3.13** 起 CALL 栈序为 `[callable, self_or_null, args]`（旧实现误记为 3.14），`LOAD_GLOBAL` 调用形式、`LOAD_ATTR` 方法标志、`CALL`/`CALL_KW` 同步调整，Python VM 与 C VM 双路径一致；此前 3.13 上「局部变量持函数 / 链式调用 / 方法调用」会被当成 `None` 调用；②`build-runtime` 缺省复用输出目录已有 `salt.bin`，只有显式 `--new-salt` 才轮换，避免重建运行时导致既有产物 GCM 认证失败（`exit 4`，只报「载荷被篡改」）；③`rt.py` 编译器诊断已改为同时输出 stdout/stderr，MSVC 失败能看到真正原因。回归 `tests/test_v11162_vm_call_layout.py`、`tests/test_v11162_salt_reuse.py`（16 项）。
- **v1.11.61**（2026-12-07）：**Nuitka 外部工具化 + Rust 运行时/票据核心 + Cython 模块引擎**——①Nuitka 不再作为内嵌依赖，改为外部工具探测（`nuitka_tool`）：缺失时给安装指引而不是 ImportError，版本不匹配按 fail-closed 拒绝；②Rust 运行时落地（`rust/apelock-core` + `apelock-rt-cli`），外部二进制按 vendor 公钥 pin 校验，`APELOCK_RUST_RT_PUB` 可覆盖公钥、`APELOCK_RUST_RT_ALLOW_UNSIGNED=1` 仅调试放行；③票据校验新增 `engine="rust"` 分支（`APELOCK_TICKET_ENGINE`），验签逻辑与 Python 侧同源；④新增 Cython 模块级原生编译（`cython_tool`），把热点模块编成扩展参与加壳，构建端可选。
- **v1.11.60**（2026-12-07）：**doctor 签名诊断 fail-closed + 启动器版本资源**——①doctor 对运行时签名缺失/不可验一律按 fail-closed 判定，并直接给出修复命令；②`rtsig.runtime_report` 对损坏的运行时元数据容错，单个坏文件不再中断整体体检；③launcher EXE 嵌入 Windows `VERSIONINFO`（`rc.exe`，失败可降级），CLI 新增 `--launcher-product/company/description/file-version/copyright`。
- **v1.11.59**（2026-12-06）：**运行时健康诊断**——`build-runtime --key` 重签整目录并同步 `apelockrt.pub`，避免换钥后旧 `.pyd` 失配；新增 `rtsig.runtime_report`，doctor 展示签名状态/导入错误与对应修复命令。回归 `tests/test_v1158_runtime_health.py`、`tests/test_v1160_launcher_metadata.py`（124 passed / 5 skipped）。
- **v1.11.58**（2026-12-06）：**原生启动器产品化（Nuitka-free exe）**——自研 C 启动器生成独立 exe（`package --format launcher`）：两层加壳（源文件落盘 + 基线自哈希）、C 级加载器门禁（篡改 exit 9）、注入类环境变量清理；支持 `--rt c` 随包运行时与 `--python-home` 内嵌目标 home，运行时按需裁剪。
- **v1.11.57**（2026-12-05）：**层表编码**——新增 `layers_codec`：层表与 mask 编码后写入存根，产物不再出现明文 repr 元组；Python 加载器与 C 存根双路径接入，C 运行时无需改动。回归 `tests/test_v1157_layers_encoding.py` + C 运行时验收脚本（多分享盐 0 命中、wrap 篡改/降级拒绝、payload 篡改 exit 9）。
- **v1.11.56**（2026-12-05）：**wrap 签名与指纹覆盖收紧**——①许可证 `wrap=` 纳入 v3 签名（`wrap_sig=1`），旧证按旧规范验签；②`APELOCK_FP` / `machine_fp.txt` 默认忽略，需 `--allow-fp-override` 显式开启，堵住改指纹绕过绑定；③C# 验签改常量时间比较。
- **v1.11.55**（2026-12-04）：**高安全档短期票据**——禁用本地 key 文件，改服务端 Ed25519 短期票据（`--ticket-url/--ticket-pub/--ticket-product`）；运行端校验票据签名、产品标识与有效期，缺配置 fail-closed。回归 `tests/test_v1155_ticket.py`（16 项）。
- **v1.11.54**（2026-12-04）：**反破解加固（盐多分享）**——盐改为按分享 XOR 派生，去掉单点明文盐；关键常量 `volatile` 化并 strip 符号，降低内存 dump 与静态特征命中率。回归 `tests/test_v1154_antihack_hardening.py`。
- **v1.11.53**（2026-12-03）：**打包中心多轮审计收口（36–46 轮）**——原子写重试与瞬时读不覆盖、限流前移并加锁、上传目录回收与配额、租户注册表并发隔离与创建失败回滚、商业层（订单/优惠券/客户/套餐）形状与数值校验、台账损坏先隔离后重建、GET/POST 500 JSON 兜底；`arm_gate` 导出移除（杜绝无证解密 oracle）。native 路线互斥选项冲突改为一次性收集后单条报出。
- **v1.11.52**（2026-11-16）：**native 选项冲突一次性报出**——`native` 路线多个互斥选项冲突时先收集全部冲突再单条报错，不再让用户逐个试错。
- **v1.11.51**（2026-11-22）：**打包中心读侧符号链接 P0 + 多轮审计收口**——`/dl` 拒绝 symlink/junction 冒充交付目录；下载链路加固（中文路径、产物条目上限、SSRF 逐跳复检）、上传配额持锁、支付回调金额 fail-closed、门禁拒绝原因持久化日志；修复 smoke 任务列表在 GBK 代码页下挂死。
- **v1.11.50**（2026-11-14）：**licensed+dyn 密钥派生对偶修复**——licensed 与 dyn 两条路线的密钥派生恢复对偶关系；冻结交付的许可证查找修正。
- **v1.11.49**（2026-11-14）：**登录 CSRF/登出加固**——登录表单纳入 CSRF 校验、登出清理 cookie；C 运行时敏感比较改常量时间实现。
- **v1.11.48**（2026-11-14）：**全系统安全审计 P1–P3 收口**——按审计清单逐条修复并补回归。
- **v1.11.47**（2026-11-13）：**改名完整性守门**——新增 `verify.check_rename_integrity`：静态比对绑定点与引用，拦住「引用被改短名、绑定点漏改」的 NameError 产物（PTracer 实锤形态），对正常代码零误报。
- **v1.11.46**（2026-11-13）：**构建沙箱全路径加固 + 租户创建失败回滚**——构建子进程路径全量收敛，避免逃逸；租户创建中途失败时回滚注册表与目录，不留半成品租户。
- **v1.11.45**（2026-11-13）：**认证/支付/注册再收口**——①客户 API key
  访问 `/api/deliveries`、`/api/builds` 时按 `customer` 过滤，防止横向拿到
  他人下载令牌/构建；管理员 token/会话仍看全量。②自助注册固定为 `trial`，
  忽略客户端 `plan`，付费套餐只能经订单收款或管理员变更开通；激活令牌
  24h 过期并改用 `hmac.compare_digest`。③注册/激活/OTA/邮件报表/支付回调/
  公开下载端点补限流。④收款状态、套餐开通、优惠券核销、续期在同一把锁内
  串行，支付回调只调用一次收款逻辑，避免重复副作用；Stripe/微信回调只接受
  支付成功事件。新增 `tests/test_v1145_hardening.py` 15 项回归。
- **v1.11.44**（2026-11-12）：**剩余 P3 缺口收口**——①审计日志防篡改：
  每条记录写入 `prev`（上一条 mac）与 HMAC-SHA256 `mac`，并维护
  `audit.head.json`（末条 mac + 签名条数）；新增 admin 端点
  `GET /api/audit/verify`（默认尾部 2000 条，`?full=1` 流式全量），可发现
  记录内容修改、中间插入/删除与尾部截断。密钥优先
  `APELOCK_AUDIT_HMAC_KEY`，否则 `<keys-dir>/audit_hmac.key`（未显式配置
  keys-dir 时放数据目录），并从备份排除。②会话 cookie 在可信反代声明
  `X-Forwarded-Proto: https` 时追加 `Secure`，登出 cookie 同步
  `HttpOnly; SameSite=Lax; Max-Age=0`；不可信对端的 Proto 头被忽略。
  ③`/api/notify/config` 增加字段白名单、布尔/整数/长度/URL scheme/CRLF
  校验，SMTP 口令与 IM webhook 回传脱敏且掩码不回写。回归
  `tests/test_v1144_hardening.py` 17 项。
- **v1.11.43**（2026-11-12）：**反代 IP 与多租户锁 P2 收口**——①新增
  `--trusted-proxy` / `APELOCK_TRUSTED_PROXIES`：只有直连对端命中可信
  代理 CIDR 时才解析 `X-Forwarded-For`，并从右往左跳过可信代理取第一个
  不可信地址；未配置或对端不可信时完全忽略 XFF，防止伪造 IP 绕过限流、
  污染审计。②多租户慢客户端修复：文件/备份下载先打开文件并写好响应头，
  再恢复根 store、释放 `_MT_LOCK`，最后才向 socket 写字节；下载计数/最后
  IP 在释放锁前写回；handler 增加 60 秒 socket 超时，慢读不能再无限期
  占住全局锁。回归 `tests/test_v1141_p2_hardening.py` 32 项。
- **v1.11.42**（2026-11-11）：**P2 功能安全加固**——①推广落地页的品牌值、
  产品名/描述、版本 notes 全量 HTML 转义；`primary_color` 只允许
  `#RGB/#RGBA/#RRGGBB/#RRGGBBAA`，品牌占位符改用 `string.Template`
  单次替换（消除 `str.replace` 二次替换注入）；②品牌配置增加类型/长度/
  颜色白名单校验，切换租户时复位默认品牌（防跨租户品牌泄漏），
  `POST /api/branding` 收紧为 admin；③`GET /api/audit` 的 limit 夹取
  1..500，负值/零点/非法值不再造成限制绕过或 500，审计日志只读末尾
  8 MiB（防大日志打满内存）并按 64 MiB 单文件轮转（磁盘占用有上界，
  `audit.jsonl.1` 仍可查询），`/api/licenses` 同样收口；④
  `GET/POST /api/payment/config` secret 脱敏、掩码回传不覆盖真实密钥，
  且仅 admin 可访问；⑤备份/租户/通知/GDPR/客户 key 等管理端点收紧为
  admin，`/metrics` 支持 `Authorization: Bearer`；备份/导出/审计/指标等
  GET 端点纳入限流，POST 限流提前到读取请求体之前（超限请求不再先读
  满 64 MiB），非对象 JSON 请求体返回 400；⑥部署凭据改走
  EnvironmentFile/环境变量（不再出现在 `ps`/`docker inspect`），Compose
  仅监听 `127.0.0.1`，center 容器改为非 root 并加入宿主 docker 组。
  回归 `tests/test_v1141_p2_hardening.py` 24 项。
- **v1.11.41**（2026-11-10）：**安全审计项 B1–B4**——①ApeBox 读取 v3
  `.ape` 加固：单次扫描同时定位条目起点与 8 字节长度前缀（删除二次扫描
  `v1_ct_len`，修复「v2 分块条目在前 + v1 条目在后」错位），全部长度运算
  改 `checked_add` 并对畸形清单显式报错；②Ed25519 验签常时化
  （double-and-add-always + 掩码条件交换、最终比较用常量时间相等；验签
  输入均为公开数据，模块头如实说明）；③安全文档：`SECURITY.md` 增加
  「无第三方审计/认证」诚实声明，新增 `docs/SECURITY_THREAT_MODEL.md`
  （T1–T16）与 `docs/SECURITY_SELF_ASSESSMENT.md`（C1–C17，C15=未进行）；
  ④Authenticode 自动化：`apebox sign` 支持 `--pfx`/环境变量/base64 secrets
  + RFC 3161 时间戳 + 签后验证 + `--dry-run`，新增 `apelock sign-exe`
  与 `scripts/sign_windows_exe.ps1`（CI 无 secrets 时跳过）。回归
  `tests/test_v1141_audit_b1_b4.py` 18 项、Rust `cargo test` 43 项、
  跨语言差分含 `empty.bin`。
- **v1.11.30–v1.11.40**：见 `git log`（本表自 v1.11.29 起未逐版维护）。
- **v1.11.29**（2026-11-04）：**apebox 跨语言指纹对齐 + 发布链路收口**——
  ①修复 apebox（Rust）与 apelock（Python/C）机器指纹跨语言不一致的两个
  真实 bug：Windows MAC 选取（Rust 改用 `UuidCreateSequential` 对齐 Python）
  与 hostname 大小写（Rust 改用 `GetComputerNameExW(ComputerNameDnsHostname)`
  对齐 `socket.gethostname`）；新增 `fingerprint-parts` 子命令与组件级差分
  诊断。②macOS 路径优选 U/L 位=0 的全局管理网卡（对齐 CPython `_is_universal`），
  消除虚拟/隧道网卡抢先选中分歧。③`parity_test.py` 在指纹不一致时自动逐组件
  对照（system/hostname/arch/mac）。④发布链路文档 `RELEASE_PYPI_TRUSTED_PUBLISHING.md` /
  `PARITY_CROSS_OS.md`。Windows 本地 `parity_test.py` 全绿。
- **v1.11.28**（2026-11-04）：**K230 量产加固（P0–P2 软件项）**——
  ①每机载荷密钥：`lic_wrap_secret_for_uid()` = `HMAC-X(uid)`，
  `mcu lock/issue --per-device-key` 让一台正版机泄露不再解锁同 salt
  的全部载荷。②量产批量：`mcu lock-batch --csv` 混淆一次 + 逐机签发
  （共享载荷或逐机目录），`mcu issue --batch-csv` 支持 uid/serial 查重、
  `--id-prefix`、`--force`。③设备端门禁：`check_license` 新增
  `revoked_ids` / `require_trusted_time`；`boot/boot_project` 新增
  `revoke_file`（缺文件 fail-closed，`*` 全吊销）、可信时间、许可证
  水印（`LICENSE_ID`/`watermark()`）。④资产密钥：`mcu assets
  --asset-key-file` 的 outer_key + `mcu asset-key --wrap-fp` 每机信封，
  设备端 `asset_key()`/`asset_read(outer_key=)`，实现共享密文+每机密钥。
  ⑤固件策略：`apelockfw.policy()` 与 `APELOCK_POLICY_PUBKEY/PRODUCT/
  LIC/REQUIRE_LIC` 编译宏，loader 固件策略优先、SD 脚本只能加强。
  ⑥新增 `docs/K230_HARDENING.md`（威胁模型、Secure Boot/flash 加密/
  REPL/JTAG/HSM/防回滚/签名 OTA/外置 SE 产线检查单）与
  `tests/test_v11128.py` 18 项回归。版本号统一到 1.11.28。
- **v1.11.27**（2026-11-03）：**C 运行时签名 + C 级反 hook + BCC 自动覆盖**——
  按 PTracer 审计补齐四个关键缺口：①`build-runtime --key private.pem`
  用 Ed25519 给 `apelockrt` 写 `<binary>.sig` + `apelockrt.pub`；
  `pack --rt c` 自动读取信任根，在 **import 之前**校验当前 ABI 二进制
  的 SHA-256 与外部签名（篡改/替换/删签名均 exit 4），`runtime-pack`
  同步复制并验签；未签名存量运行时保持旧行为。②`--private` 产物在 C
  层解密前执行反调试/反 hook：Windows `CheckRemoteDebuggerPresent` +
  `kernel32` 关键 API 入口字节（jmp/int3/push-ret detour）；POSIX
  `LD_PRELOAD`/`LD_AUDIT`/`DYLD_INSERT_LIBRARIES` + `dladdr` 校验
  `malloc`/`memcpy`/`open`/`PyRun_String` 等符号归属 libc/python
  （`apelockrt._selfcheck` 可探测）。③`--bcc-functions auto`/`*` 自动
  选择所有可提取函数，扩大关键业务逻辑的 C 化覆盖面。④`scripts/fuzz/
  apelock_salt.h` 占位头入库，修复全新 clone 的 `vm-asan` job 缺头文件
  阻断。⑤遗留基础设施收口（本地实测）：修复 `run_fuzz.py` 在 POSIX 上
  把 `python3-config --includes` 重复加 `-I` 导致 vm harness 找不到
  `Python.h`；CPython libFuzzer 关闭 LSan（常驻分配误报）；libFuzzer
  演化语料写入临时目录，不再污染已入库种子；`Dockerfile.legacy` 补
  `ARG PY_VER`（原 `--build-arg` 被忽略）并新增 `.dockerignore`（排除
  `apebox/target`，上下文 277MB→14MB）。**WSL clang** 下 crypto/vm
  libFuzzer + ASAN 实测无崩溃；Docker **3.6/3.7 legacy 回归均通过**
  （`LEGACY-3.6-OK`/`LEGACY-3.7-OK`）。版本号统一到 1.11.27。
- **v1.11.26**（2026-11-02）：**deliver 多语言目标**——`apelock deliver`
  新增 `--lang java/csharp`：pack → verify → licgate → harden → `.lic`
  → 清单的完整交付链，与 Python 目标同构；Java/C# 的编译后加固交给
  ProGuard/R8/ConfuserEx/dotfuscator。
- **v1.11.20–24**（2026-11-01～02）：**运营与交付收口**——v1.11.24
  Java/C# 专项（GBK 输出修复 / arith 常量混淆移植 / harden×licgate
  keep 规则 / licgate 编译自验证）；v1.11.23 ASAN fuzz、BCC `.pyd`
  外部签名、`doctor --fix`、licserver `--trust-proxy`/角色；v1.11.22
  licserver 签发认证（P0）+ 审计链 + MCU 资产零明文窗口；v1.11.21
  GAP 专项（按客户密钥隔离、`runtime-pack`、`env`、`build`、spec）；
  v1.11.20 MCU/ESP32 P0-P2（指纹分支统一、纪元自适应、µPy CI）。
- **v1.11.25**（2026-11-02）：**BCC 许可证锚定 + C-VM 独立 fuzz**——
  BCC stub 在 `--license` 构建时要求 `.lic` 的 `features` 含
  `bcc=<fn>:<sha256>`（与内嵌 pyd/so 摘要一致），把扩展模块哈希锚定进
  供应商签发的许可证；`ops issue` / `ops activate` / `sign` 新增
  `--bcc-dir` 自动扫描产物并合并 features；无许可证的 BCC 用法不变。
  新增 `scripts/fuzz/fuzz_vm.c`（内嵌 CPython 直接驱动 `rt_vm_exec`，
  APVM v1 帧 + raw 兜底、libFuzzer/ASAN 双模式）、`make_vm_seeds.py`
  （真实 vmenc 帧种子）与 CI `vm-asan` job；同时加固 C-VM 的
  opinv/栈深/const/name/local/异常展开边界检查。
- **v1.11.19**（2026-11-01）：**licserver 收口 + PC 正确性修复**——licserver
  吊销清单（issue/renew/validate 全查 + `--revoke-file` 预置 + `/api/revoke`
  追加）、`/api/revoke`+`/api/list`、签发记录 JSONL（`--state-dir`）、
  **Token 认证**（`--token`/APELOCK_LIC_TOKEN）、**限流**（每 IP 滑动窗口）、
  **续期宽限期可配**（`--grace-days`，原硬编码 30）、监听地址 `--host` 可配；
  `--dyn` 类方法 name mangling 修复（`self.__hidden` AttributeError，v1.11.18
  前的存量正确性问题）；`--rft-only --jit` CLI 与 core API 一致报错；
  arith CLI 级 e2e + BENCHMARKS 实测（+13% 体积 / 1.31x 运行时）。
- **v1.11.18**（2026-10-31）：**K230 真机验证 5/5 通过**（CanMV v1.6 实机：
  chipid 一机一码/Ed25519 验签/PRF 解密/deflate，加密级绑定成立）+
  CanMV v1.6 六项兼容性适配固化；K230 多文件工程（加密容器 + import 钩子
  延迟解密）+ AI 模型流式解密 `asset_unpack`（O(chunk) 内存）；ESP32 兼容
  确认（16B uid + 按块 XOR 内存修复）；PC 端 P0-P2（`--obf-mode arith`/
  `--obf-code 2` 属性链/`--wrap-mode`/`--runtime-patch`/licserver 服务端
  持盐续期）。

- **v1.11.0**（2026-10-25）：**安全等级跨平台化（--level L1-L4）**——①硬化块跨平台：**proc-mitigation 双分支**（Win=SetProcessMitigationPolicy / Linux=prctl(PR_SET_DUMPABLE=0)，macOS=SIP 基线跳过并文档化）——同一 loader 含双 OS 分支，交叉平台交付不再需要分别构建；②**anti-debug 跨平台**（Win DR0-3 + Linux /proc/self/status TracerPid）；③**dyn 内存锁跨平台**（Win VirtualLock / Linux mlock）；④**lock --level L1-L4** 正式化（L1 读取保护/L2 源码级/L3 进程加固/L4 授权发版，L4 强制 license+bind+keybind）；⑤**build_protected_unix.sh** Linux/macOS 交付脚本（镜像 bat 全流程）；⑥Olfactometer 实战：红队 PoC 后硬化重建（license+keybind，他机解密 0/70）全链验证。测试 251 项。

- **v1.10.1**（2026-10-24）：**D 项（信任与生态）落地**——D3：CI 增 **3.15 实验腿**（ubuntu × continue-on-error，cryptography 安装同步守卫——prerelease 期失败不阻塞主干，准入四步进度登记进 COMPATIBILITY.md）；D1：**审计委托包** docs/AUDIT_BRIEF.md（冻结范围五模块/六个自评高风险面/已知自测基线/交付物期望——委托红队的启动材料就绪）；D2：**生产案例收录规范** docs/CASE_STUDIES.md（必含字段/脱敏规则/授权要求，当前 0 个已授权案例——诚实登记）。D1/D2 为持续组织项，非代码可一步完成。

- **v1.10.0**（2026-10-24）：**批次 A/B/C 收尾**——A：**C-VM 补齐 3.11 LOAD_METHOD（裸索引）与 3.14 BORROW 融合对**（opmap 动态解析扩展；虚拟化能力面向 ~50% 推进，异常表仍挂起）；B：**apebox 随 wheel 分发**（`scripts/package_apebox_wheel.py` 打包二进制 companion wheel——E2E 实证安装后 `apelock_apebox.path()/run()` 可用；release.yml 增三平台 job）；C：webui 增 `/api/ops` 运营面板、`pack --trace` 增 `trace.vm-coverage` 归属汇总行；新增 **ApeBox 使用手册**（docs/APEBOX_USAGE.md，与 apelock 密钥参数对照表）；性能门禁改 best-of-5 抗调度噪声。

- **v1.9.0**（2026-10-24）：**易用性 + 差异化（批次三/四）**——①`vm-coverage` 报告各函数 VM 归属（C-VM/Py-VM/回退+原因，对标 Virbox 逐函数可见性）；②`apelock init` 生成 apelock.toml 模板；③`deliver-check` 交付配套核对（产物/许可证验签/运行时 ABI/salt.bin 分发警告/资源校验，salt 泄漏场景实测拒）；④`watermark` CLI（float32/图像 uint8/token ids 三态 embed/detect）；⑤webui 增 `/api/dir` 目录批量化端点（四面板齐）；⑥**离线激活** `ops challenge/activate`（挑战码=指纹+一次性 nonce，激活证 nonce 入 notes 溯源）；⑦`SECURITY.md`（漏洞报告流程+范围边界+密钥泄露应急）。诚实挂起：APE-Asset 增量更新（大项，需差分协议设计）；错误码体系并入现有 exit code 约定（3=门禁/9=运行中更换/2=调试器）。

- **v1.8.0**（2026-10-24）：**安全加固 + 质量护城河**——①**时钟防回拨**（时间地板持久化于 ~/.apelock，now+48h < floor 即拒；E2E 回拨拒启实测）；②**产物自完整性巡检**（周期验权线程同时复检产物文件 sha，运行中被替换即 exit 9）；③**进程缓解策略 `--proc-mitigation`**（Windows SetProcessMitigationPolicy 禁传统扩展点注入面）；④**DR0-3 硬件断点反调试**（并入 --anti-debug）；⑤**dyn strict VirtualLock**（密文缓冲防换出）；⑥**VM fuzz 对拍台**（模板组合爆炸：Py-VM 75 + C-VM 71 对拍零失败，当场抓 2 模板 bug）；⑦**C-VM 性能门禁**（<5× 阈值防劣化，本机 2.39–2.56×）；⑧CI 加 macOS 3.12/3.13 腿。诚实边界：时间地板可被删文件绕过（软对抗）、进程缓解为用户态、VM 异常表仍挂起。

- **v1.7.0**（2026-10-24）：**批次 2 落地**——①**VM C 化可调用子集**（vmext）：C 解释器从纯计算扩展至 全局/内建调用·方法·关键字调用(KW_NAMES/CALL_KW 双轨)·容器构造·下标·循环(GET_ITER/FOR_ITER/END_FOR/POP_ITER)；opcode 跨版本漂移改运行时经 opcode.opmap 解析（不再硬编码）；**三向差分（原生/Py-VM/C-VM）7 用例全绿，6 例进 C 目标**；C-VM 性能实测 **2.21× 原生**（验收 <5× 达标，此前 Py-VM 为 50-100×）；②VM 性能剖析进 benchmarks/compare.py；③Java --release 矩阵回归（8/11/17）；④独立审计为组织项，建议 VM 异常表模拟完成后冻结范围委托红队。边界：3.11 LOAD_METHOD 与 3.13+ 融合对暂留 Py-VM；try/except 异常表仍不支持（回退）。

- **v1.6.1**（2026-10-24）：**批次 1 落地**——①apebox **单 exe 自解压**（`pack --exe`：容器追加至 exe 尾部+标记，运行时自检测 self-run：验容器→受控提取→入口分派→擦除；密钥 APEX_* 环境变量；容器篡改拒启实测）；②**授权运营台 CLI** `apelock ops issue/list/revoke/check`（文件型 MVP，吊销表接 --revoke-file，E2E 演练通过）；③CI 增 `runtimes-pypi` job（tag 自动发布预编译运行时 wheel）；④webui 增 `/api/shell` 壳线容器校验端点；⑤ABX 压缩条目评估决策：不内建 inflate（零依赖原则），压缩 .ape 由 apelock 解锁。
- **v1.6.1 补丁批**（2026-10-24）：①**`lock --hard` 加固档**——推荐组合额外追加 `--vm`（3.11–3.14 构建端，不支持自动回退并告警）+ `--assert-call` + `--proc-mitigation`，`--lic-interval`（仅 rt py+license）/`--outer-key`/`--revoke-file` 透传；②**修复 `--assert-call` 与 `--dyn` 同开必崩**：dyn 存根 co_consts 无构建期令牌致模块级全量校验在导入期即误报"integrity check failed"，断言注入后置到 dyn 提取之后（存根携带令牌；被提取函数完整性由 dyn 指纹/VM 差分承接）；③**修复 VM C 调度参数错配**：`_apVmCall` 向 `apelockrt.vm_exec` 传 10 参（C 端签名 9 参），且把 defaults 小 dict 误作 globals——安装 apelock_runtime 的机器上 VM 产物全部无法运行；传参对齐并经真实 globals 传 defaults；④回归 239 项 × 3.8–3.14（8 解释器）全绿（含 fuzz 台 3.11/3.14 版本分档下限与 webui 回环抖动重试）。

- **v1.6.0**（2026-10-24）：**远期项落地**——①**VM 构建端扩展至 3.11–3.14 四版本**（3.11：PRECALL/LOAD_METHOD 裸索引/KW_NAMES 编码差异；3.14：LOAD_SMALL_INT/BORROW 融合对/JUMP/POP_ITER/NB_SUBSCRIPT 折叠——五用例×四解释器对拍全零失败）；②**Java/C# 跨文件类名重命名**（`obfuscate_sources` 多文件入口 + 保守符号表：唯一声明、文件名绑定类保留、exclude 名单、字符串/注解不动的词法替换）；③**GUI 目录批量化**（dir 模式面板 + run_dir 可测逻辑）；④**token 序列水印**（green-list 检测器 `detect_text_watermark` + 推理侧 `greenlist_bias` 示例；绿色偏好文本 1.0 vs 随机 0.50）；⑤**性能对标 harness**（benchmarks/compare.py；本机基线：dyn strict 热调用开销 ~5%）。诚实挂起：VM 全集 C 化（数百行 C+三向差分，独立迭代）、dyn 真重加密（协议改动风险>收益）、独立安全审计（组织行为非代码）。

- **ApeBox v1.0.0**（2026-10-24）：apebox 正式版——①`run --asset`：.ape 资源随容器携带分发（同信任根解锁→受控临时目录→运行后覆写擦除）；②许可证自动发现（`<bundle>.lic` + `--pubkey` 同用即自动加载）；③`runtime install/fetch`：预编译 apelockrt 安装（本地目录/文件/URL 经系统 curl/powershell，零 crate 保持）；④Authenticode：`verify-sign`（WinVerifyTrust FFI 系统级验证，未签名/篡改/根不可信分码报告）+ `sign`（signtool 包装，需自备 .pfx——仓库不持有证书）；⑤CLI 补 `--version`、doctor 扩展容器/下载器/签名能力报告；测试 25 项（含未签名负路径、本地运行时安装）+ 跨语言差分 12 项全绿。

- **v1.5.0**（2026-10-24）：**V1.4/V1.5 路线图落地**——①**apebox 解锁 .ape**（Rust 实现 APE-Asset v1/v2 兼容解锁 + mini JSON 解析器；含发现并修复 apelock `_keystream_range` 切片怪癖——v2 容器加 `ksv:2` 版本标记，新旧双语义兼容，apebox parity 对拍锁定）；②**`apelock.toml` 函数保护清单**（[protect.dyn/vm/flatten] include/exclude/require；3.11+ tomllib、低版本内置 TOML 子集解析）；③**`apelock lock` 一键推荐组合**（rt c + strings + flatten + dyn strict + private + anti-dump [+ license/asset-seed]）；④**C 运行时多机绑定**（逗号分隔 machine_fp）与**check-on-use 周期验权**（门禁快照武装，dyn/decrypt_blob/vm_exec 每次解锁复检有效期/生效期，指纹至多 5s 一检——零线程替代常驻线程）；⑤**C# 多文件 csproj 项目级验证**（临时 csproj + dotnet build）；⑥**AI 水印鲁棒化**（`embed_robust`/`detect_robust` 4 轮扩频投票：20% 像素扰动 0.85 vs 单轮 0.40，25% 区域损毁 0.81 仍可判）。挂起项（体量所限，见 FEATURES_ROADMAP）：VM 全集 C 化、VM 3.11/3.14 构建端、Authenticode、Java/C# 跨文件重命名、GUI 批量化、性能对标报告、apebox[runtimes]。

- **v1.3.2**（2026-10-24）：**ApeBox v0.2——ABX v2 加密容器**——容器级 PRF 加密（key=SHA256(seed‖nonce‖ctx)，ctx 与 apelock APE-Asset `_ctx` 逐字节一致，parity 差分锁定）；密钥三元组 指纹/outer-key/code_seed 与 apelock 共享；每文件独立 OS-CSPRNG seed/nonce（BCryptGenRandom/getrandom FFI 零依赖）天然多态；verify/run/extract/info 全部 v1/v2 自动分派；encrypt-then-MAC 常量时间比较；cargo 测试 20 项 + 跨语言差分 9 项全绿。
- **v1.3.1**（2026-10-24）：**ApeBox 框架 + 加载器 Ed25519 修复**——①新增 `apebox/`：Rust 零第三方依赖的用户态轻壳框架（对标 Virbox 交付形态，诚实定位不含内核驱动），含 sha256/sha512/hmac/Ed25519 验签（RFC 8032 向量 + [L]B 群阶自检）、apelock .lic v3 逐字节兼容验签、同公式机器指纹、ABX 容器（pack/verify/run/extract/info）、用户态反调试；与 apelock 的指纹/许可证/容器差分全通过（apebox/tools/parity_test.py）；CI `apebox-build.yml`（三平台 cargo test + 差分）。②**修复 packer.py 加载器内嵌 Ed25519 真 bug**：`_apel_add` 旧点加公式使有效许可证在无 cryptography 的运行端被拒（fail-closed 不可伪造），换用 license.py 已验证的标准公式并补 RFC 向量回归测试（test_p4.TestLoaderEd25519）；C 运行时与 license.py 路径不受影响。
- **v1.3.0**（2026-10-24）：**P4 发布与生态**——①**发布流水线** `.github/workflows/release.yml`（tag 触发：sdist+wheel 构建 → 干净 venv 安装自检 → PyPI 发布（可信发布/Token 双方案）→ GitHub Release 附件）；②**预编译运行时矩阵** `.github/workflows/runtime-matrix.yml`（Windows/Linux/macOS × CPython 3.9–3.14，固定盐可合并单目录，产物挂 Release；诚实边界第 4 条兑现）；③**C 源码随包分发**（`apelock/runtime_src/apelockrt.c` 进 package-data：pip 安装后 `build-runtime` 开箱即用，已实证 wheel 安装→doctor→本机编译→冒烟全链路）；④**GUI 完成度**：文档体系整理：新增 `docs/USAGE.md`（使用手册），新增 Virbox Protector 对标（docs/COMPARISON_VIRBOX.md，品类定位差异分析）；`build_options()` 纯逻辑层可单测，界面补齐 dyn/vm/字符串过滤/加固项/指纹组件/时间源/种子等 v1.1–v1.2 选项，非 3.12/3.13 构建端禁用并提示 --vm；测试 15 文件 213 项。**资源保护专项（P0–P2）**——①v2 分块容器（`--chunk-size`：逐块 HMAC 含块序号防重排、`read_chunk` 随机访问、verify_all 内存=单块；v1 永久兼容、默认仍写 v1 保 C 调度）；②**代码侧资产种子**（`pack --asset-seed-file` 生成 32B 种子加密进载荷 + `assets --code-seed` 绑定容器：.ape+.key 单独泄露无法解资源）；③`--outer-key-env` 环境变量密钥（不上命令行）；④`assets info` 只读清单（无钥时明示"未校验"）；⑤`--exclude`（目录前缀/glob）；⑥`--compress` per-file zlib（指纹仍为原始明文）；⑦`mount()`/`temp_file()` 受控临时文件便捷 API；⑧aiwm 图像 LSB 水印（`embed_image`/`detect_image`，视觉影响 ≤3/255，与 float32 序列同源向量化）；⑨WebUI 资源打包端点；⑩docs/ASSETS.md 完整指南（威胁模型+安全建议清单）；测试 14 文件 203 项。**P3 完善**——①`--vm` 扩展支持 **3.13 构建端**（融合指令 LOAD_FAST_LOAD_FAST/STORE_FAST_LOAD_FAST/STORE_FAST_STORE_FAST/LOAD_FAST_CHECK + CALL_KW + 3.13 END_FOR/POP_TOP 栈语义，3.12/3.13 双端 8 用例对拍全绿）；非支持构建端/白名单外函数从静默回退改为**构建期显式告警**，`doctor` 报告 --vm 能力；②dyn 白名单扩展到**类内方法**（无装饰器/同步/常量默认值/非 dunder；dunder/@property/生成器方法仍回退；cache 回填不污染模块全局）；③**许可证多机绑定**：machine_fp 支持逗号分隔多指纹（验签/门禁/加载器全链；C 运行时暂只支持单指纹）；④**周期验权 `--lic-check-interval`**：运行中每 N 秒重校验有效期/生效日期/绑定 + 许可证文件哈希（被更换即 exit 9；需 --license，仅 --rt py）；⑤Java `--java-release` 编译自验证（JDK8 无 --release 自动回退）；⑥switch 语句体字符串加密（case 标签保守跳过，函数体可加密；C# switch 表达式整段保守）；⑦测试增至 13 文件 182 项，3.9/3.12/3.13 三解释器全绿。
- **v1.1.0**（2026-10-23）：**跨平台矩阵 + AI 输出水印 + BCC 组合矩阵**——①Windows 端：C 代码 C17 严格审查（-Wall/-Wextra/-Wpedantic 全通过，清理 7 处死代码/未用变量；Ed25519 的 MSVC u128 兼容层确认完备——x64 走 _umul128/_addcarry，其余落 32 位半字）；**跨平台产物单目录共存实证**（.so/.pyd/.darwin 后缀互不干扰，CPython 按平台+ABI 自动匹配）；Windows 端操作指引 docs/V11_Windows矩阵.md；②AI 输出水水印 `apelock/aiwm.py`（opt-in）：float32 尾数末 2 位嵌入密钥派生序列，检测相关度阈值判定；实测嵌入 conf=1.0/无水印 0.22/错钥 0.28/精度影响 7e-7/argmax 不变；诚实边界=概率性溯源非密码学证明（知密钥可剥离）；③BCC 组合矩阵：`apelock native --strings` → Nuitka onefile 端到端 PASS（门禁+strings 合并进源码编译，输出验证 72）；Nuitka 4.3.1 + patchelf（uv 装）环境已就绪
- **v1.0.0**（2026-10-23）：**多版本全矩阵 + CI 许可 + WebUI + AI 模型专项**——①全矩阵：uv 独立解释器 3.9/3.10/3.11/3.12 四版本各自 build-runtime + 同盐 pack → merge --launcher 合并 → 四解释器分派全 PASS（apelock_runtime 的 cpXY 后缀 .so 可单目录共存，CPython ABI 自动匹配——真机 3.9 的标准解法：云 3.12 与真机 3.9 各自 pack 后 merge）；②CI 许可：features 语法 ci=N（license.py parse_features/check_ci_usage），本地计数文件 HMAC 防改、超限 PermissionError（软限制边界：删文件重计，硬约束仍由 expiry/machine_fp 承担），check_license_gates 自动挂钩；③APE-Asset AI 专项：manifest 加权重指纹（sha256，泄露溯源+下载校验）+ AssetBundle.fingerprint()/verify_weights() 批量校验 API；实测 32MB 权重打包 2.65s/解锁 2.42s、np 内存加载一致、篡改暴露；④WebUI：`ape lock webui`（stdlib 零依赖 http.server，127.0.0.1，构建/许可签发/doctor 三 API，复用 CLI 子进程语义）
- **v0.9.2**（2026-10-23）：**VM 解释器 C 化 + 分级执行**——`rt.vm_exec`（C 栈机，PyObject 直接操作，核心子集 20+ 指令）；编译端按 opcode 集分级（核心子集→C-VM target=c / 扩展集→Py-VM / 不支持→marshal 回退），加载器按 meta.target 探测降级；**三向对偶 PASS**（直接/Py-VM/C-VM）+ **性能：C-VM 与原生等速（1.0×），较 Py-VM 86.5×**；NB 子码表改程序化取 opcode._nb_ops（根治手写错位：NB_REMAINDER=6/NB_OR=7/NB_POWER=8——旧表全错位致 % ^ 全错）；开发过程 9 个 C 层 bug 全闭环（ParseTuple 格式串三连/pc 未初始化/int8 截断/JUMP_BACKWARD 缺 case/RESUME 缺集/NB 错位）；recycler_server v0.9 防线实测：70 函数 VM 化（38%）、明文搜索 5/400（import 名设计内）、C-VM 生产调用 0.0002ms/次
- **v0.9.1**（2026-10-23）：**VMC 自定义虚拟机（随机化 ISA）**——`--vm`（需 --dyn）：白名单函数体翻译为随机化自定义 ISA（opcode per-build 置换 + consts/names/varnames per-function 池乱序 + 跳转重算绝对槽 + 定长槽 [op:2B][arg:4B]），明文 CPython 字节码不存在——dis/uncompyle6/pycdc 工具链对 VM 条目**结构性失效**，AI 无预训练语料且每构建 ISA 不同不可批量复用；运行端 Python 栈机解释器（`apelock/vmrun.py` 单一事实来源，inspect.getsource 同源注入骨架，精确 3.12 栈语义：CALL/KW_NAMES/LOAD_GLOBAL NULL 槽/COMPARE_OP 高位子码/defaults 先填）；条目 kind 分流（vm/marshal），VM 白名单含 try（异常表）/生成器/闭包/装饰器自动回退 marshal；语义单测 + 端到端 PASS（--dyn strict --vm，多态验证两次构建逐字节不同）；诚实边界：Python 解释器慢 50-100×（C 化 v0.9-2）、可逆档、绑定 3.12；开发过程 7 个实现 bug 全靠语义单测闭环修复。设计稿 docs/V09_VMC设计.md
- **v0.7.4**（2026-10-23）：**rt=c 主载荷 AES 分支（cfg 协议 v2）**——layers 升级四元组(mode, masked_key, nonce, tag)；derive_layer_keys 支持 aes（GCM，nonce 12B，tag 附密文尾，单层认证链）与 prf 多轮链式；C 端 rt_run 解密循环双分支（aes 走 v73_gcm_decrypt，tag 从密文尾切分，解密结果回填安全缓冲）；解除 --rt c 的 --cipher prf 限制；rt=c+aes 端到端 PASS、prf 回归 PASS、载荷篡改拒绝。构建端审计点：rt=c 的盐必须与 build-runtime 编译盐一致（salt.bin 流程不变）。
- **v0.7.3**（2026-10-23）：**C 端 AES-256-GCM（差分验证）**——apelockrt.c 新增 v73 原语（AES-256 仅加密方向 + GHASH + CTR，S-box 程序化生成），差分台 tests/test_v073.py：FIPS-197 单块固定向量 + cryptography 200 组随机对拍 + 篡改拒绝 + PRF 对偶，全绿；新增通用 `decrypt_blob`（prf/aes 双模）与 `asset_unlock`，**资源容器解锁 C 化**（与代码线同一 .pyd，探测回退同 dyn）；差分台当场揪出 4 个手写 bug（sbox 逆元 off-by-one / GHASH 右移方向反 / 扫描-移位位序角色错 / 漏无条件移位）——手写密码学未差分=不可信的实证；代码 manifest 新增 build_id 多态溯源；rt=c 主载荷 AES 分支留待 cfg 协议升级（诚实边界）。
- **v0.8.1**（2026-10-23）：**v0.8 双项 + APE-Asset 资源保护**——①反 hook 深检：新增 builtins.__import__ / types.FunctionType（类型级）/ gettrace+getprofile 检测，dyn 解锁巡检统一走 _apGd（strict 每次调用 / cache 首调复检）；②产物多态默认化：每构建随机 seed/nonce + manifest/assets 内嵌 build_id（泄露溯源）；③**APE-Asset 资源容器 v1**（`apelock assets pack/verify` + AssetBundle API）：图像/模型/数据文件目录打包为单容器，逐文件 PRF 加密 + encrypt-then-MAC + 清单 HMAC，ctx 与许可证/机器绑定/外部密钥同源（资源与代码共进退），unlock 全内存零落盘（BytesIO 直喂 PIL/onnxruntime），verify_all 全量校验；诚实边界：资源解锁为 Python 层（强度上限=代码信任链），C 化随 v0.7-3。
- **v0.7.2**（2026-10-23）：**C 化动态调度**——apelockrt.c 新增 dyn_unlock：密钥派生/HMAC/流解密/marshal 反序列化（PyMarshal_ReadObjectFromString）/co_code 指纹校验全内化于 .pyd，Python 层 hook marshal.loads 彻底失效（对照实验：函数被调用后仍 BODY_SEEN=False）；加载器自动探测 apelock_runtime（无则回退 Python 调度）；条目格式 v2（去 zlib，C 端零压缩依赖）；修复深检 FunctionType 类型级误报（getset_descriptor）与 _apGd 别名顺序。C 端 AES-GCM 移 v0.7-3（需独立差分台）。
- **v0.7.1**（2026-10-23）：**函数级动态加解密 `--dyn cache/strict`**——白名单模块级函数从主 code 树抽出逐函数独立加密（PRF 条目 + HMAC），存根调用时才解密重建（cache=首调缓存 / strict=每次解密+用后擦除），整包 exec 的"一次 dump 全拿"攻击面消除（对照实验：exec 后不调用任何函数，整包版 hook marshal.loads 可见函数体、dyn 版不可见）；**完整性自校验**：条目内嵌 sha256(co_code) 指纹，运行时校验防 patch/替换；约束：--rt py + --cipher prf、构建端 3.9+；白名单外（装饰器/生成器/闭包/类方法/非常量默认值）自动回退整包并写入 trace；已知边界：_apUnlock 的 Python 层 marshal.loads 可被 hook 截获被调用函数（消除= v0.7-2 C 化调度）。tests/test_v070.py 9 项；设计稿 docs/V07_函数级动态加密设计.md
- **v0.6.1**（2026-10-23）：P2 落地 —— Python 3.13/3.14 实测通过并纳入 CI 矩阵；新增 `apelock doctor` 环境自检、`apelock harden`（ProGuard/R8/ConfuserEx/dotfuscator 适配）、`benchmarks/benchmark.py`、`docs/COMPATIBILITY.md`、`docs/BENCHMARKS.md`、`tests/test_p2.py`、MIT `LICENSE`；明确 Java/C# 仍是源码级预处理，编译后加固交给专业工具；构建端最低版本降到 **3.6**（`dataclasses_compat` 兼容层 + `compat.run_proc`，3.6/3.7 为源码级支持、未进回归矩阵）。
- **v0.6.0**（2026-10-23）：P0/P1 大批量落地 —— Nuitka 原生编译、项目级 RFT（方法/属性/`__all__`/`*`）、控制流平坦化、字符串 include/exclude/min-len 与 f-string、`--assert-call`/`--assert-import`、`--private`/`--restrict`、anti-dump/anti-VM、许可证 v3（`license_id`/`not_before`/`features`/吊销/产品）、NTP/HTTP 时间源、组合指纹、外部密钥、PyInstaller/Nuitka/wheel 打包、`apelock.json` 钩子、`--ci`、Tkinter GUI；C 运行时同步支持 v3/时间/指纹/外部密钥/anti-VM/安全擦除；新增 `tests/test_v060.py`。
- **v0.5.1**（2026-10-22）：构建端最低版本降到 **Python 3.8**（移除 `ast.unparse` / `random.randbytes` 依赖，新增 `compat.py`）；修复 `__future__` import 与 docstring 共存、加载器 import 与跨模块重命名不一致、`keyword.softkwlist` 缺失等问题；C 运行时补 32 位 u128 回退；`--license` 无 cryptography 也能解析公钥。
- **v0.5.0**（2026-10-22）：新增 Java / C# 源码级后端（注释剥离、字符串加密、保守局部变量重命名）；`--lang` 与混合目录；javac / Roslyn 构建自验证；多语言回归测试。
- **v0.4.0**（2026-09-23）：C 运行时硬保护（阶段二核心）；Ed25519 验签迁入 C 并差分验证；许可证 v2 INI 格式；build-runtime 命令；导入语义修复。
- v0.3.0（2026-09-22）：Ed25519 许可证体系、机器绑定、有效期、保守重命名、PRF 流加密（修 XOR 已知明文弱点）。
- v0.2.0（2026-09-22）：首发，字节码加壳+字符串加密+完整性校验。
