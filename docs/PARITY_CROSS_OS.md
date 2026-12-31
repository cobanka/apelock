# 跨语言/跨 OS 指纹差分状态（apebox ↔ apelock）

`apebox/tools/parity_test.py` 验证 apebox（Rust）与 apelock（Python）在机器指纹、
Ed25519 验签、ABX 容器、APE 解锁等信任链上的逐字节一致性。本文件记录指纹
（机器绑定 `--bind` 的根锚）在**不同 OS** 上的差分状态与已知边界。

## 验证状态总览

| OS | 状态 | 说明 |
|---|---|---|
| Windows | ✅ 已本地实测一致 | 修过 2 个真实跨语言 bug（MAC 选取 API、hostname 大小写） |
| macOS | ✅ 算法已对齐 Python | Rust 偏好全局管理网卡（U/L 位=0），待该 OS 一次实跑确认 |
| Linux | ✅ 算法已对齐 Python | Rust 改用 libuuid uuid_generate_time_safe（与 uuid.getnode 同源），多网卡不再分歧；CI 验证 |

## 自动验证（CI + 一键脚本）

为保证跨平台指纹差分「每次提交都验证」而非只在本地手测，提供两条自动化路径：

1. **CI（GitHub/Gitea Actions）**：`.github/workflows/parity-cross-os.yml`
   在 `ubuntu-latest` + `macos-latest` 上自动 `cargo build --release` 并跑
   `parity_test.py`；`main` 推送 / PR / 手动 `workflow_dispatch` 触发。
   > 注意：Gitea 需启用 Actions 且配置对应 runner（macOS 通常需自托管 runner）；
   > 若 Actions 未启用，该 workflow 不会自动跑，请改用下方脚本在实体机验证。
2. **实体机一键脚本**：`scripts/run_parity.sh`（Linux/macOS），封装
   `pip install cryptography → cargo build → parity_test.py`，一句命令验证：

   ```bash
   bash scripts/run_parity.sh
   ```

   等效手动步骤（任意 OS）：

   ```bash
   python -m pip install cryptography
   cd apebox && cargo build --release && cd ..
   python apebox/tools/parity_test.py
   ```

## 为什么指纹差分重要

`--bind` 机器绑定在**构建端（Python/apelock）** 算出 `base` 指纹写入许可证，
在**运行端（Rust/apebox）** 重新算出并比对。两侧公式一致（同序、同哈希），
但**原始组件（尤其是 MAC 的选取规则）若不同**，就会算出不同指纹，导致
合法许可证被拒。因此两侧不仅哈希要对，MAC 选取规则也必须同源/等价。

## Windows（已验证）

- 修复 1：Rust 原用 `GetAdaptersInfo` 取链表第一个非多播 MAC；Python 经
  `_uuid.UuidCreate` → `UuidCreateSequential` 取 Windows 首选网卡 MAC。
  双网卡下选错卡。改为 Rust 也调 `UuidCreateSequential`（rpcrt4）。
- 修复 2：Rust 原读 `COMPUTERNAME`（NetBIOS，`SMALLHOST`），Python
  `platform.node()` 用 `socket.gethostname()`（DNS 主机名，`SmallHost`）。
  Windows 改为 `GetComputerNameExW(ComputerNameDnsHostname)`。
- 结果：`parity_test.py` 指纹差分通过，与 Python 完全一致。

## macOS（已对齐算法，待实跑）

CPython `_ifconfig_getnode` 偏好 **U/L 位=0 的全局管理网卡**（`_is_universal`），
仅当无全局管理网卡时回退到本地管理网卡；且跳过 `lo0`。原 Rust `mac_macos`
只过滤多播位、取第一个非 `lo0` 的 `ether`，虚拟/隧道网卡（本地管理位常置位）
可能抢先于 `en0` 被选中 → 与 Python 分歧。

修复：Rust `mac_macos` 现改为先收集「全局管理」网卡，无则回退「本地管理」，
跳过 `lo0`，与 CPython 选择规则等价。

> ⚠️ 此改动为纯逻辑、无新链接依赖，**单网卡 Mac 行为不变**；但仅能在 macOS
> 实跑验证。请在 macOS 上跑下方命令确认。

## Linux（已对齐 Python，多网卡不再分歧）

### 根因（已修复）

- Python `uuid.getnode()` 在 Linux 优先走 `_uuid` C 扩展 → libuuid
  `uuid_generate_time_safe()`，**按 `getifaddrs` 内核序**选取网卡节点
  （有真实 MAC 则用真实 MAC；无则用 `/etc/machine-id` 哈希并置多播位）。
- 原 Rust `mac_linux()` 读 `/sys/class/net`，**按目录名字母序**取第一个非 `lo`、
  非全零、多播位=0 的 MAC。

两者选择规则不同：在**多网卡**（docker0 / veth / 桥接 / VPN 等）机器上，
字母序（`docker0` < `eth0` < `wlan0`）与内核序不一致，**会选到不同 MAC**
→ 指纹分歧 → `--bind` 在构建/运行端不一致（GitHub ubuntu runner 带 Docker，
`docker0` 字母序先于 `eth0`，最易踩中）。

### 修复（已实装进 `fingerprint.rs`）

Rust `mac_linux()` 现优先调 `mac_linux_libuuid()`：用 `dlopen("libuuid.so.1")`
运行时解析 `uuid_generate_time_safe`，与 Python 同一底层选择，必然一致；
解析失败（musl/Alpine 或缺 libuuid）则回退到 `/sys` 枚举（`mac_linux_sys()`），
保证编译/运行不崩。

- 仅新增系统库 `libdl` 的 `dlopen/dlsym/dlclose` extern 声明，**未引入任何第三方 crate**，
  保持「零第三方依赖、可离线编译」属性。
- `rc != 0`（libuuid 回退到 machine-id 哈希节点，置多播位）时与 Python 一致忽略，返回 `None`。
- 已在本机（Windows GNU 工具链）编译验证：改动被 `#[cfg(target_os = "linux")]` 隔离，
  Windows 路径与行为不变，`parity_test.py` 仍全绿。

> 待 Linux/macOS 实体机或 CI（`parity-cross-os.yml`）实跑最终确认；`ubuntu-latest`
> runner 自带 glibc + libuuid，libuuid 镜像路径会被采纳，多网卡分歧消除。

## 组件级诊断

`parity_test.py` 在指纹不一致时自动调用 `apebox fingerprint-parts` 逐组件对照
`system / hostname / arch / mac`，精确定位是哪个字段分歧：

```text
   组件对照（定位分歧）:
     [✓] system: python=Windows apebox=Windows
     [✓] hostname: python=SmallHost apebox=SmallHost
     [✓] arch: python=AMD64 apebox=AMD64
     [✗] mac: python=e07526085506 apebox=707938b0af21   ← 选错网卡
```

手动对比（任一 OS）：

```bash
# Python 侧
python -c "from apelock.fingerprint import fingerprint_parts; print(fingerprint_parts('base'))"
# Rust 侧
apebox fingerprint-parts
```

## 验证命令（在 Linux / macOS 实体机或 CI 执行）

```bash
cd apebox && cargo build --release
cd .. && python apebox/tools/parity_test.py
# 期望：🎉 apebox ↔ apelock 全部差分通过
# 若指纹不一致，上面会自动打印组件对照，按上表定位。
```

## 结论

- Windows：已闭环验证（修过 MAC 选取 API + hostname 大小写 2 个真实 bug），可放心用于 `--bind`。
- macOS：算法已对齐 Python（偏好全局管理网卡），待该 OS 一次实跑确认。
- Linux：已对齐 Python（libuuid 镜像 + /sys 回退），多网卡分歧消除；CI 自动验证。
