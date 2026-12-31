# ApeLock / ApeBox 威胁模型（自评估）

> 本文是**内部自评估**，不是第三方审计报告。它描述我们**假设的**攻击者能力、
> 信任边界、已实现的缓解与**仍然存在的风险**。证据位置以 `file:symbol`
> 给出（行号会随提交漂移，符号不会）。

## 1. 范围

| 组件 | 职责 |
|---|---|
| `apelock/` | Python/Java/C# 源码混淆、运行时门禁、许可证签发、运营台 Web/CLI |
| `apelock_runtime/` | C 运行时（`.pyd`/`.so`），资源解锁加速与门禁 |
| `apebox/` | Rust 用户态容器（ABX）、许可证验签、`.ape` 解锁、Authenticode |
| `.github/workflows/` | 构建、测试、发布（含可选的 Authenticode 签名） |

## 2. 资产

| ID | 资产 | 保密性 | 完整性 | 可用性 |
|---|---|---|---|---|
| A1 | 交付源码/模型（明文） | 高 | 高 | 中 |
| A2 | Ed25519 许可证私钥 | 极高 | 极高 | — |
| A3 | 代码签名证书（PFX） | 极高 | 极高 | — |
| A4 | `.lic` 许可证与机器绑定 | 中 | 极高 | 中 |
| A5 | `.ape` 资源容器（seed/nonce/文件名） | 高 | 高 | 中 |
| A6 | 构建日志/运营数据库/客户数据 | 中 | 高 | 中 |
| A7 | CI secrets / 发布产物 | 极高 | 极高 | 中 |

## 3. 信任边界

```
[开发者构建机] --(源码/密钥)--> [CI/build runner] --(产物)--> [分发渠道]
        |                              |                          |
        | 私钥/证书仅在此              | secrets 仅注入单次 job    |
        v                              v                          v
[许可证服务器/运营台] <---- TLS ----> [客户端主机] <---- 文件 --- [最终用户]
```

关键边界：

1. **构建机 → CI**：私钥/证书必须来自 secrets，不能入库。
2. **构建端 → 客户端**：客户端主机**不可信**（攻击者拥有 root/管理员权限）。
3. **CI → 分发渠道**：发布产物必须可追溯（tag + 签名/哈希）。
4. **许可证服务器 → 客户端**：网络不可信，但 TLS + Ed25519 保完整性。

## 4. 攻击者模型

| 能力 | 说明 | 是否防御 |
|---|---|---|
| E1 | 拿到交付产物的普通用户 | ✅ 目标 |
| E2 | 能修改本地文件/内存/调试器的用户 | ⚠️ 只能提高成本 |
| E3 | 能离线分析 `.ape`/`.lic` 的攻击者 | ✅ 密码学保护（密钥不泄露时） |
| E4 | 拿到构建机只读权限 | ✅ 私钥不落盘于 CI |
| E5 | 拿到 CI secrets | ❌ 视为完全失陷，需轮换 |
| E6 | 供应链投毒（依赖/构建脚本） | ⚠️ 依赖审计 + 最小依赖 |
| E7 | 物理接触/内核级 rootkit | ❌ 不在范围 |

## 5. 威胁与缓解

| # | 威胁 | 缓解 | 证据 | 剩余风险 |
|---|---|---|---|---|
| T1 | 直接读取交付源码 | PRF 流加密 + 运行时门禁 | `apelock/packer.py`、`apelock/assets.py` | 内存转储仍可提取 |
| T2 | 修改 `.ape` 窃取/替换资源 | 逐文件/逐块 HMAC（常量时间比较） | `apelock/assets.py:_decrypt_v1/_decrypt_v2`、`apebox/.../ape_asset.rs:read` | 持有密钥者可重新打包 |
| T3 | v3 清单泄露文件名/seed/指纹 | 清单体 XOR + HMAC | `apelock/assets.py:_pack_entries`、`ape_asset.rs:open` | 密钥泄露则失效 |
| T4 | 无绑定资源被离线解密 | 默认拒绝无 `bind/outer/code_seed` 打包；需显式 `--allow-unbound` | `assets.py:_pack_entries` | 显式豁免的资源本身公开 |
| T5 | 伪造/篡改许可证 | Ed25519 验签 + v3 字段绑定 | `apelock/license.py`、`apebox/.../ed25519.rs:verify` | 私钥泄露则失效 |
| T6 | 许可证被复制到其他机器 | 机器指纹绑定 + 交叉校验 | `apelock/ops.py:cmd_check`、`apelock/license.py` | 指纹可被 hook 伪造 |
| T7 | 重放旧许可证/降级攻击 | `not_before`/`expiry`/吊销文件/在线校验 | `apelock/license.py`、`apelock/ops.py` | 离线客户端无法实时吊销 |
| T8 | 交付清单被替换 | detached Ed25519 签名 `DELIVERY_MANIFEST.sig` | `apelock/deliver.py` | 公钥分发需可信 |
| T9 | CI 计数被伪造 | 服务端下发独立 32B 密钥 + MAC | `apelock/license.py`、`apelock/ops.py:cmd_ci_keygen` | 密钥泄露则失效 |
| T10 | 上传/报表接口滥用 | 分块上传、CSRF token、`(bucket,tenant,actor,ip)` 限流；POST/GET 均限流 | `apelock/packaging/server.py`、`uploads.py` | 分布式慢速攻击 |
| T11 | 构建日志被篡改 | append-only `<build>/build.log`；`status.json` 仅尾部 | `apelock/packaging/server.py` | 有盘权限者可删文件 |
| T12 | 跨租户构建串扰 | 每租户独立构建目录/命名空间 | `apelock/packaging/server.py` | 宿主机 root |
| T13 | Rust 验签时序泄漏 | double-and-add-always + 常量时间比较 | `apebox/.../ed25519.rs:point_mul/verify` | 验签输入均为公开数据 |
| T14 | `.ape` 长度域整数溢出/越界 | `checked_add` + 显式截断错误 | `apebox/.../ape_asset.rs:read/chunk_region_len` | 需模糊测试持续覆盖 |
| T15 | 发布 EXE 被替换 | Authenticode 签名 + 时间戳 + 签后验证 | `apebox/.../authenticode.rs`、`scripts/sign_windows_exe.ps1`、`.github/workflows/apebox-build.yml` | 证书私钥泄露 |
| T16 | 依赖供应链攻击 | 核心 Rust 零第三方依赖；CI `pip-audit` + secret scan | `apebox/Cargo.toml`、`.github/workflows/ci.yml` | Python 可选依赖 |
| T17 | 落地页存储型 XSS / CSS 注入 | 品牌/产品/版本字段 HTML 转义；颜色白名单；`Template` 单次替换 | `packaging/server.py:_landing_html/_brand_text/_brand_color` | 新增展示字段需持续审查 |
| T18 | 管理面越权与密钥泄漏 | 品牌/租户/支付/通知/GDPR/备份收紧为 admin；secret 脱敏且掩码不回写 | `packaging/server.py:_ADMIN_ONLY_*`、`packaging/payment.py:get_config` | 持有 admin token 仍可读业务数据 |
| T19 | 伪造 `X-Forwarded-For` 绕过限流/污染审计 | 仅当直连对端命中 `--trusted-proxy` 白名单才解析 XFF；从右往左跳过可信代理 | `packaging/server.py:_client_ip/_ip_trusted` | 若把 `0.0.0.0/0` 配成可信代理则失效 |
| T20 | 慢下载长期占用多租户全局锁 | 文件字节在恢复 store 并释放 `_MT_LOCK` 后再写 socket；socket 60s 超时 | `packaging/server.py:_send_file/_release_tenant_early` | 大请求体读取仍受 socket 超时约束 |
| T21 | 审计日志被静默改写/插入/截断 | 每条记录带 `prev` + HMAC-SHA256 `mac`；`audit.head.json` 锚定末条 mac；`GET /api/audit/verify` 校验（默认尾部 2000 条，`?full=1` 全量） | `packaging/server.py:_audit/_audit_verify_rows/_verify_audit_chain` | 同时拿到 `audit_hmac.key` 与数据盘的攻击者可重算整条链；需把密钥放环境变量/独立目录 |
| T22 | 明文 HTTP 下会话 cookie 被窃取 | 仅可信反代的 `X-Forwarded-Proto: https` 触发 `Secure`；登录/登出 cookie 均带 `HttpOnly; SameSite=Lax` | `packaging/webui.py:_cookie_attrs`、`packaging/server.py:_is_https` | 仍须在反代强制 HTTPS + HSTS；直连明文 HTTP 不会被自动升级 |
| T23 | 通知配置字段注入/超大值/任意 URL | `/api/notify/config` 字段白名单、布尔/整数/长度/URL scheme/CRLF 校验；SMTP 口令与 IM webhook 回传脱敏且掩码不回写；收件地址拒绝 CRLF/NUL 与超长值 | `packaging/notifier.py:validate_config_patch/get_config/send` | admin 仍可配置任意 https webhook（SSRF 面收敛到 admin） |
| T24 | 客户 API key 横向读取他人交付/构建 | `/api/deliveries`、`/api/builds` 对客户 key 按 `customer` 过滤；管理员 token/会话仍看全量；构建记录写入提交客户 | `packaging/server.py:_filter_deliveries/_build_customer_visible/_api_key_scoped_customer` | 升级前的旧构建无 `customer` 字段，客户 key 不再可见 |
| T25 | 自助注册自选付费套餐 / 激活令牌爆破 | 自助注册固定 `trial`，付费套餐仅由收款或管理员变更；激活令牌 24h 过期、`hmac.compare_digest` 比较；注册/激活限流 | `packaging/server.py:_api_register/_api_activate/_RATE_LIMITS` | 运营仍可手动给任意账户开通套餐 |
| T26 | 支付回调重复开通/重复核销/非成功事件误判 | 收款状态、开通、优惠券核销、续期在同一 `_PAY_LOCK` 内串行；回调只调用一次 `_api_order_pay`；Stripe/微信只接受支付成功事件 | `packaging/server.py:_api_order_pay/_api_webhook_payment`、`packaging/payment.py:verify_stripe/verify_wechat` | generic 回调仍以共享 secret 为信任边界；金额核对依赖渠道侧正确设置 |
| T27 | 同用户读取/调试受保护进程内存（Windows） | 可选 P9 驱动对已登记 PID 剥 `PROCESS_VM_READ/WRITE/OPERATION` 与 `THREAD_GET/SET_CONTEXT/SUSPEND_RESUME` | `apebox/guard/windows/src/driver.c:GuardPreOperation`、`apebox/crates/apebox-core/src/guard.rs` | 仅 Windows；只保护登记 PID；管理员可停驱动；不防内核/DMA |
| T28 | 许可证持有者（非管理员）自行转储入口进程 | 入口进程以 `CREATE_SUSPENDED` 创建，`guard::protect` 成功后再 `resume_process`；`--guard=require` 在无驱动/登记失败时拒启 | `apebox/crates/apebox-cli/src/main.rs:cmd_run`、`apebox/crates/apebox-core/src/guard.rs:resume_process` | 驱动不可用时 `auto` 退回 P7；子进程默认不保护 |
| T29 | 伪造/旧版驱动冒充 ApeBoxGuard | 客户端校验协议版本与能力位，版本不符视为不可用；不猜测降级 | `apebox/crates/apebox-core/src/guard.rs:probe`、`apebox/guard/windows/src/guard.h` | MVP 未在驱动内校验调用者发布者签名；管理员可装自签驱动 |

> T27–T29 只适用于**可选 P9 伴生组件**（[`KERNEL_GUARD_WINDOWS.md`](KERNEL_GUARD_WINDOWS.md)）。
> 未安装驱动时这些缓解不存在，ApeBox 行为等同于纯 P7。

## 6. 明确不在范围

- 核心不内置内核驱动；P9 是**可选、独立签名**的伴生组件（T27–T29），
  管理员/内核级对抗、DMA、hypervisor 仍不在防御范围；反作弊级 RASP、
  硬件 TEE/TPM 绑定不在范围；
- 对拥有完全管理员权限且可打内核补丁的攻击者提供“绝对不可提取”；
- 第三方密码学实现审计（本项目为自研，见 `SECURITY.md`）；
- 代码签名证书的签发与保管（由用户/CA 负责）。

## 7. 剩余风险与改进方向

1. **无第三方审计**：自研 SHA-256/SHA-512/HMAC/Ed25519/inflate 需要外部
   密码学评审；当前只有 RFC 向量 + 跨语言差分 + 性质测试。
2. **客户端不可信**：任何用户态保护都可被内存转储/调试器绕过；
   我们只提高成本，不承诺不可破。
3. **签名私钥/证书**：一旦 CI secrets 泄露，攻击者可签发合法许可证/EXE；
   应使用短时效证书、OIDC、最小权限 runner，并建立轮换流程。
4. **模糊测试覆盖**：`.ape`/`.lic` 解析器应有持续 fuzz（仓库已有
   `fuzz.yml`，需扩大语料与运行时长）。
5. **常量时间范围**：Rust 验签已硬化；Python/C 侧的验签/解密路径未做
   严格的常量时间保证（与上游 `cryptography` 边界不同）。
