# ApeLock 使用手册（v1.11.92）

> 本手册按「场景 → 命令」组织，面向日常使用；选项级细节见
> `apelock <子命令> --help`（`--advanced` / `--all` 展开高级参数）。
> 命令面以 `apelock --help` 实际输出为准，能力边界与安全声明见
> [README.md](../README.md)「诚实边界」，资源保护详见 [ASSETS.md](ASSETS.md)。
>
> **口径单一真源**：Python 版本矩阵以 `apelock/support_matrix.py` 为准
> （`apelock doctor` / `doctor capabilities` 从它取数）；许可证默认版本以
> `apelock/license.py` 的 `_LIC_VERSION` 为准；命令清单以
> `apelock/cli_pkg/parser_v2.py` 的 `CORE_COMMANDS` 为准。文档不再各写一份。

## 目录

- [一、安装与环境自检](#一安装与环境自检)
- [二、10 分钟上手（商业交付最小集）](#二十-分钟上手商业交付最小集)
- [三、命令体系总览（V2）](#三命令体系总览v2)
- [四、保护强度与安全等级](#四保护强度与安全等级)
- [五、场景手册](#五场景手册)
- [六、许可证与授权](#六许可证与授权)
- [七、运行时与多平台](#七运行时与多平台)
- [八、零门槛打包（packplan / easy-pack）](#八零门槛打包packplan--easy-pack)
- [九、FAQ / 故障排查](#九faq--故障排查)

## 一、安装与环境自检

```bat
:: PyPI（核心零依赖；AES 模式与许可证签发需 cryptography）
pip install apelock
pip install "apelock[crypto]"    :: + cryptography（许可证签发 / --cipher aes）
pip install "apelock[ai]"        :: + numpy（AI 水印）

:: 环境自检：Python 版本矩阵 / C 运行时 ABI / 可选工具链
apelock doctor
apelock doctor capabilities      :: 能力清单（verified / implemented / planned）
```

**Python 支持矩阵**（来源 `apelock/support_matrix.py`，四层分开声明）：

| 层 | 范围 | 说明 |
|---|---|---|
| 源码层（`--rt py` / `--rft-only`） | 3.6–3.15（3.8–3.15 已测） | 3.6/3.7 仅源码级（`dataclasses_compat`），无全量回归 |
| C 运行时（`--rt c`） | 3.9–3.15（CI 实编） | 需目标平台同 minor + 同 ABI 的 `apelock_runtime/` |
| C-VM（`--vm`） | 3.11–3.14 | 3.9/3.10/3.15 走 Py-VM 兜底 |
| free-threading | 未测试 | 不声明支持 |

> `--rt c` 载荷是构建端 marshal 的字节码，**只能在构建同 minor 的解释器上运行**
> （3.9 构建的产物不能在 3.10/3.12 运行——错配会随机崩溃）。运行时内置版本检查
> 并给出明确报错。多版本目标机请用对应解释器分别构建后用 `merge` 合并。
> 同一批 `apelockrt` 与 `salt.bin` 必须配套——盐与二进制不一致会报「载荷被篡改」。

**载荷格式**：`--payload-mode compact`（默认）用 lzma(9|EXTREME) + 终层 base85，
较旧 `--payload-mode legacy` 约省 50% 体积（实测 rt c 98KB→47KB，rt py 110KB→58KB）；
旧产物在新运行时上照常运行（按存根 cfg 键自动选路）。

## 二、10 分钟上手（商业交付最小集）

```bat
:: ⓪ 自检
apelock doctor

:: ① 一次性：密钥对（私钥自留，绝不分发）
apelock license keygen -d keys        :: 新命令；旧别名 genkeys 仍可用

:: ② 一次性：本机编译 C 运行时（Windows 也可用 build_runtime.bat）
apelock runtime build                 :: 新命令；旧别名 build-runtime 仍可用

:: ③ 硬保护打包：C 运行时 + 字符串加密 + 许可证
apelock protect app.py -o app_locked.py --engine c --strings ^
    --license keys/public.pem --product 我的产品

:: ④ 拿客户机器指纹（可组合 base,disk,ip,domain）
apelock fingerprint --components base

:: ⑤ 签发许可证（Ed25519，默认 LIC4）
apelock license issue --key keys/private.pem --product 我的产品 ^
    --expiry 2027-12-31 --license-id L-001 --bind <客户指纹> ^
    --not-before 2026-11-01 -o app_locked.py.lic

:: ⑥ 分发：app_locked.py + app_locked.py.lic + apelock_runtime/（删除 salt.bin！）
:: ⑦ 交付前核对 + 冒烟
apelock deliver-check app_locked.py --pubkey keys/public.pem --runtime-dir apelock_runtime
apelock smoke app_locked.py --expect exit --exit-code 0 --seconds 15
```

> 最短路径也可用一键向导：`apelock quickstart`（回答 3 个问题产出可复制命令）
> 或 `apelock deliver app.py -o dist/`（genkeys → 签发 → lock → .lic → runtime
> → smoke → 交付清单，自动剔除 salt.bin）。

### 产物冒烟

交付检查单不只做 import 验证——真正启动产物：

```bat
apelock smoke 产物.exe                              :: GUI/服务型：5 秒后仍存活即启动成功（自动 offscreen）
apelock smoke 产物.py --expect exit --exit-code 0 --seconds 15   :: CLI 型：断言退出码
apelock smoke 产物.py --wait-output "READY|listening on" --seconds 20  :: 等 stdout 关键输出（比退出码更强）
apelock smoke 产物.exe --json                       :: CI 机器可读
apelock lock app.py -o out.py --level L2 --smoke 3  :: 构建即冒烟：失败令构建返回非 0
```

判定语义：`alive` = 门禁通过且载荷进入事件循环；`exit` = 窗口内自行退出且退出码符合期望。
`alive` 不能证明界面渲染完全正确，是「门禁通过 + 载荷启动」的最小可判定门线。

CI 结构化错误：设 `APELOCK_ERROR_JSON=1`，未捕获异常输出
`{"ok": false, "code": 3, "code_name": "GATE_LICENSE", ...}` 并按分类码退出。
构建摘要切英文：`APELOCK_LANG=en`（help 与长诊断仍为中文）。

## 三、命令体系总览（V2）

V2 有 **8 个核心命令**（`apelock --help` 排在前面），另有 4 个扩展命令、
3 个服务/桌面/IDE 命令；旧命令全部保留为兼容别名（顶层帮助标 `(legacy)`，
执行时 stderr 给出弃用提示，`APELOCK_NO_DEPRECATION=1` 关闭）。

| 核心命令 | 用途 | 常用子命令 / 说明 |
|---|---|---|
| `project` | 项目管理 | `init` / `scan` / `config` / `migrate`（v2 配置 `apelock.toml`） |
| `protect` | 代码保护统一入口 | `FILE`→lock（`--level L1..L5 --engine c\|py\|vm\|bcc`）；`DIR`→dir；`--target k230`→mcu；`--post harden\|bcprotect` 后处理 |
| `build` | 统一构建入口 | `apelock.toml` 走新流程（lock + 冒烟 + `apelock_build_report.json`）；`apelock.yaml` / `--staged` 走旧分阶段；`--profile NAME` 选配置档 |
| `license` | 许可证全生命周期 | `request/sign-req/install/inspect/verify/dongle/hwroot/center/usage` + 新封装 `keygen`/`issue`/`ops`/`server`/`gate` |
| `asset` | 资源容器 | `pack/info/verify/watermark`；`unpack`（解包）/`keygen`（32B 密钥） |
| `runtime` | 运行时 | `build`→build-runtime、`pack`→runtime-pack、`check`→rust-rt 自检 |
| `deliver` | 一键交付 | `--product/--level/--expiry/--features` 缺省读 v2 配置 |
| `doctor` | 环境自检 | `env/platforms/fingerprint/kms/smoke/trace/capabilities` |

**扩展命令**：`webui`（本地 WebUI，127.0.0.1）、`center`（打包分发中心 HTTP API）、
`gui`（Tkinter 界面）、`ds`（Java 动态解密 spike，实验非生产）。
**服务命令**：`service`（Service Host：start/status/stop/call/events/methods）、
`desktop`（桌面工作区）、`ide`（VS Code / PyCharm 插件 generate/build/info）。
Service Host 另经 `buildnode.*`（10 个 `service call` 方法）提供本机 loopback
远程构建节点协议：节点注册/心跳/测试连接/能力上报/平台标签匹配/任务下发与
TaskEvent 回传/产物登记；认证令牌只允许 `env:/file:/kms:` 引用（`kms:` 当前
fail-closed），详见 [SERVICE_HOST.md](SERVICE_HOST.md) §6.3。

四步工作流：

```bash
apelock project init .            # 生成 apelock.toml（v2 模板）
apelock project scan .            # 依赖扫描 + 打包规划
apelock build -o dist             # 统一构建（读 [project] entry）
apelock deliver app.py -o dist/   # 一键交付（缺省值读 v2 配置）
```

旧命令（`pack`/`dir`/`native`/`lock`/`sign`/`genkeys`/`assets`/`fingerprint`/
`build-runtime`/`merge`/`ops`/`licserver`/`licgate` 等）保持可用，
旧→新完整映射、弃用时间表与回滚开关见 [MIGRATION_GUIDE.md](MIGRATION_GUIDE.md)，
一键演练 `python scripts/rollout_rollback_drill.py`。

## 四、保护强度与安全等级

### 三条 Python 保护路线

| 路线 | 命令 | 门禁位置 | 适用 |
|---|---|---|---|
| 纯 Python 加载器 | `--engine py`（默认） | 明文加载器 | 零依赖、内部工具、防君子 |
| **C 原生运行时** | `--engine c` | 原生二进制内 | 商业级离线交付（推荐） |
| **原生编译** | `apelock native` | 门禁合并进源码 → Nuitka 机器码 | 不想暴露任何 .pyc / 加载器 |

选型：默认 `--engine py` 只是基础混淆；**对外交付一律 `--engine c` 或 `native`**
并叠加许可证。需要更强函数级抗性再叠加 `--dyn --vm`（见矩阵，C-VM 限 3.11–3.14）。

> **诚实边界：保护产物可被还原，只是提高攻击成本。** `--engine py` 的产物是明文加载器
> + 密文，密钥材料（seed/nonce）随产物同存、层表算法写在加载器里。懂 Python 字节码的人
> 可用加载器自身逻辑 dump 出 marshal code object 并反汇编，得到**等价逻辑**（变量名已
> 随机化、字符串已加密、控制流已平坦化），但**还原不出逐字原始源码**（注释、格式、原名
> 都不在产物里）。完整性校验（HMAC + 自哈希）只拦盲改，拦不住读懂后重加密。
> 真正的强度杠杆在交付形态：客户不可信时改用 `--engine c` / `native` 不给源码，
> 或用 L5 服务端在线票据裁决；加密档位本身不构成不可破解的信任根。
> 该边界由 `tests/test_v1192_restore_boundary.py` 固化，防止口径漂移成「不可还原」。

### 安全等级预设（`--level`）

| 等级 | 组合 | 适用 |
|---|---|---|
| L1 读取保护 | rt py + strings + flatten | 内网/演示防静态偷窥（最快、零解密开销） |
| L2 源码级 | L1 + dyn strict + private + anti-dump | 原 oec_locked 同口径：动态解密 + 私有名清理 + 解密后擦除 |
| L3 进程加固 | rt c + L2 + vm + assert-call + proc-mitigation | 跨平台进程级加固（Win=SetProcessMitigationPolicy；Linux=PR_SET_DUMPABLE=0；macOS=SIP 基线跳过） |
| L4 授权发版 | L3 + `--license`/`--bind` 必填 + 自动 keybind + anti-debug | 一机一码 + 调试对抗（Win DR0-3 / Linux TracerPid） |
| L5 高安全 | L4 + `--high-security`：禁 `--outer-key`/`--outer-key-file` 本地密钥，强制 `--outer-key-url` 短期票据 + `--ticket-pub` | 客户不可信、需服务端在线门禁的场景 |

```bat
apelock protect app.py -o out.py --level L4 --license keys/public.pem --bind <指纹>
:: protect 的 --level 完整集是 L1..L5；旧 lock 别名亦支持 L1..L5
```

**rt / dyn / vm 三者关系（易混点）**

- `--dyn` 默认 `strict`：`cache`=首调解密+缓存，`strict`=每次调用解密+用后擦除；
  条目加密基于 PRF 层（要求 `--cipher prf`，即默认）。`rt c` 同样支持 dyn。
- `--vm` 仅在 `dyn != off` 时自动加入；`--dyn off` 时按设计跳过并打印提示。
  VM 函数体在 `rt=c` 下由 **C-VM** 解释（3.11–3.14，约原生 3×），
  在 `rt=py` 下由 Python VM 解释（约原生 117×），其余版本走 Py-VM 兜底。
- **L4 绑定二选一**：给 `--bind <指纹>` 构建时绑定机器（离机不可解密）；
  不给则走**授权信封模式**（lic-wrap）——编译后逐机
  `apelock license ops issue --bind FP --salt salt.bin` 签发 `.lic`，产物可分发。
- 显式参数可覆盖预设：`--level L3 --dyn off` 会去掉动态解密与 `--vm`（退化为静态加固）。

## 五、场景手册

### A. 个人脚本防读（不需要授权）

```bat
apelock protect tool.py -o tool_rft.py --engine py --rename --rft-only   :: 纯重命名零运行时（可逆、防读不防改）
apelock protect tool.py -o tool_locked.py --strings --rename --flatten  :: 轻量加壳：字符串加密 + 重命名 + 平坦化
```

### B. 商业交付（离线 + 许可证 + 资源）

```bat
:: 代码：C 运行时 + 动态解密 + 平坦化 + 私有清理 + 周期验权
apelock protect app.py -o app_locked.py --engine c --strings --flatten ^
    --dyn strict --private --anti-dump ^
    --license keys/public.pem --product 我的产品 ^
    --lic-check-interval 3600

:: 资源：代码侧种子绑定（资源只能被本产物解锁，见 ASSETS.md）
apelock protect app.py -o app_locked.py --asset-seed-file app_seed.bin ...
apelock asset pack res/ -o assets.ape --code-seed @app_seed.bin --bind <指纹>

:: 许可证运维
apelock license issue --key private.pem --product 我的产品 --expiry 2027-12-31 ^
    --license-id L-001 --bind <指纹A>,<指纹B> --features pro -o L-001.lic
:: 吊销：构建期 --revoke-file L-001.txt（每行一个 license_id）后重新出包
:: 续期：同 license_id 重新签发新 expiry
```

### C. AI 应用（模型权重 + 代码一起交付）

```bat
apelock asset pack models/ -o models.ape --bind <指纹> --outer-key-env APELOCK_KEY
apelock asset info models.ape                    :: 交付核对（只读清单）
```

```python
# 被保护代码内：解锁 + 防调包 + 输出水印
from apelock.assets import AssetBundle
from apelock import aiwm
b = AssetBundle("models.ape", bind_fp=FP, outer_key=OK,
                code_seed=_APELOCK_ASSET_SEED)
raw = b.read("model.onnx")
assert not b.verify_weights({"model.onnx": raw})
marked = aiwm.embed(logits, key=WM_KEY)           # float32 输出水印
```

### D. 整目录项目（多模块）

```bat
:: 项目级 RFT：跨文件重命名 模块/方法/类属性/__all__/* 导入
apelock dir src -d locked --keep-names --rft --rft-all ^
    --rft-methods --rft-attributes --assert-import --private

:: 混合 Python/Java/C# 目录（按扩展名自动分派）
apelock dir src -d locked --strings --rename

:: 大项目并行（产物与串行逐字节一致）
apelock dir src -d locked --jobs 8

:: 按模块脚本补丁：pkg/card.py 只吃 .hooks/pkg.card.py（也认 .hooks/pkg/card.py）
apelock dir src -d locked --keep-names --hooks-dir .hooks

:: 敏感模块拆为原生扩展（模块级不可逆；门禁放入口程序）
apelock dir src -d out --keep-names --native-modules src/secret.py
apelock native --module secret.py --module keybox.py --output-dir dist
:: 第二引擎（Apache-2.0，只覆盖可静态编译的 Python 子集）
apelock native --module secret.py --module-engine cython --output-dir dist
```

### E. 原生交付（不暴露任何字节码）

```bat
:: Nuitka 整脚本原生编译（门禁+变换合并进源码）
apelock native app.py --onefile --output-dir dist --strings --flatten --assert-call
:: 一步打包：PyInstaller / Nuitka / wheel
apelock package app.py --format pyinstaller --onefile
```

### F. 多版本 / 多平台分发

```bat
:: 各构建端各自 pack（产物含 manifest）
py -3.9  -m apelock.cli protect app.py -o dist39/app_locked.py
py -3.13 -m apelock.cli protect app.py -o dist13/app_locked.py

:: 合并 + 分派器（无对应目录的解释器自动列出并退出 2）
apelock merge dist39 dist13 -o release --launcher
python release/run.py

:: 多平台：各平台 build-runtime 传同一 salt.bin，apelockrt.* 合并单目录
apelock runtime build --salt apelock_runtime/salt.bin -d apelock_runtime
::   或直接取 CI 矩阵附件（runtime-matrix workflow，三平台 × 3.9–3.15）
```

### G. CI 集成

```bat
apelock doctor --json
apelock protect app.py -o out.py --ci --seed 1 --quiet
:: 钩子：apelock.json 的 pre_build/post_build（失败即中止；--no-hooks 禁用）
```

仓库自带两条 workflow（`.github/workflows/`）：
`release.yml`（tag 触发：构建 sdist/wheel → 干净 venv 自检 → PyPI 发布 → Release 附件）与
`runtime-matrix.yml`（三平台 × 3.9–3.15 的 C 运行时预编译，固定盐可合并）。

### H. Java / C#（源码级预处理 + 编译后加固）

```bat
:: 源码级混淆
apelock protect Foo.java --strings --rename
apelock protect Program.cs --strings --rename-params
:: P1 源码层增强：AST 级整数混淆 + 保守 if/else 链平坦化
apelock protect Foo.java --strings --clike-arith --clike-flatten
:: 许可证门禁源码（JRE 8 / 无 BouncyCastle 可用）
apelock license gate --lang java   --pubkey keys/public.pem --product OEC -o gate_java/
apelock license gate --lang csharp --pubkey keys/public.pem --product OEC -o gate_cs/
:: 编译后加固（保守规则生成 ProGuard/R8/ConfuserEx/Dotfuscator 配置并调用）
apelock harden build/app.jar --lang java --tool proguard -o dist/app.jar
apelock harden build/app.jar --tool r8 --dry-run --config-out r8.pro
```

门禁退出码 3=许可证、7=指纹、8=时间；指纹默认只按本机计算，忽略
`machine_fp.txt` / `APELOCK_FP` 覆盖（防注入他人指纹复用许可证），
确需跨语言校准才加 `--allow-fp-override`。
`--clike-arith` / `--clike-flatten` 是源码级预处理而非字节码加密；生产环境必须叠加
ProGuard/R8/ConfuserEx/Dotfuscator（`harden` 生成保守配置并代调，Dotfuscator 为骨架需复核）。

## 六、许可证与授权

默认签发 **LIC4**（`apelock/license.py` 的 `_LIC_VERSION=4`，带 `kid` /
`min_abx_version` / `container_binding`）；给旧验证端签发加 `--lic-version 3`
回退 v3。旧 LIC2/v3 继续可验；KRL 吊销为显式开关
`--krl FILE --krl-pubkey FILE [--require-krl]`。

### 六种许可形态（共用 Ed25519 签名 + 指纹绑定底座，详见 [LICENSE_SYSTEM.md](LICENSE_SYSTEM.md)）

```bash
# ① 无云许可：三个文本文件，全程不联网（nonce 绑定，别人的证装不上）
apelock license request -o req.txt
apelock license sign-req req.txt --key keys/private.pem --id L-1 \
    --expiry 2027-12-31 --features "seats=5,grace=7,ai" -o L-1.lic
apelock license install L-1.lic --request req.txt --pubkey keys/public.pem --dest app.lic

# ② 软许可：查看/校验策略（种类、席位、宽限、功能授权）
apelock license inspect L-1.lic --pubkey keys/public.pem --json
apelock license verify  L-1.lic --pubkey keys/public.pem

# ③ 硬件锁：U 盘签名令牌（卷序列号绑定）/ 厂商 SDK 桥 / PKCS#11
apelock license dongle provision --key keys/private.pem --dest /media/usb --serial AC0001
apelock license dongle probe     --spec file:/media/usb --pubkey keys/public.pem
apelock license verify L-2.lic --pubkey keys/public.pem --dongle file:/media/usb

# ④ 私有化授权中心（含 TLS 与交付资产）
apelock license center init   --dir /opt/apelock-center --product APP
apelock license center assets --dir /opt/apelock-center
apelock license center serve  --dir /opt/apelock-center
apelock license center status --dir /opt/apelock-center

# ⑤ APM 运营闭环
apelock license usage record --event start --license-id L-1 --spool ./spool
apelock license usage flush  --server https://license.example.com --token <client> --insecure
apelock license usage apm    --dir /opt/apelock-center

# ⑥ 在线票据门禁（高安全：客户不可信时，服务端才是硬信任根）
:: L5/--high-security 禁本地 --outer-key，强制 --outer-key-url + --ticket-pub
:: 断网 / 票据过期 / 指纹不符 / 产品不符 / sid 拉黑均 fail-closed，见 HIGH_SECURITY_TICKET.md
```

要点：
- **离线激活 nonce 绑定**：许可证 `notes` 写 `req=<nonce>`，`install` 要求与本地请求一致，
  误发或挪用都装不上。
- **席位语义**：`seats=N` 是允许绑定的机器指纹个数上限（声明式约束，**不是**运行期分布式计数）。
- **硬件锁三档**：`file:`（U 盘令牌+卷序列号）/ `cmd:`（厂商 CLI 桥）/
  `pkcs11:`（密钥不出卡）；ApeLock 不自研驱动与固件。
- **授权中心令牌分权**：`admin` 签发/吊销/清单/统计，`client` 只能 validate/renew/usage。
- **APM 隐私**：只采 8 字段、指纹加盐哈希 16 位，埋点不参与授权判定。

### License Server（licserver，旧命令别名）

```bash
apelock license server --key keys/private.pem --pubkey keys/public.pem \
    --port 8700 --product APP --salt apelock_runtime/salt.bin \
    --host 127.0.0.1 \
    --state-dir licsrv_state --revoke-file revoke.txt \
    --token TOK --grace-days 30 --rate-limit 60
```

| 端点 | 说明 |
|---|---|
| GET /health | 存活探针（免认证） |
| POST /api/issue | 签发；license_id 已吊销则拒绝 |
| POST /api/validate | 验签+门禁；返回 `revoked: true` |
| POST /api/renew | 旧证验签 + 宽限期 + 吊销检查后签新证 |
| POST /api/revoke | 吊销（写清单 + 签发记录） |
| GET /api/list | 签发记录 + 吊销清单 + `chain_ok`（审计链完整性） |

硬化：`--token` 未配置时 `/api/issue`、`/api/revoke` 返回 403（内网调试用
`--allow-open-issue` 显式豁免）；重复 id 重签返回 409（带 `"force": true` 覆盖）；
日期格式校验、body >1MB 返回 413；签发记录 JSONL 带 prev-hash 链。
诚实边界：单进程参考实现——生产建议 HTTPS 反代 + 数据库。

## 七、运行时与多平台

```bash
# 多 Python/平台运行时组装（二进制由 CI runtime-matrix 产出，多 ABI 共存一目录）
apelock runtime pack --from RUNTIMES_ROOT -o dist/apelock_runtime \
    --py 3.9 --py 3.12 --platform win --platform linux

# 构建机无需本地编译 C 运行时
apelock protect app.py --engine c --use-runtime dist/apelock_runtime ...

# 按客户派生密钥（同源码异客户产物密钥空间隔离）
apelock protect app.py --customer 客户A --license pub.pem --keybind --bind FP ...

# salt 来源切换（默认 apelock_runtime/salt.bin；显式 --salt 优先）
set APELOCK_KMS_BACKEND=env
set APELOCK_SALT_HEX=<64 位 hex>
apelock kms                         :: 后端连通性 + 盐指纹自检（不打印盐）

# trace 日志 → 单页 HTML（变换统计 / VM 归属 / 排除项）
apelock trace-html apelock.trace.log -o report.html
```

KMS 后端还支持 `http`（Vault KV v2 或自建密钥服务）与 `模块.类` 自定义插件，
详见 `apelock/kms.py` 顶部注释；轮换与泄露应急见 [SALT_ROTATION.md](SALT_ROTATION.md)。

按模块/函数排除混淆特性（`apelock.toml`，exclude 优先）：

```toml
[protect.arith]
exclude = ["legacy/*.py", "hot.py:inner"]
[protect.attrcrypt]
exclude = ["legacy/*.py"]
```

## 八、零门槛打包（packplan / easy-pack）

> 需求 [PACKAGING_PLATFORM_REQUIREMENTS.md](PACKAGING_PLATFORM_REQUIREMENTS.md)；
> 目标：不记 Nuitka 参数——扫描依赖 → 自动生成参数/脚本 → 一条命令出 exe。

```bash
apelock packplan src/app.py                      # 依赖报告 + Nuitka 参数
apelock packplan src/app.py --json               # 机器可读（CI）
apelock packplan src/app.py --emit-bat build.bat # 生成可双击构建脚本
apelock easy-pack src/app.py --dry-run           # 只出计划（同 packplan）
apelock easy-pack src/app.py --outdir dist       # 扫描→参数→Nuitka→冒烟
apelock easy-pack src/app.py --json              # 结果 JSON（产物/日志/秒数）
```

扫描：AST import 分析（语法错误正则兜底）、PyQt5/6、PySide2/6、tkinter 识别、
动态导入字面量；自动带出 `--plugin-enable`、`--include-package/module`、控制台模式、
图标（入口同目录 → 工程根 → assets/ 依次找 `logo.ico`/`*.ico`/`*.png`）。

退出码（`apelock.error_codes.ExitCode`）：0=成功、2=用法错误、40=扫描问题、
41=规划问题、42=编译失败、43=产物校验失败。失败输出诊断码
（`NO_ENTRY`/`PYQT_PLUGIN_MISSING`/`NETWORK_TIMEOUT`/`PARAM_FORMAT`/`MISSING_LIB`/
`SYNTAX_ERROR`/`COMPILE_FAILED`），`NETWORK_TIMEOUT` 自动指数退避重试 3 次。

```toml
# apelock.toml [pack]
[pack]
entry = "src/app.py"
name = "myapp"
icon = "assets/logo.ico"
onefile = true
console = false
outdir = "dist"
```

```bash
python scripts/pack_matrix.py                 # 6 场景 dry-run（CI 可跑）
python scripts/pack_matrix.py --compile       # 真实编译（慢，需 Nuitka）
```

## 九、FAQ / 故障排查

| 现象 | 原因与处理 |
|---|---|
| 产物报「marshal 载荷不兼容」 | 产物须与构建端**同 minor** 解释器运行；多版本用 `merge` |
| `--rt c` 报缺少 apelock_runtime | 分发时带运行包；ABI 不匹配就重新 `runtime build`（或取 CI 附件） |
| 报「salt.bin 缺失/不匹配」 | salt.bin 是构建端机密：留构建机、**绝不分发**；重编运行时须同一盐；CI 可用 `APELOCK_KMS_BACKEND=env` + `APELOCK_SALT_HEX` 替代 |
| `--vm` 告警「0 个函数被 VM 化」 | 非 3.11–3.14 构建端，或函数含 try/生成器/闭包 → 自动回退 dyn 条目（trace 有明细） |
| 许可证校验失败 | 核对 product/expiry/not_before/machine_fp/license_id 吊销表；`.lic` 与产物同名同目录 |
| 外部时间源不可用 | fail-closed 是设计行为；确认 NTP/HTTP 可达或 `--time-fallback system` |
| 资源容器「清单校验失败」 | 绑定/外部密钥/code_seed 三者须与打包时完全一致 |
| 构建结果想复现/排障 | `--seed 1 --trace`，读 `apelock.trace.log`；`doctor --json` 查环境 |
| 离线激活怎么走 | 客户机 `license ops challenge` 打印挑战码 → 供应商 `license ops activate --challenge "APE-CHG fp=.. nonce=.."` 签发绑定证 |
| 交付前核对 | `apelock deliver-check 产物.py --pubkey public.pem --runtime-dir apelock_runtime`（salt.bin 误分发会拒） |
| 时钟回拨防护 | `--expiry/--license` 自动启用时间地板（`~/.apelock/tsfloor_*`）；删文件=软对抗边界 |
| pip 安装后 build-runtime | C 源码随包分发，直接可用；仍需本机编译器（MSVC/gcc） |

## 相关文档

- 命令全参数：[CLI参数完整手册.md](CLI参数完整手册.md)
- 5 分钟教程与决策树：[TUTORIAL_5MIN.md](TUTORIAL_5MIN.md)
- V1→V2 迁移与回滚：[MIGRATION_GUIDE.md](MIGRATION_GUIDE.md)
- ApeBox 交付/运行端：[APEBOX_USAGE.md](APEBOX_USAGE.md)
- 能力清单：[CAPABILITIES.md](CAPABILITIES.md) · 支持矩阵：[COMPATIBILITY.md](COMPATIBILITY.md)
