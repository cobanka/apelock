# 三层叠加交付 + 客户指纹获取 + 升级路线（v1.11.0）

## 一、三层叠加交付

三层独立可叠加，密钥链路彼此隔离；按安全需求选一层或全部叠加。

```
┌──────────────────────────────────────────────────────────────┐
│  第一层：apelock lock --level L4（源码保护+授权）             │
│    输入: oec.py（源码）                                       │
│    输出: oec_locked.py（混淆+加密+许可证门禁）               │
├──────────────────────────────────────────────────────────────┤
│  第二层：apelock native --level L4（原生编译）               │
│    输入: 源码 + license_pub + bind_fp                        │
│    输出: oec_apelock.exe（免 Python 环境，双击运行）          │
│    或:   apelock package --format pyinstaller（备选）         │
├──────────────────────────────────────────────────────────────┤
│  第三层：apebox pack --encrypt --exe（交付容器）              │
│    输入: native exe + .ape 资源 + .lic                        │
│    输出: 单文件自解压 exe（容器加密+运行擦除）               │
└──────────────────────────────────────────────────────────────┘
```

### 完整命令序列

```bat
:: ===== 准备（一次性）=====
cd H:\work\Olfactometer
apelock genkeys -d build_keys
:: 客户机指纹获取（见第二节）
set FP=<客户指纹>

:: ===== 第一层：lock L4（源码保护+授权）=====
python -m apelock.cli lock src\oec.py ^
    -o build\oec_locked.py ^
    --level L4 ^
    --license build_keys\public.pem ^
    --product oec --expiry 2028-12-31 ^
    --bind %FP% ^
    --seed 1

:: ===== 第二层：native（原生编译）=====
python -m apelock.cli native build\oec_locked.py ^
    --level L4 ^
    --output-dir build\native --onefile ^
    --license build_keys\public.pem ^
    --product oec --expiry 2028-12-31 ^
    --bind %FP% ^
    --nuitka-arg=--plugin-enable=pyqt5 ^
    --windows-icon-from-ico=src\logo.ico ^
    --seed 1

:: ===== 第三层：apebox 容器（可选叠加）=====
cd build\native
copy ..\..\src\logo.ico .
:: .ape 资源（如有）
python -m apelock.cli assets pack ..\..\res -o models.ape ^
    --code-seed @..\app_seed.bin
:: 单 exe 容器
apebox pack . -o oec_final.abx --entry oec_apelock.exe ^
    --encrypt --bind %FP% --code-seed @..\app_seed.bin ^
    --exe oec_final.exe
:: 交付 oec_final.exe（或 oec_apelock.exe + .lic 二文件）
```

### 三层安全效果叠加

| 层 | 防护 | 被绕过的后果 |
|---|---|---|
| L1 lock（源码保护） | strings 加密 + RFT + 平坦化 + dyn strict + 函数名混淆 | 无保护交付时 PoC 70/70 全解；加后 Python 层无明文 |
| L2 native（机器码） | Nuitka 编译 → 机器码，无 .pyc | 跳过 lock 层的 patch 尝试失效（改的是机器码） |
| L3 apebox（容器） | ABX v2 加密 + 指纹绑定 + code_seed + 受控运行 + 擦除 | 跳过 native 层直接拆包 → 容器加密仍挡住 |

### 各层单独 vs 叠加效果

| 攻击 | 仅 L1 | L1+L2 | L1+L2+L3 |
|---|---|---|---|
| 静态读 .py | ✅ 无明文源码 | ✅（已是机器码） | ✅ |
| 离线还原 dyn/strings 载荷 | ⚠️ 仅提高成本：`--rt py` 两层可静态解出 code object；`--rt c` 的盐可从二进制恢复 | ⚠️ 同左 | ⚠️ 同左 |
| 函数替换/hook | ⚠️ 可绕过（预装 audit hook / 改明文门禁） | ✅（编译为 C，成本更高） | ✅ |
| 运行中 dump | ⚠️ 品类边界 | ⚠️ 同 | ⚠️ 同 |
| 无证拷贝到他机 | keybind 挡 | keybind 挡 | 容器+keybind 双挡 |
| 拆容器拿文件 | — | — | ✅ ABX 加密挡 |

> **静态机密性边界（v1.11.33 实测）**：`--rt c` 运行时必须持有盐；v1.11.33
> 起盐以 XOR 字节数组而非 ASCII hex 编进 `.pyd`（降低 `strings`/正则枚举
> 成本），但逆向仍可恢复——删掉随行 `salt.bin` 不改变这一点。`--rt py`
> 两层自绑定的骨架哈希可由产物重算；`--rt c` 存根的构建期自哈希基线也
> 只能抬高改造成本。因此 ApeLock 的加密层只能**提高逆向/改写成本**，
> 不提供“离线不可解密”的密码学保证。真正不随产物分发的机密只有
> `--outer-key` / `--outer-key-url`（以及逐机 `lic-wrap` 的 X），且它们
> 仍不防同机运行时读取。

## 二、获取客户指纹（三种方式）

输出格式：32 位十六进制（如 `2168b349b374ed34df033171e7effed9`）
三种方式输出**逐字节一致**（已交叉验证）。

| 方式 | 客户机条件 | 操作 |
|---|---|---|
| ① apelock | 已装 apelock（`pip install apelock`） | `python -c "from apelock.fingerprint import machine_fingerprint; print(machine_fingerprint())"` |
| **② get_fp.py** | 有 Python 即可 | 发 `get_fp.py`（protected/ 下有）→ `python get_fp.py` |
| **③ apebox** | 无任何要求 | 发 `apebox.exe` → `apebox fingerprint` |

**指纹公式**（三处一致，parity 差分锁定）：
```
fp = SHA256("Windows|主机名|架构|MAC地址")[:32 hex]
```
MAC 无效时省略该段。

### 指纹→许可证签发

```bat
:: 客户发来指纹后
python -m apelock.cli ops issue ^
    --key build_keys\private.pem ^
    --product oec ^
    --expiry 2027-12-31 ^
    --id OEC-CUST001 ^
    --bind <客户指纹> ^
    --lic-dir issued

:: 一张证绑多台（逗号分隔）
python -m apelock.cli ops issue ... --bind fp1,fp2,fp3

:: 1 年期 = 今天 + 365 天
:: 续期 = 同 ID 重签新 expiry
:: 吊销 = ops revoke --id OEC-CUST001 → revoke.txt → 下次构建 --revoke-file
```

### 离线激活（客户机无网络）

```bat
:: 客户机
python -m apelock.cli ops challenge
:: 输出: APE-CHG fp=<指纹> nonce=<一次性>

:: 供应商
python -m apelock.cli ops activate ^
    --key private.pem ^
    --challenge "APE-CHG fp=... nonce=..." ^
    --product oec --expiry 2027-12-31
```

## 三、后续需要完善的功能

### 高优先级（下一个迭代周期）

| # | 项 | 说明 | 估时 |
|---|---|---|---|
| 1 | ~~apebox 随 wheel 分发~~ ✅ v1.11.0 本地验证 | `package_apebox_wheel.py` 补 `__main__.py`（`python -m apelock_apebox fingerprint` 实测通过）+ 版本自动对齐 pyproject；CI 修复：runtime-matrix 新增 publish-runtimes-pypi（自产工件自发布），apebox-build 移除引用不存在工件的坏 job，release.yml 新增 apebox-companion-publish（发布+挂 Release）；真实 tag 触发待 H2 | 已验证 |
| 2 | **首 tag 打通发布链** | 三条 workflow（release/runtime-matrix/apebox-build）尚未真实触发；打 v1.11.0 tag 验证全链 | 半天 |
| 3 | ~~VM 异常表~~ ✅ v1.11.0（py 端） | vmenc 解析 co_exceptiontable → 槽位区间；vmrun unwind（depth 截断+lasti+target）+ PUSH_EXC_INFO/CHECK_EXC_MATCH/POP_EXCEPT/RERAISE/RAISE_VARARGS/DELETE_FAST；3.11/3.12/3.14 差分全绿 + E2E dyn strict 验证；顺带修复 NB_INPLACE_*（+=）缺失。余量：C 端 unwind、bare except 捕获 BaseException、except* 组 | 主体完成 |
| 4 | **VM 3.14 正式版跟进** | 3.14.0rc1 验证通过；正式版发布后更新 CI 矩阵确认 | 半天 |
| 5 | **SECURITY.md 发布渠道** | GitHub Security Advisory 已配置但未发布公钥/联系方式 | 半天 |

### 中优先级

| # | 项 | 说明 |
|---|---|---|
| 6 | ~~APE-Asset 增量更新~~ ✅ v1.11.0 | `assets delta`/`assets apply-delta` CLI + pack_delta/apply_delta API：指纹 diff、增量容器（manifest 记 base_build_id+removed）、基底不符拒绝合并、明文仅内存途经；ASSETS.md 六点五节 |
| 7 | **授权运营台 Web** | ops CLI → Web UI（发码/统计/吊销/续期，基于现有 sign/manifest） |
| 8 | **apebox[runtimes] PyPI 子包** | CI 产物发成独立 PyPI 包 + `runtime fetch --from-pypi` |
| 9 | **VM 性能剖析报告** | 公开对标报告（C-VM 2.2×/Py-VM 50-100×，对齐 Virbox 文档口径） |
| 10 | ~~错误码标准化~~ ✅ v1.11.0 | error_codes.py ExitCode(0-14) 落地到加载器 refuse/native 门禁/dynm 完整性拒绝/apebox CLI classify_exit；HMAC 完整性 4、反 hook 6、调试器 5、指纹 7、时间 8、VM 10、密钥 11、资源 12、dyn 13、VM 执行 14；端到端退出码测试护航 |
| 11 | **lock --level 文档** | L1-L4 详解 + Olfactometer 案例（本文第一节）融入 USAGE.md 主文档 |
| 12 | **Java/C# .lic 门禁** | Java/C# 交付物目前无许可证验签（仅 Python 有） |

### 低优先级 / 探索

| # | 项 | 说明 |
|---|---|---|
| 13 | 独立安全审计 | 委托红队（AUDIT_BRIEF.md 已就绪，等冻结范围+预算） |
| 14 | 生产案例积累 | CASE_STUDIES.md 规范已就绪，需真实客户 |
| 15 | ~~APE-Asset C 化~~ ✅ v1.11.0 | 新增 C `asset_chunk_unlock`（v2 分块 HMAC+keystream_range 全在 .pyd）；差分 200/200；Python 端 `_unlock_chunk` 自动走 C、legacy/无 .pyd 回退；bench gate 实测 C 快 ~3.5× |
| 16 | ~~国际化~~ ✅ v1.11.0（v1） | `--msg-lang en/zh`：加载器/native 全部门禁消息双语（退出码不变）；classify_error 中英双语模式（大小写不敏感）；周期验权与 CLI 提示仍中文（v2 范围） |
| 17 | ~~性能回归门禁 CI~~ ✅ v1.11.0 | `benchmarks/bench_gate.py`：correct.lock/vm.parity 硬门禁 + perf.vm_py(<500×)/vm_c(<10×)/asset_c(C≤3×Python) 软阈值（--soft 灰度）；ci.yml 新增 bench-gate job（ubuntu+3.12，含 build-runtime） |

### 明确不做（设计决策）

| 项 | 理由 |
|---|---|
| 内核驱动 / RASP | 用户态边界是自觉定位 |
| Android / iOS / 信创 | 品类边界，组合方案替代 |
| 云许可 SaaS | 供应商锁定与产品哲学冲突 |
| 加密狗硬件 | 同上 |
| .NET/Java/DEX 虚拟化 | 单语言哲学 + harden 接专业工具 |
| Python 2.x | EOL 多年 |

## 三b、v1.11.1 后继完善（改进项 1-8 已完成）

| # | 项 | 交付 |
|---|---|---|
| 1 | `apelock smoke` | 真启动产物判定：alive（窗口存活）/ exit（退出码断言），GUI 自动 offscreen；支持 --json |
| 2 | 一键交付回归 | `scripts/validate_delivery.py`：doctor→指纹→密钥→签发→L4→正向/冒烟→缺证/伪造/篡改→资源打包/增量（11 项） |
| 3 | native 文案打磨 | 缺证消息专用模板（`lic_missing_native`），英文不再出现 `(expected .lic)` 占位瑕疵 |
| 4 | watch 消息双语 | 周期验权 5 类消息接入 --msg-lang（许可证/产物被更换、过期、未生效、指纹变化、检查失败） |
| 5 | rt c + dyn | C 负责载荷/门禁、Python 调度 dyn（条目解密优先 C `dyn_unlock`）；cstub 注入 `_apRf/_apDk/_apCtx/_apKs/_apRt/_apGd`；修复 dyn+outer-key 上下文不一致（此前组合不可用） |
| 6 | Java/C# 许可证门禁 | `apelock licgate`：生成可编译门禁（完整 v3 解析 + 产品/时间/绑定/吊销门禁）；内嵌纯 BigInteger Ed25519（JRE 8 / 无 BouncyCastle 也能验签）；候选指纹集合匹配（v1.11.56 起默认忽略 `machine_fp.txt`/`APELOCK_FP` 覆盖，需 `--allow-fp-override` 显式开启）；退出码 3/7/8 |
| 7 | 块级资源增量 | v2 清单新增 `chunk_fps`/`chunk_size`；`assets delta` 只传变化块（伪文件 `#chunk:<name>:<idx>`），`apply-delta` 块级重建；v1/压缩文件诚实回退文件级 |
| 8 | native 软反调试 | 门禁源码注入 `_ap_anti_debug`（trace/profile + IsDebuggerPresent/DR0-3 + TracerPid），`--anti-debug` 在 native 路线可用 |

验证：295 测试 × 3.9/3.12 全绿；ruff 干净；OEC 全流程矩阵 11 项全过。

## 三c、v1.11.2 大工程项（改进项 9-11）

| # | 项 | 交付 |
|---|---|---|
| 9 | VM/dyn 覆盖扩展 | 嵌套函数（闭包）进入 dyn：包装编译保留 freevars + 定义点 `(lambda: v).__closure__[0]` 捕获真实 cell（nonlocal 写共享语义保持）+ `FunctionType(..., closure=cells)`；`vm-coverage` 重写为 `analyze_functions` 精确归属（C-VM/Py-VM/dyn-marshal/回退+原因）。OEC 实测 74 函数中 58 个受保护（78%） |
| 10a | 授权运营台 Web | WebUI 新增运营面板（issue/list/revoke/check）+ 端点 E2E 测试（issue→list 闭环） |
| 10b | 发布链路彩排 | `scripts/release_rehearsal.py`：workflow 依赖图/工件生产者/tag 守卫校验 + 本地 build wheel/sdist + wheel 内容 + 干净 venv 安装 + 入口/doctor/lock/smoke 实跑；CI 新增 release-rehearsal job |
| 11 | 审计与案例 | `scripts/audit_evidence.py` 可复现证据包（门禁 6 项矩阵/篡改/覆盖率/性能/密钥卫生 + sha256 链式清单）；AUDIT_BRIEF 增证据包章节；CASE_STUDIES 填入匿名化实测案例 |

验证：证据包 6/6 门禁 + 2/2 篡改；发布彩排静态 2/2 + 构建安装 7/7；
全量测试与 bench gate 见回归记录。

## 三d、v1.11.3 优化项

| 项 | 交付 |
|---|---|
| VM 闭包支持 | vmenc 编码 deref 池（cellvars+freevars 置换，localsplus 索引重映射）；vmrun 新增 LOAD_DEREF/STORE_DEREF/LOAD_CLOSURE/MAKE_CELL/COPY_FREE_VARS + cells 预置；dyn `_apVmCall` 注入定义点捕获的 cells；含 cell 的函数强制 py target |
| C-VM INPLACE | **修复真实兼容性缺陷**：`+=` 等函数此前被判为 C-VM 却在 C 运行时拒绝；C 端补齐 NB_INPLACE_*（13-25），bench workload 改用 `+=` 后 C-VM 3.54× native 且 parity 通过 |
| smoke 增强 | `--wait-output REGEX`（stdout 命中即成功）；`--smoke SEC` 构建后冒烟（pack/lock/native；存活或 rc=0 通过，失败即构建失败） |
| JSON 错误模式 | `APELOCK_ERROR_JSON=1` 时未捕获异常输出标准 `error_json`（code/code_name/message）并按分类码退出，便于 CI 解析 |
| WebUI 增强 | 构建面板安全等级预设（L1-L4）；新增产物冒烟面板与 `/api/smoke` 端点 |

## 三e、v1.11.4 持续优化

| 项 | 交付 |
|---|---|
| 生成器/async 进入 dyn | 取消 AST 层整函数跳过，按 co_flags 走 dyn marshal（调用时解密；迭代/`send`/await 由真实解释器执行）；覆盖分析标注原因 |
| C-VM 闭包 | cells 经 `globals['__ap_vm_cells__']` 传入 C 解释器；C 端实现 LOAD_DEREF/STORE_DEREF/LOAD_CLOSURE/MAKE_CELL/COPY_FREE_VARS；闭包函数可命中 C-VM（此前强制 py） |
| apebox 压缩资源 | 纯 Rust zlib/deflate inflate（RFC 1950/1951，stored/fixed/dynamic + Adler-32），`comp=true` 容器现在可被 apebox 解锁 |
| Tag 发布本地干跑 | `scripts/tag_release.py`：apelock wheel/sdist + apebox 伴随 wheel + apebox-runtimes wheel，三个干净 venv 安装验证，产出 RELEASE_CHECKLIST.md + SHA256SUMS（真实上传待 tag） |
| CLI 双语 | `APELOCK_LANG=en`：构建摘要/验证/清单/许可证/冒烟/交付提示英文（help 与长诊断仍中文） |

未完成（外部条件）：真实 tag 推送与 PyPI 发布需凭证；3.14 正式版本地仅有 rc1（CI 矩阵已含 3.14 实验腿）。

## 三f、v1.11.5 大工程项收尾

| 项 | 交付 |
|---|---|
| VM 生成器帧挂起 | `_vm_exec` 重构为可挂起协程 `_vm_run`；`YIELD_VALUE` yield/send 语义；`_vm_gen` 包装（`__next__/send/throw/close`）；vmenc 去掉生成器入口 `RETURN_GENERATOR/POP_TOP`、支持 `CALL_INTRINSIC_1`（STOPITERATION_ERROR）；生成器入口强制 py（C 无帧挂起） |
| C 端异常 unwind | 异常表经 `globals['__ap_vm_exc__']` 传入（C 端持强引用，修复嵌套 VM 调用悬垂）；C 实现 PUSH_EXC_INFO/CHECK_EXC_MATCH/POP_EXCEPT/RERAISE + depth 恢复/lasti；用户级操作错误改走 unwind 分发；`DELETE_FAST` 补入 C-VM |
| 跨版本修复 | 3.12 NOP/COPY/SWAP 编号与硬编码不符（NOP=9 被当 COPY 执行 → 段错误）：改为 opmap 运行期解析 + 分类查表；3.13+ COMPARE_OP 索引位移 5 修正（Python/C 双端）；生成器/异常函数 C-VM 性能回归修复（热循环不再 getenv） |
| 发布 Runbook | docs/RELEASE_RUNBOOK.md：tag/PyPI 前置条件、CI 产物映射、发布后核对与回滚；当前环境无 gh/Token、3.14 正式版未发布（rc1 已全量 320 测试通过） |

回归：320 测试 × 3.9 / 3.12 / 3.14.0rc1 全绿；ruff 干净；bench gate 通过
（C-VM 4.25× native，异常表函数仍 <5× 门限）。

## 三g、v1.11.6 资源防护深化（P0-P2）

| 级 | 项 | 交付 |
|---|---|---|
| P0.1 | 流式访问 | `AssetBundle.stream(name)` 逐块产出明文；`open_stream(name)` 类文件对象（io.BufferedReader）；`verify_all(streaming=True)` 逐块校验不拼接 |
| P0.2 | 块级独立压缩 | `--chunk-compress`：每块独立 zlib（cflags 标记），随机访问与压缩兼得；chunk_comp 文件参与块级增量 |
| P0.3 | 视频帧水印 | `aiwm.embed_frames/detect_frames`（every=N 采样嵌入）；CLI `assets watermark` |
| P1.4 | 打包一体化 | `native --assets x.ape`：自动 `--include-data-files` 打入单文件 |
| P1.5 | 快速校验 | `assets verify --fast --samples N`：采样块 HMAC 不解压（秒级确认） |
| P1.6 | Rust 对齐 | apebox read_chunk 结构体重构留待后续 PR（当前 read/verify_all 已可用） |
| P1.7 | 安全临时文件 | Unix memfd/O_TMPFILE 优先；Windows 命名管道 DELETE_ON_CLOSE；回退 mkstemp+擦除 |
| P2.8 | 模型 shim | `apelock/asset_shim.py`：load_numpy/load_numpy_stream/onnx_session/load_torch/video_frames |
| P2.9 | GPU 直解 | `asset_shim.load_cuda`（可选 cupy） |
| P2.10 | 访问审计 | `APELOCK_AUDIT=path` 启用 JSON 行审计日志（read/chunk 记录 build_id/name/ts） |

## 三h、v1.11.7 对标补齐

| # | 项 | 交付 |
|---|---|---|
| 1 | **Mix String** | `--mix-str`：字符串常量拆散为多段 XOR 编码 bytes 内联表达式（NodeTransformer 全覆盖）；marshal/strings 工具无明文残留；优先于 `--strings` |
| 2 | **Runtime PyPI** | tag_release.py 含 apebox_runtimes wheel；runtime-matrix.yml publish-runtimes-pypi job 带 tag 守卫（打 tag 即发） |

## 三i、v1.11.8 对标补齐

| # | 项 | 交付 |
|---|---|---|
| 3 | **Plugin 系统** | `apelock.json` 加 `plugins` 列表；`apelock/plugins.py` AST pre/post hook（transform(tree, ctx) 接口，options 透传，fail-closed） |
| 4 | **BCC Mode 原型** | `apelock/bcc.py`：函数提取（白名单无装饰器/同步/非闭包）→ Nuitka `--module` 编译 .pyd/.so + stub 生成（`bcc_extract/bcc_stub/bcc_compile`） |
| 5 | **License Server** | `apelock/licserver.py` + `licclient.py`：stdlib HTTP REST（issue/validate），Ed25519 签发，零第三方依赖 |

## 三j、v1.11.9 对标补齐

| # | 项 | 交付 |
|---|---|---|
| 1 | **BCC 管线集成** | `--bcc-functions` CLI + `_remove_bcc_functions`（AST 移除）+ `_compile_payload` BCC 分支（提取→Nuitka --module→.pyd+stub） |
| 2 | **JIT 标记** | `--jit` CLI + `Options.jit`：**仅兼容占位**（v1.11.18 起构建时明确告警"未实现"，见三t）；性能/不可逆需求用 `--bcc-functions` 或 `--vm` |
| 3 | **bind-data / bind-file** | `--bind-data PATH`：文件内容 SHA256 参与密钥派生；加载器 ctx 包含 `b'|binddata|' + SHA256(file)` |
| 4 | **obf-mode 粒度** | `--obf-mode fast/default/strong`：PRF 轮数 1/2/4；v1.11.18 起新增 `arith`（AST 级整数常量混淆，见三u） |
| 5 | **BCC 性能验证** | BCC 编译的 .pyd 以 Nuitka 原生速度运行（≈native） |

## 三k、v1.11.10 优化

| # | 项 | 交付 |
|---|---|---|
| 1 | **VM 覆盖扩展** | 新增 UNPACK_SEQUENCE / BUILD_CONST_KEY_MAP / LOAD_NAME / DICT_UPDATE / LIST_EXTEND / EXTENDED_ARG（6 个）；LOAD_FAST_AND_CLEAR（PEP 709 推导式变量保存/恢复）在 v1.11.18 完成差分修复后启用（见三s）。OEC 覆盖率 66→64 受保护 +34 Py-VM（回退 30→24） |
| 2 | **BCC .pyd 完整性** | bcc_stub 加 pyd_sha256 参数：stub 加载时校验模块文件 SHA256（防替换） |
| 3 | **rt c bind-data** | C 端读 bind_data_path 文件 SHA256 参与每层 real_key 派生（与 Python 端 `b'|binddata|'` 对偶）；空路径跳过；E2E 正确/错误/缺失三场景验证 |
| 4 | **Mix String 缓存** | 产物内 `_apMixC.setdefault(slot, decode_expr)`：首次解、后续 O(1) 直取 |
| 5 | **verify_fast report** | `report=True` 返回每文件详情（块数/大小） |

## 三o、v1.11.14 BCC 管线全自动

`pack --bcc-functions hot_path,compute` 一条命令完成：

| 环节 | 交付 |
|---|---|
| extract | `bcc_extract`：模块级函数（无装饰器/生成器/async/闭包自由变量）；类方法不支持（self 语义），不提取→报错 |
| compile | `bcc_compile`：Nuitka `--module` → `.pyd`/`.so`；run_proc 退出码检查；中间 `*_bcc.py` 源码即删（防泄露）；产物用 EXTENSION_SUFFIXES 搜索 |
| stub | `bcc_emit_stubs`：合并写 `_apelock_bcc.py`；完整性校验定位真实 .pyd（Nuitka 模块 `__file__`/`spec.origin` 保真指向 .py，不可直接用） |
| 载荷 | `Options.bcc_build`（pack 编译成功后置位）：AST 移除函数定义 + 注入 `from _apelock_bcc import ...`；提取失败 ValueError 拒绝静默回退为 Python 字节码 |
| 失败路径 | Nuitka 缺失/编译失败/不可提取 → 报错退出 rc=1；篡改 .pyd → 运行时 integrity check failed；删 .pyd → ModuleNotFoundError（载荷内无该函数字节码） |
| JIT | `--jit` 保留为兼容占位；v1.11.18 起构建时告警"未实现"且 help 文本不再宣称 BCC 别名； |

## 三p、v1.11.15 授权信封（lic-wrap）——编译后的一机一码

**痛点**：机器绑定要求构建前拿到目标机指纹（"先取指纹再编译"不科学）。

```
构建（一次）: X = SHA256(salt ‖ "|apelock-licwrap|") 进载荷密钥派生；X 不进产物
签发（逐机）: ops issue --bind FP --salt salt.bin
              → wrap = b64( X ⊕ keystream(SHA256("apelock.wrap|"+FP)) ) 写入 .lic
运行（每机）: 本机 FP 派生 KEK → 拆信封 → X 参与解密；FP 错 = 解密失败（加密级）
```

| 组件 | 交付 |
|---|---|
| license.py | `lic_wrap_secret/lic_wrap_encode/lic_wrap_decode`；`sign_license(wrap=)` 输出未签名 wrap= 行（正确性由载荷 HMAC/GCM 自校验，无需签名覆盖） |
| packer.py | `build_loader(lic_wrap=)`：许可证门禁后解信封 → `_ap_lwx` 追加进 ctx（`\|licwrap\|`）；双语消息 lic_wrap_missing/bad |
| rt.py | `derive_layer_keys(lic_wrap=X)`；`build_cstub(lic_wrap=)` → cfg["lic_wrap"] |
| apelockrt.c | lic 结构 wrap 字段；rt_run 解信封（SHA256 KEK+keystream 与 Python 逐字节对偶）→ real_key 追加 `\|licwrap\|`；已重建 3.9/3.12 二进制 |
| CLI | pack `--lic-wrap`；lock L4 `--bind` 改可选（缺省=授权信封模式 + 操作指引）；ops issue `--salt`；deliver 无 `--bind` 时自动 lic-wrap + 尾部逐机签发指引 |
| 验证 | rt py/rt c：正确 lic 跑通 / 无 lic rc=3 / 篡改 wrap rc=4 / 他人 lic rc=7 / 无 wrap lic rc=3；deliver e2e 冒烟通过 |

## 三m、v1.11.13 产品服务化（5-7 项）

| # | 项 | 交付 |
|---|---|---|
| 5 | **高层 Python API** | `apelock.project()` 上下文管理器：license/assets/build/verify/pack_assets 链式调用；license_pub=None 自动 genkeys+签发 |
| 6 | **renew 自助续期** | `apelock/renew.py` + CLI：读当前 .lic → 提交 License Server 验证 → 原子替换新 .lic（.bak 备份）；`__init__.renew_license` 导出 |
| 7 | **5 分钟教程** | `docs/TUTORIAL_5MIN.md`：决策树（30 秒选方案）+ deliver 走完真实交付 + 高层 API 示例 + FAQ |

## 四、发版检查单

```
□ cd H:\work\apelock\apelock
□ python -m unittest discover -s tests          # 248 项 × 3.9/3.12
□ cd apebox && cargo test --release             # 24 项
□ python apebox/tools/parity_test.py            # 12 项差分
□ ruff check apelock tests benchmarks scripts
□ 版本三处同步（pyproject / packer.VERSION / apebox Cargo.toml）
□ 更新 README 版本史
□ git tag v1.x.x && git push --tags
□ 确认 release.yml / runtime-matrix.yml / apebox-build.yml 触发
```

## 三q、v1.11.16 MCU/K230 落地（CanMV MicroPython 目标）

| # | 项 | 交付 |
|---|---|---|
| 1 | **源码级混淆 + 加密交付** | `apelock mcu lock`：docstring 剥离 + 局部重命名 + 平坦化 + 字符串加密（µPy 解码器模板 uhashlib/binascii）→ zlib → PRF 多层加密（复用 pack_payload 格式） |
| 2 | **MCU 运行端** | `mcu/apelock_mcu.py`：纯 MicroPython 子集（零第三方依赖）；fp=SHA256(machine.unique_id())[:32]；Ed25519 纯 RFC 8032 验签（RFC 向量通过）；授权信封拆封（与桌面 lic-wrap 逐字节对偶）；载荷解密；APEASSET1 v1 资产读取 |
| 3 | **固件级 C 加速** | `mcu/k230_firmware/`：extract_crypto.py 从 apelockrt.c 抽取纯 C 加密层（836 行 49 函数，无 Python.h）→ modapelockfw.c（µPy 用户 C 模块：sha256/hmac/prf/ed25519_verify/lic_verify/unwrap）+ micropython.cmake + host MSVC 对拍验证（sha256/hmac/lic_verify 与 Python 逐字节一致） |
| CLI | mcu lock/issue/assets | lock（--uid --license --keys-dir）；issue（按 uid 签发含信封 .lic）；assets（APEASSET1 绑 uid） |
| 验证 | host 全场景 | 正确 uid 运行 / 错 uid 拒绝 / 缺 lic 拒绝 / 载荷篡改拒绝 / 产物无明文 / 资产绑定往返（tests/test_v11116.py 14 项） |
| 文档 | docs/MCU_K230.md | 保护模型 + 对应关系表 + 诚实边界（字节码层不适用/真机未验证/根防线在 Secure Boot） |

## 三r、v1.11.16 ESP32 兼容确认

| 项 | 交付 |
|---|---|
| 按块 XOR 解密 | `apelock_mcu.prf_xor`（32B 步进 O(1) 密钥流内存）替代整段 keystream——ESP32 520KB RAM 解大资产的关键修复；boot/asset_read 已切换 |
| 16B uid | ESP32 eFuse MAC 16B 全链路验证（fp/签发/loader 验收） |
| 大资产 | 512KB（超 ESP32 RAM 量级）按块 XOR 往返一致测试 |
| 文档 | docs/MCU_ESP32.md（差异矩阵/mpy-cross march/natmod/Secure Boot v2/内存预算/诚实边界） |

## 三s、v1.11.18 VM 正确性收口（1–7 项审计）

| 项 | 交付 |
|---|---|
| oparg 编解码按版本精确化 | 3.11–3.14 实测校准：`LOAD_GLOBAL` 全版本 `(idx<<1)\|flag`；`LOAD_ATTR` 3.11 裸索引、3.12+ `(idx<<1)\|flag`；`STORE_ATTR`/`DELETE_ATTR`/`STORE_GLOBAL`/`LOAD_NAME`/`STORE_NAME`/`IMPORT_NAME`/`IMPORT_FROM` 全版本裸索引；`COMPARE_OP` 3.11 裸索引、3.12 `>>4`、3.13+ `>>5`（Py-VM 与 C-VM 同步） |
| 局部变量池置换补漏 | `LOAD_FAST_CHECK` 原先未参与 varnames 置换 → 推导式函数返回错值（静默）；已并入 `_IDX_VARS` |
| LOAD_FAST_AND_CLEAR 启用 | PEP 709 推导式内联（3.12+）变量保存/清空/恢复；配合修正 `LIST_APPEND`/`MAP_ADD`/`SET_ADD` 求值顺序与新增 `BUILD_SET`，8 组影子变量用例在 3.12/3.14 全通过 |
| fuzz 门禁加严 | `test_vm_fuzz` 除异常外新增 `value_fail == 0` 断言（原测试只看异常，掩盖了错值）；新增 `TestVMComprehension` 锁死推导式恢复语义 |
| 审计结论 | BCC .pyd SHA256 校验、rt C bind-data、Mix String 缓存、verify 语法前置、cli_pkg 拆分、Docker/CI 均已落地（详见各项注释与测试） |

## 三t、v1.11.18 桌面端 P0：`--obf-code 2` 属性链 + `--jit` 诚实化

| 项 | 交付 |
|---|---|
| **属性链改写** | `apelock/attrcrypt.py`（`AttributeObfuscator` / `apply_attribute_obfuscation`）：`obj.attr` → `_ap_get(obj, _dec("密文"))`；赋值 → `_ap_set(v, obj, name)`（RHS 先求值）；`+=` 等 → `_ap_aug_t(op, obj, name, lambda: v)`（严格 get→RHS→set）；`del` → `_ap_del` |
| **属性名加密** | XOR + Base64，密钥由构建 seed（`--keybind` 时再加机器指纹）派生；解码器与 `--strings` 同源但独立注入，`--obf-code 2` 不依赖 `--strings` |
| **辅助符号** | 辅助函数名 + `builtins`/`operator` 导入别名全部随机；避免同名遮蔽 |
| **跳过规则（保语义）** | `__*`/dunder、注解、match/case 模式、`AnnAssign` 属性目标、多目标赋值、`for`/`with` 目标；类体/`yield`/`await`/海象/零参 `super()` 的增量赋值退化为直接取值版本 |
| **管线位置** | `core._compile_payload` 在重命名/平坦化/插件之后、字符串加密与 dyn 提取之前；`native.prepare_native_source` 同步接入（Nuitka 路线） |
| **互斥/语言** | `--rft-only` 互斥（无运行时解码器，CLI 与 API 双拒绝）；Java/C# 由 `_check_clike_options`/`_python_only_flags` 拒绝 |
| **报告** | `Result.n_attrs`（属性改写数）；CLI 输出 `属性×N`；`--trace` 增加 `trace.attr ... rewritten/skipped-*` 行 |
| **JIT 诚实化** | `--jit` 仍接受但构建时告警"尚未实现"（`Result.warnings` + CLI；`dir` 批次去重）；help 文本删除"BCC 别名"；`--rft-only --jit` 拒绝；native/package 同步告警 |
| **其他入口** | GUI `build_options(..., obf_code=1)`；`lock` 透传 `--obf-code`；`--obf-code` 仅接受 0/1/2（默认 1 = 原行为） |
| **回归** | `tests/test_v11119.py` 29 项：Load/Store/AugAssign/Delete、property/`__slots__`、注解、match、类体/walrus/yield/await/super、组合变换（strings/mix-str/rename/flatten/dyn/assert-call）、`--rt c`、`--keybind`、CLI pack/dir、rft-only 互斥、JIT 告警 |
| **验证** | 3.12 全量 423 项 OK（skip=20）、fuzz `py_ok=94/0/0`、C-VM 4.78×；3.9 全量 423 项 OK（skip=43）；3.13/3.14 新套件 29 项 OK（skip=1，3.14 全量仅 `test_v11115` 因缺 cryptography 的环境性 Error） |

## 三u、v1.11.18 桌面端 P1/P2：arith + wrap-mode + runtime-patch + 授权运营收尾

| 项 | 交付 |
|---|---|
| **`--obf-mode arith`（AST 级）** | `apelock/arith.py`（`ArithmeticObfuscator` / `apply_arithmetic_obfuscation`）：整数常量 → `_D(索引)`，`(a,b,op)` 编码表在运行时用 `a^b` / `a+b` / `a-b` 还原；marshal 中不再有明文整数 |
| **常量身份** | 同值复用同一索引并缓存解码结果；对 `is`/`is not` 操作数表达式里出现的整数值做**全模块值级排除**，避免 `x = 1000; x is 1000` 从 True 变 False |
| **跳过规则（保语义）** | bool/None/float/complex/bytes/str、`abs<2` 小整数、注解、PEP 695 `type` 别名、match/case 模式 |
| **管线位置** | `core._compile_payload` 在属性改写之后、字符串加密/dyn 提取之前；`native.prepare_native_source` 同步接入；`obf_mode=arith` 固定 PRF 2 轮 |
| **`--wrap-mode`** | `packer.build_trace_sanitizer_source`：安装 `sys.excepthook` + `threading.excepthook`，清理 `linecache`，删除加载器路径与 `<apelock-*>` 帧，把 `<apelock>` 用户帧显示为 `<protected>`；`packer.build_loader` 与 `rt.build_cstub` 均接入（`--rt py` / `--rt c`） |
| **wrap 边界** | 仅显示层净化，**不是 anti-debug**；不阻止调试器附着/读内存；`--rft-only` / native / Java / C# 拒绝 |
| **`--runtime-patch FILE`** | `apelock/runtimepatch.py`：构建期读入 + `compile` 语法校验 + 以字面量内嵌；载荷启动时在 dyn 运行时之后、用户代码之前 `exec(compile(..., '<apelock-patch>', 'exec'), globals())`，可包装 `_apDyn/_apDynA/_apUnlock/_apDk/_apKs/_apRf/_apGd/_apCtx` |
| **patch 边界** | 构建期可信代码（原样执行，不额外签名/加密）；无 dyn 时照常执行；`--rft-only` / native / Java / C# 拒绝 |
| **冲突/语言矩阵** | `_RFT_ONLY_FORBIDDEN` 增加 arith/wrap/runtime-patch；`core.obfuscate_source` 的 rft-only 分支与 `native.prepare_native_source` 增加 API 级守卫；Java/C# 由 `_check_clike_options`/`_python_only_flags` 拒绝；`native` 由 `_reject_native_options` / `_collect_gate_flags` 拒绝 |
| **CLI / 报告** | `--obf-mode {fast,default,strong,arith}`、`--wrap-mode`、`--runtime-patch FILE`；`Result.n_arith`，CLI 输出 `算术×N`；`lock` 透传；`pack --help` 明确各选项边界 |
| **licserver** | 新增 `apelock licserver --key --pubkey --port --product [--salt]`；`/api/issue`、`/api/validate`（可选 `bind`）、`/api/renew`；服务端持盐时按目标机指纹自动嵌入 `wrap=` |
| **续期语义** | `/api/renew` 先验旧证签名，保留 product/license_id/machine_fp/not_before/features；过期证给 30 天宽限，超期拒绝；`renew.py` 优先 `/api/renew`，旧服务端 404 时回退 `/api/issue` |
| **ops 收尾** | `--salt` 无 `--bind` 明确报错；许可证文件名毫秒级防覆盖；`ops list` 增加"信封"列；`ops check` 默认做许可证自洽检查，`--current` 才比对当前机器；`ops activate` 支持 `--salt/--features/--not-before` 并修复 legacy 指纹路径；顺手清理文件句柄 ResourceWarning |
| **回归** | `tests/test_v11120.py` 53 项：arith 单元（改写/身份/注解/match/type alias/编码表）、组合变换与 `--rt c`、wrap 栈净化（单线程/线程/C 运行时）、runtime-patch（无 dyn / 包装 `_apDyn` / 语法与文件错误）、licserver issue/validate/renew/wrap、renew 客户端、ops 全路径、CLI/语言冲突 |
| **验证** | 3.9 全量 476 OK（skip=45）、3.12 全量 476 OK（skip=20）、fuzz `py_ok=94/0/0`、C-VM ≈4× native；3.10/3.11/3.13/3.14 新套件 53 OK（skip=14/14/13/13）；ruff 仅既有 `apelock/mcu.py` F401 |

## 三u、v1.11.27 C 运行时签名 + C 级反 hook（PTracer 审计缺口）

| 项 | 交付 |
|---|---|
| **运行时签名** | `apelock/rtsig.py`：`build-runtime --key private.pem` 写 `<binary>.sig`（magic + sha256 + Ed25519）与 `apelockrt.pub`；`verify/sign_runtime_dir` 支持多 ABI 目录 |
| **存根验签（缺口 1）** | `pack --rt c` 自动读取运行时信任根，把公钥 + 各 ABI SHA-256 内嵌进存根；存根在 `import apelockrt` **之前**校验摘要与 Ed25519，篡改/替换/删 `.sig` 均 `exit 4`；未签名存量运行时零变化 |
| **runtime-pack** | 复制 `.sig`/`apelockrt.pub`，对选中的每个二进制验签；只有 `.sig` 没有 `.pub` 直接拒绝；manifest 记录 `signed` |
| **C 级反调试（缺口 2）** | `--private` 时 C 运行时在解密前调用 `c_selfcheck()`：Windows `CheckRemoteDebuggerPresent` + `kernel32` 关键 API 入口字节（`E9/EB`、`FF25`、`mov rax+jmp`、`push/ret`、`int3`）；POSIX `LD_PRELOAD`/`LD_AUDIT`/`DYLD_INSERT_LIBRARIES` + `dladdr` 校验 `malloc`/`memcpy`/`open`/`PyRun_String` 等归属 libc/python |
| **可探测性** | `apelockrt._selfcheck()` 返回 0/5/6（干净/调试器/C 级 hook），供 doctor 与 CI 使用；Linux 上 `LD_PRELOAD=/nonexistent` 实测返回 6 |
| **BCC 扩大覆盖（缺口 4）** | `--bcc-functions auto` / `*`：`bcc_auto_functions()` 复用 extract 判定，自动选择所有可提取函数（排除类方法/装饰器/生成器/async/闭包自由变量） |
| **CI 修复** | `scripts/fuzz/apelock_salt.h` 从 `.gitignore` 移除并入库，全新 clone 的 `vm-asan` job 不再缺头文件 |
| **遗留基础设施** | `run_fuzz.py` 修复 POSIX `-I-I` 双前缀（vm harness 找不到 `Python.h`）；CPython libFuzzer 关闭 LSan；libFuzzer 演化语料写临时目录；`Dockerfile.legacy` 补 `ARG PY_VER`（原 `--build-arg` 被忽略）；新增 `.dockerignore` 排除 `apebox/target`（上下文 277MB→14MB） |
| **本地实测** | WSL clang 14：crypto/vm libFuzzer+ASAN 无崩溃；Docker 本机引擎：`LEGACY-3.6-OK` / `LEGACY-3.7-OK`（`docker run` 分别输出 Python 3.6.15 / 3.7.17） |
| **回归** | `tests/test_v11127.py` 21 项：签名/篡改/缺签名/替换、runtime-pack 复制与拒绝、存根验签 exit 4、BCC auto、C 源码检查、`_selfcheck` 干净/`LD_PRELOAD` 检出、遗留基础设施 5 项；版本统一 1.11.27 |

## 三v、v1.11.28 K230 量产加固（P0–P2 软件项）

| # | 交付 |
|---|---|
| **每机载荷密钥** | `license.lic_wrap_secret_for_uid(salt, uid)` = `HMAC-SHA256(X, "|per-device|"‖uid)`；`mcu lock/issue --per-device-key` 同开关。一台正版机拆出的 X_i 不能解密其他设备的载荷 |
| **批量构建** | `mcu lock-batch SRC --csv factory.csv -o DIR`：混淆一次；默认共享载荷 + `DIR/lics/<serial>.lic`；`--per-device-key` 时逐机目录 `DIR/<serial>/` |
| **批量签发** | `mcu issue --batch-csv CSV --key private.pem`：CSV 列 `uid,serial`；uid/serial 查重、`--id-prefix`、`--force` |
| **设备端吊销** | `check_license(revoked_ids=)`；`boot/boot_project(revoke_file=)`：每行一个 license_id，`#` 注释，`*` 全吊销；显式给出文件缺失 = fail-closed |
| **可信时间** | `require_trusted_time=True` + `time_trusted=`；默认启发式（≥2020-01-01），无 RTC/NTP 时拒绝而非静默放行 |
| **许可证水印** | 验权成功写入 `LICENSE_ID`/`LICENSE_FP`/`LICENSE_FIELDS`/`watermark()`，便于日志/输出/资产溯源 |
| **资产密钥包装** | `mcu assets --asset-key-file`（outer_key）+ `mcu asset-key --wrap-fp`；设备端 `asset_key()`/`asset_read(..., outer_key=)`/`asset_unpack(..., outer_key=)`；共享密文 + 每机密钥信封 |
| **固件策略** | `modapelockfw.c` 增加 `policy()` 与 `APELOCK_POLICY_PUBKEY/PRODUCT/LIC/REQUIRE_LIC` 宏；loader 固件策略优先，SD 脚本只能加强不能削弱 |
| **文档** | 新增 `docs/K230_HARDENING.md`：威胁模型、量产三模式、每机密钥/批量/吊销/水印/资产密钥/固件策略、Secure Boot/flash 加密/关 REPL/JTAG/HSM/防回滚/签名 OTA/外置 SE、产线检查单、残余风险 |
| **回归** | `tests/test_v11128.py` 18 项：每机密钥跨机拒绝、批量签发/查重、批量构建（共享+逐机）、吊销/可信时间/水印、固件策略覆盖（含脚本不能削弱固件策略）、资产 outer_key/信封、版本号；3.12/3.9 全量 + ruff |
