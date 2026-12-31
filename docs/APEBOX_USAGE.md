# ApeBox 使用手册（V2 / 1.0）

> ApeBox 是 ApeLock 的 **Rust 用户态壳线**（`apebox-core` 零第三方 crate，
> 离线可编译）：为 apelock 交付物提供原生容器、许可证验签、受控运行与运行期加固。
> 与 apelock 共享同一信任根——同一把 Ed25519 密钥、同一份 `.lic`、
> 同一指纹公式、同一 ctx 派生。
>
> 定位与 Virbox 的关系见 [COMPARISON_APEBOX_VIRBOX.md](COMPARISON_APEBOX_VIRBOX.md)；
> V1→V2 命令/配置/产物迁移与回滚开关见 [MIGRATION_GUIDE.md](MIGRATION_GUIDE.md)；
> 桌面端使用见 [USAGE.md](USAGE.md)。
>
> **口径单一真源**：对外命令面以 `apebox/crates/apebox-cli/src/main.rs` 的
> `PUBLIC_COMMANDS` / `LEGACY_COMMANDS` 为准；`apebox --help` 打印的用法摘要
> 与之一致。

## 目录

- [一、安装与环境自检](#一安装与环境自检)
- [二、命令体系（对外 5 条）](#二命令体系对外-5-条)
- [三、10 分钟上手（与 apelock 产线对接）](#三十-分钟上手与-apelock-产线对接)
- [四、零配置运行](#四零配置运行)
- [五、许可证 v4、信任环与 KRL](#五许可证-v4信任环与-krl)
- [六、资源随容器交付](#六资源随容器交付)
- [七、运行期加固与性能追踪](#七运行期加固与性能追踪)
- [八、高安全：在线票据门禁](#八高安全在线票据门禁)
- [九、隐藏兼容命令（V1 脚本参考）](#九隐藏兼容命令v1-脚本参考)
- [十、诚实边界](#十诚实边界)
- [十一、与 apelock 的协作全景](#十一与-apelock-的协作全景)

## 一、安装与环境自检

```bat
:: 源码构建（需 Rust 1.75+，零第三方 crate，离线可编译）
cd apebox
cargo build --release
:: 产物: apebox/target/release/apebox(.exe)

:: 加入 PATH 或设 APEBOX_BIN（webui / 打包中心调用时用）
set PATH=%CD%\apebox\target\release;%PATH%

apebox --version
apebox --help        :: 打印核心命令与参数摘要，正常退出
apebox doctor
apebox doctor --harden   :: 实测本平台附加前加固
```

`--help` / `-h` / `help` 打印用法并正常退出；无参数同样打印用法；未知子命令
打印用法后以退出码 1 结束（源码 `dispatch` 定义）。

## 二、命令体系（对外 5 条）

V2 对外只暴露 5 条命令；旧命令（`pack`/`extract`/`assets`/`runtime`/`sign`/
`verify-sign`/`verify-self`/`fingerprint`/`fingerprint-parts`/`guard`）仍在
`dispatch` 中保留兼容，但不出现在帮助里，见 §九。

| 子命令 | 用途 | 关键参数 |
|---|---|---|
| `run BUNDLE` | 验容器+证 → 反调试 → 临时目录提取 → 运行 → 擦除 | `--config FILE`、`--python PATH`、`--license FILE --pubkey FILE`、`--trust-dir DIR` / `--trust-kid HEX`、`--krl FILE --krl-pubkey FILE [--require-krl]`、`--revoke-file TXT`、`--rasp-interval MS`、`--guard=auto\|require\|off`、`--audit-file PATH`、`--asset A.ape`、`--trace FILE`、`--ticket-url URL --ticket-prd NAME`、`--no-anti-debug` |
| `verify BUNDLE` | 容器校验 + `.lic` 验签门禁 | `--strict\|--advisory`、`--license/--pubkey/--pubkey-hex/--product`、`--trust-dir` / `--trust-kid`、`--krl/--krl-pubkey/--require-krl`、`--revoke-file TXT`、`--trace FILE` |
| `info BUNDLE` / `info --device` | 容器清单摘要 / 机器指纹 | `--device` 输出与本机 `apelock fingerprint` 逐字节一致；`--device-parts` 拆分指纹分量 |
| `license verify LIC` | 单独验签 apelock 许可证（LIC2/LIC3/LIC4） | `--pubkey FILE [--product NAME]`、`--krl/--krl-pubkey/--require-krl` |
| `doctor` | 环境自检与加固检测 | `--harden`（实测本平台附加前加固） |

容器验签公钥：`--pubkey`（64 位 hex 或公钥文件）或环境变量 `APEBOX_VERIFY_PUBKEY`；
ABX v3 信任环用 `--trust-kid HEX` / `--trust-dir DIR`（`*.pub` 为 32B 原始公钥）。
`run` 与自解压 exe 为 **fail-closed**：容器必须带合法 APEXSIG1/APEXSIG2 签名，
`--allow-unsigned` 仅限受控测试。

## 三、10 分钟上手（与 apelock 产线对接）

```bat
:: ① apelock 侧生成密钥 / 签发许可证 / 保护代码（V2 命令；旧别名仍可用）
apelock license keygen -d keys
apelock license issue --key keys/private.pem --product demo ^
    --expiry 2030-01-01 --license-id L-001 -o demo.lic
apelock protect app.py -o app_locked.py --level L3 --license keys/public.pem --product demo
apelock asset pack res -o models.ape --code-seed @app_seed.bin --target desktop

:: ② 打包交付目录（容器写端；由隐藏兼容命令 pack 或打包中心调用）
apebox pack dist -o bundle.abx --entry app_locked.py --encrypt ^
    --bind <客户指纹> --outer-key-env APEBOX_OUTER_KEY --code-seed @app_seed.bin

:: ③ 校验（许可证自动发现：bundle.abx 旁的 .lic）
apebox verify bundle.abx --pubkey keys/public.pem --product demo --strict

:: ④ 受控运行（写入审计哈希链）
apebox run bundle.abx --python python --license demo.lic ^
    --pubkey keys/public.pem --audit-file run_audit.jsonl
```

> `apebox pack` 是隐藏兼容命令（打包中心与历史脚本依赖）；V2 对外接口以 §二
> 的 5 条命令为准。`apelock deliver` / 打包中心可自动调用 ApeBox 完成打包。

## 四、零配置运行

客户端只需一份 `customer.toml`，命令行不再重复传 `--bind` / `--outer-key-env` /
`--code-seed` / `--pubkey` / `--license`：

```toml
[runtime]
python = "python"
[license]
path = "app.abx.lic"
product = "MyVisionApp"
[secrets]
outer_key = "env:APEBOX_OUTER_KEY"
bind = "auto"
code_seed = "manifest"
[security]
rasp_interval_ms = 2000
anti_debug = true
strict_signature = true
[keys]
trusted = "keys/public.pub"
```

```bat
apebox run app.abx --config customer.toml
```

- 密钥项只接受 `env:` / `file:` / `keyring:` / `kms:` 引用；配置中出现私钥
  材料或 `strict_signature=false` / `allow_unsigned` 等放宽项一律拒绝。
- `verify` 用 `--strict` / `--advisory` 显式选择签名门禁强度；`run` 始终 fail-closed。

## 五、许可证 v4、信任环与 KRL

默认签发 **LIC4**（apelock 侧 `license issue` 默认 `format=4`，带 `kid` /
`min_abx_version` / `container_binding`；`--lic-version 3` 回退 v3）。
ApeBox `license verify` / `verify` / `run` 兼容验 LIC2/LIC3/LIC4。

| 能力 | apelock 签发侧 | ApeBox 验证侧 |
|---|---|---|
| 许可证 v4（默认） | `license issue` 默认 `format=4` | `license verify` / `verify` / `run` 兼容验 LIC2/3/4 |
| v4 `kid` 自校验 | 签发时由签名公钥派生 `kid` 写入证内 | `license verify` 校验 `kid` 与公钥一致 |
| ABX v3 信任环 | `APELOCK_ABX_V3=1` 交付走 v3 写端（默认关闭，灰度） | `--trust-dir DIR`（`<kid>.pub`）或 `--trust-kid HEX` |
| KRL 吊销 | `apelock/krl.py` / `scripts/key_rotation_drill.py` | `--krl FILE --krl-pubkey FILE`；`--require-krl` 缺 KRL 即拒 |
| 许可证 ID 吊销 | `license ops revoke` / 吊销表 | `--revoke-file TXT`：每行一个 `license_id`，`#` 注释 |

```bat
:: 用 KRL 吊销某个签名密钥（按当日判断 effective_at）
apebox verify bundle.abx --pubkey keys/public.pem --product demo ^
    --trust-dir trust --krl krl.txt --krl-pubkey root.pub --require-krl
```

- 未到 `effective_at` 的吊销不生效；epoch 回退（相对 `APELOCK_KRL_STATE` 或
  `~/.apelock/krl_epoch.state`）直接拒绝。
- LIC4 带 `container_binding` 时，`verify` / `run` 校验容器 ID 与构建 ID 匹配；
  `min_abx_version` 高于当前容器版本即拒绝。
- `run` 支持 `--build-id` 显式指定构建 ID 参与匹配。

## 六、资源随容器交付

```bat
:: 资源容器用 apelock asset pack 生成（旧 assets pack 仍可用）
apelock asset pack res -o models.ape --target desktop

:: 随容器解锁进同一受控目录，运行结束一并擦除
apebox run bundle.abx --python python --asset models.ape --config customer.toml

:: 单独解锁 / 查看清单（隐藏兼容命令，继续可用）
apebox assets unlock models.ape --name model.onnx -o model.onnx
apebox assets list models.ape
```

ApeBox 支持 `APEASSET1/2/3`（`assets unlock` 与 `run --asset`），并在
`assets list` 打印协议版本、profile 与能力位；逻辑协议与目标 profile 见
[ASSET_PROTOCOL.md](ASSET_PROTOCOL.md)。

## 七、运行期加固与性能追踪

### 7.1 运行期防护

```bat
apebox run bundle.abx --python python --pubkey keys/public.pem --license demo.lic ^
    --revoke-file revoked.txt --rasp-interval 2000 --trace run.json ^
    --audit-file audit.jsonl
```

- 受控临时目录按平台收紧权限（Unix 0700 / Windows 去继承 DACL）、写实例标记、
  启动时清扫上次强杀遗留。
- 入口进程独立进程组：Unix `PR_SET_PDEATHSIG`、Windows Job Object
  `KILL_ON_JOB_CLOSE`；父进程退出即终止子进程。
- `--rasp-interval MS`：周期复查容器、许可证、受控目录文件哈希与调试器；
  失败即终止子进程组并擦除。`--trace` 的 `fields.rasp_abort` 记录失败原因。
- `--audit-file PATH`：追加式审计哈希链（不改变授权判定结果）。
- `--no-anti-debug` 仅在受控测试关闭反调试；生产保持默认开启。
- 退出码分类：签名/许可证 3、完整性 4、调试器 5、指纹 7、到期 8、
  虚拟机 10、外部密钥 11、资源 12。

### 7.2 Windows 伴生内核守卫（可选，P9）

```bat
apebox guard status|install --sys ApeBoxGuard.sys|uninstall
apebox run bundle.abx --python python --guard=auto|require|off
```

- `ApeBoxGuard.sys` 是**可选独立签名组件**，不在核心依赖内；未安装时
  `--guard=auto` 自动跳过，`require` 直接拒绝。
- 只对已登记入口 PID 剥读/写/操作内存与线程句柄权限；管理员/内核/DMA
  不在防御范围（见 [CLAIMS.md](CLAIMS.md) C-18/X-14）。

### 7.3 壳层性能追踪

```bat
apebox verify bundle.abx --pubkey pub.pem --trace verify.json
apebox run bundle.abx --python python --pubkey pub.pem --trace run.json
```

`apelock webui` 内置 ApeBox 面板（`/api/apebox`），把 `--trace` 渲染成阶段耗时
条形图：容器签名、容器校验、许可证门禁、受控提取、资产解锁、入口子进程、
安全擦除，并显示最近 20 次均值。**边界**：这是壳层耗时，不包含被保护代码的
函数级 profile。

## 八、高安全：在线票据门禁

客户不可信时，本地 `revoke.txt` 可被篡改——真正的硬信任根在服务端。
高安全档（apelock 侧 `--level L5` / `--high-security`）禁用 `--outer-key` /
`--outer-key-file` 本地密钥文件分支，强制走短期票据：

```bat
:: 构建端（apelock）：强制 --outer-key-url + --ticket-pub
apelock protect app.py -o app_locked.py --level L5 ^
    --outer-key-url https://license.example.com/ticket ^
    --ticket-pub <64位hex> --license keys/public.pem --product demo

:: 运行端（ApeBox）：由容器/配置携带票据端点；断网/过期/指纹不符/产品不符/
:: sid 拉黑均 fail-closed。服务端票据设计见 HIGH_SECURITY_TICKET.md
```

设计、票据 TTL/nonce、服务端 revoke 与 fail-closed 语义见
[HIGH_SECURITY_TICKET.md](HIGH_SECURITY_TICKET.md) 与
[APEBOX_在线票据吊销修复设计.md](APEBOX_在线票据吊销修复设计.md)。

## 九、隐藏兼容命令（V1 脚本参考）

以下命令仍可调用但不属于 V2 对外接口、不显示在帮助中：

| 命令 | 用途 | 备注 |
|---|---|---|
| `pack DIR -o B.abx` | 打包 ABX 容器 | 写端，中心交付/历史脚本依赖 |
| `extract B.abx -o DIR` | 解包（unix 0600） | — |
| `fingerprint` / `fingerprint-parts` | 机器指纹 | 收敛为 `info --device` / `--device-parts` |
| `assets unlock/list` | 解锁/列出 `.ape` | 协议边界见 §六 |
| `runtime install\|fetch DIR\|FILE\|URL -d DIR [--sha256 HEX]` | 安装预编译 apelockrt | 离线可用，`fetch` 校验哈希 |
| `sign FILE [--pfx C.pfx]` | Authenticode 签名 | 需自备证书；密码走环境变量 |
| `verify-sign FILE` | WinVerifyTrust 验证 | 未签名/篡改/根不可信分码报告 |
| `verify-self` | 自解压 exe 尾部容器自检 | — |
| `guard status\|install\|uninstall` | Windows 伴生守卫管理 | 见 §7.2 |

## 十、诚实边界

1. 用户态壳：无内核驱动/内核级 RASP；已有用户态 RASP-lite（周期复检 + 失败终止），
   仍可被内核级工具绕过（设计边界）。
2. **apebox 不做代码变换**——代码抗逆向由 apelock（`--engine c` / `--vm` / `--dyn`）
   承担；apebox 管交付加密、授权验证与运行边界。
3. `.ape` 的 zlib 压缩条目（v1.11.4 起）已支持 Rust 解锁（内置纯 Rust inflate，
   RFC 1950/1951 完整实现）；v3 加密清单（v1.11.39 起）已支持 Rust 对等解密；
   v2/v3 的分块/随机访问能力位以 `assets list` 输出为准。
4. ABX v2 中 seed/nonce 为公开随机量，机密性由 ctx（指纹+外钥+种子）保证。
5. Ed25519 标量乘已常时化（double-and-add-always + 条件交换，RFC 8032
   向量与旧实现逐点差分）；其他域运算仍非完整常时化，见 [SECURITY.md](../SECURITY.md)。
6. KRL 完整校验在 Python/Rust 落地；Java/C# 门禁模板、内嵌门禁、C 运行时、
   MCU loader 仅做 LIC4 验签与 `kid` 一致性校验，不含信任环多钥选择。
7. macOS 反调试使用 sysctl `KERN_PROC_PID` 的 `P_TRACED` 位，零第三方依赖。

## 十一、与 apelock 的协作全景

```
apelock（构建端）                       apebox（交付/运行端）
──────────────                        ─────────────────
license keygen → public.pem   ─────▶   license verify / verify / run
license issue → .lic v4（默认）─────▶   LIC2/3/4 验签 + 门禁 + KRL 吊销
protect --engine c/--vm/--dyn ─────▶   pack（ABX v1/v2/v3）→ run / 自解压 exe
asset pack → .ape             ─────▶   assets unlock / run --asset
fingerprint / info --device   ─────▶   info --device（同公式，parity 锁定）
runtime build                 ─────▶   runtime install（隐藏兼容）
--level L5 + --outer-key-url  ─────▶   在线票据门禁（fail-closed）
```

统一迁移与回滚说明见 [MIGRATION_GUIDE.md](MIGRATION_GUIDE.md)。
