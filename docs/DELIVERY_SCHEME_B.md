# 方案 B · 离线最强交付：原生编译 + 一机一码授权（v1.11.91）

> 方案 B = 客户**不能/不愿联网**时的最强离线交付。信任根仍在客户端（离线方案的共同天花板），
> 但把算法逻辑编成机器码、密钥字符串加密、许可证用 Ed25519 签名并绑定机器指纹，
> 攻击成本从「20 行脚本 dump code object」抬到「需要专业逆向工具 + 时间」。
>
> 能联网请优先用方案 A（`--high-security --outer-key-url` 服务端短期票据，见 `HIGH_SECURITY_TICKET.md`）。
> 本文命令与边界已于 2026-12-21 在 `recycler_ubuntu` 真实关键模块上实测，结果见第六节。

## 一、方案定位与强度坐标

| 交付形态 | 逆向门槛 | 密钥字符串 | 可 dump code object | 适用客户 |
|---|---|---|---|---|
| 源码 + `protect --level L1` 加壳 | 低（实测 20 行脚本还原） | 可解 | ✅ 能 | 善意客户 |
| **方案 B：`native` 整脚本编译** | **高（需 Ghidra/IDA）** | **`--strings` 加密，值不可搜** | ❌ 无 Python 字节码可 dump | 离线、不可信客户 |
| 方案 A：L5 服务端票据 | 极高（客户端逆向也拿不到授权） | 不下发 | ❌ | 可联网、强对抗 |

**关键认知**：方案 B 挡住的是「脚本小子 + 静态还原 + 随手改 lic」；挡不住有资源的目标ed攻击
（调试器附着、进程内存 dump、patch 校验分支）。核心判定若要不可绕过，只能放服务端（方案 A）。

## 二、完整命令序列

### 前置：确认平台与版本

```bat
:: native 只能编译「当前平台 + 当前 CPython」——产物不能在别的平台/版本运行
python -V
:: 生产交付必须与目标机同 OS/架构/Python 版本；回收机生产是 Linux + 旧版 Python，
:: 必须在 Linux 构建机上重编（见第七节）
```

### 步骤 1：生成密钥对（构建端一次性）

```bat
apelock license keygen -d build_keys
:: 产物：private.pem（私钥，自留，绝不交付）、public.pem（公钥，编译进产物）
```

### 步骤 2：获取客户机指纹

```bat
:: 在客户机上执行（base=平台/节点/机器 + 有线 MAC；多因子见 --fp-components）
apelock fingerprint --components base
:: 例：2168b349b374ed34df033171e7effed9（32 位 hex）
```

三种取指纹方式、离线激活流程详见 `DELIVERY_STACK.md` 第二节。

### 步骤 3：编译（构建端，方案 B 核心命令）

```bat
apelock native app.py --onefile ^
  --strings --flatten --rename --anti-debug ^
  --license build_keys\public.pem ^
  --bind <客户指纹> --keybind ^
  --expiry 2027-12-31 --product APP ^
  --output-dir dist --output-name app
```

参数作用（均为实测有效组合）：

| 参数 | 作用 |
|---|---|
| `--onefile` | 单文件 exe（免 Python 环境；也可 `--standalone` 出目录，默认即 standalone） |
| `--strings` | 字符串常量加密替换（**实测：密钥值搜不到**，但变量名仍在） |
| `--flatten` / `--rename` | 控制流平坦化 + 保守本地变量重命名（抬高反编译可读性门槛） |
| `--anti-debug` | 运行期检测调试器 |
| `--license <公钥.pem>` | 嵌入公钥，启用 Ed25519 许可证验签（**不是私钥**） |
| `--bind <指纹>` + `--keybind` | 载荷密钥绑定机器指纹；换机/离线静态还原均失败 |
| `--expiry` | 有效期（默认取系统时间，可用 `--time-source ntp/http` 抗回拨） |
| `--product` | 许可证产品名校验 |
| `--allow-untested-nuitka` | 仅当内置 Nuitka 版本不在实测名单时放行（生产应锁实测版本，勿长期依赖） |

### 步骤 4：签发许可证（构建端，每台客户机一张）

```bat
apelock license issue --key build_keys\private.pem ^
  --product APP --bind <客户指纹> ^
  --expiry 2027-12-31 --license-id L-CUST-001 ^
  -o dist\app.exe.lic
```

### 步骤 5：交付清单

| 交付给客户 | 绝不交付 | 说明 |
|---|---|---|
| `app.exe`（已嵌公钥） | `private.pem` | 非对称签名：客户逆向出公钥也只能验签，不能伪造 |
| `app.exe.lic`（私钥签发） | `salt.bin` | 构建端机密，误分发会被 `deliver-check` 拒绝 |
| `app.exe.sha256` | `build_keys/` | 分发前哈希核验，防传输篡改 |
| （如用 `--rt c`）`apelock_runtime/` | — | 版本强绑定，须与构建机同版本 |

## 三、门禁 fail-closed 四场景（实测退出码）

| 场景 | 退出码 | 提示 |
|---|---|---|
| 无 `.lic` | 3 | 缺少许可证文件 |
| 正确 `.lic` | 0 | 正常运行 |
| 换机（指纹不符） | 7 | 许可证与本机不匹配 |
| 过期 `.lic` | 3 | 许可证已过期 |

四场景全部 fail-closed，无「放行兜底」分支。

## 四、密钥分工（务必牢记）

- **私钥 `private.pem`**：只在构建端，用于签发 `.lic`，永不交付。
- **公钥 `public.pem`**：32 字节裸公钥嵌进产物（验证 `.lic` 签名用），可随产物分发。
- **`salt.bin`**：C 运行时盐，留构建机、绝不分发；交付前跑 `apelock deliver-check` 确认。
- **一机一码两分支**：构建时 `--bind` 是「产物绑死机器」；`--lic-wrap` 是「产物通用、逐机签发 `.lic`」，
  后者需交付后 `ops issue --bind FP --salt salt.bin` 逐机签发（见 `DELIVERY_STACK.md` 三p）。

## 五、诚实边界（不可越过的天花板）

1. **平台/版本绑定**：native 只能编译当前平台当前 CPython（实测 Windows + Py3.13 产物带 `python313.dll`）。
   换 OS/架构/Python 版本必须重编。
2. **字符串值藏住、名字残留**：实测 `--strings` 后密钥值 `sk-live-...` 搜不到，但变量名
   `MGMT_SIGN_SECRET`、函数名 `calc` 仍在二进制里——暴露业务结构，敏感数据不要硬编码，
   改从票据载荷/服务端下发。
3. **不是不可逆向**：产物带 `PyEval_EvalCode` / `marshal` 运行时痕迹，专业逆向者可定位逻辑，
   只是成本高于加壳档。
4. **离线授权终归是客户端自证**：有调试器者可 patch 校验分支。核心判定放服务端才是消除攻击面。
5. **与业务自身授权是两套**：回收机的 `recycler/license_guard.py`（四因子硬件指纹 + 时间回拨防护）
   是业务层授权；ApeLock 的 `.lic` 是交付层门禁。两者独立，不要混用密钥或指纹口径。

## 六、回收机实测（2026-12-21，真实关键模块）

靶标：`recycler_ubuntu/recycler/remote/security.py`（运维指令 HMAC-SHA256 签名，纯标准库、自包含），
逐字节复制到 `_apelock_poc/scheme_b_verify/`，入口注入模拟密钥 `sk-live-...-RECYCLER-PROD`。

构建参数：方案 B 全套（含 `--keybind`），产物 `scheme_b_app.exe`（30.5 MB，SHA256 见 sidecar）。

| 验证项 | 结果 |
|---|---|
| 编译成功 | ✅ rc=0，Nuitka 4.4.4（放行开关） |
| 无 lic / 正确 lic / 换机 / 过期 | ✅ 四场景全 fail-closed（3 / 0 / 7 / 3） |
| 业务功能 | ✅ `READY 605bda... verify= True`（真实签名/校验逻辑可用） |
| 密钥值 `sk-live-...` 二进制搜索 | ❌ 搜不到（`--strings` 生效） |
| 变量名 `MGMT_SIGN_SECRET` / `security.py` | ⚠️ 仍在（符合边界 2） |
| `<apelock>` 加载器标志 / `scheme_b_app.py` | ❌ 无（无明文加载器可 dump） |
| marshal code object 直接 dump | ❌ 无 `<apelock>` 标志、无独立 `.pyc`（须二进制逆向） |

产物与验证脚本留存：`_apelock_poc/scheme_b_verify/`（密钥在系统临时目录，未进项目）。

## 七、生产落地（回收机 Linux 环境）必做

1. **在 Linux 构建机重编**（192.168.1.10 / ubuntu1804，目标机同版本 Python）：
   本文 Windows 产物仅作强度验证，不能直接交付 Linux 设备。
2. **锁定 Nuitka 实测版本**：内置 4.4.4 不在实测名单，本次靠 `APELOCK_NUITKA_ALLOW_UNTESTED=1`
   放行；生产建议锁到实测版本，去掉放行开关。
3. **不要带 `--keep-source`**：该选项保留明文源码到输出目录（含明文门禁），交付前确认没带上。
4. **敏感字符串架构化**：`setup.ini` 里的 `SignSecret` / `license_secret` 不要硬编码进被编译模块，
   用文件权限 + 环境变量 + 脱敏管理（混淆只保护代码逻辑，不保护配置密钥——见 POC 报告 §7）。
5. **与现有 POC 的关系**：回收机项目内的 `_apelock_poc/VERIFICATION_REPORT.md` 走的是
   `pack --rt py --keybind`（源码交付、可还原但 keybind 关静态缺口）；方案 B 是
   `native` 整脚本编译（不给源码），两者可叠加：先 `pack` 保护关键模块，再用 `native` 编入口。

## 八、与方案 A 的选择决策

- 客户机**能联网** → 方案 A：`native --high-security --outer-key-url <票据服务> --ticket-pub <hex> --ticket-product APP`，
  断网/过期/指纹不符/换机/sid 拉黑全 fail-closed，客户端逆向也拿不到可用授权。
- 客户机**必须离线** → 方案 B（本文）：强度上限已到，接受「客户端自证」天花板。
- 核心算法是命根子 → 不论 A/B，把核心判定留在服务端，客户端只上传输入接收结果（消除攻击面）。
