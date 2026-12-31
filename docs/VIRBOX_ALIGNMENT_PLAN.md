# Virbox 对齐实施计划（v1.11.86 基线）

> 目标：把与 Virbox 的差距分成「可代码闭环 / 需架构决策 / 非代码可解」三层，
> 给出可验收的实施顺序。本文只排期**可对齐项**；内核驱动、移动端、认证硬件
> 与第三方审计结论明确列为不对齐，避免把组合方案或流程事项写成产品能力。
>
> 基线文档：[COMPARISON_VIRBOX.md](COMPARISON_VIRBOX.md)、
> [COMPARISON_APEBOX_VIRBOX.md](COMPARISON_APEBOX_VIRBOX.md)。
> 对外口径以 [CLAIMS.md](CLAIMS.md) 为准；本文中的人日均为规划估算，不是报价。

## 一、对齐策略

| 层级 | 含义 | 项目 |
|---|---|---|
| A 必达 | 现有架构内可闭环，有明确验收证据 | 授权运营（P1）、硬件密钥根（P2）、对外口径与 CI 门禁（P0）——均已完成 |
| B 决策门 | 先做架构 spike，再按结论取舍 | Java/C# 字节码级保护（P3）**No-Go**；逐函数性能分析（P5）改为仅构建流水线自身 |
| C 不对齐 | 品类差异或组织事项，只维护边界说明 | 内核级驱动防护、移动端/信创原生加固、自研加密狗、第三方审计结论、商业 SLA |

原则：

1. **先可验证，再谈强度**：每个阶段必须有自动化证据（测试、benchmark、E2E 录屏/日志），
   不接受「代码写了就算对齐」。
2. **复用单一信任根**：Ed25519 签发密钥、统一机器指纹公式、`hwroot` 硬件身份、
   `license_center` 状态目录保持一条链，避免新增平行体系。
3. **失败即拒（fail-closed）**：硬件根缺失、PCR 不匹配、4xx 验权失败一律拒绝，
   不允许静默降级成明文或放行。
4. **体量受控**：新增 Python 模块优先，单文件行数纳入 `tests/test_module_size.py`
   棘轮；不继续膨胀 `_license_cmd.py` / `dongle.py` 这类巨型文件。
5. **口径同步**：每阶段结束同步更新 COMPARISON / FEATURES / CLAIMS，
   禁止出现「已通过审计」「内核级防护」「密钥永不出芯片」等表述。

## 二、阶段计划

### P0 — 口径冻结与防回归门禁（0.5 人日，基线已具备）

- 任务
  - 两份对标文档升到 v1.11.79，剔除「空实现」「本轮可做」「仅 Win/Linux 有效」等过期描述。
  - 建立 CI 文本门禁：扫描 `docs/` 与 `README.md`，发现禁用表述即失败；
    维护 `docs/CLAIMS.md` 的「可用 / 禁止」登记表作为唯一白名单来源。
  - 版本四处一致性（pyproject / packer.VERSION / `__init__.__version__` / README）进 smoke。
- 交付状态（v1.11.80）：本计划与两份对比文档已更新；`scripts/claims_gate.py`
  与 `tests/test_claims_gate.py` 已落地并接入 CI，注入禁用词会失败；
  `tests/test_release_consistency.py` 已纳入 smoke。
- 验收：全文无过期断言；`git grep` 门禁在故意注入禁用词时能失败。
- 依赖：无。风险：历史附录里允许出现「Virbox 有内核级防护」这类**描述对方**的表述，
  门禁应只约束第一人称能力声明，不要做全局字符串封杀。

### P1 — 授权运营对齐 Virbox LM（10–15 人日）

- 目标：把单进程 JSONL 参考实现升级为可多租户、可实时推送、可规模化的运营台。
- **状态（v1.11.80）：已实现**。`license_store.py`（SQLite 默认 + JSONL
  导出/导入，六表 + WAL）、`license_stream.py`（租户级 SSE）、
  `/api/stream` + `/ui/apm`（EventSource 订阅）、租户隔离与按租户限流、
  `rotate-token`/`backup`/`restore`、默认校验 TLS 均已落地；
  1 万许可证 `/api/stats` 实测 p95 83 ms（`benchmarks/license_center_bench.py`）。
- 任务
  1. `license_center` 增加存储适配器：`sqlite`（默认，标准库零依赖）与 `jsonl`（兼容导出/导入）。
     表结构：`tenants`、`licenses`、`events`、`revocations`、`usage`、`audit_chain`。
  2. 租户隔离：`tenant_id` 进入 admin/client token、许可证、埋点与审计链；
     admin token 按租户授权，跨租户查询返回 403。
  3. 实时通道：新增 `GET /api/stream`（SSE），推送签发/续期/吊销/心跳事件；
     WebUI APM 页由轮询改为订阅。
  4. 运营大盘：活跃席位、到期队列、功能采用、流失率、按租户视图，
     复用 `telemetry.aggregate` 的 8 字段白名单，不新增敏感埋点。
  5. 运维加固：token 轮换、按租户限流、`status()` 默认校验证书（当前 `verify_tls=False`
     仅用于自签测试）、备份/恢复命令。
- 验收
  - 1 万条许可证下 `/api/stats` p95 < 200 ms（商品级虚拟机，测试脚本入 `benchmarks/`）。
  - E2E：租户 A 签发 → 租户 B 不可见；吊销后 SSE 2 秒内推送且心跳被拒。
  - 保留既有负路径：网络不可达按宽限放行、4xx 绝不放行、离线 spool 成功才删。
  - 重启后审计链仍可验证，JSONL 导入导出往返一致。
- 依赖：P0 口径；复用现有 `licserver` / `licclient` / `telemetry`。
- 风险：DB 迁移与老中心升级；先做 JSONL→SQLite 单向导入，不改写旧文件。

### P2 — 硬件密钥根补齐（8–12 人日）

- **状态（v1.11.81）：协议层已实现**。`hwroot_attest.py`（tpm2_quote +
  tpm2_checkquote + PCR/nonce/AK 指纹校验）、`hwroot_keys.py`（三级密钥派生）、
  `se_helper.py`（external SE helper 协议）、许可证 `pcr`/`akhash` 保留键与
  `check_attestation()`；CI `hwroot-attest.yml` + `scripts/swtpm_attest_smoke.sh`
  覆盖验签/篡改/重放，缺模拟器明确 SKIP。实机 TPM 与 macOS SE helper 仍为
  外部环境依赖，不声称认证强度。
- 目标：把「部分收窄」推进到可验证的远程证明与明确的 macOS 方案，仍不声称认证强度。
- 任务
  1. TPM2 远程证明：`hwroot attest` 调用 `tpm2_quote`（PCR 策略），
     期望值写入许可证策略；续期时验 quote，PCR 不匹配即拒。
  2. 密钥层级：硬件身份派生根种子 → 每产品/每租户子密钥 → 会话密钥；
     补 salt 轮换 runbook。
  3. macOS Secure Enclave：定义外部 helper 协议（对齐 `cmd:` 桥思路），
     CryptoKit 留在签名 helper 内；ApeLock 只做协议与绑定，**不声称内置 SE**。
  4. 负路径测试：无 EK、无 quote、PCR 篡改、换机、换 context 全部拒绝；
     CI 用 swtpm 模拟器跑通，缺模拟器时明确 SKIP 而非假装通过。
  5. 文档同步：CLAIMS 增列「无 EAL5+ 认证、root 仍可本机解密」边界。
- 验收：Linux runner 上 seal/unseal + quote 验签 + 篡改拒绝三项全绿；
  Windows DPAPI 回归不退化；macOS CI 跑 keychain 往返与 helper 协议文档检查。
- 依赖：P1 的租户策略字段；需要 swtpm 或自托管 Linux runner。
- 风险：CI 无 TPM 硬件；用模拟器覆盖协议，实机验证另列为环境依赖。

### P3 — Java/C# 字节码级保护架构 spike（5–8 人日，决策门）

- **状态（v1.11.81）：已完成，结论 No-Go**。`apelock/ds_java.py` +
  `apelock ds pack` 是可运行原型（JDK 实测单 class 冷启动 +72 ms），
  `tests/test_v1181_p3_java_ds.py` 含真实运行与绕过演示；
  `docs/DS_JAVA_SPIKE.md` 给出威胁模型、兼容矩阵、.NET IL 评估与签字位。
  生产定位保持「源码层混淆 + 外接专业加固」，禁止写成 ApeLock 自带 DS/BCE。
- **P8 追加（v1.11.83）：外接链已工程化**。`apelock/bcprotect.py` +
  `apelock bcprotect` 按 Virbox 官方 CLI 生成 Java BCE / Java VME / .NET IL
  虚拟化计划、执行校验并写脱敏证据（`docs/EXTERNAL_BYTECODE_PROTECTION.md`）。
  这不推翻 No-Go：虚拟化仍由用户自备外部工具提供。
- 目标：判断 DS/BCE 近似是否值得自研，不直接承诺交付。
- 任务
  1. Java：原型 `apelock ds` —— 构建后加密 class 并生成自定义 ClassLoader，
     启动期受控解密；对比 ProGuard/R8 + 外部壳的组合方案。
  2. .NET：评估 IL 织入（外部库）与现有 ConfuserEx/Dotfuscator 接装的边际收益，
     不引入必须随包分发的闭源依赖。
  3. 威胁模型：classloader 可被 dump、内存明文窗口、JVM/Signature/Sealing 兼容性、
     热更新与调试场景；写出明确的绕过路径。
  4. 产出 Go/No-Go 备忘录：启动开销、兼容矩阵、维护成本、是否可以只靠外接工具。
- 验收：样例 jar 原型可运行且给出可复现的绕过演示；备忘录签字决策后才排期开发。
- 依赖：P0 口径；与 Java/C# 源码级 arith/flatten 保持可组合。
- 风险：架构级投入大，若门槛不达则维持「源码混淆 + 外接专业加固」定位。

### P4 — 可审计性闭环（流程事项，非人日可估）

- **状态（v1.11.81）：内部配合已完成，委托仍待组织决策**。鉴权逻辑抽成
  `licauth.py` 纯函数；`scripts/fuzz/fuzz_python_api.py` 固定 seed 覆盖
  hwroot 参数、SSE/租户鉴权与 lic_parse（4000 轮 ≈3 万次调用），CI
  `fuzz.yml` 的 `python-api` job 常驻。`SECURITY_SELF_ASSESSMENT` 的 C15
  与 `AUDIT_READINESS.md` 仍如实标注「无第三方审计」，不得伪造结论。
- 任务：按 `AUDIT_READINESS.md` 冻结 tag → 选机构 → NDA → 委托 → 修复复测 → 发布报告。
- 内部配合：扩展 fuzz 到 `hwroot` 命令参数、SSE 鉴权、`lic_parse`；
  把发现的问题按 P1/P2/P3 分级回流。
- 验收：报告发布且明确范围，或如实标注「未委托」；`SECURITY_SELF_ASSESSMENT` 的
  C15 只有拿到外部报告后才允许改状态。
- 依赖：组织预算与机构选择；不是代码缺口，禁止用文档伪造结论。

### P5 — 逐函数性能分析（3–5 人日，可选）

- **状态（v1.11.81）：按 P3 决策门收窄后已实现**。`build_profile.py` +
  `apelock --profile FILE <cmd>` 记录构建进程自身的函数计数/耗时；
  local WebUI 新增 `/api/profile` 并复用阶段条形图组件；
  `benchmarks/build_profile_bench.py` 代表性构建 +4.8%（达标），
  纯 Python 密集 worst case +568%（已披露）。**不做被保护代码插桩**：
  那会触发反调试检查并破坏保护语义。
- 目标：补上 Virbox GUI 的函数级性能统计形态。
- 任务：ApeLock 侧 opt-in `--profile` 插桩（按函数计数/耗时）→ trace JSON →
  WebUI 图表复用现有阶段耗时组件。
- 验收：关闭时开销 < 5%，开启时 < 15%；采样数据只含函数名与耗时，
  不进入授权判定，也不新增云端上报字段。
- 依赖：P1 的 WebUI 实时通道；决策门同 P3——若插桩破坏保护语义则不做。

### P7 — 用户态防脱壳加固（v1.11.82 已落地，成本级收窄）

- 范围：解密页 `MADV_DONTDUMP`/`PAGE_NOCACHE` + `SecretBuf` 退出清零；
  关键函数入口与导入符号地址在入口进程启动前建基线、RASP 周期复检；
  已知 dump/插桩工具模块黑名单。共用 `--no-anti-debug` 开关。
- 验收：apebox workspace `cargo test` 三平台绿；`doctor` 展示加固手段；
  负路径测试覆盖 hook 首指令识别 / 模块名规范化 / 篡改拒绝。
- 边界：不是内核级防脱壳（无签名驱动）；黑名单可绕过；
  只覆盖登记项；不阻止同权限 root 读取进程内存。
  详见 `docs/ANTI_UNPACK_HARDENING.md` 与 CLAIMS C-16 / X-12。

### P9 — Windows 可选伴生内核守卫（v1.11.84 已落地，v1.11.85 关闭启动竞态，v1.11.86 保护表可见）

- 范围：`apebox/guard/windows/` 提供 `ObRegisterCallbacks` 驱动，对已登记
  PID 剥读/写/操作内存与线程上下文/挂起句柄权限；`apebox guard` 负责
  安装/状态/卸载，`apebox run --guard=auto|require|off` 控制启用。
- 验收：协议与客户端常量源码级交叉校验；`auto` 无驱动静默退回 P7，
  `require` 无驱动拒启；驱动仅用文档化 API，不 hook SSDT。
- 边界：**可选、非核心依赖、仅 Windows**；只保护登记入口 PID；管理员可停
  驱动/重启绕过；不防内核/DMA/hypervisor；子进程默认不保护。入口进程以
  `CREATE_SUSPENDED` 创建、登记后恢复，启动竞态已关闭；`LIST` IOCTL 让
  `apebox guard status`/`doctor` 可查看当前保护表。详见
  `docs/KERNEL_GUARD_WINDOWS.md` 与 CLAIMS C-18 / X-14。

### P6 — 平台宽度（不排期，只维护）

- 信创：保留 `xinchuang-compat.yml` 与 `untested` 矩阵，拿到真实 runner 后再填结果；
  未实测前不得写「支持麒麟/统信」。
- Android / Harmony / iOS / ARM Linux：无产物计划；在选型文档里写明由 Virbox
  承担原生层，ApeLock 承担 Python/资源/授权层，密钥链各自独立。
- 验收：矩阵状态与文档口径一致；组合方案在 COMPARISON 里保持可见。

## 三、路线与决策门

> 当前进度（v1.11.86）：**P0、P1、P2、P5、P7、P8、P9 已落地；P3 已完成并判 No-Go；
> P4 内部配合已完成但审计委托待组织决策**；P6 仅维护未实测矩阵。

| 阶段 | 前置 | 产出 | 通过条件 |
|---|---|---|---|
| P0 | 无 | 口径冻结 + CI 门禁 | 无过期断言，门禁能拦禁用词 |
| P1 | P0 | 多租户 SQLite 授权中心 + SSE 大盘 | 1 万条 p95 < 200 ms，租户隔离与吊销 E2E 通过 |
| P2 | P1 | TPM quote + SE helper 协议 | ✅ 协议三路径全绿、边界写入 CLAIMS；实机/Cert 仍外部依赖 |
| P3 | P0 | 字节码保护备忘录 | ✅ No-Go 明确；生产转外接工具 |
| P4 | 预算决策 | 审计报告或「未委托」标注 | ⏳ 内部 fuzz/材料已就绪；C15 与实际一致（未委托） |
| P5 | P1 + P3 通过 | 函数级性能视图 | ✅ 构建进程自身 +4.8%；被保护代码插桩判 No-Go |
| P6 | 真实硬件/runner | 兼容矩阵实测结果 | 未实测保持 `untested` |
| P8 | P3 No-Go | 字节码级外接加固闭环 | ✅ 计划/校验/证据链可复核；外部工具与运行时由用户自备 |
| P9 | P7 | Windows 可选伴生内核守卫 | ✅ 可选/独立签名；非管理员 dump 路径收窄；管理员/内核档仍不追 |

建议执行顺序：**P0 → P1 → P2**（连续交付，先运营后密钥根），
P3 与 P4 可并行启动（一个技术决策、一个组织流程），P5 视 P3 结论取舍，
P8 在 P3 判定后落地外接闭环而非自研虚拟化。

## 四、明确不对齐清单（对外统一口径）

- 内核级反调试 / 反注入 / 驱动 RASP / VBP 4 的 AI 逆向防护：
  **核心**仍以用户态 `harden()` + RASP-lite 提高攻击成本，不构成硬边界；
  Windows 的 P9 是**可选、独立签名伴生组件**（见 `docs/KERNEL_GUARD_WINDOWS.md`），
  不属于核心，也不覆盖管理员/内核/DMA。
- 自研加密狗固件、驱动、EAL5+ 认证：只做绑定与校验链路，硬件强度取决于所接厂商。
- 多语言 C 级 VM（.NET Native / DEX / Unity）：ApeLock VM 仅覆盖 Python 子集，
  其他语言走外接工具或组合方案。
- 移动端 / 信创原生加固：不追；组合交付，密钥链独立。
- 商业 SLA、生产案例数量、第三方审计结论：组织事项，代码无法替代。

## 五、文档索引

- [COMPARISON_VIRBOX.md](COMPARISON_VIRBOX.md) — 全家桶差距总览
- [COMPARISON_APEBOX_VIRBOX.md](COMPARISON_APEBOX_VIRBOX.md) — 壳层逐项对比
- [CLAIMS.md](CLAIMS.md) — 可用 / 禁止表述登记
- [AUDIT_READINESS.md](AUDIT_READINESS.md) — 审计委托范围与流程
- [LICENSE_SYSTEM.md](LICENSE_SYSTEM.md) — 许可体系与硬件锁边界
- [FEATURES.md](FEATURES.md) — 能力索引
