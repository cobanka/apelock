# 密钥管理规范（现状 + 目标设计）

> 状态：**第 1–4 节为当前代码事实**（依据 `apelock/license.py`、`apelock/cli_pkg/_common.py`、
> `apelock/kms.py`、`apelock/keyticket.py`、`apelock/dongle.py`、`apelock/hwroot*.py`、
> `apebox/crates/apebox-core/src/license.rs`、`docs/HIGH_SECURITY_TICKET.md`）；
> **第 5–7 节为重构方案目标设计**（`docs/REFACTOR_PLAN_APELOCK_APEBOX.md` §4、D3、D4）：
> `kid` 派生与扁平信任环随 S4.1 落地（ABX v3），KRL 与许可证 v4 随 S6 落地
> （规范见 `docs/ABX_SPEC.md` §7.9/§7.10；S6.3 起默认签发 v4，`--lic-version 3`
> 可回退），运行配置密钥引用守卫随 S5.2 落地。

## 1. 密钥分类与存放（现状）

| 密钥类型 | 用途 | 当前存放/传递方式 | 现状 |
|---|---|---|---|
| 许可证/容器签名密钥对 | 签发 `.lic`、签 ABX 容器（APEXSIG1）、构建清单 | `apelock genkeys -d DIR` 生成 `private.pem`（PKCS8 PEM，无口令，POSIX 0600 / Windows 去继承 ACL）与 `public.pem`（SPKI）；公钥 32B 裸字节嵌入产物/随 `--pubkey` 传入 | 已有；同一把 Ed25519 同时用于许可证与容器/清单签名，**无 `kid`** |
| 内容加密外部密钥（outer key） | 资源/容器内容加密（参与 `ctx` 派生） | 32 字节原始密钥：`--outer-key FILE`、`--outer-key-env VAR`（默认 `APELOCK_OUTER_KEY`）、`--outer-key-url https://…`；`--high-security` 禁止本地文件分支 | 已有；**不写入产物/exe**；与签名密钥分离 |
| 资源种子（code seed / asset seed） | 关联代码与资源、参与 `ctx` 派生 | 构建时随机量，`--code-seed HEX\|@FILE`、`--asset-seed-file`；可随自解压 exe 携带 | 已有；公开随机量，非长期机密 |
| 运行期盐（salt.bin） | C 运行时载荷加密、lic-wrap 信封 | 32B 文件，构建端持有，**不随交付分发**（交付前需剔除）；`apelock/kms.py` 支持 file/env/http/vault 后端 | 已有；`--salt` 路径或 KMS 获取 |
| 票据签名密钥对 | 高安全档短期票据（`--level L5` / `--outer-key-url`） | 服务端 Ed25519 私钥（`deploy/keyticket_server.py`，权限 0600，生产走 HTTPS）；公钥 hex 通过 `--ticket-pub` 随产物分发 | 已有；服务端私钥独立于许可证密钥 |
| CI 计数密钥 | `features ci=N` 本地计数 HMAC | `apelock ops ci-keygen` 生成 `~/.apelock/ci_key.bin`（独立下发给 CI 机器） | 已有；不与签发密钥混用 |
| 硬件根密钥 | TPM2 / DPAPI / Keychain 密封与派生；U 盘/加密狗/PKCS#11 | `apelock/hwroot.py`、`apelock/dongle.py`；`hwroot derive` 派生「产品 → 租户 → 会话」三级子密钥 | 已有；`file` provider 只是介质绑定 |
| 授权中心/审计密钥 | 租户令牌、审计链、离线激活 nonce | `apelock/license_store.py`、`license_center.py`、`center_audit.py` 等本地文件/配置 | 已有；单进程部署 |

**硬规则（现状与目标一致）**：Ed25519 签名密钥只用于签名；PRF/HMAC 内容密钥
只用于加密与完整性；两类密钥的配置项、API 与文件格式不得互相接受；运行配置中
出现私钥字段一律拒绝。

## 2. 许可证签名格式（现状）

- **v3（兼容/回退版本；`--lic-version 3` / `version=3`；旧验证端可验）**：文本行格式，头 `# ApeLock License v3`，
  固定字段顺序 `format=3, product, license_id, not_before, expiry, machine_fp,
  features, notes, issued`，可选 `wrap_sig=1` + `wrap=<b64>`（授权信封参与签名），
  末行 `signature=<base64(Ed25519)>`。
- 规范签名消息：`"APELOCK-LIC3\n"` + 每个字段 `key=value\n`（固定顺序）；带
  `wrap_sig=1` 时在 9 个固定字段之后追加 `wrap_sig=1\n` 与 `wrap=<值>\n`。
  字段值不可含换行。
- **v2（兼容读取/显式签发）**：`"APELOCK-LIC2\n"` + `product/expiry/machine_fp/
  notes/issued` 五行；无 `license_id`/`features`/`wrap`。
- 空字段语义：`expiry` 空 = 永久；`machine_fp` 空 = 不绑机；`license_id` 空 =
  不可吊销。签发时对三者分别打印警告。
- 验证实现分布（**7 处**，改格式/算法必须同步）：
  `apelock/license.py`、`apelock/licgate.py`（Java/C# 门禁模板）、
  `apelock/packer.py` 与 `apelock/native.py` 的内嵌门禁源码、
  `apelock/runtime_src/apelockrt.c`、`apebox/crates/apebox-core/src/license.rs`、
  `mcu/apelock_mcu.py`；跨实现一致性由 `apebox/tools/parity_test.py` 与
  RFC 向量测试锁定。
- **无 `kid`、无密钥轮换字段、无证书链**：验证端只有一把期望公钥（嵌入产物或
  `--pubkey`/`--license-pubkey` 类参数）。

## 3. 吊销（现状）

- `--revoke-file PATH`：纯文本，每行一个条目；忽略空行与 `#` 注释；解析取
  **首个空白分隔 token** 作为 `license_id`（`apelock/cli_pkg/_common.py`
  `_read_revoke`）。文件不存在直接报错（fail-closed）。
- 授权中心：`ops revoke --id <ID> --out revoked.txt` 生成清单；
  `ops check --licserver URL --token TOK` 可拉取 `/api/list` 与本地清单取并集；
  `--offline` 仅在服务端不可达时降级为本地校验（默认失败）。
- ApeBox `verify`/`run` 同样接受 `--revoke-file`：显式给出但不可读即硬失败；
  吊销判断按许可证 `license_id` 精确匹配。
- 现状的吊销只针对**许可证 ID**，不针对签名密钥本身。

## 4. 密钥使用约束（现状）

- 私钥不进 ApeBox（Rust 侧 verify-only）；容器/清单签名只在 Python 中心端完成
  （`apelock/packaging/center_release.py::_apebox_append_sig`）。
- `apelock genkeys` 默认拒绝覆盖已存在密钥（v1.11.87 起），需显式 `--force`；
  覆盖会使既有许可证/产物公钥失效。
- `--outer-key-url` 仅允许 `https://`（明文 HTTP 会泄露密钥，直接拒绝）；
  `--outer-key` 与 `--outer-key-url` 互斥。
- 自解压 exe 的验签公钥：构建期 `APEBOX_VERIFY_PUBKEY_HEX` 为信任锚，运行期
  `APEBOX_VERIFY_PUBKEY` 只能补充或保持一致，不能替换锚点。
- 票据服务端私钥泄露 = 可伪造任意票据；私钥必须离线/硬件保护，服务端日志与
  审计链记录签发记录；`--insecure-http` 仅本地调试。

## 5. 目标设计：`kid`、信任环与轮换

### 5.1 `kid` 派生与使用

- `kid = SHA256(公钥原始 32 字节)` 的**前 16 字节**（等价 32 位小写 hex 的
  原始值；S4.1 定稿统一此定义，修正旧措辞 `hex(...)[:16]` 的 8/16 字节歧义）。
- 写入：许可证 v4 的 `kid=` 行；ABX v3 Header 的 `signer_kid` 与 `APEXSIG2`
  的 `kid`；交付清单签名块。
- 读取/验证：按 `kid` 在信任环中选公钥；旧格式（v3 许可证、APEXSIG1）无
  `kid`，继续按「单一默认公钥」旧逻辑验证并打印兼容提示。
- 已实现：ABX v3（`apelock/abx_v3.py`、Rust `container_v3.rs`，S4.1）；许可证
  v4 与信任环辅助（`apelock/license.py`、`apelock/krl.py`，S6）；Python/Rust
  的 KRL 完整校验已落地（`apelock/krl.py` + CLI `license verify --krl`，Rust
  `krl.rs` + CLI `--krl/--krl-pubkey/--require-krl`）。其余验证器（Java/C# 门禁
  模板、内嵌门禁、C 运行时、MCU loader）仅做 kid 与公钥一致性校验（无信任环多钥选择）。

### 5.2 信任环（公钥环）

按决策 D3，ApeBox 运行配置采用 TOML 子集 + 公钥文件/目录，**不引入
`[[keys]]` 数组表**。建议布局：

```
trust/
  <kid>.pub             # 32B 原始公钥或 PEM（SPKI），文件名即 kid（可校验）
  retired.txt           # 可选：每行 "<kid> <not_after YYYY-MM-DD>"
  krl.txt / krl.sig     # 可选：签名密钥吊销清单及其根签名
```

- 扫描 `trust/` 下所有 `*.pub`/`*.pem`，从文件内容重新计算 `kid` 并与文件名
  比对（不一致即拒绝加载该文件，避免文件名伪造）。
- 状态判定：`revoked`（在有效 KRL 中）> `retired`（在 `retired.txt` 中，仅接受
  `not_after` 之前签发的产物）> `active`。
- 验证规则：产物/许可证带 `kid` 时必须命中信任环；未命中即拒绝（`run` /
  默认 `verify`），`info` 显示「未知 kid」；无 `kid` 的旧格式走兼容路径。
- 公钥环只含公钥；任何私钥字段/私钥文件出现在信任目录或运行配置中一律拒绝。

### 5.3 签名密钥吊销清单（KRL）

- 由**根密钥**（离线，独立于产品/发布密钥）签名；行文本单文件 `krl.txt`
  含 `signature=` 行（格式与规范签名消息见 `docs/ABX_SPEC.md` §7.10，S6 定稿）：
  `epoch=<n>`、`issued_at=<YYYY-MM-DD>`、
  `key=<kid32hex> effective_at=<YYYY-MM-DD> reason=<token>`、`signature=<b64>`。
- 验证端校验 KRL 根签名、`epoch` 单调不回退（本地缓存上次 epoch，回退即拒绝
  或告警按策略）、`effective_at` 生效。实现：`apelock/krl.py`、Rust `krl.rs`，测试向量
  `tests/fixtures/lic4_vectors.json`；CLI 入口 `license verify --krl FILE
  --krl-pubkey FILE [--require-krl]`（ApeLock 与 ApeBox 同名参数），epoch 状态
  文件 `APELOCK_KRL_STATE` 或 `~/.apelock/krl_epoch.state`。
- 分发：文件导入、授权中心在线下发、短期票据服务侧校验；高安全策略可要求
  「必须提供未过期 KRL」（`policy.require_krl=true`）。
- 吊销密钥不等同于吊销单张许可证：密钥吊销后，该 `kid` 签发的全部产物/许可证
  在严格模式下拒绝；已交付客户需用新密钥重签或按策略过渡。

### 5.4 轮换流程（Runbook）

1. 生成新密钥对并计算 `kid`；私钥入安全存储（HSM/KMS/CI secret），公钥放入
   发布端与客户信任环（**新旧并存**）。
2. 新构建/新许可证用新 `kid` 签发；旧产物继续由旧公钥验证（状态 `active`
   或 `retired`）。
3. 旧密钥转 `retired` 并设置 `not_after`（覆盖最长许可证有效期/产物生命周期）；
   此后旧 `kid` 仅接受 `not_after` 之前签发的产物。
4. 超过过渡期后从信任环移除旧公钥，必要时把旧 `kid` 写入 KRL。
5. 全过程**不需要更换内容加密密钥**（outer key/salt 与签名密钥正交）；若怀疑
   outer key 泄露，按内容密钥轮换流程重新加密并分发（旧包无法原地轮换）。

### 5.5 恢复与泄露处置

- 根密钥离线备份（多份、异地、口令保护）；产品/发布密钥丢失时用根密钥重签
  证书或重新签发公钥环并重签产物。
- 内容密钥泄露：轮换 outer key / salt 并重新构建产物；不提供「找回私钥」后门。
- 私钥疑似泄露：立即签发 KRL 吊销对应 `kid`，发布新公钥环，通知客户更新信任
  配置；在线场景可配合短期票据缩短窗口。

## 6. 许可证 v4（S6 已实现，规范见 `docs/ABX_SPEC.md` §7.9）

- 新魔数 `APELOCK-LIC4\n`，独立域分隔签名消息；固定字段顺序冻结为 v3 的
  9 个字段（`format/product/license_id/not_before/expiry/machine_fp/
  features/notes/issued`）后追加 `kid`、`min_abx_version`、`container_binding`。
- 新增字段：`kid`（签名公钥派生，32 位小写 hex）、`min_abx_version`（要求的最低
  ABX 版本十进制，默认 `196608`）、可选 `container_binding`（`<container_id_hex>:
  <build_id_hex>`，防旧包配新证重放）。
- 现有 v3/v2 验证路径全部保留；7 处验证实现（见 §2）已同步支持 v4，并以
  `tests/fixtures/lic4_vectors.json`、`apebox/tools/parity_test.py` 锁定跨实现一致。
- 切换策略（决策 D4）：S6.3 起已默认签发 v4（`_LIC_VERSION = 4`、CLI 默认
  `--lic-version 4`；`--lic-version 3` / `sign_license(..., version=3)` 可回退；
  旧 v3/v2 证继续可验）。轮换演练脚本：`scripts/key_rotation_drill.py`
  （信任环重叠 → 新 kid 签发 → 旧钥 retired → KRL 吊销 → 移除旧公钥）。

## 7. 配置中的密钥引用规则（目标）

- `apelock.toml` schema v2 的 `[secrets]` 只允许**引用**，禁止内联私钥/明文机密：
  - `env:VAR`：环境变量；
  - `file:PATH`：密钥文件路径（权限检查；仅构建端）；
  - `kms:...`：KMS 后端引用。
- 运行端配置（`customer.toml`）不允许出现任何私钥字段；信任环仅公钥。
- 构建报告中记录本次使用的密钥标识（`kid` / 环境变量名 / KMS 键名），
  **不记录密钥值**；专家参数与密钥引用可审计复现。
