# ApeBox vs Virbox Protector 对标分析（2026-12，v1.11.79 更新）

> 对比对象：**ApeBox 单独**（Rust 用户态轻壳，Cargo workspace v1.0.0）vs
> **Virbox Protector**（深盾科技，当前主线 VBP 4）。
> 不是 apelock 全家桶对比；全家桶（Python/Java/C#/MCU 代码线）见
> [COMPARISON_VIRBOX.md](COMPARISON_VIRBOX.md)。
>
> 本轮基线：
> - Virbox：[产品总览](https://shell.virbox.com/)、
>   [VBP 4 产品简介](https://h.virbox.com/vbp/product-intro)、
>   [VBP 4 发版记录 4.0.0.23521（2026-10-29）](https://h.virbox.com/vbp/product-intro?tab=versions&version=vbp4&doc=features)、
>   [VBP 3 发版记录 3.6.1.23009（2026-07-27）](https://h.virbox.com/vbp/product-intro?tab=versions&version=vbp3&doc=features)、
>   [Virbox LM 产品体系](https://lm.virbox.com/)、
>   [Protector 产品页](https://lm.virbox.com/products/protector.html)。
> - ApeBox：`apebox/README.md`、`apebox/crates/*/src/`、`.github/workflows/apebox-build.yml`。
>
> 判定口径：只把**双方都有对应物**的能力列为"真对比"；把"层外职责"
> （各自另一半）单列，避免拿 apelock 的能力冒充 apebox 的能力。

## 一、一句话定位（未变）

**Virbox 是「改造被保护程序本身」的加固平台**：吃进 PE/ELF/Mach-O/DEX/
.NET/Java/Unity 等，对代码做虚拟化、混淆、SMC 加密与压缩，吐出仍可独立
运行的加壳二进制。VBP 4 进一步强化 PE 防脱壳/防脱授权、DS 模块安全、
关键密钥保护，并加入 AI 逆向分析防护。

**ApeBox 是「包装交付物」的容器壳**：吃进一个目录（apelock 产物 + 资源 +
许可证），吐出 ABX 容器，由 `apebox run` 校验—解密—受控运行—擦除。
**它不修改、也不理解被保护物的代码**——代码保护是 apelock 的职责。

双方唯一交集仍是「外壳加密 + 授权验证 + 数据保护 + 运行边界」这一层。

## 二、本轮相对旧版（2026-10）的结论变化

| 项 | 旧版结论 | 当前状态 |
|---|---|---|
| 容器真实性 | 清单 HMAC 密钥在无密钥三元组时为公开常量，可伪造 | **已关闭**：APEXSIG1 trailer（Ed25519，Python 签名 / Rust verify-only）；`run` 与自解压 exe **fail-closed** |
| Ed25519 常时化 | 未常时化 | **已关闭**：标量乘改 double-and-add-always + 条件交换，RFC 8032 向量与旧实现逐点差分（`ed25519.rs`） |
| .ape 资源 | v1/v2 解锁 | **已扩展**：v3（清单加密 + 指纹脱敏）兼容解锁，压缩条目内置纯 Rust inflate |
| Authenticode | 仅 `verify-sign` | **已扩展**：`sign`（PFX 来自参数/环境变量/base64，临时文件作用域守卫）+ RFC 3161 时间戳 + `verify-self` 自身 PE 校验 |
| 运行时分发 | 手工 | **已扩展**：`runtime install/fetch`，下载可用 `--sha256` / `APEBOX_RUNTIME_SHA256` 钉扎 |
| 单 exe | 已实现 | 保持：`pack --exe` 自解压，CI 三平台预编译件；自解压运行同样必须验 APEXSIG1 |
| GUI / 性能可视化 | CLI only | **v1.11.74 已收窄**：`apelock webui` 增加 ApeBox 面板 + 阶段耗时条形图；但只是壳层耗时，不是 Virbox 的函数级性能分析 |
| 运行期防护 / 授权绑定 | VBP 4 内核级 RASP + 防脱授权 | **v1.11.75 已收窄**：用户态 RASP-lite + `--revoke-file` + `--bind-license-id` + macOS `P_TRACED`；**v1.11.84 P9 可选 Windows 伴生守卫**（独立签名，非核心）收窄非管理员 dump 路径；管理员/内核等价仍不追 |
| Virbox 基线 | VBP 3.x | **升级**：VBP 4（4.0.0.23521，2026-10-29）新增 AI 逆向防护、PE 防脱壳/防脱授权、DS 加固、CLI 应用级加固 |
| 反调试 / 密钥根 / 审计 | 仅探测 `P_TRACED` | **v1.11.81**：三平台反 attach 加固 + macOS 反 VM + CI 实机；`hwroot` 接 TPM2/DPAPI/Keychain，quote/PCR + 三级派生 + 外部 SE helper；审计委托包与 fuzz（报告仍须外部机构出具） |

结论变化：ApeBox 在**容器真实性、密码学实现质量、签名/下载自动化**上又
收窄了一截；Virbox 则向 **AI 逆向防护与授权防剥离**演进。两侧前进方向不同，
交集层的差距没有扩大也没有消失。

## 三、壳层逐项对比（真对比）

| 能力 | Virbox Protector 4 / 3.6 | ApeBox v1.0 | 判定 |
|---|---|---|---|
| 加壳对象 | PE/ELF/Mach-O/DEX/.NET/Java/Unity/ARM Linux 等原生或中间产物 | 任意文件目录 → ABX v1（完整性）/ v2（加密）容器 | 形态不同：改二进制 vs 封装目录 |
| 代码加密 | SMC：函数执行时才解密；资源加密；智能压缩（动态密码阻自动脱壳） | 逐文件 PRF 加密（key = SHA256(seed‖nonce‖ctx)，ctx = 指纹‖外钥‖code_seed，与 apelock/APE-Asset 同根），每文件独立 seed/nonce（OS CSPRNG） | 同级用户态机制；Virbox 与执行流耦合更紧 |
| 完整性 / 真实性 | 壳自校验、内存校验、防篡改；VBP 4 加强 PE 防脱壳/防脱授权 | 清单 HMAC + 逐文件/逐块校验 + 解锁内容与清单交叉核验 + **APEXSIG1 Ed25519 容器签名**；`run`/自解压验签失败拒启 | 真实性 ApeBox 显式可审计；Virbox 生态内置 |
| 运行边界 | 加壳程序直接运行，壳透明解密 | `apebox run`：验容器签名/许可证 → 用户态反调试 → 受控临时目录提取 → 运行入口 → **覆写擦除**；`--asset` 同域解锁资源 | Virbox 无感体验更好；ApeBox 擦除与授权门禁显式可见 |
| 反调试 / 防 dump / RASP | 驱动级 AntiHackShield、反注入、内存保护、运行时风险统计；VBP 4 加强防脱壳/防脱授权 | 用户态 `IsDebuggerPresent`/`CheckRemoteDebuggerPresent`（Win）、`TracerPid`（Linux）、macOS `P_TRACED`；**v1.11.75 RASP-lite 周期复检 + 失败终止**；**v1.11.79 `harden()` 反 attach**（macOS `PT_DENY_ATTACH` / Linux `PR_SET_DUMPABLE=0` / Win `ThreadHideFromDebugger`）+ macOS 反 VM + 三平台 CI 实机 `doctor --harden` | **品类差**，等价能力不追；用户态可被 root 绕过，只提高成本 |
| 代码虚拟化 / 混淆 | 核心能力：函数级虚拟化、花指令/非等价变形、代码加密、VBP 4 AI 逆向防护 | **完全没有**（设计如此，apebox 不碰代码） | 本质差；由 apelock（`--vm`/`--rt c`/RFT/flatten）承担另一层 |
| 数据 / 资源保护 | DS Protector（数据、资源、脚本加密分发） | 解锁 apelock APE-Asset v1/v2/v3，`run --asset` 携带分发，与许可证同一信任根 | apebox 独有「代码/资源/交付同密钥链」 |
| 代码签名 | 生态内置，签名/加固流程一体 | `verify-sign`（WinVerifyTrust）+ `sign`（signtool 包装，自备 PFX，支持 secrets 注入与 RFC 3161 时间戳）+ `verify-self` | 形态对齐；Virbox 更省心，ApeBox 不持有证书 |
| 许可证校验 | Virbox LM：云许可 / 软许可 / 硬件锁 / 授权码 / 私有化授权中心 / APM 风控 | 只验签 apelock `.lic` v3（多机绑定、生效期、到期、吊销快照），**签发不在 apebox**（在 apelock ops/ci-keygen/licserver） | Virbox 运营闭环强；ApeBox 自主、可审计 |
| 机器绑定 | EAL5+ 安全芯片锁、硬件时钟锁、远程升级/丢锁锁定 | 与 apelock 同公式软件指纹，跨语言差分锁定 | 硬件 vs 软件，不追硬件 |
| GUI / 自动化 | 完整 GUI（逐函数勾选、性能分析）+ 命令行 + 配置文件 | CLI + `doctor`；**v1.11.74 起有本地 WebUI 面板与壳层阶段耗时图**（`--trace` JSON 驱动） | GUI 形态已补；函数级性能分析仍属代码层，不对标 |
| 平台宽度 | Win/Linux/ARM Linux/macOS/Android/Harmony/iOS；多种语言与框架 | Win x64 / Linux x64 / macOS arm64 预编译；任意 Rust target 可自编；三平台均有反调试探测（macOS 自 v1.11.75 起 `P_TRACED`，v1.11.79 起另有反 attach / 反 VM） | 大差距，明确不追移动端/信创 |
| 供应链 | 闭源商业黑盒 | **零第三方 crate**（SHA/HMAC/Ed25519/容器/inflate/FFI 全自研），RFC 向量 + apelock 跨语言差分 | ApeBox 独有优势 |
| 授权模式 | 商业授权 | MIT / 免费 | ApeBox 优势 |

## 四、层外职责（各自另一半，避免混淆）

| | Virbox | ApeBox |
|---|---|---|
| 代码保护 | 内置虚拟化/混淆/SMC/压缩一体，覆盖多语言 | **不负责**——由 apelock 承担（Python 侧 `--rt c`/`--vm`/`--dyn`/RFT/flatten；Java/C# 侧源码级混淆 + AST 整数混淆/保守 if 链平坦化 + 外接加固） |
| 授权运营 | Virbox LM 云/软/硬许可、发码、统计、远锁、APM 风控 | **不负责签发**——apebox 只验签；签发/吊销在 apelock `ops`、`ci-keygen`、`licserver` |
| 容器与资产 | DS Protector | ABX 容器 + APE-Asset 解锁（同信任根） |

## 五、真实差距清单（按重要性）

1. **无代码变换能力（本质差，设计使然）**：把 apebox 当独立加壳器用于原生
   exe，只有容器加密 + 授权门禁，**没有抗逆向的代码层强度**。
   必须与 apelock（或其他混淆器）搭档；这是组合定位，不是待修 bug。
2. **内核级防护缺失**：Virbox 有驱动反调试/RASP/反注入，VBP 4 还加强
   防脱壳/防脱授权与 AI 逆向防护；apebox 是用户态，可绕过。
   **v1.11.75 已补用户态 RASP-lite**（周期复检容器/许可证/文件/调试器，
   失败终止）与许可证绑定、吊销表接入；**v1.11.79 又把三平台反 attach
   加固、macOS 反 VM 和 CI 实机验证补齐（详见第 6 条）**。仍不等价内核驱动。
3. **平台与语言宽度**：无 Android/Harmony/iOS/信创/ARM Linux，无 Java/.NET/
   Unity 原生加固；容器只跟 apelock 产物走。不追。
4. **授权形态与运营台**：**v1.11.78 已补运营侧五项**——无云签名式离线
   激活（`license request/sign-req/install`，nonce 绑定防挪用）、软许可
   策略层（种类/席位/宽限/功能授权）、硬件锁抽象（file 令牌 / cmd 厂商桥 /
   pkcs11）、私有化授权中心（init + TLS + systemd/docker/nginx 交付资产）、
   APM 闭环（白名单埋点 → spool → `/api/usage` → 闭环报表）。
   **v1.11.80 再进一步**：SQLite 默认存储 + 租户隔离 + SSE 实时看板
   （`/api/stream`、`/ui/apm`），1 万条 `/api/stats` p95 83 ms。
   仍不等价 Virbox LM 的部分：**没有商业加密狗的固件与驱动**（我们只做
   绑定与校验链路，狗内密钥与强度取决于所接厂商），也没有云端多副本
   HA（当前仍是单进程部署）。
5. **GUI 与可视化性能分析**：**v1.11.74 已补 GUI 形态**（本地 WebUI +
   壳层阶段耗时图，最近 20 次均值）。仍未对齐的是 Virbox 的**逐函数**
   性能统计——那需要代码层插桩，不是 apebox 壳层能采集的。
6. **macOS 反调试**：**v1.11.79 已补齐并实机验证**。需要更正一处旧描述：
   macOS 分支自 v1.11.75 起就不是空实现（`sysctl(KERN_PROC_PID)` 读
   `P_TRACED`）；v1.11.79 补的是三块真正缺的东西——**附加前加固**
   （`PT_DENY_ATTACH`，另两平台为 `PR_SET_DUMPABLE=0` /
   `ThreadHideFromDebugger`）、**macOS 反 VM**（`hw.model` +
   `kern.hv_vmm_present`，此前直接返回 false）、**CI 实机验证**
   （`apebox doctor --harden` + 纯函数单测）。仍是用户态方案，可被绕过，
   不构成硬边界。
7. **密钥保护的硬件根**：**v1.11.81 协议层补齐**。`apelock/hwroot.py`
   提供 TPM 2.0（EK 公钥哈希 + seal/unseal）、Windows DPAPI、macOS Keychain，
   并接入 `--dongle hwroot` 许可绑定；`hwroot_attest.py` 增加 quote/PCR/AK
   指纹验证，`hwroot_keys.py` 派生产品/租户/会话密钥，`se_helper.py` 定义
   外部 Secure Enclave helper 协议。**仍不等价 Virbox VBP 4**：没有
   CC/EAL5+ 认证硬件、ApeLock 不内置 SE、helper 签名由用户负责，
   且 root/管理员在本机仍可解密——我们防的是跨机拷贝。
8. **独立审计与生产案例**：**仍未进行第三方审计**，也不打算用文档冒充。
   v1.11.79 把「可被审计」做到位：`scripts/audit_bundle.py` 生成 SBOM +
   逐文件哈希 + 文档快照 + 可复核 manifest（CI 出 artifact），
   `docs/AUDIT_READINESS.md` 给出范围/流程/选型/验收与客户问答，
   `docs/CLAIMS.md` 明确禁止「已通过审计/认证」类表述。
   **审计报告只能由外部机构出具**；生产案例数量差距同理，不是代码问题。

### 当前状态一页表（v1.11.83）

| 差距 | 状态 | 判断 |
|---|---|---|
| 代码变换 / 函数级虚拟化（VBP 核心） | ⚠️ 外接闭环（v1.11.83） | apebox 不碰代码；apelock 侧 `bcprotect` 只生成 Virbox CLI 计划/校验/证据，虚拟化仍由外部工具提供，不归属于 apebox/ApeLock 自研能力 |
| 内核级反调试 / RASP / 防脱壳 / AI 逆向防护 | ❌ 品类差（P7 用户态收窄） | 用户态 `harden` + RASP-lite + 三平台 CI 实机；**v1.11.82 P7**：解密页 `MADV_DONTDUMP`/`PAGE_NOCACHE`+清零、函数/IAT 基线复检、注入模块黑名单（`docs/ANTI_UNPACK_HARDENING.md`）；只提高成本，不是内核级防脱壳 |
| 移动端 / 信创 / 多语言原生加固 | ❌ 不追 | 无 Android/Harmony/iOS/信创/ARM Linux 产物 |
| 硬件密钥根 | ⚠️ 协议已补、强度不对齐 | 三后端 + quote/PCR + 三级派生 + 外部 SE helper；无认证硬件，不内置 SE |
| 授权运营台 / 多租户 / SLA | ⚠️ 部分 | SQLite 多租户 + SSE 看板已有；单进程、无多副本 HA、无商业支持 |
| 独立审计 / 生产案例 | ❌ 非代码可解 | 委托包 + Python API fuzz 已备，C15 仍 ❌；报告只能由外部机构出具 |
| GUI / 性能可视化 | ✅ 形态已补 | WebUI 阶段耗时图 + ApeLock 构建函数 profile；不插桩被保护代码 |
| 容器真实性 / 签名 / 反调试探测 / 审计准备度 | ✅ 已补 | APEXSIG1、RFC 8032 差分、`--sha256` 钉扎、三平台 `doctor --harden`、委托包 |

## 六、ApeBox 独有 / 领先项

1. **一条信任根贯穿三层**：同一把 Ed25519 密钥的 `.lic`、同一指纹公式、
   同一 ctx 派生覆盖代码（apelock）、资源（APE-Asset）、交付容器（ABX）。
2. **零依赖可审计**：全自研密码学（FIPS 180-4 / RFC 4231 / RFC 8032 向量 +
   常时化标量乘 + 与 apelock 五份实现互差分），供应链面极小。
3. **显式受控运行**：临时目录提取 + 用后覆写擦除 + 资产同域解锁，安全边界
   可见、可测；`run`/自解压对未签名容器 fail-closed。
4. **Authenticode 验证独立可用**：不依赖购买 Virbox 生态即可做系统级签名验证。
5. **零成本 + MIT + 三平台预编译件**。

## 七、结论与选型建议

```text
Virbox = 虚拟化 + 混淆 + SMC/压缩 + 外壳 + 授权运营 + 数据保护（一体化商业黑盒，含驱动级防护）
apebox = 容器加密 + 容器签名 + 授权验签 + 数据解锁 + 受控运行（用户态开源壳）
          ↑ 代码层由 apelock 补齐（--rt c / --vm / --dyn / RFT / flatten）
```

- 需要**原生多语言加固、内核级对抗、硬件锁/云许可、GUI 运营**：选 Virbox。
- 需要**Python 应用交付、密钥自主、源码可审计、与 apelock 一条信任根**：
  选 apelock + apebox。
- 两者可组合：apelock 保护 Python 逻辑 → apebox 打包交付 → 对原生模块
  另行使用 Virbox；密钥体系各自独立，互不依赖。
- GUI 形态与壳层性能可视化已于 v1.11.74 补齐；内核驱动、移动端、
  函数级性能分析仍列为产品品类差异，不是 apebox 路线图缺口。
- 可实施项与验收标准见 [VIRBOX_ALIGNMENT_PLAN.md](VIRBOX_ALIGNMENT_PLAN.md)；
  文中明确区分「可代码闭环」「架构决策门」「非代码可解」三类，不把组合方案写成能力。
