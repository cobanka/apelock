# OEC 全流程验证记录（v1.11.0，2026-10）

验证对象：`H:\work\Olfactometer\src\OEC.py`（1327 行 PyQt5 + pyserial 真实应用），
工作目录 `H:\work\Olfactometer\verify_v111\`（独立、可复现）。

## 一、验证矩阵与结果

| 环节 | 命令/动作 | 结果 |
|---|---|---|
| 运行时体检 | `apelock doctor` | ✅（修正了 ABI 选择：同目录 cp39/cp312 并存时优先当前解释器） |
| 指纹 | `apelock fingerprint` | ✅ base 指纹 `2168b349…ffed9` |
| 密钥 | `apelock genkeys -d keys` | ✅ Ed25519 密钥对 |
| 签发 | `apelock ops issue --product OEC --bind … --expiry 2027-12-31` | ✅ v3 许可证 |
| L4 锁定 | `apelock lock --level L4 --msg-lang en` | ✅ 61,749→82,828 B；字符串×598、平坦化×46、断言×88 |
| 门禁正向 | `APELOCK_NO_MAIN=1 python OEC_locked.py` | ✅ rc=0 |
| GUI 运行 | `QT_QPA_PLATFORM=offscreen python OEC_locked.py`（12s） | ✅ 门禁全过、GUI 正常启动 |
| 缺证 | 移除 .lic | ✅ rc=3，`License file missing…`（英文） |
| 伪造签名 | 替换 signature | ✅ rc=3，`Invalid license signature` |
| 篡改载荷 | 翻转密文字节 | ✅ rc=4，`Integrity check failed (payload tampered)` |
| 资源打包 | `assets pack`（logo.ico + 2 CSV，v2 分块 1MB） | ✅ 3 文件 / 375,948 B |
| 资源增量 | `assets delta`（v1→v2：新增 2） | ✅ changed=0 added=2 unchanged=3 |
| 增量合并 | `assets apply-delta` + `verify` | ✅ 5 文件全量校验通过 |
| 原生打包 | `apelock native --onefile … pyqt5 插件 + logo 数据文件` | ✅ 21.7 MB，offscreen 运行 15s 正常 |
| 原生产物缺证 | 移除 .lic | ✅ rc=3 英文消息 |
| VM 覆盖 | `apelock vm-coverage`（3.12） | ✅ 11 函数进 VM / 12 回退（含 try 函数已进 VM） |

## 二、验证中发现并修复的问题

1. **pip 可编辑安装指向旧仓库**（`apelock-0.4.1` v1.10.2）——
   已在新仓库重装（`pip install -e H:\work\apelock\apelock`）。
2. **`lock` 未透传 `--msg-lang`**：锁命令翻译 `pack` argv 时漏参 → 已修复。
3. **rt c 链路门禁消息/退出码未贯通**：
   - C 运行时（`apelockrt.c`）新增 `gm(zh,en)` 双语选择器 + `cfg["msg_lang"]`；
   - 全部 ~35 个 C 门禁拒绝点双语化；
   - 新增 `refuse_code()`：完整性 4、调试器 5、指纹 7、时间 8、周期验权失效 9、
     VM 10、外部密钥 11、盐/环境 6、其余许可证族 3 —— 与 `error_codes.py` 对齐。
4. **doctor ABI 误报**：多版本 .pyd 并存时选错 → 优先当前解释器 ABI，并列出全部。
5. **native `--anti-debug` 不兼容**：报错清晰（约束保留），重新构建时去掉该参数。

## 三、遗留边界（诚实记录）

- `--rt c` 产物中，顶层 import 行保持明文（打包工具依赖分析所需；
  `list_ports`/`QMainWindow` 属此类，非业务字符串泄漏）。
- native 链路缺证消息的 `{name}` 占位在英文模板中显示为 `.lic`
  （文案可再打磨，不影响门禁语义）。
- GUI offscreen 的 Qt 字体目录告警是环境噪声，与加壳无关。
- VM 覆盖仍受白名单限制（生成器/闭包/不支持指令回退，12/23）。
