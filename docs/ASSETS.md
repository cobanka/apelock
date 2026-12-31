# APE-Asset 资源保护指南（v1.2）

对程序的非代码资源——AI 模型权重、图像、配置、数据文件——做加密保护。
与代码保护线（pack/native）同信任根：机器绑定、外部密钥、代码侧种子全部
同源派生，资源与代码共进退。

## 一、威胁模型（诚实声明）

| 防御目标 | 达成手段 | 边界 |
|---|---|---|
| 防止资源文件被直接阅读/提取 | 逐文件 PRF 加密 + encrypt-then-MAC | 强度上限 = 代码保护强度 |
| 防止容器被增删/换序/替换 | 清单整体 HMAC + 逐块 HMAC（含块序号） | 密钥泄露则失效 |
| 防止"绕过代码单独解资源" | code_seed 加密在被保护代码载荷内 | 运行中内存可被取证（同 anti-dump 边界） |
| 防止资源拷贝到其他机器使用 | `--bind` 机器指纹 | 指纹组件选型决定强度 |
| 泄露溯源 | 明文指纹（sha256）+ build_id 多态 | 概率性证据 |
| 模型被篡改/调包 | `verify_weights` 批量指纹校验 | — |

**明确做不到**：拿到 `.key` 且能运行被保护代码（或从内存取证）的攻击者
仍可提取资源。资源保护的目标是"提取必须先突破代码保护"，不是密码学不可逆。

## 二、快速上手

### 基础打包（v1 格式，C 调度可用）

```bat
:: 生成密钥材料（一次性）
apelock fingerprint                          :: 拿机器指纹
set APELOCK_OUTER_KEY=<64位hex>              :: 外部密钥走环境变量，不上命令行

:: 打包资源目录
apelock assets pack res/ -o assets.ape --bind <指纹> --outer-key-env APELOCK_OUTER_KEY

:: 交付核对（不解锁密文，只看清单）
apelock assets info assets.ape --bind <指纹> --outer-key-env APELOCK_OUTER_KEY

:: 全量完整性校验
apelock assets verify assets.ape --bind <指纹> --outer-key-env APELOCK_OUTER_KEY
```

### 运行端（零明文落盘）

```python
from apelock.assets import AssetBundle

b = AssetBundle("assets.ape", bind_fp=FP, outer_key=OK)
model_bytes = b.read("model.onnx")            # 解密到内存
sess = ort.InferenceSession(model_bytes)      # onnxruntime 支持字节
img = PIL.Image.open(b.open("logo.png"))      # BytesIO 直喂
bad = b.verify_weights({"model.onnx": model_bytes})   # [] = 通过
```

### 大模型：v2 分块格式（随机访问 / 流式校验）

```bat
:: --chunk-size 触发 v2：按 64MB 分块，逐块 HMAC（含块序号防重排）
apelock assets pack bigres/ -o big.ape --chunk-size 64 --bind <指纹>
```

```python
b = AssetBundle("big.ape", bind_fp=FP)
n = b.chunk_count("weights.safetensors")      # 块数
chunk0 = b.read_chunk("weights.safetensors", 0)   # 只解密一块（内存=单块）
b.verify_all()                                # 逐块校验，内存占用=单块
```

- v2 解锁当前为纯 Python 路径（C 化分块调度为后续项）；v1 保持 C 调度优先。

### v3 加密清单（v1.11.38）

v3 格式在 v2 基础上将**清单体也加密**——文件名/大小/seed/nonce/SHA256
指纹全部不可读（此前 v1/v2 清单为明文 JSON，可被离线读取获取完整
文件清单和密钥参数）。

- 有绑定时自动升级 v3（mkey=SHA256(ctx+|manifest|)，PRF 密钥流加密）
- `--allow-unbound` 显式豁免（公共资源写 v2）
- `assets info` 对 v3 报告「清单已加密」
- ApeBox Rust 已实现对等支持（v3 清单解密 + v1/v2 混排条目）
- SHA256 指纹已从清单移除——解锁后由应用层自行校验
- 旧 v1 容器永久可读；写端默认仍为 v1，`--chunk-size`/`--compress` 才升级 v2。

### 压缩

```bat
:: 文本/JSON/NPZ 类资源 zlib 压缩后再加密（收益<10% 自动不压）
apelock assets pack cfgs/ -o cfgs.ape --compress
```

压缩文件的 `fingerprint` 仍是**原始明文**指纹，`verify_weights` 语义不变。
压缩文件的块是压缩流切片，`read_chunk` 会回退整文件解密（见 API 注释）。

## 三、代码侧种子（v1.2 核心：资源只能被被保护代码解锁）

外部密钥/许可证在运行端可获得，单靠它们资源可被"绕过代码"解密。
code_seed 把最后一块拼图放进被保护代码的加密载荷里：

```bat
:: ① pack 代码：--asset-seed-file 不存在则生成 32B 种子并加密进载荷
apelock pack app.py -o app_locked.py --asset-seed-file app_seed.bin --rt c ...

:: ② 用同一种子打包资源
apelock assets pack res/ -o assets.ape --code-seed @app_seed.bin --bind <指纹>

:: ③ 分发：app_locked.py + assets.ape + .lic/.key
::    （app_seed.bin 留在构建端；种子已加密在产物内，不需要也不应分发）
```

```python
# app.py（被保护代码内部）
b = AssetBundle("assets.ape", bind_fp=FP, outer_key=OK,
                code_seed=_APELOCK_ASSET_SEED)   # 加载器注入的全局
```

效果：攻击者拿到 `.ape` + `.key`，写 20 行脚本也解不开——密钥派生缺
code_seed 这一项，而它只存在于被保护代码的密文载荷内。

## 四、排除与清理

```bat
apelock assets pack res/ -o assets.ape --exclude .git/ --exclude *.pyc --exclude secret/
```

规则支持：目录前缀（`.git/`）、glob 通配（`*.pyc`）、精确路径。

## 五、AI 模型专项

```python
# 指纹溯源：从泄露副本提取权重比对，定位泄露批次
b.fingerprint("model.onnx")                   # sha256（明文指纹）

# 批量校验：模型被替换/篡改立即暴露
bad = b.verify_weights({"model.onnx": raw, "tokenizer.json": tok})
if bad:
    raise RuntimeError("模型校验失败: %s" % bad)

# 图像水印（aiwm，v1.2）：uint8 数组低 2 位嵌入密钥派生序列
from apelock import aiwm
marked = aiwm.embed_image(img_np_uint8, key=b"...")     # 视觉影响 ≤3/255
matched, conf = aiwm.detect_image(suspect, key=b"...")  # 嵌入≈1.0 / 未嵌入≈0.5
```

压缩条目（`--compress`）在 apebox（Rust）侧同样可解锁：内置纯 Rust
zlib/deflate inflate（RFC 1950/1951），与 apelock 的 `comp=true` 清单兼容。

图像水印适用 PNG/原始帧等无损链路（抗不住 JPEG 有损压缩）；
与 `fingerprint` 互补：指纹防篡改、水印防否认来源。

## 六、运行端便捷 API

```python
with b.mount() as bb:                         # 退出清空密文引用
    process(bb.read("x.bin"))

with b.temp_file("model.onnx") as p:          # 受控临时文件（必须走路径的框架）
    sess = ort.InferenceSession(p)            # 退出时覆写并删除
```

## 六点五、增量更新协议（v1.12）

大模型/资源包动辄数 GB，每次发版全量重传不现实。增量协议按
明文指纹（sha256）对比新旧清单，只传 changed+added：

```bat
:: 1) 客户已有 base 容器 assets_v1.ape，新版资源在 res_v2/
apelock assets delta res_v2/ --base assets_v1.ape -o assets_v1_to_v2.dape ^
    --bind <客户指纹> --outer-key-env APELOCK_OUTER_KEY

:: 2) 客户端（或升级工具）合并出新的全量容器
apelock assets apply-delta assets_v1.ape --delta assets_v1_to_v2.dape ^
    -o assets_v2.ape --bind <客户指纹> --outer-key-env APELOCK_OUTER_KEY
```

```bat
:: 块级增量（v1.11.1）：v2 未压缩文件只重传变化的块
:: 无需额外参数——assets delta 自动按 manifest.chunk_fps 做块级 diff，
:: 输出会打印"块级增量: N 文件 / M 块"；apply-delta 自动块级重建。
```

协议要点：

- 增量容器与普通容器同格式、同密钥三元组，manifest 里多一个
  `delta` 块：`{"base_build_id": ..., "removed": [...]}`。
- `apply-delta` 校验 `base_build_id` 与旧容器一致——增量贴错基底
  直接拒绝（`ValueError`），不会产出乱码包。
- 合并路径明文只经内存（`pack_bundle_from_map`），不落临时文件。
- 块级增量：v2 清单为每个文件记录 `chunk_size` + `chunk_fps`
  （明文块 sha256），增量包只装变化块（伪文件名
  `#chunk:<name>:<idx>`）；v1 容器、压缩文件或块数变化时
  自动回退文件级重传（诚实边界）。
- removed 文件在合并后被物理丢弃（旧容器还在，可回滚）。
- 固定 `--build-id` 可复现构建；建议 delta 包命名带起止版本。

```python
# 编程 API
from apelock.asset_delta import pack_delta, apply_delta
info = pack_delta("res_v2/", "assets_v1.ape", "d.dape", bind_fp=FP)
info["diff"]                    # {"unchanged","changed","added","removed"}
merged = apply_delta("assets_v1.ape", "d.dape", "assets_v2.ape", bind_fp=FP)
merged["removed"]               # 被丢弃的文件列表
```

## 六点六、统一资源协议与适配器（S7）

逻辑协议与适配器契约见 **`docs/ASSET_PROTOCOL.md`**（APE-ASSET Protocol v1）：

- **逻辑清单/读取契约**：`apelock.asset_protocol.open_asset_set(...)` 返回
  `list/read/open/verify/manifest/capabilities/close` 适配器；旧 v1/v2/v3
  `.ape` 全量可读。
- **打包目标**：`assets pack --target desktop|python|k230`；`k230`（`mcu-v1`）
  强制 `APEASSET1`（带绑定也不升级 v3），拒绝 `--chunk-size/--compress/
  --chunk-compress`。
- **ApeBox Rust**：`ape_asset.rs` 输出 `profile()`/`capabilities()`（`desktop-v3`
  整文件读），CLI `assets list` 打印 profile 与能力位。
- **MCU（K230/CanMV）**：`apelock_mcu.asset_open/list/verify` 补齐
  `list/read/open/verify/manifest/close` 语义，保持 `APEASSET1` 子集。
- **可选加载适配器**：`apelock.asset_adapters.load_onnx_session`（优先内存
  字节，按需受限临时文件）与 `load_rknn_model`（路径型 SDK：0700 目录 +
  0600 临时文件，加载后立即覆写删除；明文落盘窗口的边界已写明）。
- **C 轻量 Loader**：`apelock/runtime_src/ape_asset_loader.{h,c}`（`c-v1`：
  仅 v1 + `bind_fp`/`outer_key`）。

## 七、WebUI

`apelock webui` → 资源加密容器区块：目录打包（绑定/外钥/exclude 选项）。

## 八、安全建议清单

1. `--bind` 必开（`apelock fingerprint` 取客户指纹）。
2. 外部密钥与代码线用同一把，走 `--outer-key-env`，不上命令行。
3. 有代码保护（pack/native）就一定配 `--asset-seed-file` + `--code-seed`。
4. 大模型用 `--chunk-size`（内存友好 + 单块损坏可定位）。
5. 交付前 `assets info` + `assets verify` 各跑一遍；模型类加 `verify_weights`。
6. `build_id` 记入交付单：泄露溯源到批次。
