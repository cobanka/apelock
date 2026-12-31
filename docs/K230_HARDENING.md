# K230 量产加固手册（v1.11.28）

> 适用范围：CanMV K230（RISC-V 64 / µPy 1.21）+ ApeLock `mcu` 工具链。
> 本文把“能做什么、怎么做、做到什么程度”分开写清楚：软件项已随
> v1.11.28 落地，硬件项必须由量产固件/产线执行。
>
> **不要对客户承诺“不可破解”。** 合理承诺是：提高复制/逆向成本、
> 授权可吊销、泄露可追溯。

---

## 0. 威胁模型

| 攻击者 | 能力 | 主要目标 |
|---|---|---|
| 普通用户 | 拷 SD、换卡、改文件名 | 白嫖、跨机复制 |
| 经销商 | 批量拷卡、收集正版 .lic | 绕过一机一码 |
| 嵌入式逆向人员 | 物理接触、REPL、JTAG、逻辑分析仪 | 提取源码/模型、伪造授权 |
| 有组织破解 | 固件提取、故障注入、供应链 | 量产克隆、绕过吊销 |

**根防线在硬件。** 如果 Secure Boot 未开、REPL/JTAG 未关，攻击者可以
重刷固件或直接在 REPL 里挂钩 `exec`，软件层保护会被降级为“提高门槛”。

---

## 1. 保护分层（从强到弱）

| 层 | 机制 | 能防什么 | 不能防什么 |
|---|---|---|---|
| L0 硬件 | Secure Boot + flash 加密 + 关调试口 | 重刷固件、离线读 flash | 合法设备上的内存 dump |
| L1 固件 | loader/验权参数编进签名固件 + `apelockfw.policy()` | 改 SD 脚本削弱验权 | 固件自身漏洞 |
| L2 授权 | Ed25519 v3 + 一机一码信封 | 伪造/改期/跨机拷 .lic | 私钥泄露 |
| L3 载荷 | PRF 多层加密 + 每机密钥 X_i | 离线解密、跨机解密 | 正版机内存提取 |
| L4 混淆 | docstring/重命名/平坦化/字符串加密 | 直接阅读源码 | 动态调试 |
| L5 资产 | APEASSET1 + 设备指纹 + outer_key | 直接拷模型文件 | 正版机运行时 dump |

---

## 2. 量产模型：一次构建 + 逐机签发

**不需要每台编译。** 需要每台不同的只有 `.lic`（以及可选的逐机
载荷/资产密钥）。

### 2.1 三种签发模式

| 模式 | 适用 | 命令 | 私钥位置 |
|---|---|---|---|
| 离线批量 | 小批量、无网产线 | `mcu issue --batch-csv` | 离线签名机 |
| 厂内 licserver | 多工位、中大批量 | `apelock licserver` + `/api/issue` | 隔离服务器 |
| 终端在线激活 | 渠道/分散设备 | `apelock licclient` / `/api/issue` | 云/厂内服务 |

### 2.2 标准产线流程

```text
烧录同一份签名固件（Secure Boot 开启、REPL/JTAG 关闭）
        ↓
夹具读取 UID（串口/WiFi）→ 写入 MES（serial ↔ uid ↔ fp）
        ↓
离线签名站 / licserver 签发 .lic（Ed25519，毫秒级）
        ↓
写入 SD：<stem>.lic（覆盖占位文件）
        ↓
设备自检：删 lic 拒绝 / 他人 lic 拒绝 / 正确 lic 通过 / selfcheck 正常
        ↓
打标、入库、出货
```

### 2.3 CSV 格式

```csv
uid,serial
c1af7ef0b2db...f62a,SN-0001
c1af7ef0b2db...f62b,SN-0002
```

- `uid` 必须是设备端 `apelock_mcu.device_uid().decode()` 的 hex；
- `serial` 同时作为 `license_id` 和文件名；
- 重复 uid/serial 默认拒绝，`--force` 才允许覆盖。

---

## 3. 软件加固（v1.11.28 已实现）

### 3.1 每机载荷密钥（P1）

默认 `X = SHA256(salt + "|apelock-licwrap|")` 与 uid 无关：从任意一台
正版机拆出信封即可离线解密同 salt 的全部载荷。`--per-device-key`
改为：

```text
X_i = HMAC-SHA256(X, "|per-device|" + uid)
```

构建端与签发端必须同时开启：

```bash
# 逐机构建（每台一个目录）
apelock mcu lock app.py -o dist/SN-0001 \
    --uid <uid> --license keys/public.pem --keys-dir keys \
    --salt apelock_runtime/salt.bin --per-device-key

# 或批量构建（自动逐机目录）
apelock mcu lock-batch app.py --csv factory.csv -o dist \
    --license keys/public.pem --keys-dir keys \
    --salt apelock_runtime/salt.bin --per-device-key
```

> 代价：载荷逐机重打包。不是逐机编译，产线可并行；1000 台可接受。
> 收益：一台设备泄露不影响其他设备。

### 3.2 批量构建 / 批量签发（P1）

```bash
# 一次构建共享载荷 + 逐机 .lic（推荐无特殊安全要求时）
apelock mcu lock-batch app.py --csv factory.csv -o dist \
    --license keys/public.pem --keys-dir keys \
    --salt apelock_runtime/salt.bin

# 纯签发（已有构建产物，产线只补 lic）
apelock mcu issue --batch-csv factory.csv --key keys/private.pem \
    --salt apelock_runtime/salt.bin --lic-dir lics --id-prefix K23-
```

共享模式产物：

```text
dist/app_enc.py          # 所有设备共用
dist/apelock_mcu.py
dist/lics/SN-0001.lic    # 逐机
dist/lics/SN-0002.lic
```

设备上把 `lics/<serial>.lic` 复制为 `<stem>.lic`（默认 `app.lic`）。

### 3.3 设备端吊销列表（P1）

`boot/boot_project` 新增 `revoke_file=`：

```python
apelock_mcu.boot(
    payload=..., layers=..., lic="/sdcard/app.lic",
    product="K230-APP", pubkey=PUB,
    revoke_file="/sdcard/revoke.txt",
)
```

`revoke.txt` 每行一个 `license_id`，`#` 注释，`*` 表示全部吊销。
**显式给出但文件不存在 → 门禁失败（fail-closed）**，避免攻击者删文件
绕过吊销。

吊销列表更新方式：随签名固件升级下发，或由运维通过可信通道写入。
离线设备没有实时 CRL；到期/吊销的强约束仍建议配合短期许可证续期。

### 3.4 可信时间（P1）

```python
apelock_mcu.boot(..., require_trusted_time=True)
```

- 默认判断：`time.time()` 对应日期 ≥ 2020-01-01 视为可信；
- 更严格：设备先 `ntptime.settime()`，或由业务传入
  `time_trusted=True/False`；
- 时间不可信 → `ApeLockError: 系统时间不可信`。

没有 RTC/NTP 的设备无法可靠执行到期策略；这是物理限制，不是代码
缺陷。长期授权建议“短期 license + 联网续期”。

### 3.5 许可证水印（P1）

验权成功后 loader 写入：

```python
apelock_mcu.LICENSE_ID       # 例如 "SN-0001"
apelock_mcu.LICENSE_FP
apelock_mcu.LICENSE_FIELDS   # 完整字段
apelock_mcu.watermark()      # {license_id, machine_fp, product, expiry}
```

建议把 `LICENSE_ID` 写进业务日志、导出文件元数据、模型推理结果、
MQTT client-id 等，便于泄露溯源。

### 3.6 共享资产 + 每机资产密钥（P1）

大模型不适合逐机重打包时：

```bash
# 1) 生成 32B 资产密钥（离线保管）
apelock mcu asset-key -o asset.key

# 2) 共享密文打包一次
apelock mcu assets res/ -o dist/model.ape \
    --asset-key-file asset.key

# 3) 给每台设备输出密钥信封（可脚本批量）
apelock mcu asset-key --wrap-fp <设备fp>   # 或 API wrap_asset_key()
```

设备端：

```python
key = apelock_mcu.asset_key(WRAP_B64)        # 本机指纹拆信封
data = apelock_mcu.asset_read("/sdcard/model.ape", "model.kmodel",
                              outer_key=key)
```

一台设备的信封在另一台上拆出错误密钥 → 资产 HMAC 失败。资产密文只需
存一份，密钥按设备分发。

### 3.7 固件策略覆盖（P0/P1）

`apelockfw` 新增 `policy()`，量产固件编译时固定验权参数：

```c
-DAPELOCK_POLICY_PUBKEY=\"<64位hex公钥>\"
-DAPELOCK_POLICY_PRODUCT=\"K230-APP\"
-DAPELOCK_POLICY_LIC=\"/sdcard/app.lic\"
-DAPELOCK_POLICY_REQUIRE_LIC=1
```

loader 顺序：**固件策略优先** → SD 脚本参数只能加强、不能削弱。
这样即使攻击者改 `app_enc.py` 把 `pubkey=None`，固件仍会强制验权。

> 完整集成步骤见 `mcu/k230_firmware/README_K230.md`。C 模块需在
> CanMV 源树中重编固件；host 端只能对拍加密原语，不能替代真机验证。

### 3.8 loader 进固件（P0）

当前 `mcu lock` 仍把 `apelock_mcu.py` 作为明文复制到 SD（方便开发）。
量产必须：

1. 把 `apelock_mcu.py` 冻结/预编译进签名固件（或把等价逻辑写进 C）；
2. 入口由固件固定调用，`pubkey/product/lic/revoke_file` 来自固件策略；
3. SD 上只保留加密载荷、许可证、资产；
4. 不在 SD 上保留可被替换的 `boot()` 调用脚本。

只做“改 loader 一行”这一步，不解决 REPL/JTAG 开放时的内存 dump，
但能挡住“改脚本绕过验权”这类低成本攻击。

---

## 4. 硬件加固（P0，必须产线执行）

> 以下能力以 Canaan/CanMV 量产 SDK 与硬件手册为准；不同批次/型号
> 的 eFuse 策略可能不同，先在工程样机验证再上产线。

### 4.1 Secure Boot

- 生成/保管签名私钥（建议 HSM，至少离线加密存储）；
- 在量产 SDK 中启用 Secure Boot，把公钥哈希烧进 eFuse/OTP；
- 只允许签名固件启动；关闭“未签名固件回退”；
- 产线首件验证：换未签名固件应拒绝启动。

### 4.2 Flash 加密

- 开启 flash 加密（若芯片支持），密钥由硬件唯一密钥保护；
- 确认调试工具无法直接读回明文 flash；
- 备份/恢复流程必须走加密镜像，不能留明文中间文件。

### 4.3 关闭调试口

- 量产固件关闭 REPL、USB 大容量存储、串口 shell；
- 关闭 JTAG（eFuse 永久关闭前先在样机确认返修流程）；
- 启动直接进业务，不等待按键/网络；
- 保留一条受签名认证的维护通道（不要留匿名 shell）。

### 4.4 启动链

- BootROM → 签名 bootloader → 签名固件 → 业务；
- 每一级校验下一级，失败即停；
- 记录启动版本，供防回滚策略使用。

---

## 5. 密钥与签名运营（P0）

### 5.1 私钥

- `private.pem` 离线/HSM 保管，不放在产线 PC、不进 git、不进镜像；
- 至少两人分管，签发操作留审计日志（`license_id/serial/uid/时间/操作员`）；
- 备份加密，恢复演练；
- 泄露应急预案：换公钥 + 重发固件/许可证（旧证验签即失败）。

### 5.2 salt

- `salt.bin` 是构建端机密，泄露 = 同 salt 载荷可离线解密；
- 不进 git、不进交付目录（`deliver` 已自动剔除）；
- 建议 ≤12 个月轮换，或按客户/批次隔离（见 `docs/SALT_ROTATION.md`）；
- 每机密钥模式下，单台泄露不会扩散到全产品线。

### 5.3 时间与吊销

- 短期许可证 + 续期，比“长期证 + 离线 CRL”更可靠；
- 订阅/按年授权：开机 NTP 校时或定期在线 `validate`；
- 返修换板：新 uid 重签，`license_id` 用 `SN-0001-R1`，旧证吊销。

---

## 6. 资产与模型

| 场景 | 建议 |
|---|---|
| 小模型/高价值 | `mcu assets --uid` 逐机绑定 |
| 大模型/量产 | 共享密文 + `--asset-key-file` + 每机密钥信封 |
| 最高价值 | 把模型后处理/关键算法放进固件 C 模块；KPU 若支持加密模型格式优先用硬件方案 |
| 运行时 | `asset_unpack` 解密到 `/tmp` RAM 盘，用完立即删除；不要落 SD 明文 |

诚实边界：合法设备上，攻击者最终能拿到解密后的模型/源码；目标是把
“拷卡即用”变成“需要调试器、时间和技术”。

---

## 7. P2：高价值产品再投入

1. **外置安全芯片**（ATECC608/SE050 等）：设备私钥不出芯片，服务端
   把内容密钥加密给设备公钥；一台设备被提取不影响其他设备。
2. **防回滚**：固件版本单调计数 + 最低允许版本；拒绝旧漏洞固件。
3. **签名 OTA**：镜像签名 + 传输加密 + 断电恢复；OTA 公钥与 Secure
   Boot 信任根分离。
4. **每客户/每批次 salt**：缩小单次泄露的影响范围。
5. **运行时完整性**：关键 C 模块自校验、函数指针/常量校验、轻量
   反调试（成本高，收益有限，先做 L0-L3）。
6. **故障注入评估**：高价值产品做电压/时钟毛刺测试，确认 Secure
   Boot 与密钥读取路径不会跳过校验。

---

## 8. 产线检查单

- [ ] 固件已签名，Secure Boot 开启，未签名固件无法启动
- [ ] flash 加密开启，调试工具读不到明文
- [ ] REPL / USB 存储 / 匿名 shell 已关闭
- [ ] JTAG 已关闭（或受控维护流程）
- [ ] loader/验权参数在签名固件内，SD 上无可替换入口
- [ ] `apelockfw.policy()` 已编入固件并生效
- [ ] 私钥离线/HSM，签发机隔离，审计日志开启
- [ ] salt.bin 未进 git、未进交付目录，轮换计划已定
- [ ] CSV 查重、UID 校验、签发后验签、MES 记录齐全
- [ ] 每台自检：删 lic 拒绝 / 他人 lic 拒绝 / 正确 lic 通过
- [ ] `apelock_mcu.selfcheck()` 的 pow3/deflate/unhexlify/json/uid/fw_crypto/fw_policy 全部正常
- [ ] 吊销列表更新与续期流程已演练
- [ ] 返修/换板流程已定义（新 uid 重签 + 旧证吊销）
- [ ] 资产密钥/信封按设备分发，未使用全局明文密钥
- [ ] 对外宣传不承诺“不可破解”，只承诺成本/追溯/吊销

---

## 9. 残余风险（必须知情）

1. **合法设备内存 dump**：解密后的源码/模型最终在 RAM，调试器可读；
   根防线是关闭调试口 + Secure Boot。
2. **Python loader 可改**：未冻结进固件前，改 `pubkey=None` 可绕过；
   v1.11.28 的固件策略只能挡住“改 SD 脚本”，挡不住重刷固件。
3. **离线到期**：无 RTC/NTP 时 `expiry` 是软限制；用短期证 + 续期。
4. **私钥泄露**：所有许可证可伪造；必须 HSM/离线 + 审计。
5. **salt 泄露**：同 salt 载荷可离线解密；每机密钥可缩小影响面。
6. **供应链**：产线 PC、MES、签名服务、U 盘都是攻击面；最小权限 +
   审计 + 隔离网络。
7. **C 模块未真机验证**：`apelockfw` 的 host 对拍不等于 K230 实机；
   每次改加密原语都要在目标固件上跑 `selfcheck` 与验权/解密回归。

---

## 10. 相关文档

- `docs/MCU_K230.md`：K230 使用指南与 API
- `docs/MCU_ESP32.md`：ESP32 差异与 Secure Boot v2
- `docs/SALT_ROTATION.md`：salt 泄露/轮换 runbook
- `docs/DELIVERY_STACK.md`：交付栈与版本记录
- `mcu/k230_firmware/README_K230.md`：C 模块集成与策略宏
- `tests/test_v11128.py`：本文软件项的回归测试
