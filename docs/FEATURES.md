# ApeLock 功能总览与升级清单（v1.11.92，2026-12-31）

> 一页看全：现有功能（按子系统，含引入版本与验收状态）+ 可升级项。
> 使用方法见 [USAGE.md](USAGE.md)；路线图与对标见文末链接。

## 一、现有功能总览

### 1. Python 代码保护（apelock 核心线）

| 功能 | 命令/选项 | 引入 | 验收 |
|---|---|---|---|
| 字节码加壳（PRF/AES-256-GCM 多层） | `pack/dir` 默认 | v0.2+ | ✅ 回归 |
| 字符串加密（include/exclude/min-len/f-string） | `--strings*` | v0.6 | ✅ |
| 本地重命名 / 项目级 RFT（方法/属性/`__all__`/`*`） | `--rename` / `--rft*` | v0.3/v0.6 | ✅ |
| 纯重命名零运行时输出 | `--rft-only` | v0.6 | ✅ |
| 控制流平坦化 | `--flatten` | v0.6 | ✅ |
| 断言防护（调用令牌/导入锁定） | `--assert-call/import` | v0.6 | ✅ |
| private/restrict 清理 | `--private/--restrict` | v0.6 | ✅ |
| 反调试（gettrace + **DR0-3 硬件断点**） | `--anti-debug` | v0.6/**v1.8** | ✅ |
| **ApeBox 反调试**（Win IsDebuggerPresent / Linux TracerPid / macOS P_TRACED + 三平台附加前加固） | `apebox run`（`--no-anti-debug` 可关） | **v1.11.75/v1.11.79** | ✅ CI 实机 |
| 缓冲擦除 / 反 VM | `--anti-dump/--anti-vm` | v0.6 | ✅ |
| **函数级动态解密**（cache/strict 用后擦除 + **VirtualLock**） | `--dyn` | v0.7/**v1.8** | ✅ 差分 |
| **VM 化（随机化 ISA）**，构建端 **3.11–3.14** | `--vm` | v0.9/v1.6 | ✅ 4 版本对拍 |
| C-VM 可调用子集（调用/属性/容器/循环/**推导式+try-finally**，**约 4.3× 原生**） | 自动分级 | **v1.7**/v1.11.63 | ✅ 三向+性能门禁 |
| C-VM 未绑定局部变量语义（读未绑定槽抛 `UnboundLocalError`，与 CPython/Py-VM 一致） | 自动 | **v1.11.66** | ✅ 手工字节流对拍（版本无关） |
| **VM fuzz 对拍台**（Py 75 + C 71 用例零失败） | `tests/test_vm_fuzz` | **v1.8** | ✅ |
| **函数保护清单**（include/exclude/require） | `apelock.toml` | **v1.4** | ✅ |
| **VM 归属报告** | `vm-coverage` | **v1.9** | ✅ |
| **VM 归属机器可读**（`--json`/`-o`，CI 卡 `c_vm_ratio`） | `vm-coverage` | **v1.11.68** | ✅ 单测 |
| C 原生运行时（门禁全在 .pyd） | `--rt c` | v0.4 | ✅ 门禁矩阵 |
| **目标平台裁剪**（对齐 PyArmor `gen --platform`，选而不编译、fail-closed；支持 `os.arch` 标准名） | `--platform` | **v1.11.67**/**v1.11.73** | ✅ 对拍 + fail-closed |
| **平台名清单 / Darwin 双架构区分**（sidecar 标注 arch，旧运行时不猜） | `list-platforms` / `apelockrt.platform.json` | **v1.11.73** | ✅ 单测 |
| **相对天数有效期**（`--expiry 30` / `+7d`，非法日期构建期报错） | `--expiry` | **v1.11.67** | ✅ 单测 |
| **目录排除**（fnmatch，可重复，计入跳过统计） | `dir --exclude` | **v1.11.67** | ✅ E2E |
| Nuitka 原生编译 / 模块拆分 | `native [--module]` | v0.6 | ✅ |
| 一步打包（PyInstaller/Nuitka/launcher/wheel） | `package` | v0.6 | ✅ |
| 推荐组合一键 | `lock` | **v1.4** | ✅ |
| **运行包名可改**（对齐 PyArmor `package_name_format`，`_` 前缀合法） | `--runtime-name` | **v1.11.69** | ✅ E2E（产物零 `apelock_runtime` 引用） |
| **插件产物/密钥后处理钩子**（`post_runtime` 在冒烟自测前、`post_key` 在写 `.lic` 后；可选 + fail-closed） | `plugins.run_hook` | **v1.11.69** | ✅ 单测 |
| **按模块脚本补丁**（`.hooks/pkg.card.py` → 只注入对应模块；点分/路径名兼容，pack/dir 通用） | `--hooks-dir` / 自动发现 `.hooks/` | **v1.11.72** | ✅ 10 项对拍 |
| **`--keep-names` 包级语义**（`__all__` 与包 re-export 名不参与 RFT，优先于 `--rft-all`） | `dir --keep-names` | **v1.11.72** | ✅ E2E import |
| **运行时 keyinfo**（`apelock_keyinfo()` 注入 builtins，读回到期/绑定，不含密钥） | 内建 | **v1.11.69** | ✅ 单测 |
| 并行构建（逐字节一致） | `--jobs` | v0.6 | ✅ |
| trace 逐文件诊断 | `--trace` | v0.7 | ✅ |
| **构建流水线函数级 profile**（opt-in，函数全名/次数/耗时，WebUI 本地图表；不含被保护代码） | `--profile FILE` | **v1.11.81** | ✅ 基准 +4.8%（worst case 已披露） |
| **用户态防脱壳加固**（解密页防 dump+清零、函数/IAT 基线复检、注入模块黑名单；非内核级） | `apebox run`（`--no-anti-debug` 可关） | **v1.11.82** | ✅ cargo test 三平台；成本级收窄 |
| **Java/.NET 字节码级外接加固**（Virbox CLI 计划/执行/校验/脱敏证据；虚拟化由外部工具提供） | `apelock bcprotect` | **v1.11.83** | ✅ 假工具/负路径/CLI 测试；自研 No-Go 不变 |

- **v1.11.18-19 PC 端新增**：`--obf-mode arith`（整数常量算术混淆，marshal
  不留明文常量）、`--obf-code 2`（属性链混淆）、`--wrap-mode`、
  `--runtime-patch`；`--jit` 诚实占位（构建告警，与 --rft-only 互斥）
- **v1.11.16-19 MCU/嵌入式**：`apelock mcu lock|issue|assets`（K230/ESP32
  MicroPython：源码混淆+PRF 加密+chipid 授权信封一机一码+多文件工程
  import 钩子+AI 模型 asset_unpack 流式解密）；真机验证 docs/MCU_K230.md

### 2. 授权体系（两线共享信任根）

| 功能 | 说明 | 引入 |
|---|---|---|
| Ed25519 许可证 v3/v2（五份实现互差分） | 标准密码学可审计 | v0.3-v1.3 |
| 多机绑定（逗号指纹，py+C 双端） | `--bind fp1,fp2` | v1.2/v1.5 |
| 吊销/not_before/功能位/CI 计数档 | `--revoke-file`/`features` | v0.6/v1.0 |
| 外部时间源 NTP/HTTP + **时钟防回拨（时间地板）** | `--time-source` | v0.6/**v1.8** |
| **时间源多源容错**（逗号分隔多值，逐个尝试，单源失败只跳过） | `--time-url`/`--time-server` | **v1.11.69** |
| **周期验权**（py 线程 + **C check-on-use**） | `--lic-check-interval` | v1.2/v1.5 |
| **产物自完整性巡检**（运行中替换→exit 9） | 随周期验权 | **v1.8** |
| **进程缓解策略**（禁扩展点注入面） | `--proc-mitigation` | **v1.8** |
| **离线激活**（挑战码=指纹+nonce 溯源） | `ops challenge/activate` | **v1.9** |
| **无云签名式激活**（`APELOCK-REQ1` 自校验 + `req=<nonce>` 绑定，别人的证装不上） | `license request/sign-req/install` | **v1.11.78** |
| **软许可策略层**（kind/seats/grace/interval/功能授权；格式零变更） | `license inspect/verify` | **v1.11.78** |
| **硬件锁抽象**（file 令牌+卷序列号 / cmd 厂商桥 / pkcs11） | `license dongle`、`dongle.enforce` | **v1.11.78** |
| **本机硬件密钥根**（TPM 2.0 EK / DPAPI / Keychain + TPM seal/unseal） | `license hwroot`、`--dongle hwroot` | **v1.11.79** |
| **TPM quote/PCR 验证**（nonce + AK 指纹防重放；许可证 `pcr`/`akhash` 策略） | `license hwroot attest/verify` | **v1.11.81** |
| **硬件根三级密钥派生** + SE 外部 helper 协议 | `license hwroot derive/helper` | **v1.11.81** |
| **多租户授权中心**（SQLite + SSE + APM 看板 + token 轮换/备份） | `license center`/`/api/stream`/`/ui/apm` | **v1.11.80** |
| **私有化授权中心**（init/TLS/双令牌/systemd+docker+nginx 交付资产） | `license center init/assets/serve` | **v1.11.78** |
| **APM 运营闭环**（8 字段白名单埋点 → spool → `/api/usage` → 闭环报表） | `license usage record/flush/apm` | **v1.11.78** |
| **运行期心跳三态降级**（不可达按宽限 / 4xx 绝不放行 / 默认带本机指纹） | `licclient.heartbeat` | **v1.11.78** |
| 授权运营台 MVP（issue/list/revoke/check） | `ops` | v1.6.1 |

### 3. 资源与 AI 保护

- **v1.11.19 licserver 收口**：吊销清单贯通（issue/renew/validate）+
  `/api/revoke`、`/api/list`、签发记录 JSONL、Token 认证、每 IP 限流、
  续期宽限期可配（`--grace-days`）、监听地址可配；诚实边界：单进程
  参考实现，生产仍需 HTTPS 反代 + 数据库
- **v1.11.78 许可体系补全**：licserver 新增 `--tls-cert/--tls-key`
  （原生 TLS，不再强依赖反代）与 `/api/usage`、`/api/stats`；
  `license center` 把「密钥/令牌/状态/TLS/交付资产」收敛成一条命令，
  内网 `docker compose up -d` 即可交付。诚实边界：`seats` 是声明式
  约束不是分布式计数；`file` 硬件锁是移动介质绑定；APM 埋点不参与
  授权判定。详见 [`LICENSE_SYSTEM.md`](LICENSE_SYSTEM.md)。

| 功能 | 说明 | 引入 |
|---|---|---|
| APE-Asset 加密容器（逐文件 PRF+HMAC） | `assets pack/verify/info` | v0.8 |
| v2 分块（随机访问/流式校验）+ 压缩 | `--chunk-size/--compress` | v1.2 |
| **代码侧种子**（资源只能被被保护代码解锁） | `--asset-seed-file/--code-seed` | v1.2 |
| 权重指纹/防调包（`verify_weights`） | 泄露溯源 | v1.0 |
| AI 水印：float32 LSB / 图像扩频（4 轮投票，20% 扰动 0.85） | `aiwm` API | v1.1-v1.6 |
| token green-list 检测器（绿色 1.0 vs 随机 0.50） | `detect_text_watermark` | v1.6 |
| **watermark CLI**（三态 embed/detect） | `watermark` | **v1.9** |

### 4. Java / C#

| 功能 | 引入 |
|---|---|
| 注释剥离/字符串加密/保守重命名（switch 体加密） | v0.5/v1.2 |
| **跨文件类名重命名**（保守符号表） | v1.6 |
| 编译自验证（javac `--java-release` 8/11/17 矩阵 / Roslyn + **C# csproj 项目级**） | v1.2/v1.5 |
| 编译后加固适配（ProGuard/R8/ConfuserEx/**Dotfuscator**） | v0.6 / P1 |
| **AST 级整数常量混淆**（表达式树判定，`--clike-arith`） | P1 |
| **保守控制流平坦化**（if/else 链 → `while+switch` 状态机，`--clike-flatten`） | P1 |
| keep 规则单一真源（ProGuard/R8/ConfuserEx/Dotfuscator 共用） | P1 |
| **Java DS 原型 + Go/No-Go 备忘录**（可运行、含绕过演示；生产仍外接专业加固） | **v1.11.81（实验，No-Go）** |

### 5. 分发与运维

| 功能 | 引入 |
|---|---|
| 多版本合并 + run.py 分派器（`merge`） | v0.6 |
| 跨平台运行时单目录共存（CI 四平台×7 版本矩阵含 3.15 + `runtime install/fetch`） | v1.1-v1.3/**v1.11.73** |
| C 源码随包（pip 装后 build-runtime 开箱即用） | v1.3 |
| **单 exe 自解压**（`apebox pack --exe`） | v1.6.1 |
| **交付核对**（`deliver-check`：lic 验签/ABI/salt 告警/资源） | **v1.9** |
| **构建清单签名/校验**（`manifest sign/verify`：Ed25519 + 逐文件 SHA-256；带 `.sig` 无公钥 fail-closed） | **v1.11.87** |
| `init` 配置模板 / doctor 自检 / GUI（单文件+目录批量）/ webui 五面板 | v1.9 |
| **三层配置**（`~/.apelock/config.toml` → `apelock.toml`，表级合并、`[]` 可清空继承）+ `apelock config [--json]` 查看生效结果 | **v1.11.69** |
| `apelock.json` 钩子 / `--ci` JSON 摘要 | v0.6 |
| 发布流水线（release.yml + runtimes-pypi job） | v1.3/v1.6.1 |
| SECURITY.md（报告流程/范围边界/密钥应急） | **v1.9** |

### 6. ApeBox v1.0（Rust 用户态壳，零第三方 crate）

零依赖密码学（sha/hmac/Ed25519，RFC 向量）· .lic v3 兼容验签 · 同公式指纹 ·
ABX v1/v2 加密容器 · **解锁 .ape + `run --asset` 携带** · 受控运行（提取→运行→擦除）·
单 exe 自解压 · Authenticode verify/sign · runtime install/fetch · CI 三平台

### 7. 质量度量（当前）

- apelock：**173 个测试模块 / 全量约 2k 项**回归（快速层 146 模块，另 27 个慢测模块见 `tests/slow_modules.txt`）+ 3.9/3.12 主腿（3.11/3.13/3.14 VM 腿覆盖），ruff 零告警；v1.11.73 新增 `tests/test_support_matrix.py` / `tests/test_free_threading.py`
- fuzz：C 层 ASAN（crypto/vm）+ **Python API**（hwroot 参数 / SSE 租户鉴权 / lic_parse，固定 seed 4000 轮）+ swtpm quote 协议腿（缺模拟器 SKIP）；审计结论仍为「未委托」
- Linux 真机（VMware Ubuntu 22.04 / gcc 11.4 / Python 3.10）：真实 `build-runtime` + `pack --rt c` E2E 通过；aarch64 交叉编译产物经 `targetplat.select` 命中，`--platform linux-aarch64` 裁剪成功；快速层 894 tests exit 0（110 skip 为 3.10 VM opcode 限制）
- apebox：24 项 cargo 测试 + **12 项跨语言差分**全绿
- CI：ubuntu+windows+macos × 3.8–3.15（3.15 转正）+ Linux arm64 + 3.13t/3.14t 实验腿 + fuzz + 性能门禁（C-VM <5×）+ benchmark

### 8. 明确不做（v1.11.73 平台对齐决策）

| 不做项 | 理由 / 替代 |
|---|---|
| 预编译运行时 wheel（随 PyPI 分发二进制） | 零第三方依赖 + 供应链信任模型是刻意选择；替代为 Release 附件 + `runtime-pack` + 目标机 `build-runtime`，构建机需目标平台编译器 |
| PyArmor 8/7 宽架构硬保护（mips/ppc64le/riscv64/loongarch64/android/alpine/freebsd） | 源码层 `--rt py` 本就可用；硬保护按目标机个案支持，不追全矩阵 |
| JIT / Themida | 商业闭源壳 / 需随包分发解释器，沿用 COMPARISON §六 决策 |

四层支持声明（`source` / `c_runtime` / `c_vm` / `free_threading`）以
`apelock/support_matrix.py` 为唯一真源，`apelock doctor` 与 README /
COMPATIBILITY / COMPARISON 均从它取数。C-VM 停在 3.11–3.14，free-threading
过测前恒为 `untested`。

## 二、可升级/更新项（按价值排序）

### A. 保护强度主线（唯一实质追赶项）

| 项 | 说明 | 前置 |
|---|---|---|
| **VM 异常表模拟** | try/except 进 VM（当前回退）→ 覆盖率向 ~70% 推进；需 Python 栈机 + C 双端 3.12+ 异常表语义 | 建议专项迭代，fuzz 台已就绪护航 |
| VM 第二期收尾 | v1.11.63 已补推导式（PEP 709 内联）/try-finally；余 STORE_ATTR/STORE_GLOBAL、FORMAT_VALUE/BUILD_STRING、UNPACK_SEQUENCE/EX、GET_LEN、RAISE_VARARGS、BEFORE_WITH | 小 |
| dyn 真重加密 | 评估结论：不做（协议风险>收益，见 ALIGNMENT_PATH）；如需 C 端 per-call 密钥轮换需重设计条目协议 | — |

### B. 资源/分发

| 项 | 说明 |
|---|---|
| **APE-Asset 增量更新** | 指纹 diff + 块级重传协议（大项）；当前整包重发 |
| apebox 随 wheel 分发 | platform wheel 内嵌 apebox 二进制，`pip install apelock` 免装 Rust（CI 打包已半就绪） |
| `.ape` 压缩条目 Rust 解锁 | 需 inflate（评估：不内建，引单一严审 crate 或保持 apelock 解锁） |
| 首个 tag 打通发布链 | release.yml + runtime-matrix + runtimes-pypi 全链尚未真实触发过 |

### C. 易用性收尾

| 项 | 说明 |
|---|---|
| ~~**构建工具链超时兜底**~~ | ✅ **v1.11.70 完成**：`run_proc` 整树 kill + 部分输出保留 + FATAL fail-fast；`WindowsSDKVersion` 传给 Nuitka-Scons。真实 Nuitka 模块编译从 >15 min 挂死变成 22.9 s 通过 |
| ~~**Linux 真机验证**~~ | ✅ **v1.11.71 完成**：VMware Ubuntu 22.04 上 gcc 编译 / 签名 / E2E 全通；aarch64 交叉编译 + `--platform linux-aarch64` 裁剪通。真机暴露的 `_len`、`os.O_BINARY`、GBK 三处移植性缺陷同时修掉 |
| webui ops 面板 | 签发/统计/吊销进 webui（CLI 已全有） |
| `vm-coverage` 集成进 trace | pack --trace 输出里带归属汇总行 |
| 国际化错误消息 | 当前中文为主，英文环境可读性 |
| 类型注解覆盖 | mypy 渐进式引入 |

### D. 信任与生态（非代码）

| 项 | 说明 |
|---|---|
| **独立安全审计** | **未进行**（只能外部委托）。已备委托包：`scripts/audit_bundle.py`、`docs/AUDIT_READINESS.md`、`docs/CLAIMS.md`；范围建议 apebox 密码学 + apelockrt C 件 + vmenc |
| 生产案例积累 | 对标 Virbox 的最大非技术差距 |
| 3.15+ 跟进 | CI 矩阵驱动，发布时加腿 |

### E. 页面 / 接口层仍有缺口（未实现，不写成已支持）

| 项 | 真实状态 | 说明 |
|---|---|---|
| OpenAPI 契约 | **未实现** | `apelock/packaging/server.py` 目前是手写路由，尚无 OpenAPI/Swagger 文档生成或契约校验；`docs/PACKAGING_PLATFORM_WEBUI_PLAN.md` / `PACKAGING_PLATFORM_WEBUI_REQUIREMENTS.md` 只是规划，不代表落地。对外不得称“提供 API 契约文档” |
| 首个真实 tag 发布链 | **未触发过** | `release.yml` + `runtime-matrix.yml` + `runtimes-pypi` 全链已在仓库编排，但尚无真实 tag 端到端跑通证据 |
| webui ops 面板 | 部分 | 签发/统计/吊销的 CLI 能力齐全，webui 操作入口仍缺（见 C 区） |

> 已销项（不再是缺口）：C-VM 计时已收敛到 `benchmarks/benchmark.py --vm`
> （正式入口，三向对拍用例见 `tests/_vm_c_cases.py`），`docs/VM_PERFORMANCE.md`
> 不再引用开发期临时脚本。

## 三、文档索引

| 文档 | 内容 |
|---|---|
| [USAGE.md](USAGE.md) | 使用手册（安装/10 分钟上手/场景/速查/FAQ） |
| [ASSETS.md](ASSETS.md) | 资源保护指南 |
| [FEATURES_ROADMAP.md](FEATURES_ROADMAP.md) | 全景路线图 |
| [ALIGNMENT_PATH.md](ALIGNMENT_PATH.md) | 对齐路径（批次勾销记录） |
| [COMPARISON_VIRBOX.md](COMPARISON_VIRBOX.md) / [COMPARISON_APEBOX_VIRBOX.md](COMPARISON_APEBOX_VIRBOX.md) | 竞品对标（商业壳线） |
| [VIRBOX_ALIGNMENT_PLAN.md](VIRBOX_ALIGNMENT_PLAN.md) | Virbox 对齐实施步骤（A 必达 / B 决策门 / C 不对齐，含验收标准） |
| [COMPARISON_PYARMOR.md](COMPARISON_PYARMOR.md) | 竞品对标（PyArmor 9 脚本类型 + `gen` 24 选项逐条） |
| [SECURITY.md](../SECURITY.md) | 安全策略 |
| [AUDIT_READINESS.md](AUDIT_READINESS.md) | 第三方审计准备度（范围/流程/选型/验收；**未审计**） |
| [CLAIMS.md](CLAIMS.md) | 对外声明登记表（可用/禁止表述 + 证据） |
| [LICENSE_SYSTEM.md](LICENSE_SYSTEM.md) | 许可体系（离线激活/软许可/硬件锁/硬件密钥根/授权中心/APM） |
