# ApeLock vs Virbox Protector 对标分析（v1.11.92 更新）

> 对比基准：**Virbox Protector（VBP 4 主线，VBP 3.6 并行维护）** vs
> **ApeLock + ApeBox v1.11.79**（Python / Java / C# 源码线 + Rust 用户态壳）。
> Virbox VBP 4 公开口径：[产品总览](https://h.virbox.com/vbp/product-intro)、
> [更新日志](https://h.virbox.com/vbp/blog)：加强 PE 防脱壳 / 防脱授权、
> DS 模块安全、AI 逆向分析防护；VBP 3.6 增加 .NET/PE 强制堆栈保护、
> Java VME 对 lambda 的支持与 Python 3.14。
> Virbox 侧依据：[命令行保护文档](https://h.virbox.com/vbp/docs/VBP_Con_Use/cmd-new)、
> [Java 保护三层机制](https://zhuanlan.zhihu.com/p/1906672556620096940)、
> [Virbox LM 三授权形态](https://h.virbox.com/docs/virboxlm-intro/Testing_Quik_Start)、
> [精锐5 加密锁](https://h.virbox.com/docs/elite5-dongle/Overview)、
> [VBP3 .NET 虚拟化](https://shop.shell.virbox.com/virbox-protector-3-发版！net-虚拟化加密上线)。
> 延续「诚实版」标准。前版（v1.6.0 baseline）见文末附录指向。

## 一、v1.7→v1.11.23 已收窄项（前版差距清单复盘）

| 前版差距 | v1.11.23 状态 |
|---|---|
| 授权运营后台 | **大幅收窄**：licserver（签发/验权/续期/吊销/清单 REST）、签发认证+角色分离（admin/client token）、每 IP 限流、prev-hash 审计链、webui 管理页、renew 自助续期（宽限可配）。仍无多租户/DB/TLS（参考实现边界如实标注） |
| 按客户/按设备密钥运营 | **补齐**：lic-wrap 授权信封（编译后逐机签发，离机不可解密）+ `--customer`（每客户密钥空间隔离）+ 吊销链贯通 |
| 性能基线 | arith 实测入 BENCHMARKS；C-VM 3.3-4.4×；fuzz 基础设施就绪 |
| 模糊测试/内存安全 | **新增**：ASAN/libFuzzer harness 罩 C 攻击面（lic_parse/b64/ed25519/prf/hmac），CI job + 本机 MSVC ASAN 实测 |
| 逐函数策略 | 扩展：[protect.arith/attrcrypt/strings] 模块级排除（dyn/vm/flatten 原有函数级） |
| 多 Python/平台运行时 | **补齐**：runtime-pack（多 ABI 共存）+ `pack --use-runtime`（构建机免编译） |
| BCC 签名强度 | **收窄**：.pyd 自引用 sha256 → vendor Ed25519 外部签名（绕 sha 层仍拦截，实测） |
| 易用性 | doctor --fix、webui licserver 页、examples/ 三套、build/env 分阶段命令 |

## 二、Java/C# 专项深评（本轮重点）

### 2.1 Virbox 的 Java/C# 三层保护

| Virbox 机制 | 层面 | 说明 |
|---|---|---|
| **DS**（文件级加密） | 存储形态 | jar/war/class 文件直接加密，运行时受控解密加载 |
| **BCE**（方法级加密） | 存储形态 | 方法体加密，调用时解密 |
| **VME**（代码虚拟化） | 执行形态 | 方法翻译为自定义 VM 指令（CLI `--java-vme`），核心强度 |
| 授权绑定 | — | 与 Virbox LM 三形态（云锁/软锁/加密狗）联动，锁内许可/限时限次限模块 |

### 2.2 ApeLock 能力基线（v1.11.23 起，后续增强见第三节）

| 能力 | Java | C# | 证据 |
|---|---|---|---|
| 字符串加密（XOR+Base64+注入解码类） | ✅ | ✅ | langs/java.py、csharp.py |
| 标识符重命名（含参数、跨文件类名 v1.6） | ✅ | ✅ | clike_rename.py（623 行） |
| 编译自验证（javac --release / Roslyn） | ✅ | ✅ | verify.py（工具缺失 SKIP） |
| **许可证门禁代码生成**（licgate） | ✅ 三级验签后端：JRE15+ → BouncyCastle 反射 → **纯 Java BigInteger（JRE8 零依赖）** | ✅ BC 反射 → **纯 C# fallback** | licgate.py（818 行） |
| 机器绑定/有效期/吊销/生效期（门禁内） | ✅ | ✅ | 同上 |
| 外部加固接装 | ✅ ProGuard/R8 | ✅ ConfuserEx/Dotfuscator | harden.py |
| 按客户派生（--customer） | ❌（Python 专属：ctx/mask） | ❌ | — |
| lic-wrap 信封 | ❌（无加密载荷可解） | ❌ | — |
| 控制流平坦化 / arith / VM / BCC | ⚠️ 源码级：**表达式 AST 的整数混淆** + **保守 if 链状态机平坦化**（P1）；无字节码级 VM/BCC | ⚠️ 同 Java 的源码级 arith/平坦化；无 IL 虚拟化 | 架构边界（AST 只覆盖表达式与简单分支，不是 BCE/VME） |

### 2.3 差距判定（诚实分级）

| # | 差距 | 级别 | 可否代码补齐 | 评估 |
|---|---|---|---|---|
| 1 | **BCE/VME 对应物缺失**（字节码级方法加密/虚拟化） | 代差 | ❌ 架构级——需要 Java agent/自定义 ClassLoader（解密加载 class）或 .NET CLR hook。Virbox 是十年商业件 | 不追整体；BCE 的"方法体加密+运行时解密"可用 **Java 源码级 dyn 思路**近似（加密方法体字符串 → 反射编译？Java 无 eval——**不可行**，如实不追） |
| 2 | **jar/war 直接加密**（DS 对应） | 代差 | ❌ 同上（需自定义 ClassLoader + 受控运行） | 组合方案：ApeLock 源码混淆 → 用户构建 → Virbox DS 加壳（外接） |
| 3 | 整数常量混淆（arith 移植） | 混淆差距 | **已关闭**：v1.11.24 完成 clike arith 移植；v1.11.77 再升级为表达式 AST 级整数混淆（`langs/clike_expr.py`），跳过 `case` 标签 / `static final` / `const` | 源码级混淆深度已接近可补齐上限，但不是 VME |
| 4 | 门禁 × 混淆联动（keep 规则） | 工程缺口 | **已关闭**：v1.11.24 起 `harden_keep.py` 作为 keep 规则单一真源，ProGuard/R8/ConfuserEx/Dotfuscator 共用 | 已覆盖解码类 / licgate 注入类 |
| 5 | 编译自验证 + GBK 修复 | 工程 bug | **已关闭**：v1.11.24 修 GBK 解码；v1.11.77 修「输出路径被当成 javac 输入」，按 public 类型派生规范文件名后编译 | javac 1.8 / Roslyn 实测通过 |
| 6 | deliver 多语言贯通 | UX | **已关闭**：v1.11.26 `deliver` 支持 java/csharp 目标，串起 pack→verify→licgate→harden→.lic→清单 | 命令级闭环 |
| 7 | 加密锁硬件形态 | 品类 | **部分收窄**：v1.11.78 `file:`/`cmd:`/`pkcs11:` 抽象 + v1.11.79 `hwroot:`（TPM2/DPAPI/Keychain）与 `--dongle hwroot` | 不自研固件/驱动；无 EAL5+ 认证硬件、无 TPM 远程证明、macOS 未用 Secure Enclave |
| 8 | 云授权实时验权 | 品类 | **部分收窄**：v1.11.78 私有化授权中心 + heartbeat 重试/离线降级 + `/api/usage` + `/api/stats`；无云离线激活 nonce 防挪用 | 分钟级心跳，非长连接实时；单进程 JSONL，万级需换 DB |

### 2.4 结论（Java/C# 线）

Virbox 在 Java/C# 的强度来自**字节码/虚拟机层**（DS/BCE/VME），ApeLock 定位是**源码级预处理 + 许可门禁生成 + 专业工具接装**——品类不同，自研 BCE/VME 级强度如实不追。上表 3–6 项已全部关闭（v1.11.24 工程收口 + v1.11.77 AST 级 arith/平坦化 + keep 单一真源 + 编译自验证 + 多语言 deliver）；v1.11.78/79 又补齐授权载体与硬件根。v1.11.83 把「外接专业加固」做成可复核的构建/证据闭环（`apelock bcprotect`），但外部工具的能力不归属 ApeLock。结论不变：ApeLock 的 Java/C# 线 = "源码混淆 + 自主授权门禁 + 外接专业加固"的完整开源替代，**自身强度上限仍低于 Virbox 的 IL/字节码虚拟化**（如实标注）。

## 三、v1.11.24 → v1.11.79 收窄记录（增量）

| 版本 | 收窄项 | 对应差距 |
|---|---|---|
| v1.11.24 | Java/C# arith 移植、harden×licgate keep 联动、GBK 修复、licgate CI 编译验证 | 上表 3–5 |
| v1.11.26 | `deliver` 多语言目标（java/csharp）串起混淆→验证→门禁→加固 | 上表 6 |
| v1.11.73 | 平台/Python 版本对齐：支持矩阵、标准平台名、Darwin sidecar、3.15 转正 | 平台/版本宽度 |
| v1.11.74 | ApeBox WebUI 面板 + 壳层阶段耗时图 | GUI / 可视化（形态） |
| v1.11.75 | RASP-lite、`--revoke-file`、license-id 绑定、macOS `P_TRACED` | 运行期防护 |
| v1.11.77 | Java/C# 表达式 AST 整数混淆 + 保守 if 链平坦化；javac 自验修复 | 混淆深度 / 工程可靠性 |
| v1.11.78 | 无云离线激活、软许可策略、硬件锁抽象、私有化授权中心、APM 闭环 | 授权载体与运营 |
| v1.11.79 | 三平台反 attach 加固、macOS 反 VM、CI 实机验证；`hwroot`；审计委托包 | 反调试、密钥根、信任 |
| v1.11.80 | CLAIMS 门禁 + 多租户 SQLite/SSE 授权中心与 APM；native smoke 路径修复 | 口径防回归、授权运营 |
| v1.11.81 | TPM quote/PCR 验证与三级密钥派生、SE helper 协议；Java DS 原型 No-Go；Python API fuzz；构建函数 profile | 硬件密钥根、信任、可视化、可审计性 |
| v1.11.82 | P7 用户态防脱壳加固：解密页防 dump + 退出清零、函数/IAT 入口基线复检、注入模块黑名单 | 防脱壳成本级收窄（内核级仍不追） |
| v1.11.83 | P8 字节码级外接加固闭环：`bcprotect` 生成 Virbox CLI 计划、执行校验、脱敏证据 | 虚拟化仍由外部工具提供；自研 No-Go 不变 |
| v1.11.84 | P9 可选 Windows 伴生内核守卫：对已登记 PID 剥读/写/操作内存与线程上下文句柄；`apebox guard` 安装/状态；`--guard=auto\|require\|off` | 非管理员内存转储路径收窄；管理员/内核档仍不追 |

## 四、当前差距总览（v1.11.86，按优先级）

| 差距 | 状态 | 依据 | 边界 / 下一步 |
|---|---|---|---|
| Java/C# **BCE / VME / IL 虚拟化** | ⚠️ 外接闭环已补（非内建） | `apelock bcprotect` 按 Virbox 官方 CLI 生成 Java BCE / Java VME / .NET IL 虚拟化计划、执行校验、脱敏证据；P3 自研原型 No-Go 不变 | 虚拟化强度仍由外部工具决定；ApeLock 不分发工具/许可证/运行时，不核验外部工具签名 |
| jar/war 直接加密（DS 对应） | ⚠️ 原型 + No-Go | `apelock ds pack` 可运行，`docs/DS_JAVA_SPIKE.md` 有可复现绕过与 Go/No-Go | 生产仍走源码混淆 → 外接专业壳；禁止宣称自带 DS/BCE |
| 内核态对抗 / 防 dump | ❌ 品类差距（P7 用户态 + P9 可选 Windows 伴生组件收窄） | 用户态 `harden()` + RASP-lite + 逐文件校验 + **P7 解密页防 dump / 函数&IAT 基线 / 注入模块黑名单**（`docs/ANTI_UNPACK_HARDENING.md`）；**P9 可选 `ApeBoxGuard.sys`** 对已登记 PID 剥读内存/线程句柄，入口进程挂起创建后恢复（`docs/KERNEL_GUARD_WINDOWS.md`） | 核心不含驱动；P9 是独立签名伴生组件，仅 Windows，管理员/内核/DMA 仍可绕过；不承诺绝对边界 |
| Android / Harmony / iOS / 信创 | ❌ 未覆盖（不追） | Xinchuang 仅出 `untested` 兼容矩阵；无移动端产物 | 原生层用 Virbox，Python 层用 ApeLock，密钥链独立 |
| 硬件密钥根 | ⚠️ 协议收窄 | `hwroot` + `hwroot_attest`（quote/PCR/AK/nonce）+ `hwroot_keys` + `se_helper` | 无 EAL5+ 认证；swtpm 覆盖协议，实机/SE 外部依赖；不内置 SE |
| 授权运营规模 / 多租户大盘 | ✅ 形态对齐 | SQLite 多租户 + SSE + APM；1 万条 `/api/stats` p95 83 ms | 单进程部署，多副本 HA / 异地容灾不在范围 |
| 独立审计 / 生产案例 / 商业 SLA | ❌ 非代码可解 | `audit_bundle.py` + Python API fuzz 只降低委托成本，C15 仍 ❌ | 预算 → 选机构 → 冻结 tag 委托 → 修复复测 |
| 函数级性能分析 | ⚠️ 形态收窄 | `apelock --profile` 构建进程函数计数/耗时 + WebUI 本地图表 | 不含被保护代码 profile（插桩会破坏反调试语义）；纯 Python 腿开销 worst case 已披露 |
| 容器真实性 / Ed25519 常时化 / 签名下载 / 反调试探测 / Java/C# 工程链 | ✅ 已关闭 | APEXSIG1、RFC 8032 差分、`runtime fetch --sha256`、三平台 `doctor --harden`、上表 3–6 | 保持回归，不再列为差距 |

> 口径：状态标 ❌ 的一律不作为“已对标”宣传；标 ⚠️ 的在对外材料里必须写明边界，详见 `docs/CLAIMS.md`。
> 可代码闭环的差距按 [VIRBOX_ALIGNMENT_PLAN.md](VIRBOX_ALIGNMENT_PLAN.md) 的 P0→P5 状态跟踪；
> 架构级与组织级差距在该文档里单独列为决策门 / 不对齐项。

---

# 附录：v1.6.0 基线对标（历史版本，2026-10）

> 对比基准：**Virbox Protector（VBP 3.x，深思数盾/深盾科技）** vs
> **ApeLock v1.6.0 + ApeBox v1.0**（Rust 壳线）。
> Virbox 侧依据：[官方发版日志](https://h.virbox.com/vbp/blog/updatenote)、
> [VBP 3 .NET 虚拟化发布](https://shop.shell.virbox.com/virbox-protector-3-发版！net-虚拟化加密上线)、
> [产品页](https://lm.virbox.com/products/protector.html)、
> [发展史（知乎）](https://zhuanlan.zhihu.com/p/2057887125333349511)、
> [代码虚拟化介绍](https://lm.virbox.com/articles/original/article-58.html)。
> 本文延续「诚实版」标准：本轮（v1.3→v1.6）已收窄的差距明确标注。

## 一、定位：仍是两个品类，但边界在靠近

| | Virbox Protector (VBP 3) | ApeLock + ApeBox |
|---|---|---|
| 保护层级 | **OS 加载层**：PE/ELF/Mach-O/DEX 整体加壳，内核级驱动反调试、RASP | **Python 运行时层**（字节码/AST）+ **Rust 用户态壳**（apebox：交付容器/许可证/受控运行） |
| 形态 | 商业闭源产品 + 云许可/加密狗 | 开源（MIT）工具链，Python 线 + Rust 壳线 |
| v1.6 变化 | VBP 3 把虚拟化扩展到 **.NET Native 层**、**Android DEX** | apebox 补上了「原生交付壳」层：ABX 加密容器 + Authenticode + 受控运行 |

品类差异未变：Virbox 是内核级加固平台，ApeLock 是可审计的自主保护工具链。
但 apebox v1.0 后，ApeLock 侧首次拥有了「交付物整体加壳运行」的对应物。

## 二、能力矩阵（v1.6.0）

### 2.1 保护技术

| 能力 | Virbox VBP 3 | ApeLock v1.6 | 差距评估 |
|---|---|---|---|
| 代码虚拟化 | ✅ C 级 VM，x86/x64/arm32/arm64；**VBP3 扩展至 .NET Native 层、Android DEX** | ✅ `--vm` 随机化 ISA；纯计算子集 C 化（等速）；全集 Python 栈机（慢 50-100×）；**构建端 3.11–3.14 四版本** | **仍是最核心差距**：Virbox 多语言多架构 C 级 VM vs ApeLock 单语言（Python）、解释器全集未 C 化、未红队检验 |
| 高级混淆 | ✅ 8 项策略引擎 | ✅ 平坦化+字符串过滤+RFT（模块/函数/类/方法/属性/`__all__`）+ dyn（明文窗口收敛） | 同级偏 ApeLock（RFT 范围更宽） |
| 外壳加壳/压缩 | ✅ 智能压缩+加壳 | ✅ apebox ABX v2 **加密容器**（PRF+HMAC，同 APE-Asset 信任根）+ 受控运行（临时目录+擦除） | apebox 补齐了形态；强度仍是用户态 |
| 反调试/反注入/防 dump | ✅ **内核级驱动** + RASP | ⚠️ 用户态：IsDebuggerPresent/TracerPid、环境完整性检测、缓冲擦除、apebox 反调试 | 品类级差距（驱动 vs 用户态），不追 |
| **逐函数保护策略** | ✅ GUI 逐函数勾选虚拟化/加密 | ✅ `apelock.toml` [protect.vm/dyn/flatten] include/exclude/**require**（构建期失败即报） | **本轮收窄**：控制语义对齐（CLI/TOML vs GUI） |
| 函数级动态解密 | ❌ 无公开对应 | ✅ `--dyn cache/strict`（strict 用后擦除；热调用开销实测 ~5%） | ApeLock 独有 |
| Java/C# 保护 | ✅ 源码+字节码级，**.NET 虚拟化** | ⚠️ 源码级预处理 + **跨文件类名重命名** + **AST 整数混淆 / 保守 if 链平坦化**（P1）+ ProGuard/R8/ConfuserEx/Dotfuscator 适配 | Virbox 明显强（字节码/IL 虚拟化 vs 源码级 AST + 外部工具适配） |
| 一键默认 | ✅ 无脑加壳 | ✅ `apelock lock` 推荐组合一键（rt c+strings+flatten+dyn+private） | **本轮收窄** |

### 2.2 授权体系

| 能力 | Virbox | ApeLock v1.11.78 | 差距评估 |
|---|---|---|---|
| 授权载体 | 云许可/软许可/精锐5 加密狗 | 软许可（Ed25519 签名件）+ **无云离线激活** + **硬件锁绑定**（file/cmd/pkcs11） | 载体齐全；狗是抽象层不是自研固件 |
| 云端运营后台 | ✅ 发码/统计/远程锁定 | ✅ **私有化授权中心**（`license center init` → TLS + systemd/docker/nginx 交付资产 + 签发/续期/吊销/统计；v1.11.80 起 SQLite 多租户 + SSE 实时看板，1 万条统计 p95 83 ms） | 同级（私有化 vs SaaS；单进程部署，非多副本 HA） |
| 周期验权（运行中） | ✅ 云侧实时 | ✅ C 端 check-on-use + py 守护线程 + `licclient.heartbeat`（重试/离线降级/4xx 不放行） | 同级偏 ApeLock（离线也能按宽限运行） |
| 使用统计/APM | ✅ 云端大盘 | ✅ **白名单埋点**（8 字段，指纹加盐哈希）→ spool → `/api/usage` → 闭环报表（签发/活跃/采用/流失） | 有闭环，无可视化大盘；隐私更强 |
| 多机绑定 | ✅ | ✅ 席位制：`seats=N` = 允许绑定的指纹个数上限 | 同级 |
| 吊销/生效期/功能位/CI 计数 | ✅ 云侧 | ✅ license_id 吊销表/not_before/features/ci=N | 同级偏 ApeLock（可审计） |
| 供应商锁定 | **高**（云+狗+私有协议） | **零**（MIT，标准密码学，狗可换厂商） | ApeLock 决定性优势 |

### 2.3 资源与 AI 保护

| 能力 | Virbox (DS Protector) | ApeLock v1.6 | 差距评估 |
|---|---|---|---|
| 数据/模型加密 | ✅ 密钥注入壳 | ✅ APE-Asset（代码侧种子+分块随机访问+压缩+指纹）；**apebox 原生解锁 .ape**（v1.5）+ `run --asset` 携带分发 | **本轮反超**：apebox Rust 端解锁+携带运行是 Virbox 无对应公开能力的组合 |
| AI 输出水印 | ❌ | ✅ float32/图像 LSB（**4 轮扩频投票，20% 扰动 0.85**）+ **token green-list 检测器**（v1.6） | ApeLock 独有 |

### 2.4 平台与工程

| 维度 | Virbox | ApeLock v1.6 | 差距评估 |
|---|---|---|---|
| 平台 | Win/Linux/macOS/**Android(DEX/SO)/iOS(.app)**/麒麟/统信 | 三桌面（CPython 3.8–3.14；**VM 构建端 3.11–3.14**） | 移动端+信创无覆盖，明确不追（见选型） |
| 架构 | x86/x64/arm32/arm64 | 随 CPython | 差距 |
| Authenticode | ✅（产品生态） | ✅ apebox verify-sign（WinVerifyTrust）+ sign 包装（自备证书） | **本轮收窄**（形态对齐） |
| 预编译运行时分发 | ✅ 产品内置 | ✅ CI 矩阵（三平台×6 版本）+ `apebox runtime install/fetch` | 收窄（pip 直装子包仍挂起） |
| 性能数据 | 公开丰富 | ✅ benchmarks/compare.py（dyn ~5% 热调用基线） | **本轮收窄**（Virbox 级报告仍需积累） |
| 源码/审计 | 全闭源 | **MIT 全开源** + RFC 向量 + 5 份实现互差分（本轮再抓 3 真 bug） | ApeLock 优势；但**无独立第三方审计**仍是信任差距（v1.11.79 已备委托包，见 `AUDIT_READINESS.md`） |
| 硬件密钥根 | EAL5+ 锁 / 驱动级密钥保护 | TPM 2.0 EK 绑定 + seal/unseal、DPAPI、Keychain（v1.11.79） | 收窄但不等价：无认证硬件、无远程证明、macOS 未用 SE |
| 商业支持/SLA | ✅ 政企级 | ❌ | 差距 |
| 费用 | 商务报价（参考 ~$25/用户/月起+狗硬件） | 零 | ApeLock 优势 |

## 三、差距清单（v1.6.0 复盘：按剩余重要性）

1. **VM 的工程等级**（未收窄，仍是最大差距）：Virbox 的 C 级 VM 是多语言/多架构/十年生产件，且 VBP 3 还在扩展（.NET、DEX）。ApeLock VM 单语言、全集 Python 栈机、未经红队。挂起项「VM 全集 C 化 + 异常表模拟」是唯一实质追赶路径。
2. **内核级防护**（品类差距，明确不追）：驱动反调试/RASP。ApeBox 用户态壳是自觉边界。
3. **平台宽度**（不追）：Android/iOS/信创。混合场景用组合方案（原生层 Virbox，Python 层 ApeLock）。
4. **授权运营后台**（部分差距）：Virbox 云台发码/统计/远锁。ApeLock 授权语义已齐（吊销/周期/多机），缺的是运营台 UI——可基于现有 sign/manifest 自建，属工程而非协议。
5. **Java/C# 深度**（部分收窄）：v1.6 跨文件类名重命名是第一步；与 .NET 虚拟化仍有代差，策略仍是「源码预处理 + 接专业工具（harden）」。
6. **信任与生态**（未收窄）：独立审计、生产案例、商业支持为零。开源可审计缓解但替代不了第三方背书。v1.11.79 做了能做的那一半：`scripts/audit_bundle.py` 出可复核委托包、`docs/AUDIT_READINESS.md` 定范围流程、`docs/CLAIMS.md` 禁绝「已通过审计」类表述——**报告仍只能由外部机构出具**。

**已收窄（v1.3→v1.6）**：交付壳形态（apebox ABX v2+受控运行）、逐函数策略（protect.toml）、一键默认（lock）、C 端周期验权、多机绑定、资源原生解锁与携带运行、Authenticode 验证、性能基线数据、VM 版本宽度（3.11–3.14）。

## 四、ApeLock 独有 / 领先项（v1.6 全景）

1. 零供应商锁定的离线 Ed25519 授权（可审计、可自建、无云无狗）。
2. 函数级动态解密 `--dyn`（strict 擦除，热调用 ~5% 开销）。
3. 资源+AI 全链：APE-Asset（种子/分块/指纹）↔ apebox Rust 解锁/携带 ↔ float32/图像/token 三态水印。
4. 开源全链可审计（Python/C/Rust 三语言实现互差分 + RFC 向量）。
5. Python 版本矩阵宽于 Virbox 公开口径（3.8–3.14，VM 四版本）。
6. 零成本 + 完全离线构建。

## 五、选型建议（不变，数据更新）

| 场景 | 建议 |
|---|---|
| 原生软件（C++/C#）内核级强度 + SLA + 信创/移动端 | **Virbox**（品类正确） |
| Python/AI 交付：轻量、离线自主授权、可审计、模型+代码一起保护 | **ApeLock**（资源+授权层 Virbox 无对应） |
| 授权自主可控硬约束 | **ApeLock** |
| 混合交付（原生引擎+Python 业务+模型） | **组合**：原生层 Virbox 壳，Python/资源/授权层 ApeLock（密钥链独立） |
| 预算敏感 | ApeLock → 不够再评估商业壳 |

> 结论：六个编号差距中，v1.6 已收窄四项的「形态面」；剩余核心是
> VM 工程等级（可追赶、需独立迭代）与品类/生态差距（明确不追或
> 非代码可解）。ApeLock 的正确定位不变：**开源工具里的商业级，
> Python+AI 交付场景对 Virbox 形成独有优势面，而非全面对标**。
