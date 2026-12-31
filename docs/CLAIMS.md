# 对外声明登记表（Claims Registry）

> 用途：把「能说什么 / 不能说什么」写成可核对的清单，避免销售材料、README、
> 投标文件之间口径漂移。**任何对外文案里出现的强度类表述，都必须能在本表
> 找到对应行**；找不到就先补表，再写文案。
>
> 维护：随版本更新；新增能力必须同时补「证据」与「边界」两列。

## 1. 可用表述（有证据）

| # | 声明 | 证据 | 必须同时说明的边界 |
|---|---|---|---|
| C-01 | 代码 / 资源 / 容器三层共用一条 Ed25519 信任根 | `apelock/license.py`、`apelock/assets.py`、`apebox/crates/apebox-core/src/license.rs` | 保护目标是提高逆向成本，不是不可破 |
| C-02 | 许可证签名遵循 Ed25519（RFC 8032），HMAC 遵循 RFC 4231，SHA-2 遵循 FIPS 180-4 | `ed25519.rs` 官方向量测试、`tests/` 向量用例 | 自研实现，**未经外部密码学评审** |
| C-03 | 五份独立实现互差分（Python 签发 / Python 打包 / C 运行时 / Rust / APE-Asset） | `apebox/tools/parity_test.py`、`docs/SECURITY_SELF_ASSESSMENT.md` | 差分只能发现实现分歧，不能证明算法安全 |
| C-04 | 支持 Windows / Linux / macOS，Python 3.6–3.15（3.6/3.7 仅源码级；3.8–3.15 已回归；含 3.13t/3.14t 实验腿） | `apelock/support_matrix.py`、CI `ci.yml` / `runtime-matrix.yml` | 四层口径（源码 / C 运行时 / C-VM / free-threading）与架构以矩阵为准 |
| C-05 | 信创平台（麒麟 / 统信，x86_64 / aarch64）提供**待实测**矩阵与自检脚本 | `docs/COMPATIBILITY.md`、`scripts/xinchuang_compat_check.py` | **未做认证、未在真机全量验证**，不得称「已适配/已认证」 |
| C-06 | 用户态反调试：Windows（IsDebuggerPresent / 远程调试）、Linux（TracerPid）、macOS（P_TRACED）；三平台均提供附加前加固 | `apebox/crates/apebox-core/src/antidebug.rs`、CI `apebox-build.yml` 的 `doctor --harden` | 用户态方案，可被绕过；不对抗 root/管理员/内核调试器 |
| C-07 | 反虚拟机探测（Linux / macOS），默认仅报告不阻断 | 同上 `vm_detected` | 会误报云桌面/CI；不作为授权依据 |
| C-08 | 许可证可绑定硬件：U 盘令牌、厂商加密狗 CLI、PKCS#11、本机 TPM EK / DPAPI / Keychain | `apelock/dongle.py`、`apelock/hwroot.py` | `file` 只是介质绑定；`hwroot` 防跨机拷贝，不防本机管理员 |
| C-09 | TPM 2.0 密封 + quote：密钥材料可由本机 TPM seal/unseal；v1.11.81 可按许可证 PCR/akhash 策略验 quote，不符即拒 | `apelock/hwroot.py`、`apelock/hwroot_attest.py`、`tests/test_v1181_p2_hwroot.py`、CI `hwroot-attest.yml`（swtpm） | quote 只覆盖被度量的 PCR，不覆盖运行期任意代码；非 CC/EAL 认证；swtpm 覆盖协议，实机另需环境 |
| C-10 | 提供私有化授权中心（多租户 SQLite/JSONL 适配、SSE 看板）与离线激活（nonce 绑定） | `apelock/license_store.py`、`apelock/license_center.py`、`apelock/license_offline.py`、`benchmarks/license_center_bench.py` | 仍是单进程部署；万级统计已基准，但多副本 HA / 异地容灾不在范围 |
| C-11 | 提供可复核的安全证据包与审计委托包 | `scripts/audit_evidence.py`、`scripts/audit_bundle.py` | **只是材料**，不等于审计结论 |
| C-12 | MIT 开源，审计方可全量获取源码 | `LICENSE` | 开源可审计 ≠ 已被审计 |
| C-13 | 硬件根可派生「产品 → 租户 → 会话」三级子密钥（`hwroot derive`）；可通过**外部自带 helper 协议**接入 macOS Secure Enclave | `apelock/hwroot_keys.py`、`apelock/se_helper.py`、`docs/SE_HELPER_PROTOCOL.md` | ApeLock **不内置 SE**、不核验 helper 签名；`unseal` 明文回进程，root 仍可读；非 CC/EAL 认证 |
| C-14 | 提供 opt-in `--profile` 构建流水线函数计数/耗时 JSON，WebUI 本地图表复用阶段视图组件 | `apelock/build_profile.py`、`docs/BUILD_PROFILE.md`、`benchmarks/build_profile_bench.py` | 仅为 ApeLock **构建进程自身**；不含被保护代码 profile、不参与授权判定、不上报；纯 Python 密集场景开销显著，worst case 已披露 |
| C-16 | 用户态防脱壳加固：解密页 `MADV_DONTDUMP`/`PAGE_NOCACHE` + 退出清零、关键函数/IAT 入口基线复检、已知 dump/插桩模块黑名单 | `apebox/crates/apebox-core/src/memguard.rs`、`selfcheck.rs`、`injection.rs`、`docs/ANTI_UNPACK_HARDENING.md` | **不是内核级防脱壳**：同权限 root/管理员可读内存；黑名单可绕过；只覆盖登记函数/符号；Windows 无按页禁 dump 开关；不阻止内存镜像转储 |
| C-17 | 提供 Java BCE / Java VME / .NET IL 虚拟化的**外接**构建适配器：生成 Virbox CLI 计划、执行校验、留下脱敏证据 | `apelock/bcprotect.py`、`apelock/cli_pkg/_bc_cmd.py`、`docs/EXTERNAL_BYTECODE_PROTECTION.md`、`tests/test_v1183_p8_bcprotect.py` | 保护强度由用户自备外部工具决定；ApeLock 不内置虚拟化、不分发工具/许可证/运行时、不核验外部工具签名；P3 自研 No-Go 不变 |
| C-18 | Windows 可选伴生内核守卫（P9）：对已登记 PID 剥读/写/操作内存与线程上下文句柄权限；入口进程挂起创建、登记后恢复 | `apebox/guard/windows/src/driver.c`、`apebox/crates/apebox-core/src/guard.rs`、`docs/KERNEL_GUARD_WINDOWS.md`、`tests/test_v1184_p9_windowsguard.py` | **可选、独立签名组件，非核心依赖**；只保护登记入口 PID；仅 Windows；管理员可停驱动/重启绕过；不防内核/DMA/hypervisor；子进程默认不保护 |
| C-19 | ApeLock CLI 收敛为 8 个核心命令、ApeBox 收敛为 5 条核心命令；42 个旧命令保留兼容别名并提示弃用，提供参数/环境变量回退开关 | `apelock/cli_pkg/compat.py`、`apelock/cli_pkg/parser_v2.py`、`apebox/crates/apebox-cli/src/main.rs`、`docs/MIGRATION_GUIDE.md`、`tests/test_s8_release_gate.py`、`scripts/rollout_rollback_drill.py` | 旧别名**仅主版本可移除且至少跨越两个次版本**；兼容别名只做路由转发、不改变旧命令语义；`--advisory` 仅用于排查，`run` 仍 fail-closed；`APELOCK_NO_DEPRECATION=1` 只静默提示、不改变映射 |
| C-20 | 许可证 v4（LIC4：`kid`/`min_abx_version`/`container_binding`）默认签发并可回退 v3；KRL v1 吊销与扁平信任环在 Python/Rust 完整实现 | `apelock/license.py`、`apelock/krl.py`、`apebox/crates/apebox-core/src/license.rs`、`krl.rs`、`docs/ABX_SPEC.md` §7.9/§7.10、`tests/test_lic4_krl_vectors.py`、`scripts/key_rotation_drill.py` | 签发默认 v4，`--lic-version 3` 回退；旧 v2/v3 证继续可验；完整 KRL/信任环只在 Python 与 ApeBox Rust 实现，Java/C# 门禁模板、内嵌门禁、C 运行时、MCU loader 仅做 LIC4 验签与 `kid` 一致性校验；自研实现未经外部密码学评审 |

## 2. 禁止表述（无证据 / 会构成误导）

| # | 禁止说法 | 原因 | 正确说法 |
|---|---|---|---|
| X-01 | 「已通过第三方安全审计」「已获 XX 认证」 | 仓库内不存在任何审计报告或证书 | 「尚未进行第三方审计；可提供审计委托包供贵方或第三方复核」 |
| X-02 | 「SOC 2 / ISO 27001 / Common Criteria / EAL5+ 合规」 | 未做认证 | 「未做认证；控制项自评估见 docs/SECURITY_SELF_ASSESSMENT.md」 |
| X-03 | 「军工级 / 银行级 / 无法破解 / 100% 防逆向」 | 用户态保护无绝对边界 | 「显著提高静态分析与动态调试成本；不承诺不可破」 |
| X-04 | 「内核级反调试 / 驱动级防护 / 反注入」 | 核心无内核驱动；P9 是可选独立伴生组件 | 「核心为用户态反调试与 RASP-lite；Windows 可选 P9 伴生驱动（独立签名）；管理员/内核级对抗仍不在范围」 |
| X-05 | 「密钥永不出芯片 / 硬件密码机」 | 仅 TPM seal 场景密钥不出 TPM，且非认证硬件 | 「可选 TPM 密封，密钥材料由本机 TPM 保护」 |
| X-06 | 「已适配信创 / 已通过信创认证」 | 矩阵状态为 `untested` | 「提供信创目标矩阵与自检脚本，需在目标机实测」 |
| X-07 | 「支持 Android / iOS / HarmonyOS 原生加固」 | 无该平台产物 | 「当前为 Windows / Linux / macOS 桌面三平台」 |
| X-08 | 「替代 Virbox 驱动级方案」 | 定位不同 | 「用户态开源方案 + 代码层保护，按威胁模型选型」 |
| X-09 | 「内置 Secure Enclave / helper 已获苹果认证」 | 只定义外部 helper 协议，不分发、不签名、不认证 | 「可通过外部自带 helper 协议接入 SE；ApeLock 不内置 SE」 |
| X-10 | 「ApeLock 自带 Java/.NET DS/BCE 加固」 | 仅 P3 原型与 No-Go 备忘录，有可复现绕过路径 | 「Java/C# 源码层混淆 + 外接专业加固组合，字节码级自研已评估 No-Go」 |
| X-11 | 「已实现被保护代码的函数级 profile」 | P5 只对构建进程自身插桩；被保护代码插桩会破坏反调试语义 | 「提供 ApeLock 构建流水线的函数级性能视图，不含被保护代码 profile」 |
| X-12 | 「已实现内核级防脱壳 / 内存镜像不可转储」 | P7 是用户态加固：页标记可被高权限绕过，黑名单可改名规避，函数/IAT 只覆盖登记项；P9 也只剥句柄权限，不改变高权限可绕过的前提 | 「用户态防脱壳加固，只提高逆向成本；内核级防脱壳不在范围；P9 为可选组件，不承诺内存镜像无法被转储」 |
| X-13 | 「ApeLock 自带 Java/C# BCE/VME/IL 虚拟化」 | P3 已判自研 No-Go；P8 只接装用户自备的外部工具，不分发工具/许可证/运行时 | 「提供字节码级外接加固闭环；虚拟化能力由用户自备工具提供，ApeLock 负责计划、校验与证据」 |
| X-14 | 「装了 ApeBoxGuard 就能防住本地管理员」 | 管理员可停/卸载驱动、进安全模式或装自签驱动；驱动只改句柄权限，不改变密钥边界 | 「Windows 非管理员场景可显著收窄内存转储路径；管理员/内核/DMA 仍不在防御范围」 |

## 3. 使用规则

1. 引用本表条目时，**边界列必须一起出现**（同一段、同一页或紧邻脚注）。
2. 版本号必须写清（能力随版本变化，见 README 版本史）。
3. 客户尽调问卷里出现 X 类问题时，按「正确说法」列回答，不要临场发挥。
4. 新增能力先补本表，再改 README / 官网 / 投标文件；CI 不校验文案，
   只能靠评审，所以 PR 模板要求勾选「已核对 CLAIMS.md」。
