# Windows 伴生内核守卫（P9，可选组件）

> **定位：可选、独立签名、独立威胁模型的伴生产品，不属于 ApeBox 核心（非核心依赖）。**
> ApeBox 默认仍是纯用户态；用户显式安装 `ApeBoxGuard.sys` 后，
> `apebox run --guard=auto|require` 才会把入口进程登记给驱动。
> 不安装 = 行为与 P7 完全一致，核心不产生任何新依赖。

对外口径：[`docs/CLAIMS.md`](CLAIMS.md) 的 **C-18 / X-14**。
P7 用户态加固见 [`docs/ANTI_UNPACK_HARDENING.md`](ANTI_UNPACK_HARDENING.md)。
驱动源码与构建说明：[`apebox/guard/windows/`](../apebox/guard/windows/)。

---

## 1. 为什么需要这一层

Windows 上，**同一用户**可以合法地 `OpenProcess(PROCESS_VM_READ)` 读取
自己启动的进程，再用 Process Hacker / x64dbg / `procdump` 转储。
这是“付费用户本人提取载荷”的核心路径，**纯用户态没有合法手段拒绝**：
读内存的调用者就是同一个用户。

| 攻击者档位 | 仅 P7（用户态） | P7 + P9（已装驱动） |
|---|---|---|
| 普通用户 + 现成 dump 工具 | 部分（黑名单可改名绕过；同用户可读自己进程） | **挡住**（句柄权限被剥） |
| 许可证持有者、**非管理员** | **挡不住** | **挡住**（读不了自己进程；非管理员停不了驱动） |
| 许可证持有者、本地管理员 | 挡不住 | **部分**：能停驱动/进安全模式/装自签驱动，但门槛从“下载工具”抬到“内核操作 + 重启” |
| 内核攻击者 / DMA / hypervisor | 挡不住 | **挡不住**（如实边界，不承诺） |

> 关键判断：P9 的收益高度依赖客户是否以**标准用户**运行。
> 企业锁定终端收益最大；开发者/本机管理员场景收益有限。
> 因此它是“可选”，不是默认。

---

## 2. 威胁模型增补

### 覆盖（新增 T27–T29）

| # | 威胁 | 缓解 | 证据 | 边界 |
|---|---|---|---|---|
| T27 | 同用户读取/调试受保护进程内存 | 驱动对已登记 PID 剥 `PROCESS_VM_READ/WRITE/OPERATION` 与 `THREAD_GET/SET_CONTEXT/SUSPEND_RESUME` | `apebox/guard/windows/src/driver.c:GuardPreOperation`、`apebox/crates/apebox-core/src/guard.rs` | 只保护登记 PID；管理员可停驱动；子进程默认不保护 |
| T28 | 许可证持有者（非管理员）自行转储入口进程 | 可选 P9 驱动对已登记 PID 剥读写/调试句柄；入口进程以 `CREATE_SUSPENDED` 创建，登记后恢复 | `apebox/crates/apebox-cli/src/main.rs:cmd_run`、`apebox/crates/apebox-core/src/guard.rs:resume_process` | 驱动不可用时 `auto` 退回 P7；子进程默认不保护 |
| T29 | 伪造/旧版驱动冒充 ApeBoxGuard | 客户端校验 `ProtocolVersion` 与能力位；版本不符视为不可用，不猜测降级 | `guard.rs:probe`、`guard.h:APEGUARD_PROTOCOL_VERSION` | MVP **未做驱动发布者签名校验**；恶意管理员可装自签驱动，见 §10 路线图 |

### 不覆盖（写死，避免销售口径漂移）

- 本地管理员停止/卸载驱动、改注册表、进安全模式、装自签驱动；
- 内核级攻击者、DMA、hypervisor 快照、物理接触；
- 受保护入口进程派生/拉起的**子进程、孙进程**（MVP 不继承）；
- 拿到解密密钥后的离线解密（密钥边界 != 句柄边界）；
- 驱动未安装/未启用（`--guard=off` 或 `auto` 退回 P7）时的转储；
- 非 Windows 平台（macOS/Linux 用系统原语，见 §9）。

---

## 3. 架构

```text
apebox run --guard=auto
   │
   ├─ guard::probe()  ── CreateFileW("\\.\ApeBoxGuard") ──> 驱动 GET_INFO
   │                                                         │
   ├─ CreateProcess(CREATE_SUSPENDED) ── 入口进程挂起（尚未执行 Python）
   ├─ guard::protect(child_pid, flags) ── DeviceIoControl ──> GuardProtect()
   │                                                         │  登记 {pid, owner=apebox, flags}
   │                                                         ▼
   │                                              ObRegisterCallbacks 拦截
   │                                              其它进程对该 pid 的句柄请求
   ├─ guard::resume_process(child_pid) ── Toolhelp32 ResumeThread（恢复执行）
   ├─ ... 运行 ...                               （剥 VM/线程上下文权限）
   └─ guard::unprotect(child_pid) ─────────────────────────> 清理登记
```

**驱动不持有任何密钥**，也不参与许可证/解密判定；授权与解密的信任根仍在
用户态 `.lic` / ctx 派生链。驱动只改**句柄访问掩码**。

---

## 4. 协议

设备：`\\.\ApeBoxGuard`（内核 `\Device\ApeBoxGuard`）

| IOCTL | 功能 | 输入 | 输出 |
|---|---|---|---|
| `0x80002000` | GET_INFO | — | `APEGUARD_INFO`（32B） |
| `0x80002004` | PROTECT | `{pid, flags}`（8B） | `ULONG` 返回码 |
| `0x80002008` | UNPROTECT | `{pid, 0}`（8B） | `ULONG` 返回码 |
| `0x8000200C` | QUERY | `{pid, 0}`（8B） | `1/0` |
| `0x80002010` | LIST | — | `APEGUARD_LIST`（2064B） |

返回码：`0=OK`、`1=ALREADY`、`2=NOTFOUND`、`3=DENIED`、`4=FULL`、`5=UNSUPPORTED`。

```c
typedef struct _APEGUARD_INFO {
    ULONG ProtocolVersion;   /* = 1 */
    ULONG Capabilities;      /* bit0 PROTECT, bit1 UNPROTECT, bit2 QUERY, bit3 LIST */
    ULONG DriverBuild;       /* = 2；客户端要求 >= 2 */
    ULONG Reserved;
    UCHAR BuildId[16];
} APEGUARD_INFO;

typedef struct _APEGUARD_REQUEST { ULONG Pid; ULONG Flags; } APEGUARD_REQUEST;

typedef struct _APEGUARD_ENTRY_INFO {
    ULONG Pid; ULONG OwnerPid; ULONG Flags; ULONG Reserved;
} APEGUARD_ENTRY_INFO;

typedef struct _APEGUARD_LIST {
    ULONG ProtocolVersion;   /* = 1 */
    ULONG Count;             /* 有效条目数 */
    ULONG Capacity;          /* = 128 */
    ULONG Reserved;
    APEGUARD_ENTRY_INFO Entries[128];
} APEGUARD_LIST;
```

`LIST` 仅用于诊断/展示，只读遍历保护表，不做授权判定，也不改变任何条目；
旧驱动不实现 `LIST` 时客户端显示“列表不可用”，不影响 PROTECT/UNPROTECT。

> **兼容性**：客户端要求 `DriverBuild >= 2`（build 2 起，登记 owner 的句柄
> 请求不剥，否则无法恢复 `CREATE_SUSPENDED` 线程）。更旧的驱动视为不可用：
> `auto` 退回 P7，`require` 拒启；不猜测降级。

常量与结构体以 `apebox/guard/windows/src/guard.h` 为唯一契约源；
Rust 客户端 `guard.rs` 必须逐值一致，`tests/test_v1184_p9_windowsguard.py`
会做源码级交叉校验（IOCTL 展开值、能力位、返回码）。

---

## 5. 驱动行为

### 5.1 剥掉的访问权

| 对象 | 剥掉 | 直接效果 |
|---|---|---|
| Process | `PROCESS_VM_READ` / `PROCESS_VM_WRITE` / `PROCESS_VM_OPERATION` | 读/写内存、远程注入失败 |
| Thread | `THREAD_GET_CONTEXT` / `THREAD_SET_CONTEXT` / `THREAD_SUSPEND_RESUME` | 改寄存器、挂起线程失败 |

保留 `PROCESS_QUERY_*` 与 `PROCESS_TERMINATE`：任务管理器仍能看到进程、
仍能结束它（避免把“保护”做成“防杀”而扩大边界）。

### 5.2 授权规则（防止互相加锁/恶意保护）

- 设备 ACL 允许标准用户打开设备（受保护进程通常以普通用户运行，
  需要自我登记）：`D:P(A;;GA;;;SY)(A;;GA;;;BA)(A;;GRGW;;;WD)`。
- **谁能打开设备不是授权边界**；驱动内做 owner 规则：
  - `PROTECT` 任何调用者都可发起，但记录 `owner = 调用者 PID`；
  - `UNPROTECT` 只允许 `调用者 == owner` 或 `SYSTEM`；
  - **登记 owner 自己的句柄请求不剥**（用于恢复 `CREATE_SUSPENDED` 线程、
    运行期轮询与清理）；owner 与 SYSTEM 本来就能 `UNPROTECT`，因此不扩大
    边界；
  - 拒绝 `PID 0/4`（Idle/System），并用 `PsLookupProcessByProcessId`
    确认目标存在，避免登记伪造 PID。
- 进程退出时由 `PsSetCreateProcessNotifyRoutineEx` 清理该 PID 以及
  由它作为 owner 的条目，防 PID 复用导致误保护。

### 5.3 卸载策略

- 发布构建**不设置 `DriverUnload`**：`sc stop` 失败，管理员需重启才能卸载；
- 开发构建 `-DevUnload` 才允许 `sc stop`（便于迭代）；
- 这是“提高成本”，不是“阻止管理员”。管理员仍可进安全模式/改注册表。

### 5.4 兼容性

- 只用文档化 API（`ObRegisterCallbacks` / `PsSetCreateProcessNotifyRoutineEx` /
  `IoCreateDeviceSecure`），**不 hook SSDT、不改内核代码段**，HVCI 下可用；
- 不使用未导出的 `EPROCESS` 偏移。

---

## 6. 使用

```powershell
# 管理员 PowerShell：安装并启动
apebox guard install --sys "C:\Program Files\ApeBox\ApeBoxGuard.sys"
apebox guard status

# 运行（默认 auto：有驱动就用，没有就退回 P7）
apebox run bundle.abx --python python --guard=auto

# 强保证：没有驱动/登记失败就拒启
apebox run bundle.abx --python python --guard=require

# 完全不用驱动
apebox run bundle.abx --python python --guard=off

# 诊断/埋点
apebox doctor
apebox guard status        # 驱动状态 + 当前受保护 PID
apebox run ... --trace trace.json
```

`--trace` 新增字段：`guard_mode`、`guard_present`、`guard_protected_pid`、
`guard_result`、`guard_resumed_threads`。

---

## 7. 失败与降级

| `--guard` | 驱动在 | 驱动不在 | 登记失败 |
|---|---|---|---|
| `auto`（默认） | 启用 | 退回 P7，`doctor` 标未安装 | 告警，退回 P7 |
| `require` | 启用 | **启动前拒启** | **终止入口并报错** |
| `off` | 不用 | 不用 | 不调用 |

**启动竞态已关闭（v1.11.85）**：驱动可用时入口进程以
`CREATE_SUSPENDED` 创建，`protect` 返回后（成功，或 `auto` 降级继续）再用
Toolhelp32 `ResumeThread` 恢复执行，Python 不会在登记前运行；`require`
登记失败则在恢复前直接终止。若恢复失败（找不到挂起线程），客户端立即
终止该进程并报错，不会留下永久挂起的子进程。
`--guard=auto` 在驱动不可用时仍按普通方式创建进程（无保护、无挂起）；
`--guard=require` 在创建前就检查驱动，不可用则拒启。

---

## 8. 签名与分发

1. **EV 代码签名证书** + Microsoft Partner Center **attestation 签名**：
   可分发给普通 Win10/11，无需 WHQL；
2. 大规模企业分发 / Windows Update 再走 **WHQL/HLK**；
3. `ApeBoxGuard.sys` 与 `apebox.exe` 建议同一发布者，降低“伪造客户端
   去登记别人进程”的风险（MVP 尚未在驱动内校验收紧，见 §10）；
4. 升级流程：`sc stop`（发布构建不可用）→ 重启 → 替换 `.sys` → `sc start`，
   或在安装包里用 `pnputil` 更新；
5. 服务名固定 `ApeBoxGuard`，便于运维与卸载脚本。

---

## 9. 平台替代（不写驱动的理由）

| 平台 | 同用户隔离来源 | 结论 |
|---|---|---|
| Windows | 默认允许同用户读自己进程 | **唯一需要 P9 的平台** |
| macOS | `taskgated` + SIP + Hardened Runtime：非 root 无法 `task_for_pid` 其它进程；ES 框架需苹果特批 entitlement | 不写内核组件；用签名 + Hardened Runtime + P7 |
| Linux | `prctl(PR_SET_DUMPABLE,0)`（ApeBox 已有）+ YAMA `ptrace_scope=1`：非 root/CAP_SYS_PTRACE 无法读他人进程 | 不写 LKM/eBPF；用系统原语 + P7 |

---

## 10. 成本、运维与路线图

**成本（Windows 驱动一条线）**

| 项 | 估算 |
|---|---|
| 首版开发（驱动 + IOCTL + 单测 + Win10/11 实测） | 2–3 人月 |
| 签名 | EV 证书约 $300–500/年；attestation 免费；WHQL 另算 |
| 持续维护 | 每个 Windows 大版本回归 `ObRegisterCallbacks` 语义与 HVCI 默认范围 |
| 责任 | 驱动崩溃 = 蓝屏；驱动漏洞 = 本地提权。建议二进制分发 + 源码延迟公开 |

**路线图（按优先级）**

1. 驱动内校验调用者发布者（`IoGetCurrentProcess` + 映像签名/证书钉扎），
   拒绝非 ApeBox 客户端登记；
2. 可选子进程继承（Job/Object 回调或父 PID 标记）；
3. ~~`QUERY` 批量查询 + `doctor` 显示“当前受保护 PID”~~（v1.11.86：新增
   `LIST` IOCTL，`apebox guard status` 逐条列出，`doctor` 汇总显示）；
4. PPL（Protected Process Light）：需要微软特批，开源项目默认不做。

---

## 11. 文档同步清单（改本组件时必须一起改）

- `docs/CLAIMS.md`：**C-18**（可用表述）、**X-14**（禁止表述）；
  同时保留 **X-12** 的“不承诺绝对”口径；
- `docs/SECURITY_THREAT_MODEL.md`：T27–T29；
- `docs/ANTI_UNPACK_HARDENING.md`：P9 小节与平台差异表；
- `docs/COMPARISON_VIRBOX.md` / `COMPARISON_APEBOX_VIRBOX.md`：
  “非管理员档已收窄；管理员/内核档仍为品类差”；
- `apebox/README.md`：`guard` 子命令与 `--guard` 开关；
- `tests/test_v1184_p9_windowsguard.py`：文档/协议/证据同步性。
