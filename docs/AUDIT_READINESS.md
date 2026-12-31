# 独立审计准备度（Audit Readiness）

> **结论先行：本项目没有任何第三方安全审计，也没有任何安全认证。**
> 本文说明「要走到那一步还缺什么、我们已经准备好了什么、怎么把审计做成」。
> 它不能、也不应该被当成审计结论引用。

## 1. 为什么这件事不能靠写代码补上

第三方审计是一次**委托关系**：审计机构对被审计方负责、出具签字报告、
承担声誉风险。仓库里能做的是三件事，且仅此三件：

1. **把材料准备到「拿来就能审」**（范围、威胁模型、证据、可复现命令）；
2. **把口径统一**，禁止把自评估说成审计（`docs/CLAIMS.md`）；
3. **降低审计成本**：范围冻结、证据自动化、已知问题先自曝。

审计报告本身只能由外部机构出具。任何「内部审计」「自审计报告」都只是
自评估，措辞上必须区分。

## 2. 已就绪材料（当前版本 1.11.92）

| 材料 | 位置 | 状态 |
|---|---|---|
| 安全披露政策 | `SECURITY.md` | ✅ 可用 |
| 威胁模型（资产/边界/攻击者/威胁表） | `docs/SECURITY_THREAT_MODEL.md` | ✅ 可用 |
| 自评估与控制项清单（C1–C27） | `docs/SECURITY_SELF_ASSESSMENT.md` | ✅ 可用，明确标注「非审计」 |
| 审计委托书（范围/重点问题/交付物） | `docs/AUDIT_BRIEF.md` | ✅ 可用 |
| 可复现证据包（门禁/篡改/覆盖/性能） | `scripts/audit_evidence.py` | ✅ 可用 |
| 审计委托包（SBOM/源码哈希/文档快照） | `scripts/audit_bundle.py` | ✅ 可用 |
| 声明登记表（可用/禁止表述） | `docs/CLAIMS.md` | ✅ 可用 |
| Python API fuzz（hwroot 参数 / SSE 鉴权 / lic_parse） | `scripts/fuzz/fuzz_python_api.py`、CI `fuzz.yml` 的 `python-api` job | ✅ 可用，固定 seed 可复现 |
| 第三方审计报告 | — | ❌ **不存在** |
| 认证证书（SOC 2 / ISO 27001 / CC） | — | ❌ **不存在** |

生成委托包：

```bash
python scripts/audit_bundle.py --out audit_bundle --run-tests
python scripts/audit_bundle.py --verify audit_bundle
```

CI 在打 tag 时自动产出同名 artifact（`.github/workflows/audit-bundle.yml`），
审计方可用 `--verify` 独立复核，不必相信本仓库的任何陈述。

## 3. 建议的审计范围（冻结后不再改动）

与 `docs/AUDIT_BRIEF.md` 一致，按风险从高到低：

1. **Rust 密码学与容器**：`apebox/crates/apebox-core/src/{ed25519,sha256,
   sha512,hmac,inflate,ape_asset,container,crypto_stream}.rs`；
2. **C 运行时**：`apelock/runtime_src/apelockrt.c`（门禁、GCM、PRF、
   引用计数与异常路径）；
3. **VM 编解码与栈机**：`apelock/vmenc.py`、`apelock/vmrun.py`；
4. **信任链装配**：`apelock/license.py`、`apelock/assets.py`、
   `apelock/packer.py`；
5. **许可与硬件根**：`apelock/license_policy.py`、`apelock/license_offline.py`、
   `apelock/dongle.py`、`apelock/hwroot.py`；
6. **供应链**：CI 工作流、发布脚本、`Cargo.lock` / `pyproject.toml`。

明确不在范围：内核级对抗、性能侧信道、交付物被逆向的可行性结论
（保护目标是提高成本，不是不可破）。

## 4. 一次委托的实际流程

| 阶段 | 产出 | 责任方 |
|---|---|---|
| 1. 范围冻结 | 打 tag、生成委托包、签署 NDA | 我方 |
| 2. 启动会 | 确认威胁模型、重点问题、沟通渠道 | 双方 |
| 3. 审计执行 | 分级发现（Critical/High/Medium/Low + PoC） | 审计方 |
| 4. 修复与复测 | 修复提交 + 复测报告 | 我方修复、审计方复测 |
| 5. 报告 | 签字报告（可约定是否公开、是否脱敏） | 审计方 |

**排期估算**（仅内部规划用，非报价）：冻结范围约 1.2 万行核心代码 +
自研密码学，通常需要 15–30 人日；含复测再加 3–5 人日。实际以机构评估为准。

## 5. 选型标准（比价格更重要）

1. **有密码学实现评审经验**（Ed25519 域运算、GCM、常量时间）——只会跑
   扫描器的机构审不出这里的真问题；
2. **接受「源码 + 可复现环境」模式**，不要求提供客户数据；
3. **报告可签字、可复测**，愿意在复测后更新结论；
4. **公开政策可谈**（全文 / 脱敏摘要 / 仅客户 NDA 下可见）；
5. 不接受「按漏洞数量计价」——那会诱导刷低价值发现。

## 6. 数据与保密

- 委托包只含源码、文档与哈希，**不含任何客户许可证、私钥、生产数据**；
- 签发私钥永不入包（`scripts/check_secrets.py` 在 CI 拦截）；
- 审计方在独立环境复核，我方提供 `--verify` 与全量测试命令；
- NDA 覆盖范围建议包含：发现细节、PoC、复测记录。

## 7. 验收标准（写进合同）

- 无未关闭的 Critical / High；
- 每个发现都有 PoC 或明确的可利用性说明；
- 修复后由审计方复测并出具复测结论；
- 报告明确列出「未覆盖范围」——这一节比结论页更有信息量。

## 8. 审计**不能**证明什么

1. 不能证明「无法被破解」——用户态保护没有这种性质；
2. 不能替代渗透测试、代码签名证书、发布流程管控；
3. 不能覆盖未纳入范围的模块（例如后续新增的平台后端）；
4. 有时间窗口：报告对应某个 commit，之后的能力变更需增量复评。

## 9. 客户问「你们审计过吗」的标准回答

> 没有。我们目前提供的是 MIT 开源代码、RFC 官方向量、五份实现互差分，
> 以及可复核的审计委托包（`scripts/audit_bundle.py` 生成，含 SBOM、
> 逐文件哈希与测试证据）。如果贵方要求第三方报告，我们可以配合贵方指定
> 的机构，或由我方委托后向贵方提供脱敏摘要。任何「已通过审计/认证」的
> 说法都不成立。

## 10. 内部准备度检查表

| 项 | 状态 |
|---|---|
| 范围清单与冻结机制 | ✅ |
| 威胁模型与攻击者假设 | ✅ |
| 已知问题自曝（自评估第 4 节） | ✅ |
| 证据自动化（`audit_evidence.py` / `audit_bundle.py`） | ✅ |
| fuzz 覆盖（C 层 ASAN + Python API） | ✅（Python 面 v1.11.81 已扩至 hwroot/SSE/lic_parse） |
| 声明口径管控（`CLAIMS.md`） | ✅ |
| 预算与委托决策 | ⬜ 待组织决策 |
| 机构选型与 NDA | ⬜ 待组织决策 |
| 审计后修复排期 | ⬜ 待审计结论 |
