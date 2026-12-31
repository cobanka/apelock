# ApeLock K230 使用指南（CanMV MicroPython）

> 适用版本：ApeLock v1.11.18+ ｜ 参照硬件：CanMV K230 V3.0-1G（CanMV
> v1.6 / µPy 1.21 rt-smart / RISC-V 64）｜ **真机 5/5 场景验证通过**
> （验证记录见文末附录 A）

K230（Canaan Kendryte，RISC-V 64 + KPU）为参照的嵌入式保护方案。
把桌面端 ApeLock 的三项能力带进 MicroPython 设备：

| 能力 | 说明 | 命令/组件 |
|---|---|---|
| 源码级混淆 | docstring 剥离 + 局部重命名 + 控制流平坦化 + 字符串加密（µPy 解码器） | `apelock mcu lock` |
| 加密 + 一机一码 | PRF 多层加密 + 授权信封（绑定 `machine.chipid()`，加密级绑定） | `apelock mcu lock --uid` / `mcu issue` |
| 资产保护 | APEASSET1 容器绑定设备指纹，设备端解密 | `apelock mcu assets` |
| MCU 运行端 | 纯 MicroPython、零第三方依赖的 loader | `mcu/apelock_mcu.py` |
| 固件级 C 加速 | 桌面端同源加密原语 → µPy 用户 C 模块 | `mcu/k230_firmware/` |

---

## 1. 环境要求

**构建端（PC）**：
- Python 3.9+，`pip install -e .`（仓库根目录）
- cryptography（签发许可证用）

**设备端**：
- CanMV K230 固件（v1.6 实测通过；µPy ≥1.21 走 deflate，旧版走 uzlib）
- TF 卡（/sdcard，存放交付文件）
- WiFi（用于文件分发与后续授权；凭据写在设备的 `wifi_config.json`）

**网络**：设备与构建端在同一局域网（构建端作为文件分发服务器）。

---

## 2. 快速上手（三条命令 + 一次部署）

```bash
# ① 构建端：密钥（幂等）
apelock genkeys -d keys

# ② 构建端：锁定源码 + 签发 + 资产（uid = 设备唯一标识）
apelock mcu lock app.py -o dist_k230 \
    --uid <设备uid> \
    --license keys/public.pem --keys-dir keys \
    --product MYAPP --expiry 2031-12-31
apelock mcu assets res/ -o dist_k230/model.ape --uid <设备uid>

# ③ 交付目录 dist_k230/ 共 4 个文件，全部拷到设备 /sdcard/：
#    apelock_mcu.py   ← 运行端 loader（随产物分发）
#    app_enc.py       ← 加密载荷
#    app.lic          ← 许可证（绑定该设备）
#    model.ape        ← 资产容器（绑定该设备）
```

设备端用户代码（放在业务入口，如 main.py）：

```python
import app_enc          # 解密 + 验权 + 运行业务代码（需同目录 4 文件齐全）

import apelock_mcu
data = apelock_mcu.asset_read('/sdcard/model.ape', 'model.bin')
```

首次运行 app_enc.py 会触发：本机 chipid 派生指纹 → 验签 → 拆授权信封
→ 解密 → 解压 → 执行。任何一环不符即拒绝（见 §6 场景表）。

---

## 3. uid 是什么、从哪来

uid = 设备唯一标识字符串。K230 上优先用芯片 ID：

```python
# 设备 REPL（CanMV IDE）执行：
import machine
c = machine.chipid()                    # bytearray（32B）
import binascii
print(binascii.hexlify(bytes(c)).decode())
# → 64 位 hex，例如 c1af7ef0b2db...f62a
```

`apelock_mcu.device_uid()` 的取值顺序（自动）：`machine.unique_id()`
→ `machine.chipid()`（hex 规范化）→ host 调试回退（`SHA256("apelock-mcu-host:"
+ sys.platform)` 的 64 位 hex，与构建端 `mcu.host_uid()` 对偶，v1.11.30 起
必须满足 uid 的 hex 契约）。
设备指纹 = `SHA256(uid)[:32]`（`device_fp()`），许可证 machine_fp、
授权信封、资产绑定三者共用，与桌面端 lic-wrap 逐字节对偶。

**推荐流程（编译后逐机签发）**：构建时不绑定（见 §4 模式 2），部署到
设备后跑一行 `print(apelock_mcu.device_fp())` 把指纹发回，构建端
`apelock mcu issue` 签发对应 .lic 即可——无需先收指纹再加密。

---

## 4. CLI 参考

### 4.1 `apelock mcu lock` — 锁定源码

```
apelock mcu lock FILE -o DIR [--uid UID] [--license 公钥.pem]
    [--keys-dir DIR] [--product NAME] [--expiry YYYY-MM-DD]
    [--salt PATH] [--seed N] [--per-device-key]
    [--no-rename] [--no-flatten] [--no-strings]
```

| 参数 | 说明 |
|---|---|
| `--uid` | 设备 uid；配合 `--license` 启用授权信封（加密级一机一码） |
| `--license` | Ed25519 公钥 .pem（嵌入产物，私钥侧签发） |
| `--keys-dir` | 私钥目录（含 private.pem，自动签发交付 .lic） |
| `--salt` | salt.bin 路径（缺省自动定位 apelock_runtime/salt.bin） |
| `--per-device-key` | 每机载荷密钥 `X_i=HMAC-X(uid)`（载荷逐机构建；签发端须同开关） |
| `--no-*` | 关闭对应混淆变换（默认全开） |

产物：`<stem>_enc.py`（载荷）+ `apelock_mcu.py`（loader）+ `<stem>.lic`。

**两种模式**：

| 模式 | 构建参数 | 绑定时机 | 强度 |
|---|---|---|---|
| 授权信封（推荐） | `--license` + `--uid` | 签发期（编译后逐机） | **加密级**：离 .lic 不可解密 |
| 无许可证 | 都不给 | 无 | PRF 加密，防静态提取，不防复制 |

### 4.2 `apelock mcu issue` — 为设备补发/续期 .lic

```
apelock mcu issue --uid UID --key 私钥.pem [--product N] [--expiry D]
    [--salt PATH] [--lic-dir DIR] [--id ID] [--per-device-key] [--print-lic]

apelock mcu issue --batch-csv factory.csv --key 私钥.pem
    [--salt PATH] [--lic-dir DIR] [--id-prefix P] [--per-device-key] [--force]
```

给出 `--salt` 时嵌入授权信封（lic-wrap 产物必需）。用于部署后逐机
签发、到期续期、换机重签。`--batch-csv` 的 CSV 列 = `uid,serial`
（首行可为表头）；`serial` 作为 `license_id` 与文件名，重复 uid/serial
默认拒绝，`--force` 才允许覆盖。`--per-device-key` 必须与构建端一致。

### 4.3 `apelock mcu lock-batch` — 量产批量构建

```
apelock mcu lock-batch SRC --csv factory.csv -o DIR \
    --license 公钥.pem --keys-dir keys [--salt PATH] \
    [--per-device-key] [--force] [--seed N]
```

默认：混淆一次 → 所有设备共用一份载荷 + `DIR/lics/<serial>.lic`。
`--per-device-key`：每台一个 `DIR/<serial>/`（载荷密钥 X_i 不同）。
完整产线流程见 `docs/K230_HARDENING.md` §2。

### 4.4 `apelock mcu assets` — 资产打包

```
apelock mcu assets DIR -o FILE [--uid UID] [--asset-key-file KEY]
```

APEASSET1 v1 容器（PRF+HMAC）；`--uid` 绑定设备指纹，设备端用
`asset_read` 解锁。`--asset-key-file`（32B）作为 outer_key，实现
“共享密文 + 每机密钥包装”；设备端先 `asset_key(wrap)` 再
`asset_read(..., outer_key=key)`。AI 模型/图片/视频等大文件建议分文件
打包、逐文件解密（见 §8 内存预算）。

### 4.5 `apelock mcu asset-key` — 生成/包装资产密钥

```
apelock mcu asset-key [-o asset.key] [--wrap-fp FP]
```

生成 32B 随机资产密钥；`--wrap-fp` 输出指向该设备指纹的 lic-wrap
信封（设备端 `apelock_mcu.asset_key()` 拆封）。

---

## 5. 设备端 API（apelock_mcu.py）

| API | 说明 |
|---|---|
| `boot(...)` | 解密+验权+执行载荷（单文件；*_enc.py 已封装）。新增 `revoke_file=`、`require_trusted_time=`、`time_trusted=`、`policy=`、`watermark=` |
| `boot_project(..., entry="main")` | 多文件工程：容器解密 + import 钩子（首次 import 才 exec；**解密是一次性的**，内存峰值≈产物 3-4 倍）+ 入口运行。不支持相对 import/动态 import；同样支持上述门禁参数 |
| `asset_read(path, name, bind_fp=None, outer_key=None)` | 整文件解密入内存，返回 bytes（小文件）；`outer_key` 为 32B 资产密钥 |
| `asset_unpack(path, name, out_path, chunk=65536, outer_key=None)` | **大文件流式解密到文件**（AI 模型；O(chunk) 内存 + 增量 HMAC；明文即用即删） |
| `asset_key(wrap_b64, fp=None)` | 拆开资产密钥信封，返回 32B 密钥（跨机拆封得到错误密钥） |
| `selfcheck()` | 固件特性自检：pow3/unhexlify/deflate_any/json/uid_source/fw_crypto/fw_policy——部署前必跑 |
| `device_fp()` | 本机指纹（SHA256(uid 的 hex)[:32]；uid 全分支统一 hex 规范化） |
| `check_license(pubkey, lic_text, fp, product, need_wrap, revoked_ids=None, require_trusted_time=False, time_trusted=None)` | 许可证验签+门禁+吊销+可信时间+信封拆封（boot 内部使用） |
| `watermark()` / `LICENSE_ID` | 验权成功后的许可证水印（license_id/machine_fp/product/expiry），用于泄露溯源 |
| `ApeLockError` | 门禁拒绝异常（消息与桌面端 refuse 一致） |

---

## 6. 一机一码验证矩阵（真机实测）

| 场景 | 结果 |
|---|---|
| 正确 .lic + 本机 | ✅ 载荷运行，业务输出正确（含字符串解密） |
| 缺 .lic | ❌ `ApeLockError: 缺少许可证文件` |
| wrap 篡改 1 字符 | ❌ `完整性校验失败（载荷被篡改或授权不符）` |
| 他人 uid 的 .lic | ❌ `许可证与本机不匹配` |
| 资产容器（本机绑定） | ✅ 解密读回；他人设备读取同容器 → 校验失败 |

---

## 7. 真机验证 / 批量部署工作流（scripts/k230/）

自动化通道：IDE 触发 → WiFi TCP 分发（推荐，二进制可传、可靠）。

```
scripts/k230/
  build_bundle.py <uid>   一键构建（genkeys→lock→负向 lic→资产），
                          输出在 $APELOCK_K230_OUT（默认 _out/，不入库）
  host_server.py          :8899 分发服务：收设备 chipid → 自动构建 →
                          下发 6 文件 → 收回测试结果存 _out/device_result.txt
  run_on_device.py        设备侧脚本（IDE 运行）：激活 WiFi → chipid 上报
                          → 拉文件 → 执行编排器 → 结果打印+回传
  apelock_test.py         5 场景编排器（T1-T5，见 §6）
  main.py / app.py / model.bin   设备入口 / 示例业务 / 示例资产
```

操作步骤：

1. 构建端启动 `python scripts/k230/host_server.py`（监听 :8899）
2. CanMV IDE 打开 `run_on_device.py` → 点运行（自动完成全流程）
3. 结果打印在 IDE 终端 `APELOCK-RESULT-BEGIN/END` 之间，并回传主机

量产部署：把 `run_on_device.py` 的下载器逻辑并入产品固件/启动脚本，
配合 `apelock mcu issue` 按 chipid 逐机签发。

---

## 8. 性能与内存预算

| 项 | K230 实测/估算 |
|---|---|
| Ed25519 验签 | 纯 Python 秒级；**apelockfw C 模块存在时自动走原生（毫秒级）** |
| PRF 解密 | 按块 XOR，O(1) 额外内存；峰值 ≈ 2×载荷/资产大小 |
| 多文件工程容器 | 解密一次性全量驻留（非按需），峰值 ≈ 产物 3-4 倍——大工程据此预算 |
| RAM 128MB（1G 型号） | 大模型资产 asset_unpack 流式解密；512KB 级资产实测无压力 |

**内存敏感型号（ESP32 等 520KB RAM）**：解密路径已按块化（v1.11.17），
>100KB 资产建议逐片或换大 RAM 型号。

---

## 9. CanMV v1.6 兼容性适配清单（真机实测，已固化进 apelock_mcu.py）

| 平台怪癖 | 适配 |
|---|---|
| `machine` 无 `unique_id` | 用 `machine.chipid()`（返回 **bytearray**，hex 规范化） |
| 无 `zlib`/`uzlib`（µPy 1.21 新栈） | `deflate.DeflateIO(BytesIO, ZLIB)` 三档兼容（deflate→zlib→uzlib） |
| `binascii.a2b_base64` 不收 str | `b64d` 入口 str→bytes 规范化 |
| VFS 不支持 append（EPERM） | 日志内存累积 + 整文件 `'w'` 重写 |
| 无 `sys.stdout`（输出直通 IDE） | 捕获业务输出用 `builtins.print` monkeypatch |
| 无 `os.path` | 文件存在性用 try/except |

## 10. 串口通道实测结论（scripts/k230_serial.py，仅无 IDE 场景参考）

- msh 控制台行缓冲 64B：`echo` 参数 ≤37 字符才干净写入
- `echo` 偶发**静默丢写**（回显正常、文件缺片）——不可靠，仅适合
  <700B 的 bootstrap；批量文件务必走 WiFi TCP（实测 6 文件全对）
- 设备串口 TX 确定性注入 0x00 噪声（cat 40B 稳定 41 个 NUL）——解析前剥离
- `cp` 对已存在文件不截断（先 `rm`）

---

## 11. 故障排查（FAQ）

| 现象 | 原因/处理 |
|---|---|
| `OSError: no available NIC` | µPy 会话网卡未激活——先 `network.WLAN(network.STA_IF)` + `connect(ssid, pwd)`（参考 run_on_device.py） |
| `EPERM`（写日志） | VFS 不支持 append——用 `'w'` 整文件重写 |
| `no module named 'uzlib'` | µPy 1.21 用 `deflate` 模块——更新 apelock_mcu.py（三档兼容已内置） |
| `can't convert str to int`（a2b_base64） | 传了 str——更新 apelock_mcu.py（已规范化） |
| `'bytearray' object has no attribute 'encode'` | chipid 返回 bytearray——更新 apelock_mcu.py（已规范化） |
| `ApeLockError: 许可证与本机不匹配` | .lic 签发给了别的 uid——用 `apelock mcu issue --uid <本机uid>` 重签 |
| `ApeLockError: 许可证缺少授权信封（wrap）` | 签发时没给 `--salt`——lic-wrap 产物重签需 `--salt salt.bin` |
| IDE 连接后 msh 串口失效 | 正常——µPy REPL（COM22）与 msh（CH342-A）是不同通道 |
| 串口大量 `\x00` | 设备 TX 通道噪声，解析前剥离（k230_serial.py 已内置） |

---

## 12. 诚实边界

1. **字节码级保护不适用**：marshal/dyn/自定义 VM/C 运行时都构建在
   CPython 字节码上；MCU 上保护主体 = 加密 + 授权，源码混淆为辅
2. **固件级 C 模块**（mcu/k230_firmware/）：host MSVC 编译对拍通过，
   未在 riscv64 真机编译；集成步骤见其 README_K230.md
3. **根防线在硬件**：软件层密钥终在设备上，量产请配合 K230 Secure
   Boot / flash 加密；本方案解决授权管控与提高逆向门槛
4. **真机验证范围**：CanMV v1.6（µPy 1.21）+ 5 场景全过；其他固件
   版本先跑 `apelock_mcu.selfcheck()`（pow3/解压/unhexlify/json/
   uid 来源/fw_crypto/fw_policy）
5. **时钟信任**：v1.11.20 已自适应 2000/1970 纪元（`time.gmtime(0)`
   探测），但无 RTC/NTP 时 `time.time()` 不可信——expiry 属软限制；
   有 NTP 先 `ntptime.settime()`。v1.11.28 起可传
   `require_trusted_time=True` 强制要求时间可信；吊销列表用
   `revoke_file=`（每行一个 license_id，`*` 全吊销，缺文件 fail-closed）
6. **µPy CI**：`.github/workflows/micropython.yml` 在 µPy unix port
   （v1.21）跑 loader 冒烟（selfcheck/指纹/boot 验权/工程钩子/资产，
   best-effort）；真机为手工 nightly（scripts/k230）
7. **量产加固**：面向产线的威胁模型、每机密钥、批量签发、吊销/可信
   时间/水印、资产密钥、固件策略、Secure Boot/REPL/JTAG/HSM 检查单
   见 `docs/K230_HARDENING.md`；软件项回归见 `tests/test_v11128.py`

---

## 附录 A：真机验证记录（2026-10-31）

环境：CanMV K230 V3.0-1G，CanMV v1.6（µPy 1.21 rt-smart，build
2026-04-03），CanMV IDE 串口 COM22（µPy REPL），msh 控制台 CH342-A，
WiFi STA（192.168.1.9）接入局域网，主机 192.168.1.6 分发。

| 场景 | 真机结果 |
|---|---|
| T1 载荷解密+运行 | ✅ `T1_payload_out='hello CanMV from K230-CAM-01\nsum: 328350'`（chipid 指纹拆授权信封 → Ed25519 验签 → PRF 解密 → deflate 解压 → exec，字符串解密正确） |
| T2 缺 lic | ✅ 拒绝：`ApeLockError('缺少许可证文件')` |
| T3 篡改授权信封（wrap 翻转 1 字符） | ✅ 拒绝：`完整性校验失败（载荷被篡改或授权不符）` |
| T4 他人 uid 签发的 lic | ✅ 拒绝：`许可证与本机不匹配` |
| T5 资产容器（绑定 chipid 指纹） | ✅ `T5_asset_ok len=35 head=b'k230-fake-model-'` |

结论：**纯 Python Ed25519 验签 + SHA-512 + 授权信封 + PRF 载荷解密
在 K230 RISC-V 真机全部通过**——加密级一机一码（绑定
`machine.chipid()`）在设备上成立；T4 证明产物+lic 拷贝到他机无效，
T3 证明篡改信封即触发完整性拒绝。
