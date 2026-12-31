# APE-ASSET Protocol v1（资源逻辑协议与适配器）

> 重构阶段 S7 定稿。本文定义**逻辑资源协议**与**适配器契约**；物理容器
> 仍由现有 `APEASSET1/2/3` 承载（不改变旧容器字节，旧 `.ape` 全量可读）。
> 与 `docs/ASSETS.md`（使用指南）、`docs/COMPATIBILITY.md` §7（边界）配套。

## 1. 两层设计

- **逻辑层（本文）**：所有运行端一致的资源清单语义与读取接口。目标：同一
  业务代码换运行端（Python / ApeBox Rust / K230 MCU / 轻量 C）只需换适配器，
  不需要改资源 ID、索引与校验逻辑。
- **物理层（profile）**：按目标能力选择编码，**不要求跨平台字节级相同**，
  但必须能由同一逻辑模型描述。当前物理格式：

| 物理格式 | 魔数 | 能力要点 | 承载 profile |
|---|---|---|---|
| v1 | `APEASSET1\n` | 整文件单块 PRF+HMAC；C/µPy 可调度 | `mcu-v1` / `c-v1` / `python` / `desktop-v3` |
| v2 | `APEASSET2\n` | 分块、逐块 HMAC（含块序号）、随机访问、zlib（整文件或逐块） | `python` / `desktop-v3` |
| v3 | `APEASSET3\n` | v2 能力 + 清单体加密（文件名/seed/nonce/指纹不可离线读） | `python` / `desktop-v3` |

## 2. 逻辑清单模型（协议版本 1）

逻辑清单是**派生视图**（由适配器从物理清单 + 调用参数生成），不是新的
落盘格式。JSON 语义如下：

```json
{
  "protocol_version": 1,
  "profile": "python",
  "asset_set_id": "8f2c…",
  "version": "2",
  "build_id": "8f2c…",
  "entries": [
    {
      "id": "weights/model.onnx",
      "name": "weights/model.onnx",
      "media_type": "application/onnx",
      "size": 1048576,
      "sha256": "…64位hex…",
      "chunks": 4,
      "compression": "chunk-zlib",
      "cipher": "prf-hmac-sha256"
    }
  ],
  "kdf": {
    "algorithm": "SHA256(seed||nonce||ctx)",
    "factors": ["bind_fp", "outer_key", "code_seed"],
    "context_tag": "|asset|"
  },
  "binding": {"mode": "machine_fp"},
  "capabilities": ["chunked", "compress", "encrypted_manifest", "memory_only",
                   "random_access", "read", "stream", "temp_file", "verify"],
  "signature": null
}
```

字段约定：

| 字段 | 说明 |
|---|---|
| `protocol_version` | 逻辑协议版本，当前 `1` |
| `profile` | 适配器 profile：`python` / `desktop-v3` / `mcu-v1` / `c-v1` |
| `asset_set_id` | 资源集标识；物理清单未写 `asset_set_id` 时回退 `build_id` |
| `version` | 资源集修订；物理清单未写 `asset_version` 时回退清单 `version`（1/2） |
| `entries[]` | `id`（= `name`，容器内相对路径）、媒体类型、明文大小、明文 SHA-256、分块数、压缩方式（`none`/`zlib`/`chunk-zlib`）、加密套件（当前恒为 `prf-hmac-sha256`） |
| `kdf` | 密钥派生 profile：算法、参与因子（按调用时非空项记录）与上下文标签 |
| `binding` | 绑定策略：`machine_fp`（含 MCU `device_uid` 派生的指纹）或 `none` |
| `capabilities` | 当前适配器对该容器的能力位（见 §3） |
| `signature` | 预留字段：独立清单签名（Ed25519 + `kid`）。当前为 `null`（容器完整性由清单 HMAC + 逐块 HMAC 保证） |

## 3. 能力位

| 能力位 | 语义 |
|---|---|
| `read` | `read(name)` 整文件解锁到内存 |
| `stream` | `open/stream` 逐块产出明文，不整文件驻留 |
| `random_access` | 可按块读取（v2 分块） |
| `compress` | 支持 zlib 解压（整文件或逐块） |
| `chunked` | 支持分块物理格式 |
| `encrypted_manifest` | 支持加密清单（APEASSET3） |
| `verify` | 全量/分块 HMAC + 长度校验 |
| `memory_only` | 正常解锁不落明文盘 |
| `temp_file` | 受控临时文件（退出擦除；明文短暂落盘） |
| `path_unpack` | 流式解密到调用方指定路径（明文落盘，调用方清理） |
| `manifest_signature` | 预留：独立签名清单（当前未生成，不会出现在能力列表） |

各 profile 的能力上限（单容器按实际 v1/v2/v3 再裁剪）：

| 适配器 | profile | 读取范围 | 能力上限 |
|---|---|---|---|
| Python `AssetBundle` | `python` | v1/v2/v3 | `read` `stream` `random_access` `compress` `chunked` `encrypted_manifest` `verify` `memory_only` `temp_file` |
| ApeBox Rust `ape_asset` | `desktop-v3` | v1/v2/v3 | `read` `compress` `chunked` `encrypted_manifest` `verify` |
| K230/CanMV `apelock_mcu` | `mcu-v1` | 仅 v1（APEASSET1） | `read` `verify` `path_unpack` |
| 轻量 C Loader | `c-v1` | 仅 v1（APEASSET1） | `read` `verify` |

> 诚实边界：Rust 适配器内部按块解密/校验，但对外只提供整文件 `read`，
> 故不声明 `stream`/`random_access`；`mcu-v1` 不读 v2/v3 加密清单，K230
> 打包必须强制 v1（`--target k230` 或 `pack_mcu_assets`）。

## 4. 统一读取契约

所有适配器同构（Python 语义示例，其他语言按各自习惯映射）：

```python
reader = open_asset_set("assets.ape", bind_fp=FP, outer_key=OK,
                        code_seed=SEED)
reader.list()      # -> [AssetInfo]  （逻辑清单 entries）
reader.read("m")   # -> bytes
reader.open("m")   # -> BytesIO（流/随机访问；v1 整块返回）
reader.verify()    # -> True；任一完整性/长度失败抛异常
reader.manifest()  # -> 逻辑清单 dict（§2）
reader.capabilities()  # -> 能力位列表（字母序）
reader.close()     # 释放引用；之后 read/list/verify 抛 ValueError
```

- 上下文管理器：`with open_asset_set(...) as r:` 退出自动 `close()`。
- 错误语义：容器/清单篡改、密钥/绑定不符、块 HMAC 不符抛 `ValueError`；
  缺少资源抛 `KeyError`；`close()` 后使用抛 `ValueError`。
- MCU 侧（µPy 子集）提供同名接口 `asset_open(path, bind_fp, outer_key)`
  与模块函数 `asset_list/asset_verify`，语义一致但只支持 `APEASSET1`。

## 5. 打包目标（`--target`）

`apelock assets pack` / `apelock asset pack` 新增 `--target`：

| `--target` | profile | 物理产物 |
|---|---|---|
| `desktop`（默认） | `desktop-v3` | 绑定密钥时自动 v3 加密清单；`--chunk-size/--compress` 触发 v2；否则 v1 |
| `python` | `python` | 同 `desktop`（Python 全能力，v1/v2/v3 全读） |
| `k230` | `mcu-v1` | **强制 `APEASSET1`**（即使带 `--bind/--outer-key/--code-seed` 也不升级 v3）；拒绝 `--chunk-size/--compress/--chunk-compress` |

旧 `apelock mcu assets` 与 `pack_mcu_assets` 等价于 `--target k230`。
`apelock assets info/verify` 与 ApeBox `assets list` 仍可读旧 v1/v2 容器；
v3 容器须带密钥经适配器解锁。

## 6. 跨实现一致性向量

`scripts/gen_asset_vectors.py` 生成 `tests/fixtures/asset_protocol/`：
同一组明文在 v1/v2/v3/k230 四种物理容器下，Python、Rust、K230 三个适配器
读取结果、明文 SHA-256、分块数与能力位逐项对齐（见
`tests/test_asset_protocol.py` 与 `ape_asset.rs` 测试）。生成脚本固定 PRNG
注入 `secrets`，可重复生成逐字节一致的夹具。

## 7. 可选适配器与明文落盘边界（S7.3）

- **ONNX Runtime**：`apelock.asset_adapters.load_onnx_session(reader, name)`
  优先把 `reader.read()` 的字节直接交给 `InferenceSession`（内存字节，
  不落盘）；若运行时不接受 bytes，才回退受控临时文件。
- **RKNN（rknnlite）**：只接受文件路径。适配器把明文写入受限临时文件
  （`mkstemp` + 0600，位于私有临时目录），加载后立即登记 `finally` 擦除；
  **明文在加载窗口内落盘**——硬件根防线仍是 Secure Boot / flash 加密，
  适配器不承诺内存级防取证。
- **C 轻量 Loader**：`apelock/runtime_src/ape_asset_loader.c` 只实现
  `APEASSET1` 子集（整文件读 + HMAC/长度校验；密钥上下文仅 `bind_fp`
  + 可选 `outer_key`，**不含 `code_seed`**），供无 Python/Rust 的嵌入式集成；
  有编译器环境以夹具做独立编译回归，无编译器时测试 skip。
