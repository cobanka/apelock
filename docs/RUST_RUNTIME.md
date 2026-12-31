# Rust 在 ApeLock 中的边界与落地（v1.11.61）

> 目标：把 Rust 用在**高价值、低风险**的位置，而不是重写 Nuitka。
> 许可证底线：ApeLock 保持 MIT；Nuitka 只作为 AGPLv3+ 外部工具调用，
> **不复制其源码**。

## 一、为什么不做「Rust 重写 Nuitka」

| 维度 | 事实 |
|---|---|
| Nuitka 核心 | 494 个 Python 文件 / 180,572 行（不含 inline_copy） |
| 节点类 | 1,345 个 class（`nodes/*.py`） |
| C 运行时胶水 | 105 文件 / 175,091 行（`build/static_src`） |
| C 头文件 | 108 文件 / 15,687 行（`build/include`） |
| 标准插件 | 34 个（PySide/PyQt、numpy、torch、tkinter…） |
| 支持 CPython | 3.9 – 3.14，持续跟进 |
| 解析方式 | 复用 CPython `ast.parse()` / `compile()`，再生成 C |

结论：Rust 重写不会消除 CPython 语义、插件生态、版本追踪这些真正的难点；
完整等价实现量级为 **8–15 人年**，且仍需 clean-room 才能规避 AGPL 传染。
**不做。**

## 二、四层落地路线

### 第 1 层：Nuitka 外部工具化（已完成）

代码：`apelock/nuitka_tool.py`

- **版本闸门**：`>=2.4,<5.0`；`4.2.2` 为已实测版本。
  - 范围外默认 fail-closed，抛 `NuitkaGateError`。
  - 放行：`--allow-untested-nuitka` 或 `APELOCK_NUITKA_ALLOW_UNTESTED=1`。
  - 版本来源：`importlib.metadata.version("Nuitka")`（`nuitka.__version__` 不存在）。
- **构建清单**：产物旁写 `<product>.apelock-build.json`。
  - 记录 Nuitka 版本/许可证、完整命令、源码与产物 SHA-256、Python/平台。
- **许可证提示**：`doctor` 与构建输出统一显示
  `AGPL-3.0-or-later` + Runtime Library Exception 说明。

验收：

```powershell
python -m apelock doctor
#   nuitka:      4.2.2
#     许可证   : AGPL-3.0-or-later
#     闸门     : Nuitka 4.2.2（已测试）

python -m apelock native app.py --allow-untested-nuitka
# 产物旁生成 app.exe.apelock-build.json
```

### 第 2 层：Rust 运行时加密/校验核心（里程碑 1 已完成）

代码：`rust/apelock-core` + `rust/apelock-rt-cli` + `apelock/rust_rt.py`

已覆盖 `--rt c` 的安全关键原语：

- `prf_xor`：SHA-256 计数器流 XOR（与 `rt._prf_xor_py` / C 端 `prf_xor` 对偶）
- `derive_key`：SHA-256(part0 || part1 || …)
- `hmac_sha256`：载荷 tag
- Ed25519 `.sig` sidecar 解析与验签
- 运行时目录 **fail-closed** 校验（任一 `apelockrt.*` 无效即整体失败）

构建与验收：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_rust_rt.ps1

python -m apelock rust-rt                 # 版本/路径
python -m apelock rust-rt --selftest      # SHA-256/HMAC/PRF-XOR 内置向量
python -m apelock rust-rt --verify apelock_runtime
```

与 Python 实现的一致性由 `tests/test_v1161_rust_rt.py` 交叉验证
（0/1/31/32/33/64/100/1000 字节，签名/篡改/部分签名/缺公钥）。

**迁移期策略**：默认 `--rt c` 仍走 C 运行时；Rust 作为校验/构建工具并行
存在，不改变现有产物行为。等 Rust 覆盖完整运行时接口后再切换。

### 第 3 层：Rust 票据/许可证校验（里程碑 1 已完成）

- `apelock-core::verify_ticket` 实现 `v1.<body>.<sig>` 解析、Ed25519 验签、
  `iat/exp/fp/prd/k` 校验（含时钟回拨容差）。
- CLI：`apelock-rt ticket-verify <ticket> --pub <hex> [--fp ...] [--product ...]`。
- Python 桥：`rust_rt.verify_ticket`；`keyticket.verify_ticket(..., engine="rust")`
  或环境变量 `APELOCK_TICKET_ENGINE=rust` 切换。
- 默认仍是纯 Python 验签，保持运行端自包含；Rust 为灰度引擎。
- 注意：私钥仍只在构建/服务端；客户端只带公钥。

### 第 4 层：模块级性能（Cython 已接入）

- **Cython（Apache-2.0）**：`apelock/cython_tool.py` 已实现；
  `apelock native --module x.py --module-engine cython` 可把 `.py` 编译为
  `.pyd/.so` 并写 `.sha256`。只覆盖可静态编译的 Python 子集，门禁仍放入口。
- **mypyc（MIT）**：与类型注解结合，适合纯 Python 项目；生态较窄（未接入）。
- **PyO3（MIT/Apache-2.0）**：Rust 扩展模块，适合 CPU 密集/加密路径（未接入）。
- 不引入 AGPL 组件。

## 三、下一里程碑（Rust 运行时替换）

1. 用 PyO3 暴露 `apelockrt` 兼容模块（`run`/`refuse`/`decrypt` 等），
   先做**只读校验/解密**子集，C 运行时保留回退。
2. 在 `build_runtime` 增加 `--engine rust`，产物命名
   `apelockrt.<abi>.pyd`，签名流程复用 `rtsig`。
3. `APELOCK_RT_ENGINE=rust` 灰度；默认仍是 C。
4. 完整覆盖门禁（有效期/绑定/许可/反调试）后再考虑默认切换。

验收标准：

- Rust 与 C 运行时对同一载荷输出逐字节一致；
- `doctor` 能区分 `engine=c` / `engine=rust`；
- 篡改/替换/缺签名均 fail-closed；
- 目标机无 Rust 工具链也能运行（产物是编译好的 `.pyd`）。

### 密钥传递与二进制信任（v1.11.61）

- `apelock-rt` 的 `prf-xor` / `derive-key` / `verify` / `ticket-verify`
  均支持 `--stdin`：密钥、nonce、票据只经 stdin 传递，不再出现在进程
  命令行（Python 桥已默认使用该模式）。
- `apelock-rt` 二进制默认按 Ed25519 sidecar（`<binary>.sig`）校验，
  信任根是 `apelock_runtime/apelockrt.pub` 对应的 vendor 公钥；可用
  `APELOCK_RUST_RT_PUB=<64 hex>` 覆盖（本地开发/自建分发）。
  v2.0 GA 环境验证债收口后，内置 pinned（`apelock/rust_rt.py`）已与
  `apelockrt.pub` 统一为 `keys/private.pem` 公钥（`9fc424…`），
  C 与 Rust 运行时共用同一信任根；`runtime check` 在无环境变量时
  默认校验通过。
- 未签名二进制默认 fail-closed；仅调试可设
  `APELOCK_RUST_RT_ALLOW_UNSIGNED=1`。`scripts/build_rust_rt.ps1` 在
  `keys/private.pem` 存在时会自动签名并打印公钥。

## 四、复跑命令

```powershell
# Python 侧
python -m ruff check apelock tests
$env:PYTHONUTF8=1; $env:PYTHONIOENCODING="utf-8"
python -m pytest tests/test_v1161_nuitka_tool.py tests/test_v1161_rust_rt.py `
    tests/test_v1161_cython_tool.py -q

# Cython 真实构建（需 MSVC，默认跳过）
$env:APELOCK_TEST_CYTHON=1
python -m pytest tests/test_v1161_cython_tool.py -q

# Rust 侧
cargo test --manifest-path rust/Cargo.toml
cargo build --release --manifest-path rust/Cargo.toml
rust\target\release\apelock-rt.exe selftest
```

### CI 覆盖（v1.11.64）

`.github/workflows/rust-runtime.yml` 对 `rust/**` 及桥接文件
（`apelock/rust_rt.py`、`apelock/keyticket.py`、`tests/test_v1161_rust_rt.py`、
`scripts/build_rust_rt.ps1`）触发：

- **test**（Linux/Windows/macOS）：`cargo test --release --workspace` +
  `cargo clippy --all-targets -- -D warnings` + `cargo fmt --all -- --check`。
- **bridge**（Linux）：编译 debug 二进制后跑 `tests/test_v1161_rust_rt.py`。
  CI 无签名私钥（`keys/` 已 gitignore），调试版未签名，故用
  `APELOCK_RUST_RT_ALLOW_UNSIGNED=1` 放行；真正的签名信任路径由单测覆盖。

## 五、Cython 模块级引擎

```powershell
# 单文件编译为扩展模块（默认引擎 nuitka；cython 为第二引擎）
apelock native --module secret.py --module-engine cython --output-dir dist

# 产物：dist/secret.cp39-win_amd64.pyd + .sha256
```

- 引擎选择只影响 `--module` 分支；单文件/目录打包仍走 Nuitka。
- Cython 产物无运行时门禁；许可证/绑定/外部密钥仍由入口加载器（pack/dir）执行。
- 编译前有版本闸门（`>=0.29,<4.0`，可用 `APELOCK_CYTHON_ALLOW_UNTESTED=1`
  放行）；编译后有导入冒烟与 `<module>.apelock-build.json` 构建清单。
- 与 Nuitka 相同，只能编译**当前平台/当前 CPython ABI**。

## 六、许可证边界

- `rust/` 全部为 ApeLock 自有 MIT 代码，不包含 Nuitka 源码。
- Nuitka 仅通过 `python -m nuitka` 外部调用；生成产物受其 Runtime Library
  Exception 覆盖。
- 若未来引入第三方 crate，需在 `rust/Cargo.toml` 审核许可证，禁止 AGPL。
