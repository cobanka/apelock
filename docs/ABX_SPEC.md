# ABX 容器协议规范（v1 / v2 代码事实 + v3 定稿）

> 状态：**v1 / v2 为代码事实**（依据 `apebox/crates/apebox-core/src/container.rs`、
> `sig_trailer.rs`、`self_extract.rs`、`crypto_stream.rs`、`apebox-cli/src/main.rs`，
> 与 `docs/APEBOX_ABX容器架构说明.md` 互为补充，若两文冲突以本文字节布局为准）；
> **v3 已于 S4.1 定稿**（§7.8 决议 + `tests/fixtures/abx_v3_vectors.json` 跨语言向量），
> 可作为实现互操作依据；写端默认输出 v3 仍受重构方案 S4.3 开关控制，未打开前产品
> 仍签发 v1/v2。相关背景见 `docs/REFACTOR_PLAN_APELOCK_APEBOX.md` §3。

## 0. 约定

- 所有多字节整数均为**大端**（big-endian），除非显式注明。
- `u8[N]` 为 N 字节原始字节；`hex(...)` 为小写十六进制文本；`b64(...)` 为
  标准 base64（带填充）。
- 「清单（manifest）」是 UTF-8 文本（v1/v2）或确定性二进制（v3 草案），
  清单字节本身受 MAC / 签名保护。
- 文件路径均为容器内相对路径，统一以 `/` 分隔，写入前经
  `validate_rel_name()` 校验：拒绝空名、绝对路径/盘符/UNC、`:`、`.`/`..`/空组件、
  控制字符、结尾空格/点、Windows 设备名（`CON`/`PRN`/`AUX`/`NUL`/`COM1`…）。
- `entry` 必须出现在文件列表中。

## 1. 当前实现的通用常量

| 名称 | 值 | 位置 |
|---|---|---|
| v1 魔数 | `APEBOX1\n`（8B） | `container.rs` `MAGIC` |
| v2 魔数 | `APEBOX2\n`（8B） | `container.rs` `MAGIC_V2` |
| 清单 HMAC 密钥（v1 / 无密钥参数 v2） | `SHA256("apebox-manifest-v1")` | `license.rs` `manifest_key()` |
| v2 清单 HMAC 密钥（带密钥参数） | `SHA256("apebox-manifest-v2|" ‖ ctx)` | `container.rs` `manifest_key_for()` |
| 内容派生上下文 `ctx` | `[bind_fp] ‖ "|asset|" ‖ ["|outer|" ‖ outer_key] ‖ ["|codeseed|" ‖ code_seed]` | `crypto_stream.rs` `build_ctx()` |
| 流加密 | `ks = SHA256(key ‖ nonce ‖ counter_be64)` 逐 32B 块拼接，`ct = pt XOR ks` | `crypto_stream.rs` `keystream()` |
| 每文件密钥 | `key = SHA256(seed(32) ‖ nonce(16) ‖ ctx)` | `crypto_stream.rs` `derive_key()` |
| 每文件认证标签 | `tag = HMAC-SHA256(key, ct)`（常量时间比较） | `crypto_stream.rs` `seal()`/`open()` |
| 签名 trailer 魔数 | `APEXSIG1\n`（9B），总长 105B | `sig_trailer.rs` |
| 自解压标记 | `APEX1\n`（6B） | `self_extract.rs` `MARKER` |

## 2. ABX v1（`APEBOX1\n`，明文完整性容器）

字节布局：

```
offset  size      字段
0       8         magic = "APEBOX1\n"
8       4         u32(BE) manifest_len
12      L         manifest UTF-8 字节（L = manifest_len）
12+L    32        u8[32] manifest_mac = HMAC-SHA256(manifest_key(), manifest)
12+L+32  ...      文件区：按清单中 file 行顺序，每文件：
                    u64(BE) size
                    u8[size] 原始字节（明文）
```

清单行（写入顺序固定；解析按空白切分，未识别行忽略）：

```
apebox-manifest v1
build_id <16 位小写 hex>
entry <入口相对路径>
license_id <许可证 ID>        # 可选；--bind-license-id
ticket_url <URL>              # 可选；在线票据门禁端点（无空白单 token）
ticket_prd <产品名>            # 可选；ticket_url 存在时可带
file <路径> <字节数> <sha256hex>   # 每个文件一行，按路径排序写入
```

- 写入端：目录遍历后按相对路径排序（`files.sort()`），跳过输出容器自身、
  派生自解压 exe、已存在的 `.abx`；`build_id` 缺省为 8 字节 OS 随机数的 hex。
- 校验端：`verify()` 读 magic/长度/清单，校验清单 HMAC，再逐文件核对
  `u64 size == 清单字节数` 且 `SHA256(data) == 清单 sha256hex`；不校验文件区
  末尾是否还有剩余字节（因此追加 APEXSIG1 trailer 后仍可校验，签名层再覆盖
  整个容器主体）。
- **安全边界**：v1 的清单 HMAC 密钥是公开常量，任何人可重新计算；v1 只提供
  完整性（防意外损坏/简单篡改），**不提供保密性与来源真实性**。来源真实性由
  APEXSIG1 提供。

## 3. ABX v2（`APEBOX2\n`，加密容器）

字节布局：

```
offset  size      字段
0       8         magic = "APEBOX2\n"
8       4         u32(BE) manifest_len
12      L         manifest UTF-8 字节
12+L    32        u8[32] manifest_mac = HMAC-SHA256(manifest_key_for(keys), manifest)
12+L+32  ...      文件区：按清单中 file 行顺序，每文件：
                    u64(BE) blob_len（必须 == ct_len + 48）
                    u8[32]  seed（每文件 OS CSPRNG）
                    u8[16]  nonce（每文件 OS CSPRNG）
                    u8[ct_len] ct（PRF 流加密）
```

清单行（写入顺序固定）：

```
apebox-manifest v2
build_id <16 位小写 hex>
entry <入口相对路径>
license_id <许可证 ID>        # 可选
bind <机器指纹>                # 可选；仅当 --bind 非空时写入
ticket_url <URL>              # 可选
ticket_prd <产品名>            # 可选
file <路径> <ct_len> <tag_hex>     # tag_hex = HMAC-SHA256(key, ct) 的 64 位 hex
```

- 流加密为 SHA-256 计数器模式（每文件独立 key/nonce），`ct_len == 明文长度`。
- `manifest_key_for(keys)`：`bind_fp`/`outer_key`/`code_seed` 三者全空时回退
  `manifest_key()`；否则 `SHA256("apebox-manifest-v2|" ‖ ctx)`。
- 绑定规则：`keys.bind_fp` 非空时，清单必须显式带 `bind` 行且值相等；
  删除 `bind` 行不会变成「跳过校验」，而是硬失败。
- 校验端 `verify_v2()`：校验清单 HMAC → 解析清单 → 逐文件核对
  `blob_len == ct_len + 48`、tag 长度 32B、`HMAC(key, ct)` 常量时间相等 →
  解密到 `SecretBuf`。
- **多态性**：seed/nonce 逐文件随机，同一输入两次打包的容器字节不同。
- **安全边界**：`outer_key` 是真正的机密，必须经环境变量/外部密钥管理提供，
  不写入容器或 exe；`bind_fp` 与 `code_seed` 是公开量，不能当作机密。

## 4. APEXSIG1 签名 trailer（v1 / v2 通用）

追加在整个容器（或自解压 exe）**最末尾**：

```
"APEXSIG1\n"   9B
u8[32]         Ed25519 裸公钥
u8[64]         Ed25519 签名
```

- 签名对象：`digest = SHA256(去掉尾部 105B trailer 之后的全部字节)`；
  对 `digest` 做 Ed25519 签名/验签（即签名覆盖容器全部字节的 SHA-256）。
- `sig_trailer::split()`：长度不足或末尾 9B 不是 `APEXSIG1\n` 时原样返回
  `(data, None)`；**幂等**。
- `verify()` 要求 `trailer.pubkey == expected_pubkey`，再用 `expected_pubkey`
  验证签名。
- 期望公钥来源优先级：`--pubkey`（64 位 hex 或公钥文件）> 环境变量
  `APEBOX_VERIFY_PUBKEY`（64hex）> 自解压 exe 构建期烧录
  `APEBOX_VERIFY_PUBKEY_HEX`（`option_env!`）。同时给出且不一致即硬错误；
  自解压 exe 中环境变量不得替换烧录锚点。
- 签名**只在 Python 中心端**完成（`apelock/packaging/center_release.py`
  `_apebox_append_sig`），Rust 侧 verify-only。

### 4.1 命令语义（当前实现，fail-closed 分寸）

| 命令 | 未签名 | 已签名、未给期望公钥 | 已签名但验签失败 |
|---|---|---|---|
| `run` / 自解压 self-run | 拒绝 | 拒绝 | 拒绝 |
| `verify` / `info` / `extract` | 告警并继续 | 告警（`verified=false`） | 拒绝 |

- `run --allow-unsigned` 是唯一豁免出口：打印醒目告警，仅限测试/受控场景；
  它**不能**豁免在线票据门禁（清单带 `ticket_url` 时仍走票据校验）。
- 自解压 exe 不接受该出口。

## 5. 自解压单文件 exe（`APEX1\n`）

实际字节布局（以 `self_extract.rs` 的 `build()` / `parse_trailer()` 为准）：

```
stub_exe 字节
"APEX1\n"              6B 标记
u32(BE) seed_len       code_seed 长度（0..=64；>64 视为非法）
ABX 容器字节           以 APEBOX1\n 或 APEBOX2\n 开头
u8[seed_len] code_seed
[APEXSIG1 trailer]     可选；由中心端追加在整个文件最末尾
```

- 解析顺序：`locate()` 先 `sig_trailer::split()` 剥掉尾部 APEXSIG1，再从
  文件尾部向前查找最后一个 `APEX1\n` 标记；`bundle_start = marker + 6 + 4`，
  `seed_start = len - seed_len`；ABX 容器必须紧跟在 `seed_len` 之后。
- 临时容器文件：`os_random` 生成随机名 + `create_new(true)`（不跟随符号
  链接、不被预创建抢占），写入系统临时目录；`SelfExtract::Drop` 与
  `self_run` 双保险清理（`process::exit` 不走 Drop）。
- `code_seed` 随 exe 携带（公开随机量）；`bind`/`outer_key` 仍走环境变量
  `APEX_BIND` / `APEX_OUTER_KEY`。

## 6. 退出码

与 `apelock/error_codes.py` 同口径（按错误短语优先级归类）：

| 码 | 含义 |
|---|---|
| 0 | 成功 |
| 1 | 其他/通用错误 |
| 3 | 许可证（签名/门禁/吊销） |
| 4 | 完整性（容器/清单/文件） |
| 5 | 调试器检测 |
| 7 | 机器指纹 |
| 8 | 时钟回拨/授权有效期 |
| 10 | 虚拟机检测 |
| 11 | 外部密钥/票据 |
| 12 | 资源（.ape） |
| 13 | 动态注入（dyn） |
| 14 | VM 完整性 |

## 7. ABX v3 草案（待 S4.1 定稿）

> 目标：把 ABX 从「容器 + 可选 trailer」升级为独立、稳定、可演进的交付协议；
> 保留 v1/v2 读取兼容，写端在开关打开后默认输出 v3。新魔数 `APEBOX3\n`，
> 不在 v2 上叠 flag，避免旧解析器误读新语义。以下为逻辑与字节布局草案，
> 字段编号/长度在 S4.1 与测试向量一起冻结。

### 7.1 总体结构

```
"APEBOX3\n"           8B 魔数
Header（定长头）      版本/标志/套件/各段长度/container_id/created_at/signer_kid
Manifest              确定性二进制清单（长度前缀字段，非 JSON）
Payload               逐文件密文块（套件可扩展；分块/压缩为条目属性）
Signature（APEXSIG2） 独立签名块（可内嵌于容器尾部，不再只靠外部 trailer）
```

### 7.2 Header（草案）

| 字段 | 类型 | 说明 |
|---|---|---|
| `magic` | `u8[8]` | `APEBOX3\n` |
| `major` / `minor` | `u8` / `u8` | 协议主/次版本（当前 3 / 0） |
| `flags` | `u16 BE` | bit0=encrypted，bit1=signed，bit2=has_assets，其余保留必须为 0 |
| `suite_id` | `u32 BE` | 密码套件：1 = PRF-SHA256-CTR + HMAC-SHA256（v2 同源）；未知套件拒绝 |
| `header_len` | `u32 BE` | 定长头后续扩展区长度（当前 0，保留） |
| `container_id` | `u8[16]` | 本次构建唯一 ID（OS CSPRNG；用于溯源与许可证绑定） |
| `created_at` | `i64 BE` | 构建时间（Unix 秒，UTC） |
| `signer_kid` | `u8[16]` | 签名公钥指纹；未签名时全 0 |
| `manifest_len` | `u32 BE` | 清单字节数 |
| `payload_len` | `u64 BE` | Payload 区字节数 |

### 7.3 Manifest（草案，确定性编码）

- 所有字符串/字节串采用 `u32 BE length + bytes`；整数定长大端；字段按
  **固定顺序**出现，不依赖键序或解析器实现。
- 顶层字段顺序：
  `format_version`、`container_id`、`build_id`、`created_at`、`entry`
  （路径 + 启动类型 `python|native|self` + 默认参数）、`runtime`
  （目标 OS/架构 + Python ABI 范围 + 运行时包 ID/哈希）、`files[]`、
  `assets[]`、`license`（产品名、可选 `license_id`、绑定策略、功能位、
  `min_abx_version`）、`policy`（`require_signature`、`min_version`、
  降级下限/策略纪元、`allow_unsigned=false`、运行期防护默认值）、
  `signature`（`kid`、算法、签名值；可选根→产品证书链）。
- 每个 `files[]` 条目：路径、明文大小、明文 SHA-256、密文套件、seed/nonce、
  tag、分块参数、压缩算法；每个 `assets[]` 条目：资源 ID、引用路径、大小、
  SHA-256、资源 profile/版本、解锁所需密钥上下文**引用**（不是密钥值）。
- 未知的关键字段/非法组合必须报错；未知可选字段按 `flags` 忽略。
- 规范化规则：写入端与验证端对同一逻辑清单必须产生**逐字节相同**的清单
  字节；任何非规范编码（乱序、非最短长度编码、重复字段）一律拒绝。

### 7.4 Payload（草案）

- 沿用 v2 的 PRF 流加密 + encrypt-then-MAC 思路，按条目记录
  `cipher_suite`、`nonce`/`seed`、`tag`、`chunk_size`/`compress` 等属性；
  分块与压缩是条目属性而非新容器格式。
- 每个文件条目的密文块按清单顺序连续存放，偏移由清单中的长度前缀唯一确定。

### 7.5 Signature（`APEXSIG2`，草案）

```
"APEXSIG2\n"    9B 魔数
u8[16]          kid = SHA256(公钥原始 32B) 的前 16 字节（32 位小写 hex 的原始值）
u8[32]          Ed25519 公钥
u8[64]          Ed25519 签名
[证书链]        可选：根密钥签名的产品密钥证书（长度前缀）
```

- **签名范围**：`SHA-256( "APEXSIG2|v3|" ‖ Header 关键字段 ‖ 规范化清单 ‖
  清单摘要 ‖ 文件摘要 )`；禁止只签 Payload 不签 `policy`/`license`/`assets`
  引用。文件内容通过清单中的 SHA-256/tag 间接覆盖。
- 验证规则：按 `kid` 在信任环选钥（见 `docs/KEY_MANAGEMENT.md`）；
  `revoked` 直接拒绝；`retired` 仅接受 `not_after` 之前签发的产物；未带
  `kid` 的旧格式（v1/v2 + APEXSIG1）走旧逻辑并给兼容提示。
- 严格模式矩阵（目标）：

| 命令 | 未签名 | 已签名但验签失败 | 未知 `kid` | 低于策略下限 |
|---|---|---|---|---|
| `apebox run` / 自解压 | 拒绝 | 拒绝 | 拒绝（除非显式导入信任） | 拒绝 |
| `apebox verify`（默认） | 拒绝 | 拒绝 | 拒绝 | 拒绝 |
| `apebox verify --advisory` | 告警，退出码 0 | 拒绝 | 拒绝 | 告警/按策略 |
| `apebox info` | 显示未签名 | 显示失败原因，不执行 | 显示未知 | 显示 |
| `apebox extract`（开发诊断） | 告警 | 拒绝 | 拒绝 | 告警 |

- `--allow-unsigned` 仅保留为测试/开发隐藏开关：不出现在默认帮助、自解压
  exe 永不接受、打印醒目告警并写入运行审计；`apelock deliver` 默认签名，
  缺签名密钥时失败而非降级为未签名产物。

### 7.6 兼容、降级与重放边界（草案）

- 读端：v1/v2/v3 全部可读；v1/v2 在严格策略下可按下限拒绝。
- 防降级：清单内 `policy.min_version`、验证端受信任下限（嵌入/信任配置）、
  许可证 `min_abx_version` 三者取最大值；低于下限的 v1/v2/v3 容器拒绝。
- 可选：许可证 v4 绑定 `container_id`/`build_id`，防止旧版已签名包配新
  许可证重放。
- 诚实边界：纯离线场景无法彻底阻止「旧版合法签名包重放」；通过许可证
  绑定、受信任下限随版本更新、在线吊销/短期票据提高门槛，不宣称离线
  绝对防回滚。

### 7.7 原待定稿项（已于 §7.8 全部定稿）

1. 字段编号/长度与规范化清单的完整字节布局 → §7.8.1 / §7.8.2；
2. `APEXSIG2` 是否内嵌于容器尾部还是继续独立 trailer（或两者兼容）→ §7.8.4；
3. `suite_id` 扩展注册表与分块/压缩条目的精确编码 → §7.8.3；
4. 证书链编码与信任环格式（与 `docs/KEY_MANAGEMENT.md` 对齐）→ §7.8.5；
5. `tests/fixtures/abx_v3_vectors.json` 测试向量（Rust/Python 共用）→ §7.8.6。

### 7.8 S4.1 定稿决议（冻结，改动需升 minor 版本）

> 本节是 v3 的**规范性补充**，与 §7.1–7.6 一起构成完整规范；冲突时以本节为准。
> 所有整数大端；长度前缀统一 `u32 BE`。参考实现 `apelock/abx_v3.py` 与向量
> `tests/fixtures/abx_v3_vectors.json` 是本节字节布局的黄金来源。

#### 7.8.1 Header 精确布局（固定 72 字节）

§7.2 的字段按下列 offset 连续排列，中间无填充：

```
offset  size  字段
0       8      magic = "APEBOX3\n"
8       1      major = 3
9       1      minor = 0
10      2      flags u16 BE（bit0 encrypted / bit1 signed / bit2 has_assets；其余必须为 0）
12      4      suite_id u32 BE（见 §7.8.3）
16      4      header_ext_len u32 BE（当前必须为 0；非 0 时其后跟扩展区，读端跳过）
20      16     container_id u8[16]（OS CSPRNG）
36      8      created_at i64 BE（Unix 秒 UTC）
44      16     signer_kid u8[16]（= kid 原始 16B；未签名全 0）
60      4      manifest_len u32 BE
64      8      payload_len u64 BE
```
- Header 之后（offset 72）依次是 `header_ext_len` 字节扩展区（当前 0）、
  `manifest_len` 字节清单、`payload_len` 字节 Payload、可选 APEXSIG2 块。
- `flags.bit0`（encrypted）为 0 时，suite_id 必须为 0 且 Payload 为明文；
  为 1 时 suite_id 必须是已注册套件。
- `flags.bit1`（signed）为 1 时必须有 APEXSIG2 且 `signer_kid` 非全 0；
  为 0 时不得出现 APEXSIG2（否则视为非规范编码，拒绝）。

#### 7.8.2 Manifest TLV 编码（确定性）

清单是**单一 TLV 序列**，字段顺序固定，不得重排/重复/省略必填项：

```
TLV = tag:u16 BE ‖ len:u32 BE ‖ value:u8[len]
```
标签表（tag 即字段编号，冻结）：

| tag | 字段 | value 编码 |
|---|---|---|
| 0x0001 | format_version | u32 BE（=3） |
| 0x0002 | container_id | u8[16]（须等于 Header.container_id，否则拒绝） |
| 0x0003 | build_id | u8[16]（16 位小写 hex 的原始字节） |
| 0x0004 | created_at | i64 BE（须等于 Header.created_at） |
| 0x0005 | entry | UTF-8 路径 + u8 启动类型（1=python,2=native,3=self）+ TLV 字符串数组 `default_args` |
| 0x0006 | runtime | u8 目标 OS（1=win,2=linux,3=mac）+ u8 arch（1=x64,2=arm64）+ u16 BE py_abi_min + u16 BE py_abi_max + TLV 字符串 `runtime_pack_id` + u8[32] runtime_pack_sha256 |
| 0x0007 | files | 数组：每项 `file_entry`（见下） |
| 0x0008 | assets | 数组：每项 `asset_entry`（见下） |
| 0x0009 | license | UTF-8 产品名 + TLV 字符串 `license_id`（可空）+ u8 绑定策略位 + u64 BE 功能位 + u32 BE `min_abx_version` |
| 0x000A | policy | u8 `require_signature` + u8 `allow_unsigned`（必须 0）+ u32 BE `min_version` + u32 BE `epoch` + u8 运行期防护位 |
| 0x000B | signature | 见 §7.8.5（可空；须与 APEXSIG2 一致） |

`file_entry`（顺序固定）：
```
UTF-8 路径 + u64 BE 明文大小 + u8[32] 明文 SHA-256 + u16 BE cipher_suite +
u8[32] seed + u8[16] nonce + u8[32] tag + u32 BE chunk_size（0=不分块）+
u8 compress（0=none,1=zlib）+ u64 BE 密文长度
```
`asset_entry`（顺序固定）：
```
UTF-8 资源 ID + UTF-8 引用路径 + u64 BE 大小 + u8[32] SHA-256 +
u8 profile（1=desktop-py,2=apebox-rust,3=k230）+ u16 BE 资源版本 +
TLV 字符串 `key_context_ref`（密钥上下文引用，禁止内联密钥值）
```
- 字符串数组编码：`u32 BE 元素个数` + 每个元素 `u32 BE len + bytes`。
- 空的可选字符串用 `len=0`；不得省略 tag（除 §7.8.1 明确允许的可空 signature）。
- 未知 **必填** tag 或重复 tag → 拒绝；未知**可选** tag（tag ≥ 0x0100）→ 按 `len` 跳过。
- 规范化：写入端与验证端对同一逻辑清单必须逐字节相同；向量文件锁定一组规范字节。

#### 7.8.3 suite_id 注册表与压缩编码

| suite_id | 名称 | 内容加密 | 认证 |
|---|---|---|---|
| 0 | PLAIN | 无 | 仅清单 SHA-256（flags.encrypted=0 时） |
| 1 | PRF-SHA256-CTR | `ks=SHA256(key‖nonce‖counter_be64)` 逐块 XOR，`key=SHA256(seed‖nonce‖ctx)` | `tag=HMAC-SHA256(key, ct)` |
| 2 | （保留）AES-256-GCM | 需运行端 cryptography | AES-GCM tag |

- `ctx` 沿用 §1 的 `build_ctx()` 公式，保证与 v2 派生一致。
- 分块：`chunk_size` 为 0 表示整文件单块；非 0 时按 `chunk_size` 切分，
  每块独立 counter 从 0 递增，tag 覆盖**整文件密文拼接**（不是每块单独 tag）。
- 压缩：`compress=1` 时先 zlib 压缩明文（level 6，确定性），再加密；
  明文大小字段记录**压缩前**大小，密文长度记录压缩后加密长度；解压在解密后。

#### 7.8.4 APEXSIG2 定位（决议：内嵌为主 + 外部 trailer 兼容）

- **写端**：v3 只把 APEXSIG2 块**内嵌**在 Payload 之后（容器最末尾），
  块自身带魔数与长度前缀，读端从尾部识别。
- **读端**：先检查尾部是否为 APEXSIG2（魔数 `APEXSIG2\n`）；若否，再检查
  是否为旧 APEXSIG1 trailer（9B 魔数 + 105B 固定长）并幂等剥离；两者皆无
  视为未签名。两种签名块不能同时出现（出现即拒绝）。
- APEXSIG2 块布局（内嵌，长度固定 9+16+32+64+变长证书链）：
```
"APEXSIG2\n"   9B
u8[16]          kid（= signer_kid 原始 16B，须等于 Header.signer_kid）
u8[32]          Ed25519 公钥
u8[64]          Ed25519 签名
u32 BE          cert_chain_len（0=无证书链）
u8[cert_chain_len]  证书链（见 §7.8.5）
```
- 签名范围（冻结）：`SHA-256( "APEXSIG2|v3|" ‖ Header[0..60] ‖
  规范化 Manifest 字节 ‖ APEXSIG2.kid )`，对摘要做 Ed25519 签名。
  Header 只签到 offset 60（不含 manifest_len/payload_len，避免自引用；
  这两个长度由清单与容器边界间接校验）。
- 注意：签名覆盖整个清单（含 `license`/`policy`/`assets` 引用），
  任何对策略/绑定/资源引用的改动都会使验签失败。

#### 7.8.5 kid、证书链与信任环编码

- `kid = SHA256(Ed25519 公钥原始 32B)` 的**前 16 字节**（等价 32 位小写 hex
  的原始值；历史措辞 `hex(...)[:16]` 有 8/16 字节歧义，S4.1 定稿统一为
  前 16 字节，与 `u8[16]` 字段一致）。证书链中的 `kid_parent` 同此规则。
  与 `docs/KEY_MANAGEMENT.md` §5.1 一致（该节同步修正）。
- 证书链（第一版可选，默认 `cert_chain_len=0`）：每条证书
  `u16 BE len + bytes`，内容为 `kid_parent(16B) ‖ child_pubkey(32B) ‖
  Ed25519 签名(64B)`，按「根 → 产品」顺序排列；信任环校验时逐级验签。
- 信任环格式与 `docs/KEY_MANAGEMENT.md` §5.2 完全一致：`trust/<kid>.pub`
  + `retired.txt` + `krl.txt/.sig`；运行配置只含公钥引用，禁止私钥字段。
- 仅实现扁平信任环（active/retired/revoked 三态）；根→产品证书链为
  第二阶段可选能力，读端遇到非 0 证书链但尚未实现校验时按策略拒绝或
  告警（默认拒绝，测试开关可放行）。

#### 7.8.6 测试向量与参考实现

- 黄金参考实现：`apelock/abx_v3.py`（纯标准库，生成 + 解析 + 验签范围计算）。
- 跨语言向量：`tests/fixtures/abx_v3_vectors.json`，含：
  - 固定测试密钥对（RFC 8032 test 1 公知向量，非真实密钥）；
  - 一组最小合法 v3 容器的逐段 hex（Header / Manifest / Payload / APEXSIG2）；
  - `kid` 派生、签名摘要、签名的 hex；
  - 负向向量（篡改 policy / 未知 kid / 版本低于 min_version / 非规范编码）。
- Rust（`container_v3.rs` / `sig_trailer`）与 Python 必须对该向量产出与
  验证结果逐字节一致；向量变更需升 minor 版本并同步两端。
- 向量自检：`tests/test_abx_v3_vectors.py` 用参考实现重算并断言与向量一致，
  覆盖正向解析与全部负向用例。

---

### 7.9 许可证 v4（LIC4，S6 定稿）

独立域分隔魔数 `APELOCK-LIC4\n`（与 LIC2/LIC3 互不兼容，旧验证端会拒绝）。
文本行格式（UTF-8），首行注释 `# ApeLock License v4`；解析跳过空行、
`#` 开头行与不含 `=` 的行。**12 个固定字段按冻结顺序写入**（`key=value`）：

| # | 字段 | 说明 |
|---|---|---|
| 1 | `format` | 固定 `4` |
| 2 | `product` | 产品名 |
| 3 | `license_id` | 吊销/续期追踪 ID（可空） |
| 4 | `not_before` | 生效日期 `YYYY-MM-DD`（可空=立即） |
| 5 | `expiry` | 有效期 `YYYY-MM-DD`（可空=永久） |
| 6 | `machine_fp` | 机器指纹，可逗号分隔多机（可空=不绑机） |
| 7 | `features` | 功能位（可空） |
| 8 | `notes` | 备注（可空） |
| 9 | `issued` | 签发日期 `YYYY-MM-DD` |
| 10 | `kid` | 32 位小写 hex（= `SHA256(签名公钥原始 32B)` 前 16 字节的 hex） |
| 11 | `min_abx_version` | 十进制 u32 最低 ABX 版本；空=0；默认 `196608`（0x030000，ABX 3.0） |
| 12 | `container_binding` | 可空；`<container_id_hex>:<build_id_hex>`，两段各 32 位小写 hex，至少一段非空 |

- 可选授权信封（与 v3 同语义）：`wrap` 非空时追加 `wrap_sig=1` 与
  `wrap=<base64>` 两行；两者作为 wrap_sig 块参与签名。
- 末行 `signature=<base64(64B Ed25519)>`。
- 规范签名消息（逐字节）：
  `"APELOCK-LIC4\n"` + 12 行 `key=value\n`（固定顺序，空字段也写空值行）
  + 若 `wrap_sig=1`：`"wrap_sig=1\nwrap=<wrap>\n"`。
- 验证语义（LIC4 验证器必须全部执行）：
  1. 仅 `format=4` 走 LIC4；`format=3` / `format=2`（或无 format）继续按
     v3/v2 旧规范验证（v3 旧证不得拒绝）；
  2. Ed25519 验签（单钥部署用嵌入选定公钥；信任环部署按 `kid` 选公钥）；
  3. `kid` 必须为 32 位小写 hex 且等于被选公钥派生的 kid；
  4. `min_abx_version` 若非空必须为十进制非负整数；有 ABX 上下文的验证器
     在运行端版本号小于该值时拒绝，无上下文的验证器仅做格式校验；
  5. `container_binding` 非空须合法；有容器上下文的验证器（ApeBox
     verify/run）按段比较、不匹配即拒绝；无上下文的验证器仅做格式校验；
  6. 门禁（not_before / expiry / product / machine_fp / license_id 吊销）
     与 v3 相同。
- 字段值不得含换行；签发端对空 `expiry`/`machine_fp`/`license_id` 保持
  原有警告行为。
- 默认切换（D4）：S6.3 起默认签发 `format=4`（`_LIC_VERSION = 4`，CLI 默认
  `--lic-version 4`）；`--lic-version 3`（或 `sign_license(..., version=3)`）保留
  回退；旧 v3/v2 证继续可验。

### 7.10 签名密钥吊销清单（KRL v1，S6 定稿）

行文本格式（UTF-8；单文件 `krl.txt`）：

```
# ApeLock KRL v1
epoch=<非负整数>
issued_at=<YYYY-MM-DD>
key=<kid32hex> effective_at=<YYYY-MM-DD> reason=<token>
...
signature=<base64(64B Ed25519)>
```

- 解析：跳过空行与 `#` 注释；`epoch` / `issued_at` / `signature` 各必填一次；
  `key` 行 0..N 条；未知字段、重复字段、非 `YYYY-MM-DD` 日期、
  reason 非 `[A-Za-z0-9._-]+` 一律拒绝。
- 规范化：`key` 行必须按 `kid` 的 32 位小写 hex 字典序**严格升序**且不重复
  （乱序/重复即拒绝）。
- 规范签名消息：
  `"APELOCK-KRL1\n" + "epoch=<n>\nissued_at=<YYYY-MM-DD>\n" +
  逐条 "key=<kid> effective_at=<YYYY-MM-DD> reason=<reason>\n"`（kid 升序）。
- 签名密钥为**离线根密钥**（与许可证/容器签名密钥分离）。
- 验证语义：
  1. 根公钥（32B 原始 Ed25519）验签失败即拒绝；
  2. `epoch` 单调不回退：本地状态文件（`APELOCK_KRL_STATE` 或
     `~/.apelock/krl_epoch.state`）记录上次最大 epoch，当前更小即拒绝；
  3. 生效规则：`effective_at <= 当日` 的条目生效；未到期条目不拒绝；
  4. 吊销判定：取被吊销对象的签名公钥派生 kid（LIC4 取 `kid` 字段；ABX v3
     取 APEXSIG2/Header kid），命中已生效 KRL → 拒绝；
  5. 高安全策略 `require_krl=true` 时缺 KRL 即拒绝。
- 信任环目录：`<trust_dir>/<kid32hex>.pub`（32B 原始公钥，文件名必须等于
  内容派生 kid，不一致即拒绝加载整个目录）；`<trust_dir>/retired.txt`
  （每行 `<kid> <not_after YYYY-MM-DD>`，retired 密钥仅接受 `issued <=
  not_after` 的产物）。KRL 与根公钥不在信任目录内，由调用方显式传入。
- 跨语言向量：`tests/fixtures/lic4_vectors.json`（由
  `scripts/gen_lic4_vectors.py` 生成；含 `positive`/`negative`/`krl`/
  `krl_negative` 四组）；Python 黄金实现 `apelock/license.py`（LIC4）与
  `apelock/krl.py`（KRL/信任环）；Rust 常量 `license_v4_vectors.rs`。向量
  变更需升 minor 版本并同步所有验证实现。
- 验证实现支持矩阵（S6.2）：LIC4 验签 7 处全部支持（`license.py`、
  `licgate.py` Java/C# 模板、`packer.py` / `native.py` 内嵌门禁、
  `runtime_src/apelockrt.c`、`apebox-core/src/license.rs`、
  `mcu/apelock_mcu.py`）；KRL + 信任环完整校验在 Python（`apelock/krl.py`）
  与 Rust（`apebox-core/src/krl.rs` + CLI `--krl/--krl-pubkey/--require-krl`）实现，
  其余 5 处验证器仅做 LIC4 验签。Python CLI `apelock license verify` 与 ApeBox
  `license verify` 均支持 `--krl/--krl-pubkey/--require-krl`。
