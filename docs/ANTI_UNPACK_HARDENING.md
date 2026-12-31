# P7 用户态防脱壳加固（v1.11.82；P9 可选伴生守卫见 §P9）

> 结论先行：**P7 只提高攻击成本，不构成 Virbox 式内核级防脱壳。**
> Virbox VBP 4 的「PE 防脱壳 / 防脱授权」由签名驱动在内核态拦截内存读取、
> 写内存与脱壳转储；ApeLock / ApeBox 是纯用户态开源工具链，在权限对等的
> root / 管理员面前没有硬边界。本版做三件**能诚实落地**的事。

## 覆盖范围

| 项 | 机制 | 证据 | 边界 |
|---|---|---|---|
| **P7a 内存页防 dump** | 解密明文改由 `SecretBuf` 持有：创建时对所在页 `madvise(MADV_DONTDUMP)`（Linux/macOS）/ `VirtualProtect(PAGE_NOCACHE)`（Windows）；`Drop` 时 volatile 覆写清零 | `apebox/crates/apebox-core/src/memguard.rs`、`container.rs` 的 `VerifiedBundle.files` | 不是反内存读取：同权限 `ptrace`/`ReadProcessMemory` 仍可读；Unix 页对齐可能把相邻页一并排除（只影响可观测性）；Windows 无用户态「按页禁止进 minidump」开关，`PAGE_NOCACHE` 只降低残留；FFI 失败静默降级 |
| **P7b 运行期内存自校验** | `apebox run` 启动入口进程**之前**建立基线：关键函数前 16 字节 volatile 快照 + SHA256；导入符号（`dlsym`/`GetProcAddress`）地址快照；RASP-lite 每周期复检，变化即终止 | `apebox/crates/apebox-core/src/selfcheck.rs`、CLI `rasp_check_once` | 只覆盖**显式登记**的函数/符号（`DEFAULT_FN_NAMES` / `DEFAULT_IMPORTS`），不是全代码段哈希；基线建立前被打补丁无法发现；平台解析失败则不纳入复检，**不是**「校验通过」 |
| **P7c 注入面检测** | 读 `/proc/self/maps`（Linux）/ `_dyld_get_image_name`（macOS）/ `EnumProcessModules`（Windows），与已知 dump/插桩工具名黑名单比对；命中即拒启/终止 | `apebox/crates/apebox-core/src/injection.rs` | 启发式黑名单（frida / x64dbg / cheatengine / valgrind / pin …），改名、静态链接或内核驱动可绕过；不做全量白名单以免误杀合法插件；枚举失败视为未发现 |

## 开关与可观测性

- 三项加固共用现有 `--no-anti-debug` 开关：显式关闭反调试时，P7b/P7c 一并关闭（自解压 EXE 无此出口）。
- `apebox doctor` 新增三行：当前平台的内存加固手段名、注入面检测说明、内存校验范围说明。
- `apebox run --trace` 记录 `p7_fn_baselines` / `p7_import_baselines` / `p7_mem_guard` 字段，可核对基线是否建立成功。

## 已覆盖 vs 未覆盖

- ✅ **防脱授权**（剥离许可证）此前已实质覆盖：`lic-wrap` 让载荷密钥参与 `.lic` 派生，`wrap_sig=1` 进签名；剥离校验分支无法解出密文。
- ❌ **P7 防脱壳**（dump 解包后的内存镜像）：未覆盖，且不加。CPython 执行前字节码必然明文驻留解释器内存；用户态无法阻止同机高权限进程读取。这是与 Virbox 的**品类差**，P7 明确不追（见 `VIRBOX_ALIGNMENT_PLAN.md` §4）。
- ⚠️ **Windows 同用户读内存**：由**可选 P9 伴生驱动**单独处理（见 [`KERNEL_GUARD_WINDOWS.md`](KERNEL_GUARD_WINDOWS.md)）。它不是 P7 的一部分，也不改变“管理员/内核可绕过”的边界；只把**非管理员**场景的 dump 路径收窄。
- ❌ **AI 逆向防护**：未覆盖。VBP 4 的该项依赖厂商积累的样本/模型能力，非本工具链可复刻。

## 验证

- Rust 单测：`cargo test`（apebox workspace）覆盖页对齐/volatile 清零/SecretBuf 调试脱敏、
  hook 首指令识别（x86/x64 + ARM64）、IAT 解析往返、模块名规范化与 `/proc/self/maps`
  文本解析、RASP 负路径（篡改受控文件失败终止）。
- Python 侧：`tests/test_v1182_p7_antidump.py` 核对文档/证据/CLAIMS 三处同步。
- CI：`apebox-build.yml` 已有三平台 `cargo test --release`，自动跑上述单测。

## P9（可选）：Windows 伴生内核守卫

> **独立产品，不属于 P7，也不是 ApeBox 核心依赖。** 完整设计见
> [`KERNEL_GUARD_WINDOWS.md`](KERNEL_GUARD_WINDOWS.md)。

- 驱动：`apebox/guard/windows/src/driver.c`（`ObRegisterCallbacks` 剥
  `PROCESS_VM_READ/WRITE/OPERATION` 与线程上下文/挂起权限）。
- 客户端：`apebox/crates/apebox-core/src/guard.rs`；CLI 开关
  `apebox run --guard=auto|require|off`，`apebox guard status|install|uninstall`。
- 只保护**登记的入口 PID**；驱动不持有密钥；未安装时 `auto` 静默退回 P7。
- 启动竞态已关闭：入口进程以 `CREATE_SUSPENDED` 创建，登记后再恢复执行；
  恢复失败会终止进程，避免永久挂起。
- 边界：管理员可停驱动/重启绕过；不防内核/DMA/hypervisor；子进程默认不保护。
  **不承诺绝对不可转储**。

## 平台差异一页表

| 平台 | P7a 内存页 | P7b 自校验 | P7c 注入面 | P9 内核守卫 |
|---|---|---|---|---|
| Windows 10/11 x64 | ⚠️ `PAGE_NOCACHE`（无按页禁 dump） | ✅ 每周期复检 | ✅ 模块黑名单 | ✅ **可选**（需安装+EV 签名；挡非管理员） |
| macOS 13+ arm64/x64 | ⚠️ `MADV_DONTDUMP` | ✅ 每周期复检 | ✅ dyld 黑名单 | ❌ 不提供；Hardened Runtime + `taskgated` |
| Linux x64 | ⚠️ `MADV_DONTDUMP` | ✅ 每周期复检 | ✅ `/proc/self/maps` | ❌ 不提供；`PR_SET_DUMPABLE=0` + YAMA |

> ✅/⚠️ 只表示“该机制在本平台可用/有限”，不表示强度等价。
> P9 是唯一的内核态组件，且仅 Windows；它不是 P7 的升级版，是另一条产品线。

## S5.3 运行期八项加固

| # | 机制 | 证据 | 边界 |
|---|---|---|---|
| 1 | 受控目录权限：Unix `0700` / Windows `icacls /inheritance:r` 收紧 DACL | `container/container_harden.rs::harden_dir` | 尽力而为；DACL 失败返回 `dacl-failed` 标记，不宣称已收紧 |
| 2 | 实例标记 + 随机目录名 + `create_dir`（已存在即失败） | `write_marker` / `TempExtract::create_auto` | 标记只用于区分本工具目录，不是访问控制 |
| 3 | 崩溃残留清扫：只删带本工具标记且 pid 已死的目录 | `sweep_stale`（`create_auto` 启动时调用） | 无标记目录一律保留；强杀后下一次启动才清 |
| 4 | 信号/进程组清理：Unix `PR_SET_PDEATHSIG=SIGKILL` + 独立进程组；Windows Job Object `KILL_ON_JOB_CLOSE`；兜底 `taskkill /T /F` / `kill(-pgid)` | `process_guard.rs`、`kill_child_group` | 尽力而为；内核/管理员级绕过不在用户态边界内 |
| 5 | 运行中到期语义：RASP 复检发现到期 → 退出码 8 + 审计事件 | `rasp_check_once` 错误分类、`classify_exit("授权有效期")` | 依赖周期复检（默认 2s），不是实时中断 |
| 6 | 日志哈希链：每行绑定前一条 sha256，篡改/截断被检出 | `apebox-core/src/audit.rs`、`--audit-file` | 只提供完整性线索；整体重写日志仍可伪造链 |
| 7 | 符号链接/reparse/路径穿越：写前逐组件 `symlink_metadata` + 写后复核；清单路径白名单校验 | `container_path.rs::ensure_no_symlink`、`verify_written` | 防预置链接替换，不防同权限进程在写入后替换 |
| 8 | 三平台差异矩阵 + CI | `apebox-build.yml` 三平台 `cargo test --release` | macOS/Linux 加固由 CI 验证，本机只跑 Windows 腿 |

### S5.3 平台差异

| 平台 | 目录权限 | 进程清理 | 残留清扫 | 审计链 |
|---|---|---|---|---|
| Windows 10/11 x64 | `icacls /inheritance:r` + 当前用户完全控制 | Job Object `KILL_ON_JOB_CLOSE` + `taskkill /T /F` | `OpenProcess` 判活 | ✅ |
| macOS 13+ | `chmod 0700` | `PR_SET_PDEATHSIG` + 独立进程组 | `kill(pid,0)` 判活 | ✅ |
| Linux x64 | `chmod 0700` | `PR_SET_PDEATHSIG` + 独立进程组 | `kill(pid,0)` 判活 | ✅ |

> 「尽力擦除」措辞保持不变：覆写后删除不是安全删除保证（SSD/日志型文件系统仍可能残留）。
