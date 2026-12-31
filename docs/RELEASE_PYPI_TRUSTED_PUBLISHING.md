# PyPI 可信发布（Trusted Publishing）登记清单

> 适用：P0-D 发布链路收口。代码侧（`release.yml` / `runtime-matrix.yml`）的 OIDC 可信发布
> 已接通，本文件只描述 **PyPI 网站侧的一次性登记动作**（需人工在浏览器完成）。
> 完成本清单后，打 `v*` tag 即自动发布，无需任何 secret / token。

---

## 0. 发布前必做（改代码侧，已具备条件可跳过）

1. **bump 版本号**：`pyproject.toml` 的 `[project].version`（当前 `1.11.27`）。
   - 该字段同时被 `apelock-apebox` companion wheel 复用（脚本读到第一个 `version` 行），
     以及 `apebox-runtimes` wheel 从 `GITHUB_REF_NAME` 取 tag 名，三者版本面保持一致的来源在此。
2. **（可选）自定义矩阵盐**：`runtime-matrix.yml` 第 39 行 `APELOCK_MATRIX_SALT` 默认是内置
   占位值；正式发布建议在仓库 **Settings → Secrets → Actions** 新增
   `APELOCK_MATRIX_SALT`（32 字节 = 64 hex 字符）覆盖，使预编译 `apelockrt.*` 用你自己的盐。

---

## 1. 需登记的 3 个 PyPI 项目（精确映射）

| PyPI 项目名（精确匹配） | 发布 job | workflow 文件名 | workflow `name:` | job 的 `environment:` |
|---|---|---|---|---|
| `apelock` | `publish-pypi` | `release.yml` | **`release`** | **`pypi`** |
| `apelock-apebox` | `apebox-companion-publish` | `release.yml` | **`release`** | （无 → 选 *No environment*） |
| `apebox-runtimes` | `publish-runtimes-pypi` | `runtime-matrix.yml` | **`runtime-matrix`** | （无 → 选 *No environment*） |

> ⚠️ **唯一易错点**：`apelock` 主项目的发布 job 显式声明了 `environment: pypi`
> （`release.yml:53`）。PyPI 登记 `apelock` 时 **Environment name 必须填 `pypi`**，
> 否则 OIDC 断言不匹配会 403。另外两个项目 job 未声明 environment，登记时选
> **"No environment"**（即留空），不要填错成 `pypi`。

---

## 2. 逐项登记步骤（PyPI 网站 UI）

对每个项目重复以下流程（共 3 次）：

1. 浏览器打开 `https://pypi.org/manage/projects/` 并登录。
2. 进入对应项目（若项目尚未创建：首次发布会自动建，但 **Trusted Publishing 需项目
   已存在**——可先用 `twine` 或本地 `python -m build` + `twine upload` 用 token 发一次占位，
   或直接联系维护者确保项目已建；本项目已有历史发布，`apelock` 应已存在）。
3. 左侧菜单 **Publishing** → **Add a new publisher**（可信发布者）。
4. 填写表单：
   - **PyPI project name**：上表第一列（精确，含连字符）。
   - **Owner**：GitHub 仓库 owner（`admin` 或你的组织，对应 `192.168.1.8` 镜像源的 origin）。
   - **Repository name**：仓库名（私有 git 为 `apelock`；若 PyPI 发布走的是 GitHub.com 公开
     镜像，则填对应公开仓库名）。
   - **Workflow name**：上表第四列（`release` 或 `runtime-matrix`，**必须与该 workflow 文件
     顶部的 `name:` 完全一致**，不是文件名）。
   - **Environment name**：`apelock` → 填 `pypi`；另两个 → 下拉选 **No environment**。
5. 保存。每个项目会得到一条 publisher 记录。

---

## 3. 验证（无需真实发布）

- 在 GitHub 仓库 **Actions** 页，手动 `Run workflow` 选择 `release`（或 `runtime-matrix`）
  触发一次（也可推一个 `v*` tag 实测）。
- 观察 `publish-pypi` / `apebox-companion-publish` / `publish-runtimes-pypi` 三个 job：
  - 成功 → OIDC 断言通过，已可信发布。
  - 报 `403 / insufficient_scope / trusted publishing` → 回到 §2 核对
    **workflow 名 / environment 名**是否精确匹配（最常见错误）。
- `skip-existing: true` 已设：重复发布同名版本会被安全跳过，不会失败。

---

## 4. 回退方案（如暂不想用 Trusted Publishing）

`release.yml` 内已留方案 B 注释：
- 仓库 **Settings → Secrets → Actions** 新增 `PYPI_API_TOKEN`（PyPI 账户的 API token）。
- 取消注释 `release.yml:65` 的 `password: ${{ secrets.PYPI_API_TOKEN }}` 行，
  并移除/保留 `permissions: id-token: write`（保留无害）。
- 同样适用另两个 publish job（补 `password` 行即可）。

---

## 5. 完整发布流程（登记完成后）

```bash
# 1) 本地自测（可选但推荐）
python scripts/release_rehearsal.py        # 静态 + 构建校验
python scripts/tag_release.py v1.11.28     # 干跑 + 清单 + SHA256SUMS

# 2) 打 tag 触发全链路
git tag v1.11.28
git push origin v1.11.28

# 3) GitHub Actions 自动：build → publish-pypi / apebox-companion-publish /
#    publish-runtimes-pypi → github-release / attach-release
```

---

## 6. 诚实边界（与原路线图一致）

- Trusted Publishing 仅解决「发布鉴权」，**不改变** C-VM 仅在 3.13 实测、
  3.11/3.12 凭 opmap 映射理论正确但未在本环境跑的事实（见 `docs/VM_PERFORMANCE.md`）。
- `runtime-matrix` 用固定盐合并多平台 `apelockrt.*`；换自有盐后，旧用户需重装对应运行时。
