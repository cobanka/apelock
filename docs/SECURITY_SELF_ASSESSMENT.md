# ApeLock / ApeBox 安全自评估（2026-11）

> **这不是第三方审计报告，也不是认证证书。**
> 本文记录仓库维护者在本版本上实际执行的检查、证据位置与仍然存在的缺口。
> 任何对外材料都不得把本文表述为“通过第三方审计/认证”。

## 1. 评估范围与方法

- 版本：ApeLock 1.11.x 主线，ApeBox 1.0.0（同仓库）。
- 方法：
  1. 静态审查关键信任链（打包/解密/许可证/验签/上传/CI）；
  2. 针对审计项补回归测试（Python + Rust）；
  3. 跑全量测试与跨语言差分；
  4. 对无法在本机验证的部分（Docker、真实证书）明确标注为「未实测」。
- 证据命令：

```powershell
$env:PYTHONUTF8='1'; python -m pytest -q tests
cd apebox; cargo test --workspace
python apebox/tools/parity_test.py   # 需先 cargo build --release
```

## 2. 控制项检查表

| # | 控制项 | 状态 | 证据 |
|---|---|---|---|
| C1 | `.ape` v1/v2/v3 解密与完整性校验 | ✅ 已实现 | `apelock/assets.py`、`apebox/crates/apebox-core/src/ape_asset.rs` |
| C2 | v3 清单加密（不泄露文件名/seed/指纹） | ✅ 已实现 | `assets.py:_pack_entries`；`tests/test_v1141_audit_b1_b4.py` |
| C3 | Rust 读取 Python 生成的 v3（含分块/逐块压缩/空文件） | ✅ 差分覆盖 | `apebox/tools/parity_test.py` 第 6 节；Rust `ape_asset::tests` |
| C4 | `.ape` 解析器长度域抗溢出/截断 | ✅ 已加固 | `ape_asset.rs:read/chunk_region_len`；`corrupt_length_fields_are_rejected_without_panic` |
| C5 | Ed25519 验签正确性（RFC 8032） | ✅ 向量通过 | `ed25519.rs:rfc8032_vector_1/2/3` |
| C6 | Ed25519 标量乘常时化 + 常量时间比较 | ✅ 已加固 | `ed25519.rs:point_mul/cswap_point/verify`；测试 `point_mul_add_always_matches_reference` |
| C7 | 许可证签名/验签/绑定/有效期 | ✅ 已实现 | `apelock/license.py`、`ops.py:cmd_check` |
| C8 | 交付清单 detached 签名 | ✅ 已实现 | `apelock/deliver.py` |
| C9 | CI 计数独立密钥 | ✅ 已实现 | `license.py`、`ops.py:cmd_ci_keygen` |
| C10 | 上传分块/CSRF/限流 | ✅ 已实现 | `packaging/server.py`、`packaging/uploads.py` |
| C11 | 构建日志 append-only | ✅ 已实现 | `packaging/server.py` |
| C12 | Authenticode 自动化签名（secrets/时间戳/签后验证） | ✅ 已实现（证书自备） | `apebox/.../authenticode.rs`、`apelock/cli_pkg/_sign_exe.py`、`scripts/sign_windows_exe.ps1` |
| C13 | 安全披露政策 | ✅ 已建立 | `SECURITY.md` |
| C14 | 威胁模型 | ✅ 已建立 | `docs/SECURITY_THREAT_MODEL.md` |
| C15 | 第三方独立审计 | ❌ **未进行** | 无报告；不得声称。委托材料见 `docs/AUDIT_READINESS.md`，证据包 `scripts/audit_bundle.py` |
| C16 | 真实 Windows 证书签名 E2E | ⚠️ 未实测（无证书） | CI 步骤已就绪，需 secrets |
| C17 | 真实 Docker EXE E2E | ⚠️ 本机未实测 | 由 CI `builder-smoke` 覆盖 |
| C18 | 打包中心 Web/管理面（品牌/审计/备份/支付配置） | ✅ 已加固 | `packaging/server.py:_landing_html/_clean_branding/_read_audit_tail/_rotate_audit/_is_admin`、`tests/test_v1141_p2_hardening.py` |
| C19 | 部署凭据不落命令行/镜像 | ✅ 已加固 | `deploy/center.env.example`、`docker-compose.yml`、`Dockerfile.center` |
| C20 | 反代后真实客户端 IP / 限流不被 XFF 伪造 | ✅ 已加固 | `packaging/server.py:_client_ip/_ip_trusted/_set_trusted_proxies`、`--trusted-proxy` |
| C21 | 慢客户端不阻塞其它租户 | ✅ 已缓解 | `packaging/server.py:_send_file/_release_tenant_early`、`_PackagingHandler.timeout=60` |
| C22 | 审计日志防篡改 | ✅ 已加固 | `packaging/server.py:_audit/_audit_verify_rows/_verify_audit_chain`、`GET /api/audit/verify`、`tests/test_v1144_hardening.py` |
| C23 | Web 会话 cookie 不被明文信道泄漏 | ✅ 已加固 | `packaging/webui.py:_cookie_attrs`、`packaging/server.py:_is_https`（可信反代 `X-Forwarded-Proto`） |
| C24 | 通知配置输入校验与密钥脱敏 | ✅ 已加固 | `packaging/notifier.py:validate_config_patch/get_config/send`、`packaging/server.py:_api_notify_config` |
| C25 | 客户 API key 只读自己的交付/构建 | ✅ 已加固 | `packaging/server.py:_filter_deliveries/_build_customer_visible/_api_key_scoped_customer`、`tests/test_v1145_hardening.py` |
| C26 | 自助注册套餐/激活令牌 | ✅ 已加固 | `packaging/server.py:_api_register/_api_activate/_RATE_LIMITS`、`tests/test_v1145_hardening.py` |
| C27 | 支付回调幂等与非成功事件过滤 | ✅ 已加固 | `packaging/server.py:_api_order_pay/_api_webhook_payment`、`packaging/payment.py:verify_stripe/verify_wechat`、`tests/test_v1145_hardening.py` |

## 3. 本轮（B1–B4）修复摘要

### B1：v3 `.ape` Rust 支持与对等

- 问题：v1 条目长度在 Rust 里用「容器尾 - 起点」推断，且二次扫描会把
  分块长度误当长度前缀；清单/分块长度域存在整数溢出与越界读取风险。
- 修复：
  - 单次扫描同时得到条目起点与 8 字节长度前缀（与 Python `_locate` 一致）；
  - 删除 `v1_ct_len` 二次扫描；
  - 所有长度运算改用 `checked_add`，分块长度做范围校验；
  - 空文件按 Python 语义（`chunks=[0]`）对齐测试。
- 证据：`ape_asset.rs` 新增 3 个测试 + 既有 v3 测试。

### B2：Ed25519 常时化

- 问题：原 `point_mul` 按标量位分支，最终比较为普通 `==`。
- 修复：double-and-add-always + 掩码条件交换；最终点比较与域相等比较
  改用 `constant_time_eq`。
- 诚实边界：验签输入（公钥/消息/签名）均为公开数据，本无秘密标量；
  此改动是防御性硬化，不改变“未做第三方密码学审计”的事实。
- 证据：`point_mul_add_always_matches_reference`、`cswap_uses_full_mask_only`、
  RFC 向量全部通过。

### B3：独立安全审计

- 结论：**无法在仓库内产生第三方审计报告**。本仓库新增：
  - `SECURITY.md`（披露政策 + 明确“无第三方审计/认证”）；
  - `docs/SECURITY_THREAT_MODEL.md`（资产/边界/攻击者/威胁表）；
  - 本文（自评估 + 控制项 + 剩余风险）。
- 明确禁止：把自评估写成“已通过审计/认证”，或伪造审计机构签名。

### B3+（v1.11.79）：审计准备度

- `scripts/audit_bundle.py`：一条命令产出 SBOM（Python 声明依赖 +
  `Cargo.lock` 全量 + vendor 哈希）、受审源码逐文件 sha256、安全文档快照、
  可选测试证据，并生成 `manifest.sha256` 供 `--verify` 独立复核；
  CI `audit-bundle.yml` 在 tag 时归档。
- `docs/AUDIT_READINESS.md`：范围冻结、委托流程、机构选型、验收标准、
  数据保密与「审计不能证明什么」。
- `docs/CLAIMS.md`：可用/禁止表述登记表（含“已通过审计/认证”“军工级”
  “内核级防护”“密钥永不出芯片”等禁止说法）。
- **状态仍是 C15 = ❌**：以上只降低审计成本，不产生审计结论。

### B4：Authenticode 自动化

- 问题：原 `apebox sign` 只接受手工 `--pfx`，无时间戳、无 CI secrets、
  无签后验证；仓库无签名流水线。
- 修复：
  - `apebox sign` 支持 `--pfx` / `--pfx-env` / `--pfx-b64-env` /
    `APEBOX_PFX_PATH` / `APEBOX_PFX_B64`、`--pwd-env`、`--timestamp`、
    `--no-timestamp`、`--desc`、`--dry-run`、`--require-verify`；
  - 默认 RFC 3161 时间戳 + SHA-256；签名后自动 `WinVerifyTrust` 验证；
  - 新增 `apelock sign-exe`（signtool / osslsigncode，密码脱敏，临时 PFX
    0600 并在结束后删除）；
  - 新增 `scripts/sign_windows_exe.ps1`，在 `apebox-build.yml` 与
    `release.yml` 的 Windows 腿条件执行（无 secrets 时跳过）。
- 证据：Rust `signtool_args_*`、`base64_decodes_standard_and_urlsafe`、
  `temp_pfx_roundtrip`；Python `tests/test_v1141_audit_b1_b4.py`。

## 4. 未覆盖 / 剩余风险

1. **无第三方审计/认证**（最重要，必须如实告知客户）。已备好委托包
   （`docs/AUDIT_READINESS.md`、`scripts/audit_bundle.py`），但**审计结论
   只能由外部机构出具**；对外口径见 `docs/CLAIMS.md`。
2. **无真实代码签名证书 E2E**：CI 逻辑与参数已测，但真实 signtool +
   受信 CA 证书需要发布方 secrets。
3. **无真实 Docker E2E 的本机证据**：本机 Docker daemon 不可用，依赖 CI
   `builder-smoke`。
4. **用户态保护的上限**：内存转储、调试器、内核 rootkit 不在防御范围。
5. **自研密码学**：虽有 RFC 向量与跨语言差分，仍建议外部评审；
   尤其是 Rust `inflate` 与 Ed25519 域运算。
6. **模糊测试**：解析器需要长期 fuzz，当前仅有限语料。
7. **v1.11.54 反破解加固的残余风险**：针对 2026-12-04 实测攻击链（O(n) 单窗口扫盐），
   已将编译期盐改为 4 份 XOR share + volatile + strip（详见 `ANTIHACK_HARDENING_v1154.md`），
   静态单窗口/相邻窗口扫描已失效。但**所有密钥材料仍可能与产物同机**；若攻击者通过动态
   调试拿到运行时内存中的 real_key，或外密钥以文件形式与产物同机，仍可离线还原。根治需
   远程 KMS/硬件绑定（P0-1）、tag 远程化（P0-2）或核心逻辑下沉服务端（P3）——均需外部
   基础设施，不在纯代码加固范围。

## 5. 结论

本版本在**已知威胁模型内**完成了审计项 B1–B4 的工程修复与回归测试，
并建立了可持续的安全披露/威胁模型/自评估文档。但：

- **没有第三方安全审计，也没有任何安全认证**；
- 对拥有客户端完全控制权的攻击者，只能提高成本，不能保证不可破；
- 生产发布应自行完成代码签名证书配置与真实环境 E2E。

如需第三方审计，应委托独立机构对 `apelock/`、`apelock_runtime/`、
`apebox/` 与 CI 供应链做完整评审；本仓库愿意配合提供代码与威胁模型。
