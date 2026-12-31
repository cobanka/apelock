# salt 轮换 Runbook（v1.11.25）

salt.bin 是 ApeLock 构建端的**根机密**：所有 `--rt c` 产物的载荷密钥、
lic-wrap 授权信封、`--customer` 派生都从它计算。本 runbook 覆盖
日常轮换与泄露应急。

> **边界（v1.11.33）**：`salt.bin` 不随交付目录分发 **≠ 盐保密**。
> 运行时必须内嵌盐才能解密；v1.11.33 起盐以 XOR 字节数组编进
> `.pyd`（不再是 64-hex 明文），但持有产物的人仍可逆向恢复，并用
> 同一盐离线重打包、移除许可证门禁。需要真正不随产物分发的机密时，
> 使用 `--outer-key` / `--outer-key-url` 或服务端验证；`--rt c` 的
> 定位是提高成本 + 篡改检测 + 许可证管理，不是离线不可破解。

## 什么时候需要轮换

| 场景 | 紧急度 | 操作 |
|---|---|---|
| 定期安全卫生（建议 ≤12 个月） | 例行 | §1 常规轮换 |
| salt.bin 意外提交到 git / 分发给客户 | **紧急** | §2 泄露应急 |
| 签发密钥（private.pem）泄露 | **紧急** | §2 + §3（换密钥，salt 可保留） |
| 客户合同终止（单客户失效） | 常规 | 不换 salt，改用 `--customer` + 吊销 |
| 构建机退役/转手 | **紧急** | §2（salt 随构建机不可恢复） |

## §1 常规轮换（计划内，无泄露）

**影响**：旧产物继续运行（已解密到内存），新构建使用新 salt——
新旧产物密钥空间隔离。**不影响已有 .lic**（lic 与 salt 独立，
lic-wrap 信封除外，见下方注意）。

```bash
# 1) 备份旧 salt（审计存档，加密存储）
cp apelock_runtime/salt.bin backup/salt_$(date +%Y%m%d).bin

# 2) 生成新 salt
python -c "import os; open('apelock_runtime/salt.bin','wb').write(os.urandom(32))"

# 3) 用新 salt 重构建交付产物
apelock deliver app.py --product APP --customer 客户A --level L4 -o dist_new/

# 4) 对每台客户机重新签发 .lic（lic-wrap 信封含 salt 派生因子，
#    换 salt 后旧 .lic 的 wrap 不可用）
apelock ops issue --key keys/private.pem --bind <客户机指纹> \
    --product APP --salt apelock_runtime/salt.bin \
    --lic-dir lics_new --id CUST-A-RENEWED

# 5) 验证新产物 + 新 .lic 运行正常
apelock smoke dist_new/app_locked.py --expect exit --exit-code 0
```

**lic-wrap 注意**：换 salt 后，旧 lic 中的 `wrap=` 行失效（X 是从
旧 salt 派生的）。**必须重签**所有 lic-wrap 产物的 .lic——客户机
拿到新产物 + 新 .lic 才能运行。

## §2 泄露应急（salt.bin 已离开构建端）

salt 泄露 = 攻击者可离线解密所有 `--rt c` 产物的载荷。**立即**：

```bash
# 1) 换 salt（同 §1 步骤 2）
python -c "import os; open('apelock_runtime/salt.bin','wb').write(os.urandom(32))"

# 2) 换签发密钥（如果 private.pem 也在同一台机器/同一个 git 仓库）
apelock genkeys -d keys_new --force   # 如支持；否则删掉 keys/ 重新 genkeys

# 3) 重构建全部在售产品（新 salt + 新密钥）
#    每个产品重新 deliver

# 4) 重签所有客户 .lic（新公钥 → 旧 .lic 验签必败）
#    逐客户 ops issue → 通知客户替换

# 5) 旧产物处置：
#    - 已部署到客户机器的旧产物：**不需要收回**——新 .lic 旧产物
#      验签失败（公钥换了），自动锁定
#    - 在仓库/CDN 的旧产物：下架

# 6) git 历史清理（如果 salt 进了 git）
git filter-branch --force --index-filter \
  'git rm --cached --ignore-unmatch apelock_runtime/salt.bin' \
  --prune-empty HEAD
# 或用 git-filter-repo（更快）：
#   pip install git-filter-repo
#   git filter-repo --path apelock_runtime/salt.bin --invert-paths
# 然后强制推送 + 通知所有 clone 持有者重新 clone
```

**时间线**：salt 泄露到完成轮换的窗口内，攻击者已有旧产物 + 泄露
的 salt 可以解密——轮换只保护**未来**的构建。评估泄露范围时据此
判断是否需要通知已部署客户。

## §3 签发密钥泄露（private.pem）

```bash
# 1) 生成新密钥对
rm -rf keys && apelock genkeys -d keys

# 2) 用新公钥重构建全部产物（公钥嵌入 loader）
#    旧产物验证失败（旧公钥验签失败）→ 自动锁定

# 3) 重签所有客户 .lic

# 4) 吊销列表（如果仍需旧产物在过渡期运行）
apelock ops revoke --lic-dir lics --id ALL --out revoke.txt
# 注意：吊销按 license_id，换密钥后旧 .lic 验签即败，无需逐条吊销
```

## §4 硬件根子密钥轮换（v1.11.81）

硬件根 seed 由 `apelock license hwroot seal` 保护；实际加密用的是派生密钥链
（`apelock/hwroot_keys.py`）：

```
root seed → product key → tenant key → session key（nonce 绑定）
```

轮换时**不换 TPM EK/DPAPI MachineGuid**，只换 seed：

```bash
# 1) 生成新 seed 并密封到本机（root 仍可读，防的是跨机拷贝）
python -c "import os; open('seed_new.bin','wb').write(os.urandom(32))"
apelock license hwroot seal --in seed_new.bin -o seed_new.sealed.json \
  --context app-prod

# 2) 核对派生指纹（默认不打印密钥本体，避免落进 shell 历史/CI 日志）
apelock license hwroot derive --in seed_new.bin --product APP \
  --tenant cust-a --nonce <hex>

# 3) 用新会话密钥重签/重发许可证（旧会话立即失效）
# 4) 旧 sealed 文件离线归档，确认无回滚需求后按客户策略销毁
```

与 salt 的关系：两条链**独立**。`salt.bin` 影响 `--rt c` 载荷与 lic-wrap；
硬件根 seed 影响 `hwroot derive` 的会话密钥。同时泄露时需按 §1/§2 与本节
各轮换一次。PCR 策略变更（固件/引导链升级）必须重签许可证的
`pcr=<index>:<hex>|…` 与 `akhash=<hex>`，不得直接删除策略字段放行。

## §5 预防

1. **salt.bin 永不进 git**——`.gitignore` 已覆盖；CI 中 `git log`
   检查（`scripts/audit_evidence.py` 已有 salt 泄露检测）
2. **deliver 自动剔除**——交付目录不含 salt.bin（已实现）
3. **私钥密码保护**——`genkeys` 生成的 PEM 建议加密码口令
4. **定期轮换**——建议 ≤12 个月
5. **KMS**——大规模部署可接入云 KMS（见 apelock/kms.py 插件点）

## 快速检查清单

- [ ] salt.bin 是否在 .gitignore？
- [ ] 最近一次 `git log --all --full -- apelock_runtime/salt.bin` 是否干净？
- [ ] 交付目录是否有 salt.bin 残留？
- [ ] 构建机磁盘是否加密？
- [ ] 签发密钥 PEM 是否有密码保护？
- [ ] 上次 salt 轮换是否 ≤12 个月？
- [ ] 硬件根 seed 是否独立密封、派生指纹是否记录在审计台账？
- [ ] PCR 期望值与 akhash 是否随引导链升级重签（而非删掉策略放行）？
