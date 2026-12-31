# PythonProtect V1.0 借鉴评审（v1.11.87）

对象：`PythonProtect_V1.0_source.zip`（Python 3.11 / Ubuntu x86_64 源码保护
工具）。本文只记录**已核对的行为与取舍**，不复制其代码。

## 1. PythonProtect 做了什么

- 用 Cython 把选定的 `.py` 模块编译为 `.so`，其余源码保持可编辑；
- 构建时先编译 `_pp_guard`，再把 guard 的 SHA-256 注入每个受保护模块；
- 受保护模块 import 时调用 guard：验签 `integrity.json` 与 `license.dat`
  （Ed25519）、校验机器 ID、过期时间、平台/ABI，并逐个核对清单内文件哈希；
- `keygen.py` 生成密钥且**拒绝覆盖**已有密钥；
- `issue_license.py` 逐机签发（machine-id = `/etc/machine-id` 的 SHA-256）；
- `build_protected.py` 要求输出目录与源项目**互不包含**，避免覆盖源码；
- PySide6 GUI 串起“选项目 → 配模块 → 构建 → 签发”。

## 2. 已采纳（v1.11.87）

| 借鉴点 | ApeLock 落地 | 说明 |
|---|---|---|
| 构建清单 Ed25519 签名 | `apelock manifest sign/verify` | 此前只有 `deliver` 产物有签名清单；现在 `lock`/`dir`/`native --module` 的 `apelock_manifest.json` 也可签名 |
| 逐文件 SHA-256 核对 | `manifest verify` | 缺失/哈希不符逐条列出；带 `.sig` 未给公钥时 fail-closed；路径拒绝 `..`/绝对路径 |
| keygen 拒绝覆盖 | `apelock genkeys` 默认拒绝，`--force` 才轮换 | 避免误操作让既有许可证与产物内嵌公钥全部失效 |
| 输出目录隔离 | `pack -o <输入文件>` / `dir -d <源目录>` 直接拒绝（退出码 2） | 此前实测会把加载器写回源文件，**静默覆盖源码** |

新增边界：签名只防“清单/产物被替换或改写”，不防掌握私钥者伪造；运行期
门禁仍在入口加载器；清单验签是发布/交付侧工具，不是新的信任根。详见
[`BUILD_MANIFEST_INTEGRITY.md`](BUILD_MANIFEST_INTEGRITY.md)。

## 3. 未采纳及原因

| PythonProtect 做法 | 不采纳原因 |
|---|---|
| 每个受保护模块 import 时强制许可证门禁 | ApeLock 的模块级 `native --module` 明确是“无门禁、门禁在入口加载器”；给每个模块注入门禁会让开发期导入、插件加载、兄弟模块拆分都依赖 `.lic`，且与其既有文档/测试契约冲突。作为未来可选开关另行评估。 |
| 固定 CPython 3.11 + Linux x86_64 | ApeLock 支持 3.8–3.15 与三平台，不能用单版本假设换取实现简化。 |
| Linux `/etc/machine-id` 单值绑定 | ApeLock 指纹支持 base/disk/ip/domain/guid 组合与多机绑定，粒度更细；单值绑定更易被克隆。 |
| 无到期时间的“永久许可证”默认 | ApeLock v3 允许永久证，但签发时会显式告警（无 expiry/无绑定/无 ID 三条），并支持 not_before/features/吊销 ID；保留灵活性并提示风险。 |
| PySide6 GUI | ApeLock 已有 Tkinter GUI 与本地 WebUI；引入 Qt 会增加分发体积与依赖，不是安全收益。 |
| Cython 模块编译 | ApeLock 已有 `native --module --module-engine cython`，无需重复实现。 |
| 清单一律在 import 时验证 | ApeLock 的完整性/许可校验集中在入口加载器与 C 运行时；把每个模块都变成校验点会增加启动开销和故障面，收益主要是“入口未加壳时仍有门禁”，与当前产品边界不符。 |

## 4. 结论

PythonProtect 的**构建期签名 + 逐文件核对 + 密钥/输出防误操作**是其最值得
借鉴的部分；ApeLock 在保护强度、跨平台/多版本、许可体系和运行期门禁上
覆盖更广。v1.11.87 只吸收低风险、与现有边界一致的运营安全项，不改变
ApeLock 的“抬高成本、不承诺绝对不可破”口径。
