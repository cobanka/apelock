# ApeBox / ABX 容器架构说明

> 本文描述的是**代码事实**，依据 `apebox/README.md` 与 `apebox/crates/apebox-core/src/{container,crypto_stream,sig_trailer,self_extract}.rs`、`apebox/crates/apebox-cli/src/main.rs`，而非仅是设计愿景。命令参数全集见 `docs/CLI参数完整手册.md` 第二部分。

## 1. ApeBox 是什么

ApeBox 是 Rust 实现的**用户态轻壳**（v1.0.0，零第三方 crate、离线可编译），为 apelock 的交付物套一层原生容器。它**对标 Virbox Protector 的交付/授权形态**，但诚实定位为"开源工具里的商业级"：用户态、无内核驱动，目标是提高破解成本而非绝对保证。

它和 apelock 共享**同一套信任根**——同一把 Ed25519 密钥、同一份 `.lic` 许可证、同一套机器指纹公式。两者的分工：

```
apelock 线（Python）                apebox 线（Rust）
────────────────────               ─────────────────────
pack --rt c --license        →     apebox pack 产物目录 -o bundle.abx
.lic（Ed25519 v3）           →     apebox verify bundle.abx --license .lic（兼容验签）
fingerprint（base 公式）     →     apebox fingerprint（同公式，差分一致）
APE-Asset 资源容器           →     apebox assets unlock/list（同根解锁）
```

## 2. ABX 容器的字节布局

容器有 v1 / v2 两代，靠 8 字节魔数区分：`APEBOX1\n`（v1）/ `APEBOX2\n`（v2）。两者都是"清单 + 文件区"结构，清单为**行式 UTF-8（零 JSON 依赖）**。

### v1 —— 完整性容器（明文承载）

```
"APEBOX1\n"                    magic（8B）
u32(BE) body_len               清单长度
manifest UTF-8:
  apebox-manifest v1
  build_id <hex16>
  entry <入口文件名>
  license_id <ID>（可选）
  bind <指纹>（可选）
  file <名字> <字节数> <sha256hex>   ← 逐文件 sha256
u8[32] manifest HMAC-SHA256(manifest_key, body)
每文件: u64(BE) size + 原始字节     ← 明文，不加密
```

v1 只回答"**内容有没有被改**"（清单 HMAC + 逐文件 sha256），**不保密**。文件本身通常已是 apelock 加密产物，容器层负责完整性。

### v2 —— 加密容器

```
"APEBOX2\n"                    magic（8B）
u32(BE) body_len
manifest UTF-8:
  apebox-manifest v2
  build_id / entry / [license_id] / [bind]
  file <名字> <ct_len> <tag_hex>    ← 记录密文长度与 HMAC tag
u8[32] manifest HMAC
每文件 blob: u64(BE) size + seed(32) + nonce(16) + ct
```

v2 对每个文件做 **PRF 流加密 + encrypt-then-MAC**，seed/nonce 由 OS CSPRNG 逐文件独立生成，所以**同一份输入两次打包字节完全不同**（产物天然多态）。

### APEXSIG1 签名 trailer（可选，但 `run` 必需）

追加在整个容器字节**之后**（独立 `.abx` 和自解压 exe 通用）：

```
"APEXSIG1\n"      9B 魔数
u8[32]            Ed25519 裸公钥
u8[64]            Ed25519 签名
签名对象 = SHA-256(容器起始 … trailer 魔数之前的全部字节)
```

## 3. 三层安全机制：各管一件事

| 层 | 机制 | 回答的问题 | 覆盖范围 |
|---|---|---|---|
| 清单 HMAC | HMAC-SHA256(manifest_key, body) + 逐文件 sha256/tag | 内容有没有被篡改（**完整性**） | v1、v2 |
| v2 加密 | PRF 流加密 + encrypt-then-MAC | 内容能否被看到、改没改（**保密性 + 完整性**） | 仅 v2 |
| APEXSIG1 | Ed25519 签名（105B trailer） | 容器是不是持私钥方签发的（**真实性**） | 可选追加 |

**最容易误解的一点**：HMAC 只保证完整性，不能证明来源可信。当没有密钥三元组时，v1 的 `manifest_key` 是公开常量，任何人都能伪造一个通过 `verify` 完整性检查的容器。因此**真实性必须由非对称签名 APEXSIG1 提供**——这也是 `run` 强制验签的根因。

## 4. v2 密钥链（与 APE-Asset 同根）

密钥派生公式与 apelock 的 `assets.py` **逐字节对齐**，由 `tools/parity_test.py` 做差分对拍锁定：

```
ctx      = [bind_fp] |asset| [|outer| <outer_key>] [|codeseed| <code_seed>]
key      = SHA256(seed ‖ nonce ‖ ctx)          # 每文件派生
keystream = SHA256(key ‖ nonce ‖ counter_be64) 逐块拼接（SHA-256 计数器模式）
ct       = plaintext XOR keystream
tag      = HMAC-SHA256(key, ct)               # 常量时间比较校验
```

三元组来源：

| 成分 | CLI 参数 | 性质 |
|---|---|---|
| `bind_fp` 机器指纹 | `--bind` | 一机一码绑定；清单必须显式带 `bind` 行，删除该行不能变成"跳过校验" |
| `outer_key` 外部密钥 | `--outer-key-env`（读环境变量的 hex） | **真机密，不落 exe/容器**；缺失即 fail-closed |
| `code_seed` 代码种子 | `--code-seed HEX\|@FILE` | 打包时的公开随机量，可随自解压 exe 携带 |

若交付物把指纹和外钥一起交出，等于锁和钥匙一起给——这正是 S3 一机一码与短期票据要解决的问题。ABX v2 提供的是**容器层第二道密钥链**，加固而非替代 apelock 的代码保护。

## 5. 验签与门禁语义（fail-closed 分寸）

`expected_verify_pubkey` 支持三种来源，**命令行 > 环境变量 > 构建期烧录**，两处同时给出且不一致即硬错误：

1. `--pubkey`（64 位 hex 裸公钥，或公钥文件路径）
2. `APEBOX_VERIFY_PUBKEY`（64hex）
3. 构建期 `APEBOX_VERIFY_PUBKEY_HEX` 烧进自解压 exe（`option_env!`）

不同命令对未签名的处理**刻意不同**：

| 命令 | 未签名时 | 已签名但验签失败 |
|---|---|---|
| `run` / 自解压 self-run | **fail-closed**：拒绝执行 | 硬失败 |
| `verify` / `info` / `extract` | advisory：打印 `⚠️ 容器未签名` 并继续 | 硬失败（篡改/伪造一律拒绝） |

`run --allow-unsigned` 是唯一豁免出口，打印醒目警告、仅限受控测试；自解压 exe 不吃参数，没有这个出口。Rust 侧只实现验签（verify-only），**签名永远由 Python 中心端持私钥完成**，私钥不进客户端。

## 6. 自解压单文件 exe 布局

`apebox pack --exe` 把 ABX 容器 + code_seed 追加到 apebox stub 尾部，中心端再追加签名：

```
stub_exe ‖ "APEX1\n" ‖ u32(BE)seed长度 ‖ ABX ‖ seed ‖ [APEXSIG1]
```

（字节布局以 `self_extract.rs` 的 `build()`/`parse_trailer()` 为准；完整规范见
[ABX_SPEC.md](ABX_SPEC.md)。）

- 运行时 `main()` 检测自身尾部 marker 即自动进入 self-run；先剥 APEXSIG1 再解析 APEX1 段。
- `code_seed` 可随 exe 携带（公开随机量）；`bind`/`outer-key` 仍走 `APEX_BIND` / `APEX_OUTER_KEY` 环境变量，**outer-key 作为真机密不落 exe**。
- 期望公钥优先用构建期烧录值，运行期环境变量只能与其一致或在其缺省时补充，不能替换。
- `SelfExtract` 实现 `Drop` 兜底删除临时容器；正常路径显式删除（`process::exit` 不走 Drop，故需双保险）。

## 7. 运行期防护与授权门禁

- **许可证门禁**：`verify` 校验 `.lic` 的 Ed25519 v3 签名、有效期、产品名、机器指纹；`--revoke-file` 每行一个 `license_id`（忽略空行与 `#` 注释），显式给出但不可读即硬失败。
- **容器绑定**：`--bind-license-id` 把许可证 ID 写进 APEXSIG1 覆盖的清单，容器只能配合该 ID 使用。
- **RASP-lite**（v1.11.75）：`run` 的监督线程按 `--rasp-interval`（默认 2000ms，下限 100ms）周期复查容器签名/内容、许可证签名/门禁/吊销、受控目录文件哈希与调试器；任一项失败即终止子进程组并擦除临时目录，`--trace` 中记录 `rasp_abort`。全部在用户态，不等价于内核 RASP。
- **反调试**：用户态 `IsDebuggerPresent` / `TracerPid` / macOS `sysctl P_TRACED`，可用 `--no-anti-debug` 关闭；本质上可被绕过，只是提高成本。
- **P9 可选内核守卫**：Windows 下可另装签名后的 `ApeBoxGuard.sys`，把入口 PID 登记给驱动，剥掉其它进程对该 PID 的 `PROCESS_VM_READ/WRITE/OPERATION` 权限。`--guard=auto|require|off` 控制策略（默认 auto）。仅 Windows、只保护登记入口 PID、管理员可停驱动绕过、不防内核/DMA/hypervisor——非核心依赖。

## 8. 可观测性与工具链

- **性能埋点**：任意命令追加 `--trace FILE` 写 JSON（`tool`/`version`/`ok`/`total_ms`/`stages[]`/`fields{}`），默认不落盘、CLI 输出不变；写埋点失败只告警，不改变退出码。`apelock webui` 的「ApeBox 交付壳 GUI」面板把 `--trace` 渲染为阶段耗时条形图（只覆盖壳层，不是被保护代码的函数级 profile）。
- **退出码**：与 `apelock/error_codes.py` 同口径，按错误短语优先级归类：3 许可证签名、4 完整性、5 调试器、7 机器指纹、8 时钟/授权有效期、10 虚拟机、11 外部密钥、12 资源、13 动态注入、14 vm integrity、1 其他、0 成功。
- **差分验证**（改密码学代码后必跑）：
  ```
  cd apebox && cargo build --release
  cd .. && python apebox\tools\parity_test.py
  ```

## 9. 诚实边界（对标 Virbox 的定位声明）

1. **用户态轻壳**：无内核级 RASP；P9 内核守卫是可选伴生组件，不改变"提高成本而非绝对保证"的定位。
2. **v1 明文 / v2 加密**：v1 是完整性容器（明文向后兼容）；v2 是对位 DS Protector 的轻量加密实现。
3. **随机源**：OS CSPRNG（Windows `BCryptGenRandom` / Unix `getrandom` FFI 零依赖）；Ed25519 域运算未做常时化，与 apelock Python/C 同级。
4. **反调试可绕过**：用户态方案本质可被绕过，可被 `--no-anti-debug` 关闭。
5. **密码学自研**：Rust 纯实现零供应链依赖，以 RFC 向量（SHA/FIPS 180-4、HMAC/RFC 4231、Ed25519/RFC 8032）+ apelock 差分保证正确性；未做常时化硬化。
6. **与 Virbox 对位**：Virbox 管原生层（内核级、交付重、授权绑其云/狗）；ApeBox 管 Python 交付层（用户态、轻量、授权自主）。两层可组合，密钥链路彼此独立（详见 `docs/COMPARISON_VIRBOX.md`）。

## 10. 端到端使用示例

```bat
:: ① 复用 apelock 生成密钥与许可证
apelock genkeys -d keys
apelock sign --key keys\private.pem --product demo --expiry 2030-01-01

:: ② 打包交付物（受保护产物 + runtime + assets.ape + .lic）
apebox pack dist -o bundle.abx --entry app_locked.py --exclude *.pyc

:: ③ 中心端追加 APEXSIG1 签名（持私钥方，Rust 侧永不签名）
::    （由中心端签名流程完成）

:: ④ 客户端校验 + 受控运行
apebox verify bundle.abx --license demo.lic --pubkey keys\public.pem --product demo
apebox run    bundle.abx --python python --license demo.lic --pubkey keys\public.pem --trace run.json

:: ⑤ v2 加密打包（指纹 + 外钥 + 种子同信任根）
apebox pack dist -o bundle.abx --entry app_locked.py --encrypt --bind <指纹> ^
    --outer-key-env APEBOX_OUTER_KEY --code-seed @app_seed.bin

:: ⑥ 诊断
apebox doctor
apebox fingerprint        :: 应与 apelock fingerprint 输出一致
apebox verify-self        :: 校验 apebox 自身 PE 签名
```
