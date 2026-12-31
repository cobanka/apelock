# 发布 Runbook（真实 tag / PyPI）

本文是打 tag 发布前的**可执行清单**。本地能验证的部分已全部脚本化；
真正推送/发布需要远程写权限与 PyPI 凭证——当前环境未配置（`gh` 不存在、
无 `PYPI_API_TOKEN`/`GITHUB_TOKEN` 环境变量），因此这一步留给发布者执行。

## 0. 前置条件

- 远程仓库可写（当前 `origin` = `http://192.168.1.8:3000/admin/apelock.git`，
  `git ls-remote` 只读可达）。
- GitHub/Gitea Actions 运行时启用（`.github/workflows/*.yml`）。
- PyPI 侧：`release.yml` / `runtime-matrix.yml` 使用 **Trusted Publishing**
  （`id-token: write`），需在 PyPI 项目设置里配置 publisher；或改用
  `PYPI_API_TOKEN` secret（workflow 注释已留开关）。
- 构建机具备：`python -m build`、`pyyaml`、Rust 工具链（apebox）、MSVC/gcc（C 运行时）。

## 1. 发布前本地验证（必须全绿）

```bash
python scripts/release_rehearsal.py          # workflow 图 + wheel 安装实跑
python scripts/tag_release.py --out rel_out # 四类发布产物 + 安装校验 + SHA256SUMS
python scripts/validate_delivery.py         # 交付矩阵 11 项
python scripts/audit_evidence.py --out audit_bundle   # 审计证据包 6+2
python benchmarks/bench_gate.py             # 性能门禁（C-VM/Py-VM/资源 C）
python scripts/rollout_rollback_drill.py    # S8 迁移/回滚演练
python -m ruff check apelock tests benchmarks scripts
python -m unittest discover -s tests -p "test_*.py"
cd apebox && cargo test --release && cargo clippy --release -- -D warnings
```

> S8.1 本机实测边界：Python 门禁与 `cargo test` 已跑；本机环境未安装
> `ruff` 与 `cargo-clippy` 且无网络安装，这两项须在 CI/已装工具链环境复跑
> （`apebox-build.yml` 已将 clippy 设为 `-D warnings` 硬门禁）。另：本地快速层
> 1502 项有 6 项环境基线失败（`apelockrt.pyd` 未用 MSVC 重建 ×5、CPython 3.10
> 无 `tomllib` ×1），发布机器需在已重建运行时的环境复跑全量。

## 2. 打 tag

```bash
git tag -a v1.11.5 -m "ApeLock 1.11.5"
git push origin main
git push origin v1.11.5        # 触发 release.yml / runtime-matrix.yml
```

## 3. CI 期望产物（与 tag_release 本地等价）

| workflow job | 产物 |
|---|---|
| `release.yml build` | `apelock-<ver>-py3-none-any.whl` + `apelock-<ver>.tar.gz` → PyPI |
| `release.yml apebox-companion-wheel` → `apebox-companion-publish` | `apelock_apebox-<ver>-<platform>.whl` → PyPI + Release 附件 |
| `runtime-matrix.yml build-runtime` → `attach-release` | `apelockrt-<os>-cpXY.*` → Release 附件 |
| `runtime-matrix.yml publish-runtimes-pypi` | `apebox_runtimes-<ver>-py3-none-any.whl` → PyPI |
| `ci.yml bench-gate` / `release-rehearsal` | 门禁与彩排（无产物） |

## 4. 发布后核对

```bash
pip download apelock==1.11.5 -d /tmp/dl --no-deps
pip install apelock==1.11.5 && apelock --version && apelock doctor
python -m apelock_apebox fingerprint      # 伴随 wheel 可用性
```

再对 GitHub Release 附件做一次 SHA256 与本机 `rel_out/SHA256SUMS` 对照。

## 5. 回滚

- PyPI 不支持删除后的重发同名版本：出问题直接发 `1.11.6`。
- GitHub Release 可编辑/删除附件；tag 可 `git push --delete`（谨慎）。

### 5.1 V2 功能灰度与回滚开关（S8.3）

发布 V2 命令面/协议变更时按对象选择回退，不需要降级整个包：

| 对象 | 灰度/回滚动作 | 说明 |
|---|---|---|
| 许可证签发 | `--lic-version 3`（或 `sign_license(version=3)`） | 新签发从默认 v4 回到 v3；旧 v2/v3/v4 证始终可验，回退不影响已发证 |
| ABX 交付 | 取消 `APELOCK_ABX_V3` 环境变量 | 默认走旧 v1/v2 + `APEXSIG1`；设为 `1` 才启用 v3 + `APEXSIG2` |
| 签名门禁排查 | `apebox verify --advisory` | 只报告不阻断（`run` 仍 fail-closed） |
| 旧命令提示 | `APELOCK_NO_DEPRECATION=1` | 只关闭 stderr 弃用提示，**不改变**映射 |
| 全局配置层 | `APELOCK_NO_GLOBAL_CONFIG=1` | 关闭 `~/.apelock/config.toml` |
| KRL 吊销 | 去掉 `--krl/--krl-pubkey/--require-krl` | 回到无 KRL 行为；`--require-krl` 取消即不再强制 |
| 旧构建流程 | `--staged` 或继续使用 `apelock.yaml` | 显式走旧分阶段构建路径 |

完整映射、弃用时间表（旧别名仅主版本可移除且至少跨越两个次版本）见
`docs/MIGRATION_GUIDE.md`。

### 5.2 发布演练与回滚验证

```bash
# 迁移/回滚一键演练（临时目录，不碰真实密钥）
python scripts/rollout_rollback_drill.py
# 密钥轮换演练（信任环重叠→新 kid→retired→KRL 吊销→移除旧钥）
python scripts/key_rotation_drill.py
# 对应回归
python -m pytest tests/test_s8_release_gate.py tests/test_key_rotation_drill.py -q
```

演练覆盖：`license keygen` → 默认签发 LIC4 并校验 → `--lic-version 3`
回退签发并校验 → 旧别名 `sign` 仍可用且弃用提示可被
`APELOCK_NO_DEPRECATION=1` 关闭 → `project migrate --dry-run` 旧配置预演。
任一步不符合预期脚本非零退出。

## 6. 已知阻塞（2026-10 状态）

| 项 | 状态 |
|---|---|
| 远程可写 + Actions 凭证 | ❌ 未配置（本机无 gh/token） |
| PyPI Trusted Publishing | ❌ 未配置（需项目管理员在 PyPI 侧添加） |
| 3.14 正式版（非 rc1）验证 | ❌ 解释器未发布；本轮已在 3.14.0rc1 全量通过 320 测试 |
