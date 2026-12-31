# 构建清单签名与校验（v1.11.87）

## 1. 为什么需要

`lock` / `dir` / `native --module` 会在输出目录写 `apelock_manifest.json`，
里面记录每个产物的 SHA-256。但清单**本身没有签名**：中间人、镜像站或
交付链路上的任何一方都可以把「产物 + 清单」一起替换，核对哈希只会得到
一份自洽的伪造结果。

PythonProtect V1.0 的做法值得借鉴：用 Ed25519 给构建清单
（`integrity.json`）签名，清单里包含保护运行时与每个被保护扩展的哈希，
使用方用公钥验签后逐个核对文件。ApeLock 此前只有 `deliver` 生成的
`DELIVERY_MANIFEST.json` 有 detached 签名；`lock` / `dir` / `native`
产物没有对应能力。v1.11.87 补齐这一层。

## 2. 用法

构建完成后（单个 `dist/`、`dir` 输出目录或 `merge` 后的某个版本目录均可）：

```bash
# 发布侧：用签发私钥给清单签名（只读私钥，不落盘）
apelock manifest sign dist --key apelock_keys/private.pem

# 交付/CI/客户侧：用公钥验签并核对每个文件的 SHA-256
apelock manifest verify dist --pubkey apelock_keys/public.pem
apelock manifest verify dist --pubkey apelock_keys/public.pem --json
```

产物布局：

```text
dist/
├── apelock_manifest.json     # 文件清单（name/size/sha256 + 保护画像/build_id）
├── apelock_manifest.sig      # Ed25519 detached 签名（magic/alg/sha256/build_id/signature）
├── app_locked.py
└── ...
```

行为约定：

| 场景 | 结果 |
|---|---|
| 有 `.sig`，给了正确公钥，文件未改 | `✅` 通过（`signed=true`） |
| 有 `.sig`，未给 `--pubkey` | `❌` **fail-closed**（不降级成“只核哈希”） |
| 清单在签名后被改写 | `❌` 摘要不符（`sha256` 记录与规范字节不一致） |
| 任一文件被替换/删除 | `❌` 列出 `mismatched` / `missing` |
| 清单无 `.sig` | 仅核对文件哈希，`signed=false`（兼容旧产物） |
| `--no-files` | 只验签，不重算文件哈希（大目录快速核对） |

`verify` 的退出码：通过 `0`，任何失败 `1`，便于 CI 直接卡门禁。
清单内路径会做规范化并拒绝 `..`、绝对路径与跨盘符条目，避免清单把
校验器引到目录外读取文件。

## 3. 与 `DELIVERY_MANIFEST` 的关系

| 清单 | 生成者 | 覆盖范围 |
|---|---|---|
| `apelock_manifest.json` + `.sig` | `manifest sign` | 单个构建目录内的全部产物（含 `.pyd`/`.so`、运行时文件、加载器等） |
| `DELIVERY_MANIFEST.json` + `.sig` | `apelock deliver` | 交付向导组装出的整包（含许可证/客户/指纹元数据） |

两者都是 Ed25519 detached 签名，但用途不同：前者面向任意构建流程的
**产物完整性**，后者面向交付向导的**整包交付记录**。可以同时使用。

## 4. 密钥安全

- `genkeys` v1.11.87 起默认**拒绝覆盖**已有 `private.pem` / `public.pem`；
  重新生成会让已签发许可证和产物内嵌公钥全部失效。确需轮换时先备份，
  再加 `--force`。
- 私钥只应留在构建端。`apelock manifest sign` 只读取私钥，不会把它写进
  产物目录；清单与签名件本身可以随交付分发。
- 公钥可以随产物分发；客户或 CI 持有公钥即可独立核对，不需要接触私钥。

## 5. 诚实边界

- 签名证明「清单内容自签名后未被改写、文件哈希与清单一致」，**不证明**
  产物本身没有后门或漏洞；构建端被攻陷时签名同样不可信。
- 不防掌握私钥者的伪造；不防管理员/内核/DMA/调试器在运行期替换已加载
  的代码或篡改内存。
- 这是**发布/交付侧核对工具**，不是新的运行期信任根。ApeLock 的运行时
  门禁仍在入口加载器（`--rt c` 还会在 import 前校验运行时二进制签名）。
- 清单只核对**被列入**的文件；目录里新增的未列入文件不会被判失败。
  若交付策略要求“白名单之外一律拒绝”，请结合 `deliver-check` 或自定义
  CI 脚本做额外扫描。
- 离线核对不能替代代码审计；它提高的是「替换产物/清单」的成本，与
  ApeLock 一贯的“抬高攻击成本、不承诺绝对不可破”口径一致。
