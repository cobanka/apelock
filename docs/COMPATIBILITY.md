# ApeLock 兼容性矩阵（v1.11.92）

本文记录 **实际跑过** 的组合，不把“理论上应该可以”写成“支持”。

## 1. Python 构建端

| Python | 状态 | 验证方式 |
|---|---|---|
| 3.6.x / 3.7.x | ℹ️ 源码级支持 + 局部实机验证 | 本机 Windows 嵌入版 3.6.8 / 3.7.9 实测（见下）：144 模块 import、CLI、`tests.test_ast_compat`、MCP 三套件、默认 / strings / mix-str（含 docstring）单文件打包运行；`Dockerfile.legacy` 同款构建路径本地 API 实测通过，Docker/CI `legacy-docker` 仍为 continue-on-error 冒烟（本机 Docker 不可用，未复跑）；无 C 运行时验证，非全量回归 |
| 3.8.9 (32-bit) | ✅ 已测试 | 全量回归；`--rt c` 需 32 位运行时 |
| 3.9.13 | ✅ 已测试 | 全量回归 + C 运行时冒烟 |
| 3.10.18 | ✅ 已测试 | 全量回归 |
| 3.11.13 | ✅ 已测试 | 全量回归 |
| 3.12.10 | ✅ 已测试 | 全量回归 |
| 3.13.6 | ✅ 已测试 | 全量回归（P2 新增） |
| 3.14.0rc1 | ✅ 已测试 | 全量回归（P2 新增；正式版发布后建议复跑） |
| 3.14.0 | ✅ 已测试（0rc1 + 正式版发布后 CI 确认） | vmenc 3.14 分支 |
| 3.15 | ✅ 已测试（v1.11.73 转正） | CI `ci.yml` 必需腿（源码层全量回归）+ `runtime-matrix.yml` C 运行时编译；C-VM 仍停在 3.14，3.15 走 Py-VM 兜底 |

### MCU / MicroPython 运行端（v1.11.16-19）

| 目标 | 状态 | 说明 |
|---|---|---|
| CanMV K230 v1.6（µPy 1.21 rt-smart，RISC-V 64） | ✅ **真机 5/5 场景验证** | chipid 一机一码 / Ed25519 / PRF / deflate；多文件工程 + AI 模型流式解密；见 docs/MCU_K230.md |
| ESP32 全系列（µPy） | ✅ 设计兼容（未真机） | 16B uid + 按块 XOR 内存修复；见 docs/MCU_ESP32.md |
| 其他 µPy ≥1.20 | ℹ️ 大概率兼容 | 三档解压兼容（deflate/zlib/uzlib）；差异点清单见 MCU_K230.md §9 |

规则：

- **Python 产物必须与构建解释器同一 CPython minor 版本**（marshal/字节码格式绑定）。
- `--rt c` 还要求同一 **ABI / 架构**；`cp313-win_amd64` 的 `.pyd` 不能给 3.14 或 32 位解释器用。
- 构建端最低 **3.6**；但 3.6/3.7 只是**源码级支持**：
  - 3.6/3.7 没有 `dataclasses`（3.7 才有）；`apelock/dataclasses_compat.py` 提供
    `@dataclass` / `@dataclass(frozen=True)` / `field(default_factory=...)` /
    `replace` 的最小实现，3.7+ 委托给标准库；
  - 3.7 才有 `subprocess.run(capture_output=True)` / `text=True`、
    `datetime.date.fromisoformat`、`contextlib.nullcontext`、
    `http.server.ThreadingHTTPServer`、`str.isascii` 与 `stream.reconfigure`；
    P0 兼容修复把 subprocess 调用点改为显式 `stdout/stderr=PIPE` +
    `universal_newlines=True`（或 `compat.run_proc`），其余集中到 `compat`
    的 `ThreadingHTTPServer` / `strptime_date` / `isascii` 回退；`mixstr`
    补旧式 `visit_Str` 并跳过 docstring，`annotstrip` 对无 `posonlyargs`
    字段的旧式 `arguments` 做 guard；
  - `add_subparsers(required=True)` 的 `required` 参数 3.7 才加入；v1.11.88
    起 CLI 统一走 `compat.subparsers()`（创建后设 `action.required`，
    bpo-26510 官方 workaround）。此前 3.6 上**构建 parser 时即 TypeError**，
    任何子命令都起不来（Docker 冒烟只调 API，故 CI 未暴露）；3.7+ 行为不变。
  - v1.11.89 起，测试套件在 3.8.9-32 / 3.9 / 3.10 / 3.11 / 3.12 / 3.13 /
    3.14rc1 七个解释器上全量跑过并修掉存量噪声（i18n 键缺失、ruff
    存量 F401/F841、上传测试替身签名、3.12/3.14 CALL 布局断言、3.12
    伪指令门槛、无 salt.bin 时的收集期崩溃、`hwroot_attest` 在 3.8 上的
    `str.removeprefix`/`ast.unparse` 误用、两条依赖仓库状态的用例）。
    3.8 上 `--dyn`/BCC/native 仍按设计 fail-closed（构建端需 3.9+ 的
    `ast.unparse`）。版本校准：相关用例现已在多处加版本门控
    （`tests/test_v070.py` 的 `DYN_BUILD`、`test_p3.py` / `test_v11.py` /
    `test_lock_levels.py` / `test_p4.py` 等 `sys.version_info < (3, 9)`
    skip），3.8 腿由这些用例 skip 而非失败，与 README 的
    “3.8–3.15 全量回归通过”及 ci.yml 中 3.8 必需腿口径一致；
    此前“尚未加门控、3.8 腿仍有预期失败”的记录已过时。
    唯一仍未覆盖的是本机没有 3.8 的 C 运行时产物，`--rt c` 用例
    只能记为环境未覆盖（非回归失败）。
  - **3.6/3.7 真实解释器实测（本机 Windows 嵌入版 3.6.8 / 3.7.9）**：
    修复前实测暴露 `ast.Constant` 漏判、`arguments.posonlyargs`、
    `StringEncryptor.visit_Constant`、`mixstr` 不产出/吞 docstring、CLI
    `nullcontext`、`ThreadingHTTPServer`、`fromisoformat` 与
    `capture_output` / `text=True` 等真实崩溃（旧 Docker 冒烟声明已过时）。
    P0 修复后通过：144 模块 import、CLI `doctor` / `list-platforms`、
    `tests.test_ast_compat`（16）、MCP 三套件（46）、`obfuscate_source`
    默认 / `strings` / `mix_str`（模块与函数 docstring 保留）及
    `Dockerfile.legacy` 同款 `strings=True, flatten=True` 单文件
    pack→运行；`ThreadingHTTPServer` 本地 HTTP 回环、`strptime_date` /
    `isascii` 回退均实测。**仍未验证 / 明确边界**：C 运行时、Linux 原生
    3.6/3.7、全量回归（3.6/3.7 上只跑过上述定向模块，未跑全量；测试代码
    已统一为 3.6 可用的 `stdout/stderr=PIPE` + `universal_newlines=True`，
    由 `tests/test_py38_compat.py` 防回归；依赖 3.9+ `ast.unparse` 的用例
    ——含 `tests.test_v1117` 的 L2、BCC、MCU、`--dyn`/`native`/
    `--rft-only`、注解剥离等——均已加版本门控 skip）；
    `--dyn` / `lock --level L2` / `native` / `--rft-only` / BCC / MCU 构建
    需 3.9+ `ast.unparse`，在 3.6/3.7 明确报错而非静默降级；`pip install -e .` 的
    构建后端 `setuptools>=61` 不支持 3.6（`Dockerfile.legacy` 用 `|| true`
    忽略安装失败，源码树运行不依赖安装），`pyproject.toml` 的
    `requires-python = ">=3.6"` 只代表源码兼容而非可安装 wheel。
    兼容层的既有 fallback 模拟测试 `tests/test_py38_compat.py` 仍在
    3.8–3.14 上屏蔽 stdlib `dataclasses` 强制走 ImportError 分支并跑通
    构造 / frozen / `replace` / eq/hash；真实 3.6/3.7 则直接覆盖
    dataclasses_compat、旧式 AST、HTTP shim 与 subprocess / date 回退。
- 3.8 没有 `ast.unparse`，`native` 只支持门禁文本插入；`--strings/--flatten/--assert-call`、`--dyn`、`lock --level L2`、BCC、MCU 与 `--rft-only` 都需要 3.9+ 构建端（`ast.unparse`），3.8 构建端得到明确报错而不是错误产物，相关用例由版本门控 skip。
- **`--rft-only` 产物是纯重命名源码（可逆改名，防读不防改）**：零加载器、
  零解码器、零门禁，可直接交给 CPython / Nuitka / 审计管线；Java/C# 的
  `--rft-only` 等价于 strings 关闭的既有管线（trees 原文保留）。与加载器/
  门禁类选项组合会显式报错；`native` / `package` 子命令直接拒绝。
- **模块级 native 拆分依赖本机 Nuitka**（`native --module` /
  `dir --native-modules`）：产出 `.pyd/.so` 是**当前平台 + 当前 CPython**
  专属（同 Nuitka 官方边界，不提供交叉编译矩阵）；产物为**模块级**
  不可逆，不是函数级 BCC；模块本体不带门禁（门禁在入口加载器）。
  真实验证：3.9.13 + Nuitka 4.2.2 上 `dir --native-modules` 端到端
  （产出 `util.cp39-win_amd64.pyd`、无 .py 残留、入口加壳文件运行 stdout
  对拍一致）；未装 Nuitka 的解释器在回归套件中自动跳过真实构建用例。
- **3.15 转正（v1.11.73）**：`ci.yml` 的 3.15 腿去掉 `continue-on-error`，
  `runtime-matrix.yml` 增 3.15 C 运行时编译；`support_matrix` 的
  `source` / `c_runtime` 声明到 3.15。C-VM 未对拍 3.15，声明仍停在 3.14，
  `--vm` 在 3.15 上回退 Py-VM/dyn（不伪装成 C-VM 支持）。
- **free-threading（3.13t/3.14t）**：CI 里是 `experimental` 腿，只验证源码层不崩；
  C 门禁与 C-VM 的引用计数/GIL 假设尚未审查通过，`doctor` 与支持矩阵
  一律显示"未测试（不声明支持）"。`python scripts/check_vm_opcode_parity.py`
  在无 GIL 解释器上只做 opcode 白名单不变量检查，不做 VM 差分。

### merge 与产物清单（迭代 4）

- `pack` / `dir` 会在产物目录写 `apelock_manifest.json`（记录**构建端**
  解释器 minor、lang、选项指纹、files 清单）；`apelock merge` 以它为准
  把多版本产物收纳为 `release/pyXY/...` 树。
- **merge 不解除上文第 1 节的任何限制**：每个 `pyXY/` 目录仍必须用
  "构建 minor 一致"（`--rt c` 时还须 ABI 一致）的解释器运行；合并只是
  把多版本产物组织成一棵可分发目录树。
- `--launcher` 生成的 `run.py` 按 `sys.version_info[:2]` 在当前解释器
  minor 对应目录找入口；找不到会列出可用目录并退出 2。它**不是安全
  边界**——它只负责选中已保护产物，不参与解密或门禁。
- `--rt c` 产物不会被 merge 自动带上 `apelock_runtime/`：分发时请把
  **对应 ABI** 的 `apelock_runtime/`（不含 `salt.bin`）复制进相应版本
  目录，与该目录的解释器 ABI 匹配。
- 无 manifest 的输入目录按目录名（`dist38` / `py313` /
  `release-3.8` 形态）best-effort 猜测构建版本，猜不出即跳过并提示
  重新构建；`--rft-only` 产物与解释器无关，进 `release/any/` 且被
  分派器优先使用。

## 2. C 运行时

| 平台 / 解释器 | 状态 | 说明 |
|---|---|---|
| Windows x64 / CPython 3.9 | ✅ 已构建并冒烟 | 仓库内现有 `apelock_runtime/apelockrt.cp39-win_amd64.pyd` |
| Windows x64 / CPython 3.13.6 | ✅ 已构建、冒烟、`pack --rt c` 运行 | P2 验证 |
| Windows x64 / CPython 3.14.0rc1 | ✅ 已构建、冒烟、`pack --rt c` 运行 | P2 验证；正式版发布后建议复跑 |
| Linux x86_64 | 需本机 `build-runtime` | 需 `python3-devel` + gcc/clang |
| **Linux aarch64**（ARM64） | 需本机 `build-runtime` | v1.11.63 起纳入 CI 矩阵腿；ABI 标签 `aarch64-linux-gnu`，与 x86_64 的 `.so` **互不通用**。`apelock doctor` 会报 `c_runtime.arch.abi_tag`，跨架构时给出「本机重编」而不是「换解释器」的建议 |
| macOS | 需本机 `build-runtime` | 需 Xcode Command Line Tools；`macos-latest` 自 macOS 14 起即 arm64 |

ApeLock **不提供预编译跨平台 runtime 矩阵**；跨平台分发应在目标平台分别构建，或使用 CI 矩阵。`build-runtime` 会就地冒烟，ABI 不匹配会直接失败。

**多平台运行时的选择（v1.11.67 `--platform`）**：当 `runtime-pack` 已把多个平台的
运行时合并到一个目录后，`pack`/`dir --platform SPEC` 负责**裁剪**出目标平台那一份。
语义对齐 `pyarmor gen --platform` 的「选而不编译」：平台名按等价类归一
（`x64/amd64/x86_64`、`arm64/aarch64`、`win/windows`、`darwin/macos/osx`、
`linux/manylinux/gnu`；`musl` 与 `gnu` 是互斥 ABI，**不**当等价类），
并接受 PyArmor `os.arch` 标准名（`windows.x86_64`、`linux.aarch64`、
`darwin.arm64`、`alpine.aarch64`、`android.armv7`、`freebsd.x86_64`…）；
`apelock list-platforms` 列出全部可识别名，`--runtime-dir` 附带列出目录里
实际有的 ABI。**能解析不等于有二进制**：目标不存在时 **fail-closed** 报错退出（rc=1），
**绝不**静默回退到构建机 ABI；顺带剔除失去宿主的孤儿 `.sig`，永不拷贝
`salt.bin`/`.bak`/`.pyc`。`--platform` 与 `--rt py`/`--rft-only` 互斥（无原生载荷可裁），
与 `--rt c` 是**串联**关系而非替代：先用 `build-runtime` 造出各平台运行时，再用
`--platform` 挑。

**macOS 双架构（v1.11.73 P0-3）**：CPython 的 macOS 扩展名只有
`cpython-312-darwin.so`，不写 x86_64/arm64。Darwin 上 `build-runtime` 现在
写 `apelockrt.platform.json` sidecar 记录每个二进制的 `arch`/`abi`；
`--platform darwin.arm64` / `darwin.x86_64` 据此选择。**没有 sidecar 的旧
运行时不猜架构**，`--platform darwin.arm64` 会 fail-closed，请用 `darwin`。
多架构运行时可用带架构后缀的文件名共存（如
`apelockrt.cpython-312-darwin.arm64.so`）；交付时 `copy_runtime` 会按
`--platform` 选一份并还原成 CPython 认得的规范名，未指定平台而合并两份
会明确报错，不静默覆盖。

### C-VM 向下扩到 3.9/3.10 的成本评估（P1 决策：保留 Py-VM 兜底）

`vmenc.compile_to_vm` 的构建端门槛是 **3.11–3.14**。3.10/3.9 不只是
「少几个 opcode」，而是整套**指令编码前提**不同：

| 差异 | 3.10 | 3.9 | 对 C-VM 的影响 |
|---|---|---|---|
| 专用快速加载 | 无 `LOAD_FAST_LOAD_FAST` | 无 `LOAD_FAST_CHECK` | 编译器不会发出，白名单缺项本身无害 |
| 名字/跳转 arg 编码 | 裸索引，`LOAD_GLOBAL` 无 low-bit flag | 同 3.10 | 与 3.11+ 的 `(idx<<1)|flag` / `NOT_TAKEN` 规则不同，需两套 arg 解码 |
| 异常表 | 无 co_exceptiontable | 无 | 现有 v1 异常仿真依赖 3.11+ 异常表，3.9/3.10 得另写线性 handler 扫描 |
| CALL 栈布局 | 3.10 的风格 | 3.9 的风格 | 现有 Py-VM 对 3.12/3.13 的栈序校准不能复用，需要逐版本重新对拍 |
| C 端注册表 | 无对应 ABI 产物 | 无 | `apelockrt` 与 CPython minor 强绑定，3.9/3.10 要重编并扩 `ensure_opnums` 双规则 |

结论：要支持就得维护 **两套 arg 解码 + 两套异常模型 + 两个 ABI 的 C 运行时**，
成本远高于收益。`--vm` 在 3.9/3.10 上继续走 **Py-VM 兜底**
（语义一致，保护形态与性能不同），不把兜底写成"C-VM 已对齐"。
若客户有硬需求，按目标机 `build-runtime` 个案评估，不追全矩阵。

**自动降级是可审计的（v1.11.65）**：`pack`/`dir` 的 `--rt c` 是默认值，构建前会跑一次
端到端自测；自测不通过时**自动回退 `--rt py`** 并打印告警——这是保护强度降一个量级的
行为，不是无痛兜底。产物清单 `apelock_manifest.json` 的 `protection.rt` 记录**实际生效**
的档位，事后可据此判断某次交付到底拿到了哪一档。显式传 `--rt c` 时不降级（尊重明确
选择，端机问题端机暴露）。

> v1.11.66 修正：上面这条「显式 `--rt c` 不降级」此前只对 `pack` 成立——`dir` 无论
> `--rt` 是否由用户显式传入都会降级，同一条语义在两个子命令间相反，用户明确要硬保护
> 时会被悄悄换成弱保护。现两处统一（`tests/test_v11166_vm_unbound_parity.py` 用影子
> 运行时验证两种场景的 `protection.rt`）。

> 历史坑：v1.11.28–v1.11.64 期间该自测用空 `gate_cfg` 派生载荷，而存根 cfg 的
> `"gates":"1"` 是无条件写死的，两端密钥必然不同 → 自测恒假阴性，默认构建其实一直
> 在降级。同期大量 `--rt c` 测试以 `skipTest` 收场，掩盖了问题。现由
> `tests/test_v11165_probe_gate.py` 锁定：运行时齐备时自测必须通过，默认 pack 不得降级。

**ARM64 / 自托管环境**：`scripts/build_runtime_matrix.py` 在任意架构上一条命令完成
「工具链体检 → 编译 → 冒烟 → 报告 ABI 标签」，产物按 ABI 命名可直接并入
`apelock_runtime/`（多架构并存不冲突）。GitHub 托管的 `ubuntu-24.04-arm`
标签仅公共仓库可用，内网 Gitea / 离线机 / 国产化 arm64 服务器请用该脚本。

## 3. Java / C#
| 工具链 | 状态 | 说明 |
|---|---|---|
| `javac 1.8.0_302` | ✅ 已测试 | 源码级混淆 + javac 编译验证 |
| `dotnet 10.0.100-rc.1` (Roslyn) | ✅ 已测试 | 单文件 C# 编译验证 |
| ProGuard / R8 | 适配器已实现，工具需自装 | `apelock harden --dry-run` 生成配置 |
| ConfuserEx / dotfuscator | 适配器已实现，工具需自装 | `apelock harden --lang csharp ...` |

Java/C# 仍然是 **源码级预处理**：注释剥离、字符串加密、保守局部变量重命名。编译后的 `.class`/`.dll` 必须再交给 ProGuard/R8/ConfuserEx 等工具；ApeLock 不会声称提供 IL/字节码级保护。

## 4. 自检

```bat
apelock doctor
apelock doctor --json
```

`doctor` 会报告：

- 当前 Python 是否在支持/已测试范围；
- `apelock_runtime` 是否为当前解释器 ABI 编译；
- Nuitka / PyInstaller / cryptography / build 是否可用；
- `java` / `javac` / `dotnet` 以及 ProGuard/R8/ConfuserEx 是否在 PATH 或环境变量中。

CI 使用 `.github/workflows/ci.yml` 的 Python 3.8–3.15 矩阵（GitHub 托管 runner
不提供 3.6/3.7，另由 `legacy-docker` job 用官方 slim 镜像做 3.6/3.7 冒烟）；
Java/C# 编译测试在工具缺失时会自动跳过。

## 5. 回归命令

```bat
python -m unittest discover -s tests -v
python benchmarks/benchmark.py --quick
```

当前回归：**173 个测试文件（27 个慢测 / 146 个快速层），全量约 2k 项**
（`tests/` 下 `test_*.py` 全量发现，`python -m unittest discover -s tests`；
慢测清单见 `tests/slow_modules.txt`，快速层用 `python scripts/test_fast.py`），覆盖
multilang / py38_compat / ast_compat / v060 / v070 / v073 / v11 / v19 / p2 /
p3 / p4 / assets_v2 / cli_extra / jobs / merge（merge 项含真实双/三解释器用例）/
native_modules / rft_only / trace / vm_c / vm_fuzz。

构建端能力门（测试与产品一致，不满足时**显式报错或自动 skip**，静默错配
视为缺陷）：

- `--dyn` / `--rft-only` / `--native` / AST 改写系：需要 3.9+ 构建端
  （依赖 `ast.unparse`），3.8 构建端显式拒绝，相关测试自动 skip；
- `--vm`：仅 3.11–3.14 构建端（指令集差异），其余版本显式告警/拒绝；
- `--cipher aes`：构建端需 cryptography（AESGCM）；默认 `prf`
  纯标准库（SHA256 流 XOR + HMAC），**无 cryptography 也可用**（v1.6.1 起
  `rt.derive_layer_keys` 的 cryptography 导入已收进 aes 分支）。


## 6. 信创（麒麟 / 统信）Linux 兼容性矩阵（v1.11.76 P0）

信创桌面/服务器本质是 **Linux x86_64 / aarch64**，只要 glibc 与 CPython ABI
兼容，现有 `--rt py` / `--rt c` 就能运行。这里补的是**认证证据**而不是新功能：
工具在目标机上能否编译 C 运行时、加壳产物能否运行、回归是否通过。

矩阵定义在 `apelock/support_matrix.py` 的 `XINCHUANG_TARGETS`，可用
`apelock doctor --json` / `as_dict()` 读取。**下表全部是 `untested`**：
没有对应自托管 runner 的实测报告前，任何一项都不写成「已支持」。

| 目标 | 厂商 / 版本 | 架构 | runner 标签 | 状态 |
|---|---|---|---|---|
| `kylin-v10-sp3-x86_64` | Kylin V10 SP3 | x86_64 | `xinchuang-kylin-x86_64` | ⏳ 待实测 |
| `kylin-v10-sp3-aarch64` | Kylin V10 SP3 | aarch64 | `xinchuang-kylin-aarch64` | ⏳ 待实测 |
| `uos-20-x86_64` | UOS 20 | x86_64 | `xinchuang-uos-x86_64` | ⏳ 待实测 |
| `uos-20-aarch64` | UOS 20 | aarch64 | `xinchuang-uos-aarch64` | ⏳ 待实测 |
| `uos-23-x86_64` | UOS 23 | x86_64 | `xinchuang-uos-x86_64` | ⏳ 待实测 |
| `uos-23-aarch64` | UOS 23 | aarch64 | `xinchuang-uos-aarch64` | ⏳ 待实测 |

**明确不纳入本轮**：LoongArch / MIPS / RISC-V（`XINCHUANG_NOT_PLANNED`）。
它们不在现有编译器与 CPython ABI 产物矩阵内，需要独立工具链，不是「低成本
认证」能覆盖的；`--platform` 能解析这些名字不代表有二进制。

### 目标机自检

```bash
python3 scripts/xinchuang_compat_check.py \
  --target kylin-v10-sp3-x86_64 --output report.json
```

脚本零第三方依赖，逐项执行：目标匹配（读 `/etc/os-release` + `uname -m`，
厂商/架构不符直接 fail-closed）→ `doctor` → 目标机 `build-runtime` →
`pack --rt c` 产物运行（校验输出含 `42`）→ 关键单元测试。任一项失败退出码
非 0，报告始终落盘。**不要**在没跑过的情况下把矩阵状态改成 `tested`。

### 自托管 CI 入口

`.github/workflows/xinchuang-compat.yml` 只响应 `workflow_dispatch`（手动触发）：

- 输入 `target` 必须与上表一致，内部把 target 映射到 runner 标签；未知目标
  fail-closed，不会退化成公共 runner 上「假通过」；
- runner 需带 `self-hosted linux xinchuang-<vendor>-<arch>` 标签；
- 自检前先核对 `/etc/os-release` 与标签，报告以 artifact 归档；
- 报告人工复核后才允许改 `support_matrix.XINCHUANG_TARGETS[*].status`。

### 已有 Linux 证据（都不是麒麟/统信，不能替代上表）

- **Linux x86_64（VMware Ubuntu 22.04.5，真机）**：gcc 11.4 本机编译 C
  运行时 → 签名/冒烟 → `pack --rt c` 端到端输出 `LINUX_E2E_OK`；快速层
  894 tests / 78 模块 exit 0。
- **Linux aarch64（交叉编译，非真机）**：`aarch64-linux-gnu-gcc` 可产出真
  ARM ELF（`apelockrt.cpython-310-aarch64-linux-gnu.so`），`--platform
  linux-aarch64` 选择/fail-closed 逻辑已验证；**没有在真实 arm64 机器上
  运行过加壳产物**。
- 因此 6 个信创目标仍全部待实测；Ubuntu 证据只说明「技术上可移植」。

## 预编译运行时矩阵（v1.3）

各平台 × CPython 的 `apelockrt.*` 预编译产物由 CI 提供：见 `.github/workflows/runtime-matrix.yml`（tag/手动/每周例行触发；Windows/Linux/macOS × 3.9–3.14；**v1.11.63 起含 Linux arm64 腿**；固定盐跨平台合并单目录）。预编译二进制不随 PyPI 包分发——`build-runtime` 依赖包内自带的 C 源码（`apelock/runtime_src/apelockrt.c`）在目标机本机编译，或直接取用 Release 附件。

## v1.11.5 兼容性说明

- VM 生成器：3.11-3.14 构建端均支持（帧挂起仅 Python VM；async 生成器仍回退）。
- C-VM 异常 unwind：3.12-3.14；3.11 的异常表指令集未验证，含异常表函数在 3.11
  仍走 Python VM（安全回退）。
- 3.14.0rc1 全量 320 测试通过；正式版发布后需在 CI 矩阵复跑。

## v1.11.30 冻结 / 归档分发边界（实测）

v1.11.29 的两层加壳把内层密钥绑定到 loader 自身文件哈希 H，运行时必须读取
`__file__` 对应的 .py 源文件。冻结/归档后该文件**不存在**（PyInstaller 把脚本
编译进 PYZ；zipimport / PEX / zipapp 从归档内导入），产物会 `exit 4` 不可用。

| 分发形态 | 构建端设置 | ApeLock 层保护 | 文件级完整性承担方 |
|---|---|---|---|
| `pack` / `dir` 产出的 .py 直接落地运行 | 默认（自绑定开启） | 两层加壳 + 基线自哈希（篡改 exit 9 / 4） | ApeLock |
| `package --format pyinstaller`（onefile / onedir / `--windowed`） | 自动 `freeze=True` | 单层加壳 + 载荷加密 + 门禁；基线在源文件可读时仍生效 | exe 签名 / 校验 |
| `package --format wheel`（含 zipimport、PEX） | 自动 `freeze=True` | 同上 | wheel 签名 / 哈希 |
| 手工把 `locked .py` 交给 PyInstaller / zipapp | `pack --no-self-bind`（或 `Options(freeze=True)`） | 同上 | 外层归档 |
| `package --format nuitka` | 不经过 Python 加载器（AST 变换 + 门禁源码） | 原生编译 | 二进制签名 |
| `package --format launcher`（v1.11.58+，v1.11.60 补版本资源） | 自研 C 启动器执行已锁定加载器；`--rt c` 时随包运行时；`--python-home` 内嵌目标 home；`VERSIONINFO` 可配产品/公司/版本 | 两层加壳（源文件在磁盘，基线自哈希生效）+ C 级加载器门禁（篡改 exit 9）+ 注入类环境变量清理 | exe `.sha256` + Authenticode 签名 |
| `--rt c` 冻结产物 | 不经过 Python 加载器 | C 解密 + 运行时 Ed25519 签名链（篡改 .pyd exit 4） | exe 签名 |

**反旁路**：运行时不做「读不到 `__file__` 就跳过自绑定」的隐式降级——默认
产物在无源文件环境仍必须 `exit 4`，否则攻击者把文件 `exec` 成字符串即可绕过
自哈希。是否在构建端关闭自绑定是显式决定，可审计。

诚实边界：`freeze=True` 的单层产物不再具备「任何字节改动都解不开」的密码学
强制防篡改；攻击者可改 PYZ 归档内的 pyc。追求冻结产物的强防篡改应使用
`--rt c`（C 运行时签名链）+ 外层 exe 签名，而不是 `--rt py`。

### MicroPython 侧

- host / µPy unix port 无 `machine.unique_id()` 时，构建端 `mcu.host_uid()` 与
  运行端 `apelock_mcu.device_uid()` 统一为 `SHA256("apelock-mcu-host:"+platform)`
  的 64 位 hex，满足 `_validate_uid` 的 hex 契约；旧的非 hex 字符串会让带许可证
  的夹具在构建端直接失败。真机走 `machine.unique_id()`，不受影响。
- 交付物（loader / `main_enc.py` / `proj_enc.py`）经 mpy-cross
  1.19 / 1.20 / 1.22 / 1.23 / 1.29 编译均通过；`mpy_smoke.py` 在 CPython
  兼容层 9 项全 PASS（真 µPy unix port 由 `.github/workflows/micropython.yml` 覆盖）。
- **µPy loader 无文件级自哈希/签名链**：实测覆盖 `boot()` 可跳过门禁打印
  `BYPASSED`（载荷仍是密文，业务代码不会因此泄露）。设备级防篡改依赖
  固件集成（见 `docs/K230_HARDENING.md`），不是脚本层能力。
- 载荷篡改 / `.lic` 篡改均被 HMAC、Ed25519 验签拒绝；缺 `.lic` 亦拒绝。

### 载荷格式与 C 运行时二进制同步（并行分支合并后）

- `--payload-mode compact`（默认）= lzma 压缩 + 轮间免 b64 + 终层 b85；
  `legacy` = zlib + 全 b64（仅目标机使用旧版 C 运行时时需要）。
- 两层自绑定（默认 `--rt py` 且非冻结；v1.11.31 起 dyn 模式同样启用）
  下，两层之间的 blob 压缩必须跟随 `zfmt`，层编码固定 b64——否则运行端
  `z_n.decompress` 解不开外层（`exit 4`）。骨架态自哈希的 data 行还原锚
  定 b64 字面量，两种载荷格式下篡改均 `exit 9`；门禁被中和时内层 HMAC
  仍会拒绝（`exit 4`）。这是**篡改检测**，不是不可伪造签名：骨架哈希可
  由产物公开重算，攻击者能重新加密构造“校验全过”的产物，因此不得表述为
  “密码学强制防篡改”。
- **C 存根自完整性（v1.11.33）**：`--rt c` 非冻结产物内嵌构建期 SHA-256
  基线（运行前改写存根 `exit 9`）；冻结/归档路线自动关闭。它同样是
  **篡改检测成本**，不是签名。`--rt c` 嵌在二进制里的盐已改为 XOR 字节
  数组（不再是 64-hex 字符串），但盐仍可从产物恢复；无 `--outer-key` /
  `--outer-key-url` 时，许可证门禁可被离线重打包绕过。
- **C 运行时二进制不在版本库中**：更新 `runtime_src/apelockrt.c` 后必须
  重新 `build-runtime`（或等价编译）并用同一私钥重签
  `apelockrt.pyd.sig` / `apelockrt.pub`。旧 pyd 没有 compact 的
  b85 / lzma / inner_b64 解码能力，`--rt c` 产物会「载荷解码失败」；
  `build_py` 护栏还要求产物构建解释器与运行时编译时的 minor 版本一致。
- 仓库内 `apelockrt.pyd.sig` / `apelockrt.pub` 由开发机 dev key 生成，
  生产与其它构建机必须用各自私钥重新签名，不要复用开发密钥。

## 7. 已知边界（Known Boundaries，v1.11.91 收口）

以下不是新缺陷，而是当前版本**有意保留 / 尚未覆盖**的能力与环境边界。
已能在本地收口的部分（测试代码 3.6 兼容、3.9+ 特性门控、Rust clippy
门禁）已在本版修掉；其余项明确记录，避免后续计划把「未验证」当成
「已支持」。

### 7.1 构建端版本边界

- **3.6/3.7**：仅**源码级支持**（`dataclasses_compat`、`compat.*` 回退）；
  C 运行时与 Linux 原生 3.6/3.7 未验证；本机只在 Windows 嵌入版
  3.6.8 / 3.7.9 上跑过定向模块（144 模块 import、CLI、AST 兼容、
  MCP、单文件 pack→运行），**未跑全量回归**。测试代码已统一为 3.6
  可用的 subprocess 参数（`stdout/stderr=PIPE` +
  `universal_newlines=True`，由 `tests/test_py38_compat.py` 防回归）；
  依赖 3.9+ `ast.unparse` 的用例（`--dyn`、`lock --level L2`、BCC、
  MCU、`--rft-only`、`native`、注解剥离等）已加版本门控 skip。
  `--dyn` / BCC / MCU / `--rft-only` 在无 `ast.unparse` 的构建端显式
  报错，不产出错误产物。`pip install -e .` 的 `setuptools>=61` 不支持
  3.6，源码树运行不依赖安装。
- **3.8**：无 `ast.unparse`，`--dyn` / `--strings` / `--flatten` /
  `--assert-call` / BCC / MCU / `--rft-only` 的 AST 变换与 `native`
  的变换分支按设计不可用（显式报错或测试门控 skip）；`native` 仅保留
  门禁文本插入。本机没有 3.8 的 C 运行时产物，`--rt c` 在 3.8 上属于
  环境未覆盖（CI 3.8 腿只覆盖源码层回归）。

### 7.2 环境边界（本机验证条件）

- 本地 Docker 引擎不可用：`Dockerfile.legacy` 未在本机复跑，
  `legacy-docker` CI job 仍为 `continue-on-error` 冒烟（不是门禁）。
- Linux 验证：本机只能通过 WSL Python 3.10 与历史 VMware Ubuntu 22.04
  证据覆盖，**没有原生 Linux 3.6–3.9 解释器**；Linux 3.6–3.9 的源码层
  回归与 C 运行时构建不在本机结论内。

### 7.3 安全能力与证据边界

- **信创 6 个目标全部 `untested`**：Kylin V10 SP3 / UOS 20 / UOS 23 ×
  x86_64 / aarch64 没有自托管 runner 实测报告，矩阵状态保持
  `untested`（见 `apelock/support_matrix.py` 与 `xinchuang-compat.yml`）。
- **C-VM 停在 3.14**：3.11–3.14 已对拍；3.15 走 Py-VM 兜底，不声明为
  C-VM 支持；3.9/3.10 同样回退 Py-VM。
- **free-threading（3.13t/3.14t）仅实验腿**：只验证源码层不崩，C 门禁
  与 C-VM 的 GIL/引用计数假设未审查，`doctor` 标为未测试。
- **TPM quote 仅 swtpm 协议覆盖**：`hwroot-attest.yml` 用 swtpm +
  tpm2-tools 验证 quote/PCR 协议；实机 TPM / Secure Enclave helper 仍需
  外部环境与签名 helper，不声明已实机覆盖。
- **无第三方安全审计 / 认证**：仓库内不存在第三方审计报告或安全认证；
  已备审计委托包（`docs/AUDIT_READINESS.md`、`scripts/audit_bundle.py`），
  报告只能由外部机构出具。
- **授权中心仍是单进程部署**：SQLite/JSONL + `ThreadingHTTPServer`，
  多副本 HA / 异地容灾不在范围（见 `docs/CLAIMS.md` C-10）。

### 7.4 CI 门禁边界

- `apebox-build.yml` 的 `cargo clippy --release -- -D warnings` 已从
  `|| true` 改为**硬门禁**（v1.11.91 修掉 `apebox-core` / `apebox-cli`
  的 clippy 告警后通过）；`tests/test_release_consistency.py` 锁定该
  门禁不得退回 `|| true`。
- `fuzz.yml` 的 `crypto-asan` / `vm-asan` 仍是 `continue-on-error`
  （非阻断）：需要本地 ASAN/clang 环境才能复现，尚未提升为必需门禁；
  `python-api` fuzz 腿是阻断项。后续在稳定性达标后再转为必需。
- `legacy-docker`（3.6/3.7）与 3.13t/3.14t 实验腿均为
  `continue-on-error`；3.8–3.15 源码层矩阵与 `runtime-matrix.yml` 的
  3.9–3.15 C 运行时编译是必需腿。

### 7.5 资源协议与适配器边界（S7）

- **逻辑协议**：`docs/ASSET_PROTOCOL.md` 定义 APE-ASSET Protocol v1（逻辑
  清单 + `list/read/open/verify/close` 契约 + 能力位）。物理容器仍为
  `APEASSET1/2/3`；旧 `.ape` 全量可读，未改变任何既有字节格式。
- **profile 能力**：`python` 支持 v1/v2/v3（流式/随机访问/压缩/加密清单）；
  `desktop-v3`（ApeBox Rust）支持 v1/v2/v3 但对外仅整文件 `read`（不声明
  `stream`/`random_access`）；`mcu-v1`（K230）与 `c-v1`（轻量 C）仅支持
  `APEASSET1` 未压缩单块——`--target k230` 强制 v1 并拒绝分块/压缩选项，
  `c-v1` 密钥上下文仅 `bind_fp` + `outer_key`（不含 `code_seed`）。
- **可选适配器**：ONNX Runtime 优先使用内存字节；RKNN（路径型 SDK）把明文
  写入 0700 目录 + 0600 受限临时文件并在加载后立即覆写删除——**加载窗口内
  明文短暂落盘**，不承诺内存级防取证（硬件根防线仍是 Secure Boot / flash
  加密）。SDK 缺失时抛 `ImportError`，测试 skip 或注入 mock，不影响其他测试。
- **C Loader 编译回归**：`tests/test_asset_protocol.py` 通过本机 `gcc/cc/clang`
  编译 `ape_asset_loader.c` 跑夹具；**本机无 C 编译器时明确 skip**（不把未
  编译的 C 源算作已验证运行产物，需在具备编译器的环境/CI 复跑）。

### 7.6 V2 收口、弃用时间表与回滚开关（S8）

- **命令面**：ApeLock 对外 8 个核心命令，42 个旧命令保留为兼容别名（顶层
  帮助标 `(legacy)`，执行时 stderr 弃用提示，`APELOCK_NO_DEPRECATION=1`
  只静默提示、不改变映射）；ApeBox 对外 5 条（`run/verify/info/license/
  doctor`），9 个旧命令隐藏兼容（`LEGACY_COMMANDS`）。完整映射、升级步骤
  与检查单见 `docs/MIGRATION_GUIDE.md`。
- **弃用时间表**：旧别名**仅主版本可移除，且至少跨越两个次版本**；当前
  v1.11.x 处于兼容提示期，最早 V2.0 移除；扩展入口 `webui/center/gui/ds`
  不在移除范围；ABX v1/v2、LIC v2/v3/v4、APEASSET1/2/3 的**读取**兼容不随
  主版本移除。
- **回滚开关矩阵**（与 `MIGRATION_GUIDE.md` §6 一致）：
  - `--lic-version 3` / `sign_license(version=3)`：签发从默认 v4 回退 v3；
  - `APELOCK_ABX_V3=1`：中心交付从旧 v1/v2 灰度到 v3，取消变量即回退；
  - `apebox verify --advisory`：严格验签门禁的迁移排查出口（`run` 仍 fail-closed）；
  - `APELOCK_NO_DEPRECATION=1`：关闭弃用提示（不影响映射）；
  - `APELOCK_NO_GLOBAL_CONFIG=1`：关闭全局配置层；
  - `--krl/--krl-pubkey/--require-krl`：KRL 校验为显式启用；
  - `--staged` / `apelock.yaml`：回到旧分阶段构建路径。
- **演练与可复现验证**：`scripts/rollout_rollback_drill.py` 在临时目录依次验证
  `license keygen` → 默认 v4 签发/校验 → `--lic-version 3` 回退 → 旧别名
  `sign` 仍可用且提示可关 → `project migrate --dry-run`；对应回归
  `tests/test_s8_release_gate.py`。
- **本机门禁边界（S8.1 实测）**：冒烟层 252 项 OK（6 skip）；专项
  `module_size`/`release_consistency`/`claims_gate`/`cli_docs_sync`/S8 回归
  全绿；Rust `cargo test --release` 16+131 全绿。**快速层 1502 项：
  5 失败 + 1 错误（+132 skip）**，均为环境基线而非 S8 回归：5 项因
  `apelock_runtime/apelockrt.pyd` 为旧构建（S6 改了 `apelockrt.c` 后本机无
  MSVC 未重建，签名/keyinfo 失效），1 项 `sbom` 为 CPython 3.10 缺
  `tomllib` 致版本为空。本机环境**未安装 ruff 与 cargo-clippy** 且无网络
  安装，故 `ruff` 与 `cargo clippy --release -- -D warnings` 需在 CI/已装
  工具链环境复跑（CI `apebox-build.yml` 已锁定 clippy 为硬门禁）。
- **2026-12-20 复跑补充**：上一段 S8.1 的“未安装 ruff/cargo-clippy”是历史
  快照；当前本机 `ruff check apelock tests benchmarks scripts` 通过、
  `apebox` 与 `rust` 两 workspace 的 `clippy --release -- -D warnings`
  通过、`cargo fmt --check` 通过；`javac/java 1.8.0_302` +
  `dotnet 10.0.100-rc.1` 下 `tests/test_lic4_implementations.py` +
  `tests/test_lic4_krl_vectors.py` 36 passed（无 skip）；
  `scripts/audit_bundle.py` 在 `<3.11` 回退 `toml_subset`，Python 3.9
  回退路径与 Python 3.12 `tomllib` 路径均通过。仍在本机不可验证的环境
  边界不变：无 MSVC 故 `apelockrt.pyd` / Rust 运行时签名未重建，无 C
  编译器故 C Loader 编译用例 skip，无 PyCharm 平台 jars 故完整插件 UI
  编译记 skipped-env，无 ONNX/RKNN SDK 与 K230 真机，本机 Docker 不可用；
  这些跳过项不计入通过，详见 `docs/V2_ARCHITECTURE_GAP_ANALYSIS.md` §7。
