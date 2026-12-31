# ApeLock & ApeBox 完整使用说明

> 第一部分 ApeLock 由 argparse 定义自动生成（版本 1.11.92）；第二部分 ApeBox 是独立 Rust CLI（v1.0.0，手写参数解析），由 `apebox/crates/apebox-cli/src/main.rs` 静态整理。两者共享同一套 Ed25519 密钥 / .lic 许可证 / 机器指纹。

## 第一部分：ApeLock（Python CLI）

命令格式：`apelock <命令> [子命令] [参数]`。

全局参数：`--version`（版本号）、`--profile FILE`（性能采样）。

共 **136** 条命令（含子命令）、**996** 个参数定义（不含 `-h/--help` 与全局参数）。

## 命令索引

| 命令 | 说明 |
|---|---|
| `apelock project` | 项目管理：初始化 / 扫描分析 / 配置解释 / 迁移 |
| `apelock protect` | 代码保护：文件 / 目录 / 目标维度与保护后处理 |
| `apelock build` | v1.11.21：分阶段构建（读 apelock.yaml → lock；对标 PyArmor 9.1 env/build 工作流）；重构 S3.2 起为统一入口：apelock.toml v2 项目走新流程，--staged 显式走旧分阶段行为 |
| `apelock license` | 许可证全生命周期：无云激活 / 软许可策略 / 硬件锁 / 私有化授权中心 / APM 运营闭环 |
| `apelock asset` | 资源保护：打包 / 校验 / 解包 / 密钥 / 水印 |
| `apelock runtime` | 运行时：构建 / 多平台组装 / 自检 |
| `apelock deliver` | 一键交付向导：genkeys → 签发 → lock → .lic → runtime（自动剔除 salt.bin）→ smoke → 交付清单 |
| `apelock doctor` | 环境自检：Python 版本、C 运行时 ABI、可选工具 |
| `apelock packplan` | (legacy) 零门槛打包规划：依赖扫描 + Nuitka 参数 + 构建脚本生成 |
| `apelock easy-pack` | (legacy) 零门槛一键打包：扫描→参数→Nuitka 编译→冒烟（--dry-run 只出计划） |
| `apelock vm-coverage` | (legacy) 报告各函数 VM 归属（C-VM/Py-VM/回退） |
| `apelock init` | (legacy) 生成 apelock.toml 保护清单模板 |
| `apelock config` | (legacy) 查看生效的保护清单（全局 + 项目） |
| `apelock deliver-check` | (legacy) 交付目录配套核对（产物/许可证/运行时/资源） |
| `apelock trace-html` | (legacy) trace 日志 → 单页 HTML 报告（变换统计/VM 归属/排除项） |
| `apelock watermark` | (legacy) AI 水印 embed/detect（float32/image/ids） |
| `apelock ops` | (legacy) 授权运营台 MVP：issue/list/revoke/check |
| `apelock mcu` | (legacy) MCU/嵌入式目标（K230/CanMV MicroPython）：源码级混淆 + PRF 加密 + uid 一机一码（授权信封）+ 资产绑定；运行端为纯 MicroPython 的 apelock_mcu.py |
| `apelock lock` | (legacy) 推荐组合一键（rt c + strings + flatten + dyn strict + private + anti-dump [+ license/asset-seed]）；--hard 加固档追加 vm/assert-call/proc-mitigation；--level L1..L5 安全等级快速预设 |
| `apelock pack` | (legacy) 混淆单个源码文件（.py/.java/.cs） |
| `apelock package` | (legacy) 一步打包：混淆后交给 PyInstaller / Nuitka / 原生启动器 / wheel |
| `apelock ds` | (ext) Java 动态解密架构 spike（实验，非生产加固） |
| `apelock dir` | (legacy) 批量混淆目录（可混合 Python/Java/C#） |
| `apelock genkeys` | (legacy) 生成 Ed25519 密钥对（需 cryptography） |
| `apelock manifest` | (legacy) 构建清单签名/校验（apelock_manifest.json） |
| `apelock sign` | (legacy) 签发许可证 .lic（需 cryptography） |
| `apelock sign-exe` | (legacy) Authenticode 代码签名（signtool/osslsigncode；CI secrets） |
| `apelock licserver` | (legacy) License Server（吊销/清单/Token 认证/限流/宽限可配；默认 127.0.0.1，生产挂 HTTPS 反代） |
| `apelock runtime-pack` | (legacy) v1.11.21：多 Python/平台运行时组装（对标 gen runtime；多 ABI 共存一目录） |
| `apelock env` | (legacy) v1.11.21：构建环境摘要（doctor 轻量版，CI 友好） |
| `apelock kms` | (legacy) v1.11.25：KMS 后端连通性测试（file/env/http/vault） |
| `apelock webui` | (ext) 启动本地 WebUI（构建/签发/doctor，127.0.0.1） |
| `apelock center` | (ext) 打包分发中心 HTTP API（提交构建/签发/吊销/下载；复用 MCP 工具实现） |
| `apelock fingerprint` | (legacy) 打印本机机器指纹 |
| `apelock native` | (legacy) 用 Nuitka 把「门禁 + 用户脚本」编译为原生可执行文件（P0） |
| `apelock rust-rt` | (legacy) Rust 运行时工具（MIT）：自检 / fail-closed 校验运行时目录 |
| `apelock gui` | (ext) 启动极简 Tkinter 图形界面 |
| `apelock build-runtime` | (legacy) 编译 C 运行时（生成 apelock_runtime/ 包） |
| `apelock list-platforms` | (legacy) 列出可识别的 --platform 标准名（PyArmor os.arch 写法） |
| `apelock smoke` | (legacy) 产物冒烟：真正启动产物并判定（GUI offscreen / CLI 退出码） |
| `apelock quickstart` | (legacy) 交互式上手向导：回答 3 个问题，产出可复制的交付命令 |
| `apelock licgate` | (legacy) 生成 Java/C# 可编译的 .lic 许可证门禁源码（验签+绑定） |
| `apelock harden` | (legacy) Java/C# 编译后加固：ProGuard/R8/ConfuserEx 配置与调用 |
| `apelock bcprotect` | (legacy) Java/.NET 字节码级外接加固（Virbox CLI 计划/校验/证据） |
| `apelock merge` | (legacy) 把多个构建端（不同 CPython minor）的 pack/dir 产物收纳成可分发目录树 release/pyXY/...，并可选生成 run.py 分派器（只收纳，不解除同 minor 限制；rft-only 产物进 any/） |
| `apelock assets` | (legacy) APE-Asset 资源容器：打包/校验图像、模型、数据文件（与许可证同信任根，逐文件加密+完整性校验） |
| `apelock service` | Service Host：start / status / stop / call / events / methods |
| `apelock desktop` | 桌面 Packaging Center 工作区：start / status / stop（本地 Web 视图，经 Service Host） |
| `apelock ide` | IDE 插件（VS Code / PyCharm）：generate / build / info |

## 参数详解

### `apelock project`

项目管理：初始化 / 扫描分析 / 配置解释 / 迁移

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--advanced` | 与 --help 连用：显示高级参数（骨架阶段同基础层） | `False` |
| `--all` | 与 --help 连用：显示全部参数（含专家级） | `False` |

##### `project init`

生成 apelock.toml v2 模板

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--advanced` | 与 --help 连用：显示高级参数（骨架阶段同基础层） | `False` |
| `--all` | 与 --help 连用：显示全部参数（含专家级） | `False` |
| `DIR` *(位置参数)* | — | — |
| `--force` | — | `False` |
| `--wizard` | 交互式向导（旧 quickstart） | `False` |

##### `project scan`

依赖扫描与打包规划

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--advanced` | 与 --help 连用：显示高级参数（骨架阶段同基础层） | `False` |
| `--all` | 与 --help 连用：显示全部参数（含专家级） | `False` |
| `DIR` *(位置参数)* | — | — |
| `--json` | — | `False` |
| `--write` | 写回建议配置（默认只输出，不修改项目） | `False` |

##### `project config`

查看生效配置与来源

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--advanced` | 与 --help 连用：显示高级参数（骨架阶段同基础层） | `False` |
| `--all` | 与 --help 连用：显示全部参数（含专家级） | `False` |
| `--explain` | 逐键输出生效值 + 来源 + 被覆盖值 | `False` |
| `--json` | — | `False` |
| `--config` | 显式指定 apelock.toml（缺省向上查找） | `""` |
| `--profile` | 配置档（[profiles.NAME]） | `""` |
| `--set` | 命令行覆盖（最高优先级，可重复） | `[]` |

##### `project migrate`

旧配置迁移为 v2

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--advanced` | 与 --help 连用：显示高级参数（骨架阶段同基础层） | `False` |
| `--all` | 与 --help 连用：显示全部参数（含专家级） | `False` |
| `DIR` *(位置参数)* | — | — |
| `--accept-hooks` | 显式启用 apelock.json 中的 hooks/plugins | `False` |
| `--dry-run` | 只打印生成的 TOML，不写文件 | `False` |

### `apelock protect`

代码保护：文件 / 目录 / 目标维度与保护后处理

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--advanced` | 与 --help 连用：显示高级参数（骨架阶段同基础层） | `False` |
| `--all` | 与 --help 连用：显示全部参数（含专家级） | `False` |
| `PATH` *(位置参数)* | 源文件或目录（缺省读项目配置） | — |
| `-o`, `--output` | — | `""` |
| `--level` | — ｜ 可选: `L1`, `L2`, `L3`, `L4`, `L5` | — |
| `--target` | — ｜ 可选: `desktop`, `k230` | `"desktop"` |
| `--mode` | — ｜ 可选: `auto`, `file`, `dir` | `"auto"` |
| `--engine` | — ｜ 可选: `auto`, `c`, `py`, `vm`, `bcc` | `"auto"` |
| `--post` | — ｜ 可选: `harden`, `bcprotect` | `[]` |
| `--post-arg` | 透传给 --post 后处理命令的参数（可重复） | `[]` |
| `--config` | — | `""` |
| `--profile` | 配置档（子命令级；与全局 --profile FILE 性能采样独立） | `""` |

### `apelock build`

v1.11.21：分阶段构建（读 apelock.yaml → lock；对标 PyArmor 9.1 env/build 工作流）；重构 S3.2 起为统一入口：apelock.toml v2 项目走新流程，--staged 显式走旧分阶段行为

| 参数 | 说明 | 默认值 |
|---|---|---|
| `FILE` *(位置参数)* | 入口源码（缺省读配置的 input / [project] entry） | — |
| `-o`, `--output` | — | `""` |
| `--config` | 配置文件（apelock.toml=v2 流程；apelock.yaml=旧分阶段流程） | `""` |
| `--staged` | 显式走旧分阶段构建（D2：跳过 v2 统一流程判定） | `False` |
| `--profile` | 配置档（[profiles.NAME]；与全局 --profile FILE 性能采样独立） | `""` |
| `--no-verify` | — | `False` |
| `--seed` | — | — |
| `--quiet` | — | `False` |

### `apelock license`

许可证全生命周期：无云激活 / 软许可策略 / 硬件锁 / 私有化授权中心 / APM 运营闭环

_（无额外参数）_

##### `license request`

无云激活：生成 APELOCK-REQ1 请求

| 参数 | 说明 | 默认值 |
|---|---|---|
| `-o`, `--output` | 写入文件（默认打印到终端） | `""` |
| `--product` | — | `"APP"` |
| `--fp` | 手工指定机器指纹（默认自动） | `""` |
| `--fp-parts` | 指纹组件 base[,disk,ip,domain,guid] | `"base"` |
| `--dongle` | 硬件锁规格（file:/media/usb / cmd:... / pkcs11:... / hwroot[:tpm2\|dpapi\|keychain]），给出时把 dongle_id 与卷序列号写进请求 | `""` |
| `--note` | — | `""` |

##### `license sign-req`

供应商：按激活请求签发许可证

| 参数 | 说明 | 默认值 |
|---|---|---|
| `REQ` *(位置参数)* | — | — |
| `--key` | — | — |
| `-o`, `--output` | — | `""` |
| `--id` | license_id（吊销/续期追踪） | `""` |
| `--expiry` | — | `""` |
| `--not-before` | — | `""` |
| `--features` | 功能授权，如 kind=soft,seats=3,report=10 | `""` |
| `--notes` | — | `""` |
| `--lic-version` | 许可证格式版本（默认 4=LIC4；3=回退旧 v3，兼容旧验证端） ｜ 可选: `3`, `4` | `4` |

##### `license install`

客户机：验签并安装许可证

| 参数 | 说明 | 默认值 |
|---|---|---|
| `LIC` *(位置参数)* | — | — |
| `--pubkey` | — | — |
| `--request` | 激活请求；给出时校验 nonce 绑定（推荐） | `""` |
| `--dest` | 安装到指定路径（0600 原子写） | `""` |

##### `license inspect`

查看许可证策略（可选验签）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `LIC` *(位置参数)* | — | — |
| `--pubkey` | — | `""` |
| `--json` | — | `False` |

##### `license verify`

完整校验：签名/门禁/席位/硬件锁

| 参数 | 说明 | 默认值 |
|---|---|---|
| `LIC` *(位置参数)* | — | — |
| `--pubkey` | — | — |
| `--product` | — | `""` |
| `--fp` | 覆盖本机指纹（默认自动） | `""` |
| `--bound` | 只用证内指纹做格式检查（构建机验客户证） | `False` |
| `--now` | 覆盖校验日期（测试/复现过期场景） | `""` |
| `--dongle` | — | `""` |
| `--krl` | KRL v1 吊销清单（需同时给 --krl-pubkey） | `""` |
| `--krl-pubkey` | KRL 离线根公钥 | `""` |
| `--require-krl` | 缺少 --krl 时直接拒绝 | `False` |
| `--json` | — | `False` |

##### `license dongle`

硬件锁：probe/provision/bind/verify

_（无额外参数）_

###### `license dongle probe`

探测硬件锁

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--spec` | — | — |
| `--pubkey` | file 令牌验签公钥 | `""` |
| `--product` | — | `""` |
| `--json` | — | `False` |

###### `license dongle provision`

供应商：生成签名令牌

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--key` | — | — |
| `--dest` | — | — |
| `--serial` | — | `""` |
| `--product` | — | `"APP"` |
| `--vendor` | — | `"ApeLock"` |
| `--model` | — | `"USB-TOKEN"` |

###### `license dongle bind`

输出绑定用的 features 片段

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--spec` | — | — |
| `--pubkey` | — | `""` |
| `--product` | — | `""` |
| `--json` | — | `False` |

###### `license dongle verify`

校验签名令牌

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--spec` | — | — |
| `--pubkey` | — | — |

##### `license hwroot`

硬件密钥根：probe/id/seal/unseal

_（无额外参数）_

###### `license hwroot probe`

探测可用 backend（TPM/DPAPI/Keychain）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--provider` | — | `"auto"` |
| `--json` | — | `False` |

###### `license hwroot id`

输出硬件身份（sha256）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--provider` | — | `"auto"` |

###### `license hwroot seal`

把密钥密封到硬件（产物仅本机可解）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--in` | — | — |
| `-o`, `--output` | — | `""` |
| `--context` | — | `"apelock"` |
| `--provider` | — | `"auto"` |

###### `license hwroot unseal`

在本机解封

| 参数 | 说明 | 默认值 |
|---|---|---|
| `SEALED_JSON` *(位置参数)* | — | — |
| `-o`, `--output` | — | `""` |
| `--context` | — | `"apelock"` |

###### `license hwroot attest`

生成 TPM2 PCR quote（v1.11.81）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--pcr` | 逗号分隔的 PCR 序号 | `"0,1,2,3,4,5,6,7"` |
| `--nonce` | 挑战值；留空则现场生成随机 nonce（输出会显示） | `""` |
| `--context` | — | `"apelock"` |
| `--provider` | — | `"tpm2"` |
| `-o`, `--output` | — | `""` |

###### `license hwroot verify`

按许可证 PCR/akhash 验 quote（失败即拒）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `QUOTE_JSON` *(位置参数)* | — | — |
| `--pcr-spec` | — | — |
| `--akhash` | — | — |
| `--nonce` | — | — |

###### `license hwroot derive`

从硬件根 seed 派生产品/租户/会话密钥

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--in` | — | — |
| `--product` | — | — |
| `--tenant` | — | `"default"` |
| `--nonce` | — | `""` |
| `--length` | — | `"32"` |
| `--show-key` | 输出派生密钥 hex（默认只输出指纹） | `False` |

###### `license hwroot helper`

调用自带 Secure Enclave helper

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--helper` | 外部签名 helper 命令（密钥只经 stdin 传递） | — |
| `--op` | — ｜ 可选: `probe`, `generate`, `unseal`, `attest` | — |
| `--in` | — | `""` |
| `--nonce` | — | `""` |
| `--context` | — | `"apelock"` |

##### `license center`

私有化授权中心：init/assets/status/serve

_（无额外参数）_

###### `license center init`

初始化中心（密钥/令牌/状态/TLS）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--dir` | — | `"."` |
| `--product` | — | `"APP"` |
| `--host` | — | `"0.0.0.0"` |
| `--port` | — | `8700` |
| `--force` | 重写配置并轮换令牌（旧令牌立即失效） | `False` |
| `--no-tls` | 不生成 TLS 证书（仅限反代已终止 TLS 的场景） | `False` |

###### `license center assets`

生成 systemd/docker/nginx 交付资产

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--dir` | — | `"."` |

###### `license center rotate-token`

轮换 admin/client/租户令牌

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--dir` | — | `"."` |
| `--which` | — ｜ 可选: `all`, `admin`, `client`, `tenant` | `"all"` |

###### `license center backup`

备份授权状态

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--dir` | — | `"."` |
| `--out` | — | — |

###### `license center restore`

从备份恢复授权状态

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--dir` | — | `"."` |
| `--src` | — | — |

###### `license center status`

探活 + 清单摘要

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--dir` | — | `"."` |
| `--timeout` | — | `5` |
| `--verify-tls` | 校验证书（默认开启；旧别名） | `True` |
| `--insecure` | 跳过 TLS 校验（仅限自签证书调试） | `True` |
| `--json` | — | `False` |

###### `license center info`

查看中心配置（令牌脱敏）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--dir` | — | `"."` |
| `--json` | — | `False` |

###### `license center serve`

按配置启动中心

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--dir` | — | `"."` |

##### `license usage`

APM：record/report/flush/apm/prune

_（无额外参数）_

###### `license usage record`

记录一条埋点

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--event` | — ｜ 可选: `start`, `heartbeat`, `feature`, `error`, `activate`, `renew`, `revoke` | `"start"` |
| `--license-id` | — | `""` |
| `--product` | — | `""` |
| `--feature` | — | `""` |
| `--version` | — | `""` |
| `--fp` | 机器指纹（会加盐哈希后存储） | `""` |
| `--salt` | 哈希盐（部署方持有） | `""` |
| `--count` | — | `1` |
| `--spool` | — | `""` |

###### `license usage report`

本地 spool 聚合

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--spool` | — | `""` |
| `--json` | — | `False` |

###### `license usage flush`

上报到授权中心 /api/usage

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--server` | — | — |
| `--token` | — | `""` |
| `--spool` | — | `""` |
| `--timeout` | — | `15` |
| `--tls-ca` | 授权中心 CA 证书（自签场景） | `""` |
| `--insecure` | 跳过 TLS 校验（仅内网自签、明确知晓风险时） | `False` |

###### `license usage apm`

运营闭环报表（签发/活跃/采用/流失）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--dir` | 授权中心目录（读 state/issued.jsonl 与 usage.jsonl） | `""` |
| `--spool` | — | `""` |
| `--no-spool` | — | `False` |
| `--json` | — | `False` |

###### `license usage prune`

清理过期 spool 文件

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--spool` | — | `""` |
| `--keep-days` | — | `90` |

##### `license keygen`

生成 Ed25519 密钥对（旧 genkeys）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `ARGS` *(位置参数)* | 原样透传给旧命令 `keygen` 的参数 | — |

##### `license issue`

签发 .lic 许可证（旧 sign）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `ARGS` *(位置参数)* | 原样透传给旧命令 `issue` 的参数 | — |

##### `license ops`

运营操作 issue/list/revoke/...（旧 ops）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `ARGS` *(位置参数)* | 原样透传给旧命令 `ops` 的参数 | — |

##### `license server`

启动 License Server（旧 licserver）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `ARGS` *(位置参数)* | 原样透传给旧命令 `server` 的参数 | — |

##### `license gate`

生成 Java/C# 门禁源码（旧 licgate）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `ARGS` *(位置参数)* | 原样透传给旧命令 `gate` 的参数 | — |

### `apelock asset`

资源保护：打包 / 校验 / 解包 / 密钥 / 水印

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--advanced` | 与 --help 连用：显示高级参数（骨架阶段同基础层） | `False` |
| `--all` | 与 --help 连用：显示全部参数（含专家级） | `False` |

##### `asset pack`

打包资源为 .ape 容器（参数同 assets pack）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--advanced` | 与 --help 连用：显示高级参数（骨架阶段同基础层） | `False` |
| `--all` | 与 --help 连用：显示全部参数（含专家级） | `False` |
| `ARGS` *(位置参数)* | 原样透传给旧命令的参数 | — |

##### `asset info`

查看资源清单（参数同 assets info）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--advanced` | 与 --help 连用：显示高级参数（骨架阶段同基础层） | `False` |
| `--all` | 与 --help 连用：显示全部参数（含专家级） | `False` |
| `ARGS` *(位置参数)* | 原样透传给旧命令的参数 | — |

##### `asset verify`

校验资源容器（参数同 assets verify）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--advanced` | 与 --help 连用：显示高级参数（骨架阶段同基础层） | `False` |
| `--all` | 与 --help 连用：显示全部参数（含专家级） | `False` |
| `ARGS` *(位置参数)* | 原样透传给旧命令的参数 | — |

##### `asset watermark`

水印 embed/detect（参数同 assets watermark）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--advanced` | 与 --help 连用：显示高级参数（骨架阶段同基础层） | `False` |
| `--all` | 与 --help 连用：显示全部参数（含专家级） | `False` |
| `ARGS` *(位置参数)* | 原样透传给旧命令的参数 | — |

##### `asset unpack`

解包资源容器（新能力）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--advanced` | 与 --help 连用：显示高级参数（骨架阶段同基础层） | `False` |
| `--all` | 与 --help 连用：显示全部参数（含专家级） | `False` |
| `FILE.ape` *(位置参数)* | — | — |
| `-o`, `--output` | — | `""` |
| `--bind` | 机器指纹（打包时 --bind 的值） | `""` |
| `--key` | 外部密钥 64 位 hex（打包时 --outer-key 的值） | `""` |
| `--seed` | 代码种子 64 位 hex（打包时 --code-seed 的值） | `""` |

##### `asset keygen`

生成 32B 资源密钥

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--advanced` | 与 --help 连用：显示高级参数（骨架阶段同基础层） | `False` |
| `--all` | 与 --help 连用：显示全部参数（含专家级） | `False` |
| `-o`, `--out` | — | `""` |

### `apelock runtime`

运行时：构建 / 多平台组装 / 自检

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--advanced` | 与 --help 连用：显示高级参数（骨架阶段同基础层） | `False` |
| `--all` | 与 --help 连用：显示全部参数（含专家级） | `False` |

##### `runtime build`

编译 C 运行时（参数同 build-runtime）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--advanced` | 与 --help 连用：显示高级参数（骨架阶段同基础层） | `False` |
| `--all` | 与 --help 连用：显示全部参数（含专家级） | `False` |
| `ARGS` *(位置参数)* | 原样透传给旧命令的参数 | — |

##### `runtime pack`

多平台运行时组装（参数同 runtime-pack）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--advanced` | 与 --help 连用：显示高级参数（骨架阶段同基础层） | `False` |
| `--all` | 与 --help 连用：显示全部参数（含专家级） | `False` |
| `ARGS` *(位置参数)* | 原样透传给旧命令的参数 | — |

##### `runtime check`

Rust 运行时自检（参数同 rust-rt）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--advanced` | 与 --help 连用：显示高级参数（骨架阶段同基础层） | `False` |
| `--all` | 与 --help 连用：显示全部参数（含专家级） | `False` |
| `ARGS` *(位置参数)* | [DIR] 或 rust-rt 参数（--selftest / --verify DIR） | — |

### `apelock deliver`

一键交付向导：genkeys → 签发 → lock → .lic → runtime（自动剔除 salt.bin）→ smoke → 交付清单

| 参数 | 说明 | 默认值 |
|---|---|---|
| `FILE` *(位置参数)* | 入口源码（缺省读 [project] entry；S3.2） | — |
| `-o`, `--output` | 交付输出目录（默认 dist/） | `"dist"` |
| `--product` | 缺省读 [license] product，否则 APP | — |
| `--customer` | 客户名（写入交付清单；license_id 组成部分） | `""` |
| `--level` | 缺省读 [protection] level（L5 按 L4 执行），否则 L4 ｜ 可选: `L1`, `L2`, `L3`, `L4`, `L5` | — |
| `--expiry` | 缺省读 [license] expiry，否则 2030-12-31 | — |
| `--bind` | 客户机指纹（缺省=本机） | `""` |
| `--keys-dir` | 密钥目录（缺省 <out>/keys；已有则复用） | `""` |
| `--lic-dir` | — | `""` |
| `--license-id` | — | `""` |
| `--features` | 功能授权（缺省读 [license] features） | — |
| `--assets` | 资源容器 .ape（一并放入交付目录） | `""` |
| `--lang` | v1.11.26：交付目标语言（java/csharp 走源码混淆+编译验证+licgate+harden 链；默认 python 走 lock 链） ｜ 可选: ``, `java`, `csharp` | `""` |
| `--msg-lang` | — ｜ 可选: `zh`, `en` | `"zh"` |
| `--smoke` | 交付后冒烟秒数（0=跳过） | `3.0` |
| `--dry-run` | 只打印将执行的步骤 | `False` |
| `--config` | 项目配置（apelock.yaml=旧参数缺省源；apelock.toml=v2 缺省源；参数缺省值来源） | `""` |
| `--profile` | 配置档（[profiles.NAME]；仅 v2 TOML 配置生效） | `""` |
| `--lic-version` | 许可证格式版本（默认 4=LIC4；3=回退旧 v3，兼容旧验证端） ｜ 可选: `3`, `4` | `4` |

### `apelock doctor`

环境自检：Python 版本、C 运行时 ABI、可选工具

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--json` | 输出 JSON（便于 CI） | `False` |
| `--fix` | 输出可复制的修复命令（v1.11.23） | `False` |
| `--no-tools` | 跳过 Nuitka/PyInstaller/Java/C# 工具探测 | `False` |

##### `doctor env`

构建环境摘要（旧 env）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `ARGS` *(位置参数)* | 原样透传给旧命令 `env` 的参数 | — |

##### `doctor platforms`

平台标准名列表（旧 list-platforms）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `ARGS` *(位置参数)* | 原样透传给旧命令 `platforms` 的参数 | — |

##### `doctor fingerprint`

本机机器指纹（旧 fingerprint）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `ARGS` *(位置参数)* | 原样透传给旧命令 `fingerprint` 的参数 | — |

##### `doctor kms`

KMS 后端连通性检查（旧 kms）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `ARGS` *(位置参数)* | 原样透传给旧命令 `kms` 的参数 | — |

##### `doctor smoke`

产物冒烟（旧 smoke）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `ARGS` *(位置参数)* | 原样透传给旧命令 `smoke` 的参数 | — |

##### `doctor trace`

trace 日志 → HTML 报告（旧 trace-html）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `ARGS` *(位置参数)* | 原样透传给旧命令 `trace` 的参数 | — |

##### `doctor capabilities`

能力清单：状态/平台/权限/可用性（P0 WP-0.2）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--json` | 机器可读 JSON（含全部能力项与汇总） | `False` |
| `--all` | 详细模式：输出权限/风险/平台/说明/证据 | `False` |

### `apelock packplan`

(legacy) 零门槛打包规划：依赖扫描 + Nuitka 参数 + 构建脚本生成

| 参数 | 说明 | 默认值 |
|---|---|---|
| `PROJECT` *(位置参数)* | 项目入口 .py 或工程目录 | — |
| `--entry` | 目录扫描时的入口文件 | `""` |
| `--name` | 产物名（默认取入口文件名） | `""` |
| `--icon` | 图标路径（默认自动搜索） | `""` |
| `--sa` | standalone 目录模式（默认 onefile） | `False` |
| `--console` | 强制保留控制台（默认按 GUI 自动判定） | — |
| `--gui` | 强制禁用控制台 | — |
| `--json` | 输出 JSON 报告 | `False` |
| `--outdir` | Nuitka 输出目录（默认当前目录） | `""` |
| `--emit-bat` | 生成 Windows 构建脚本 | `""` |
| `--emit-sh` | 生成 Linux/macOS 构建脚本 | `""` |

### `apelock easy-pack`

(legacy) 零门槛一键打包：扫描→参数→Nuitka 编译→冒烟（--dry-run 只出计划）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `PROJECT` *(位置参数)* | 项目入口 .py 或工程目录 | — |
| `--entry` | 目录模式入口文件 | `""` |
| `--name` | 产物名 | `""` |
| `--icon` | 图标路径 | `""` |
| `--onefile` | onefile 单文件（默认） | — |
| `--sa` | standalone 目录模式 | — |
| `--console` | 保留控制台 | — |
| `--gui` | 禁用控制台 | — |
| `--outdir` | 输出目录（默认工程目录/dist） | `""` |
| `--dry-run` | 只扫描与生成参数，不编译 | `False` |
| `--json` | 输出 JSON 结果 | `False` |
| `--no-smoke` | 跳过产物冒烟 | `False` |
| `--smoke-seconds` | 冒烟存活检查秒数（默认 8） | `8.0` |
| `--timeout` | 编译超时秒数（默认 3600） | `3600` |
| `--allow-untested-nuitka` | 放行支持范围外/未实测的 Nuitka 版本（默认 fail-closed；也可用 APELOCK_NUITKA_ALLOW_UNTESTED=1） | `False` |

### `apelock vm-coverage`

(legacy) 报告各函数 VM 归属（C-VM/Py-VM/回退）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `FILE.py` *(位置参数)* | — | — |
| `--json` | 机器可读输出（含 counts/c_vm_ratio/functions），供 CI 卡覆盖率 | `False` |
| `-o`, `--output` | 配合 --json：写入文件而不是打印到 stdout | `""` |

### `apelock init`

(legacy) 生成 apelock.toml 保护清单模板

| 参数 | 说明 | 默认值 |
|---|---|---|
| `-o`, `--output` | — | `""` |
| `--force` | — | `False` |

### `apelock config`

(legacy) 查看生效的保护清单（全局 + 项目）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--path` | 显式指定项目 apelock.toml | `""` |
| `--json` | 机器可读输出 | `False` |

### `apelock deliver-check`

(legacy) 交付目录配套核对（产物/许可证/运行时/资源）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `PRODUCT.py` *(位置参数)* | — | — |
| `--lic` | — | `""` |
| `--pubkey` | — | `""` |
| `--runtime-dir` | — | `""` |
| `--ape` | — | `""` |
| `--bind` | — | `""` |
| `--outer-key-env` | — | `""` |

### `apelock trace-html`

(legacy) trace 日志 → 单页 HTML 报告（变换统计/VM 归属/排除项）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `FILE` *(位置参数)* | — | — |
| `-o`, `--output` | 输出路径（默认 apelock_report.html） | `"apelock_report.html"` |
| `--title` | — | `"ApeLock Trace Report"` |

### `apelock watermark`

(legacy) AI 水印 embed/detect（float32/image/ids）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `action` *(位置参数)* | — ｜ 可选: `embed`, `detect` | — |
| `FILE` *(位置参数)* | — | — |
| `-o`, `--output` | — | `""` |
| `--kind` | — ｜ 可选: `float32`, `image`, `ids` | `"float32"` |
| `--key` | 密钥（自动补齐 32B） | — |

### `apelock ops`

(legacy) 授权运营台 MVP：issue/list/revoke/check

_（无额外参数）_

##### `ops issue`

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--key` | — | — |
| `--product` | — | `"app"` |
| `--expiry` | — | `""` |
| `--bind` | — | `""` |
| `--id` | — | `""` |
| `--not-before` | — | `""` |
| `--any-machine` | v1.11.34 P1-4：显式签发不绑机许可证（默认拒绝——构建 --bind 后漏签 bind 的 .lic 任意机器可跑） | `False` |
| `--features` | — | `""` |
| `--lic-dir` | — | `"lics"` |
| `--salt` | salt.bin 路径；给出且 --bind 非空时嵌入授权信封 wrap（lic-wrap 产物必需） | `""` |
| `--bcc-dir` | 扫描目录内 *_bcc.pyd/*.so，把 bcc=<fn>:<sha256> 写入 features（BCC 许可证锚定，v1.11.25） | `""` |
| `--lic-version` | 许可证格式版本（默认 4=LIC4；3=回退旧 v3，兼容旧验证端） ｜ 可选: `3`, `4` | `4` |

##### `ops list`

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--lic-dir` | — | `"lics"` |

##### `ops revoke`

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--lic-dir` | — | `"lics"` |
| `--id` | — | — |
| `--out` | — | `""` |

##### `ops challenge`

_（无额外参数）_

##### `ops activate`

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--key` | — | — |
| `--challenge` | — | — |
| `--product` | — | `"app"` |
| `--expiry` | — | `""` |
| `--id` | — | `""` |
| `--not-before` | — | `""` |
| `--features` | — | `""` |
| `--salt` | salt.bin；给出时嵌入授权信封（lic-wrap 产物必需） | `""` |
| `--bcc-dir` | 扫描目录内 *_bcc.pyd/*.so 生成 bcc=<fn>:<sha> features | `""` |
| `--lic-dir` | — | `"lics"` |
| `--lic-version` | 许可证格式版本（默认 4=LIC4；3=回退旧 v3，兼容旧验证端） ｜ 可选: `3`, `4` | `4` |

##### `ops check`

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--lic` | — | — |
| `--pubkey` | — | — |
| `--bind` | — | `""` |
| `--product` | — | `""` |
| `--current` | （兼容旧参数）等同默认行为：与当前机器真实指纹比对 | `False` |
| `--bound` | 只用许可证内嵌指纹做格式检查（构建机验客户证时用；默认用本机真实指纹） | `False` |
| `--revoke-file` | 吊销清单文件（ops revoke 格式） | `""` |
| `--licserver` | licserver 地址；GET /api/list 拉取吊销清单交叉校验 | `""` |
| `--token` | licserver X-ApeLock-Token | `""` |
| `--offline` | licserver 不可达时降级为本地校验（默认失败） | `False` |

##### `ops ci-keygen`

生成独立 CI 计数密钥（下发给 CI 机器）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--out` | 输出路径（默认 ~/.apelock/ci_key.bin） | `""` |

### `apelock mcu`

(legacy) MCU/嵌入式目标（K230/CanMV MicroPython）：源码级混淆 + PRF 加密 + uid 一机一码（授权信封）+ 资产绑定；运行端为纯 MicroPython 的 apelock_mcu.py

_（无额外参数）_

##### `mcu lock`

锁定 MicroPython 源码为加密交付目录

| 参数 | 说明 | 默认值 |
|---|---|---|
| `FILE` *(位置参数)* | — | — |
| `-o`, `--output` | — | `"dist_mcu"` |
| `--uid` | 设备 unique_id（hex；配合 --license 启用授权信封一机一码） | `""` |
| `--license` | — | `""` |
| `--keys-dir` | 私钥目录（含 private.pem；许可证模式自动签发 .lic） | `""` |
| `--product` | — | `"APP"` |
| `--expiry` | — | `""` |
| `--salt` | salt.bin 路径（缺省自动定位） | `""` |
| `--seed` | — | — |
| `--no-rename` | — | `False` |
| `--no-flatten` | — | `False` |
| `--no-strings` | — | `False` |
| `--per-device-key` | 每机载荷密钥 X_i=HMAC-X(uid)（载荷须逐机构建；与 mcu issue 同开关） | `False` |

##### `mcu lock-batch`

量产批量构建：混淆一次 + 按 CSV 逐机签发

| 参数 | 说明 | 默认值 |
|---|---|---|
| `SRC` *(位置参数)* | — | — |
| `--csv` | 列 uid[,serial]（首行可为表头） | — |
| `-o`, `--output` | — | `"dist_mcu"` |
| `--license` | — | `""` |
| `--keys-dir` | — | `""` |
| `--product` | — | `"APP"` |
| `--expiry` | — | `""` |
| `--salt` | — | `""` |
| `--seed` | — | — |
| `--per-device-key` | — | `False` |
| `--force` | 允许 CSV 中 uid/serial 重复 | `False` |
| `--no-rename` | — | `False` |
| `--no-flatten` | — | `False` |
| `--no-strings` | — | `False` |

##### `mcu issue`

为设备 uid 签发 .lic（含授权信封）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--uid` | — | `""` |
| `--batch-csv` | 批量签发：列 uid[,serial]（与 --uid 二选一） | `""` |
| `--key` | — | — |
| `--product` | — | `"APP"` |
| `--expiry` | — | `""` |
| `--salt` | salt.bin 路径（给出时嵌入授权信封） | `""` |
| `--lic-dir` | — | `"lics"` |
| `--id` | — | `""` |
| `--id-prefix` | 批量签发时 license_id 前缀 | `""` |
| `--per-device-key` | 信封装 X_i（须与构建端 --per-device-key 一致） | `False` |
| `--force` | — | `False` |
| `--print-lic` | — | `False` |

##### `mcu assets`

资源目录打包为 MCU 可读的 APEASSET1 容器（可绑 uid）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `DIR` *(位置参数)* | — | — |
| `-o`, `--output` | — | `"assets_mcu.ape"` |
| `--uid` | 绑定设备 unique_id（缺省不绑定） | `""` |
| `--asset-key-file` | 32B 资产密钥（outer_key；与设备端 outer_key 对偶） | `""` |

##### `mcu asset-key`

生成/包装 32B 资产密钥

| 参数 | 说明 | 默认值 |
|---|---|---|
| `-o`, `--out` | — | `""` |
| `--wrap-fp` | 输出指向该设备指纹的密钥信封（lic-wrap） | `""` |

### `apelock lock`

(legacy) 推荐组合一键（rt c + strings + flatten + dyn strict + private + anti-dump [+ license/asset-seed]）；--hard 加固档追加 vm/assert-call/proc-mitigation；--level L1..L5 安全等级快速预设

| 参数 | 说明 | 默认值 |
|---|---|---|
| `FILE` *(位置参数)* | — | — |
| `-o`, `--output` | — | — |
| `--level` | 安全等级预设（优先于默认组合；显式参数可再覆盖）：L1=读取保护（strings+flatten）；L2=源码级（+dyn strict+private+anti-dump）；L3=进程加固（rt c + --hard 三件套）；L4=授权发版（L3 + license 必填 + anti-debug；给 --bind = 构建时绑定，缺省 = 授权信封模式（lic-wrap，编译后逐机签发 .lic））；L5=高安全（L4 + --high-security 强制短期票据：禁本地 key 文件、必须 --outer-key-url + --ticket-pub） ｜ 可选: `L1`, `L2`, `L3`, `L4`, `L5` | — |
| `--lic-wrap` | 授权信封模式透传 pack（构建时不绑定机器，交付后 ops issue --bind FP --salt salt.bin 逐机签发） | `False` |
| `--rt` | — ｜ 可选: `py`, `c` | — |
| `--platform` | v1.11.67 目标平台（透传 pack；仅 --rt c）：如 linux-aarch64 / 3.12-win_amd64，可重复。从运行时目录挑选并裁剪目标 ABI，缺失即构建期 fail-closed | `[]` |
| `--payload-mode` | v1.11.30 载荷格式：compact=lzma+轮间免b64+b85（默认，体积约省一半）；legacy=zlib+全b64（仅在目标机使用旧版 C 运行时时需要） ｜ 可选: `compact`, `legacy` | `"compact"` |
| `--keybind` | 载荷/字符串密钥绑定机器指纹（须 --bind；一般配 --license；--level L4 自动携带） | `False` |
| `--fp-components` | 机器指纹组件 base,disk,ip,domain（透传 pack） | `""` |
| `--dyn` | — ｜ 可选: `off`, `cache`, `strict` | `"strict"` |
| `--anti-debug` | 运行时检测调试器（透传 pack；--level L4 自动携带） | `False` |
| `--hard` | 加固档（对纯 Python 输入）：在推荐组合上追加 --vm（dyn 白名单函数 VM 化；3.11–3.14 构建端，不支持时 pack 自动回退并告警）+ --assert-call（令牌断言防运行时替换）+ --proc-mitigation（Windows 进程缓解策略）；需外部密钥/吊销表时配合 --outer-key / --revoke-file 透传 | `False` |
| `--lic-interval` | 周期验权秒数（--hard 用；仅 --rt py + --license 生效——C 运行时门禁内建校验不轮询，会给出提示） | `0` |
| `--outer-key` | 外部密钥文件（32 字节；构建后不写入产物，透传给 pack） | `""` |
| `--outer-key-url` | 外部密钥在线下发 URL（https；透传给 pack，与 --outer-key 互斥） | `""` |
| `--high-security` | v1.11.55 高安全档：禁本地 key 文件，强制票据 URL（--level L5 自动携带；透传 pack） | `False` |
| `--ticket-pub` | v1.11.55：票据验签公钥 64 位 hex（透传 pack） | `""` |
| `--ticket-product` | v1.11.55：票据绑定产品标识（透传 pack） | `""` |
| `--hook-check-interval` | 周期反 hook 复检秒数（透传给 pack） | `0` |
| `--revoke-file` | 吊销许可证 ID 列表（每行一个，透传给 pack） | `""` |
| `--lic-name` | 运行端许可证文件名（默认 <产物名>.lic，透传 pack） | `""` |
| `--license` | — | `""` |
| `--product` | — | `""` |
| `--expiry` | — | `""` |
| `--bind` | — | `""` |
| `--asset-seed-file` | — | `""` |
| `--protect-config` | — | `""` |
| `--msg-lang` | 门禁拒绝消息语言（zh 默认 / en；透传给 pack） ｜ 可选: `zh`, `en` | `"zh"` |
| `--mix-str` | Mix String 内联字符串混淆（透传给 pack） | `False` |
| `--bcc-functions` | 函数级 C 编译（逗号分隔；透传给 pack） | `""` |
| `--obf-mode` | 混淆强度（透传给 pack；arith=整数常量算术混淆，仅 Python） ｜ 可选: `fast`, `default`, `strong`, `arith` | `"default"` |
| `--obf-code` | 代码混淆级别（透传给 pack）：2=属性链改写 ｜ 可选: `0`, `1`, `2` | `1` |
| `--wrap-mode` | 反 trace 包裹层（透传给 pack；仅 Python） | `False` |
| `--runtime-patch` | 运行期补丁源码（透传给 pack；仅 Python） | `""` |
| `--jit` | 兼容占位（未实现；透传给 pack 并由其告警） | `False` |
| `--bind-data` | 绑定数据文件（透传给 pack） | `""` |
| `--smoke` | 构建后冒烟 SEC 秒（透传给 pack） | `0.0` |
| `--seed` | — | — |
| `--no-verify` | — | `False` |
| `--quiet` | — | `False` |

### `apelock pack`

(legacy) 混淆单个源码文件（.py/.java/.cs）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `input` *(位置参数)* | 输入源码文件 | — |
| `-o`, `--output` | 输出文件（Python 默认 <名字>_locked.py；Java/C# 默认 locked/<原名>） | — |
| `--format` | 输出格式（默认 bin：--rt c 时用内置 Nuitka 编译为原生 EXE；py=旧链路 .py 存根 + apelock_runtime/） ｜ 可选: `py`, `bin` | `"bin"` |
| `--onefile` | bin 模式产物为单文件 EXE（默认；内嵌 apelock_runtime） | `True` |
| `--no-onefile` | bin 模式改为目录分发（EXE + 同目录 apelock_runtime/） | `True` |
| `--lang` | 源码语言（默认按扩展名自动识别） ｜ 可选: `auto`, `python`, `java`, `csharp` | `"auto"` |
| `--rounds` | PRF 加壳轮数（默认 2；仅 Python） | `2` |
| `--cipher` | 加密算法：prf=标准库流加密（默认），aes=AES-256-GCM（仅 Python） ｜ 可选: `prf`, `aes` | `"prf"` |
| `--strings` | 启用字符串常量加密（替换+独立解码器） | `False` |
| `--clike-arith` | Java/C#：AST 级整数常量算术混淆（源码级，非字节码加密） | `False` |
| `--clike-flatten` | Java/C#：保守 if/else 链状态机平坦化（源码级，非虚拟化） | `False` |
| `--bind-data` | v1.11.9：绑定到数据文件（内容 SHA256 参与密钥派生；运行端需同路径文件） | `""` |
| `--bcc-functions` | v1.11.9 BCC：函数级 C 编译（逗号分隔函数名；auto/* = 自动选择全部可提取函数；Nuitka --module 编译为 .pyd） | `""` |
| `--obf-mode` | v1.11.9：混淆强度（PRF 轮数 fast=1/default=2/strong=4）；arith=整数常量算术混淆（AST 级，+PRF 2 轮；仅 Python） ｜ 可选: `fast`, `default`, `strong`, `arith` | `"default"` |
| `--obf-code` | 代码混淆级别（默认 1）：0/1=现行字节码加壳；2=属性链改写（obj.attr → getattr/setattr + 加密属性名；仅 Python） ｜ 可选: `0`, `1`, `2` | `1` |
| `--wrap-mode` | v1.11.18 反 trace 包裹层：净化未捕获异常栈，隐藏加载器路径与 <apelock*> 内部帧（仅 Python；不是 anti-debug，不阻止调试器附着） | `False` |
| `--runtime-patch` | v1.11.18 运行期补丁点：构建期读入 FILE（可信源码），载荷启动时在 dyn 运行时之后执行一次，可包装 _apDyn/_apDk/_apKs/_apRf 等（仅 Python） | `""` |
| `--hooks-dir` | v1.11.72 按模块脚本补丁目录（默认自动发现项目根的 .hooks/；也可设 APELOCK_HOOKS_DIR）。pkg/card.py 匹配 DIR/pkg.card.py 或 DIR/pkg/card.py；只注入对应模块（仅 Python） | `""` |
| `--jit` | 兼容占位：当前版本不生成 JIT 机器码，构建时告警；性能需求请用 --bcc-functions 或 --vm | `False` |
| `--mix-str` | v1.11.7 Mix String：字符串拆散为 XOR bytes 内联（优先于 --strings；marshal/strings 无明文残留） | `False` |
| `--strings-include` | 只加密匹配的字符串常量（仅 Python） | `""` |
| `--strings-exclude` | 不加密匹配的字符串常量（仅 Python，优先于 include） | `""` |
| `--strings-min-len` | 最短加密长度（默认 1；仅 Python） | `1` |
| `--rename` | 启用保守本地变量重命名 | `False` |
| `--rename-params` | Java/C# 同时重命名方法参数（默认关闭：避免命名参数/框架绑定失效） | `False` |
| `--expiry` | 有效期（仅 Python）：YYYY-MM-DD，或相对天数 30 / +30 / .30 / 30d | `""` |
| `--bind` | 绑定机器指纹（仅 Python） | `""` |
| `--license` | 启用许可证校验（仅 Python） | `""` |
| `--lic-name` | 许可证文件名（默认 <产物名>.lic；仅 Python） | `""` |
| `--customer` | v1.11.21 按客户派生密钥：不同客户的同源码产物密钥空间隔离（rt py 进 ctx；rt c 折入 mask）；授权运营按客户归组签发 | `""` |
| `--use-runtime` | v1.11.21 使用预组装的 apelock_runtime 目录（runtime-pack 产物/CI 下载件），构建机不再需要本地编译 C 运行时（--rt c 时复制到产物目录） | `""` |
| `--platform` | v1.11.67 目标平台（对齐 PyArmor gen --platform；仅 --rt c）：PyArmor 标准名如 windows.x86_64 / linux.aarch64 / darwin.arm64，旧写法如 linux-aarch64 / win-amd64 / 3.12-win_amd64；可重复或用逗号分隔。从运行时目录挑选匹配 ABI 并裁剪其余，缺失则构建期 fail-closed（不做交叉编译）。用 `apelock list-platforms` 查看可识别名 | `[]` |
| `--runtime-name` | 运行包名（默认 apelock_runtime）。改掉可去除最省事的识别特征（grep apelock_runtime）；须为合法包名，且不得与已安装模块同名。产物目录与存根 import 同步改名 | `""` |
| `--lic-wrap` | v1.11.15 授权信封：构建时不绑定机器，载荷密钥含盐派生因子（不进产物）；交付后 ops issue --bind FP --salt salt.bin 逐机签发 .lic（编译后一机一码，加密级绑定；需 --license） | `False` |
| `--rt` | v1.11.28 默认 c=C 运行时（解密在签名原生代码内，硬保护）；py=纯 Python（防篡改能力弱，需明示选择） ｜ 可选: `py`, `c` | `"c"` |
| `--payload-mode` | v1.11.30 载荷格式：compact=lzma+轮间免b64+b85（默认，体积约省一半）；legacy=zlib+全b64（仅目标机使用旧版 C 运行时时需要） ｜ 可选: `compact`, `legacy` | `"compact"` |
| `--allow-unsigned-runtime` | v1.11.34 P1-6：允许用未签名 C 运行时打包（默认拒绝——无签名运行时可被整包替换绕过原生门禁） | `False` |
| `--salt` | C 运行时 salt.bin 路径（仅 Python） | `""` |
| `--keep-docs` | Python 保留 docstring/assert；Java/C# 保留注释 | `False` |
| `--keep-annotations` | v1.11.28 保留函数签名类型注解（默认剥离，降低dump 后还原可读性） | `False` |
| `--hook-check-interval` | v1.11.28 周期反 hook 复检间隔秒数（0=随 --lic-check-interval；反 hook 从一次性变持续） | `0` |
| `--outer-key-url` | v1.11.28 外部密钥在线下发 URL（https；运行端每次启动拉取，离线/失败拒绝运行，授权机器无法离线重推导密钥；与 --outer-key 互斥） | `""` |
| `--high-security` | v1.11.55 高安全档（反破解 P0-1）：禁用 --outer-key/--outer-key-file 本地密钥分支，强制 --outer-key-url + Ed25519 短期票据（绑机器指纹/TTL/可撤销）；必须同时给 --ticket-pub（32B 裸公钥 hex）。攻击者拷走产物到未授权机器无法解密。 | `False` |
| `--ticket-pub` | v1.11.55：票据验签公钥（64 位 hex 裸公钥；与票据服务端签名私钥配对）。--high-security 必填；公钥可随产物分发。 | `""` |
| `--ticket-product` | v1.11.55：票据绑定的产品标识（运行端校验票据 prd 字段；建议填 --product 同名） | `""` |
| `--no-imports` | 不保留顶层 import 明文（会破坏打包工具依赖分析；仅 Python） | `False` |
| `--anti-debug` | 运行时检测调试器（仅 Python） | `False` |
| `--no-verify` | 跳过构建自验证 | `False` |
| `--no-self-bind` | 冻结/归档分发（PyInstaller、zipapp、PEX）时关闭文件自绑定两层加壳：运行时读不到自身 .py 源文件。package 命令自动设置；手工冻结 locked .py 时需显式指定 | `False` |
| `--keybind` | 【加固2/3】载荷与字符串密钥绑定机器指纹（仅 Python，须同时 --bind） | `False` |
| `--no-anti-hook` | 【加固4】关闭运行环境完整性检测（默认开启；仅 Python） | `False` |
| `--rename-global` | 【加固5】跨模块符号重命名（仅 Python，dir 模式） | `False` |
| `--rft` | 启用完整项目级 RFT（模块/方法/类属性/__all__；仅 Python dir） | `False` |
| `--rft-methods` | RFT 同时重命名安全的方法（仅 Python dir） | `False` |
| `--rft-attributes` | RFT 同时重命名安全的类属性（仅 Python dir） | `False` |
| `--rft-all` | 重命名 __all__ 中导出的名字，并展开 * 导入别名（仅 Python dir） | `False` |
| `--rft-exclude` | 不参与 RFT 的名字/正则（可重复） | `[]` |
| `--flatten` | 控制流平坦化（函数级状态机；仅 Python） | `False` |
| `--flatten-min-blocks` | 至少 N 个基本块才平坦化（默认 2） | `2` |
| `--assert-call` | 函数代码令牌断言（发现运行时替换；仅 Python） | `False` |
| `--assert-import` | 项目模块只允许从锁定目录导入（仅 Python dir） | `False` |
| `--private` | 清理加载器内部变量并隐藏 dir() 私有名（仅 Python） | `False` |
| `--restrict` | 严格模式 = assert-call + assert-import + private（仅 Python） | `False` |
| `--anti-dump` | 解密后擦除中间缓冲（仅 Python；C 运行时也会擦除密钥） | `False` |
| `--vm` | v0.9：VM 化 dyn 白名单函数（随机化 ISA；构建端 3.11–3.14，其中 C-VM 子集在 3.11–3.14 均可用） | `False` |
| `--dyn` | 函数级动态加解密：cache=首调解密+缓存 / strict=每次调用解密+用后擦除（条目加密基于 PRF 层，要求 --cipher prf；rt py 与 rt c 均支持，C 运行时负责载荷解密/门禁） ｜ 可选: `off`, `cache`, `strict` | `"off"` |
| `--lic-check-interval` | 周期验权间隔秒数（0=关闭；需 --license，仅 --rt py；运行中重校验有效期/绑定并检测许可证文件被更换） | `0` |
| `--java-release` | Java 编译自验证传给 javac 的 --release 版本（如 11） | `""` |
| `--protect-config` | 函数保护清单 apelock.toml（[protect.dyn/vm/flatten] include/exclude/require；默认自构建文件向上查找） | `""` |
| `--asset-seed-file` | v1.2 资源保护：生成/读取 32B 代码侧资产种子（加密进载荷；资源容器用 --code-seed @该文件 打包后，只能被本产物解锁） | `""` |
| `--proc-mitigation` | v1.8：进程缓解策略（Windows 禁传统扩展点 DLL 注入面；用户态，非驱动级） | `False` |
| `--smoke` | 构建后冒烟：启动产物 SEC 秒（存活或 rc=0 通过）；0=关闭 | `0.0` |
| `--msg-lang` | v1.11 L16：加载器门禁拒绝消息语言（zh=中文默认 / en=英文；退出码不变） ｜ 可选: `zh`, `en` | `"zh"` |
| `--anti-vm` | 拒绝在常见虚拟机/沙箱中运行（仅 Python；可能误报） | `False` |
| `--fp-components` | 机器指纹组件：base,disk,ip,domain（默认 base） | `"base"` |
| `--time-source` | 有效期取时来源（默认 system） ｜ 可选: `system`, `ntp`, `http` | `"system"` |
| `--time-url` | HTTP 时间源（--time-source http） | `""` |
| `--time-server` | NTP 服务器（--time-source ntp，默认 pool.ntp.org） | `""` |
| `--time-fallback` | 外部时间源失败策略（默认 fail-closed） ｜ 可选: `fail`, `system` | `"fail"` |
| `--outer-key` | 外部密钥文件（32 字节；构建后不写入产物） | `""` |
| `--outer-key-file` | 运行端读取的外部密钥文件名（默认 <产物名>.key） | `""` |
| `--outer-key-env` | 运行端读取外部密钥的环境变量名 | `"APELOCK_OUTER_KEY"` |
| `--revoke-file` | 吊销许可证 ID 列表（每行一个，# 注释） | `""` |
| `--product` | 许可证产品名校验（可选） | `""` |
| `--seed` | 随机种子（复现构建） | — |
| `--quiet` | 精简输出 | `False` |
| `--ci` | CI 模式（非交互；输出机器可读摘要） | `False` |
| `--config` | 构建钩子配置 apelock.json（默认自动向上查找） | `""` |
| `--no-hooks` | 不执行 apelock.json 中的 pre_build/post_build 钩子 | `False` |
| `--trace` | 生成 apelock.trace.log（构建期逐文件诊断明细） | `False` |
| `--rft-only` | 只输出纯重命名源码（无加载器/无运行时/可逆），3.9+ 构建端；与加载器选项互斥 | `False` |

### `apelock package`

(legacy) 一步打包：混淆后交给 PyInstaller / Nuitka / 原生启动器 / wheel

| 参数 | 说明 | 默认值 |
|---|---|---|
| `input` *(位置参数)* | Python 脚本（wheel 路线为项目目录） | — |
| `--format` | 打包格式（默认 pyinstaller；launcher=自研 C 启动器，不依赖 Nuitka） ｜ 可选: `pyinstaller`, `nuitka`, `launcher`, `wheel` | `"pyinstaller"` |
| `--output-dir` | 输出目录（默认 dist） | `"dist"` |
| `--output-name` | 可执行文件名（nuitka/launcher） | `""` |
| `--spec` | v1.11.21：只生成 PyInstaller spec 模板（已锁定入口 + apelock_runtime datas），跳过打包流程 | `""` |
| `--onefile` | 单文件（PyInstaller/Nuitka） | `False` |
| `--standalone` | 独立目录（Nuitka） | `False` |
| `--bundle-python` | launcher：把当前 CPython 运行时复制到 <out>/python（默认整目录；配合 --bundle-stdlib-only 或 --bundle-exclude 裁剪；默认不复制，目标机需同 minor 版本 Python） | `False` |
| `--bundle-exclude` | launcher --bundle-python：跳过匹配的路径/目录名（相对 Python home 的 glob，可重复），例如 site-packages、Lib/site-packages/torch | `[]` |
| `--bundle-stdlib-only` | launcher --bundle-python：只复制标准库，排除 site-packages/dist-packages（最小运行时，第三方依赖需另行随包） | `False` |
| `--python-home` | launcher：指定 Python home（默认当前解释器；用于目标机与构建机路径不同的场景） | `""` |
| `--keep-launcher-source` | launcher：保留生成的 launcher.c（排障用） | `False` |
| `--launcher-product` | launcher：EXE 版本资源 ProductName（默认输出文件名） | `""` |
| `--launcher-company` | launcher：EXE 版本资源 CompanyName（默认 ApeLock） | `""` |
| `--launcher-description` | launcher：EXE 版本资源 FileDescription（默认输出文件名） | `""` |
| `--launcher-file-version` | launcher：EXE 版本资源版本号（默认 ApeLock 版本，如 1.11.92） | `""` |
| `--launcher-copyright` | launcher：EXE 版本资源 LegalCopyright（可选） | `""` |
| `--extra` | 追加给打包工具的参数（可重复） | `[]` |
| `--allow-untested-nuitka` | 放行支持范围外/未实测的 Nuitka 版本（默认 fail-closed；也可用 APELOCK_NUITKA_ALLOW_UNTESTED=1） | `False` |
| `--lang` | 源码语言（默认按扩展名自动识别） ｜ 可选: `auto`, `python`, `java`, `csharp` | `"auto"` |
| `--rounds` | PRF 加壳轮数（默认 2；仅 Python） | `2` |
| `--cipher` | 加密算法：prf=标准库流加密（默认），aes=AES-256-GCM（仅 Python） ｜ 可选: `prf`, `aes` | `"prf"` |
| `--strings` | 启用字符串常量加密（替换+独立解码器） | `False` |
| `--clike-arith` | Java/C#：AST 级整数常量算术混淆（源码级，非字节码加密） | `False` |
| `--clike-flatten` | Java/C#：保守 if/else 链状态机平坦化（源码级，非虚拟化） | `False` |
| `--bind-data` | v1.11.9：绑定到数据文件（内容 SHA256 参与密钥派生；运行端需同路径文件） | `""` |
| `--bcc-functions` | v1.11.9 BCC：函数级 C 编译（逗号分隔函数名；auto/* = 自动选择全部可提取函数；Nuitka --module 编译为 .pyd） | `""` |
| `--obf-mode` | v1.11.9：混淆强度（PRF 轮数 fast=1/default=2/strong=4）；arith=整数常量算术混淆（AST 级，+PRF 2 轮；仅 Python） ｜ 可选: `fast`, `default`, `strong`, `arith` | `"default"` |
| `--obf-code` | 代码混淆级别（默认 1）：0/1=现行字节码加壳；2=属性链改写（obj.attr → getattr/setattr + 加密属性名；仅 Python） ｜ 可选: `0`, `1`, `2` | `1` |
| `--wrap-mode` | v1.11.18 反 trace 包裹层：净化未捕获异常栈，隐藏加载器路径与 <apelock*> 内部帧（仅 Python；不是 anti-debug，不阻止调试器附着） | `False` |
| `--runtime-patch` | v1.11.18 运行期补丁点：构建期读入 FILE（可信源码），载荷启动时在 dyn 运行时之后执行一次，可包装 _apDyn/_apDk/_apKs/_apRf 等（仅 Python） | `""` |
| `--hooks-dir` | v1.11.72 按模块脚本补丁目录（默认自动发现项目根的 .hooks/；也可设 APELOCK_HOOKS_DIR）。pkg/card.py 匹配 DIR/pkg.card.py 或 DIR/pkg/card.py；只注入对应模块（仅 Python） | `""` |
| `--jit` | 兼容占位：当前版本不生成 JIT 机器码，构建时告警；性能需求请用 --bcc-functions 或 --vm | `False` |
| `--mix-str` | v1.11.7 Mix String：字符串拆散为 XOR bytes 内联（优先于 --strings；marshal/strings 无明文残留） | `False` |
| `--strings-include` | 只加密匹配的字符串常量（仅 Python） | `""` |
| `--strings-exclude` | 不加密匹配的字符串常量（仅 Python，优先于 include） | `""` |
| `--strings-min-len` | 最短加密长度（默认 1；仅 Python） | `1` |
| `--rename` | 启用保守本地变量重命名 | `False` |
| `--rename-params` | Java/C# 同时重命名方法参数（默认关闭：避免命名参数/框架绑定失效） | `False` |
| `--expiry` | 有效期（仅 Python）：YYYY-MM-DD，或相对天数 30 / +30 / .30 / 30d | `""` |
| `--bind` | 绑定机器指纹（仅 Python） | `""` |
| `--license` | 启用许可证校验（仅 Python） | `""` |
| `--lic-name` | 许可证文件名（默认 <产物名>.lic；仅 Python） | `""` |
| `--customer` | v1.11.21 按客户派生密钥：不同客户的同源码产物密钥空间隔离（rt py 进 ctx；rt c 折入 mask）；授权运营按客户归组签发 | `""` |
| `--use-runtime` | v1.11.21 使用预组装的 apelock_runtime 目录（runtime-pack 产物/CI 下载件），构建机不再需要本地编译 C 运行时（--rt c 时复制到产物目录） | `""` |
| `--platform` | v1.11.67 目标平台（对齐 PyArmor gen --platform；仅 --rt c）：PyArmor 标准名如 windows.x86_64 / linux.aarch64 / darwin.arm64，旧写法如 linux-aarch64 / win-amd64 / 3.12-win_amd64；可重复或用逗号分隔。从运行时目录挑选匹配 ABI 并裁剪其余，缺失则构建期 fail-closed（不做交叉编译）。用 `apelock list-platforms` 查看可识别名 | `[]` |
| `--runtime-name` | 运行包名（默认 apelock_runtime）。改掉可去除最省事的识别特征（grep apelock_runtime）；须为合法包名，且不得与已安装模块同名。产物目录与存根 import 同步改名 | `""` |
| `--lic-wrap` | v1.11.15 授权信封：构建时不绑定机器，载荷密钥含盐派生因子（不进产物）；交付后 ops issue --bind FP --salt salt.bin 逐机签发 .lic（编译后一机一码，加密级绑定；需 --license） | `False` |
| `--rt` | v1.11.28 默认 c=C 运行时（解密在签名原生代码内，硬保护）；py=纯 Python（防篡改能力弱，需明示选择） ｜ 可选: `py`, `c` | `"c"` |
| `--payload-mode` | v1.11.30 载荷格式：compact=lzma+轮间免b64+b85（默认，体积约省一半）；legacy=zlib+全b64（仅目标机使用旧版 C 运行时时需要） ｜ 可选: `compact`, `legacy` | `"compact"` |
| `--allow-unsigned-runtime` | v1.11.34 P1-6：允许用未签名 C 运行时打包（默认拒绝——无签名运行时可被整包替换绕过原生门禁） | `False` |
| `--salt` | C 运行时 salt.bin 路径（仅 Python） | `""` |
| `--keep-docs` | Python 保留 docstring/assert；Java/C# 保留注释 | `False` |
| `--keep-annotations` | v1.11.28 保留函数签名类型注解（默认剥离，降低dump 后还原可读性） | `False` |
| `--hook-check-interval` | v1.11.28 周期反 hook 复检间隔秒数（0=随 --lic-check-interval；反 hook 从一次性变持续） | `0` |
| `--outer-key-url` | v1.11.28 外部密钥在线下发 URL（https；运行端每次启动拉取，离线/失败拒绝运行，授权机器无法离线重推导密钥；与 --outer-key 互斥） | `""` |
| `--high-security` | v1.11.55 高安全档（反破解 P0-1）：禁用 --outer-key/--outer-key-file 本地密钥分支，强制 --outer-key-url + Ed25519 短期票据（绑机器指纹/TTL/可撤销）；必须同时给 --ticket-pub（32B 裸公钥 hex）。攻击者拷走产物到未授权机器无法解密。 | `False` |
| `--ticket-pub` | v1.11.55：票据验签公钥（64 位 hex 裸公钥；与票据服务端签名私钥配对）。--high-security 必填；公钥可随产物分发。 | `""` |
| `--ticket-product` | v1.11.55：票据绑定的产品标识（运行端校验票据 prd 字段；建议填 --product 同名） | `""` |
| `--no-imports` | 不保留顶层 import 明文（会破坏打包工具依赖分析；仅 Python） | `False` |
| `--anti-debug` | 运行时检测调试器（仅 Python） | `False` |
| `--no-verify` | 跳过构建自验证 | `False` |
| `--no-self-bind` | 冻结/归档分发（PyInstaller、zipapp、PEX）时关闭文件自绑定两层加壳：运行时读不到自身 .py 源文件。package 命令自动设置；手工冻结 locked .py 时需显式指定 | `False` |
| `--keybind` | 【加固2/3】载荷与字符串密钥绑定机器指纹（仅 Python，须同时 --bind） | `False` |
| `--no-anti-hook` | 【加固4】关闭运行环境完整性检测（默认开启；仅 Python） | `False` |
| `--rename-global` | 【加固5】跨模块符号重命名（仅 Python，dir 模式） | `False` |
| `--rft` | 启用完整项目级 RFT（模块/方法/类属性/__all__；仅 Python dir） | `False` |
| `--rft-methods` | RFT 同时重命名安全的方法（仅 Python dir） | `False` |
| `--rft-attributes` | RFT 同时重命名安全的类属性（仅 Python dir） | `False` |
| `--rft-all` | 重命名 __all__ 中导出的名字，并展开 * 导入别名（仅 Python dir） | `False` |
| `--rft-exclude` | 不参与 RFT 的名字/正则（可重复） | `[]` |
| `--flatten` | 控制流平坦化（函数级状态机；仅 Python） | `False` |
| `--flatten-min-blocks` | 至少 N 个基本块才平坦化（默认 2） | `2` |
| `--assert-call` | 函数代码令牌断言（发现运行时替换；仅 Python） | `False` |
| `--assert-import` | 项目模块只允许从锁定目录导入（仅 Python dir） | `False` |
| `--private` | 清理加载器内部变量并隐藏 dir() 私有名（仅 Python） | `False` |
| `--restrict` | 严格模式 = assert-call + assert-import + private（仅 Python） | `False` |
| `--anti-dump` | 解密后擦除中间缓冲（仅 Python；C 运行时也会擦除密钥） | `False` |
| `--vm` | v0.9：VM 化 dyn 白名单函数（随机化 ISA；构建端 3.11–3.14，其中 C-VM 子集在 3.11–3.14 均可用） | `False` |
| `--dyn` | 函数级动态加解密：cache=首调解密+缓存 / strict=每次调用解密+用后擦除（条目加密基于 PRF 层，要求 --cipher prf；rt py 与 rt c 均支持，C 运行时负责载荷解密/门禁） ｜ 可选: `off`, `cache`, `strict` | `"off"` |
| `--lic-check-interval` | 周期验权间隔秒数（0=关闭；需 --license，仅 --rt py；运行中重校验有效期/绑定并检测许可证文件被更换） | `0` |
| `--java-release` | Java 编译自验证传给 javac 的 --release 版本（如 11） | `""` |
| `--protect-config` | 函数保护清单 apelock.toml（[protect.dyn/vm/flatten] include/exclude/require；默认自构建文件向上查找） | `""` |
| `--asset-seed-file` | v1.2 资源保护：生成/读取 32B 代码侧资产种子（加密进载荷；资源容器用 --code-seed @该文件 打包后，只能被本产物解锁） | `""` |
| `--proc-mitigation` | v1.8：进程缓解策略（Windows 禁传统扩展点 DLL 注入面；用户态，非驱动级） | `False` |
| `--smoke` | 构建后冒烟：启动产物 SEC 秒（存活或 rc=0 通过）；0=关闭 | `0.0` |
| `--msg-lang` | v1.11 L16：加载器门禁拒绝消息语言（zh=中文默认 / en=英文；退出码不变） ｜ 可选: `zh`, `en` | `"zh"` |
| `--anti-vm` | 拒绝在常见虚拟机/沙箱中运行（仅 Python；可能误报） | `False` |
| `--fp-components` | 机器指纹组件：base,disk,ip,domain（默认 base） | `"base"` |
| `--time-source` | 有效期取时来源（默认 system） ｜ 可选: `system`, `ntp`, `http` | `"system"` |
| `--time-url` | HTTP 时间源（--time-source http） | `""` |
| `--time-server` | NTP 服务器（--time-source ntp，默认 pool.ntp.org） | `""` |
| `--time-fallback` | 外部时间源失败策略（默认 fail-closed） ｜ 可选: `fail`, `system` | `"fail"` |
| `--outer-key` | 外部密钥文件（32 字节；构建后不写入产物） | `""` |
| `--outer-key-file` | 运行端读取的外部密钥文件名（默认 <产物名>.key） | `""` |
| `--outer-key-env` | 运行端读取外部密钥的环境变量名 | `"APELOCK_OUTER_KEY"` |
| `--revoke-file` | 吊销许可证 ID 列表（每行一个，# 注释） | `""` |
| `--product` | 许可证产品名校验（可选） | `""` |
| `--seed` | 随机种子（复现构建） | — |
| `--quiet` | 精简输出 | `False` |
| `--ci` | CI 模式（非交互；输出机器可读摘要） | `False` |
| `--config` | 构建钩子配置 apelock.json（默认自动向上查找） | `""` |
| `--no-hooks` | 不执行 apelock.json 中的 pre_build/post_build 钩子 | `False` |
| `--trace` | 生成 apelock.trace.log（构建期逐文件诊断明细） | `False` |
| `--rft-only` | 只输出纯重命名源码（无加载器/无运行时/可逆），3.9+ 构建端；与加载器选项互斥 | `False` |

### `apelock ds`

(ext) Java 动态解密架构 spike（实验，非生产加固）

_（无额外参数）_

##### `ds probe`

检查 java/javac/jar 是否就绪

_（无额外参数）_

##### `ds pack`

加密 jar 内 class 并注入启动 loader

| 参数 | 说明 | 默认值 |
|---|---|---|
| `INPUT.jar` *(位置参数)* | — | — |
| `-o`, `--output` | — | — |
| `--main` | 主类（默认读 MANIFEST 的 Main-Class） | `""` |
| `--secret-env` | 运行 jar 时读取密钥的环境变量名 | `"APELOCK_DS_KEY"` |
| `--secret-file` | 从文件读取 base64 密钥（文件权限建议 0600） | `""` |
| `--generate-secret` | 现场生成密钥并打印；需自行设置到运行环境 | `False` |

### `apelock dir`

(legacy) 批量混淆目录（可混合 Python/Java/C#）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `srcdir` *(位置参数)* | 源码目录 | — |
| `-d`, `--outdir` | 输出目录（默认 <srcdir>/locked） | — |
| `--keep-names` | Python 输出保留原文件名（包内相对导入必须用；Java/C# 始终保留）；v1.11.72 起同时稳定包级公开 API：__all__ 与包 __init__ 的 re-export 名不参与 RFT（优先于 --rft-all） | `False` |
| `--native-modules` | 方案 F：匹配的 .py 改用 Nuitka 编译为扩展模块（.pyd/.so）放进输出目录树，不输出 .py 源；需 --keep-names。可重复 | `[]` |
| `--nuitka-arg` | 传给 Nuitka 的附加参数（配合 --native-modules） | `[]` |
| `--exclude` | v1.11.67 跳过匹配的文件/目录（对齐 PyArmor gen --exclude）：fnmatch 语法，匹配相对路径或文件名，可重复。如 --exclude 'tests/*' --exclude '*.pb.py' | `[]` |
| `--jobs` | 并行构建进程数（迭代 3；0 = CPU 数，上限 8；默认 1 = 串行现行行为；串/并产物逐字节一致） | `1` |
| `--lang` | 源码语言（默认按扩展名自动识别） ｜ 可选: `auto`, `python`, `java`, `csharp` | `"auto"` |
| `--rounds` | PRF 加壳轮数（默认 2；仅 Python） | `2` |
| `--cipher` | 加密算法：prf=标准库流加密（默认），aes=AES-256-GCM（仅 Python） ｜ 可选: `prf`, `aes` | `"prf"` |
| `--strings` | 启用字符串常量加密（替换+独立解码器） | `False` |
| `--clike-arith` | Java/C#：AST 级整数常量算术混淆（源码级，非字节码加密） | `False` |
| `--clike-flatten` | Java/C#：保守 if/else 链状态机平坦化（源码级，非虚拟化） | `False` |
| `--bind-data` | v1.11.9：绑定到数据文件（内容 SHA256 参与密钥派生；运行端需同路径文件） | `""` |
| `--bcc-functions` | v1.11.9 BCC：函数级 C 编译（逗号分隔函数名；auto/* = 自动选择全部可提取函数；Nuitka --module 编译为 .pyd） | `""` |
| `--obf-mode` | v1.11.9：混淆强度（PRF 轮数 fast=1/default=2/strong=4）；arith=整数常量算术混淆（AST 级，+PRF 2 轮；仅 Python） ｜ 可选: `fast`, `default`, `strong`, `arith` | `"default"` |
| `--obf-code` | 代码混淆级别（默认 1）：0/1=现行字节码加壳；2=属性链改写（obj.attr → getattr/setattr + 加密属性名；仅 Python） ｜ 可选: `0`, `1`, `2` | `1` |
| `--wrap-mode` | v1.11.18 反 trace 包裹层：净化未捕获异常栈，隐藏加载器路径与 <apelock*> 内部帧（仅 Python；不是 anti-debug，不阻止调试器附着） | `False` |
| `--runtime-patch` | v1.11.18 运行期补丁点：构建期读入 FILE（可信源码），载荷启动时在 dyn 运行时之后执行一次，可包装 _apDyn/_apDk/_apKs/_apRf 等（仅 Python） | `""` |
| `--hooks-dir` | v1.11.72 按模块脚本补丁目录（默认自动发现项目根的 .hooks/；也可设 APELOCK_HOOKS_DIR）。pkg/card.py 匹配 DIR/pkg.card.py 或 DIR/pkg/card.py；只注入对应模块（仅 Python） | `""` |
| `--jit` | 兼容占位：当前版本不生成 JIT 机器码，构建时告警；性能需求请用 --bcc-functions 或 --vm | `False` |
| `--mix-str` | v1.11.7 Mix String：字符串拆散为 XOR bytes 内联（优先于 --strings；marshal/strings 无明文残留） | `False` |
| `--strings-include` | 只加密匹配的字符串常量（仅 Python） | `""` |
| `--strings-exclude` | 不加密匹配的字符串常量（仅 Python，优先于 include） | `""` |
| `--strings-min-len` | 最短加密长度（默认 1；仅 Python） | `1` |
| `--rename` | 启用保守本地变量重命名 | `False` |
| `--rename-params` | Java/C# 同时重命名方法参数（默认关闭：避免命名参数/框架绑定失效） | `False` |
| `--expiry` | 有效期（仅 Python）：YYYY-MM-DD，或相对天数 30 / +30 / .30 / 30d | `""` |
| `--bind` | 绑定机器指纹（仅 Python） | `""` |
| `--license` | 启用许可证校验（仅 Python） | `""` |
| `--lic-name` | 许可证文件名（默认 <产物名>.lic；仅 Python） | `""` |
| `--customer` | v1.11.21 按客户派生密钥：不同客户的同源码产物密钥空间隔离（rt py 进 ctx；rt c 折入 mask）；授权运营按客户归组签发 | `""` |
| `--use-runtime` | v1.11.21 使用预组装的 apelock_runtime 目录（runtime-pack 产物/CI 下载件），构建机不再需要本地编译 C 运行时（--rt c 时复制到产物目录） | `""` |
| `--platform` | v1.11.67 目标平台（对齐 PyArmor gen --platform；仅 --rt c）：PyArmor 标准名如 windows.x86_64 / linux.aarch64 / darwin.arm64，旧写法如 linux-aarch64 / win-amd64 / 3.12-win_amd64；可重复或用逗号分隔。从运行时目录挑选匹配 ABI 并裁剪其余，缺失则构建期 fail-closed（不做交叉编译）。用 `apelock list-platforms` 查看可识别名 | `[]` |
| `--runtime-name` | 运行包名（默认 apelock_runtime）。改掉可去除最省事的识别特征（grep apelock_runtime）；须为合法包名，且不得与已安装模块同名。产物目录与存根 import 同步改名 | `""` |
| `--lic-wrap` | v1.11.15 授权信封：构建时不绑定机器，载荷密钥含盐派生因子（不进产物）；交付后 ops issue --bind FP --salt salt.bin 逐机签发 .lic（编译后一机一码，加密级绑定；需 --license） | `False` |
| `--rt` | v1.11.28 默认 c=C 运行时（解密在签名原生代码内，硬保护）；py=纯 Python（防篡改能力弱，需明示选择） ｜ 可选: `py`, `c` | `"c"` |
| `--payload-mode` | v1.11.30 载荷格式：compact=lzma+轮间免b64+b85（默认，体积约省一半）；legacy=zlib+全b64（仅目标机使用旧版 C 运行时时需要） ｜ 可选: `compact`, `legacy` | `"compact"` |
| `--allow-unsigned-runtime` | v1.11.34 P1-6：允许用未签名 C 运行时打包（默认拒绝——无签名运行时可被整包替换绕过原生门禁） | `False` |
| `--salt` | C 运行时 salt.bin 路径（仅 Python） | `""` |
| `--keep-docs` | Python 保留 docstring/assert；Java/C# 保留注释 | `False` |
| `--keep-annotations` | v1.11.28 保留函数签名类型注解（默认剥离，降低dump 后还原可读性） | `False` |
| `--hook-check-interval` | v1.11.28 周期反 hook 复检间隔秒数（0=随 --lic-check-interval；反 hook 从一次性变持续） | `0` |
| `--outer-key-url` | v1.11.28 外部密钥在线下发 URL（https；运行端每次启动拉取，离线/失败拒绝运行，授权机器无法离线重推导密钥；与 --outer-key 互斥） | `""` |
| `--high-security` | v1.11.55 高安全档（反破解 P0-1）：禁用 --outer-key/--outer-key-file 本地密钥分支，强制 --outer-key-url + Ed25519 短期票据（绑机器指纹/TTL/可撤销）；必须同时给 --ticket-pub（32B 裸公钥 hex）。攻击者拷走产物到未授权机器无法解密。 | `False` |
| `--ticket-pub` | v1.11.55：票据验签公钥（64 位 hex 裸公钥；与票据服务端签名私钥配对）。--high-security 必填；公钥可随产物分发。 | `""` |
| `--ticket-product` | v1.11.55：票据绑定的产品标识（运行端校验票据 prd 字段；建议填 --product 同名） | `""` |
| `--no-imports` | 不保留顶层 import 明文（会破坏打包工具依赖分析；仅 Python） | `False` |
| `--anti-debug` | 运行时检测调试器（仅 Python） | `False` |
| `--no-verify` | 跳过构建自验证 | `False` |
| `--no-self-bind` | 冻结/归档分发（PyInstaller、zipapp、PEX）时关闭文件自绑定两层加壳：运行时读不到自身 .py 源文件。package 命令自动设置；手工冻结 locked .py 时需显式指定 | `False` |
| `--keybind` | 【加固2/3】载荷与字符串密钥绑定机器指纹（仅 Python，须同时 --bind） | `False` |
| `--no-anti-hook` | 【加固4】关闭运行环境完整性检测（默认开启；仅 Python） | `False` |
| `--rename-global` | 【加固5】跨模块符号重命名（仅 Python，dir 模式） | `False` |
| `--rft` | 启用完整项目级 RFT（模块/方法/类属性/__all__；仅 Python dir） | `False` |
| `--rft-methods` | RFT 同时重命名安全的方法（仅 Python dir） | `False` |
| `--rft-attributes` | RFT 同时重命名安全的类属性（仅 Python dir） | `False` |
| `--rft-all` | 重命名 __all__ 中导出的名字，并展开 * 导入别名（仅 Python dir） | `False` |
| `--rft-exclude` | 不参与 RFT 的名字/正则（可重复） | `[]` |
| `--flatten` | 控制流平坦化（函数级状态机；仅 Python） | `False` |
| `--flatten-min-blocks` | 至少 N 个基本块才平坦化（默认 2） | `2` |
| `--assert-call` | 函数代码令牌断言（发现运行时替换；仅 Python） | `False` |
| `--assert-import` | 项目模块只允许从锁定目录导入（仅 Python dir） | `False` |
| `--private` | 清理加载器内部变量并隐藏 dir() 私有名（仅 Python） | `False` |
| `--restrict` | 严格模式 = assert-call + assert-import + private（仅 Python） | `False` |
| `--anti-dump` | 解密后擦除中间缓冲（仅 Python；C 运行时也会擦除密钥） | `False` |
| `--vm` | v0.9：VM 化 dyn 白名单函数（随机化 ISA；构建端 3.11–3.14，其中 C-VM 子集在 3.11–3.14 均可用） | `False` |
| `--dyn` | 函数级动态加解密：cache=首调解密+缓存 / strict=每次调用解密+用后擦除（条目加密基于 PRF 层，要求 --cipher prf；rt py 与 rt c 均支持，C 运行时负责载荷解密/门禁） ｜ 可选: `off`, `cache`, `strict` | `"off"` |
| `--lic-check-interval` | 周期验权间隔秒数（0=关闭；需 --license，仅 --rt py；运行中重校验有效期/绑定并检测许可证文件被更换） | `0` |
| `--java-release` | Java 编译自验证传给 javac 的 --release 版本（如 11） | `""` |
| `--protect-config` | 函数保护清单 apelock.toml（[protect.dyn/vm/flatten] include/exclude/require；默认自构建文件向上查找） | `""` |
| `--asset-seed-file` | v1.2 资源保护：生成/读取 32B 代码侧资产种子（加密进载荷；资源容器用 --code-seed @该文件 打包后，只能被本产物解锁） | `""` |
| `--proc-mitigation` | v1.8：进程缓解策略（Windows 禁传统扩展点 DLL 注入面；用户态，非驱动级） | `False` |
| `--smoke` | 构建后冒烟：启动产物 SEC 秒（存活或 rc=0 通过）；0=关闭 | `0.0` |
| `--msg-lang` | v1.11 L16：加载器门禁拒绝消息语言（zh=中文默认 / en=英文；退出码不变） ｜ 可选: `zh`, `en` | `"zh"` |
| `--anti-vm` | 拒绝在常见虚拟机/沙箱中运行（仅 Python；可能误报） | `False` |
| `--fp-components` | 机器指纹组件：base,disk,ip,domain（默认 base） | `"base"` |
| `--time-source` | 有效期取时来源（默认 system） ｜ 可选: `system`, `ntp`, `http` | `"system"` |
| `--time-url` | HTTP 时间源（--time-source http） | `""` |
| `--time-server` | NTP 服务器（--time-source ntp，默认 pool.ntp.org） | `""` |
| `--time-fallback` | 外部时间源失败策略（默认 fail-closed） ｜ 可选: `fail`, `system` | `"fail"` |
| `--outer-key` | 外部密钥文件（32 字节；构建后不写入产物） | `""` |
| `--outer-key-file` | 运行端读取的外部密钥文件名（默认 <产物名>.key） | `""` |
| `--outer-key-env` | 运行端读取外部密钥的环境变量名 | `"APELOCK_OUTER_KEY"` |
| `--revoke-file` | 吊销许可证 ID 列表（每行一个，# 注释） | `""` |
| `--product` | 许可证产品名校验（可选） | `""` |
| `--seed` | 随机种子（复现构建） | — |
| `--quiet` | 精简输出 | `False` |
| `--ci` | CI 模式（非交互；输出机器可读摘要） | `False` |
| `--config` | 构建钩子配置 apelock.json（默认自动向上查找） | `""` |
| `--no-hooks` | 不执行 apelock.json 中的 pre_build/post_build 钩子 | `False` |
| `--trace` | 生成 apelock.trace.log（构建期逐文件诊断明细） | `False` |
| `--rft-only` | 只输出纯重命名源码（无加载器/无运行时/可逆），3.9+ 构建端；与加载器选项互斥 | `False` |

### `apelock genkeys`

(legacy) 生成 Ed25519 密钥对（需 cryptography）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `-d`, `--dir` | 输出目录 | `"apelock_keys"` |
| `--force` | 密钥已存在时仍覆盖（会让既有许可证/产物公钥失效；旧密钥请先备份） | `False` |

### `apelock manifest`

(legacy) 构建清单签名/校验（apelock_manifest.json）

_（无额外参数）_

##### `manifest sign`

用 Ed25519 私钥签名构建清单（写 .sig）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `DIR` *(位置参数)* | 含 apelock_manifest.json 的目录 | — |
| `--key` | 签发私钥（只读，不落盘） | — |

##### `manifest verify`

校验构建清单签名与文件 SHA-256

| 参数 | 说明 | 默认值 |
|---|---|---|
| `DIR` *(位置参数)* | 含 apelock_manifest.json 的目录 | — |
| `--pubkey` | 验签公钥；清单带 .sig 时缺失即 fail-closed | `""` |
| `--no-files` | 只验签，不重算文件哈希 | `False` |
| `--json` | 机器可读输出 | `False` |

### `apelock sign`

(legacy) 签发许可证 .lic（需 cryptography）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--key` | 私钥 PEM 路径 | — |
| `--product` | 产品名 | `"apelock-protected"` |
| `--expiry` | 有效期 | `""` |
| `--bind` | 绑定机器指纹 | `""` |
| `--notes` | 备注（客户名等） | `""` |
| `--license-id` | 许可证 ID（用于吊销/续期追踪） | `""` |
| `--not-before` | 生效日期（v3 许可证） | `""` |
| `--features` | 功能位（v3 许可证，预留） | `""` |
| `--bcc-dir` | 扫描目录内 *_bcc.pyd/*.so 生成 bcc=<fn>:<sha> features | `""` |
| `--lic-version` | 许可证格式版本（默认 4=LIC4；3=回退旧 v3，兼容旧验证端） ｜ 可选: `3`, `4` | `4` |
| `-o`, `--output` | 输出 .lic 路径 | `""` |

### `apelock sign-exe`

(legacy) Authenticode 代码签名（signtool/osslsigncode；CI secrets）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `FILE` *(位置参数)* | — | — |
| `--pfx` | 代码签名证书 .pfx（自备；仓库不持有证书） | `""` |
| `--pfx-env` | 从环境变量读取 PFX 路径（CI 推荐） | `""` |
| `--pfx-b64-env` | 从环境变量读取 base64 PFX（默认 APEBOX_PFX_B64） | `""` |
| `--pwd-env` | PFX 密码所在环境变量（默认 APEBOX_PFX_PWD） | `"APEBOX_PFX_PWD"` |
| `--timestamp` | RFC 3161 时间戳服务（默认 DigiCert） | `""` |
| `--no-timestamp` | 不添加时间戳（离线/内网） | `False` |
| `--desc` | 签名描述 | `""` |
| `--tool` | 显式指定 signtool/osslsigncode 路径 | `""` |
| `--require-verify` | 签名后验证失败即返回非 0（CI 推荐） | `False` |
| `--dry-run` | 只打印命令（密码脱敏），不执行 | `False` |

### `apelock licserver`

(legacy) License Server（吊销/清单/Token 认证/限流/宽限可配；默认 127.0.0.1，生产挂 HTTPS 反代）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--key` | Ed25519 私钥（/api/issue 与 /api/renew 需要） | `""` |
| `--pubkey` | Ed25519 公钥（/api/validate 与 /api/renew 验签） | `""` |
| `--port` | — | `8700` |
| `--product` | — | `"APP"` |
| `--salt` | salt.bin；配置后 /api/issue /api/renew 会自动为绑定许可证嵌入 lic-wrap 授权信封 | `""` |
| `--host` | 监听地址（默认 127.0.0.1；0.0.0.0 须自担暴露面，生产建议反代） | `"127.0.0.1"` |
| `--grace-days` | 续期宽限期天数（旧证过期 N 天内可自助续期，默认 30） | `30` |
| `--revoke-file` | 吊销清单文件（ops revoke 格式，可预置） | `""` |
| `--state-dir` | 状态目录（issued.jsonl 签发记录 + revoke.txt） | `""` |
| `--token` | API 令牌（设置后除 /health 外要求 X-ApeLock-Token 头；也可用环境变量 APELOCK_LIC_TOKEN） | `""` |
| `--rate-limit` | 每 IP 每分钟请求上限（默认 60，0=不限） | `60` |
| `--allow-open-issue` | 豁免签发/吊销的强制认证（仅限内网调试；默认拒绝——无 token 时 /api/issue、/api/revoke 返回 403） | `False` |
| `--trust-proxy` | 信任 X-Forwarded-For 首段作为限流键（挂反向代理时开启；否则该头可伪造限流键） | `False` |
| `--client-token` | 客户端角色令牌（仅 validate/renew；环境变量 APELOCK_CLIENT_TOKEN）——与 --token 分离管理 | `""` |

### `apelock runtime-pack`

(legacy) v1.11.21：多 Python/平台运行时组装（对标 gen runtime；多 ABI 共存一目录）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--from` | 预编译运行时根目录（CI runtime-matrix 产物/本地 build_runtime 汇集；含 apelockrt.*.pyd/so） | — |
| `-o`, `--output` | — | `"apelock_runtime"` |
| `--py` | Python 标签子串过滤（如 3.9；可重复） | `[]` |
| `--platform` | 平台子串过滤（如 win/linux；可重复） | `[]` |

### `apelock env`

(legacy) v1.11.21：构建环境摘要（doctor 轻量版，CI 友好）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--json` | — | `False` |

### `apelock kms`

(legacy) v1.11.25：KMS 后端连通性测试（file/env/http/vault）

_（无额外参数）_

### `apelock webui`

(ext) 启动本地 WebUI（构建/签发/doctor，127.0.0.1）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--port` | — | `8686` |

### `apelock center`

(ext) 打包分发中心 HTTP API（提交构建/签发/吊销/下载；复用 MCP 工具实现）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--host` | 监听地址（默认 127.0.0.1；0.0.0.0 须自担暴露面） | `"127.0.0.1"` |
| `--trusted-proxy` | 可信反向代理地址/CIDR（可多次，或用逗号分隔的 APELOCK_TRUSTED_PROXIES）；仅当直连对端属于该集合时才解析 X-Forwarded-For | `[]` |
| `--port` | — | `8800` |
| `--token` | API 令牌（设置后除 /api/health 外要求 X-ApeLock-Token 头；也可用 APELOCK_API_TOKEN） | `""` |
| `--data-dir` | 产物存储目录（默认 <项目>/data/packaging） | `""` |
| `--keys-dir` | License 密钥目录（默认 <项目>/keys） | `""` |
| `--admin-user` | 初始管理员用户名（账户库为空时创建） | `"admin"` |
| `--admin-pass` | 初始管理员口令（缺省随机生成并打印一次；也可用 APELOCK_ADMIN_PASS） | `""` |
| `--build-sandbox` | v1.11.36 P1：构建隔离（docker=一次性容器） ｜ 可选: `local`, `docker` | `"local"` |
| `--build-workers` | 构建并发线程数 | `2` |
| `--multi-tenant` | v1.11.39：启用多租户 SaaS 模式（租户注册/隔离/路由） | `False` |
| `--force-secure-cookies` | v1.11.48：强制会话 cookie 带 Secure 属性（TLS 在白名单之外的代理侧终结时使用） | `False` |
| `--allow-open-trial` | 启用未认证的公开试用签发（默认关闭；开启后仍强制 machine_fp/产品白名单/≤14 天） | `False` |

### `apelock fingerprint`

(legacy) 打印本机机器指纹

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--components` | 指纹组件：base,disk,ip,domain（默认 base） | `"base"` |

### `apelock native`

(legacy) 用 Nuitka 把「门禁 + 用户脚本」编译为原生可执行文件（P0）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `input` *(位置参数)* | 输入 Python 脚本（--module 模式可省） | — |
| `--output-dir` | Nuitka 输出目录（默认 dist） | `"dist"` |
| `--output-name` | 可执行文件名（可选） | `""` |
| `--module` | 方案 F：把指定 .py 编译为可 import 的扩展模块（.pyd/.so，模块级不可逆）；可重复，与 onefile/standalone/output-name 互斥 | `[]` |
| `--module-engine` | --module 的编译引擎（默认 nuitka；cython 为 Apache-2.0 的第二引擎，只覆盖可静态编译的 Python 子集） ｜ 可选: `nuitka`, `cython` | `"nuitka"` |
| `--onefile` | 生成单文件可执行程序（Nuitka --onefile） | `False` |
| `--standalone` | 生成独立目录（Nuitka --standalone；默认即此模式） | `False` |
| `--assets` | 资源容器 .ape 自动 --include-data-files 打入单文件 | `[]` |
| `--nuitka-arg` | 追加给 Nuitka 的参数（可重复） | `[]` |
| `--allow-untested-nuitka` | 放行支持范围外/未实测的 Nuitka 版本（默认 fail-closed；也可用 APELOCK_NUITKA_ALLOW_UNTESTED=1） | `False` |
| `--keep-source` | 保留合并后的源码到输出目录（排障用，含明文门禁） | `False` |
| `--lang` | 源码语言（默认按扩展名自动识别） ｜ 可选: `auto`, `python`, `java`, `csharp` | `"auto"` |
| `--rounds` | PRF 加壳轮数（默认 2；仅 Python） | `2` |
| `--cipher` | 加密算法：prf=标准库流加密（默认），aes=AES-256-GCM（仅 Python） ｜ 可选: `prf`, `aes` | `"prf"` |
| `--strings` | 启用字符串常量加密（替换+独立解码器） | `False` |
| `--clike-arith` | Java/C#：AST 级整数常量算术混淆（源码级，非字节码加密） | `False` |
| `--clike-flatten` | Java/C#：保守 if/else 链状态机平坦化（源码级，非虚拟化） | `False` |
| `--bind-data` | v1.11.9：绑定到数据文件（内容 SHA256 参与密钥派生；运行端需同路径文件） | `""` |
| `--bcc-functions` | v1.11.9 BCC：函数级 C 编译（逗号分隔函数名；auto/* = 自动选择全部可提取函数；Nuitka --module 编译为 .pyd） | `""` |
| `--obf-mode` | v1.11.9：混淆强度（PRF 轮数 fast=1/default=2/strong=4）；arith=整数常量算术混淆（AST 级，+PRF 2 轮；仅 Python） ｜ 可选: `fast`, `default`, `strong`, `arith` | `"default"` |
| `--obf-code` | 代码混淆级别（默认 1）：0/1=现行字节码加壳；2=属性链改写（obj.attr → getattr/setattr + 加密属性名；仅 Python） ｜ 可选: `0`, `1`, `2` | `1` |
| `--wrap-mode` | v1.11.18 反 trace 包裹层：净化未捕获异常栈，隐藏加载器路径与 <apelock*> 内部帧（仅 Python；不是 anti-debug，不阻止调试器附着） | `False` |
| `--runtime-patch` | v1.11.18 运行期补丁点：构建期读入 FILE（可信源码），载荷启动时在 dyn 运行时之后执行一次，可包装 _apDyn/_apDk/_apKs/_apRf 等（仅 Python） | `""` |
| `--hooks-dir` | v1.11.72 按模块脚本补丁目录（默认自动发现项目根的 .hooks/；也可设 APELOCK_HOOKS_DIR）。pkg/card.py 匹配 DIR/pkg.card.py 或 DIR/pkg/card.py；只注入对应模块（仅 Python） | `""` |
| `--jit` | 兼容占位：当前版本不生成 JIT 机器码，构建时告警；性能需求请用 --bcc-functions 或 --vm | `False` |
| `--mix-str` | v1.11.7 Mix String：字符串拆散为 XOR bytes 内联（优先于 --strings；marshal/strings 无明文残留） | `False` |
| `--strings-include` | 只加密匹配的字符串常量（仅 Python） | `""` |
| `--strings-exclude` | 不加密匹配的字符串常量（仅 Python，优先于 include） | `""` |
| `--strings-min-len` | 最短加密长度（默认 1；仅 Python） | `1` |
| `--rename` | 启用保守本地变量重命名 | `False` |
| `--rename-params` | Java/C# 同时重命名方法参数（默认关闭：避免命名参数/框架绑定失效） | `False` |
| `--expiry` | 有效期（仅 Python）：YYYY-MM-DD，或相对天数 30 / +30 / .30 / 30d | `""` |
| `--bind` | 绑定机器指纹（仅 Python） | `""` |
| `--license` | 启用许可证校验（仅 Python） | `""` |
| `--lic-name` | 许可证文件名（默认 <产物名>.lic；仅 Python） | `""` |
| `--customer` | v1.11.21 按客户派生密钥：不同客户的同源码产物密钥空间隔离（rt py 进 ctx；rt c 折入 mask）；授权运营按客户归组签发 | `""` |
| `--use-runtime` | v1.11.21 使用预组装的 apelock_runtime 目录（runtime-pack 产物/CI 下载件），构建机不再需要本地编译 C 运行时（--rt c 时复制到产物目录） | `""` |
| `--platform` | v1.11.67 目标平台（对齐 PyArmor gen --platform；仅 --rt c）：PyArmor 标准名如 windows.x86_64 / linux.aarch64 / darwin.arm64，旧写法如 linux-aarch64 / win-amd64 / 3.12-win_amd64；可重复或用逗号分隔。从运行时目录挑选匹配 ABI 并裁剪其余，缺失则构建期 fail-closed（不做交叉编译）。用 `apelock list-platforms` 查看可识别名 | `[]` |
| `--runtime-name` | 运行包名（默认 apelock_runtime）。改掉可去除最省事的识别特征（grep apelock_runtime）；须为合法包名，且不得与已安装模块同名。产物目录与存根 import 同步改名 | `""` |
| `--lic-wrap` | v1.11.15 授权信封：构建时不绑定机器，载荷密钥含盐派生因子（不进产物）；交付后 ops issue --bind FP --salt salt.bin 逐机签发 .lic（编译后一机一码，加密级绑定；需 --license） | `False` |
| `--rt` | v1.11.28 默认 c=C 运行时（解密在签名原生代码内，硬保护）；py=纯 Python（防篡改能力弱，需明示选择） ｜ 可选: `py`, `c` | `"py"` |
| `--payload-mode` | v1.11.30 载荷格式：compact=lzma+轮间免b64+b85（默认，体积约省一半）；legacy=zlib+全b64（仅目标机使用旧版 C 运行时时需要） ｜ 可选: `compact`, `legacy` | `"compact"` |
| `--allow-unsigned-runtime` | v1.11.34 P1-6：允许用未签名 C 运行时打包（默认拒绝——无签名运行时可被整包替换绕过原生门禁） | `False` |
| `--salt` | C 运行时 salt.bin 路径（仅 Python） | `""` |
| `--keep-docs` | Python 保留 docstring/assert；Java/C# 保留注释 | `False` |
| `--keep-annotations` | v1.11.28 保留函数签名类型注解（默认剥离，降低dump 后还原可读性） | `False` |
| `--hook-check-interval` | v1.11.28 周期反 hook 复检间隔秒数（0=随 --lic-check-interval；反 hook 从一次性变持续） | `0` |
| `--outer-key-url` | v1.11.28 外部密钥在线下发 URL（https；运行端每次启动拉取，离线/失败拒绝运行，授权机器无法离线重推导密钥；与 --outer-key 互斥） | `""` |
| `--high-security` | v1.11.55 高安全档（反破解 P0-1）：禁用 --outer-key/--outer-key-file 本地密钥分支，强制 --outer-key-url + Ed25519 短期票据（绑机器指纹/TTL/可撤销）；必须同时给 --ticket-pub（32B 裸公钥 hex）。攻击者拷走产物到未授权机器无法解密。 | `False` |
| `--ticket-pub` | v1.11.55：票据验签公钥（64 位 hex 裸公钥；与票据服务端签名私钥配对）。--high-security 必填；公钥可随产物分发。 | `""` |
| `--ticket-product` | v1.11.55：票据绑定的产品标识（运行端校验票据 prd 字段；建议填 --product 同名） | `""` |
| `--no-imports` | 不保留顶层 import 明文（会破坏打包工具依赖分析；仅 Python） | `False` |
| `--anti-debug` | 运行时检测调试器（仅 Python） | `False` |
| `--no-verify` | 跳过构建自验证 | `False` |
| `--no-self-bind` | 冻结/归档分发（PyInstaller、zipapp、PEX）时关闭文件自绑定两层加壳：运行时读不到自身 .py 源文件。package 命令自动设置；手工冻结 locked .py 时需显式指定 | `False` |
| `--keybind` | 【加固2/3】载荷与字符串密钥绑定机器指纹（仅 Python，须同时 --bind） | `False` |
| `--no-anti-hook` | 【加固4】关闭运行环境完整性检测（默认开启；仅 Python） | `False` |
| `--rename-global` | 【加固5】跨模块符号重命名（仅 Python，dir 模式） | `False` |
| `--rft` | 启用完整项目级 RFT（模块/方法/类属性/__all__；仅 Python dir） | `False` |
| `--rft-methods` | RFT 同时重命名安全的方法（仅 Python dir） | `False` |
| `--rft-attributes` | RFT 同时重命名安全的类属性（仅 Python dir） | `False` |
| `--rft-all` | 重命名 __all__ 中导出的名字，并展开 * 导入别名（仅 Python dir） | `False` |
| `--rft-exclude` | 不参与 RFT 的名字/正则（可重复） | `[]` |
| `--flatten` | 控制流平坦化（函数级状态机；仅 Python） | `False` |
| `--flatten-min-blocks` | 至少 N 个基本块才平坦化（默认 2） | `2` |
| `--assert-call` | 函数代码令牌断言（发现运行时替换；仅 Python） | `False` |
| `--assert-import` | 项目模块只允许从锁定目录导入（仅 Python dir） | `False` |
| `--private` | 清理加载器内部变量并隐藏 dir() 私有名（仅 Python） | `False` |
| `--restrict` | 严格模式 = assert-call + assert-import + private（仅 Python） | `False` |
| `--anti-dump` | 解密后擦除中间缓冲（仅 Python；C 运行时也会擦除密钥） | `False` |
| `--vm` | v0.9：VM 化 dyn 白名单函数（随机化 ISA；构建端 3.11–3.14，其中 C-VM 子集在 3.11–3.14 均可用） | `False` |
| `--dyn` | 函数级动态加解密：cache=首调解密+缓存 / strict=每次调用解密+用后擦除（条目加密基于 PRF 层，要求 --cipher prf；rt py 与 rt c 均支持，C 运行时负责载荷解密/门禁） ｜ 可选: `off`, `cache`, `strict` | `"off"` |
| `--lic-check-interval` | 周期验权间隔秒数（0=关闭；需 --license，仅 --rt py；运行中重校验有效期/绑定并检测许可证文件被更换） | `0` |
| `--java-release` | Java 编译自验证传给 javac 的 --release 版本（如 11） | `""` |
| `--protect-config` | 函数保护清单 apelock.toml（[protect.dyn/vm/flatten] include/exclude/require；默认自构建文件向上查找） | `""` |
| `--asset-seed-file` | v1.2 资源保护：生成/读取 32B 代码侧资产种子（加密进载荷；资源容器用 --code-seed @该文件 打包后，只能被本产物解锁） | `""` |
| `--proc-mitigation` | v1.8：进程缓解策略（Windows 禁传统扩展点 DLL 注入面；用户态，非驱动级） | `False` |
| `--smoke` | 构建后冒烟：启动产物 SEC 秒（存活或 rc=0 通过）；0=关闭 | `0.0` |
| `--msg-lang` | v1.11 L16：加载器门禁拒绝消息语言（zh=中文默认 / en=英文；退出码不变） ｜ 可选: `zh`, `en` | `"zh"` |
| `--anti-vm` | 拒绝在常见虚拟机/沙箱中运行（仅 Python；可能误报） | `False` |
| `--fp-components` | 机器指纹组件：base,disk,ip,domain（默认 base） | `"base"` |
| `--time-source` | 有效期取时来源（默认 system） ｜ 可选: `system`, `ntp`, `http` | `"system"` |
| `--time-url` | HTTP 时间源（--time-source http） | `""` |
| `--time-server` | NTP 服务器（--time-source ntp，默认 pool.ntp.org） | `""` |
| `--time-fallback` | 外部时间源失败策略（默认 fail-closed） ｜ 可选: `fail`, `system` | `"fail"` |
| `--outer-key` | 外部密钥文件（32 字节；构建后不写入产物） | `""` |
| `--outer-key-file` | 运行端读取的外部密钥文件名（默认 <产物名>.key） | `""` |
| `--outer-key-env` | 运行端读取外部密钥的环境变量名 | `"APELOCK_OUTER_KEY"` |
| `--revoke-file` | 吊销许可证 ID 列表（每行一个，# 注释） | `""` |
| `--product` | 许可证产品名校验（可选） | `""` |
| `--seed` | 随机种子（复现构建） | — |
| `--quiet` | 精简输出 | `False` |
| `--ci` | CI 模式（非交互；输出机器可读摘要） | `False` |
| `--config` | 构建钩子配置 apelock.json（默认自动向上查找） | `""` |
| `--no-hooks` | 不执行 apelock.json 中的 pre_build/post_build 钩子 | `False` |
| `--trace` | 生成 apelock.trace.log（构建期逐文件诊断明细） | `False` |
| `--rft-only` | 只输出纯重命名源码（无加载器/无运行时/可逆），3.9+ 构建端；与加载器选项互斥 | `False` |

### `apelock rust-rt`

(legacy) Rust 运行时工具（MIT）：自检 / fail-closed 校验运行时目录

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--selftest` | 运行内置向量自检（SHA-256/HMAC/PRF-XOR） | `False` |
| `--verify` | fail-closed 校验 apelock_runtime/ 的签名与摘要 | `""` |

### `apelock gui`

(ext) 启动极简 Tkinter 图形界面

_（无额外参数）_

### `apelock build-runtime`

(legacy) 编译 C 运行时（生成 apelock_runtime/ 包）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `-d`, `--dir` | 输出目录 | `"apelock_runtime"` |
| `--salt` | 指定构建盐（64位hex 或 salt.bin 路径）；缺省复用输出目录的 salt.bin | `""` |
| `--new-salt` | 强制换盐；既有产物须重新 pack | `False` |
| `--key` | Ed25519 私钥签名运行时；pack --rt c 时 import 前验签 | `""` |

### `apelock list-platforms`

(legacy) 列出可识别的 --platform 标准名（PyArmor os.arch 写法）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--json` | 输出 JSON | `False` |
| `--runtime-dir` | 附带列出该运行时目录里实际有的 ABI 与架构标签 | `""` |

### `apelock smoke`

(legacy) 产物冒烟：真正启动产物并判定（GUI offscreen / CLI 退出码）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `product` *(位置参数)* | 产物路径（.py 用当前解释器启动，其余直接执行） | — |
| `--seconds` | 观察窗口（默认 5 秒） | `5.0` |
| `--expect` | alive=窗口内仍存活（GUI/服务）；exit=自行退出 ｜ 可选: `alive`, `exit` | `"alive"` |
| `--exit-code` | --expect exit 时期望的退出码（默认 0） | `0` |
| `--no-gui` | 不注入 QT_QPA_PLATFORM=offscreen | `False` |
| `--env` | 附加环境变量（可重复） | `[]` |
| `--wait-output` | stdout 命中正则即判定成功（CLI 产物更强判据） | `""` |
| `--json` | JSON 输出 | `False` |

### `apelock quickstart`

(legacy) 交互式上手向导：回答 3 个问题，产出可复制的交付命令

_（无额外参数）_

### `apelock licgate`

(legacy) 生成 Java/C# 可编译的 .lic 许可证门禁源码（验签+绑定）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--lang` | — ｜ 可选: `java`, `csharp` | — |
| `--pubkey` | Ed25519 公钥（genkeys 的 public.pem） | — |
| `-o`, `--output` | — | — |
| `--product` | — | `""` |
| `--revoke-file` | — | `""` |
| `--lic-name` | 运行端 .lic 文件名（默认 <product>.lic） | `""` |
| `--fp-components` | — | `"base"` |
| `--allow-fp-override` | 允许生成的 Java/C# 门禁读取 APELOCK_FP/machine_fp.txt 覆盖指纹（默认关闭；开启会削弱机器绑定，仅用于受控校准） | `False` |

### `apelock harden`

(legacy) Java/C# 编译后加固：ProGuard/R8/ConfuserEx 配置与调用

| 参数 | 说明 | 默认值 |
|---|---|---|
| `input` *(位置参数)* | 已编译产物（.jar/.war/.apk/.dll/.exe） | — |
| `-o`, `--output` | 输出文件（Java）或输出目录（C#/ConfuserEx） | — |
| `--lang` | 语言（默认按扩展名） ｜ 可选: `auto`, `java`, `csharp` | `"auto"` |
| `--tool` | proguard\|r8\|confuserex\|dotfuscator\|custom（默认按语言） | `""` |
| `--config-out` | 配置输出路径（默认 <input>.pro / <input>.crproj） | `""` |
| `--java-home` | R8 使用的 JAVA_HOME（可选） | `""` |
| `--tool-cmd` | 自定义/dotfuscator 命令模板，支持 {input}/{output}/{config} | `""` |
| `--dry-run` | 只生成配置并打印命令，不执行外部工具 | `False` |
| `--config-only` | 只生成配置（不要求工具已安装） | `False` |
| `--extra` | 追加给外部工具的参数（可重复） | `[]` |
| `--json` | 输出 JSON 摘要 | `False` |
| `--quiet` | 精简输出 | `False` |

### `apelock bcprotect`

(legacy) Java/.NET 字节码级外接加固（Virbox CLI 计划/校验/证据）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `input` *(位置参数)* | jar/war 或 dll/exe（BCE 也接受目录） | — |
| `-o`, `--output` | 输出文件（VME）或目录（BCE） | — |
| `--lang` | 语言（默认按扩展名） ｜ 可选: `auto`, `java`, `csharp` | `"auto"` |
| `--mode` | 保护模式（默认按语言选 VME） ｜ 可选: `java-bce`, `java-vme`, `dotnet-vme` | — |
| `--methods` | 虚拟化方法模式，分号分隔，如 'com.a.B.*;*' | `""` |
| `--java-pass` | Java BCE 密码（不写入证据；缺省由外部工具随机生成） | `""` |
| `--include-embedded` | Java BCE：同时加密内嵌 jar | `False` |
| `--tool` | virboxprotector_con 路径（或设 VIRBOX_PROTECTOR） | `""` |
| `--config-out` | 构建计划 JSON 输出路径 | `""` |
| `--evidence-out` | 证据 JSON 输出路径 | `""` |
| `--extra` | 追加给外部工具的参数（可重复） | `[]` |
| `--dry-run` | 只生成计划并打印命令，不执行 | `False` |
| `--config-only` | 只生成计划（不要求工具已安装） | `False` |
| `--json` | 输出 JSON 摘要 | `False` |
| `--quiet` | 精简输出 | `False` |

### `apelock merge`

(legacy) 把多个构建端（不同 CPython minor）的 pack/dir 产物收纳成可分发目录树 release/pyXY/...，并可选生成 run.py 分派器（只收纳，不解除同 minor 限制；rft-only 产物进 any/）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `DIST` *(位置参数)* | 输入产物目录（各含 apelock_manifest.json，或目录名可猜出构建版本如 dist38/py313） | — |
| `-o`, `--output` | 输出释放目录（默认 release） | `"release"` |
| `--launcher` | 生成 run.py 分派器（按当前解释器 minor 选目录） | `False` |
| `--entry` | launcher 入口文件（相对各版本目录根，如 app_locked.py；缺省自动选取唯一同名 .py） | `""` |
| `--quiet` | 精简输出 | `False` |
| `--ci` | CI 模式：汇总为 JSON | `False` |

### `apelock assets`

(legacy) APE-Asset 资源容器：打包/校验图像、模型、数据文件（与许可证同信任根，逐文件加密+完整性校验）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `action` *(位置参数)* | pack=打包目录 verify=全量完整性校验 info=只读清单（不解锁密文） delta=对比 --base 旧容器打增量包 apply-delta=旧容器 + --delta 增量合并新全量包 ｜ 可选: `pack`, `verify`, `info`, `delta`, `apply-delta`, `watermark` | — |
| `DIR|BUNDLE` *(位置参数)* | pack\|delta: 资源目录 / verify\|info\|apply-delta: 容器文件 | — |
| `--base` | delta: 旧容器（增量对比基底，必选） | `""` |
| `--delta` | apply-delta: 增量容器（必选） | `""` |
| `-o`, `--output` | 输出容器（默认 assets.ape，pack/delta/apply-delta） | `"assets.ape"` |
| `--bind` | 绑定机器指纹（与 --bind/-license 同源；缺省不绑定） | `""` |
| `--outer-key` | 外部密钥 64 位 hex（32 字节，与 --outer-key 同源） | `""` |
| `--outer-key-env` | 从环境变量读外部密钥（64 位 hex；优先级低于 --outer-key，避免密钥上命令行/进 CI 日志） | `""` |
| `--code-seed` | 代码侧资产种子（v1.2）：64 位 hex 或 @种子文件；与 pack --asset-seed-file 配对——资源只能被持有该种子的被保护代码解锁 | `""` |
| `--exclude` | 排除规则（可重复）：目录前缀 .git/ 、glob *.pyc、精确路径 | `[]` |
| `--chunk-size` | v2 分块加密块大小 MB（大模型流式/随机访问；缺省 0=整文件单块 v1） | `0` |
| `--compress` | 文本/JSON 类资源 zlib 压缩后再加密（收益<10%%不压） | `False` |
| `--allow-unbound` | v1.11.38：允许打包未绑定资源（默认拒绝——无绑定可被离线解密） | `False` |
| `--name` | watermark: 目标资源名 | `""` |
| `--watermark-key` | watermark: 嵌入密钥（任意字符串） | `""` |
| `--fast` | verify 采样快速校验（不解压不拼明文，秒级） | `False` |
| `--samples` | verify --fast 每文件采样块数（默认 2） | `2` |
| `--chunk-compress` | v1.11.6：逐块独立压缩（随机访问与压缩兼得；压缩文件也可参与块级增量） | `False` |
| `--target` | S7 资源目标 profile：desktop=桌面全功能（默认，绑定自动升级 v3 加密清单）；python=Python 适配器；k230=MCU 子集（强制 APEASSET1，不支持分块/压缩） ｜ 可选: `desktop`, `python`, `k230` | `"desktop"` |

### `apelock service`

Service Host：start / status / stop / call / events / methods

_（无额外参数）_

##### `service start`

启动本地 Service Host（后台守护）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--home` | — | `""` |
| `--workspace` | — | `""` |
| `--port` | — | `0` |
| `--foreground` | 前台运行（Ctrl+C 停止） | `False` |
| `--timeout` | — | `15.0` |
| `--json` | — | `False` |

##### `service status`

查看 Host 状态与健康检查

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--home` | — | `""` |
| `--json` | — | `False` |
| `--role` | — | `""` |

##### `service stop`

停止 Service Host

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--home` | — | `""` |
| `--timeout` | — | `10.0` |

##### `service call`

调用 Host RPC 方法（JSON 参数）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `METHOD` *(位置参数)* | — | — |
| `--params` | JSON 对象参数（默认 {}） | — |
| `--params-file` | — | `""` |
| `--home` | — | `""` |
| `--workspace` | — | `""` |
| `--role` | viewer\|developer\|release_manager\|administrator | `""` |
| `--principal-id` | — | `""` |
| `--principal-type` | — | `"cli"` |
| `--approval-id` | _meta.approval_id（R3/R4 审批单） | `""` |
| `--confirm` | _meta.confirm=true（R4 二次确认） | `False` |
| `--idempotency-key` | — | `""` |
| `--trace-id` | — | `""` |
| `--timeout` | — | `30.0` |
| `--json` | 错误也以 JSON 输出到 stdout | `False` |

##### `service events`

按游标读取事件（可长轮询）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--after-cursor` | — | `0` |
| `--limit` | — | `200` |
| `--topic` | — | `""` |
| `--wait` | — | `False` |
| `--timeout` | — | `1.0` |
| `--home` | — | `""` |
| `--role` | — | `""` |

##### `service methods`

列出已注册 Service 与方法

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--home` | — | `""` |
| `--json` | — | `False` |

### `apelock desktop`

桌面 Packaging Center 工作区：start / status / stop（本地 Web 视图，经 Service Host）

_（无额外参数）_

##### `desktop start`

启动桌面工作区（默认后台守护）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--home` | 桌面状态目录（默认 APELOCK_DESKTOP_HOME / ~/.apelock） | `""` |
| `--host-home` | Service Host 状态目录（默认 APELOCK_HOST_HOME） | `""` |
| `--workspace` | — | `""` |
| `--role` | 桌面角色（默认 developer；启动后固定，页面不可提权） ｜ 可选: `viewer`, `developer`, `release_manager`, `administrator` | `""` |
| `--principal-id` | — | `""` |
| `--port` | — | `0` |
| `--foreground` | 前台运行（Ctrl+C 停止） | `False` |
| `--no-open` | 不自动打开浏览器（默认自动打开工作台 URL） | `False` |
| `--timeout` | — | `15.0` |
| `--json` | — | `False` |

##### `desktop status`

查看桌面工作区状态与 URL

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--home` | — | `""` |
| `--json` | — | `False` |

##### `desktop stop`

停止桌面工作区

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--home` | — | `""` |
| `--timeout` | — | `10.0` |

### `apelock ide`

IDE 插件（VS Code / PyCharm）：generate / build / info

_（无额外参数）_

##### `ide generate`

由 Core Schema 生成 TS/JS/Java 客户端

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--check` | 只校验仓库内生成文件是否最新（不写文件） | `False` |
| `--root` | 仓库根目录（默认自动探测） | `""` |
| `--json` | — | `False` |

##### `ide build`

构建 VSIX 与 PyCharm 插件包

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--out` | 输出目录（默认 dist/ide） | `""` |
| `--vscode-only` | 只构建 VS Code VSIX | `False` |
| `--pycharm-only` | 只构建 PyCharm 插件包 | `False` |
| `--json` | — | `False` |

##### `ide info`

协议常量 / 命令表 / 白名单 / 工具链

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--json` | — | `False` |

## 第二部分：ApeBox（Rust 用户态轻壳 CLI）

独立二进制 `apebox[.exe]`（v1.0.0，Rust 零第三方 crate 编译）。为 apelock 交付物提供原生容器层，与 apelock **共享同一把 Ed25519 密钥、同一份 .lic、同一套机器指纹公式**。命令格式：`apebox <命令> [子命令] [参数]`。

**全局参数**：`--trace FILE`（任意命令追加，写壳层阶段耗时 JSON；默认不落盘、CLI 输出不变）。

**命令索引**：`pack` / `verify` / `run` / `extract` / `info` / `fingerprint` / `fingerprint-parts` / `assets list|unlock` / `runtime install|fetch` / `sign` / `verify-sign` / `verify-self` / `license verify` / `guard status|install|uninstall` / `doctor` / `version`。

### 参数详解

#### `apebox pack`

打包目录为 ABX 容器（不带 --encrypt 为 v1 完整性容器；带 --encrypt 为 v2 加密容器）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `DIR` *(位置参数)* | 待打包的输入目录 | — |
| `-o`, `--output` | 输出容器路径（.abx） | — |
| `--entry` | 入口文件路径（相对输入目录，必填） | — |
| `--exclude` | 排除模式，可重复指定（如 *.pyc） | — |
| `--build-id` | 自定义 build_id，用于多态溯源 | — |
| `--bind-license-id` | 把许可证 ID 写入签名清单：容器只能配合该 license_id 使用 | — |
| `--exe` | 额外生成自解压单文件 exe（双击即运行；内嵌验签公钥烧录值） | — |
| `--encrypt` | 启用 ABX v2 加密容器（逐文件 PRF 加密 + encrypt-then-MAC） | `False` |
| `--bind` | v2 容器绑定指纹（指纹‖outer key‖code_seed 三元组之一；解密须同指纹） | — |
| `--outer-key-env` | 外部密钥所在环境变量名（读取其 hex 值；三元组之一） | — |
| `--code-seed` | 代码种子，HEX 或 @FILE（从文件读原始字节；三元组之一） | — |

#### `apebox verify`

容器校验 + APEXSIG1 签名核验 + 许可证验签/门禁/吊销表/容器绑定（签名为 advisory：未签名仅告警）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `BUNDLE` *(位置参数)* | 待校验的 .abx 容器 | — |
| `--pubkey` | 验签公钥：64 位 hex 裸公钥，或公钥文件路径（PEM SPKI / 32B 裸钥）；与 APEBOX_VERIFY_PUBKEY 冲突即硬错误 | — |
| `--license` | 许可证文件；省略时若同目录存在 <bundle>.lic 且给了 --pubkey 则自动发现 | — |
| `--product` | 产品名，用于 .lic 签名门禁比对 | — |
| `--revoke-file` | 吊销表路径，每行一个 license_id，忽略空行与 # 注释；显式给出但不可读即硬失败 | — |
| `--bind` | v2 容器绑定指纹（指纹‖outer key‖code_seed 三元组之一；解密须同指纹） | — |
| `--outer-key-env` | 外部密钥所在环境变量名（读取其 hex 值；三元组之一） | — |
| `--code-seed` | 代码种子，HEX 或 @FILE（从文件读原始字节；三元组之一） | — |

#### `apebox run`

签名 fail-closed → 校验/许可证 → 反调试 → 受控提取 → RASP 监督运行 → 覆写擦除

| 参数 | 说明 | 默认值 |
|---|---|---|
| `BUNDLE` *(位置参数)* | 待运行的 .abx 容器 | — |
| `--python` | 启动入口的解释器路径 | `"python"` |
| `--license` | 许可证文件；省略时若同目录存在 <bundle>.lic 且给了 --pubkey 则自动发现 | — |
| `--pubkey` | 验签公钥：64 位 hex 裸公钥，或公钥文件路径（PEM SPKI / 32B 裸钥）；与 APEBOX_VERIFY_PUBKEY 冲突即硬错误 | — |
| `--product` | 产品名，用于 .lic 签名门禁比对 | — |
| `--revoke-file` | 吊销表路径，每行一个 license_id，忽略空行与 # 注释；显式给出但不可读即硬失败 | — |
| `--rasp-interval` | RASP 复检周期（毫秒；自动下限 100） | `"2000"` |
| `--allow-unsigned` | 显式允许运行未签名容器（打印醒目警告，仅限受控测试；自解压 exe 无此出口） | `False` |
| `--no-anti-debug` | 关闭反调试与注入面检测（默认开启） | `False` |
| `--asset` | 携带的 .ape 资源，可重复；同信任根解锁进受控目录，运行后擦除 | — |
| `--guard` | 内核守卫模式：auto 有驱动就用否则退回 P7 / require 无驱动即拒启 / off 只用 P7 ｜ 可选: `auto`, `require`, `off` | `"auto"` |
| `--trace` | 任意命令可用：把壳层阶段耗时与计数写成 JSON，默认不落盘 | — |
| `--bind` | v2 容器绑定指纹（指纹‖outer key‖code_seed 三元组之一；解密须同指纹） | — |
| `--outer-key-env` | 外部密钥所在环境变量名（读取其 hex 值；三元组之一） | — |
| `--code-seed` | 代码种子，HEX 或 @FILE（从文件读原始字节；三元组之一） | — |

#### `apebox extract`

解包容器到目录（unix 0600 权限；写前拒绝符号链接/junction 组件）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `BUNDLE` *(位置参数)* | 待解包的 .abx 容器 | — |
| `-o`, `--output` | 输出目录 | — |
| `--bind` | v2 容器绑定指纹（指纹‖outer key‖code_seed 三元组之一；解密须同指纹） | — |
| `--outer-key-env` | 外部密钥所在环境变量名（读取其 hex 值；三元组之一） | — |
| `--code-seed` | 代码种子，HEX 或 @FILE（从文件读原始字节；三元组之一） | — |

#### `apebox info`

清单摘要（不解锁内容；无钥时仍报 build_id/entry/文件数）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `BUNDLE` *(位置参数)* | 待查看的 .abx 容器 | — |
| `--bind` | v2 容器绑定指纹（指纹‖outer key‖code_seed 三元组之一；解密须同指纹） | — |
| `--outer-key-env` | 外部密钥所在环境变量名（读取其 hex 值；三元组之一） | — |
| `--code-seed` | 代码种子，HEX 或 @FILE（从文件读原始字节；三元组之一） | — |

#### `apebox fingerprint`

打印机器指纹（与 apelock 同公式，parity_test.py 差分一致）

_（无额外参数）_

#### `apebox fingerprint-parts`

打印指纹的各个组成部分（诊断用）

_（无额外参数）_

#### `apebox assets list`

列出 APE-Asset 容器清单并做全量校验（Rust 解锁）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `APE` *(位置参数)* | .ape 资源容器路径 | — |
| `--bind` | v2 容器绑定指纹（指纹‖outer key‖code_seed 三元组之一；解密须同指纹） | — |
| `--outer-key-env` | 外部密钥所在环境变量名（读取其 hex 值；三元组之一） | — |
| `--code-seed` | 代码种子，HEX 或 @FILE（从文件读原始字节；三元组之一） | — |

#### `apebox assets unlock`

解锁 APE-Asset 中指定资源到文件（默认输出名按安全相对名校验；显式 -o 按原样使用）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `APE` *(位置参数)* | .ape 资源容器路径 | — |
| `--name` | 要解锁的资源名；省略取容器首个条目 | — |
| `-o`, `--output` | 输出文件路径 | — |
| `--bind` | v2 容器绑定指纹（指纹‖outer key‖code_seed 三元组之一；解密须同指纹） | — |
| `--outer-key-env` | 外部密钥所在环境变量名（读取其 hex 值；三元组之一） | — |
| `--code-seed` | 代码种子，HEX 或 @FILE（从文件读原始字节；三元组之一） | — |

#### `apebox runtime install`

从本地目录/文件安装预编译 apelockrt 运行时到 -d 目录

| 参数 | 说明 | 默认值 |
|---|---|---|
| `DIR|FILE` *(位置参数)* | 本地来源路径（目录或文件） | — |
| `-d`, `--dir` | 安装目标目录 | `"apelock_runtime"` |
| `--sha256` | 下载内容哈希钉扎（优先于 APEBOX_RUNTIME_SHA256） | — |

#### `apebox runtime fetch`

从 URL 下载并安装预编译运行时（先验哈希再落盘）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `URL` *(位置参数)* | 下载来源 URL | — |
| `-d`, `--dir` | 安装目标目录 | `"apelock_runtime"` |
| `--sha256` | 下载内容哈希钉扎（优先于 APEBOX_RUNTIME_SHA256） | — |

#### `apebox sign`

Authenticode 签名：signtool 包装 + RFC3161 时间戳 + 签后 WinVerifyTrust 验证（仅 Windows；需自备 .pfx）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `FILE` *(位置参数)* | 待签名的 PE 文件 | — |
| `--pfx` | 证书 .pfx 路径 | — |
| `--pfx-env` | 存放 .pfx 路径的环境变量名 | — |
| `--pfx-b64-env` | 存放 base64 PFX 的环境变量名（CI secrets 常用；临时文件带 Drop 守卫自动删除） | — |
| `--pwd-env` | PFX 密码所在环境变量名 | `"APEBOX_PFX_PWD"` |
| `--timestamp` | RFC3161 时间戳服务 URL | — |
| `--no-timestamp` | 不添加时间戳 | `False` |
| `--desc` | 签名描述 | `"ApeLock deliverable"` |
| `--dry-run` | 只打印 signtool 命令形状（密码显示为 ***），不实际签名 | `False` |
| `--require-verify` | 签后验签失败即硬错误（CI 建议开启） | `False` |

#### `apebox verify-sign`

Authenticode 验签（系统级 WinVerifyTrust），失败退出 1

| 参数 | 说明 | 默认值 |
|---|---|---|
| `FILE` *(位置参数)* | 待验签的 PE 文件 | — |

#### `apebox verify-self`

校验 apebox 自身 PE 签名（自更新前后防篡改；无签名/失效退出 1）

_（无额外参数）_

#### `apebox license verify`

单独验签并展示 apelock .lic 的字段

| 参数 | 说明 | 默认值 |
|---|---|---|
| `LIC` *(位置参数)* | 许可证文件路径 | — |
| `--pubkey` | 验签公钥：64 位 hex 裸公钥，或公钥文件路径（PEM SPKI / 32B 裸钥）；与 APEBOX_VERIFY_PUBKEY 冲突即硬错误 | — |
| `--product` | 产品名，用于 .lic 签名门禁比对 | — |

#### `apebox guard status`

查看 P9 Windows 伴生内核守卫状态、协议/能力、当前受保护 PID（只读诊断）

_（无额外参数）_

#### `apebox guard install`

安装并启动 ApeBoxGuard 服务（需管理员；仅 Windows）

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--sys` | ApeBoxGuard.sys 的绝对路径（须指向 .sys 文件） | — |

#### `apebox guard uninstall`

删除 ApeBoxGuard 服务（仅 Windows；发布构建需重启后彻底卸载）

_（无额外参数）_

#### `apebox doctor`

体检：密码学自检 / 调试器 / 反调试加固 / 反VM / P7 内存加固 / P9 守卫 / 指纹 / 容器与下载器能力

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--harden` | 实测对本进程启用附加前反调试加固（默认仅报告可用性） | `False` |

#### `apebox version`

打印版本（`--version` 同义）

_（无额外参数）_

### 验签公钥 / 环境变量 / 退出码

**验签公钥三种来源**（命令行 > 环境变量 > 构建期烧录）：`--pubkey`（64hex 或公钥文件）、`APEBOX_VERIFY_PUBKEY`（64hex）、构建期 `APEBOX_VERIFY_PUBKEY_HEX` 烧进自解压 exe。两处同时给出且不一致 → 硬错误。

| 环境变量 | 用途 |
|---|---|
| `APEBOX_VERIFY_PUBKEY` | 容器验签期望公钥（64 位 hex） |
| `APEBOX_VERIFY_PUBKEY_HEX` | 构建自解压 exe 时烧录的验签公钥 |
| `APEBOX_RUNTIME_SHA256` | runtime install/fetch 下载内容哈希钉扎 |
| `APEBOX_PFX_PATH` | sign 的 .pfx 路径来源之一 |
| `APEBOX_PFX_B64` | sign 的 base64 PFX 来源（CI secrets） |
| `APEBOX_PFX_PWD` | sign 的 --pwd-env 默认值（PFX 密码） |
| `APEBOX_BIN` | apelock webui 定位本机 apebox 二进制 |

**退出码**（与 `apelock/error_codes.py` 同口径，按错误短语优先级归类）：

| 码 | 含义 | 码 | 含义 |
|---|---|---|---|
| 3 | 许可证签名无效 | 4 | 完整性校验失败 |
| 5 | 调试器 / tracer | 7 | 本机不匹配 / 机器指纹 |
| 8 | 时钟回拨 / 外部时间源 / 授权有效期 | 10 | 虚拟机 / 沙箱 |
| 11 | 外部密钥缺失/损坏 | 12 | APE-Asset / 资源校验失败 |
| 13 | 动态注入（dyn） | 14 | vm integrity |
| 1 | 其他未归类错误 | 0 | 成功 |

**诚实边界**：纯用户态，无内核驱动；v1.11.75 起有 RASP-lite（周期复检 + 失败终止），但不与内核壳正面竞争。P9 内核守卫为可选 Windows 组件（`ApeBoxGuard.sys`，需 EV 签名），不改变「提高成本而非绝对保证」的定位。ABX v1 为完整性容器（明文），v2 为加密容器。
