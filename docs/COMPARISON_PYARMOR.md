# ApeLock vs PyArmor 9 对标矩阵（v1.11.92）

> 对比基准：**PyArmor 9.3.2（pyarmor.mini / pyarmor.cli.core）** vs **ApeLock v1.11.72**。
> PyArmor 侧依据官方文档实测核对：
> [功能简介（脚本类型/性能/平台/维护状态）](https://pyarmor.readthedocs.io/zh/latest/features.html)、
> [命令手册（`gen` / `gen key` / `gen runtime` / `cfg` / `reg`）](https://pyarmor.readthedocs.io/zh/latest/reference/man.html)、
> [生成环境（配置/插件/脚本补丁）](https://pyarmor.readthedocs.io/zh/latest/reference/environments.html)、
> [定制和扩展（运行包命名/插件示例/钩子示例）](https://pyarmor.readthedocs.io/zh/latest/tutorial/customization.html)。
> ApeLock 侧每行均可在本仓库代码中定位（列"实现"给文件）。
>
> 沿用 [COMPARISON_VIRBOX.md](COMPARISON_VIRBOX.md) 的「诚实版」标准：
> **等价就写等价，近似就写近似，做不到就写做不到**，不用措辞掩盖。

## 零、一句话结论

**`gen` 的参数表已经不是差距所在**——24 项里 15 项等价/更强，v1.11.67 又补了
`--platform` / `-e` 相对天数 / `--exclude` 三项。

真正的差距在 **`gen` 之外**（v1.11.68 补查、v1.11.69 收口）：运行包名固定
（可识别性）、时间源单点（可用性）、插件只有源码阶段（挂载点少两个）、
无运行时 keyinfo API、配置只有项目级。**这五项已在 v1.11.69 全部补齐**，
详见 §三。

补完之后的「高价值未做项」也不再是功能对齐，**构建可用性**同样已在
v1.11.70 修掉：Nuitka 打 `FATAL` 后不退出 → 现在 `run_proc` 整树 kill
且流式 fail-fast；「Windows SDK 缺失」是误判，真因是
`WindowsSDKVersion` 没传给 Nuitka-Scons + `build_native` 没配 MSVC 环境。
真实 Nuitka 模块编译从 >15 min 挂死变成 22.9 s 通过。§八 #8 已完成。

v1.11.71 又用 VMware Ubuntu 22.04 真机把上轮**唯一靠合成环境验证**的
Linux 侧补齐：gcc 真编译 + 签名 + E2E 通过；aarch64 交叉编译产物经
`targetplat.select` / `--platform linux-aarch64` 正确裁剪；同时修掉真机
才暴露的三处 POSIX 移植性缺陷（详见 README changelog）。至此「结构性
差异」只剩预编译运行时 vs 本机构建这一条，且是刻意选择。

**结构性差异只有一条**：PyArmor 卖「预编译运行时 + 交叉选择」，ApeLock 坚持
「源码级运行时 + 逐平台本机构建」。这条差异派生出所有"不对齐"项，且是
**刻意的**（见 §六）。

## 一、加密脚本类型对照（PyArmor 8 类 → ApeLock）

PyArmor 官方 [表-1] 的八种脚本类型，按安全指数从高到低：

| PyArmor 类型 | 官方安全指数 | 官方机制 | ApeLock 对应 | 关系 |
|---|---|---|---|---|
| **ecc** | ★★★★★ | 不可逆加密 + ECC 曲线，3.16+ 主力 | `--rt c`（门禁在 .pyd）+ `--vm` + `--dyn strict` | **近似**（不同信任根：ApeLock 用 Ed25519 许可 + PRF/AES 载荷，非 ECC 脚本加密） |
| **spp** | ★★★★ | PyArmor 7 不可逆加密 | 无（PyArmor 7 时代产物，已停止维护） | 不追（历史格式） |
| **bcc** | ★★★★ | 函数级 C 编译（Nuitka） | `--bcc-functions`（bcc.py，v1.11.9） | **等价**（同为"函数体编译成原生 .pyd/.so"） |
| **std** | ★★★ | PyArmor 8 标准：逐函数加密 + wrap | 默认链路（PRF 多轮 + 逐函数 dyn） | **等价**（ApeLock 默认即 std 档语义） |
| **vmc** | ★★★ | PyArmor 9 增强型：字节码虚拟化 | `--vm`（vmenc.py + apelockrt.c 的 C-VM） | **等价**（同为随机化 ISA 解释执行） |
| **old** | ★★ | PyArmor 7 最早格式 | 无 | 不追（历史格式） |
| **mini** | ★ | 高性能、可跑 WASM/Jython | `--rft-only`（纯重命名，零运行时） | **近似**（都追求性能；ApeLock 用重命名而非轻量解密） |
| **rft** | —（无不可逆加密） | 纯重命名（`pyarmor__N`） | `--rft / --rft-methods / --rft-attributes / --rft-all` | **等价**（rft.py，v0.6；ApeLock 额外支持 `__all__` 与 `*` 导出修正） |

**关键读法**：PyArmor 把八类做成"互斥的产品档位"，ApeLock 把它们做成**可叠加的开关**
（`--rt c --vm --dyn strict --bcc-functions` 可同时开）。所以上表的"等价"指**单点能力等价**，
不是"档位一一对应"。

组合强度上，ApeLock 的推荐组合 `lock --hard` = `rt c + strings + flatten + dyn strict
+ private + anti-dump + vm + assert-call + proc-mitigation`，覆盖了 std+vmc+bcc 三档的机制。

## 二、`gen` 选项逐项对照（24 项）

### 2.1 输出与范围（6 项）

| PyArmor | ApeLock | 状态 |
|---|---|---|
| `-O PATH` 输出目录 | `dir -d PATH` | ✅ 等价 |
| `-r` 递归 | `dir` 默认递归（`pack` 单文件） | ✅ 等价（默认更宽） |
| `--exclude PATTERN` | `dir --exclude PATTERN`（可重复，fnmatch） | ✅ **v1.11.67 新增** |
| `-i` 运行时内嵌加密包 | `pack --onefile`（内嵌 apelock_runtime） | ✅ 等价 |
| `--prefix NAME` 运行时包名 | 固定 `apelock_runtime`（无前缀选项） | ⚠️ 近似（不做重命名，因运行时目录名参与自校验锚定） |
| `--use-runtime PATH` | `pack/dir --use-runtime DIR` | ✅ 等价（v1.11.21 起） |

### 2.2 授权与绑定（6 项）

| PyArmor | ApeLock | 状态 |
|---|---|---|
| `-e DATE` 过期日 | `--expiry DATE` | ✅ 等价 |
| `-e N` **相对天数**（`pyarmor gen -e 30`） | `--expiry 30` / `--expiry +7d` | ✅ **v1.11.67 新增** |
| `-b DEV` 绑定设备（可重复） | `--bind fp1,fp2`（逗号多指纹） | ✅ 等价 |
| `--bind-data DATA` | `--bind-data PATH`（内容 SHA256 进密钥派生） | ✅ 等价（ApeLock 只收文件，不收裸字符串——避免误把常量当绑定源） |
| `--period N` 周期验权 | `--lic-check-interval SEC`（C 端 check-on-use，零线程） | ✅ 等价 |
| `--outer` 外部密钥文件 | `--outer-key / --outer-key-file / --outer-key-env` + `--lic-wrap` 信封 | ✅ **更强**（支持逐机信封 + 环境变量注入） |

### 2.3 目标平台（2 项）

| PyArmor | ApeLock | 状态 |
|---|---|---|
| `--platform NAME`（可重复/逗号）**直接挑预编译运行时** | `--platform SPEC`（可重复/逗号）**从已有运行时目录裁剪** | ⚠️ **语义对齐、路径不同**（见 §四） |
| 预置 8 平台 × 多架构矩阵 | 逐目标 `build-runtime` → `runtime-pack` 合并 → `--platform` 裁剪 | ⚠️ 宽度不对等（见 §六） |

### 2.4 脚本混淆（4 项）

| PyArmor | ApeLock | 状态 |
|---|---|---|
| `--obf-module 0/1` 模块级混淆开关 | 无独立开关（模块级 PRF 加壳恒开） | ⚠️ **无对应**：ApeLock 不提供"只加密函数、不加密模块"的降级档 |
| `--obf-code 0/1/2` | `--obf-code 0/1/2` | ✅ 等价（0/1 同为字节码加壳，2 追加属性链改写 attrcrypt.py） |
| `--no-wrap` 关闭函数加密包裹 | `--wrap-mode`（**反** trace 包裹，语义相反） | ⚠️ 名称近似、语义不同：PyArmor 的 wrap 是解密包裹，ApeLock 的 wrap-mode 是异常栈净化 |
| `--mix-str` 字符串常量混淆 | `--mix-str`（mixstr.py，v1.11.7，XOR bytes 内联） | ✅ 等价 |

### 2.5 保护特性（5 项）

| PyArmor | ApeLock | 状态 |
|---|---|---|
| `--enable jit` | `--jit`（**诚实占位**：构建告警，不生成机器码） | ❌ **不实现**：见 §六 |
| `--enable rft` | `--rft*` 家族 | ✅ 等价 |
| `--enable bcc` | `--bcc-functions` | ✅ 等价 |
| `--enable-themida` | 无 | ❌ **不对齐**：商业第三方壳（见 §六） |
| `--private` | `--private` | ✅ 等价 |
| `--restrict`（隐含 `--private`） | `--restrict` | ✅ 等价 |
| `--assert-import`（隐含 `--private`） | `--assert-import` | ✅ 等价 |
| `--assert-call`（隐含 `--private`） | `--assert-call` | ✅ 等价 |

### 2.6 打包（1 项，PyArmor 侧多值）

| PyArmor `--pack` | ApeLock | 状态 |
|---|---|---|
| `onefile` | `--format bin` + `--onefile`（默认） | ✅ 等价 |
| `onedir` | `--format bin` + `--no-onefile` | ✅ 等价 |
| `FC` / `DC`（F=onefile, D=onedir, C=清空输出目录） | `--format bin --onefile` / `--no-onefile`；清空输出无对应（ApeLock 不删既有目录） | ⚠️ 近似（ApeLock 有意不做破坏性清空） |
| `NAME.spec`（PyInstaller spec） | `package`（PyInstaller/Nuitka/launcher/wheel 四后端）+ `easy-pack` 零门槛 | ✅ 更强（不需要用户写 spec） |

**统计**：24 项里 ✅ 等价/更强 15 项，⚠️ 近似但语义有别 6 项，❌ 不对齐 3 项
（`--obf-module` 降级档、`--enable jit`、`--enable-themida`）。

## 三、`gen` 之外的命令面（v1.11.68 补查，v1.11.69 收口）

第一轮只对齐了 `gen` 的选项。本轮补查**子命令、配置系统、插件生命周期、
运行时 API、时间源、运行包命名**六个面——真正的差距集中在这里，而不在
`gen` 的参数表上。

> **v1.11.69 状态**：§八 backlog 的 #1–#5 已全部实现，本节各表的
> 「ApeLock」列已更新为**当前实际能力**，原来的差距描述保留在
> 「v1.11.68 判定」引用块里作为决策留痕。

### 3.1 子命令

| PyArmor | 作用 | ApeLock 对应 | 状态 |
|---|---|---|---|
| `gen` | 生成加密脚本 | `pack` / `dir` / `lock` | ✅ 等价（拆成单文件 / 目录 / 推荐组合三条） |
| `gen key` | 单独生成外部密钥（**强制**至少含 `-e` 或 `-b`，否则视为不安全） | `ops issue` + `--lic-wrap` / `--outer-key` | ✅ 等价（ApeLock 用 Ed25519 许可证 + 信封，可独立于构建签发） |
| `gen runtime` | 单独生成可复用运行包 | `runtime-pack` + `build-runtime` | ✅ 等价 |
| `cfg` | 查看/设置配置项（global / local / 模块私有） | `apelock config`（查看三层合并结果） + `apelock.toml` + `~/.apelock/config.toml` | ✅ 等价（见 3.3） |
| `reg` | 注册/激活商业许可 | 无 | ❌ 不适用（ApeLock 无商业授权注册流程） |

### 3.2 全局选项

| PyArmor | ApeLock | 状态 |
|---|---|---|
| `-q/--silent` | `--quiet` / `--ci` | ✅ 等价 |
| `-d/--debug`（写 `pyarmor.debug.log`） | `--trace`（结构化 trace + `trace-html` 出单页报告） | ✅ **更强** |
| `--home PATH[,GLOBAL[,LOCAL[,REG]]]` | `APELOCK_GLOBAL_CONFIG=<path>`（显式指定全局配置位置）；`APELOCK_NO_GLOBAL_CONFIG=1` 关闭全局层 | ⚠️ 近似（用环境变量而非位置参数，够用但不如 `--home` 一处可控） |
| `PYARMOR_HOME` / `PYARMOR_PLATFORM` / `PYARMOR_CC` / `PYARMOR_CLI` | `APELOCK_GLOBAL_CONFIG` / `APEX_*` / `--platform` / 无 | ⚠️ 大体对应；`PYARMOR_PLATFORM` 对应 `--platform` |

### 3.3 配置系统（三层，v1.11.69 已补齐）

| 维度 | PyArmor | ApeLock |
|---|---|---|
| 全局用户级 | `~/.pyarmor/config/global` | ✅ `~/.apelock/config.toml`（`APELOCK_GLOBAL_CONFIG` 可改路径，`APELOCK_NO_GLOBAL_CONFIG=1` 关闭） |
| 项目级 | `.pyarmor/config` | ✅ `apelock.toml`（自动向上查找） |
| 模块私有 | `cfg -p pkg.mod` 覆盖单个模块 | ✅ `[protect.*]` 的 `match`/`exclude` 按模块路径匹配（**v1.11.68 之前就支持**，见下方更正） |
| 合并顺序 | global → local → 模块 | ✅ global → 项目（**表级**合并：子表逐键覆盖，显式 `[]` 清空继承来的列表，不会被上层"粘住"） |
| 列表增删 | `+` / `-` / `^` 运算符 | ⚠️ 无运算符，但整表覆盖 + `[]` 清空已够用（真实配置里列表通常不超过 5 项） |
| 通配查看 | `cfg obf*` | ⚠️ `apelock config` 只列全部生效值，无通配过滤 |

**v1.11.68 判定（留痕）**：曾认为缺「全局默认」和「按模块整体覆盖」两层。
**其中「按模块整体覆盖」是误判**——`protect_config.matches(module_path, ...)`
一直支持按模块路径匹配，`[protect.dyn]` 的 `match = ["pkg/*"]` 早就能做
整模块覆盖。实际缺的只有全局层，v1.11.69 补上。

`apelock config` 的输出示例：

```text
全局配置: C:\Users\me\.apelock\config.toml   （不存在）
项目配置: H:\proj\apelock.toml
生效来源: 项目
[protect.strings]
  match = ["pkg/*"]
  exclude = []
```

### 3.4 插件生命周期（v1.11.69 补到 3/4 阶段）

| 能力 | PyArmor | ApeLock |
|---|---|---|
| AST / 源码变换 | `--plugin` 插件 | ✅ `apelock/plugins.py`（`transform` + post 阶段） |
| **产物后处理** | `post_runtime(ctx, source, target, platform)` —— 例：macOS `install_name_tool` 改 dylib 路径 + `codesign` 重签 | ✅ `post_runtime(ctx, source, target, platform)`，在 `build-runtime` 写完二进制后、**冒烟自测之前**调用（签名失败可让构建直接失败，而不是产出跑不起来的包） |
| **密钥后处理** | `post_key(ctx, keyfile, **keyinfo)` —— 例：给 `.rkey` 写注释、打印绑定信息 | ✅ `post_key(ctx, keyfile, **keyinfo)`，在 `merge-lic` 写完 `.lic` 后调用 |
| **按模块脚本补丁** | `.pyarmor/hooks/<module>.py` 注入到该模块顶部（`joker/card.py` → `hooks/joker.card.py`） | ✅ `hooks/<module>.py`（v1.11.72）：`pkg/card.py` → `.hooks/pkg.card.py`，也认 `.hooks/pkg/card.py`；`--hooks-dir`/自动发现；只注入对应模块，与全局 `--runtime-patch` 互补 |
| 运行包引导钩子 | `hooks/pyarmor_runtime.py` 的 `bootstrap(user_data)`，在扩展初始化时调用 | ❌ 无（`apelock_keyinfo()` 已能读回授权信息，引导钩子的主要用途被覆盖） |

**v1.11.68 判定（留痕）**：差距不在插件**机制**，在**挂载点**——当时只有
1 个挂载点，PyArmor 有 4 个。v1.11.69 补到 3 个（源码 / 产物 / 密钥），
第 4 个（运行时引导）用 `apelock_keyinfo()` 替代。

钩子是**可选**的：插件没定义该属性就跳过，定义了就 fail-closed
（抛异常 = 构建失败），不会出现「钩子悄悄没跑但构建报成功」。

**v1.11.72 补上第 5 个挂载点**：按模块源码注入。它和 `--runtime-patch`
的区别是**粒度**——前者按 `pkg.card` 精确匹配，后者全局一个文件；两者
顺序确定（hook 先、runtime-patch 后），都进同一份 marshal 载荷。
语法错 / future import / 显式目录不存在 / 路径越界均 fail-closed。

**`--keep-names` 的包级语义**也在 v1.11.72 补齐：此前它只保留输出文件名，
现在同时把 `keep_names` 传入 symtab，`__all__` 导出名与包 `__init__.py`
的 re-export 名不参与 RFT（即使给了 `--rft-all`），保证外部
`from pkg import X` / `from pkg import *` 稳定；其余模块内名照常重命名。
两个开关同时出现时会显式告警并让 `--keep-names` 优先。

### 3.5 运行时 API（v1.11.69 已补齐）

PyArmor 允许加密脚本在运行时读回自己的授权信息：

```python
expired = __pyarmor__(1, None, b'keyinfo', 1)   # 到期时间戳
data    = __pyarmor__(0, None, b'keyinfo', 1)   # --bind-data 存的自定义数据
```

ApeLock 的等价物是 `apelock_keyinfo()`——由 C 运行时在模块初始化时
**注入 `builtins`**，所以受保护代码不需要知道运行包名（包名可能被
`--runtime-name` 改过）：

```python
info = apelock_keyinfo()
# {'armed': True, 'expired': '2026-12-31', 'not_before': '2025-01-01',
#  'bind': 'mac,cpu', 'fp_components': 'mac=...,cpu=...'}

# 按到期日分级降级：临期 30 天开始提示，不硬失败
import datetime
exp = datetime.date.fromisoformat(info['expired'])
if info['armed'] and (exp - datetime.date.today()).days <= 30:
    print(f"授权将于 {exp} 到期，请联系续期")
```

`apelock_runtime.keyinfo` 也作为普通属性导出，两条路等价。

**不泄密**：只返回授权**结论**（是否 armed、到期日、绑定了哪几个组件
及其指纹），不返回任何密钥、盐、明文许可证或签名。指纹是哈希后的
标识串，拿到它也无法反推硬件信息。

**v1.11.68 判定（留痕）**：当时 ApeLock 没有对等 API，做不到「按到期日
分级降级」「按客户等级切换功能」，只能硬失败。

### 3.6 时间源（v1.11.69 已补齐）

| 维度 | PyArmor | ApeLock |
|---|---|---|
| 时间源 | `cfg nts` = `local` / NTP 主机 / HTTP URL | `--time-source system\|ntp\|http` |
| **多源容错** | ✅ **逗号分隔多个**，逐个尝试 | ✅ **逗号分隔多个**，逐个尝试（`,` / `;` / `；` 均可，去重且保序） |

```bash
apelock pack app.py --time-source http \
  --time-url "https://t1.example.com/now,https://t2.example.com/now,https://t3.example.com/now"
apelock pack app.py --time-source ntp --time-server "ntp.aliyun.com,time.windows.com,pool.ntp.org"
```

单个源失败只跳过它，**全部**失败才判定验权失败。单源配置的行为与
此前逐字节一致（解析、重试、超时都不变），所以老产物不受影响。

**v1.11.68 判定（留痕）**：单点时间源挂掉 = 验权失败 = 正常客户被锁在
门外。这是**生产可用性**问题，不是功能缺失。

### 3.7 运行包命名（v1.11.69 已补齐）

| 维度 | PyArmor | ApeLock |
|---|---|---|
| 包名 | `package_name_format` 可改成任意合法包名；默认带随机后缀 `pyarmor_runtime_006000` | `--runtime-name NAME` 可改成任意合法标识符；默认 `apelock_runtime` |

```bash
apelock pack app.py --runtime-name _pyruntime_7f3a --license pub.pem
# 产物目录里一条 apelock_runtime 都不剩
```

校验规则：必须是合法 Python 标识符，且**不能是 `find_spec` 已能解析到的
名字**（避免和已安装包撞名导致产物 import 到别人的模块）；以 `_` 开头
合法，符合「私有包」惯例。

**代价与实现**：包名参与存根 import、`_apRtLocate`、`--include-data-dir`
目标路径、`manifest`、`deliver` 落盘检查——全部已按 `opts.runtime_name`
串起来。

**顺带修掉一个真实保护降级**：C 运行时的自身完整性校验里写死了
`PyImport_ImportModule("apelock_runtime.apelockrt")`，改名后必然 import
失败；而这段校验包在 `if (rt_mod)` 里，于是**静默跳过自身完整性校验**——
产物照常能跑，只是自校验没了。改用 `self` 后与包名解耦。

**v1.11.68 判定（留痕）**：固定 `apelock_runtime` 是当前最大的可识别性
弱点——攻击者一条 `grep -r apelock_runtime` 就能确认「这份产物用了
ApeLock」，进而去找针对性脱壳方案。

## 四、v1.11.67 补齐的三项（含设计取舍）

### 3.1 `--platform`：选而不编译

**PyArmor 的做法**：自带 8 平台预编译运行时，`--platform` 直接从仓库里挑一个二进制。
构建机不需要目标平台的编译器。

**ApeLock 的做法**（`apelock/targetplat.py`，新文件）：

```
build-runtime（在目标平台本机编译）
      ↓  每个目标一份
runtime-pack（多 ABI/多平台合并到一个目录）
      ↓
pack/dir --platform linux-x86_64,win-amd64（裁剪 + 校验 + 剔孤儿 .sig）
```

`--platform` 只做三件事，**绝不跨平台编译**：

1. **等价类归一**：`x64/amd64/x86_64`、`arm64/aarch64`、`win/windows`、
   `darwin/macos/osx`、`linux/manylinux/musl/gnu` 视为同一族。
2. **fail-closed 选择**：目标平台在运行时目录里不存在 → 直接 `PlatformMissing`
   报错退出（rc=1），**不**静默回退到构建机 ABI。
3. **裁剪**：只拷贝目标 ABI 的二进制，顺带剔除失去宿主的孤儿 `.sig`，
   且永不拷贝 `salt.bin` / `.bak` / `.pyc`。

取舍理由：ApeLock 零第三方依赖、不随包分发预编译二进制（`pyarmor.mini` 那种
wheel 里塞 8 平台 .so 的做法），所以「选」的前提是「先各自构建」。
**语义与 PyArmor 对齐（选择目标平台、fail-closed），实现路径必然不同。**

### 3.2 `--expiry` 相对天数 + 构建期格式校验

PyArmor 的 `-e` 同时接受日期和相对天数（`-e 30` = 30 天后过期）。
ApeLock 的 `--expiry` 现在：

- `--expiry 30` → 今天 +30 天 → ISO 日期
- `--expiry +7d` → 同上（`d`/`w` 单位）
- `--expiry 2026-12-31` → 原样
- **构建期**校验：`2026-13-45` 之类非法日期在**构建时**报 `ValueError`，
  而不是签出许可证后运行时才炸（`_common._normalize_expiry`）。

### 3.3 `dir --exclude`

`fnmatch` 语义，可重复；同时匹配**相对路径**与**basename**，目录匹配时
额外试 `dir/` 形式。排除的目录会计入 `--exclude 跳过 N 个文件` 的统计
（早期实现静默跳过不计数，已修）。

## 五、性能对照（**不可直接比较，仅给量级**）

PyArmor 官方 [表-2] 用 `queens.py` 跑 1000 次（毫秒，Python 3.13）：
plain 3411 / mini 4107 / **vmc 18130** / ecc 13299 / std 53675 / rft 3734。
→ 相对 plain：mini 1.20×，rft 1.09×，**ecc 3.90×**，**vmc 5.31×**，std 15.74×。

ApeLock 自己的性能门禁（`benchmarks/`，arith 热调用）实测 **4.26–4.64×** 原生。

**诚实声明**：两边**不是同一个 benchmark**（queens.py 递归 vs ApeLock 的 arith 热调用），
数字**不能横向相减**。只能说量级上 ApeLock C-VM 落在 PyArmor vmc(5.31×) 与
ecc(3.90×) 之间，且 ApeLock 的 4.6× 是**硬门禁**（超过即 CI 红），
PyArmor 的表是**参考数据**（不设门禁）。

## 六、明确不对齐的四项（决策记录）

> **口径修正（2026-12-09 复核官方表-3）**：此前文档把「8 平台 × 多架构」
> 写成 PyArmor 的能力基线，那是 **PyArmor 8/7 的矩阵**。PyArmor **9**
> 的平台面反而更窄：只列 linux x86_64/aarch64、windows x86_64、
> darwin x86_64/arm64。真正属于 PyArmor 9 的差距是**预编译运行时 +
> 跨平台选择**，不是平台数量。下表保留原文，§十给出重新分层的结论。

| 项 | 不对齐理由 | 替代 |
|---|---|---|
| **交叉编译**（构建机不装目标编译器就出目标平台产物） | 需要预编译运行时二进制矩阵（8 平台 × 多架构 × 3.9–3.15+）。ApeLock 零第三方依赖、不分发二进制，**发预编译运行时等于把供应链信任从源码移到二进制** | 逐平台本机 `build-runtime` + `runtime-pack` 合并；CI 矩阵天然满足 |
| **`--enable jit`** | PyArmor 的 JIT 是把敏感数据搬进 JIT 代码段规避内存扫描，需要自研机器码生成器。ApeLock 的性能路线是 C-VM + BCC，不是 JIT | `--bcc-functions`（真原生）/ `--vm`（C 解释）；`--jit` 保留为**诚实占位**（构建告警，不假装有效） |
| **`--enable-themida`** | Themida 是商业第三方壳（Oreans），闭源、需授权、仅 Windows。引入即违背零依赖 + 破坏跨平台一致性 | 自研 `--proc-mitigation`（禁扩展点注入面）+ `--anti-dump` + `--anti-debug`（含 DR0-3 硬件断点） |
| **8 平台 × 多架构宽度** | 见「交叉编译」；ApeLock 实际覆盖 Windows/Linux/macOS × CPython 3.9–3.14，架构上 Windows/Linux 为 x64 + Linux 另有 arm64，macOS 腿为 arm64（`macos-latest` 自 macOS 14 起即 arm64），**每个组合都在本机/CI 真实构建过** | 不追宽度，追"声明的平台都真跑通"（`docs/COMPATIBILITY.md`） |

**补充：free-threading（no-gil）**。PyArmor 表-1 标注 `no-gil ✓`（仅部分类型）。
ApeLock 的 C-VM 与门禁代码未针对 free-threading 做无 GIL 的引用计数验证，
**当前不声明支持**——这比"声明了但没测"诚实。

## 七、维护状态对照（2027 年视角）

PyArmor 官方 [表-4]：`old`/`spp` 停止维护，`std`/`bcc` 只修 bug 且**不支持 3.16+**，
`mini`/`vmc`/`ecc`/`rft` 继续更新。

ApeLock 的对应策略：

| 维度 | ApeLock 现状 |
|---|---|
| Python 版本 | **3.6–3.14**（`pack` 源码级）；C-VM 构建端 **3.11–3.14**（四版本对拍） |
| 旧版本降级 | 3.11 以下无 C-VM，全部走 Py-VM（`vmrun.py`，含 3.11/3.12/3.13 分支），**不因版本老而拒绝服务**；但 3.6/3.7 仅源码级 + Docker 冒烟（`Dockerfile.legacy`），非全量回归 |
| 新版本跟进 | 3.14 已支持；3.15+ 待 CPython 发布稳定 ABI 后跟（`--vm` 需重新对拍） |
| 依赖 | **零第三方依赖**（`cryptography` 仅签许可证时可选） |

差异点：PyArmor 用"砍掉旧类型"控制维护成本（std/bcc 不支持 3.16+），
ApeLock 用"Py-VM 兜底"保持宽版本，代价是低版本无 C-VM 加速——
**这是取舍，不是缺陷**，已在 `docs/COMPATIBILITY.md` 写明。

## 八、可改善项优先级（backlog，v1.11.70 重排）

按「价值 ÷ 成本」排序，并标注**为什么现在不做**。价值维度里
「可识别性」和「可用性」优先于「参数覆盖度」——前者影响保护是否被绕过，
后者只影响手感。

| # | 项 | 价值 | 成本 | 状态 |
|---|---|---|---|---|
| 1 | ~~**运行包名可改**~~（`package_name_format` 对应物） | **高**：固定 `apelock_runtime` 是最好用的指纹，一条 grep 就能确认保护器 | 中高：包名参与自校验锚定、`--include-data-dir`、manifest、deliver | ✅ **v1.11.69 完成**（`--runtime-name`，顺带修掉 C 端自校验静默跳过） |
| 2 | ~~**时间源多源容错**~~（`--time-server a,b`） | **高**：单点挂掉 = 正常客户被锁在门外，是可用性而非功能问题 | 中：要动 C 运行时的 gate 解析与重试 | ✅ **v1.11.69 完成**（`,`/`;`/`；` 分隔，逐个尝试） |
| 3 | ~~**插件 `post_runtime` / `post_key` 挂载点**~~ | 中高：macOS dylib 修正、密钥注释这类真实需求现在只能改源码 | 中：在 `build-runtime` / 签发后各加一个调用点 | ✅ **v1.11.69 完成**（`plugins.run_hook`，可选 + fail-closed） |
| 4 | ~~**运行时 keyinfo API**~~（读回到期/绑定数据） | 中：做「按到期分级降级」「按客户等级切功能」需要 | 中：C 端加一个查询入口 + Py 包装 | ✅ **v1.11.69 完成**（`apelock_keyinfo()` 注入 builtins） |
| 5 | ~~**全局配置 + 按模块覆盖**~~ | 中：大项目不必每个 `apelock.toml` 重抄排除项 | 中：新增 `~/.apelock/config.toml` 与合并顺序 | ✅ **v1.11.69 完成**（按模块覆盖原本就支持，仅补全局层 + `apelock config`） |
| 6 | ~~`vm-coverage --json`~~ | 中：CI 卡覆盖率 | 低 | ✅ **v1.11.68 完成**（含 `-o` 落盘、`c_vm_ratio`） |
| 7 | ~~`--expiry .30`~~ | 中：PyArmor 示例就写 `.30`，用户会照抄 | 低 | ✅ **v1.11.68 完成** |
| 8 | ~~**构建工具链超时兜底**~~（Nuitka 缺编译器时挂死） | **高**：构建永久挂起 = 不可诊断 | 低→中：真因有两层（见下） | ✅ **v1.11.70 完成**（整树 kill + fail-fast + `WindowsSDKVersion` + `build_native` 配 MSVC 环境） |
| 9 | ~~按模块脚本补丁（`.hooks/<module>.py`）~~ | 中：比全局单点 `--runtime-patch` 精细 | 中高：要给每个模块注入不同前缀 | ✅ **v1.11.72 完成**（新模块 `modulehooks.py`，点分/路径匹配 + pack/dir 通用 + fail-closed） |
| 10 | ~~`dir --keep-names` 包级语义~~ | 中：插件式交付需要稳定 import 路径 | 中：要动 rft 的 `__all__` 修正逻辑 | ✅ **v1.11.72 完成**（公开名不进 RFT，优先于 `--rft-all`） |
| 11 | `--obf-module 0/1`（只加密函数不加密模块） | 低：ApeLock 默认加壳是核心，降级档少有人要 | 中：要动 payload 容器格式 | 不做（价值不足） |

**排序理由**：#1/#2 是「保护可能被绕过 / 客户可能被误锁」，属于缺陷级，
已在 v1.11.69 收口；#8 是**新发现的可用性缺陷**（构建挂死无法诊断），
已在 v1.11.70 收口；#9/#10 是扩展性与交付手感，已在 v1.11.72 收口；
#11 明确不做。至此 §八 backlog 高/中价值项全部关闭。

**#8 的两层真因（留痕）**：①`run_proc` 的 `timeout` 只 kill 直接子进程，
Nuitka 派生的 cl.exe/link.exe 仍持有管道 → 超时机制自己也挂死；
②「Windows SDK 缺失」是误判——SDK 装着（10.0.26100.0）、cl.exe 用
`msvc_env` 探测到的 env 编译 rc=0。真因是 `build_native` 没调
`ensure_msvc_env()`，且 `msvc_env` 丢掉了 `WindowsSDKVersion`，
Nuitka-Scons 的 `_detectWindowsSDK()` 读不到就打 WARNING 后卡在 C 编译。

## 九、验证方式

```bash
# 第一轮（gen 选项）22 项对拍测试
python -m unittest tests.test_v11167_pyarmor_parity -v

# 第二轮（命令面 / 插件 / 配置）10 项
python -m unittest tests.test_v11168_pyarmor_round2 -v

# 第三轮（五个差距的收口）25 项
python -m unittest tests.test_v11169_five_gaps -v

# 第四轮（构建可用性：超时/整树 kill/MSVC/onefile E2E/gcc+arm64）11 项
python -m unittest tests.test_v11170_build_reliability -v
APELOCK_TEST_FORMAT_BIN_E2E=1 \
  python -m unittest tests.test_v11170_build_reliability.TestFormatBinRealE2E -v

# 第五轮（Linux 真机暴露的 POSIX 移植性缺陷；mock 模拟 Linux 分支）
python -m unittest tests.test_v11171_linux_portability -v

# 第六轮（backlog #9/#10：按模块 hook + --keep-names 包级语义）10 项
python -m unittest tests.test_v11172_module_hooks_keep_names -v

# --platform 端到端（需先有运行时目录）
apelock dir src -d out --platform win-amd64 --rt c
apelock dir src -d out --platform linux-x86_64 --rt c   # 无该运行时 → rc=1 且报可操作信息

# --expiry：相对天数（含 PyArmor 示例里的点号写法）
apelock pack app.py --expiry 30  --license pub.pem
apelock pack app.py --expiry .30 --license pub.pem

# --exclude
apelock dir src -d out --exclude 'tests/*' --exclude 'pkg/*'

# vm-coverage 机器可读（CI 卡覆盖率）
apelock vm-coverage app.py --json -o coverage.json
# 用 c_vm_ratio 卡阈值（示例：低于 0.6 即失败）
python -c "import json,sys; d=json.load(open('coverage.json')); \
sys.exit(0 if d['c_vm_ratio'] >= 0.6 else 1)"

# v1.11.69：运行包改名（产物里不再出现 apelock_runtime）
apelock pack app.py --runtime-name _pyruntime_7f3a --license pub.pem
grep -rl apelock_runtime out/ ; echo "应为空"

# v1.11.69：时间源多源（单源失败只跳过）
apelock pack app.py --time-source http \
  --time-url "https://t1.example.com/now,https://t2.example.com/now"

# v1.11.69：三层配置合并结果
apelock config
apelock config --json
```

## 十、平台与 Python 版本支持：差距与对齐方案（2026-12-09 复核）

> 一手依据：PyArmor 官方
> [features.html 表-1（脚本类型×Python 版本）/表-3（平台）](https://pyarmor.readthedocs.io/en/latest/features.html)、
> [environments.html 表-1~4（构建/目标环境）](https://pyarmor.readthedocs.io/en/latest/reference/environments.html)、
> [man.html `--platform`](https://pyarmor.readthedocs.io/en/latest/reference/man.html)、
> [concepts.html Platform（`os.arch` 标准名）](https://pyarmor.readthedocs.io/en/latest/reference/concepts.html)。
> 对比基线 PyArmor **9.3.2**，ApeLock **1.11.72**。按本文件惯例：等价写等价，
> 近似写近似，做不到写做不到。

### 10.1 平台差距（必须按保护分层看）

| 维度 | PyArmor 9（mini/vmc/ecc/rft） | PyArmor 8（std/bcc） | ApeLock 源码级 `--rt py`/`--rft-only` | ApeLock 硬保护 `--rt c` |
|---|---|---|---|---|
| 平台面 | linux x86_64/aarch64、windows x86_64、darwin x86_64/arm64（**4 组合**） | 另含 windows.x86、linux x86/armv7/mips*/ppc64le/riscv64/loongarch64、alpine、android、freebsd、centos、cygwin | 任何能跑 CPython 3.6–3.14 的平台（无 C 运行时） | CI 实编：Windows x64 / Linux x64 × 3.9–3.14；Linux aarch64 × 3.9、3.13；macOS arm64 × 3.10–3.14（无 Intel runner） |
| 跨平台构建 | ✅ `pyarmor.cli.runtime` 通用 wheel 自带预编译 `pyarmor_runtime`，构建机**不需要目标编译器** | 同左，且按 OS 拆 wheel | ✅ 不需要编译器（纯源码） | ❌ 必须在目标平台 `build-runtime`，再 `runtime-pack` 合并 |
| 平台名规范 | `os.arch`：`windows.x86_64`、`linux.aarch64`、`darwin.arm64`… | 同左 | — | `--platform` 用等价类 token，**能读** `windows.x86_64`/`linux.aarch64`，但不认 `alpine.*`/`android.*`/`freebsd.*`/`x86`/`armv7` 这些标准名 |
| macOS 架构区分 | darwin.x86_64 与 darwin.arm64 是两种运行时 | 同左 | 不涉及 | ⚠️ CPython 的 macOS 扩展后缀是 `.cpython-XY-darwin.so`，**不带架构**；tag 里没有 x86_64/arm64，`--platform darwin.arm64` 无法区分两种二进制 |
| 32 位/嵌入式 | ❌ 9 不支持 | ✅ x86/armv7 等 | ✅ 源码级可用 | ❌ 无预编译运行时；可在目标机本机编译 |

**结论**：真正的差距只有三条——**预编译运行时的跨平台便利**、**macOS 架构标签**、**CI 矩阵覆盖缺口**。
「平台数量少」是拿 ApeLock 的硬保护层去比 PyArmor 8/7 的宽矩阵；同代 PyArmor 9 只有 4 组合。

### 10.2 Python 版本差距

| 维度 | PyArmor 9 | PyArmor 8 | ApeLock |
|---|---|---|---|
| 源码/脚本层 | **3.9–3.15+**（`mini/vmc/ecc/rft`），官方声明 3.16+ 继续支持 | 3.7–3.15，3.16+ 不再支持 | **3.6–3.14** 声明支持，其中 3.8–3.14 进 CI 回归；3.6/3.7 仅源码级 + Docker 冒烟；3.15 实验腿 |
| C 运行时/扩展 | 预编译扩展随版本 wheel 提供 | 同左 | **3.9–3.14** 有 CI 编译产物；3.15 未编；3.6–3.8 无 C 运行时 |
| VM 类保护 | `vmc`/`ecc` 覆盖 3.9–3.15+ | 无 | C-VM **3.11–3.14**；3.9/3.10/3.15 走 Py-VM 或 dyn 兜底 |
| free-threading | 表-1 标 `no-gil ✓`（部分脚本类型） | — | ❌ 未测，明确不声明支持 |

**差距清单**：
- **V1 3.15**：PyArmor 9 已正式支持且承诺跟到 3.16+；ApeLock 只有 ubuntu 上的实验腿（`continue-on-error`），C 运行时和 C-VM 都未对拍。
- **V2 free-threading**：PyArmor 有部分支持；ApeLock 门禁/C-VM 的引用计数假设未经无 GIL 验证。
- **V3 C-VM 区间**：PyArmor `vmc` 从 3.9 起；ApeLock C-VM 仅 3.11–3.14，3.9/3.10 只有 Py-VM 兜底（语义一致但性能/保护形态不同）。
- **反向优势**：3.6/3.7/3.8 ApeLock 可用而 PyArmor 9 不支持——这是宽版本策略的收益，不应为了"对齐"而砍掉。

### 10.3 对齐方案

**总原则**：对齐**语义、命名与声明**，不对齐**供应链策略**。
不把预编译二进制塞进 PyPI wheel（零第三方依赖 + 供应链信任模型是刻意选择）；
用「Release 附件 + `runtime-pack` + 本机 `build-runtime`」替代 PyArmor 的通用 wheel。
所有支持声明按 **源码级 / C 运行时 / C-VM** 三层分别给，不再用一个"3.6–3.14"糊住。

#### P0：声明与命名对齐（低风险，先做）

1. **支持矩阵单一真源**：新增机器可读的 `apelock/support-matrix.json`（或扩展
   `compat.python_support`），按 `source | c_runtime | c_vm` 三层给出
   `tested / buildable / source_only / untested`；`doctor`、`README`、本文件
   都从它取数，杜绝文档与代码各说各话。
2. **平台标准名解析**：`targetplat` 接受 PyArmor 标准名 `os.arch`
   （`windows.x86_64`、`linux.aarch64`、`darwin.arm64`、`linux.armv7`、
   `alpine.aarch64`、`android.armv7`、`freebsd.x86_64`…），保留现有等价类；
   **能解析不代表有二进制**——无匹配仍 fail-closed，并列出已有 ABI。
   增加 `--platform --list` 输出可识别名与目录里实际有的 ABI。
3. **修正 macOS 架构标签**：`build_runtime` 在 Darwin 上产出带架构的 ABI 名
   （例如 `apelockrt.cpython-312-darwin.arm64.so`），或在同目录写 manifest
   记录 arch；`targetplat` 据此区分 x86_64/arm64。**验收**：同一 runtime 目录
   放两份 Darwin 二进制，`--platform darwin.x86_64` 与 `darwin.arm64`
   各选到正确一份。

#### P1：版本跟进（需 CI 算力）

4. **3.15 转正式**：把 `ci.yml` 的 3.15 实验腿转正，在 runtime-matrix 加 3.15，
   对 C-VM 做 3.15 opcode 对拍（`vmrun.py` / C 表双端）；Nuitka vendor 版本确认。
   **验收**：3.15 全量快速层 + `pack --rt c` E2E 绿。
5. **C-VM 向下扩到 3.9/3.10**：先评估字节码差异（3.10 无
   `LOAD_FAST_LOAD_FAST`，3.9 无 `LOAD_FAST_CHECK`），以「版本无关的手工字节流
   对拍」方式补，而不是靠编译器偶然生成。**若成本高则明确保留 Py-VM 兜底，
   不假装对齐**。
6. **free-threading 实验**：加 3.13t/3.14t 实验腿，审查 C 门禁与 C-VM 的
   GIL 假设；**过测前 doctor 继续显示"未测试"**，不写"支持"。

#### P2：明确不做（保留差距，写清理由）—— v1.11.73 已固化

7. **预编译运行时 wheel**：**不做**。替代是 Release 附件 + `runtime-pack`，
   "构建机需要目标平台编译器"已作为显式边界写进 README §五 4 / FEATURES §8。
8. **PyArmor 8/7 的宽架构**（mips/ppc64le/riscv64/loongarch64/android/alpine/freebsd）：
   硬保护**不承诺**；源码级 `--rt py` 本就可用。有客户实际需求时按目标机
   `build-runtime` 个案支持，不追全矩阵。C-VM 扩 3.9/3.10 的成本评估
   （两套 arg 解码 + 两套异常模型 + 两个 C ABI）见 COMPATIBILITY，结论同样
   是保留 Py-VM 兜底。
9. **JIT / Themida**：沿用 §六 决策，**不做**，不因平台对齐而改。

> 落地索引（v1.11.73）：P0-1 `apelock/support_matrix.py` + `compat` / `doctor`
> 取数；P0-2 `targetplat.standard_tokens` + `list-platforms`；P0-3
> `rt.build_runtime` 写 `apelockrt.platform.json`、`targetplat.select/copy_runtime`
> 读 sidecar；P1 `ci.yml` / `runtime-matrix.yml` 3.15 转正、3.13t/3.14t 实验腿、
> `scripts/check_vm_opcode_parity.py`；P2 三条边界写入 README / COMPATIBILITY /
> FEATURES 与本节。验收套件 `tests/test_support_matrix.py`、
> `tests/test_free_threading.py`。

### 10.4 验收清单

```bash
# 声明单一真源
apelock doctor                 # 三层支持状态，与 support-matrix.json 一致
python -m unittest tests.test_support_matrix -v

# 平台名对齐 + fail-closed
apelock pack app.py --platform windows.x86_64 --rt c -o out.py   # 有 ABI → 成功
apelock pack app.py --platform alpine.aarch64 --rt c -o out.py   # 未解析/无 ABI → rc=1，列出已有 ABI
apelock pack app.py --platform --list

# Darwin 双架构选择（P0-3 完成后）
apelock pack app.py --platform darwin.arm64 --rt c -o out.py

# 3.15 / free-threading（P1 完成后）
python3.15 -m unittest tests.test_fast.py
python3.13t -m unittest tests.test_free_threading.py
```

## 十一、第三轮复核（2026-12-09，PyArmor 9.3.2 ↔ ApeLock 1.11.73）

> 一手依据：PyArmor 官方 [features.html](https://pyarmor.readthedocs.io/en/latest/features.html)
> 表-1（脚本类型×Python 版本×no-gil）、表-3（平台）、表-4（2027 维护状态；
> 页面示例日期 2026-11-28、版本 9.3.2）、
> [man.html](https://pyarmor.readthedocs.io/en/latest/reference/man.html)
> （`gen` 23 项 + `gen key` / `gen runtime` / `cfg` / `reg`）、
> [ReleasePlan.md](https://github.com/dashingsoft/pyarmor/blob/master/docs/ReleasePlan.md)
> （9.2.2 ECC/VMC 已发布；9.3 开发中；9.4 未启动）。
> **本轮只看上一轮之后出现或仍未闭合的差距**，已收口项不再重复。

### 11.1 结论

上一轮的平台/版本差距已由 v1.11.73 关闭；PyArmor 在 9.2.2/9.3.1/9.3 又拉开
**四个真实面**：①函数体局部 C 化 / VM 化的细粒度保护档（VMC/ECC）；
②free-threading 的部分类型支持；③组许可证 + 设备注册文件；④RFT 模块名重构
（开发中）。其中 ①③ 是已发布能力，②是表-1 已声明支持，④尚未发布。
同期的 `pyarmor build --pack`、`--prefix`/`-i`、`--obf-module 0` 等要么
ApeLock 已有等价物，要么属于已明确不做的降级档，**不构成新差距**。

### 11.2 本轮差距表

| # | 差距 | PyArmor 现状 | ApeLock 现状 | 判断 / 建议 |
|---|---|---|---|---|
| 1 | **VMC / ECC 细粒度档**（9.2.2 已发布） | `vmc` 把函数体转成 VM，`ecc` 最高安全；`mini` 是高性能档；均需 `pyarmor.mini >= 4.0`。表-2 里 vmc/ecc 比 mini 慢约 4–5× | `--vm` 是白名单函数级 VM（C-VM 构建端 3.11–3.14，其余 Py-VM/dyn 回退）；`--bcc-functions` 是 Nuitka 真原生**整函数**编译 | **近似不对齐**：档位形态不同（无"部分函数体→C"），但 C-VM 比 Py-VM 快两个数量级。不追 ECC 命名；若客户明确要函数体局部 C 化再单独立项 |
| 2 | **free-threading / no-GIL** | 表-1 对部分脚本类型标 `no-gil ✓`（脚注：可在 free-threading Python 运行） | 3.13t/3.14t 只有 CI 实验腿；`support_matrix.free_threading` 恒 `untested`；C 门禁与 C-VM 的引用计数假设未审 | **真实差距，保持诚实**。先审 C 端 GIL 假设并用 `tests/test_free_threading.py` 积累证据，过测前不改声明 |
| 3 | **组许可证 / 设备注册文件** | 8.2 起 group license；`reg -m/--machine` 9.3.1 新增，按设备申请注册文件；另有专用 CI regfile | `ops issue/list/revoke/check/ci-keygen` + `licserver`，按客户归组签发、吊销表、多指纹、周期验权 | **运营面近似，流程有缺**：无"组许可→设备注册文件→离线激活"闭环。中价值，取决于是否有离线部署客户 |
| 4 | **RFT 模块名重构**（9.3 开发中） | ReleasePlan 9.3 列 "RFT mode supports module name refactor" | RFT 改函数/类/变量/参数名；`--keep-names` 保公开 API；不改模块名和 import 路径 | **对手未发布，暂不追**。真落地还需先解决动态 import 与包 re-export 稳定性（keep-names 已是基础） |
| 5 | 构建/配置细粒度旋钮 | `cfg -p NAME`、`clear_frame_locals`、`--obf-module 0/1`、`--no-wrap`、`@filelist`、`--prefix`/`-i` | 有全局+项目+按模块 protect 配置、hooks、`--obf-code 0/1/2`、`--runtime-name`、`deliver`/`package`；无帧清理开关、只加密函数档、wrap 开关、文件列表 | **多为低价值降级档**：`--obf-module` 已在 §八 #11 明确不做；其余按需补，`@filelist` 成本最低 |
| 6 | 前瞻能力（9.4 未启动） | Python 3.16、增量构建、ECC 跨平台、WASM（后两项 "not sure"） | 3.16 未测/未声明；全量重建；源码层理论上可跑 WASM 但未测 | **不是当前差距**，列入观察；3.16 到来时按 support_matrix 的准入流程走 |

### 11.3 复核后仍成立的旧结论

- `pyarmor build --pack`（9.3 开发中）↔ ApeLock `deliver` / `package --format bin`：
  **ApeLock 已等价或更强**（onefile/standalone 均有真机 E2E）。
- 平台名与 Darwin 双架构：`os.arch` 标准名、`list-platforms`、sidecar 已于 v1.11.73 对齐；
  PyArmor 9 表-3 的平台面本就只有 4 组合，宽架构是 8/7 的历史矩阵。
- 3.15：双方都支持；ApeLock C-VM 停在 3.14 走 Py-VM 兜底，这是**保护形态差异**，
  不是"不支持 Python 3.15"。
- 预编译运行时 wheel / 宽架构硬保护 / JIT / Themida：仍是明确不做项（§六、§十 P2），
  不因本轮复核改变。
- PyArmor 9 维护状态（表-4）：`mini/vmc/ecc/rft` 活跃且承诺 3.16+；
  PyArmor 8 `std/bcc` 只做 bugfix、不再支持 3.16+——ApeLock 的路线更接近 PyArmor 9。

### 11.4 ApeLock 反向优势（本轮复核确认）

Python **3.6–3.8** 可用而 PyArmor 9 起步 3.9；零第三方依赖与可审计源码；
Windows/Linux x64/Linux arm64/macOS arm64 均有真实构建与 E2E；
许可证运营台、资产加密容器、MCU/MicroPython 交付线、按模块 hooks、
运行时 keyinfo、keep-names 包语义是 PyArmor 对等面没有的交付能力。

## 附录：相关文档

- [COMPARISON_VIRBOX.md](COMPARISON_VIRBOX.md) — Virbox Protector 对标（商业壳线）
- [COMPARISON_APEBOX_VIRBOX.md](COMPARISON_APEBOX_VIRBOX.md) — apebox 壳线对标
- [FEATURES.md](FEATURES.md) — 功能总览
- [ALIGNMENT_PATH.md](ALIGNMENT_PATH.md) — 对齐路线与品类边界
- [COMPATIBILITY.md](COMPATIBILITY.md) — Python 版本 × 平台实测矩阵
- [VM_PERFORMANCE.md](VM_PERFORMANCE.md) — C-VM 性能门禁
