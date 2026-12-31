# 独立安全审计委托包（Red Team Engagement Brief）
# ============================================================
# 用途：v1.10 组织项——冻结范围后委托第三方红队/审计所的启动材料。
# 维护约定：每季度复核一次；发大版本时更新"冻结范围"节。

[可复现证据包]（v1.11.2 起）
生成命令: python scripts/audit_evidence.py --out audit_bundle
内容:
  report.md / report.json    结论摘要（门禁矩阵、篡改、覆盖率、性能）
  gate_matrix.json           正向/缺证/伪造签名/绑定不符/过期/篡改的退出码
                             （与 error_codes.py 编号一致）
  tamper_matrix.json         资源容器逐块 HMAC 篡改拒绝结果
  coverage.json              函数级保护归属（C-VM/Py-VM/dyn/回退+原因）
  perf.json                  C-VM / Py-VM 相对原生开销（含环境信息）
  hygiene.json               密钥材料卫生（salt/私钥/许可证是否入包）与
                             业务字符串明文残留扫描
  manifest.sha256            全部证据文件的链式哈希清单
说明: 所有数字现场重算，审计方无需采信文档中的陈述；无法在普通 CI
      机器稳定复现的分支（调试器/VM 检测）在报告中标注为未覆盖。

[项目]
名称: ApeLock + ApeBox（双组件）
当前版本: apelock v1.11.92（分发包版本）/ V2.0 GA（统一架构基线）/ apebox v1.0.0
许可证: MIT（开源，审计方可全量获取源码）
仓库: （填仓库 URL）

[冻结范围]（审计对象；审计期间冻结这些文件的变更）
1. apelock/runtime_src/apelockrt.c        # C 运行时（~2700 行）：内存安全、
   #                                        Ed25519/GCM/PRF 实现、dyn_unlock/
   #                                        vm_exec/asset_unlock/decrypt_blob 门禁
2. apebox/crates/apebox-core/src/         # Rust 密码学与容器（零依赖）：
   #                                        sha256/sha512/hmac/ed25519（域运算/
   #                                        点加/k_mod_l）、license、container
   #                                        （v1/v2）、ape_asset、self_extract、
   #                                        crypto_stream（keystream/seal/open）
3. apelock/vmenc.py + apelock/vmrun.py    # VM 编码器与栈机（opcode 置换、
   #                                        跳转重算、跨 3.11-3.14 语义分支）
4. apelock/packer.py                      # 加载器生成（门禁块组装、动态代码注入）
5. apelock/license.py + apelock/assets.py # 许可证/资源信任链
# V2.0 GA 增补（2026-12-24）：统一 Host 与 MCP 接入面
6. apelock/service_host/host.py + ipc.py + rbac.py + web_rbac.py +
   workflow.py + store.py            # JSON-RPC 2.0 / IPC 优先 / 四角色
   # RBAC / R3-R4 审批 / 审计脱敏 / SQLite WAL 持久化
7. apelock/mcp_server.py + apelock/mcp_host_tools.py
   # 26 工具（旧 13 弃用 + 13 经 Host）、Resources/Prompts

[审计重点问题]（我们自评的高风险面，供红队聚焦）
1. Ed25519 域运算（Rust fe_mul/fe_from_wide/fe_pow）是否存在
   某些输入类下的错误结果（历史：曾手写出 3 个 bug）
2. vmext C 处理器的引用计数正确性（INCREF/DECREF 配对、异常路径泄漏）
3. ABX/APE-Asset 容器解析的恶意输入健壮性（畸形清单/超长字段）
4. 加载器生成代码的注入面（用户源码中特殊标识符是否可逃逸门禁）
5. dyn 条目密钥派生的 ctx 碰撞/跨域重用
6. self_extract 尾部追加段的可混淆性（非容器文件伪装）

[明确不在范围]
- 内核级对抗（设计边界，见 docs/COMPARISON_VIRBOX.md）
- 性能侧信道（Ed25519 非常时化已声明）
- 交付物被逆向的可行性评估（保护目标是提高成本）

[交付物期望]
- 分级发现报告（Critical/High/Medium/Low + PoC）
- 修复建议与复测
- 允许公开（脱敏或全文，与我方协调）

[已知自测体系]（供审计方了解基线，减少重复劳动）
- RFC 8032/4231/FIPS 180-4 官方向量
- 5 份密码学实现互差分（Python license/Python packer/C/Rust/APE-Asset）
- VM fuzz 对拍台（tests/test_vm_fuzz.py，模板组合 + 确定性种子）
- C 层 ASAN fuzz（scripts/fuzz/fuzz_crypto.c / fuzz_vm.c）
- Python API fuzz（scripts/fuzz/fuzz_python_api.py，固定 seed：hwroot 参数 / SSE 鉴权 / lic_parse）
- 跨语言 parity（apebox/tools/parity_test.py，指纹/许可证/容器 12 项）
- 回归 173 个测试模块 / 全量约 2k 项 × 3.9/3.12（3.11/3.13/3.14 VM 腿）
