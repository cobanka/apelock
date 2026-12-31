# ApeLock 反破解加固说明 v1.11.54

> 针对 2026-12-04 生产系统授权安全评估（38/38 模块被离线还原）的代码级加固。
> 加固对象：`apelock/rt.py`（构建端）、`apelock/runtime_src/apelockrt.c`（C 运行时）。

---

## 一、复盘攻击链（被加固的路径）

攻击者从零到完整源码还原只用了几分钟，核心步骤：

1. 侦察定位三类材料：38 个加壳存根、未 strip 的 `apelockrt.so`、同机 `be_outer.key`。
2. AST 解析存根，拿到明文 `mask`/`layers(masked_key,nonce,tag)`/`payload`。
3. **关键一步**：从 `.so` 暴力扫盐。派生式已知：
   `real_key = SHA256(salt ‖ mask ‖ masked_key ‖ nonce ‖ outer ‖ |gates| ‖ gate_cfg)`，
   除 salt 外全部已知；而 v1.11.33 的盐以 `BLOB = salt XOR mask` 两个 32B 数组编进 `.so`，
   `gcc -O2` 把 XOR 折叠成连续 salt 字节。遍历 `.so` 每个 32B 窗口 `candidate`，
   检查 `HMAC(SHA256(candidate‖…), ct) == tag`（tag 明文存根 = 离线 oracle），offset 79024 命中。
4. 解出 real_key → `prf_xor` 逆运算 → `lzma` → `marshal.loads` → pycdc 反编译 → 34 个可读源文件。

**根因**：所有密钥材料同机，且盐是二进制里一段连续 32B，可被 O(n) 精确命中。

## 二、本次加固（P1 代码级，保持向后兼容）

### 加固 1：盐多分享 XOR 派生（废掉单窗口扫盐）

- `rt.py` 新增 `make_salt_shares()`：真盐拆成 4 份 XOR share，前 3 份随机、第 4 份补齐。
- `_salt_header()` 新增 `shares` 参数：每份 share 用**独立算法生成的 mask** 混淆后写成
  `APELOCK_SS0..3_BLOB/MASK` 数组，并置 `APELOCK_SALT_KDF 1` / `APELOCK_SALT_NSHARE 4` 标志。
- `apelockrt.c` 盐装载段：检测到 `APELOCK_SALT_KDF` 时逐份还原再 XOR 合并；
  否则走旧的单份 `APELOCK_SALT_BLOB/MASK` 路径（兼容存量 `.h` 与 fuzz 头文件）。
- 效果：
  - 二进制里**没有任何单一 32B 窗口等于真盐**（实测每份 share 也不以连续字节出现）；
  - 单份 share、任意两份 share XOR 都不等于真盐（测试锁定）；
  - 攻击脚本的 Mode A（单窗口）与 Mode B（相邻窗口 XOR）都无法得到真实 salt 候选，
    O(n) 扫盐步骤失效。

### 加固 2：volatile 防编译器折叠

- 盐数组声明为 `static volatile const unsigned char`，阻止 `gcc -O2` 把 XOR 常量折叠回
  连续 salt 字节（这正是旧版被秒扫的直接原因）。

### 加固 3：编译 strip + visibility

- Linux：`-fvisibility=hidden -Wl,--strip-all`（去掉符号表，复盘证据：旧 `.so` "not stripped"
  暴露内部符号，缩短分析时间）。
- Windows/MSVC：`/Gy` + 链接器 `/OPT:REF /OPT:ICF`（`extra_link_args`，避免 distutils 拆分冒号参数）。
- 验证：新 pyd 中 `derive_layer_keys`/`apelock_salt`/`APELOCK_SALT_BLOB` 符号均不可见。

## 三、兼容性

- **存量产物兼容**：`--salt salt.bin` 仍写真盐（pack 端 `derive_layer_keys` 派生用），
  本次编译使用原 salt.bin（md5 一致），存量 `pack --rt c` 产物可被新运行时正常加载。
- **旧格式兼容**：`_salt_header(salt, mask)` 不传 shares 时输出旧格式，
  `test_v1133` 与 `scripts/fuzz/apelock_salt.h` 契约不变。
- **验证**：端到端 `pack --rt c` → 运行，输出 `APLOCK_E2E_OK_20261204 11`，对偶正确。

## 四、验证结果

| 项目 | 结果 |
|---|---|
| MSVC 本机 build-runtime | ✅ 编译 + 冒烟通过 |
| 端到端 pack --rt c → run | ✅ 解密运行正常 |
| 真盐连续字节出现在 pyd | ❌ 不存在（新旧均无直接明文；新格式 share 也不连续） |
| 单份/双份 share XOR == 真盐 | ❌ 均不等（测试锁定） |
| 二进制内部符号可见 | ❌ 不可见（stripped） |
| test_v1154 新增加固测试 | ✅ 6 passed（1 skipped：无盐时跳过） |
| test_v1133 契约测试 | ✅ 通过 |
| test_v073/test_v060 运行时测试 | ✅ 24 passed, 2 skipped |

## 五、未覆盖 / 需外部基础设施（诚实边界）

以下为复盘文档中的 P0 项，**纯代码加固无法根治**，需运维/架构改造：

1. **密钥与产物同机**（P0-1）：outer_key 仍在同机文件/环境变量。需远程 KMS 或 TPM/硬件绑定，
   让"拿到主机 root"不足以解密。ApeLock 已支持 `--outer-key-url`（在线下发），
   建议在高安全档禁用 `--outer-key` 文件分支、强制 URL + 短期票据。
2. **tag 离线 oracle**（P0-2）：本次未改 tag 语义（稳妥档保持兼容）。盐多分享已让扫盐不可用，
   但若攻击者通过动态调试拿到运行时内存中的 real_key，仍可离线验证。根治需 tag 远程化或
   硬件绑定密钥加密。
3. **核心逻辑下沉服务端**（P3）：把签名/授权判断移到服务端 API，客户端无可窃取秘密——
   这是唯一真正的不可逆。
4. **运行时自完整性校验下沉 C**（P1-3）：当前存根自哈希仍是纯 Python（`_oke`），可 patch；
   但 dyn/冻结场景读不到源文件，下沉需额外协议，列为后续项。

## 六、运维侧建议（配合代码加固）

- SSH 禁用 root 密码登录（`PermitRootLogin no` / `PasswordAuthentication no`），密钥登录 + 限制来源 IP。
- 清理备份/回滚包（`bak_precode_*`、`rollback_*.tar.gz`），它们泄露模块名与目录结构，权限设 0600。
- 开启 anti_vm / --outer-key-url，配合服务端记录取密钥的 IP/指纹/时间做异常告警。

## 七、回滚点

加固前源码备份：`.workbuddy/backups/steps/20261204-hardening-114903/`
（含 `rt.py`、`packer.py`、`apelockrt.c` 及运行时 pyd/salt.bin 备份）。
