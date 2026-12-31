# ApeBox 交付物远程吊销修复设计

> 状态：设计 + 实现（v1.11.90）。问题起因：`--revoke-file` 是客户机本地静态文件，
> 自解压 exe 路径根本不读它，无法对"客户不可信"场景做到远程收回。

## 1. 问题定性（为什么本地吊销是无效的）

| 机制 | 判断发生在 | 客户能否绕过 | 结论 |
|---|---|---|---|
| `--revoke-file`（本地名单） | 客户机 | 删/改文件、去掉参数即可 | 无效（防君子不防小人） |
| 烧进 loader 的 `revoked` 元组 | 客户机产物内 | 重打包/改产物即可，且新吊销不在其中 | 无效 |
| 自解压 exe | 无此判断 | `self_run_inner` 不读 revoke/license | 完全不存在 |
| **服务端短期票据（本方案）** | **服务端** | 改票据→验签失败；拷走→指纹不符；抓旧票→TTL 过期；断网→拉不到票 | 有效 |

根因不是某一行代码错误，而是"判断发生在客户掌控的机器上"这一路线天花板。
修复必须把"是否吊销"的判断搬到服务端。

## 2. 信任链设计（复用既有信任根，不引入新密钥）

```
                       签发端（中心，持 keys/private.pem）
                       ├─ APEXSIG1：sign(SHA256(容器))        → 证明容器来源
                       └─ 票据：sign("v1."+b64url(payload))   → 证明授权有效
                              payload = {exp, iat, fp, prd, k, sid, nonce}
                                                    │
        ┌───────────────────────────────────────────┘  同一把 Ed25519 私钥
        │
客户机自解压 exe（不可改）
  1. 拆 APEXSIG1 trailer → 取 pubkey（签名信任锚，来自 build 期烧录/env）
  2. verify(SHA256(容器), sig, pubkey)        ← 容器不可篡改
  3. 读清单 ticket_url / ticket_prd           ← 受 1 的签名覆盖，客户改不动
  4. 拉 https://ticket_url?fp=<本机指纹>
  5. verify("v1."+body, ticketsig, pubkey)    ← 票据不可伪造（同一公钥）
  6. 校验 exp > now > iat-skew、fp==本机、prd==期望；任一失败 → exit 拒绝
  7. 通过后才有 outer_key（票据里的 k）→ 解 v2 容器 → 运行入口
```

要点：
- **票据公钥 = 容器签名公钥（APEXSIG1 trailer 内携带）**，已被 build 期烧录公钥
  锚定。客户想换公钥就得改 trailer → APEXSIG1 验签失败 → 拒绝。无需烧录第二把公钥。
- **URL/产品名写进 ABX 清单**（`ticket_url` / `ticket_prd` 行），受 manifest HMAC
  与 APEXSIG1 双重覆盖，客户改不动。
- 复用 `deploy/keyticket_server.py` 签发票据（按请求 fp 实时签发、TTL、`sid`
  拉黑即时断供、每次请求重读 revoke 文件）。

## 3. 改动清单

### Rust core (`apebox-core`)
1. `container.rs`：manifest 增加 `ticket_url` / `ticket_prd` 行（v1+v2 的 pack 与
   verify 对称解析）；`VerifiedBundle` 增加 `ticket_url`/`ticket_prd` 字段。
   `pack`/`pack_v2` 增加 `ticket` 参数（用结构或追加参数，保持旧调用点兼容）。
2. 新增 `ticket.rs`：`verify_online(url, pub32, product) -> Result<String>`：
   - `fp = fingerprint::fingerprint_base()`；
   - 拼 `?fp=`，仅 https，复用 `runtime_fetch` 的下载器（系统 curl/pwsh，不自研 TLS）；
   - 解析 `v1.<b64url>.<b64url>`，`ed25519::verify(pubkey, b"v1."+body, sig)`；
   - 自包含解析 payload JSON 的 `exp/iat/fp/prd/k`（零 serde 依赖）；
   - TTL/时钟回拨/指纹/产品四项校验，失败返回 Err（调用方 fail-closed）；
   - 返回 32B key hex（写入 env 供现有 v2 keys 使用）。

### Rust CLI (`apebox-cli`)
3. `pack` 增加 `--ticket-url URL --ticket-prd NAME`（可选；不传则容器无门禁，
   保持旧行为）。
4. `self_run_inner`（自解压）与 `cmd_run`（命令行 run）在 **解包前**执行：若清单
   带 `ticket_url`，强制在线验票；失败即 refuse（exit 非 0）。`--allow-unsigned`
   只能豁免容器签名，**不能豁免在线票据**（自解压 exe 无此开关）。
5. `enforce_container_sig` 返回验签所用 pubkey，供票据验签复用。

### Python 中心端
6. `packaging/server.py` `_api_release_abx`：从 body 读 `ticket_url`/`ticket_prd`
   透传给 `apebox pack`；未配置则不下发门禁（管理员可选强制）。

## 4. 失败模式（fail-closed 矩阵）

| 场景 | 行为 |
|---|---|
| 服务端拉黑 fp/sid | 下次启动票据签发被拒 → 客户机 exit 拒绝 |
| 票据过期 / 时钟回拨 | 本地验签后 exp/iat 校验失败 → exit 拒绝 |
| 客户断网 | 拉不到票据 → exit 拒绝（无离线宽限，按用户选择"强制在线"） |
| 客户改清单 URL/产品 | APEXSIG1 验签失败 → 拒绝（在验票之前就挡住） |
| 客户换票据公钥 | 同上行，pubkey 来自已验签的 trailer，无法单独替换 |
| 客户抓旧票据重放 | exp 过期 / nonce 一次性 → 拒绝 |
| 无 curl/powershell | 下载器不可用 → 拒绝（明确报错） |

## 5. 兼容性与诚实边界

- 未传 `--ticket-url` 的容器行为完全不变（现有测试/存量交付不受影响）。
- 强制在线 = 客户机必须能访问票据服务（HTTPS，公网或专网）；这是"真吊销"的
  必然代价，非缺陷。
- 客户端仍是用户态：掌控机器且愿意逆向 stub 的攻击者可 patch 二进制。但
  （a）容器签名 + 烧录公钥使"改配置"不可行；（b）key 不落盘、仅票据在线下发；
  （c）真正的密钥解密在 apelock C 运行时内。本方案把"远程收回"从不可能变为
  工程上成立，不宣称对抗有内核权限的攻击者。
- 断网可用性：按用户选择的"强制在线"策略，断网即不可运行；如需离线宽限，
  后续可在票据 payload 加 `grace` 字段（本次不做）。

## 6. 验证计划

- Rust 单元测试：票据解析/验签/TTL/指纹/产品错配拒绝；manifest 往返含 ticket 字段。
- Python 测试：`_api_release_abx` 透传 ticket 参数；keyTicket 服务端拉黑即时生效
  （复用 `test_v1155_ticket.py` 的 16 项）。
- 端到端：起本地票据服务（insecure http 调试模式）→ pack --ticket-url → 自解压
  → 拉黑 → 二次运行被拒。
