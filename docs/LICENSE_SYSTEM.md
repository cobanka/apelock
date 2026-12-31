# ApeLock 许可体系（v1.11.79）

五种交付形态，一套密码学底座：**Ed25519 签名许可证 + 机器指纹绑定**。
签发端持私钥，运行端只嵌公钥——拿到产物也无法伪造许可证。

| 形态 | 适用场景 | 入口 |
|---|---|---|
| 无云许可（离线激活） | 内网/隔离网/军工，全程不联网 | `apelock license request / sign-req / install` |
| 软许可 | 普通商业软件，授权文件绑机器 | `apelock license sign-req` + `features kind=soft` |
| 硬件锁 | 要求「人跟狗走」或强防复制 | `apelock license dongle` + `features kind=dongle` |
| 私有化授权中心 | 需要自助发码/续期/吊销/统计的内网部署 | `apelock license center init/serve` |
| APM 运营闭环 | 想知道谁在用、用什么功能、流失多少 | `apelock license usage record/flush/apm` |

---

## 一、无云许可：签名式离线激活

三个文本文件走完，**不经过任何网络**：

```bat
:: 客户机
apelock license request -o req.txt

:: 供应商（离线机器）
apelock license sign-req req.txt --key keys\private.pem ^
    --id L-2026-001 --expiry 2027-12-31 ^
    --features "kind=soft,seats=1,ai" -o L-2026-001.lic

:: 客户机
apelock license install L-2026-001.lic --request req.txt ^
    --pubkey keys\public.pem --dest app.lic
```

请求文件 `APELOCK-REQ1` 带 `check=<sha256 前 32 位>` 自校验，转录过程中
改一个字符就会被拒绝。许可证在 `notes` 里写入 `req=<nonce>`，`install`
时要求与本地请求一致——**拿同事的证、供应商误发的证都装不上**。

```text
# ApeLock Activation Request v1
format=1
product=APP
machine_fp=2168b349b374ed34df033171e7effed9
fp_parts=base
nonce=60ba8d91ddb4c453d057e570be8f86ca
created=2026-12-10
dongle=
dongle_volume=
note=
check=53ac6258bf784eb8e7046ca2d88eda25
```

**边界**：nonce 只防误发/挪用，不防供应商主动伪造（供应商本来就持私钥）。
离线的本质是「信任供应商私钥」，这一点任何离线方案都相同。

---

## 二、软许可：策略层

许可证仍是 v3 格式（9 个固定字段参与签名，**格式零变更**），策略全部承载
在 `features` 串里，因此历史许可证按「soft / 1 席位 / 无宽限」照旧解释：

| 键 | 含义 | 默认 |
|---|---|---|
| `kind` | `soft` / `dongle` / `node` / `floating` | `soft`（有 `dongle=` 时自动 `dongle`） |
| `seats` | 席位数 = 允许绑定的指纹个数上限 | 已绑定指纹个数 |
| `grace` | 过期后仍可运行的宽限天数 | `0` |
| `interval` | 运行期复查间隔（秒），`0` = 仅启动时 | `0` |
| `dongle` | 硬件锁 ID（`kind=dongle` 必填） | 空 |
| `dvol` | 硬件锁介质卷序列号（防换 U 盘） | 空 |
| `center` | 授权中心地址（`kind=floating` 必填） | 空 |
| 其余键 | 功能授权，`report=10` 表示上限 10，`ai` 表示无上限 | — |

```bat
:: 5 席位、7 天宽限、开启 ai 与 report(≤10)
apelock license sign-req req.txt --key keys\private.pem --id L-2 ^
    --features "seats=5,grace=7,ai,report=10" -o L-2.lic

:: 查看策略
apelock license inspect L-2.lic --pubkey keys\public.pem
apelock license inspect L-2.lic --pubkey keys\public.pem --json
```

**边界**：席位是**签发期与校验期的声明式约束**（绑定指纹数 ≤ seats），
不是运行期分布式计数。真正的并发/浮动控制必须由授权中心承担；离线场景
无法强制。

---

## 三、硬件锁

抽象成可插拔 provider，不自研驱动与固件：

| 规格 | 强度 | 说明 |
|---|---|---|
| `file:<路径>` | 中 | U 盘上的供应商签名令牌 + **卷序列号**绑定 |
| `cmd:<模板>` | 取决于所接硬件 | 厂商 SDK 命令行桥，模板用 `{action}` `{nonce}` |
| `pkcs11:<模块>[:<key id>]` | 高 | 智能卡/PKCS#11 令牌，经 `pkcs11-tool` 签名，密钥不出卡 |
| `hwroot[:backend]` | 中–高（无认证） | **本机**硬件密钥根：TPM 2.0 EK / Windows DPAPI / macOS Keychain |

```bat
:: 供应商写令牌到 U 盘
apelock license dongle provision --key keys\private.pem ^
    --dest E:\ --serial AC0001 --product APP

:: 客户机探测 + 生成绑定片段
apelock license dongle probe  --spec file:E:\ --pubkey keys\public.pem
apelock license dongle bind   --spec file:E:\ --pubkey keys\public.pem
:: → features: dongle=cc4c5e71…,dvol=0C400D8B

:: 激活请求直接带上狗信息（推荐）
apelock license request --dongle file:E:\ -o req.txt

:: 校验时强制插狗
apelock license verify L-3.lic --pubkey keys\public.pem --dongle file:E:\
```

`cmd` 桥适配任何自带 CLI 的厂商（Sentinel LDK / Rockey / Virbox / Thales），
契约是 stdout 输出 `serial=`，challenge 时输出 `response=`：

```bat
apelock license dongle probe --spec "cmd:hasp_hasptool -action {action} -nonce {nonce}"
```

**边界（必须明说）**：`file` 是**移动介质绑定**，不是安全芯片——令牌文件
本身可复制，我们额外把卷序列号签进许可证，换一根 U 盘即失效，但同一根
U 盘上把文件复制到另一台机器仍可复用。要真正防复制必须用 `cmd`/`pkcs11`
接真实加密狗（密钥在狗内，永不出狗）。ApeLock 只负责绑定与校验链路，
不提供驱动、不提供狗内固件。

### 3.1 本机硬件密钥根（v1.11.79）

不需要买狗也能把许可证/密钥绑到**本机硬件**（`apelock/hwroot.py`）：

| backend | 平台 | 身份 | 密封 |
|---|---|---|---|
| `tpm2` | Linux / Windows（装 `tpm2-tools`） | EK 公钥 DER 的 sha256（持久句柄 `0x81010001`） | `tpm2_create`/`load`/`unseal`，密钥材料留在 TPM |
| `dpapi` | Windows | `MachineGuid` 派生（机器作用域） | `CryptProtectData`（机器作用域，OS 密钥库托管） |
| `keychain` | macOS | `IOPlatformUUID` 派生 | 登录钥匙串 generic-password |

```bat
:: 探测（不可用会明确说原因，不会假装可用）
apelock license hwroot probe
apelock license hwroot id

:: 把资源种子密封进 TPM（产物只能在本机解开）
apelock license hwroot seal   --in app_seed.bin -o seed.sealed.json
apelock license hwroot unseal seed.sealed.json -o app_seed.bin

:: 许可证绑定本机硬件根
apelock license request --dongle hwroot -o req.txt
apelock license verify  L-3.lic --pubkey keys\public.pem --dongle hwroot
```

密封块自带 `provider` / `context` / `hwid`，**换机器、换 context、改 hwid
都会明确拒绝**；TPM 不可用时直接报错并给出 `tpm2_createek` 命令，绝不
静默降级成明文文件。

**边界**：`hwroot` 防的是「拷到另一台机器」，不是「本机管理员/root」——
DPAPI/Keychain 的密钥由 OS 托管，管理员可解密；TPM 密封只绑 TPM 种子，
**未做 PCR 策略与远程证明（quote）**；macOS 未使用 Secure Enclave（需签名
helper + CryptoKit）。没有 CC/EAL 认证，强度如实写在 `probe()` 的
`strength` 字段里。

---

## 四、私有化授权中心

```bat
:: 初始化：签发密钥 + admin/client 双令牌 + 状态目录 + 吊销表 + TLS 自签证书
apelock license center init --dir /opt/apelock-center --product APP

:: 生成交付资产（systemd / Dockerfile / docker-compose / nginx TLS / README）
apelock license center assets --dir /opt/apelock-center

:: 启动 / 探活
apelock license center serve  --dir /opt/apelock-center
apelock license center status --dir /opt/apelock-center
```

令牌分权：`admin` 可签发/吊销/看清单/看统计；`client` 只能
validate/renew/usage，可下发给客户端。轮换方式：改 `center.json` 里的
`token` 后重启，旧令牌立即失效。

接口：

| 方法 | 路径 | 角色 | 说明 |
|---|---|---|---|
| GET | `/health` | 无 | 探活（不泄露版本） |
| POST | `/api/issue` | admin | 签发 |
| POST | `/api/validate` | client | 校验 + 心跳 |
| POST | `/api/renew` | client | 续期（含宽限） |
| POST | `/api/revoke` | admin | 吊销 |
| GET | `/api/list` | admin | 清单 + 吊销表 + 审计链状态 |
| POST | `/api/usage` | client | APM 埋点上报 |
| GET | `/api/stats` | admin | 签发/使用聚合 |

**边界**：单进程 `ThreadingHTTPServer` + JSONL 落盘，适合**千级许可证**
的内网场景；万级以上或需要高可用时把状态换成数据库并置于负载均衡之后
（配置项与接口不变，替换的是存储层）。TLS 自签证书需要客户端信任或显式
放行（`--tls-ca` / `--insecure`）。

---

## 五、APM 运营闭环

```text
运行端 record → 本地 spool → flush → 中心 /api/usage → usage.jsonl
                                                        ↓
                                          apelock license usage apm
```

```bat
:: 运行端（库调用）
python -c "from apelock import telemetry; telemetry.record('start', license_id='L-1', product='APP', machine_fp=fp, salt=salt)"

:: 上报（失败保留本地，下次再传）
apelock license usage flush --server https://license.example.com ^
    --token <client-token> --insecure

:: 闭环报表（读中心 state/ 或本地 spool）
apelock license usage apm --dir /opt/apelock-center
```

报表含：签发总量、续期次数、已吊销、活跃许可证、流失率、埋点总量、
活跃机器（去重）、事件分布、功能采用 Top N、近 14 天趋势。

**隐私边界（写死在代码里）**：只允许 8 个字段落盘——`license_id`、
`product`、`event`、`feature`、`version`、`machine`（**加盐哈希后 16 位**）、
`day`、`count`。调用方传入的其它键一律被 `sanitize` 丢弃；不采集代码、
路径、环境变量、IP、主机名、用户名。盐由部署方持有，中心侧无法反推原始
指纹。

**边界**：埋点是尽力而为的异步上报，断网时留在本地 spool，不做强一致；
它服务运营决策，**不参与授权判定**（授权只看签名许可证本身）。

---

## 六、运行期心跳与降级

```python
from apelock import licclient

hb = licclient.heartbeat("https://license.example.com", lic_text,
                         token=client_token, insecure=True)
if hb["ok"]:
    ...                       # 正常
elif hb["offline"]:
    ...                       # 中心不可达 → 按许可证宽限继续运行
else:
    ...                       # 服务端明确拒绝（吊销/令牌错）→ 必须停止
```

三种结果严格区分：**网络不可达**按宽限放行；**4xx 拒绝**绝不放行
（吊销的证不能靠「断网」复活）。`heartbeat` 默认带上客户端本机指纹，
跨机部署不会误判「机器不匹配」。

---

## 七、与既有能力的关系

| 既有能力 | 本版本变化 |
|---|---|
| `apelock ops issue/list/revoke/check/challenge/activate` | 保留不变；`challenge/activate` 是无签名版的离线激活，新流程用 `license request/sign-req/install`（有 nonce 绑定） |
| `apelock licserver` | 保留不变，新增 `--tls-cert/--tls-key/--usage-path`；推荐改用 `license center serve`（配置化 + 交付资产） |
| `--license` 构建门禁 | 不变。许可证策略（席位/种类/硬件锁）在**签发与校验**侧生效，不改变产物内嵌的门禁逻辑 |
| `licgate`（Java/C# 门禁源码） | 不变；`kind=dongle` 的运行时强制目前由 `license verify` 与 `dongle.enforce()` API 承担，未注入 Java/C# 生成器 |
