# ApeLock MCU · ESP32 兼容指南（v1.11.16）

**结论：兼容。** MCU 层按"目标无关"设计，ESP32 全系列（ESP32/S2/S3/
C3/C6/H2）无需改代码；本文列差异点与 ESP32 特有事项。

## 与 K230 的差异矩阵

| 事项 | K230 (CanMV) | ESP32 (MicroPython) | ApeLock 侧 |
|---|---|---|---|
| unique_id | 32B（含 SoC 信息） | **16B**（eFuse MAC） | ✅ v1.11.20 修复：raw bytes 统一 hex 规范化后哈希（此前 raw 分支与构建端 fp 不一致，许可证/资产绑定必失败）；TestFingerprintBranches 以 mock machine 全链路验证 |
| RAM | 128MB+ | 520KB（S3 可 +PSRAM） | ✅ v1.11.16 起 PRF 解密为**按块 XOR**（O(1) 密钥流内存），512KB 资产往返测试通过 |
| 架构 | RISC-V 64 (C908) | Xtensa LX6/LX7（S 系列）或 RISC-V 32（C 系列） | 加密 C 层自带 32 位 u128 回退（无 `__SIZEOF_INT128__` 时用 32 位半字路径） |
| natmod .mpy | 可用（ABI 匹配麻烦） | **官方一等公民**（有现成示例） | ✅ apelockfw 走 natmod 反而比 K230 简单 |
| Secure Boot / flash 加密 | 支持 | **Secure Boot v2 + AES-XTS flash 加密**（成熟） | 根防线即此，量产必开 |
| 跑分 | C908 @1.6GHz 快 | 240MHz 慢 5-10× | 见下面性能边界 |

## 快速上手（与 K230 完全一致）

```bash
apelock mcu lock app.py -o dist_esp32 \
    --uid <machine.unique_id().hex()> \
    --license keys/public.pem --keys-dir keys --product MYAPP
apelock mcu assets res/ -o dist_esp32/assets.ape --uid <同上>
# 部署后补发: apelock mcu issue --uid ... --key keys/private.pem --salt salt.bin
```

设备端代码不变：

```python
import app_enc                        # 解密+验权+执行
import apelock_mcu
data = apelock_mcu.asset_read("assets.ape", "model.bin")
```

## ESP32 特有注意事项

1. **纯 Python Ed25519 验签是秒级**（240MHz 大数运算）——boot 一次性
   可接受。**v1.11.20 起 loader 自动检测 `apelockfw` C 模块**（natmod
   编入固件即可，无需改代码）：sha256/hmac/PRF/Ed25519/信封拆封自动
   走原生路径（毫秒级），缺失时纯 Python 兜底。另：v1.11.20 修复
   µPy 2000 纪元（`time.time()` 与 Unix 差 946684800s → 有效期检查
   曾失效，现已自适应）；部署前先跑 `apelock_mcu.selfcheck()`
2. **固件 C 模块**（`mcu/k230_firmware/`，同一套代码）：
   - 路径 A natmod：`mpy-cross -march=xtensa`（ESP32）/ `xtensawin`
     （S3）/ `riscv32`（C3/C6）——ESP32 是 natmod 文档最全的平台
   - 路径 B ESP-IDF 组件：apelockfw_crypto.c 纯 C，可直接进 ESP-IDF
     工程（custom component）编入自定义固件
3. **内存预算**（520KB 典型）：载荷解密峰值 ≈ 2×产物大小（bytes +
   bytearray）；大资产解密峰值 ≈ 2×文件大小（按块 XOR 后）。
   >100KB 的模型资产建议 S3 + PSRAM，或分片资产逐片解密
4. **S 系列部分模组无原生 RSA/Crypto 加速对 Ed25519 无帮助**；ESP32
   硬件 AES/SHA 外设只对 IDF 的 mbedtls 生效，MicroPython 层用不到——
   C 模块自带的软件实现已足够（验签毫秒级）
5. **量产根防线**：eFuse 烧 Secure Boot v2 + flash encryption 后，
   固件 dump 路径被硬件封死；ApeLock 的授权信封在此基础上做设备级
   授权管控（离线一机一码 + 到期 + 吊销）

## host 验证覆盖

`tests/test_v11116.py::TestEsp32Compat`：
- 16B uid → fp/签发/loader 验收全链路
- 512KB 资产（超 ESP32 RAM 量级）按块 XOR 往返一致
- `prf_xor` 与密钥流语义逐字节等价（对拍 `_xor+prf_keystream`）

## 诚实边界

- 未在真实 ESP32 硬件验证（本环境无设备/工具链）；MicroPython API
  差异点已逐项核对（unique_id/uhashlib/ubinascii/uzlib/json/exec）
- ESP32 **经典款无浮点 FPU 的 double 精度问题不影响本方案**（纯整数
  运算）；C3/C6 的 RISC-V 32 位路径由加密层 u128 回退覆盖，但同样
  未真机编译
- 8266（旧款）RAM 64KB 不可行；最低建议 ESP32 classic
