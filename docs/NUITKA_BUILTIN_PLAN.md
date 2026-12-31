# Nuitka 内置化方案：pack --rt c 直接产出原生二进制

> 状态：**已交付**（P0-P4 代码/测试/提交完成；真实 E2E 编译受沙箱网络限制，见第 9 节）
> 日期：2026-12-07
> 目标：`apelock pack --rt c` **默认**用内置编译器把已锁定加载器编译成原生 EXE；
> 同时自动配置 MSVC 编译器，用户无需 `pip install nuitka` 或手工 vcvarsall。
> 选项命名后端中立（`--format bin`），为将来编译器分叉留出空间。

---

## 1. 决策摘要（2026-12-07 用户拍板）

| 项 | 决策 |
|---|---|
| 入口 | `pack --rt c` **默认产出 EXE**（不再只出 `.py` 存根） |
| 选项名 | `--format bin`（后端中立命名，便于与 Nuitka 分叉）；兼容旧 `.py` 产物用 `--format py` |
| 版本 | **内置 Nuitka 4.4.1 源码**（已下载验证可运行） |
| 许可证 | 接受 Nuitka **AGPL-3.0**；vendor 目录保留 `LICENSE.txt` / `LICENSE-RUNTIME.txt` / `NOTICE.txt` |
| 范围 | 内置源码 + 自动配置 MSVC（检测/引导 Build Tools） |
| 产物 | 原生 EXE（保留 `--rt c` 的 C 门禁签名链） |

---

## 2. 许可证合规边界（关键）

- Nuitka 源码：**AGPL-3.0**（非 Apache/MIT）。官网明确：
  - "There is an exception to the AGPLv3 for the created binaries" —— **用户代码编译出的二进制不受 AGPL 约束**（类似 gcc）。
  - 但 **Nuitka 源码本身**若随产品分发，必须保留 LICENSE 并向接收者提供该部分源码。
- ApeLock 自身代码**不被传染**的前提：Nuitka 作为**独立 vendor 目录**保留原始许可证，
  不修改其源码（或仅做隔离适配、改动也按 AGPL 开放该目录），
  ApeLock 通过子进程调用而非 import 混链。
- 落地要求：
  1. `third_party/nuitka/` 完整保留 `LICENSE.txt` / `LICENSE-RUNTIME.txt` / `NOTICE.txt`
  2. 新增 `THIRD_PARTY_NOTICES.md` 汇总声明
  3. **不修改 Nuitka 源码本体**；适配层放在 `apelock/_nuitka_builtin.py`
  4. 分发产物（EXE）内嵌用户代码，不含 Nuitka 源码 → 无需随 EXE 分发 AGPL 源码
  5. 若后续要改 Nuitka 源码（如 patch 兼容性），改动单独以 AGPL 开放

---

## 3. 当前链路 vs 目标链路

### 现状（v1.11.58）
```
pack --rt c
  → obfuscate_source()        # 存根 .py（内嵌 C 门禁 + 签名验签）
  → 复制 apelock_runtime/     # apelockrt.pyd + .sig + .pub
  → 产物：app_locked.py + apelock_runtime/    （需目标机有 Python）
```

`native` 路线：`python -m nuitka`（外部依赖，未安装则失败）

### 目标
```
pack --rt c [--format py|bin]
  → obfuscate_source()         # 同现：生成已锁定加载器（临时）
  → 内置 Nuitka 编译 加载器 → EXE
      · --standalone / --onefile
      · 内嵌 apelock_runtime（C 门禁 + .sig + .pub）随包
  → 产物：app.exe（原生二进制，无需目标机 Python）
```

两种模式并存（`--rt c` 默认走新链路）：
- **默认（`--format bin`）**：内置 Nuitka 编译为 EXE（用户拍板）
- `--format py`：保留旧链路（`.py` + runtime 目录），供审计/排障/零回归场景

---

## 4. 技术设计

### 4.1 vendor 布局
```
apelock/
  _vendor/
    nuitka/
      __init__.py            # 空标记，不是 nuitka 本体
      nuitka-4.4.1/          # 完整源码（759 .py + build/ + bin/ + LICENSE*）
        nuitka/
        bin/nuitka
        LICENSE.txt, LICENSE-RUNTIME.txt, NOTICE.txt
  _nuitka_builtin.py          # 适配层：定位 vendor 路径、注入 sys.path、
                              # 构造 `python <vendor>/bin/nuitka ...` 命令
THIRD_PARTY_NOTICES.md
```
- 版本固定 **4.4.1**（PyPI 稳定版，已验证 sdist 可下载、~18MB 解压）
- 体积：压缩 sdist ~1MB，vendor 解压 ~18MB（git 仓库增加约 3-5MB 压缩后）

### 4.2 内置调用
```python
# apelock/_nuitka_builtin.py（伪代码）
def nuitka_command(source, out_dir, onefile=True, extra=()):
    vendor = os.path.join(os.path.dirname(__file__), "_vendor",
                          "nuitka", "nuitka-4.4.1")
    if not os.path.isfile(os.path.join(vendor, "bin", "nuitka")):
        raise RuntimeError("内置 Nuitka 缺失，请检查 vendor 完整性")
    env = os.environ.copy()
    env["PYTHONPATH"] = vendor + os.pathsep + env.get("PYTHONPATH", "")
    env["NUITKA_BIN_DIRECTORY"] = ...  # 若需
    return ([sys.executable, os.path.join(vendor, "bin", "nuitka"),
             "--onefile", "--remove-output",
             "--output-dir=" + out_dir, *extra, source], env)
```
- **不**import 混链，子进程调用，许可证隔离
- 复用现有 `native._nuitka_command()` 的参数拼装逻辑，抽出公共部分

### 4.3 MSVC 自动配置
复用 `launcher.py::_find_msvc_vcvars()`（已支持 vswhere + APELOCK_VCVARS 环境变量），
新增 `ensure_msvc_env()`：
1. 探测 vcvars64.bat（现有函数）
2. 若找到：通过 `vcvars64.bat && set` 抓取环境，提取 INCLUDE/LIB/LIBPATH 注入子进程
   （沙箱拦 `reg.exe` 的场景下，vcvarsall 可能拼不出 SDK 路径 → 增加手工补全分支：
   遍历 `HKLM` 不可用时用 `glob` 猜 `Windows Kits\10\Include\<ver>` 最大版本号）
3. 若未找到：给出明确引导（下载 VS Build Tools 命令 + 必须勾选 C++ 工作负载），
   `doctor` 命中有现成文案可复用
4. 环境变量 `APELOCK_NUITKA_SKIP_MSVC_CHECK=1` 供高级用户绕过（CI 已自配环境时）

### 4.4 C 门禁随包
- 现 `--rt c` 存根 `verify_runtime_dir()` 会找同目录 `apelock_runtime/apelockrt.pyd`
- Nuitka standalone 模式下需把 `apelock_runtime/` 作为数据文件带进 EXE：
  `--include-data-dir=apelock_runtime=apelock_runtime`
- onefile 模式解压到临时目录，路径解析要验证（`sys._MEIPASS` 兼容）
- 若 onefile 门禁路径不通，降级 standalone-first（目录分发）并显著告警

### 4.5 改动文件清单（预估）
| 文件 | 改动 |
|---|---|
| `apelock/_vendor/nuitka/` | 新增 vendor 源码（完整 sdist，含 LICENSE） |
| `apelock/_nuitka_builtin.py` | 新增：路径解析 + 命令构造 + 完整性自检 |
| `apelock/native.py` | 抽公共参数拼装；`_nuitka_command` 支持 `builtin=True` |
| `apelock/cli_pkg/_lock_pack.py` | `cmd_pack` 新增 `--format py|bin`，rt c 默认 bin 分支 |
| `apelock/cli_pkg/_common.py` | 新选项定义 |
| `apelock/launcher.py` 或新 `msvc_env.py` | `ensure_msvc_env()` |
| `apelock/doctor.py` | 内置 Nuitka / MSVC 就绪检查 |
| `THIRD_PARTY_NOTICES.md` | 新增合规声明 |
| `tests/test_v1159_nuitka_builtin.py` | 新增测试（mock 编译 + 路径 + 合规检查） |
| `pyproject.toml` | 版本号 1.11.59 |

---

## 5. 分阶段实施（done/pending）

| 阶段 | 任务 | 状态 |
|---|---|---|
| P0 | 完整下载 Nuitka 4.4.1 sdist，校验哈希与完整性 | done |
| P0 | vendor 源码入仓 + LICENSE/NOTICE + THIRD_PARTY_NOTICES.md | done |
| P1 | `_nuitka_builtin.py`：路径解析 + 命令构造 + 自检 | done |
| P1 | `native.py` 抽公共参数拼装，支持 builtin 模式 | done |
| P2 | `ensure_msvc_env()`：vcvars 环境抓取 + SDK 手工补全 | done |
| P2 | `doctor` 就绪检查 | done |
| P3 | `pack --rt c --format bin` 链路（默认）：C 门禁随包 + EXE 产物 | done（代码）/ E2E 受环境限制（E-1） |
| P3 | onefile / standalone 路径验证与降级 | done（代码）/ E2E 受环境限制（E-1） |
| P4 | 测试：vendor 完整性、命令构造、MSVC 探测、端到端（门控） | done（105 passed / 21 skipped，v1.11.62 关键测试组）|
| P4 | 全量回归 + 提交 | done（1341 passed / 113 skipped / 0 failed，commit `c63c940`）|

---

## 6. 风险与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| AGPL 传染争议 | 法律风险 | 子进程隔离 + vendor 独立目录 + 保留 LICENSE；不改 Nuitka 源码 |
| vendor 体积 18MB | 仓库膨胀 | 只带运行必需（nuitka/ + bin/ + LICENSE），排除 tests/ doc/ |
| onefile 下门禁路径失效 | EXE 启动失败 | standalone-first；onefile 需测 `sys._MEIPASS` 路径 |
| MSVC 环境探测在沙箱失败 | 无法编译 | 手工补 INCLUDE/LIB/LIBPATH（同本机既有方案） |
| 编译耗时长（大型项目） | 用户体验 | `--format py` 逃生舱保留旧链路；进度提示 |
| Nuitka 版本与 CPython 兼容 | 构建失败 | 固定 4.4.1 + 只支持当前平台/CPython，明确文档 |

---

## 7. 验收标准

1. `pack --rt c app.py`（默认 bin）产出可直接运行的 EXE（目标机无 Python）
2. EXE 内 C 门禁签名链有效：错误许可证拒绝、合法许可证运行
3. `doctor` 能报告内置 Nuitka 版本与 MSVC 就绪状态
4. 未安装 Nuitka 的干净环境能完成构建（仅靠 vendor + MSVC）
5. 全量回归 0 failed；`--format py` 显式保留旧行为零回归
6. AGPL 合规：vendor 目录 LICENSE 齐全，`THIRD_PARTY_NOTICES.md` 声明完备

---

## 8. 已确认决策记录（2026-12-07）

- 选项名：`--format bin`（后端中立，便于与 Nuitka 分叉）；旧链路下沉为 `--format py`
- 默认行为：`--rt c` **默认编译 EXE**（用户明确要求，覆盖原「保留旧行为零回归」建议）
- 版本：Nuitka 固定 **4.4.1**（当前 sdist 已下载验证）


---

## 9. 实施记录与已知限制（2026-12-07）

### 已完成
- P0-P3 代码全部落地：（1620 文件 / 26MB，
   已从  的  规则中精确豁免）、适配层、
  、、 链路、doctor 集成。
-  关键修复： 是编译后端源码（SCons 脚本 +
  static C 源），若被  规则误伤，vendor 入库后缺后端无法编译。
- P4 单元测试：15 passed / 1 skipped（E2E 开关 ）。

### 已知限制（端到端编译）
- 本机 Nuitka standalone/onefile 编译需要 Windows dependency walker 工具，
  首次运行会联网下载（缓存在 ~/AppData/Local/Nuitka/Cache/downloads/depends/）。
  本开发沙箱网络受限，编译在依赖分析阶段停滞（非代码缺陷）。
- 在具备网络的构建机上，首次编译完成后会缓存工具，后续编译正常。
- APELOCK_NUITKA_ALLOW_DOWNLOADS=0 离线模式要求预先缓存 dependency walker，
  否则 Nuitka 直接报 "FATAL: without dependency walker"。

---

## 10. v1.11.62 合并记录（2026-12-07）

- 与远端 v1.11.60/61 合并：外部 Nuitka 版本闸门 / 构建清单、Rust 运行时核心、
  Cython 模块引擎作为**可选路线**并入；内置 vendor 4.4.1 与
  `--format bin` 默认行为不变。
- `native` / `native --module` 在外部 Nuitka 缺失时回退到内置 vendor，
  编译命令同步切换后端（避免「闸门放行内置、命令仍找外部」的分裂）。
- `rt.build_runtime()` 的 MSVC 编译改用 `ensure_msvc_env()`，
  沙箱拦截 `reg.exe` 时靠手工 SDK 路径补全，C 运行时差分测试可运行。
- 版本号统一为 **1.11.62**（packer / pyproject / README），
  doctor 同时报告内置编译器与 Rust 运行时状态。

---

## 11. v1.11.63 免安装收口（2026-12-07）

| 阶段 | 内容 | 状态 |
|---|---|---|
| E1 | `easy-pack` 预检：外部 Nuitka 缺失时探测内置 vendor | done |
| E2 | `easy-pack` 闸门 + 编译命令同步走回退后端 | done |
| B1 | `--format py` + BCC 走回退闸门（原为无回退的 `nuitka_tool.gate()`） | done |
| B2 | 回退到内置时 BCC 编译命令同步切 vendor；失败提示不再误导"需 pip install" | done |
| V1 | 新增 `tests/test_v1163_no_install.py`；全量回归 | done（回归数字见提交记录） |
| D1 | README / 方案文档状态表、版本升 1.11.63 | done |
| E2E | 真实 EXE 编译（联网构建机） | 环境阻塞，非代码缺陷 |

**诚实边界（v1.11.63 当时）**：`package --format nuitka` 生成的 `.bat/.sh`
构建脚本仍写 `python -m nuitka`，面向外部工具链模板，当时未改。

---

## 12. v1.11.64 构建脚本去外部 Nuitka（2026-12-07）

| 阶段 | 内容 | 状态 |
|---|---|---|
| S1 | `render_bat/render_sh` 不再输出 `python -m nuitka`，改调 `python -m apelock.buildscript` 驱动 | done |
| S2 | 驱动 `run_build()` 内完成版本闸门 + 构建清单；编译固定用 `nuitka_prefix()`（随包 4.4.1） | done |
| S3 | vendor 缺失 fail-closed（退出码 3），闸门拒绝返回 2；提示不再写 `pip install nuitka` | done |
| S4 | 参数经 `--` 原样透传，sh 侧继续做 Windows→Linux 参数翻译 | done |
| V1 | `tests/test_buildscript.py` 补驱动/前缀/参数透传回归；全量回归 | done（回归数字见提交记录） |
| R1 | README 状态表与版本史更新，版本升 1.11.64 | done |

目标机仍需安装 ApeLock 包（`python -m apelock.buildscript` 入口），
但不再需要 `pip install nuitka`；MSVC / dependency walker 缓存前置条件不变。
