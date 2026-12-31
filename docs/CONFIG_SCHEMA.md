# 配置 Schema 规范（现状映射 + v2 目标）

> 状态：**第 1–2 节为旧加载器事实**（仍保留用于旧命令兼容）；
> **第 3 节起为 S2.1 落地后的解析器**；**第 4–7 节 schema v2 已在 S2.2/S2.3
> 实现**（`apelock/toml_subset.py`、`apelock/config_v2.py`、
> `apelock/config_legacy.py`、`apelock/project_service.py`）。

## 1. 当前配置入口（三套，语义不同）

| 文件 | 读取模块 | 作用 | 查找规则 |
|---|---|---|---|
| `apelock.toml` `[protect.*]` | `apelock/protect_config.py` | 按模块/函数指定 dyn/vm/flatten/arith/attrcrypt/strings 的 include/exclude/require | 从起点向上最多 8 层；`--protect-config` 显式指定；`find_config` |
| `~/.apelock/config.toml` | 同上（全局层） | 团队/整机公共规则，项目配置逐键覆盖 | `APELOCK_GLOBAL_CONFIG` 指定其它路径；`APELOCK_NO_GLOBAL_CONFIG=1` 关闭 |
| `apelock.toml` `[pack]` | `apelock/packconfig.py` | 打包平台 M5：`entry`/`name`/`icon`/`outdir`/`onefile`/`console` | 复用 `protect_config.find_config` |
| `apelock.yaml` / `apelock.yml` / `apelock.json` | `apelock/project_config.py` | `deliver` / `lock` / `assets pack` 的交付编排配置 | 向上最多 8 层，按 yaml→yml→json 顺序取第一个存在者 |
| `apelock.json` | `apelock/hooks.py`、`apelock/plugins.py` | 构建钩子 `pre_build`/`post_build`、Python 插件 `plugins`、`ast_post` | 向上最多 8 层；`--config` 显式指定（与项目配置共用 `apelock.json` 文件名） |

**现状问题**：

- 同一个 `apelock.toml` 里 `[protect.*]` 与 `[pack]` 由两个模块分别解析；
  `apelock.yaml`/`apelock.json` 与 `apelock.toml` 并存时没有统一优先级。
- `_mini_toml` 仅支持表、双引号字符串、字符串数组、`true/false`；**整数/浮点
  会被读成字符串**（`config_version = 2` → `"2"`、`chunk = 16` → `"16"`），
  行尾注释不剥离（`target = "windows-x64" # c` → 带注释的值）。
- `protect_config.load_config` 对损坏的 TOML `except Exception: continue`
  静默跳过；`packconfig.load_pack_config` 对 `ValueError` 返回 `{}`。
- `apelock.json` 同时承载「项目交付配置」与「构建侧可执行代码」（hooks/plugins），
  信任边界不同但共用文件名。

## 2. 当前字段与语义

### 2.1 `apelock.toml` `[protect.*]`

```toml
[protect.dyn]
include = ["core.py:secret"]
exclude = ["*_internal", "mymod.py:helper"]
require = true            # include 中保护失败 → 构建失败

[protect.vm]      # 同结构
[protect.flatten] # 同结构
[protect.arith]   # Java/C# 整数常量算术混淆
[protect.attrcrypt]
[protect.strings]
```

- 选择器语法：`名字`（任意模块）、`模块.py`（整模块）、`模块.py:名字`；
  支持 `fnmatch` glob；`exclude` 优先于 `include`。
- 全局层与项目层在 **TOML 原始表层面**逐键合并（不是归一化后），以区分
  「显式写空列表」与「未写」；`load_config` 返回
  `{feature: {include, exclude, require}, "_path", "_sources"}`。
- 解析：3.11+ 用 stdlib `tomllib`；低版本走 `_mini_toml`。

### 2.2 `apelock.toml` `[pack]`

```toml
[pack]
entry = "src/app.py"
name = "myapp"
icon = "assets/logo.ico"
outdir = "dist"
onefile = true
console = false
```

- 字符串字段去空白后非空才生效；布尔字段接受 `true/false` 或字符串
  `"true"/"false"`；返回结果带 `_path`（来源文件）。

### 2.3 `apelock.yaml` / `.yml` / `.json`（交付编排）

```yaml
project: OEC
level: L4               # L1..L5
product: OEC
customer: 客户A
expiry: "2027-12-31"
license_id: OEC-C1
features: pro,lab
msg_lang: en            # zh | en
bind: ""                # 机器指纹
assets:
  dir: res/             # 打包目录
  out: assets.ape
  chunk_mb: 16
  chunk_compress: true
  bind: same            # same = 沿用交付绑定指纹
deliver:
  out: dist/
  smoke: 5
protect:                # 可选：透传 [protect.*] 规则
  dyn: {include: [], exclude: []}
plugins: []             # 可选
```

- 默认值（`DEFAULTS`）：`project=APP`、`level=L4`、`product=APP`、`customer=""`、
  `expiry=2030-12-31`、`license_id=""`、`features=""`、`msg_lang=zh`、
  `bind=""`、`assets={}`、`deliver={}`、`protect=None`、`plugins=[]`。
- 读取：`.json` 用 `json.load`；yaml 优先 `yaml.safe_load`（PyYAML 可选），
  未安装时按 JSON 解析；顶层必须是映射，`None` 值不覆盖默认值。
- 校验：`level` ∈ {L1, L2, L3, L4, L5, None}；`assets.dir` 若给出不得为空白；
  `deliver.smoke` 不得为负。

### 2.4 `apelock.json`（hooks / plugins）

```json
{
  "pre_build": ["python tools/gen_version.py"],
  "post_build": ["python tools/sign_artifacts.py"],
  "plugins": [{"path": "plugins/my_check.py", "options": {"level": 3}}],
  "ast_post": ["plugins/post.py"]
}
```

- 钩子经 `shell=True` 执行，失败即中止构建；超时默认 600s，可用
  `APELOCK_HOOK_TIMEOUT_SECONDS` 覆盖（0/负值 = 不限）。
- `plugins` 支持模块路径或文件路径 + `options`；`ast_post` 为变换后、
  `compile` 前的插件链。
- **信任边界**：`apelock.json` 的 hooks/plugins 属于构建侧可执行代码，等同于
  在构建机上运行任意命令；只加载可信仓库/CI 检出的配置，不做沙箱隔离。

## 3. 解析器（S2.1 已替换为 `apelock/toml_subset.py`）

`apelock/toml_subset.py` 支持：表/嵌套表/点号键、双引号字符串（含转义）
与单引号字面量、整数（含下划线/0x/0o/0b）、浮点（小数/指数/inf/nan）、
布尔、字符串/数值数组（可跨行、可尾随逗号）、内联表、引号外行尾注释。
解析失败抛 `TomlError`（`ValueError` 子类，带文件名/行号/列号）。

| 输入 | 旧 `_mini_toml` | 现在（S2.1） |
|---|---|---|
| `config_version = 2` | `"2"`（字符串） | `2`（int） |
| `chunk = 16` | `"16"`（字符串） | `16`（int） |
| `ratio = 1.5` | `"1.5"`（字符串） | `1.5`（float） |
| `target = "windows-x64" # c` | `'"windows-x64" # c'` | `"windows-x64"` |
| 语法错误 | 静默忽略/返回空 | 抛 `TomlError` 并带行号 |

`protect_config._mini_toml` 保留为入口并委托 `toml_subset.loads`；
`protect_config._read_toml` / `packconfig.load_pack_config` 在 3.11+ 仍优先
`tomllib`，低版本回退 `toml_subset`，解析错误统一为 `TomlError`。
**fail-closed**：项目 `apelock.toml` 损坏时 `protect_config.load_config`
与 `packconfig.load_pack_config` 抛异常，不再静默忽略；全局配置
（`~/.apelock/config.toml`）损坏仍跳过，避免影响所有项目。

## 4. `apelock.toml` schema v2（目标）

```toml
config_version = 2

[project]
name = "MyVisionApp"
version = "1.0.0"
entry = "main.py"
language = "python"            # python | java | csharp

[build]
target = "windows-x64"         # 统一平台名（映射到 --platform / 运行时矩阵）
mode = "standalone"            # source | standalone | native | wheel
engine = "auto"                # auto | launcher | nuitka | pyinstaller | ...
output = "dist"
verify = true                  # 构建后自动 smoke / 自验证

[protection]
level = "L3"                   # L1..L5
engine = "auto"                # auto | c | py | vm | bcc ...
target = "desktop"             # desktop | k230

[protection.modules]
include = ["src/**"]
exclude = ["tests/**"]

[protection.features]
string_encrypt = true          # -> --strings / --mix-str
control_flow = true            # -> --flatten
function_compile = false       # -> --bcc-functions（3.9+；不支持显式报错）
anti_debug = false             # -> --anti-debug
# 可选：anti_dump / private / assert_call / proc_mitigation / wrap_mode / vm / dyn ...

[license]
enabled = true
product = "MyVisionApp"
binding = "machine"            # none | machine | machine-envelope
expiry = "2028-12-31"
features = "pro"
# key_id = "..."               # 指定签发密钥 kid（目标，见 KEY_MANAGEMENT.md）
# revoke_file = "revoked.txt"

[assets]
enabled = true
encrypt = true
include = ["models/**", "data/**"]
chunk_size = 16                # MB；>0 触发分块
compress = true
target = "desktop"             # desktop | python | k230 | c

[delivery]
format = "abx"                 # abx（目标 v3）
runtime = "apebox"
sign = true
strict = true
output = "dist"

[runtime]
platforms = ["windows-x64"]

[hooks]                        # 迁移自 apelock.json；构建侧可执行代码
enabled = false
# pre_build = "..."
# post_build = "..."

[plugins]                      # 迁移自 apelock.json；构建侧可执行代码
enabled = false
# modules = []
# ast_post = []

[secrets]                      # 只允许引用，禁止内联私钥/明文机密
outer_key = "env:APELOCK_OUTER_KEY"
# signing_key = "file:keys/private.pem"
```

**扩展约定（S2 落地）**：

- `[profiles.<name>]`：配置档，子表结构与正式配置相同（如
  `[profiles.production.protection] level = "L5"`），只在项目
  `apelock.toml` 中定义；`--profile production` 时作为独立层参与合并。
- `[protect.*]` 与 `[pack]`：legacy 细粒度保护选择器与旧打包配置，在 v2
  文件中仍被识别并校验（`protect` 仅允许 `dyn/vm/flatten/arith/attrcrypt/
  strings`，每项 `include/exclude/require`）；迁移时原样保留，保证旧命令
  （`lock`/`easy-pack` 等）继续可读。
- `[plugins]` 增加 `ast_post`（字符串数组），与 `modules` 一样属于构建侧
  可执行代码，默认 `enabled = false`。
- `[secrets]` 允许 `outer_key` / `signing_key` / `code_seed`，值只能是
  `env:NAME` / `file:PATH` / `kms:...` 引用；内联明文/私钥直接校验失败。

## 5. 字段映射：旧 → v2

| v2 字段 | 旧字段/参数 | 映射说明 | 状态 |
|---|---|---|---|
| `config_version` | 无 | 必须为整数 `2`；不匹配报错 | 新增 |
| `project.name` | `apelock.yaml project` / `[pack] name` / `--product` | 统一名称 | 新字段名 |
| `project.entry` | `[pack] entry` / `apelock.yaml` 入口 / `--entry` | 统一入口 | 已有能力 |
| `project.language` | 按扩展名识别（`--lang`） | `python`/`java`/`csharp` | 新字段 |
| `build.target` | `--platform`、`list-platforms` 标准名 | 需统一命名与校验 | 需定义枚举 |
| `build.mode` | `package` 的 PyInstaller/Nuitka/launcher/wheel | `source/standalone/native/wheel` | 需定义枚举 |
| `build.engine` | `--rt c|py`、`--vm`、`--dyn`、`--bcc-functions`、`--format` | `auto` 解析规则待定 | 需定义 |
| `build.output` | `[pack] outdir` / `--output-dir` / `deliver.out` | 统一输出目录 | 已有 |
| `build.verify` | `--smoke` / `deliver.smoke` | 构建后自动验证 | 已有 |
| `protection.level` | `apelock.yaml level` / `lock --level` | L1..L5（旧 yaml 同样接受 L1..L5，默认 L4） | 已有 |
| `protection.target` | `mcu lock` 等 | `desktop` / `k230` | 新维度 |
| `protection.modules.include/exclude` | `[protect.*] include/exclude` | 统一到保护选择器（fnmatch） | 新 schema |
| `protection.features.string_encrypt` | `--strings` / `--mix-str` / `[protect.strings]` | 布尔或强度枚举待定 | 已有 |
| `protection.features.control_flow` | `--flatten` / `[protect.flatten]` | 布尔 | 已有 |
| `protection.features.function_compile` | `--bcc-functions`（Nuitka；3.9+） | 不支持时显式报错 | 已有 |
| `protection.features.anti_debug` | `--anti-debug` | 布尔 | 已有 |
| `license.enabled/product/expiry/features` | `apelock.yaml product/expiry/features`、`sign`、`lock --expiry` | 统一 | 已有 |
| `license.binding` | `--bind` / `--lic-wrap` / `--keybind` | `none`/`machine`/`machine-envelope` | 需定义语义 |
| `license.key_id` | 无 | 目标 `kid`（见 KEY_MANAGEMENT） | 新增 |
| `license.revoke_file` | `--revoke-file` | 路径 | 已有 |
| `assets.*` | `apelock.yaml assets.*`、`assets pack` 参数 | `chunk_mb`→`chunk_size`、`chunk_compress`→`compress` | 已有 |
| `delivery.*` | `apelock.yaml deliver.*`、`deliver` 参数 | `format`/`runtime`/`sign`/`strict`/`output` | 部分新增 |
| `runtime.platforms` | `runtime-pack` / `merge` 平台维度 | 列表 | 已有能力 |
| `hooks.*` | `apelock.json pre_build/post_build` | 默认 `enabled=false`，显式开启 | 迁移保留 |
| `plugins.modules` | `apelock.json plugins/ast_post` | 迁移保留信任边界 | 迁移保留 |
| `secrets.*` | `--outer-key`/`--outer-key-env`/`--outer-key-url`、`APELOCK_KMS_BACKEND` | 只允许 `env:`/`file:`/`kms:` 引用 | 新增 |

## 6. 优先级与校验规则（S2 已实现）

- **优先级**：命令行显式参数 > 选中 `--profile` > 项目 `apelock.toml` >
  用户全局配置（`~/.apelock/config.toml`）> 默认值。
  API：`config_v2.load_config(..., cli={...}, profile_name="...")`；
  CLI：`apelock project config --set KEY=VALUE --profile NAME`。
- **可解释**：`apelock project config --explain` 逐键输出「生效值 + 来源
  文件/键 + 被覆盖值」；`--json` 输出 `config`/`meta`/`explain`；
  `explain_config()` 返回结构化条目。旧 `apelock config` 保留原实现。
- **校验**：`config_version` 必须为整数 `2`；未知配置项、非法枚举/类型、
  非法平台名、负 `chunk_size`、内联机密均报 `ConfigError` 并列出全部字段；
  安全相关配置键（如 `function_compile`）在当前解释器不支持时显式报错。
- **旧文件兼容**：legacy `apelock.toml`（无 `config_version`）、
  `apelock.yaml`/`.yml`、`apelock.json` 由 `config_legacy` 适配为 v2 部分
  配置，`_meta.legacy=true` 且 `notes` 列出未迁移字段；旧文件不被删除。
- **信任边界**：`[hooks]` / `[plugins]` 默认 `enabled = false`，
  `active_hooks()` / `active_plugins()` 仅在显式开启时返回命令/插件；
  legacy `apelock.json` 适配结果同样默认关闭。
- **迁移**：`project migrate` 生成 v2 `apelock.toml` 并保留 `.bak`；
  `apelock.json` 的 hooks/plugins 仅在显式确认（`--accept-hooks`）时写入
  `enabled = true`，否则只保留注释提示；`--dry-run` 只打印不写文件。

## 7. 实施状态

| 步骤 | 内容 | 状态 |
|---|---|---|
| S2.1 | `apelock/toml_subset.py`（整数/浮点/行尾注释/嵌套表/报错带行号）；`protect_config`/`packconfig` 切换，项目坏 TOML fail-closed | ✅ 已完成 |
| S2.2 | `apelock/config_v2.py` + `config_legacy.py`（schema v2、校验、优先级、`explain()`、legacy 适配、hooks/plugins 信任边界） | ✅ 已完成 |
| S2.3 | `apelock/project_service.py` + `cli_pkg/_project_cmd.py`：`project init/scan/config/migrate`；旧 `init`/`config`/`packplan`/`quickstart` 保持原实现 | ✅ 已完成 |

测试：`tests/test_config_v2.py`（27 项）覆盖 S2.1–S2.3 验收；CLI 手册由
`scripts/gen_cli_docs.py` 自动同步。
