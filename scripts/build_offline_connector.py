# -*- coding: utf-8 -*-
"""D1-B：生成「自带源码」离线版 WorkBuddy connector 插件包。

与轻壳版（D1-A，pip 依赖）不同，本脚本把 apelock 源码 + vendored Nuitka
复制进插件包，cwd 指向包内源码目录，用户无需 pip install apelock 即可用。
产物写到 --out 指定目录（默认系统临时目录），**不修改也不入库仓库文件**。

两种形态：
    --slim（默认）  仅复制 apelock 核心源码（排除 _vendor/Nuitka，约几 MB），
                    S1-S3 可用；S4(BCC) 需要 Nuitka 时会被提示改用 --full。
    --full          含 vendored Nuitka 4.4.1（约 40MB），全部能力可用。
                    注意 Nuitka 为 AGPL-3.0，随包分发须附带许可证文件。

用法：
    python scripts/build_offline_connector.py --out DIR [--full] [--center]

    --center  生成中心代理形态（在离线包基础上加 token 授权表单与中心 env 占位），
              等价于 D1-B + D2 的组合。

产物结构（以 --out 下的插件目录为准）：
    apelock-code-protection[-center][-offline]/
        .codebuddy-plugin/plugin.json
        mcp.json                  # cwd=${PLUGIN_ROOT}/vendor, args=-m apelock.mcp_server
        ai.workbuddy/assets/icon.svg
        ai.workbuddy/token-schema.json   # 仅 --center
        skills/apelock-protect/SKILL.md
        README.md
        vendor/apelock/...        # 仓库 apelock 包源码
        vendor/THIRD_PARTY_NOTICES.md
        vendor/nuitka-LICENSE.txt # 仅 --full（AGPL 合规）
"""
import argparse
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_ROOT = os.path.join(ROOT, "deploy", "workbuddy-connector")
APELOCK_PKG = os.path.join(ROOT, "apelock")
NUITKA_VENDOR = os.path.join(APELOCK_PKG, "_vendor", "nuitka-4.4.1")


def _read_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _write_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _copytree(src, dst, ignore=None):
    if os.path.exists(dst):
        shutil.rmtree(dst)
    # 不用 shutil.copytree 的 dirs_exist_ok（3.8+）；目标已删除，
    # 保持与项目 requires-python>=3.6 的开发者工具兼容性。
    shutil.copytree(src, dst, ignore=ignore)


def _ignore_pycache(_dir, names):
    return [n for n in names if n in ("__pycache__", ".pytest_cache")]


def _ignore_vendor(_dir, names):
    # slim：排除 vendor 目录（Nuitka）
    return [n for n in names if n in ("__pycache__", ".pytest_cache", "_vendor")]


def build(out_dir, full=False, center=False):
    base = "apelock-code-protection-center" if center \
        else "apelock-code-protection"
    name = base + "-offline"
    plugin_dir = os.path.join(out_dir, name)
    src = os.path.join(SRC_ROOT, base)

    if not os.path.isdir(src):
        raise SystemExit("缺少插件源目录: %s" % src)
    if not os.path.isdir(APELOCK_PKG):
        raise SystemExit("缺少 apelock 源码目录: %s" % APELOCK_PKG)
    if full and not os.path.isdir(NUITKA_VENDOR):
        raise SystemExit("--full 需要 vendored Nuitka 4.4.1，但目录不存在: %s"
                         % NUITKA_VENDOR)

    os.makedirs(out_dir, exist_ok=True)
    if os.path.exists(plugin_dir):
        shutil.rmtree(plugin_dir)
    os.makedirs(plugin_dir)

    # 1. 复制形态骨架（不含 vendor 源码）
    for item in os.listdir(src):
        s = os.path.join(src, item)
        d = os.path.join(plugin_dir, item)
        if os.path.isdir(s):
            shutil.copytree(s, d)
        else:
            shutil.copy2(s, d)

    # 2. 把 apelock 源码放进 vendor/
    vendor_dir = os.path.join(plugin_dir, "vendor")
    _copytree(APELOCK_PKG, os.path.join(vendor_dir, "apelock"),
              ignore=_ignore_vendor if not full else _ignore_pycache)

    # 3. 第三方许可证随包（AGPL 合规）
    notices = os.path.join(ROOT, "THIRD_PARTY_NOTICES.md")
    if os.path.isfile(notices):
        shutil.copy2(notices, os.path.join(vendor_dir, "THIRD_PARTY_NOTICES.md"))
    if full:
        # vendored Nuitka 自带许可文件则直接复用；否则提示需随包附带 AGPL-3.0
        lic_src = None
        for candidate in ("LICENSE.txt", "LICENSE", "COPYING"):
            p = os.path.join(NUITKA_VENDOR, candidate)
            if os.path.isfile(p):
                lic_src = p
                break
        if lic_src:
            shutil.copy2(lic_src, os.path.join(vendor_dir, "nuitka-LICENSE.txt"))

    # 4. 改 plugin.json 的 name = 插件目录名（校验硬性要求），
    #    并同步 connector id，避免插件名与 connector id 错配。
    pj_path = os.path.join(plugin_dir, ".codebuddy-plugin", "plugin.json")
    pj = _read_json(pj_path)
    pj["name"] = name
    base_id = base + ".apelock"
    for conn in (pj.get("extensions", {}).get("ai.workbuddy", {})
                   .get("connectors", [])):
        if conn.get("id") == base_id:
            conn["id"] = name + ".apelock"
    _write_json(pj_path, pj)

    # 5. 改 mcp.json：cwd 指向包内 vendor，去掉对 PATH 的依赖需绝对路径占位
    #    ${PLUGIN_ROOT}/vendor 作为 cwd，python -m 从该目录导入 apelock。
    mj_path = os.path.join(plugin_dir, "mcp.json")
    mj = _read_json(mj_path)
    srv = mj["mcpServers"]["apelock"]
    srv["cwd"] = "${PLUGIN_ROOT}/vendor"
    env = srv.setdefault("env", {})
    env["APELOCK_KEYS_DIR"] = "${PLUGIN_DATA}/keys"
    if not full:
        env["APELOCK_OFFLINE_SLIM"] = "1"
    _write_json(mj_path, mj)

    # 6. README 追加离线版说明
    rd_path = os.path.join(plugin_dir, "README.md")
    with open(rd_path, "r", encoding="utf-8") as f:
        readme = f.read()
    extra = (
        "\n---\n\n"
        "## 离线版说明（D1-B）\n\n"
        "本包**自带 apelock 源码**（`vendor/apelock/`），无需 `pip install apelock`；"
        "仍需本机 `python` 在 PATH 中（平台不托管运行时）。\n\n"
        "发布 / 联系邮箱：`13621002310@139.com`。\n"
        "高安全档（L5 在线票据）接入见 ApeLock 仓库 `docs/KEYTICKET_SERVER_DEPLOY.md`"
        "（票据服务 `https://lock.apetour.cn/ticket?fp=<fp>`）。\n\n"
    )
    if full:
        extra += ("本包为 `--full` 形态，含 vendored Nuitka 4.4.1，S1-S4 全部能力可用。"
                  "Nuitka 为 AGPL-3.0，随包分发请遵守 `vendor/` 下许可证文件。\n")
    else:
        extra += ("本包为默认 `--slim` 形态，S1-S3 可用；S4(BCC) 需要 Nuitka，"
                  "请用 `python scripts/build_offline_connector.py --full` 重新生成"
                  "（含 AGPL-3.0 vendored Nuitka）。\n")
    with open(rd_path, "w", encoding="utf-8") as f:
        f.write(readme + extra)

    # 7. 统计体积
    total = 0
    for dp, _dns, fns in os.walk(plugin_dir):
        for fn in fns:
            total += os.path.getsize(os.path.join(dp, fn))
    size_mb = total / (1024 * 1024)

    # 8. 若输出目录就是本地市场根，自动注册到 marketplace.json，
    #    让"生成即可在 WorkBuddy 插件面板发现"。生成到临时目录则不注册。
    market_manifest = os.path.join(out_dir, ".codebuddy-plugin",
                                   "marketplace.json")
    if os.path.isfile(market_manifest):
        manifest = _read_json(market_manifest)
        plugins = manifest.setdefault("plugins", [])
        if not any(p.get("name") == name for p in plugins):
            plugins.append({
                "name": name,
                "source": "./" + name,
                "description": ("自带源码离线版：无需 pip install apelock；"
                                + ("含 Nuitka，S1-S4 全可用（AGPL-3.0）" if full
                                   else "slim，S1-S3 可用")
                                + ("；中心代理需填令牌" if center else "")),
                "version": "1.0.0",
            })
            _write_json(market_manifest, manifest)
            print("  registered in local marketplace")

    print("OFFLINE connector built: %s" % plugin_dir)
    print("  mode    = %s" % ("full" if full else "slim"))
    print("  variant = %s" % ("center(D1-B+D2)" if center else "local"))
    print("  size    = %.1f MB" % size_mb)
    print("  cwd     = ${PLUGIN_ROOT}/vendor")
    print("Next: validate with validate_plugin.py %s" % plugin_dir)
    return plugin_dir


def main():
    ap = argparse.ArgumentParser(description="生成 D1-B 离线版 WorkBuddy connector")
    ap.add_argument("--out", default=os.path.join(tempfile.gettempdir(),
                                                   "apelock_offline_connector"),
                    help="输出目录（默认系统临时目录，产物不入库）")
    ap.add_argument("--full", action="store_true",
                    help="含 vendored Nuitka 4.4.1（约 40MB，AGPL-3.0）")
    ap.add_argument("--center", action="store_true",
                    help="中心代理形态（D1-B + D2 组合，需 token 授权）")
    args = ap.parse_args()
    build(os.path.abspath(args.out), full=args.full, center=args.center)
    return 0


if __name__ == "__main__":
    sys.exit(main())
