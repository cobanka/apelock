# Java/C# 字节码级保护架构 spike（P3，v1.11.81）

> **结论（Go/No-Go）：No-Go 自研产品化；保留实验原型，生产继续走
> 「源码层混淆 + 外接专业加固」组合。** 原型代码存在是为了证明判断有依据，
> 不是为了让我们对外说「已实现 DS/BCE」。

## 1. 原型范围与复现

`apelock/ds_java.py` 实现了一个可运行的 Java DS 原型：

```bash
# 本机实测 JDK 8；有 javac/jar/java 即可，不需要第三方库
javac -d . demo/App.java
jar cfe plain.jar demo.App demo/App.class

apelock ds pack plain.jar -o protected.jar --show-secret   # 记下输出 secret
APELOCK_DS_KEY=<上一步 secret> java -jar protected.jar

python -m unittest tests.test_v1181_p3_java_ds -v
```

构建结果：`.class` 被替换为 `.class.ape`（HMAC-CTR + HMAC tag），
jar 内注入 `apelock.ds.Loader`，在 `defineClass` 前解密。环境变量名固定写进
loader；改密钥不需要重打包。原 jar 的签名文件（`*.SF/*.RSA/*.DSA`）被明确
剔除——重打包必然使签名失效。

**实测样本**（本机 JDK 8、单 class hello、5 次取均值，仅用于判断量级）：

| 产物 | 平均冷启动 |
|---|---|
| 原 jar | ~149 ms |
| 加密 jar | ~221 ms |

约 +72 ms / +48%（相对 CPU 进程启动），主要由 JVM 启动与 loader 额外类
加载构成；不是业务函数级性能基准，换环境需重测。

## 2. 威胁模型与绕过路径（memorandum）

| 攻击路径 | 原型表现 | 结论 |
|---|---|---|
| 静态 `javap` / 反编译 jar | 看不到明文 class，只看到 blob 与 loader | 提高静态成本 |
| 直接拷贝 jar 到另一台机 | 没有正确密钥则认证失败 | 有绑定效果 |
| 读取进程环境 / shell 历史拿密钥 | `APELOCK_DS_KEY` 可直接读出，离线解密全部 class | **完全绕过** |
| JVM TI / Attach Agent / jcmd dump | 在 `defineClass` 后拿到完整明文 class | **完全绕过** |
| 替换或 patch `apelock.ds.Loader` | jar 无签名校验，可自写 loader 输出明文 | **完全绕过** |
| 运行期内存扫描 | 明文窗口虽短但确实存在 | 无法消除 |

`tests/test_v1181_p3_java_ds.py` 里的 `test_pack_run_and_bypass_demo` 用
「读环境变量 + Python `decrypt_class`」复现了第 3 条绕过，证据可复现，
不是推测。

**兼容性**：签名 jar（需重签）、JPMS module-info、Sealed package、
Spring 动态代理/CGLIB、JNI、热部署、调试器场景都要单独验；原型只保证
「简单 Main-Class jar」一条路径。Java 9+ 的强封装与自定义 ClassLoader
委托顺序会进一步增加维护面。

## 3. .NET 侧评估（IL 织入）

| 选项 | 边际收益 | 风险 | 判断 |
|---|---|---|---|
| 现有源码层 arith/flatten + ConfuserEx/Dotfuscator 配置 | 已落地，配置可审计 | 外部工具版本差异 | **保留** |
| 外部 IL 织入库（如 dnlib/Cecil）做方法体变换 | 中等；可细粒度到方法 | 引入需随包分发或构建期闭源依赖；签名/强名/PDB/增量构建/AOT 兼容成本高 | 不做内置 |
| 自研 IL 级 BCE/虚拟化 | 高上限 | 维护量远超 Python VM；与 ApeLock 现有信任根不共用 | **No-Go** |

判定：**不引入必须随包分发的闭源依赖**，.NET 维持源码混淆 + 外接专业工具。
若客户明确要求 IL 级保护，交付方案应写清第三方工具、版本与责任边界，
不得写成 ApeLock 自带能力。

## 4. 对 P5 的决策门影响

在被保护代码里插桩做逐函数 profile，必须关闭现有的 `sys.getprofile()`
反调试检查（否则加载器会判定 tracer attached 并拒绝运行）。这是**保护语义
退化**，按计划中的决策门判 **No-Go**：
P5 只实现 ApeLock **构建流水线自身**的函数级仪表盘，不触碰被保护产物；
UI 明确标注「不包含被保护代码的函数级 profile」。

## 5. 对外口径

可说：「Java/C# 源码层混淆已落地；字节码级保护做了原型与绕过评估，
结论是维持外接专业工具组合。」不可说：「ApeLock 自带 Java/.NET DS/BCE」，
也不要把原型的存在解释成产品能力。

## 6. P8 外接闭环（v1.11.83，不推翻 No-Go）

`apelock bcprotect` 把「外接专业加固」从建议变成可复核的工程步骤：按
Virbox 官方 CLI 口径生成 Java BCE / Java VME / .NET IL 虚拟化构建计划，
调用**用户自备**工具，校验产物并写脱敏证据；密码不落盘，工具返回 0
但无产物时拒绝记成功。详见 `docs/EXTERNAL_BYTECODE_PROTECTION.md`。

这条链**不改变**本备忘录的判断：ApeLock 没有自研虚拟化，也不分发外部
工具、许可证或运行时 agent；外部工具的能力与责任仍属于外部供应商。
