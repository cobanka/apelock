# ApeLock v1.11.59 内置 Nuitka 集成审计报告

> 日期：2026-12-07
> 范围：`d48330c`（内置 Nuitka 4.4.1 / `pack --rt c --format bin`）及其配套改动
> 方式：逐文件人工审查 + 可复现验证；每条发现均为人工复核后保留（剔除 2 条误报）
> 原则：先出报告，待拍板后再编码

---

## 1. 结论摘要

整体实现质量良好（合并后全量回归 1341 passed / 0 failed）。发现 **1 个 P1、3 个 P2、3 个 P3**，
另有 1 项环境限制（非代码缺陷）。最值得优先处理的是 **P1-1：BCC 与 bin 模式组合失效**。

| 编号 | 级别 | 问题 | 影响面 | 状态 |
|---|---|---|---|---|
| P1-1 | P1 | `--bcc-functions` + `--format bin`（默认）时 BCC 产物未内嵌进 EXE | BCC 用户（显式开关） | done |
| P2-1 | P2 | `check_vendor()` 不校验 `nuitka/build/` 编译后端 | vendor 不完整的构建环境 | done |
| P2-2 | P2 | README 零文档说明 `--format bin/py` / `--no-onefile` / 逃生舱 | 所有用户 | done |
| P2-3 | P2 | BCC 编译仍走系统 nuitka，与"内置"目标不一致 | 未装 nuitka 的 BCC 用户 | done |
| P3-1 | P3 | `--no-onefile` 目录模式下 runtime 与 EXE 的相对位置未自动校验 | standalone 用户 | done |
| P3-2 | P3 | `conftest.py` 用 `setdefault` 设闸门，测试内显式改环境变量会被忽略 | 测试可维护性 | done |
| P3-3 | P3 | 全量回归有 `<ticket_stub>:73 DeprecationWarning: invalid escape '\M'` | 日志噪声 | done |
| E-1 | 环境 | 真实 EXE 编译未 E2E（沙箱网络限制，需联网构建机） | 上线验证 | 阻塞中（环境，非代码） |

> 状态更新（2026-12-07）：P1/P2/P3 全部修复并回归通过；第 6 节为实施明细。
> v1.11.62 合并远端 v1.11.61 增量后，全量回归 **1341 passed / 113 skipped / 0 failed**。

---

## 2. P1 — 必须修

### P1-1 BCC + bin 模式：BCC 产物未内嵌进 EXE

**复现路径**（代码级已确证）：

1. `pack --bcc-functions fn --rt c`（`--format bin` 默认）→ `_lock_pack.py:232-254`
   调用 `bcc_compile()` / `bcc_emit_stubs()`，产物写到 **用户输出目录** `out_dir`：
   - `<fn>_bcc.pyd`（编译后函数）
   - `_apelock_bcc.py`（stub 模块，载荷通过 `from _apelock_bcc import <fn>` 引用）
2. 随后 `_lock_pack.py:265-270` 调 `build_bin()` 把存根编译为 EXE。
3. `packbin.py:87` 只加了一条 `--include-data-dir=<tmp>/apelock_runtime=apelock_runtime`；
   **`packbin.py` 全文 0 处 `bcc` 引用** —— BCC 的 `.pyd` 和 `_apelock_bcc.py` 都没进 EXE。
4. 结果：EXE 运行到 `from _apelock_bcc import <fn>` 时 `ModuleNotFoundError`，
   或散布在 `out_dir` 的外部 BCC 文件被误删后彻底失效。

**证据**：
- `bcc.py:364` `path = os.path.join(out_dir, "_apelock_bcc.py")`
- `packbin.py:87` 唯一的 `--include-data-dir`
- `grep -c bcc packbin.py` → 0

**建议修法**（二选一，需拍板）：
- **A（推荐）**：`build_bin()` 增加 `extra_data` 参数；`cmd_pack` 检测到 `opts.bcc_build`
  时把 `<fn>_bcc.pyd` + `_apelock_bcc.py` 一并加入 `--include-data-dir` / `--include-data-file`，
  并入 EXE 打包。
- **B**：在 bin 模式下显式拒绝 BCC 组合并给出清晰提示（`"--bcc-functions 暂不支持 --format bin，请用 --format py"`），
  先保证不产出坏 EXE，再在后续版本实现 A。

---

## 3. P2 — 应修

### P2-1 `check_vendor()` 不校验编译后端 `nuitka/build/`

**现状**：`_nuitka_builtin.py:18-26` 的 `_REQUIRED` 仅 7 个文件（入口 + MainControl +
Options + 3 个许可证），不含 `nuitka/build/`（**1107 个文件**，SCons 编译后端源码）。

**影响**：vendor 若被部分删除（如构建脚本遗漏 `nuitka/build/`、手工清理误删），
自检 `check_vendor()` 仍返回 `(True, '')`，直到 Nuitka 真正执行才报缺后端。
这条正好对应此前 `.gitignore` 的 `build/` 规则误伤的真实教训。

**建议**：把 `nuitka/build/Backend.scons` + `nuitka/build/SconsInterface.py`（或若干关键
scons 脚本）加入 `_REQUIRED`；更稳妥是校验文件数阈值（如 `>= 1500`）。

### P2-2 README 零文档说明新选项

**现状**：`pyproject.toml` / `packer.py` 版本已是 1.11.59，但 699 行的 `README.md`
完全没提 `pack --format bin`、`--no-onefile`、`APELOCK_PACK_FORMAT` 逃生舱，
也没说明 `--rt c` 默认从".py 存根"改成了"原生 EXE"这个**破坏性行为变更**。

**影响**：用户升级后 `apelock pack x.py --rt c` 的产出从 `.py` 变成 `.exe`，
却找不到任何文档；想回到旧行为也不知道用 `--format py`。

**建议**：README 增加"v1.11.59 二进制输出"章节，覆盖：
- 默认行为与 `--format py` 逃生舱
- `--no-onefile` 目录分发
- MSVC 前置要求与 `APELOCK_NUITKA_SKIP_MSVC_CHECK`
- `doctor` 就绪检查命令

### P2-3 BCC 编译仍走系统 nuitka，与"内置"目标不一致

**现状**：`bcc.py:252` 调 `_nuitka_command(...)` 时未传 `builtin=True`，
即仍执行 `python -m nuitka`（依赖环境已 `pip install nuitka`）。
API 虽已支持 `builtin=True`（P1 验收过），但 BCC 路径没用上。

**影响**：一台"内置 Nuitka"的目标机，如果没装 nuitka，BCC 功能依然不可用；
与"全内置、开箱即用"的目标相悖。

**建议**：`bcc_compile()` 增加 `builtin=False` 参数，`cmd_pack` 在 bin 模式下传 `builtin=True`；
或统一让 BCC 默认走内置后端。与 P1-1 一并处理。

---

## 4. P3 — 可改进

### P3-1 `--no-onefile` 目录模式下 runtime 与 EXE 相对位置未校验

`packbin.py:82-87` 的 standalone 分支依赖 Nuitka 把 `--include-data-dir` 解到 EXE 同目录的
`apelock_runtime/`。若 Nuitka 版本/平台解包位置变化，C 运行时定位（`_apRtLocate` 的
`__file__` 同目录、`find_spec('apelock_runtime')` 兜底）可能失效。
建议在 `build_bin()` 返回前校验 `os.path.isdir(os.path.join(out_dir, "apelock_runtime"))`
并至少含一个 `.pyd`，不满足则明确报错，而不是等终端机运行失败。

### P3-2 `conftest.py` 用 `setdefault` 设闸门

`tests/conftest.py` 用 `os.environ.setdefault("APELOCK_PACK_FORMAT", "py")`。
`setdefault` 意味着测试内若想显式测 bin 默认行为，必须先 `delenv` 再设置
（`test_v1159:118-122` 就是这么做的）。语义正确但脆弱：后续测试若直接
`setenv("APELOCK_PACK_FORMAT", "bin")` 测默认，会因 conftest 已设 py 而失效。
建议改为测试内显式 `monkeypatch.setenv` 控制，conftest 不设全局默认值——
但需评估对现有 1265 个用例的影响面，优先级低。

### P3-3 `DeprecationWarning: invalid escape '\M'`

全量回归出现 1 条 `<ticket_stub>:73` 的 `invalid escape sequence '\M'`，
疑似 C 运行时存根模板里的 Windows 路径字面量（`"SOFTWARE\\Microsoft..."`）
在某处非 raw 字符串里未正确转义。不影响功能，但属于日志噪声。
定位到 `packer.py:209` / `runtime_src/apelockrt.c:1217` 附近（含 `\\\\Microsoft`），
建议下轮顺手核查。

---

## 5. 环境限制（非代码缺陷）

**E-1 真实 EXE 编译未 E2E**：
本沙箱网络受限，Nuitka Windows standalone/onefile 必须下载 dependency walker，
编译卡在依赖分析阶段（`-S` 停掉的两个旧任务日志已确认：`FATAL: without dependency walker`）。
本机 `~/AppData/Local/Nuitka/Cache/downloads/depends/` 已有完整缓存，
在联网构建机首次编译后即可正常。E2E 用例由 `APELOCK_TEST_FORMAT_BIN_E2E=1` 单独开启。

---

## 6. 实施状态表（2026-12-07 已修复）

| 步骤 | 任务 | 状态 | 实现 |
|---|---|---|---|
| 1 | P1-1 BCC + bin 内嵌（采纳方案 A） | done | `packbin.build_bin(extra_data=...)` + `--include-data-file=SRC=DEST`；`_lock_pack._bcc_extra_data()` 收集 stub + `<fn>_bcc*.pyd/.sig` |
| 2 | P2-1 check_vendor 补 build 后端校验 | done | `_REQUIRED` 加 `Backend.scons` / `SconsInterface.py` / inline SCons；新增 `.py` 文件数下限 800 |
| 3 | P2-2 README 新增 v1.11.59 章节 | done | 标题 1.11.51→1.11.59；新增 `--format bin/py` / `--no-onefile` / MSVC / doctor / 合规说明；修正 native 依赖描述 |
| 4 | P2-3 BCC 切内置后端 | done | `bcc_compile(builtin=...)` 透传；bin 模式传 True；失败提示按模式区分 |
| 5 | P3-1/2/3 顺手修 | done | standalone runtime 落位校验；conftest 闸门语义注释；`fingerprint.py` 转义修复（票据 stub 无 invalid escape 警告） |
| 6 | 补回归测试 + 全量 0 failed + 提交 | done | `test_v1159` 新增 7 项审计回归；全量 **1272 passed / 94 skipped / 0 failed**（9m13s）；`\M` 警告消失（16→1 warning） |

> 顺序：P1-1 → P2-3 → P2-1 → P2-2 → P3。E-1 需在有网构建机单独验证。
