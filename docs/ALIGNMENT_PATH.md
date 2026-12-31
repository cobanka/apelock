# 功能对齐路径（ApeLock + ApeBox → 商业壳能力，2026-10）

> 基于 [FEATURES_ROADMAP.md](FEATURES_ROADMAP.md)（全景）、
> [COMPARISON_VIRBOX.md](COMPARISON_VIRBOX.md)（apelock 线对标）、
> [COMPARISON_APEBOX_VIRBOX.md](COMPARISON_APEBOX_VIRBOX.md)（apebox 线对标）
> 汇总出的**可执行对齐路线**：每项给路径、验收标准与依赖；
> 品类边界项明确列为"不对齐"。

## 一、对齐原则

1. **对齐形态与语义，不对齐实现层级**：内核驱动/RASP 不做，
   用户态边界内追平"能做什么"。
2. **组合定位不变**：apebox（壳/授权/数据/运行边界）+ apelock
   （代码保护）分工协作；apebox 不试图内建虚拟化。
3. 每项必须有**验收标准**（测试/差分/度量），不搞"看起来有"。

## 二、已对齐项（v1.3→v1.6，验收全绿）

| 能力 | 实现 | 验收 |
|---|---|---|
| 交付壳形态 | apebox ABX v1/v2（加密容器+受控运行+擦除） | cargo 23 项 + 差分 12 项 |
| 逐函数保护策略 | apelock.toml [protect.*] include/exclude/require | 单测 + require 失败路径 |
| 一键默认 | apelock lock 推荐组合 | E2E |
| 周期验权 | C 端 check-on-use（零线程）+ py 守护线程 | C 实测（过期/换证拒绝） |
| 多机绑定 | py+C 双端逗号多指纹 | C 实测双向 |
| 资源原生解锁/携带 | apebox 解 .ape + run --asset | 差分 + E2E |
| 代码签名验证 | apebox verify-sign（WinVerifyTrust） | 未签名负路径 |
| 性能基线 | benchmarks/compare.py（dyn ~5% 热调用） | harness 可复跑 |
| VM 版本宽度 | 3.11–3.14 四构建端 | 五用例×四解释器 0 失败 |
| Java/C# 跨文件（部分） | 保守符号表类名重命名 | 单测（一致/保留/排除） |

## 三、对齐路径（未完成项）

### 批次 1：短期（工程量明确，可并行）

| # | 项 | 路径 | 验收 | 工作量估 |
|---|---|---|---|---|
| ~~1~~ | ✅ **单 exe 自解压**（v1.6.1）：`pack --exe` 尾部追加 + 自检测 self-run；密钥走 APEX_* 环境变量 | Windows 运行✅ 容器篡改拒启✅ 擦除✅ | 已完成 |
| 2 | ABX v2 压缩条目 | **评估结论：不内建 inflate**（自研数百行风险>收益；引 crate 违背零依赖）——压缩 .ape 继续由 apelock（Python）解锁，apebox 报错指引 | 边界保持文档化 | 已决策 |
| ~~3~~ | ✅ 运营台 CLI MVP（v1.6.1）：`apelock ops issue/list/revoke/check`（文件型，吊销表接 --revoke-file） | E2E 演练✅（issue→list→revoke→check） | Web 化按需 |
| ~~4~~ | ✅ apebox-build.yml 增 `runtimes-pypi` job（tag 触发，CI 产物自动打 wheel 发布） | 首个 tag 后生效 | 已完成（待 tag 验证） |
| ~~5~~ | ✅ webui 增 `/api/shell` 壳线端点（调本机 apebox verify 容器；APEBOX_BIN 可指定） | 代码就位 | 已完成 |

### 批次 2：中期（独立迭代，价值最大）

| # | 项 | 路径 | 验收 |
|---|---|---|---|
| ~~6~~ | ✅ **VM C 化第一期（v1.7.0）**：可调用子集（全局/方法/kwargs/容器/下标/循环）；opmap 动态解析 | 三向 7 用例全绿（6 进 C）；**C-VM 2.21× 原生**（<5× 达标） | 第二期（异常表/3.11 方法/融合对）按需排期 |
| ~~7~~ | ✅ 性能剖析进 compare.py（C-VM 热调用行）+ 本轮实测 2.21× | 已有基线 |
| ~~8~~ | ✅ --java-release 8/11/17 矩阵回归通过（test_p2） | 已有 |
| 9 | [组织项] 独立审计：建议 VM 异常表完成后冻结范围委托红队（范围建议：apebox 密码学 + apelockrt C 件 + vmenc） | — |

### 批次 3：不对齐（品类/生态边界，写入决策记录）

| 项 | 不对齐理由 | 替代 |
|---|---|---|
| 内核驱动/RASP/反注入 | 用户态边界是自觉定位 | 组合：原生层交商业壳 |
| Android/iOS/信创 | 无 JVM/移动交付线 | 同上 |
| 加密狗硬件 | 授权自主可控是核心卖点冲突 | 软件指纹 + outer key |
| 云许可 SaaS | 供应商锁定与产品哲学冲突 | 运营台自建（批次 1#3） |
| .NET/Java/DEX 虚拟化 | 单语言哲学 + 生态已有专业件 | harden 接 ProGuard/R8/ConfuserEx |
| GUI 级逐函数勾选等重 UI | CLI/TOML 已覆盖语义 | doctor --web 轻量替代 |

## 四、依赖与顺序

```
批次 1（1–5 并行，互不依赖）
   └─→ #4 依赖 release.yml（已有）
批次 2：#6 独立主线（最大项，建议专项排期）
        #7 依赖 #6 的覆盖率报告
        #9 最后（审计对象应为稳定版，建议 #6 完成后冻结范围）
```

## 五、完成度度量（当前 → 目标）

| 维度 | 现状 | 批次 1 后 | 批次 2 后 |
|---|---|---|---|
| Virbox 壳层能力面 | ~80% | ~95%（余压缩条目/单 exe 已补） | ~95% |
| 虚拟化能力面 | ~40% | ~50%（v1.10：方法/kwargs/循环/融合对 C 化 + 2.4×） | ~70%（异常表后） |
| 授权语义面 | ~95% | 100%（运营台） | 100% |
| 信任面（审计） | 内部差分 | 同 | 外部报告 ✅ |
| 平台面 | 三桌面 | 同 | 同（品类边界） |
