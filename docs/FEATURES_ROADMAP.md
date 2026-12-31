# ApeLock 产品全景：功能清单与路线图（v1.11.92 / ApeBox v1.0.0，2026-12-31）

> 一页看全：产品组成、每项功能的状态与出处、已知边界、未来路线。
> 使用方法见 [USAGE.md](USAGE.md)；资源保护见 [ASSETS.md](ASSETS.md)；
> 竞品对标见 [COMPARISON_VIRBOX.md](COMPARISON_VIRBOX.md) /
> [COMPARISON_APEBOX_VIRBOX.md](COMPARISON_APEBOX_VIRBOX.md)。

## 一、产品组成

| 组件 | 语言/形态 | 职责 | 状态 |
|---|---|---|---|
| **apelock** | Python 3.6–3.15（纯标准库） | 代码混淆/加壳/许可证签发/资源加密/打包分发 | v1.11.91，173 个测试模块 / 全量约 2k 项 × 8 解释器 |
| **apebox** | Rust（零第三方依赖） | 用户态轻壳：交付容器（ABX）+ 许可证原生验签 + 受控运行 | v0.2，24 项单测 + 跨语言差分全绿 |
| **信任根** | — | 同一把 Ed25519 密钥、同一 .lic 格式、同一指纹公式、同一 ctx 派生 | 两线共享，parity 差分锁定 |

## 二、功能清单

### 2.1 Python 代码保护（apelock）

| 功能 | 说明 | 引入 | 测试 |
|---|---|---|---|
| 字节码加壳 | marshal→zlib→PRF（SHA-256 计数器流）/ AES-256-GCM，多层链式 | v0.2/v0.3 | ✅ |
| 字符串加密 | AST 级 + include/exclude 正则 + min-len + f-string 字面段 | v0.2/v0.6 | ✅ |
| 本地重命名 | 保守 AST 级（作用域感知） | v0.3 | ✅ |
| 项目级 RFT | 模块/函数/类/方法/类属性/`__all__`/`*` 导入跨文件同步 | v0.6 | ✅ |
| `--rft-only` | 纯重命名零运行时输出（可逆，防读不防改） | v0.6 | ✅ |
| 控制流平坦化 | 保守函数级状态机 | v0.6 | ✅ |
| 断言防护 | `--assert-call` 令牌+调用点 guard；`--assert-import` 导入路径锁定 | v0.6 | ✅ |
| private/restrict | 加载器内部名清理/隐藏 dir() | v0.6 | ✅ |
| 反调试/反 dump/反 VM | sys.gettrace、缓冲擦除、可选 VM 检测（默认关） | v0.6 | ✅ |
| **函数级动态解密 `--dyn`** | 白名单函数逐个加密，调用瞬间解密；cache/strict（用后擦除）；类方法支持（v1.2）；C 调度 `dyn_unlock` | v0.7/v1.2 | ✅ |
| **VM 化 `--vm`** | 随机化 ISA（opcode/索引池 per-build 置换）；Python 栈机 + 纯计算子集 C 化；3.12/**3.13**（v1.2）构建端；不支持自动回退并告警 | v0.9/v1.2 | ✅ |
| C 运行时 `--rt c` | 门禁全在原生二进制（解密/完整性/有效期/绑定/验签/指纹/时间/反调试） | v0.4 | ✅ 门禁矩阵 |
| Nuitka 原生编译 | `native` 整脚本（门禁合并进源码）；`--module` 模块级拆分；`dir --native-modules` | v0.6 | ✅ |
| 一步打包 | PyInstaller / Nuitka / wheel 三路线 | v0.6 | ✅ |
| 构建自验证 | 隔离子进程运行产物，PASS/WARN/FAIL 分级；Java javac（`--java-release`）/C# Roslyn | v0.5/v1.2 | ✅ |
| 并行构建 | `--jobs`（产物与串行逐字节一致） | v0.6 | ✅ |
| trace 诊断 | `--trace` 逐文件变换明细（dyn 提取/回退原因等） | v0.7 | ✅ |
| **`lock` / `lock --hard`** | 推荐组合一键（rt c + strings + flatten + dyn strict + private + anti-dump）；`--hard` 追加 vm/assert-call/proc-mitigation，`--lic-interval`（rt py）/`--outer-key`/`--revoke-file` 透传 | v1.4 / v1.6.1 补丁批 | ✅ smoke + 全栈语义 |

### 2.2 授权与许可证（两线共享）

| 功能 | 说明 | 引入 | 测试 |
|---|---|---|---|
| Ed25519 许可证 v3 | product/license_id/not_before/expiry/machine_fp/features/notes/issued；v2 兼容；C/纯 Python/Rust 三实现差分 | v0.3–v0.6 | ✅ RFC 向量+差分 |
| 机器绑定 | base/disk/ip/domain 组合；**许可证内多机绑定**（逗号分隔，v1.2） | v0.3/v1.2 | ✅ |
| 吊销/续期 | 构建期吊销表（license_id）；续期=重签 | v0.6 | ✅ |
| 功能位/CI 档 | features `ci=N` 本地计数限次（HMAC 防改软限制） | v1.0 | ✅ |
| 外部时间源 | system/NTP/HTTP；fail-closed 或 fallback | v0.6 | ✅ |
| 外部密钥 | 32B outer key（env/.key 文件） | v0.6 | ✅ |
| **周期验权** | `--lic-check-interval`：运行中重校验+换证检测（exit 9） | v1.2 | ✅ |
| 机器指纹 | 与 apebox 同公式（parity 锁定） | v0.3 | ✅ |

### 2.3 资源与 AI 保护（apelock 独有层）

| 功能 | 说明 | 引入 | 测试 |
|---|---|---|---|
| APE-Asset 容器 | 逐文件 PRF+HMAC；清单 HMAC 防增删；全内存解锁 | v0.8 | ✅ |
| **代码侧种子** | `--asset-seed-file`（加密进代码载荷）+ `--code-seed`：资源只能被被保护代码解锁 | v1.2 | ✅ 端到端 |
| v2 分块 | `--chunk-size`：逐块 HMAC（含序号）、`read_chunk` 随机访问、流式校验 | v1.2 | ✅ |
| 压缩 | `--compress`（zlib，指纹仍为原始明文） | v1.2 | ✅ |
| 排除/清单 | `--exclude`（目录/glob）；`assets info` 只读清单 | v1.2 | ✅ |
| 外钥环境变量 | `--outer-key-env`（不上命令行） | v1.2 | ✅ |
| 权重指纹 | sha256 明文指纹 + `verify_weights` 批量防调包 | v1.0 | ✅ |
| AI 输出水印 | float32 张量 LSB（≤2.4e-7）；**uint8 图像 LSB**（v1.2） | v1.1/v1.2 | ✅ |
| build_id 多态溯源 | 每构建随机（CSPRNG） | v0.8 | ✅ |
| 便捷 API | `mount()` / `temp_file()`（受控临时文件，用后擦除） | v1.2 | ✅ |

### 2.4 Java / C#（源码级预处理）

| 功能 | 说明 | 引入 | 测试 |
|---|---|---|---|
| 注释剥离/字符串加密/保守重命名 | 词法级；安全跳过规则（注解/常量/switch case 标签/插值…） | v0.5/v1.2 | ✅ |
| switch 语句体加密 | case 标签保守跳过，函数体可加密；C# switch 表达式整段保守 | v1.2 | ✅ |
| `--rename-params` | 方法参数重命名（默认关，防框架绑定破坏） | v0.5 | ✅ |
| 编译自验证 | javac（`--java-release`，JDK8 自动回退）/ Roslyn | v0.5/v1.2 | ✅ |
| `harden` | ProGuard/R8/ConfuserEx/dotfuscator 保守配置生成与代调；`--dry-run/--config-only` | v0.6 | ✅ |

### 2.5 分发与运维

| 功能 | 说明 | 引入 | 测试 |
|---|---|---|---|
| 多版本合并 | `merge` + `run.py` 分派器（pyXY 目录；rft-only 进 any/） | v0.6 | ✅ |
| 跨平台运行时矩阵 | 单目录多平台 .pyd/.so 共存（同盐）；CI `runtime-matrix.yml` 三平台 × 3.9–3.14 预编译 | v1.1/v1.3 | ✅ |
| C 源码随包 | pip 安装后 `build-runtime` 开箱即用 | v1.3 | ✅ wheel 实证 |
| doctor | 版本矩阵/ABI/工具链/`--vm` 能力/salt 告警 | v0.6/v1.2 | ✅ |
| 钩子 | `apelock.json` pre/post_build（失败中止） | v0.6 | ✅ |
| CI 模式 | `--ci` JSON 摘要 + 固定 seed 复现 | v0.6 | ✅ |
| GUI / WebUI | Tkinter（v1.2 全选项）/ 本地 WebUI（127.0.0.1 + Host 防护 + 资源打包端点） | v0.6/v1.2 | ✅ |
| 发布流水线 | `release.yml`：push tag 自动触发 + Trusted Publishing + ApeBox 多平台 wheel（**代码已就绪**） | v1.3 | 仅剩 PyPI 侧 Trusted Publishing 一次性仓库配置 |

### 2.6 ApeBox（Rust 用户态轻壳）

| 功能 | 说明 | 引入 | 测试 |
|---|---|---|---|
| 零依赖密码学 | SHA-256/512、HMAC、Ed25519 验签（RFC 向量 + [L]B 群阶自检） | v0.1 | ✅ 20 项 |
| .lic v3 原生验签 | 与 apelock 逐字节兼容（含多机绑定门禁） | v0.1 | ✅ 差分 |
| 同公式指纹 | Windows/Linux/macOS | v0.1 | ✅ 差分 |
| ABX v1 容器 | 完整性（清单 HMAC + 逐文件 sha256） | v0.1 | ✅ |
| **ABX v2 加密容器** | PRF 加密，ctx 与 APE-Asset 逐字节一致；OS CSPRNG；常量时间比较；多态 | v0.2 | ✅ 差分 |
| CLI | pack/verify/run/extract/info/fingerprint/license/doctor；v1/v2 自动分派 | v0.1/v0.2 | ✅ E2E |
| 受控运行 | 校验→反调试→临时目录提取→运行→覆写擦除 | v0.1 | ✅ E2E |
| CI | `apebox-build.yml` 三平台 cargo test + 差分 | v0.1 | ✅ |

### 2.7 质量与度量快照（2026-10-24）

- apelock：**173 个测试模块 / 全量约 2k 项**回归 × Python 3.8–3.15
  （8 解释器）全绿（各解释器按功能适配自动 skip；ruff 零告警）；27 个慢测 /
  146 个快速层；CI 矩阵 ubuntu+windows+macos × 3.8–3.15。
- apebox：**24 项** cargo 测试 + 全部跨语言差分（APE 容器 v1/v2、Ed25519、
  ctx/keystream 公式）全绿；三平台 CI。
- 密码学实现 5 份（Python license / Python packer / C / Rust / APE-Asset），
  相互差分 + RFC 官方向量；v1.3.1 曾由 apebox 对拍抓出 packer 加载器
  Ed25519 真 bug 并修复（回归测试锁定）。

## 三、已知边界（诚实版摘要）

1. C 运行时/apebox 均为**用户态**——不与内核壳（Virbox 类）正面竞争。
2. `--vm`：全集 Python 栈机慢 50–100×（纯计算子集已 C 化，实测约 4.3×）；仅 3.11–3.14 构建端；未经独立红队检验。
3. `--dyn`/`--anti-dump` 缩小明文窗口，非内存取证级不可提取。
4. Java/C# 是源码级，字节码/IL 层须叠加 ProGuard/R8/ConfuserEx。
5. 多机绑定/周期验权仅 `--rt py` 全支持（C 运行时暂单指纹、无周期验权）。
6. 预编译运行时矩阵由 CI Release 附件提供（非 pip 直装）；salt.bin 永不分发。
7. 商业支持/独立审计/生态案例为零（vs Virbox 的真实差距，见对标文档）。

## 四、路线图

### 近期（v1.4 / ApeBox v0.3）

| 项 | 内容 | 验收 |
|---|---|---|
| ~~ApeBox 解锁 .ape~~ | ✅ v1.5 已完成（v1/v2 兼容 + parity） | 差分 12 项全绿 |
| ~~函数保护清单~~ | ✅ v1.5 已完成（include/exclude/require） | 单测 19 项 |
| VM 全集 C 化（C-VM 覆盖） | `rt_vm_exec` **已实现**调用/属性/容器/全局/二元/比较/跳转/迭代/异常/闭包核心子集（opcode 经 opmap 解析，3.11–3.14 语义已适配）；**v1.11.63 补齐推导式与 try-finally**：`LOAD_FAST_AND_CLEAR`/`LOAD_FAST_CHECK`/`LIST_APPEND`/`SET_ADD`/`MAP_ADD`/`BUILD_SET`/`LIST_EXTEND`/`DICT_UPDATE`（PEP 709 把推导式内联进宿主函数，这类指令此前让含推导式的函数整体退回 Py-VM）。实测 17 种函数形态 C-VM 由 5 → 11 | 代码子集就绪；剩余缺口：STORE_ATTR/STORE_GLOBAL、FORMAT_VALUE/BUILD_STRING、UNPACK_SEQUENCE/EX、GET_LEN、RAISE_VARARGS、BEFORE_WITH/MAKE_FUNCTION 等；验收未达成：三向对拍(直接/Py-VM/C-VM) + 性能<5×（当前约 4.3×）；v1.11.26 已修 `_CVM_SET` 4 个 opcode 白名单不一致，v1.11.63 修 3.13+ opmap 伪指令（`LOAD_CLOSURE=258`）导致 `g_vm_cls[256]` 越界写 |
| VM 构建端扩展 | 3.11/3.14 opcode 编号漂移(opmap)+ LOAD_ATTR flag 位 / COMPARE_OP cmp 位移 / END_FOR / RESUME 已处理 | 矩阵回归（8 解释器）；个别 3.14 新增指令待补 |
| ~~Authenticode 签名+验证~~ | ✅ v1.11：`WinVerifyTrust` 真实验证 + signtool 包装（`apebox sign` / `verify-sign`） | 签名产物可验证 |
| Authenticode 自更新校验 | `apebox verify-self` 校验自身 PE 签名（防篡改守卫），自更新流程前置调用 | 待 cargo 编译 + Windows 签名环境验证 |
| ~~`lock` 糖衣命令~~ | ✅ v1.5 已完成 | 一条命令的推荐组合（rt c + license + strings + dyn strict + asset seed） | E2E 文档 |

### 中期（v1.5–v2.0）

| 项 | 内容 |
|---|---|
| ~~周期验权 C 化~~ | ✅ v1.5 以 check-on-use 快照实现（零线程） |
| ~~多机绑定 C 化~~ | ✅ v1.5（C 端 fp_in_csv + 实测双向） |
| Java/C# 跨文件重命名 | 符号表驱动的类名/方法名/字段名（对标 RFT） |
| ~~C# 多文件项目验证~~ | ✅ v1.5（csproj + dotnet build PASS） |
| 性能对标报告 | benchmarks 同机对测（加载/调用延迟/体积） |
| `apebox[runtimes]` | CI 产物发成 PyPI 子包 + `build-runtime --download` |
| AI 水印增强 | ✅ 扩频投票已落地；token 业务层水印示例仍挂起 |
| GUI 批量化 | 目录/RFT/打包流程进 GUI |

### 远期（v1.6 后状态）

- [挂起] VM 异常表模拟（try/except）——需在栈机内复刻 3.12+ 异常表语义，
  与「VM 全集 C 化」同批独立迭代
- [挂起·评估] dyn 真重加密：调用期间明文 code object 必然存在于内存，
  per-call 轮换的边际收益 < 条目协议改动风险；维持 strict 用后擦除 + 文档边界
- 信创/移动端评估（当前明确不做，见对标文档选型建议）
- [挂起·组织] 独立安全审计：需委托外部红队，非代码任务；
  现有差分体系（RFC 向量 + 5 份实现互拍）是内部替代

### 明确不做（诚实声明）

- 内核驱动/RASP（与 Virbox 品类差异，不追）
- Python 2.x / 3.15+（跟进由 CI 矩阵驱动）
- ECC/VMC 移植到 Java/C# 字节码层（交给 ProGuard/ConfuserEx 生态）
- Themida 级商业壳对抗

## 五、发布检查单（每次发版）

1. `python -m unittest discover -s tests`（3.8–3.14 共 8 个解释器；
   最少兜底组合：3.9/3.12/3.13）
2. `cd apebox && cargo test --release`
3. `python apebox/tools/parity_test.py`（跨语言差分，全部通过）
4. `ruff check apelock tests benchmarks`
5. 版本三处同步（pyproject / packer.VERSION / apebox Cargo）+ README 版本史
6. tag `v*` → release.yml + runtime-matrix.yml 自动出包
