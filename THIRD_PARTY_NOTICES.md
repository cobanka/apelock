# 第三方组件声明（Third-Party Notices）

本文件汇总 ApeLock 随产品附带/内置分发的第三方开源组件及其许可证。
ApeLock 自身代码不受下列组件许可证传染；各组件按其原始许可证独立授权。

> **ApeLock 自身授权**：自 2026-12-31 起采用《ApeLock 双轨授权协议（非商业
> 免费 / 商业付费）》（见 `LICENSE`，SPDX：`LicenseRef-ApeLock-Dual`）——
> 非商业用途免费，**商业用途（打包/保护/交付用于盈利的产品或服务、营利性主体
> 经营性使用）须付费并取得商业授权**；2026-12-31 前发布的版本仍按 MIT 有效
> （见 `LICENSE-MIT-LEGACY`）。下列第三方组件许可证不受此变更影响。

---

## Nuitka 4.4.1（内置编译后端）

- **路径**：`apelock/_vendor/nuitka-4.4.1/`
- **许可证**：AGPL-3.0（`LICENSE.txt`），运行时库另有 `LICENSE-RUNTIME.txt`
- **声明文件**：`NOTICE.txt`
- **官方仓库**：https://github.com/Nuitka/Nuitka
- **来源**：PyPI sdist `nuitka-4.4.1.tar.gz`
  - SHA256：`217fe3dcf4c9a7a946286c48a3e539517674298af8d42975b47576b3adedbf17`
- **用途**：`apelock pack --rt c`（默认 `--format bin`）时，作为内置编译后端把
  已锁定加载器编译为原生 EXE。ApeLock 通过**子进程**调用 `bin/nuitka`，
  不 import 混链、不修改 Nuitka 源码本体。
- **合规边界**：
  1. Nuitka 源码按 AGPL-3.0 随产品提供，完整的 `LICENSE.txt` /
     `LICENSE-RUNTIME.txt` / `NOTICE.txt` 保留在本目录中；
  2. Nuitka 官方明确：用户代码经其编译产生的二进制**不受 AGPL 约束**
     （与 gcc 同理），因此 ApeLock 产出的 EXE 无需随附 Nuitka 源码；
  3. 若后续对 Nuitka 源码做任何修改，改动部分同样按 AGPL-3.0 开放；
  4. vendor 目录仅保留编译必需文件（`nuitka/`、`bin/`、许可证与元数据），
     原始 `tests/`、`doc/`、`egg-info` 已剔除，未删改任何保留文件的内容。

> 用户确认记录（2026-12-07）：接受 AGPL-3.0 许可证边界，选择内置源码方案。

---

## htmx 1.9.12（打包中心 Web UI，随包分发）

- **路径**：`apelock/packaging/ui/static/vendor/htmx.min.js`
- **许可证**：BSD 2-Clause
- **官方仓库**：https://github.com/bigskysoftware/htmx
- **来源**：unpkg `htmx.org@1.9.12/dist/htmx.min.js`
  - 文件大小：48101 字节
- **用途**：管理后台/客户平台的局部刷新与表单增强（离线内置，无 CDN 依赖）。

