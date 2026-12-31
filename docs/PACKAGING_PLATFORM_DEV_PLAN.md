# ApeLock 打包平台 · 开发实施计划

> 依据：[PACKAGING_PLATFORM_REQUIREMENTS.md](PACKAGING_PLATFORM_REQUIREMENTS.md) v1.0（2026-12-03）
> 目标：把"零门槛自动化打包"需求拆成可执行、可验收、可排期的开发步骤。
> 原则：**复用现有代码，单一事实源**——CLI 与打包中心共用同一套扫描/参数/诊断实现。
>
> **进度（2026-12-04）**：M1-M7 全部完成 ——
> M1 `apelock/depscan.py` ✅ · M2 `apelock/packmap.py` ✅ · M3 `apelock/buildscript.py` ✅ ·
> M4 `apelock/packdiag.py`（诊断码/40-43 退出码/重试）✅ · M5 `apelock easy-pack` + `[pack]` 配置 ✅ ·
> M6 打包中心（提交时扫描 + `/api/build/<id>/deps` + 详情页依赖/诊断卡片）✅ ·
> M7 矩阵 6 场景 + `scripts/pack_matrix.py` ✅。
> 偏差说明：M6 的"编译前 build_worker 校验"未下沉到容器 worker（避免改 Docker 链路），
> 改为提交时扫描 + 失败时按日志尾部在 API/页面侧映射诊断码，效果等价且风险更低。

---

## 0. 总览

### 0.1 交付定义

| 入口 | 用户操作 | 结果 |
|---|---|---|
| CLI | `apelock packplan <项目> [--emit-bat] [--json]` | 依赖报告 + Nuitka 参数 + 可双击执行的构建脚本 |
| CLI（一键） | `apelock easy-pack <项目>` | 扫描→编译→冒烟→产物 + 汇总报告（一条命令） |
| 打包中心（Web） | 上传项目压缩包 → 任务页 | 依赖报告卡片 + 构建产物下载 + 失败诊断码 |

### 0.2 里程碑

| 里程碑 | 范围 | 对应需求 | 预估 |
|---|---|---|---|
| **M1** | 通用依赖扫描器 + CLI 预览 | §2 | 2 人日 |
| **M2** | Nuitka 参数映射引擎 | §3 | 2 人日 |
| **M3** | bat/sh 构建脚本生成 | §4 | 1.5 人日 |
| **M4** | 错误分级与诊断码 | §6 | 1.5 人日 |
| **M5** | CLI 一键打包集成 | §7（CLI 侧） | 3 人日 |
| **M6** | 打包中心（Web）集成 | §1/§7（平台侧） | 3 人日 |
| **M7** | 测试矩阵回归 + 文档发布 | §5/§8 | 2 人日 |

总计约 **15 人日**，分 3 个迭代：迭代 1 = M1+M2，迭代 2 = M3+M4+M5，迭代 3 = M6+M7。

### 0.3 文件落点总表

| 类型 | 路径 | 说明 |
|---|---|---|
| 新增 | `apelock/depscan.py` | 依赖扫描器（AST + 正则兜底），M1 |
| 新增 | `apelock/packmap.py` | 库→参数映射表 + 参数生成/校验，M2 |
| 新增 | `apelock/buildscript.py` | bat/sh 模板渲染，M3 |
| 新增 | `apelock/packdiag.py` | 诊断码 + Nuitka 错误解析 + 重试策略，M4 |
| 新增 | `apelock/cli_pkg/_packplan_cmd.py` | `packplan` 子命令，M1/M2/M3 |
| 新增 | `apelock/cli_pkg/_easy_pack_cmd.py` | `easy-pack` 子命令，M5 |
| 修改 | `apelock/cli_pkg/_main_parser.py` | 挂载新子命令 |
| 修改 | `apelock/packaging/uploads.py` | 上传后触发扫描、结果入库，M6 |
| 修改 | `apelock/packaging/server.py` | `GET /api/jobs/<id>/deps` 路由，M6 |
| 修改 | `apelock/packaging/webui.py` | 任务页"依赖报告"卡片，M6 |
| 修改 | `apelock/packaging/build_worker.py` | 编译前校验 + 诊断码回写，M4/M6 |
| 新增 | `tests/test_depscan.py` `tests/test_packmap.py` `tests/test_buildscript.py` `tests/test_packdiag.py` | 单元测试 |
| 新增 | `tests/fixtures/packmatrix/` | 6 个最小样例工程，M7 |
| 新增 | `scripts/pack_matrix.py` | 矩阵回归脚本，M7 |

### 0.4 复用清单（避免重复造轮子）

| 现有能力 | 文件 | 复用方式 |
|---|---|---|
| 顶层 import 提取（AST） | `apelock/imports.py` | 扫描器复用其 AST 遍历与 (line, col) 归属逻辑；`depscan` 扩展为全量依赖分类 |
| Nuitka 编译入口 | `apelock/native.py: build_native`、`apelock/package.py: pack_nuitka` | M5 一键打包直接调用，不重写编译流程 |
| 统一错误码 | `apelock/error_codes.py: ExitCode` | M4 诊断码与其对齐编号（新增 Packaging 段 40-49） |
| 产物冒烟 | `apelock/smoke.py: run_smoke / post_build_smoke / shellec_smoke` | M5 编译后自动冒烟 |
| 环境自检 | `apelock/doctor.py` | 扫描前检查 Nuitka/编译器版本，参数按版本适配 |
| 打包中心 | `apelock/packaging/{server,build_worker,uploads,webui}.py` | M6 只加"扫描/报告/诊断"三处钩子，不改排队与容器编译架构 |
| CLI 拆分约定 | `apelock/cli_pkg/` 每子命令一模块 | 新命令按同约定添模块并在 `_main_parser.py` 注册 |

---

## M1 · 通用依赖扫描器（需求 §2）

### 步骤 1.1 实现 `apelock/depscan.py`

```python
class DependencyScanner:
    def __init__(self, stdlib: set[str] | None = None,
                 lib_map: dict | None = None) -> None
    def scan_file(self, path: str) -> dict        # 单文件
    def scan_dir(self, root: str) -> dict         # 目录聚合（跳过 .venv/build/dist）
    # 返回结构（稳定契约，后续模块依赖）:
    # {
    #   "entry": str, "pyqt": "pyqt5|pyqt6|tkinter|None",
    #   "third_party": {"serial": True, "openpyxl": True, ...},
    #   "stdlib": ["os", "sys", ...],
    #   "dynamic": ["importlib.import_module(...)"],
    #   "files": [{"path": str, "ok": True}],   # 语法错误文件 ok=False
    # }
    def get_report(self) -> str                   # 中文文本报告
    def to_dict(self) -> dict                     # JSON 序列化
```

实现要点：
1. **AST 主扫描**：`ast.walk` 收集 `Import` / `ImportFrom`（`node.level == 0` 才按绝对模块名分类，相对导入归属本地包，不加入 third_party）。
2. **标准库判定**：优先 `sys.stdlib_module_names`（Python ≥3.10），3.9 用内置静态表兜底（需求稿的表补齐至约 200 项）；`typing_extensions` 等归 third_party。
3. **GUI 框架归一**：pyqt5/pyqt6/pyside2/pyside6/pyqt/pyside → `pyqt` 字段；tkinter 记为 `tkinter`。
4. **语法错误兜底**：`SyntaxError` → `_faulty_scan()` 正则扫描 `^\s*(?:from|import)\s+(\w+)`，同时记录 `files[i].ok=False`，不中断。
5. **动态导入识别**：匹配 `importlib.import_module("x")`、`__import__("x")`、`exec("import x")` 字面量参数，写入 `dynamic` 供报告提示"需人工确认"。
6. **修正需求稿两处缺陷**：`get_report()` 使用 `self._files` 而非未定义 `filepath`；报告不再假设单文件。

**验收标准**
- 对 `H:\work\Olfactometer\src\OEC.py`：`pyqt == "pyqt5"`，`third_party` 含 `serial/openpyxl/uuid`，标准差集不含第三方。
- 对含语法错误的文件：不抛异常，`ok=False` 且正则结果保留。
- 对目录：聚合多文件、去重、跳过 `.venv/build/dist/__pycache__`。

**测试（tests/test_depscan.py）**
- 正常导入（import/from-import/别名）
- 相对导入不计入 third_party
- 语法错误兜底
- pyqt 变体归一（PyQt5/PyQt6/PySide6）
- 动态导入识别
- 目录聚合与跳过规则

### 步骤 1.2 CLI 预览子命令 `apelock packplan`

- 新文件 `apelock/cli_pkg/_packplan_cmd.py`：`cmd_packplan(args)`。
- 参数：`path`（文件或目录）、`--json`、`--entry`（目录模式指定入口）、`--emit-bat FILE`、`--emit-sh FILE`（M3 接入）。
- `_main_parser.py` 注册：`packplan` 子命令 + help 文案（中文，与现有风格一致）。
- 退出码：扫描成功 `ExitCode.OK`；参数错误 `USAGE`；路径不存在 `GENERIC`。

**验收标准**：`apelock packplan H:\work\Olfactometer\src\OEC.py` 打印中文报告；`--json` 输出可被 `json.loads` 解析；无 Nuitka 环境也能运行（只扫描）。

---

## M2 · Nuitka 参数映射引擎（需求 §3）

### 步骤 2.1 映射表 `apelock/packmap.py`

数据驱动，单条结构：

```python
LIB_MAP = {
  # 库名: (kind, value, 可选附加)
  "serial":      ("package", "serial", ()),
  "openpyxl":    ("package", "openpyxl", ()),
  "uuid":        ("module",  "uuid", ()),
  "pandas":      ("package", "pandas", ()),
  "numpy":       ("package", "numpy", ()),
  "PIL":         ("package", "PIL", ()),
  "requests":    ("package", "requests", ()),
  "flask":       ("package", "flask", ()),
  "tkinter":     ("plugin",  "tk-inter", ()),
  "sqlite3":     ("data",    "sqlite3", ()),   # 标准库但 Nuitka 需显式
  ...            # ≥20 条，未知库默认 ("package", 原名, ()) 保守包含
}
```

### 步骤 2.2 参数生成 `build_nuitka_args(scan, project) -> list[str]`

```python
def build_nuitka_args(scan: dict, project: dict) -> list[str]
# project = {"entry": str, "name": str, "icon": str|None,
#            "onefile": bool, "console": bool|None}
```

规则（全部为断言式，顺序稳定便于快照测试）：
1. `--onefile`（默认）或 `--standalone`（`--sa` 时）。
2. `scan["pyqt"] == "pyqt5"` → `--plugin-enable=pyqt5`；`pyqt6` → `--plugin-enable=pyqt6`；`tkinter` → `--plugin-enable=tk-inter`。
3. `--assume-yes-for-downloads`。
4. 控制台：GUI（pyqt/tkinter）默认 `--windows-console-mode=disable`；纯 CLI 默认 `keep`；`--console` 可覆盖。
5. 第三方库按映射表 → `--include-package=` / `--include-module=`；同模块去重（`openpyxl` 与 `openpyxl.utils` 只留顶层）。
6. 图标：未显式指定时，在"入口所在目录 → 项目根 → 项目根/assets"依次找 `logo.ico`、`*.ico`、`*.png`（第一个），找不到不添加参数并在报告标注 `ICON_NOT_FOUND`（INFO 级）。
7. `--output-filename=<name>.exe`（非法字符 `\/:*?"<>|` 替换为 `_`）。
8. 入口路径放最后。

### 步骤 2.3 参数校验 `validate_args(args, project) -> list[PackDiag]`

- 冲突：`--onefile` 与 `--standalone` 同现 → `PARAM_FORMAT`（ERROR）。
- 缺入口文件 → `NO_ENTRY`（FATAL）。
- 路径含空格/中文 → 不报错，但在生成脚本时统一加引号（M3）。
- 重复参数 → 去重并记 INFO。

**验收标准**：对 OEC 项目生成的参数集合与 `build_oec.py` 手写参数**语义等价**（逐项 diff，白名单比对：允许缺 `--include-data-files=logo.ico`（由图标参数替代）等差异项）。

**测试（tests/test_packmap.py）**
- 映射表每一条生成正确参数
- 未知库走保守 `include-package`
- onefile/standalone 冲突诊断
- 图标搜索优先级
- 输出名清洗（`a/b:c*.exe` → `a_b_c_.exe`）
- 快照测试：固定输入 → 固定参数列表

---

## M3 · 构建脚本生成（需求 §4）

### 步骤 3.1 `apelock/buildscript.py`

```python
def render_bat(project: dict, args: list[str]) -> str
def render_sh(project: dict, args: list[str]) -> str
```

需求稿模板的**修正项**（写进实现与测试）：
1. `if errorlevel 0` → `if not errorlevel 1`（原写法恒真，失败分支永远走不到）。
2. 所有路径加双引号并统一 `cd /d "%~dp0"`，支持空格/中文路径。
3. 头部 `chcp 65001 >nul`，日志按 UTF-8 落盘 `build_YYYYmmdd_HHMMSS.log`。
4. 失败时打印日志路径 + 退出码，成功时打印产物路径并 `pause` 可配置。
5. sh 版：`set -euo pipefail`、`"$@"` 安全传参、`--mode=onefile`（Linux Nuitka 无 `--onefile` 别名需注意版本，统一用 `--onefile` 并注明 Nuitka ≥2.0）。

### 步骤 3.2 CLI 接入

`apelock packplan --emit-bat build_myapp.bat`、`--emit-sh build_myapp.sh`；`--emit-bat` 同时打印参数预览。

**验收标准**：生成的 bat 在无 Python 污染的干净目录中双击 → 成功产出 exe；日志文件存在且含完整 Nuitka 输出。

**测试（tests/test_buildscript.py）**
- golden-file：固定 project+args → 固定脚本文本
- errorlevel 分支文本断言
- 空格/中文路径引号断言
- sh 语法检查（`bash -n`，CI 上 skipif 无 bash）

---

## M4 · 错误分级与诊断码（需求 §6）

### 步骤 4.1 诊断码定义 `apelock/packdiag.py`

```python
class PackDiag(enum.Enum):
    ICON_NOT_FOUND     # INFO
    PYQT_PLUGIN_MISSING   # ERROR
    NETWORK_TIMEOUT    # WARNING（可重试）
    PARAM_FORMAT       # ERROR
    MISSING_LIB        # ERROR
    SYNTAX_ERROR       # ERROR
    NO_ENTRY           # FATAL
    COMPILE_FAILED     # FATAL

DIAG_TEXT = {PackDiag.X: {"msg": 中文文案, "fix": [3 条一键修复建议],
                          "retry": 3 或 0, "fallback": "..."}}
```

编号与 `apelock/error_codes.py` 对齐：在 `ExitCode` 增加 `PACK_* = 40..49` 段（40=依赖扫描失败，41=参数生成失败，42=编译失败，43=产物校验失败）。

### 步骤 4.2 Nuitka 错误解析 `parse_nuitka_error(stderr_tail: str) -> PackDiag | None`

关键词表（首版 ≥12 条，随线上样本增补）：
- `No module named 'PyQt5'` → `PYQT_PLUGIN_MISSING`
- `Failed to download` / `Connection` / `timed out` → `NETWORK_TIMEOUT`
- `SyntaxError` / `invalid syntax` → `SYNTAX_ERROR`
- `can't open file` / `FileNotFoundError` → `NO_ENTRY`
- `gcc`/`cl.exe` 缺失 → `COMPILE_FAILED`（附 VS Build Tools 指引）

### 步骤 4.3 重试策略 `run_with_diag(fn, diag, attempts=3)`

- 仅 `NETWORK_TIMEOUT` 自动重试（指数退避 2s/4s/8s）；其余直接返回诊断。
- 重试仍失败 → 输出"建议手动安装 Visual C++ 运行时/VS Build Tools"进报告。

**验收标准**：注入需求稿 §6.2 的 5 类典型错误日志，全部命中正确诊断码；中文文案含"错误类型/影响范围/一键修复建议"三段式。

**测试（tests/test_packdiag.py）**：错误日志 → 诊断码 参数化用例；重试次数断言（mock 时间）；填充文案格式断言。

---

## M5 · CLI 一键打包集成（需求 §7，CLI 侧）

### 步骤 5.1 新子命令 `apelock easy-pack`

```
apelock easy-pack <project> [--entry X] [--name N] [--icon I.ico]
                 [--onefile|--sa] [--console|--gui] [--outdir dist]
                 [--dry-run] [--json]
```

流程（严格顺序，每步可单独失败并返回诊断码）：
1. `DependencyScanner.scan_dir/scan_file`
2. `build_nuitka_args` + `validate_args`
3. `--dry-run` 到此为止（打印参数与报告）
4. 环境预检：`doctor` 检查 Nuitka 版本 / 编译器（失败 → `COMPILE_FAILED` + 指引）
5. 编译：`from apelock.native import build_native`（复用，不重写）
6. 冒烟：`post_build_smoke`（复用；GUI 用 offscreen，exe 加 ShellExecute 路径）
7. 产物校验：文件存在、大小 > 阈值、`--json` 输出 {deps, args, artifacts, seconds, diag}

### 步骤 5.2 项目配置 `apelock.toml [pack]`

```toml
[pack]
entry = "src/app.py"
name = "myapp"
icon = "assets/logo.ico"
onefile = true
console = false
outdir = "dist"
```

复用现有 `project_config.py` 的 TOML 读取与校验模式；CLI 参数优先于配置。

### 步骤 5.3 汇总报告

- 文本：依赖清单 / 生成参数 / 耗时 / 产物路径 / 诊断结果（人读）。
- JSON：机器可读（CI 集成用）。

**验收标准**：在全新虚拟环境对 OEC.py 执行一条命令产出 exe 且冒烟通过；`--dry-run` 无副作用；失败场景返回正确退出码（40-43）。

**测试**：`tests/test_cli_packplan.py`（parametrize：--dry-run/正常/坏入口/未知库），e2e 用 `@pytest.mark.skipif(shutil.which("nuitka") is None)` 守护。

---

## M6 · 打包中心（Web）集成（需求 §1/§7，平台侧）

### 步骤 6.1 服务端扫描钩子

- `packaging/uploads.py`：解包完成后（`_stage_inputs` 前后）调用 `depscan.scan_dir`，结果写入任务元数据 `deps_json`（sidecar 文件，避免改表结构）。
- `packaging/server.py`：新增 `GET /api/jobs/<id>/deps`（租户鉴权、404/403 语义与现有路由一致）。
- `packaging/build_worker.py`：编译前用 `validate_args` 校验，失败时不进容器直接回写诊断码（省容器时间）；编译失败时 `parse_nuitka_error` 把诊断码写进 job 的失败原因。

### 步骤 6.2 Web UI

- `packaging/webui.py`：任务详情页新增"依赖报告"卡片（第三方库列表、GUI 框架、生成参数、诊断建议），复用现有 i18n 与卡片组件；上传后轮询 `/deps` 展示。

### 步骤 6.3 平台侧诊断展示

- 失败任务页显示：诊断码（PackDiag 名称）+ 中文原因 + 修复建议，替代裸 stderr。

**验收标准**：上传 OEC 压缩包 → 任务页可见依赖报告；上传缺 §entry 的坏包 → 任务失败且展示 `NO_ENTRY`；人为断网构建 → `NETWORK_TIMEOUT` + 重试记录。

**测试**：`tests/test_packaging_deps.py`（uploads 钩子单测、deps API 冒烟、诊断回写单测）。

---

## M7 · 测试矩阵回归与发布（需求 §5/§8）

### 步骤 7.1 矩阵样例工程（tests/fixtures/packmatrix/）

| 场景 | 样例 | 关键依赖 | 断言 |
|---|---|---|---|
| A GUI | pyqt_app.py | PyQt5 | 进程存活、无黑框（console disable） |
| B 数据处理 | data_app.py | openpyxl | 产物可导入/写出 xlsx |
| C 串口 | serial_gui.py | serial + PyQt5 | 参数含 include-package=serial |
| C' 串口无GUI | serial_cli.py | serial | console keep |
| D Web 后端 | web_app.py | flask | 启动后端口可连 |
| E 多库混合 | mix_app.py | PyQt5+serial+openpyxl | 全部参数齐全 |

### 步骤 7.2 回归脚本 `scripts/pack_matrix.py`

- 遍历矩阵：扫描 → 参数 → 编译（可 `--dry-run` 跳过编译）→ 冒烟 → 生成 `matrix_report.md`。
- CI 集成：`--dry-run` 模式无 Nuitka 依赖；完整模式 skip 无编译器环境。

### 步骤 7.3 文档与发布

- `docs/USAGE.md` 增"一键打包（easy-pack / packplan）"章节（含 3 个最小示例）。
- README 导航收录本计划与需求规格（已有）。
- 发版检查单：`ruff`、全量 pytest、`apelock doctor`、CHANGELOG、版本号。

**验收标准**：矩阵 `--dry-run` 6/6 通过（CI 每次跑）；完整模式本机 6/6；文档按步骤可复现。

---

## 3. 需求 → 步骤 追踪矩阵

| 需求条款 | 覆盖步骤 | 交付物 |
|---|---|---|
| §2 通用依赖扫描算法 | M1 | `depscan.py` + `test_depscan.py` |
| §3 通用参数映射表 | M2 | `packmap.py` + `test_packmap.py` |
| §4 通用脚本模板 | M3 | `buildscript.py` + `test_buildscript.py` |
| §5 通用测试用例 | M7 | 矩阵样例 + `pack_matrix.py` |
| §6 错误处理策略 | M4 | `packdiag.py` + `test_packdiag.py` |
| §7 使用流程全景 | M5（CLI）+ M6（Web） | `easy-pack` / `/api/jobs/<id>/deps` |
| §8 立即行动计划 | 全部里程碑 | 本计划排期 |

### 对需求稿样例代码的修正清单（实现以本计划为准）

1. `get_report()` 引用未定义 `filepath` → 用 `self._files` 聚合。
2. `build_nuitka_command()` 的 `f"...{scan_results["icon_path"]}"` 嵌套双引号语法错误 → 独立变量后拼接。
3. bat 模板 `if errorlevel 0` 恒真 → `if not errorlevel 1`。
4. §8 两个"8.3 第三阶段"重复 → 本计划合并为 M6/M7。

---

## 4. 风险与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| Nuitka 版本参数差异 | 生成的参数在旧版报错 | 扫描前 `apelock doctor` 探测版本，参数按版本开关（白名单表带 `min_version`） |
| 编译组件下载失败（网络） | 首次打包失败 | `NETWORK_TIMEOUT` 重试 3 次 + 镜像/离线安装指引 |
| 大项目扫描耗时 | 平台任务延迟 | 目录扫描缓存（按 mtime）+ 并发文件扫描上限 |
| CLI 与 Web 行为漂移 | 两处结果不一致 | 共用 `depscan/packmap/packdiag`（单一事实源），Web 只是调用方 |
| 中文/空格路径 | 脚本执行失败 | M3 全链路引号 + `chcp 65001` + 专项测试 |
| 未知第三方库漏包 | 运行时 ImportError | 未知库默认 `include-package` 保守包含 + 报告标注 |

## 5. 完成定义（DoD）

每个里程碑须同时满足：
- 新增/修改代码通过 `ruff` 与全量 `pytest`；
- 单元测试覆盖新增模块的公共函数（正常 + 边界 + 失败路径）；
- 文档（docstring + 本计划勾选）同步；
- 提交信息遵循 `feat(packplan): ...` 约定并推送 Gitea。

## 6. 迭代排期

| 迭代 | 内容 | 出口标准 |
|---|---|---|
| 迭代 1（第 1 周） | M1 + M2 | `apelock packplan OEC.py` 输出与手写参数语义等价 |
| 迭代 2（第 2 周） | M3 + M4 + M5 | `apelock easy-pack` 一条命令出 exe（冒烟通过） |
| 迭代 3（第 3 周） | M6 + M7 | 上传→依赖报告→构建→诊断 全链路；矩阵 6/6 |
