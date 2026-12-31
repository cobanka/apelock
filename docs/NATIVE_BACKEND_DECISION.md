# 能否摆脱 Nuitka？（v1.11.58 审计与决策）

> 结论先行：
>
> 1. **如果目标是「生成 exe / 不依赖 Nuitka 交付」——可以，而且今天就能做**：
>    `pack --rt c` + `package --format pyinstaller`，或 `apebox` ABX/自解压壳。
> 2. **如果目标是「把任意 Python 逻辑编译成机器码」——没有等价替代**。
>    Nuitka 仍是唯一成熟的「任意 Python → C → 机器码」编译器；Cython/mypyc
>    都只覆盖子集，且仍要自己解决 CPython 运行时打包。
> 3. **更值得投入的方向不是替换编译器，而是自研/复用原生启动器 +
>    `--rt c`**：EXE 是原生的，用户代码是加密字节码 + C 门禁。安全性
>    高于「Nuitka 编译 + Python 级门禁」，工程量也远低于自写 Python→C。

---

## 一、当前 native 链路到底用 Nuitka 做了什么

| 能力 | 实现位置 | 说明 |
|---|---|---|
| 门禁源码 + AST 变换合并进用户源码 | `apelock/native.py:359` `prepare_native_source()` | 纯 Python 端完成，与 Nuitka 无关 |
| 源码 → C → 机器码 | `apelock/native.py:454` `_nuitka_command()` / `:500` `build_native()` | 调用 `python -m nuitka --standalone/--onefile` |
| 依赖收集 + CPython 运行时打包 | Nuitka standalone | 这是 Nuitka 最难被替代的部分 |
| 模块级 `.pyd/.so` | `apelock/native.py:605` `build_native_modules()` | `nuitka --module` |
| 函数级 BCC | `apelock/bcc.py:240-257` | 复用 `_nuitka_command` + `--module` |
| 门禁（许可证/有效期/指纹/反调试） | `apelock/native.py:158` `build_gate_source()` | Python 源码级，编译后仍在机器码里可 patch |

Nuitka 的边界（官方与仓库文档一致）：

- 只能编译**当前平台 + 当前 CPython**，无交叉编译矩阵；
- 不保证常量/字符串/元数据完全不出现；
- 不提供运行时完整性签名链——`--rt c` 才有
  （`docs/COMPATIBILITY.md:210-214`）。

---

## 二、替代路线对比

| 路线 | 产出是原生 EXE？ | 用户逻辑是机器码？ | 现状 | 主要代价 |
|---|---|---|---|---|
| **Nuitka**（现状） | 是 | 是 | 已集成 | 构建慢、依赖 MSVC、大型项目兼容性/体积问题 |
| **`--rt c` + Python** | 否（.py 存根 + .pyd） | 否（加密字节码） | **已成熟** | 目标机需 Python |
| **`package --format pyinstaller`** | 是 | 否（PYZ 字节码） | **已集成** | 依赖 PyInstaller；需 `--rt c` 时随包运行时 |
| **`apebox` ABX / 自解压 exe** | 是（Rust 壳） | 否 | **已有** | 运行端仍调用 `python`（`self_extract.rs:252-257`） |
| **Cython** | 需另配启动器 | 部分（逐模块） | **已集成**（`native --module --module-engine cython`） | 语义差异、装饰器/动态特性坑、仍要打包运行时 |
| **mypyc** | 需另配启动器 | 仅类型注解代码 | 未集成 | 要求 mypy 类型，非任意 Python |
| **自写 Python→C 转译器** | 是 | 是 | 无 | 不现实；等于重做 Nuitka |

关键事实：`apelockrt` 是 **Python C 扩展模块**，不是独立 EXE
（`apelock/runtime_src/apelockrt.c:4672` `PyInit_apelockrt`）；
`--rt c` 的存根是 `.py`（`apelock/rt.py:533` `_STUB_TEMPLATE`）。
所以 `--rt c` 本身不能直接产出 exe，必须再配一个启动器/打包器。

---

## 三、PoC → 产品化：`package --format launcher`（v1.11.58 已落地）

PoC 环境：uv CPython 3.11.13 + VS 2022 Build Tools；临时目录
`%TEMP%\opencode\launcher_poc`（未进仓库）。

PoC 的关键结论已产品化到 `apelock/launcher.py`：

```bat
:: 1) 先用 build-runtime 生成带签名的 C 运行时（或 --use-runtime）
apelock build-runtime -d rt --key keys\private.pem

:: 2) 原生启动器 + 已锁定加载器（默认 --rt c）
apelock package app.py --format launcher --rt c --use-runtime rt ^
    --output-dir dist --output-name app

:: 3) 免装 Python（复制当前 CPython 运行时到 dist/python）
apelock package app.py --format launcher --rt c --use-runtime rt ^
    --bundle-python --output-dir dist --output-name app

:: 3b) 最小运行时：只带标准库，排除体积巨大的 site-packages
apelock package app.py --format launcher --rt py ^
    --bundle-python --bundle-stdlib-only --output-dir dist --output-name app

:: 3c) 精确裁剪：排除指定相对路径/目录名（可重复）
apelock package app.py --format launcher --rt py ^
    --bundle-python --bundle-exclude Lib/site-packages/torch ^
    --bundle-exclude site-packages/matplotlib --output-dir dist --output-name app

:: 4) 目标机 Python 路径与构建机不同：把 home 写进 EXE
apelock package app.py --format launcher --rt py ^
    --python-home "C:\Python39" --output-dir dist --output-name app
```

**大环境裁剪（v1.11.58）**：`--bundle-python` 默认仍是「整目录复制」以求
兼容，但提供两种裁剪方式，避免 Anaconda 这类自带 17 GB site-packages 的
发行版把构建拖到超时：

- `--bundle-stdlib-only`：排除 `site-packages`/`dist-packages`，只带标准库
  + `DLLs`（实测 Anaconda 从约 17.3 GB 降到 **39.9 MB / 503 文件**，
  构建约 5.5 秒）。第三方依赖需另行随包（放到 `dist/` 或改用精确排除）。
- `--bundle-exclude PATTERN`：按「相对 Python home 的路径」或「目录/文件名」
  glob 排除，可重复；目录命中即排除整棵子树。
- 复制后做最小可用性校验：缺 `pythonXY.dll`/`libpython*.so`、`os.py` 或
  `encodings/` 时显式报错，避免生成「构建成功但启动即崩」的运行时。

`--python-home DIR` 与 `APELOCK_PYTHON_HOME` 的区别：前者把默认 home
**烧进** EXE（构建期决定），后者是**运行期**覆盖（`ap_pick_home` 里优先
于 EXE 内置值，但要求目录内存在 ABI 探针 `pythonXY.dll`/`libpythonX.Y.so`，
避免把任意目录塞给解释器）。`--bundle-python` 时忽略 `--python-home` 的
内嵌值（运行时随包）。

产物（`--rt c`）：

| 文件 | 作用 |
|---|---|
| `dist/app.exe` | 原生启动器（链接当前 CPython，门禁/解密在 C 运行时） |
| `dist/app.exe.sha256` | EXE 的 SHA-256 sidecar（分发/签名前校验） |
| `dist/app_locked.py` | 已锁定加载器（`__file__`、自完整性基线、`.lic` 发现） |
| `dist/apelock_runtime/` | 签名 C 运行时（白名单 staging，不含 `salt.bin`） |
| `dist/python/`（可选） | `--bundle-python` 复制的 CPython 运行时 |

实测结果（Windows + VS 2022 Build Tools + CPython 3.9.13）：

| 用例 | 结果 |
|---|---|
| EXE 体积 | **约 152–170 KB**（随加载器/编译器版本略有浮动） |
| `--rt py` 普通脚本 | `LAUNCHER-V2-OK ... exit 0` |
| `--rt c` + 签名运行时 | `LAUNCHER-V2-OK ... exit 0` |
| 篡改 `app_locked.py` | `loader file missing or modified`，**exit 9** |
| 恶意 `PYTHONPATH` + `sitecustomize.py` | 未执行（`PWNED_EXISTS=False`），exit 0 |
| `--python-home F:\Anaconda3` | `LAUNCHER-V2-OK ... exit 0` |
| `--python-home` 指向不存在目录 | 构建期报错、exit 1 |
| `--bundle-python` + 清空 PATH | `LAUNCHER-BUNDLE-OK ... sys.prefix=dist\python`，exit 0 |
| `--bundle-python --bundle-stdlib-only` | **39.9 MB / 503 文件**，5.5 秒；清空 PATH 后 exit 0 |
| `--bundle-exclude site-packages` | 同上（显式排除路径），exit 0 |
| `--bundle-stdlib-only` 但缺 `--bundle-python` | 构建期报错、exit 1 |
| `.sha256` sidecar | 与 `Get-FileHash` 一致 |

> launcher 的 C 端使用 `PyConfig` API，**要求 CPython 3.8+**；低于 3.8 会在
> 构建期显式报错，请改用 pyinstaller/nuitka。

### 启动器加固（v1.11.58）

| 加固点 | 位置 | 作用 |
|---|---|---|
| C 级加载器完整性门禁 | `apelock/launcher.py` `ap_check_loader()` | 解释器启动**之前**逐字节比对内嵌加载器与磁盘 `*_locked.py`（归一化 CRLF）；不一致 exit 9，绕过 Python 层 hook |
| 环境清理 | `ap_harden_env()` | 清 `PYTHONPATH`、设 `PYTHONNOUSERSITE=1`/`PYTHONDONTWRITEBYTECODE=1`，阻断 `sitecustomize`/用户 site 注入 |
| home 校验 | `ap_pick_home()` | `APELOCK_PYTHON_HOME` 仅在目录含 ABI 探针时被接受 |
| 链接加固（MSVC） | `_compile_launcher()` | `/guard:cf /GUARD:CF /HIGHENTROPYVA /NXCOMPAT /DYNAMICBASE` + 嵌入 manifest (`asInvoker`) |
| 产物哈希 | `build_launcher_exe()` | 写 `<exe>.sha256` sidecar，供分发/签名前校验 |
| 随包运行时裁剪 | `copy_python_runtime()` | `--bundle-stdlib-only`/`--bundle-exclude` 排除大目录；复制后校验标准库完整性，统计文件数/体积 |


解释：

- EXE 是**真正的原生程序**，但用户代码仍是加密字节码，由 C 运行时解密
  执行；这不是「机器码编译」，而是「原生启动器 + C 门禁」。
- 默认不复制 CPython：目标机需要同 minor 版本 Python（且 `pythonXY.dll`
  可被发现），也可用 `APELOCK_PYTHON_HOME` 指向目标机的 Python 根目录。
  `--bundle-python` 把运行时复制到 `dist/python`，并把
  `pythonXY.dll` 等加载期 DLL 额外放在 EXE 同目录（Windows 在 `main()`
  之前解析导入表，`dist/python` 不会被自动搜索）。大环境用
  `--bundle-stdlib-only`/`--bundle-exclude` 裁剪（见上）。
- 因此：**「摆脱 Nuitka」与「保留机器码编译」是两件事**。前者已可行，
  后者没有等价替代。

---

## 四、建议路线

### P0（今天可用，零新代码）

高安全交付不必等 Nuitka：

```bat
pack --rt c ...                 :: C 门禁 + 加密载荷
package --format pyinstaller    :: exe/onedir（自动带 apelock_runtime）
apebox pack ... --exe app.exe   :: Rust 自解压壳（可选）
```

适用：只需要「exe + 授权 + 防静态还原」，不要求用户逻辑是机器码。

### P1（已落地）：原生启动器产品化

`package --format launcher`（`apelock/launcher.py` + `apelock/package.py`
`pack_launcher()`）：

1. 复用 `--rt c` 的存根与运行时（已成熟）；
2. C 启动器负责：定位/内嵌 CPython、执行存根、设置 `__file__`、
   把 EXE 目录加入 `sys.path`；
3. `--bundle-python` 复制当前 CPython 运行时；默认要求目标机同 minor；
   `--python-home DIR` 把目标机 Python 根目录烧进 EXE；
4. 解释器启动前做 C 级加载器完整性校验、清理注入类环境变量
   （见上文「启动器加固」）；
5. 对最终 EXE 写 `.sha256` sidecar，并可用 `apelock sign-exe` 做
   Authenticode 签名；
6. `apelock doctor` 新增「原生启动器」段：报告 CPython 版本是否 ≥3.8、
   找到的 C 编译器，并在缺失时给出修复命令（`doctor --fix`）。

收益：原生 EXE、无 Nuitka、C 门禁、可签名；代价：需要维护各 CPython
版本的运行时包（与 `apelock_runtime` 的 ABI 矩阵同源）。

**注意**：`--use-runtime DIR` 时若未显式给 `--salt`，现在会优先读取
`DIR/salt.bin`，避免“构建成功、端机解密失败”的盐不一致问题
（`apelock/cli_pkg/_common.py:446-460`）。

### P2（仅当「机器码」是硬指标）

保留 Nuitka 作为可选后端；Cython 已作为**模块级**第二后端集成
（`native --module --module-engine cython`，带版本闸门、导入冒烟与
构建清单），但不建议用它替代任意 Python 的整程序编译。

---

## 五、本轮顺带发现并修复的问题

### 1. native 反调试 x64 检测恒为假（已修复）

`apelock/native.py:66` 旧实现：

- 未设置 `CONTEXT.ContextFlags`，`GetThreadContext` 在 x64 上失败/读错；
- 用 x86 偏移 `0x04` 读 DR0，x64 的 Dr0 实际在 `0x48`。

对照加载器实现 `apelock/packer.py:1102-1147` 已正确处理。现已对齐：
x64 `ContextFlags=0x100010 @0x30`、Dr0 `0x48`；x86 `0x10010 @0x0`、
Dr0 `0x04`。测试：`tests/test_v1111.py::test_x64_context_layout`。

### 2. native 同目录兄弟模块丢失（已修复）

合并源码写在临时目录，Nuitka 以临时目录为主脚本目录；`import helper`
在 standalone 产物里**构建成功但运行期 `ModuleNotFoundError`**（实测）。
修复：构建期把原脚本目录加入子进程 `PYTHONPATH`
（`apelock/native.py:520-530`），与直接运行脚本的 `sys.path[0]` 语义一致。
实测同一用例由失败变为输出 `SIBLING-OK`。

### 3. Nuitka 构建期联网下载（已加开关）

`--assume-yes-for-downloads` 会让 Nuitka 在构建时拉取 ccache/gcc/依赖，
不利于可复现与供应链安全。新增 `APELOCK_NUITKA_ALLOW_DOWNLOADS=0`
强制离线（`apelock/native.py:439`），缺工具时显式失败。默认行为不变。

### 4. native 产物没有内建完整性签名（边界，已补 sidecar）

Nuitka standalone/onefile 产物本身不带 `--rt c` 那样的 SHA-256 基线；
防替换应依赖 Authenticode 签名 + 外层校验。v1.11.58 起 `native` 构建
成功后若找到产物，会写 `<exe>.sha256` sidecar（`native.py`
`_sha256_sidecar()`），但仍不替代签名。高安全场景建议直接用
`--rt c` + `package --format launcher`/apebox，而不是只依赖 native 编译。

### 5. onefile 的临时解包不是安全边界（已加告警）

Nuitka/PyInstaller `--onefile` 启动时会把内容解到临时目录；它能提高
拷贝门槛，但不能阻止有权限的攻击者抓取。高安全档优先 `--standalone` +
签名，或 P1 的「原生启动器 + 加密载荷」。`package --format pyinstaller
--onefile` 检测到许可证/私有/反 dump 等高安全选项时现在会显式告警
（`apelock/cli_pkg/_native_pkg.py`）。

### 6. 多 ABI 运行时签名不一致（v1.11.59 已修复）

`apelock_runtime/` 同目录可并存 cp39…cp314 多个二进制，
`verify_runtime_dir` 是 fail-closed：**任一**二进制签名无效即拒绝整目录。
旧 `build-runtime --key` 只重签“本次新建的 ABI”，却在写 `apelockrt.pub`
时把公钥换成新密钥——于是其它 ABI 仍是旧密钥签名，整目录必然失败，
表现为 `lock/package --rt c` 报「运行时签名校验失败 [apelockrt.cpXXX…]」。

修复：

- `build-runtime --key` 现在调用 `rtsig.sign_runtime_dir()` **重签整目录**
  并同步 `apelockrt.pub`，随后 `verify_runtime_dir()` 自校验
  （`apelock/rt.py`）。
- 新增 `rtsig.runtime_report()`：非抛异常地逐文件报告
  ABI 匹配 / 签名状态，便于区分「ABI 不匹配」「缺公钥」「签名无效」。
- `doctor` 的 C 运行时段新增「签名」行与导入错误提示；`doctor --fix`
  在签名无效时给出
  `apelock build-runtime --dir apelock_runtime --key keys/private.pem`。
- 回归：`tests/test_v1158_runtime_health.py`。

### 7. 原生 EXE 没有版本/厂商信息（v1.11.60 已补）

`--format launcher` 编出的 EXE 起初没有 `VERSIONINFO` 资源：Windows
「属性 → 详细信息」是空白的，Authenticode 签名也缺少 FileDescription /
ProductName，不利于企业分发与白名单识别。

修复：

- `launcher.generate_version_rc()` 生成 Windows `VERSIONINFO` 资源脚本；
  常量用数值书写、**不依赖 `#include`**，因此可用绝对路径直接调用
  `rc.exe`，无需额外初始化 vcvars。脚本以 UTF-16LE + BOM 写入，中文
  产品名/公司名可原样保留。
- `build_launcher_exe()` 在 `sys.platform == "win32"` 时生成 `version.rc`；
  `_compile_launcher()` 先编译成 `.res` 再交给链接器。找不到 `rc.exe`
  或编译失败时**降级为无版本资源**，记录 `version_resource_error`，不
  阻断构建。
- 默认值：`ProductName/FileDescription/InternalName` 取输出文件名，
  `CompanyName=ApeLock`，版本取 `apelock.packer.VERSION`。
- CLI 覆盖：`--launcher-product/--launcher-company/--launcher-description/
  --launcher-file-version/--launcher-copyright`（仅 `--format launcher`）。
- `--keep-launcher-source` 现在也会保留 `<name>_version.rc` 便于排障。
- 回归：`tests/test_v1160_launcher_metadata.py`（含 rc.exe 真实编译）。

实测（`--rt py`，1.11.60）：打包输出「版本资源: 已嵌入（VERSIONINFO）」；
`(Get-Item MetaApp.exe).VersionInfo` 显示 `FileVersion=1.11.60`、
`ProductName=Meta 应用`、`CompanyName=ApeLock 公司`，EXE 运行输出
`META-OK`、exit 0。

---

## 六、诚实边界

- Nuitka 把门禁编译进机器码，但门禁逻辑仍是可 patch 的 Python 语义；
  真正不可逆的是**外部密钥/短期票据 + 服务端判定**（见
  `docs/ANTIHACK_HARDENING_v1154.md` 的 P0/P3）。
- 本文的 PoC 只证明「原生启动器可行」，不声称「字节码等于机器码」。
- C 级完整性门禁只能校验 **加载器文件**（`*_locked.py`）与内嵌副本一致，
  不能防止攻击者同时修改 EXE 内嵌字节并重新编译；这类攻击需要
  Authenticode 签名 + 信任链，或在 C 运行时内做签名校验。
- 当前真实构建验收仅在 **Windows + MSVC** 完成；POSIX 走 `_compile_posix`
  （cc/gcc/clang + `libpython`），代码路径已实现但**未在 Linux/macOS 实测**，
  首次部署请先跑 `doctor` 与一个最小 `--rt py` 用例。
- `--bundle-python` 默认仍是「整目录复制、未裁剪」，遇到 Anaconda 等自带
  site-packages 的发行版会复制数 GB；生产分发用 `--bundle-stdlib-only`
  （只带标准库）或 `--bundle-exclude` 精确裁剪，并在目标机实测第三方依赖
  是否齐全。裁剪不是依赖分析：被排除的包运行期会 `ImportError`。
- 任何路线都不能阻止有主机 root/调试权限的攻击者做动态分析；目标是把
  离线还原成本抬到不可接受，而不是追求绝对不可破。

---

## 七、复跑

```bash
# 本轮修复的回归（不含 MSVC/Nuitka）
python -m pytest tests/test_v1158_launcher.py \
    tests/test_v1160_launcher_metadata.py \
    tests/test_v1158_runtime_health.py tests/test_v11127.py \
    tests/test_v1111.py tests/test_native_modules.py tests/test_v060.py -q

# 运行时签名自检
python -c "from apelock import rtsig; print(rtsig.runtime_report('apelock_runtime'))"
apelock build-runtime -d apelock_runtime --key keys/private.pem  # 重签整目录

# Windows 版本资源（EXE 属性 → 详细信息）
apelock package app.py --format launcher --rt py --output-dir dist \
    --output-name app --launcher-product "My App" \
    --launcher-company "Acme" --launcher-file-version 1.11.60
powershell -c "(Get-Item dist\app.exe).VersionInfo | Format-List *"

# 原生启动器真实构建（需 MSVC + CPython 开发头/库）
apelock doctor                      # 先确认「原生启动器」段 ready
apelock build-runtime -d rt --key keys/private.pem
apelock package app.py --format launcher --rt c --use-runtime rt \
    --output-dir dist --output-name app
dist\app.exe                        # exit 0
# 篡改 dist\app_locked.py 后应 exit 9

# 目标机 Python 路径与构建机不同
apelock package app.py --format launcher --rt py \
    --python-home "C:\Python39" --output-dir dist --output-name app

# 免装 Python
apelock package app.py --format launcher --rt c --use-runtime rt \
    --bundle-python --output-dir dist --output-name app

# 最小运行时（大环境裁剪）
apelock package app.py --format launcher --rt py \
    --bundle-python --bundle-stdlib-only --output-dir dist --output-name app
apelock package app.py --format launcher --rt py \
    --bundle-python --bundle-exclude site-packages \
    --output-dir dist --output-name app

# native 兄弟模块端到端（需 Nuitka + 编译器）
#   期望产物运行输出 SIBLING-OK
```

## 八、v1.11.61：Nuitka 外部工具化 + Rust 核心 + Cython 模块引擎

本轮新增「外部 Nuitka 工具」路线（不额外复制源码）：与之并存的是
v1.11.59 起 ``pack --rt c --format bin`` 使用的随包内置 Nuitka 4.4.1
（AGPL-3.0，声明见 ``THIRD_PARTY_NOTICES.md``）。外部工具路线改为：

1. **版本闸门**：`apelock/nuitka_tool.py` 只放行 `>=2.4,<5.0`（实测 4.2.2）；
   范围外 fail-closed，可用 `--allow-untested-nuitka` 或
   `APELOCK_NUITKA_ALLOW_UNTESTED=1` 放行。
2. **构建清单**：产物旁 `<product>.apelock-build.json`，记录版本/命令/哈希。
3. **许可证提示**：`doctor` 显示 `AGPL-3.0-or-later` + Runtime Exception。
4. **Rust 核心**：`rust/` 实现 PRF-XOR/密钥派生/HMAC/Ed25519 验签、
   fail-closed 目录校验与短期票据校验；`apelock rust-rt --selftest|--verify`
   可直接使用。灰度开关：`APELOCK_RT_ENGINE=rust`（运行时校验）、
   `APELOCK_TICKET_ENGINE=rust`（票据校验）；默认仍是 C/Python 实现。
5. **Cython 模块引擎**：`apelock native --module x.py --module-engine cython`
   把 `.py` 编译为 `.pyd/.so` 并写 `.sha256`；默认引擎仍是 Nuitka。

验收（本机）：

- `doctor` → `nuitka: 4.2.2` / `AGPL-3.0-or-later` / `闸门: 已测试`；
  `Rust 运行时: apelock-rt 0.1.0`。
- `apelock rust-rt --selftest` → `selftest: ok`。
- Rust 与 Python `_prf_xor_py` 在 0/1/31/32/33/64/100/1000 字节逐字节一致。
- `native --module helper.py --module-engine cython` → `helper.cp39-win_amd64.pyd`
  + `.sha256`（Cython 0.29.28 + MSVC）。

详见 `docs/RUST_RUNTIME.md`。
