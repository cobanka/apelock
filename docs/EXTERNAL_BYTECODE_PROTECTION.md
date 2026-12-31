# Java/.NET 字节码级保护：外接闭环（P8，v1.11.92）

## 结论先行

P3 的 **No-Go 自研产品化**结论不变：`docs/DS_JAVA_SPIKE.md` 里有可复现的
绕过演示（环境变量取密钥、JVM TI dump、替换 loader），所以 ApeLock 不把
实验原型包装成产品能力，也不声称内建 BCE / VME / IL 虚拟化。

P8 补的是另一半：把「外接专业加固」从一句建议变成**可执行、可复现、
有证据链**的构建步骤。外部工具当前按 Virbox Protector CLI 官方口径接线；
ApeLock 只负责生成计划、调用工具、校验产物、留下脱敏证据。保护强度、
兼容性与许可证责任都属于外部工具。

## 官方 CLI 口径（2026-12 核对）

| 模式 | 官方命令形态 | ApeLock `--mode` |
|---|---|---|
| Java BCE（整体加密） | `virboxprotector_con -java <dir> --java-pass=<pwd> --include-embedded=1 -o <dir>` | `java-bce` |
| Java VME（方法虚拟化） | `virboxprotector_con <jar> -v "pkg.Cls.*" -o <out>` | `java-vme` |
| .NET IL 虚拟化 | `virboxprotector_con <dll> -v "Ns.T.M*" --jit-enc=1 --ignore-unsupported=1 -o <out>` | `dotnet-vme` |

Virbox 官方文档同时说明：Java BCE 与 Java VME 需要**两张不同的外部
许可证**；BCE 产物运行时依赖 `javaagent` / `-agentpath` 形式的 sjt agent，
.NET 产物依赖对应运行时。ApeLock 不分发这些运行时组件。

## 用法

```bash
# 1) 无外部工具也能生成计划（CI 预检 / 代码评审用）
apelock bcprotect app.jar --mode java-vme \
  --methods 'com.acme.License.*;com.acme.LicInner.*' --config-only

# 2) 有许可证的构建机上真正执行（密码不写入任何证据文件）
export VIRBOX_JAVA_PASS='...'
apelock bcprotect ./jars --mode java-bce --java-pass "$VIRBOX_JAVA_PASS" \
  --include-embedded -o ./dist/bce

# 3) .NET 方法级 IL 虚拟化
apelock bcprotect app.dll --mode dotnet-vme \
  --methods 'Acme.Core.LicenseVerifier.*' \
  --tool 'C:\Program Files\senseshield\Virbox Protector 3\bin\virboxprotector_con.exe'
```

工具定位顺序：`--tool` → `VIRBOX_PROTECTOR` / `VIRBOX_CON` → `PATH` →
各平台默认安装目录。`--dry-run` 与 `--config-only` 不要求工具存在。

## 产物与证据

每次真实执行会写两份 JSON：

* **构建计划**（默认 `<input>.apelock-bc.json`）：语言、模式、输入 SHA256、
  脱敏后的命令、方法列表、运行时提示、边界说明；
* **证据**（默认输出旁 `apelock-evidence.json`）：输入/输出 SHA256、返回码、
  脱敏命令、外部工具版本占位字段。

密码只在真实进程参数里出现；计划、证据、终端摘要都写 `***`。如果外部工具
返回 0 但没有产物，或者产物与输入摘要相同，命令**拒绝写入成功证据**并
返回失败。

证据里的 `external_tool_version` 留空是刻意的：ApeLock 不探测也不猜测外部
工具版本，交付单需另行记录工具版本与许可证类型。

## 威胁模型与责任边界

| 项 | 谁负责 | 说明 |
|---|---|---|
| Python/Java/C# 源码层混淆、许可门禁 | ApeLock | 已有能力，口径见 `docs/CLAIMS.md` |
| 方法级 BCE / VME / IL 虚拟化 | 用户自备外部工具 | ApeLock 只接装；不内置、不捆绑、不核验工具签名 |
| 运行时 agent / runtime 的分发与配置 | 用户 | 需随应用交付并在目标平台实测 |
| 虚拟化后的方法清单正确性 | 用户 | ApeLock 只检查非空，不解析字节码语义 |
| 外部产物强度、兼容性、许可证合规 | 外部工具供应商 | 不因经过本适配器而变成 ApeLock 自研能力 |

**不可说**：ApeLock 自带 BCE/VME/IL 虚拟化、ApeLock 已实现代码虚拟化、
本适配器等价于 Virbox 产品能力。正确说法见 `docs/CLAIMS.md` 的 C-17 与 X-13。

## CI 建议

1. 普通 PR 用 `--config-only`，把生成的计划纳入评审（方法清单和密码脱敏一眼可见）。
2. 发布流水线在有外部许可证的专用 agent 上执行真实步骤，归档证据 JSON。
3. 禁止把 `--java-pass` 明文写进仓库；用 CI secret 注入。
4. 升级外部工具版本后重跑目标平台冒烟：虚拟化对反射、代理、AOT、强名程序集的影响由工具版本决定。

## 相关记录

* `docs/DS_JAVA_SPIKE.md`：自研原型、绕过路径与 No-Go 依据；
* `docs/VIRBOX_ALIGNMENT_PLAN.md`：P8 的定位与验收；
* `docs/CLAIMS.md`：C-17（可用表述）与 X-13（禁止表述）。
