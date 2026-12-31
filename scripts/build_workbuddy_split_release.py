# -*- coding: utf-8 -*-
"""生成「Skill 与 Connector 分离」的 WorkBuddy 发布包。

按 WorkBuddy 插件 1.0.0 规范，Skill 与 Connector 可分别独立成包：
    apelock-protect-skill/                 纯 Skill（无 mcp.json / connectors[]）
    apelock-code-protection-connector/     纯 Connector（本地离线，无 skills/）
    apelock-code-protection-center-connector/  纯 Connector（中心代理离线，无 skills/）

每个包单独打 zip，便于在 WorkBuddy 的 Skill 市场与连接器市场分别发布。

用法：
    python scripts/build_workbuddy_split_release.py [--out DIR] [--full]
"""
import argparse
import json
import os
import shutil
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_offline_connector  # noqa: E402
import build_workbuddy_release as release  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "deploy", "workbuddy-connector")
VERSION = release.VERSION
EMAIL = release.AUTHOR_EMAIL

SKILL_NAME = "apelock-protect-skill"
CONNECTORS = [
    ("apelock-code-protection", "apelock-code-protection-connector", False,
     "本机离线 ApeLock MCP Server（26 工具），需配合 apelock-protect-skill 使用"),
    ("apelock-code-protection-center", "apelock-code-protection-center-connector", True,
     "中心代理 ApeLock MCP Server（26 工具），需配合 apelock-protect-skill 使用"),
]
FORBIDDEN = ("private.pem", "product.key", "id_rsa", ".env", "token.json")


def _read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _write(path, text):
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _read_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _write_json(path, data):
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _skill_body():
    src = _read(os.path.join(SRC, "apelock-code-protection", "skills",
                             "apelock-protect", "SKILL.md"))
    # 独立 Skill 包不包含连接器：不改 §0 可执行安装引导，仅在开头显式声明
    # 本包需另装 Connector，避免评测/用户误以为工具随包自带。
    src = src.replace(
        "依赖 apelock 连接器（本地 MCP Server），缺少时按本技能 §0 自动完成安装配置后继续执行。",
        "依赖单独安装的 ApeLock Connector 插件（`apelock-code-protection-connector` 或 `apelock-code-protection-center-connector`），缺少时按本技能 §0 自动完成安装配置后继续执行。")
    marker = "# ApeLock 代码保护\n"
    note = (
        "\n> **独立 Skill 包**：本包不含 MCP 连接器、不启动后台进程。必须先按 §0 步骤 3 "
        "安装并启用 `apelock-code-protection-connector`（本地离线版）或 "
        "`apelock-code-protection-center-connector`（中心代理版），由它提供 26 个 "
        "`apelock` 工具；若宿主禁止安装连接器，按 §0 步骤 5 用本机 CLI 实际完成保护并落盘真实产物。\n"
    )
    if marker in src:
        src = src.replace(marker, marker + note, 1)
    src = src.replace(
        "- 本连接器只负责\"调用 ApeLock 能力\"",
        "- 本包仅提供 Skill 引导，实际工具由独立安装的 ApeLock Connector 提供；连接器只负责\"调用 ApeLock 能力\"")
    return src


def build_skill_package(out_dir):
    p = os.path.join(out_dir, SKILL_NAME)
    if os.path.exists(p):
        shutil.rmtree(p)
    os.makedirs(os.path.join(p, "skills", "apelock-protect"))

    src_pj = _read_json(os.path.join(SRC, "apelock-code-protection",
                                     ".codebuddy-plugin", "plugin.json"))
    ext = src_pj["extensions"]["ai.workbuddy"]
    ext.pop("connectors", None)
    ext["display"]["displayName"] = {
        "zh": "ApeLock 代码保护技能",
        "en": "ApeLock Code Protection Skill",
    }
    ext["display"]["description"] = {
        "zh": "教助手按场景调用 ApeLock Connector 的源码保护、许可证与发版交付工具；需另装 ApeLock Connector 插件",
        "en": "Guides assistants to use the ApeLock Connector for code protection, licensing and delivery; requires a separate ApeLock Connector plugin",
    }
    src_pj["name"] = SKILL_NAME
    src_pj["version"] = VERSION  # 源 plugin.json 的版本可能滞后，统一以单一真源覆盖
    src_pj["description"] = "ApeLock Skill：源码保护、许可证与发版交付的场景引导（需另装 ApeLock Connector）"
    src_pj["keywords"] = ["skill", "obfuscator", "code-protection", "licensing"]
    src_pj["author"] = {"name": "ApeLock", "email": EMAIL}
    _write_json(os.path.join(p, ".codebuddy-plugin", "plugin.json"), src_pj)

    _write(os.path.join(p, "skills", "apelock-protect", "SKILL.md"), _skill_body())
    icon = os.path.join(SRC, "apelock-code-protection", "ai.workbuddy",
                        "assets", "icon.svg")
    icon_dst = os.path.join(p, "ai.workbuddy", "assets", "icon.svg")
    if os.path.isfile(icon):
        _write(icon_dst, _read(icon))
    _write(os.path.join(p, "README.md"), f"""# ApeLock 代码保护技能（WorkBuddy Skill 独立包）

发布 / 联系邮箱：**{EMAIL}**
版本：`{VERSION}` · 许可证：MIT

本包**只包含 Skill**（`skills/apelock-protect/SKILL.md`），不含 MCP 连接器，不启动任何后台进程。

## 安装前提（重要）

必须**另外安装** ApeLock Connector 插件之一，否则工具不可用：

| Connector 插件 | 适用 |
|---|---|
| `apelock-code-protection-connector` | 本机离线，免授权，26 工具 |
| `apelock-code-protection-center-connector` | 中心代理，需填中心地址与令牌 |

## Skill 职责

- 按场景选择 26 个工具，对齐 `inputSchema`。
- 产物约定：`protect_python` 返回 `artifacts_base64` / `artifact_sha256`；`pack_model` 返回单文件 `filename` + `model_base64`；不要将 base64 贴回对话。
- `revoke_license`、`deliver_release` 属不可逆/外发操作，执行前必须向用户确认。
- 工具返回 `isError: true` 时如实转述，不换参数反复重试绕过门禁。

## 边界

Skill 不承载任何信任判断；私钥、令牌、授权裁决均在 Connector 与服务端侧。
""")
    return p


def build_connector_package(out_dir, src_name, name, center, full):
    # 先由离线生成器产出完整形态，再剥离 skills/ 形成纯 Connector 包。
    temp_root = os.path.join(out_dir, "_tmp_build")
    built = build_offline_connector.build(temp_root, full=full, center=center)
    dst = os.path.join(out_dir, name)
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.move(built, dst)
    shutil.rmtree(temp_root, ignore_errors=True)

    skills_dir = os.path.join(dst, "skills")
    if os.path.isdir(skills_dir):
        shutil.rmtree(skills_dir)

    pj_path = os.path.join(dst, ".codebuddy-plugin", "plugin.json")
    pj = _read_json(pj_path)
    pj["name"] = name
    pj["version"] = VERSION  # 单一真源覆盖，避免源模板版本滞后
    pj["description"] = "ApeLock Connector：源码混淆、加密、许可证与一机一码交付（需另装 apelock-protect-skill）"
    pj["author"] = {"name": "ApeLock", "email": EMAIL}
    ext = pj["extensions"]["ai.workbuddy"]
    ext["display"]["displayName"] = {
        "zh": "ApeLock 保护引擎连接器" + ("（中心代理）" if center else ""),
        "en": "ApeLock Protection Engine Connector" + (" (Center)" if center else ""),
    }
    for conn in ext.get("connectors", []):
        conn["id"] = name + ".apelock"
        conn["description"] = {
            "zh": "本地 ApeLock MCP Server，提供 26 个源码保护与发版交付工具；需配合 apelock-protect-skill 使用",
            "en": "Local ApeLock MCP Server with 26 code-protection and delivery tools; requires apelock-protect-skill",
        }
    _write_json(pj_path, pj)

    rd_path = os.path.join(dst, "README.md")
    rd = _read(rd_path)
    rd = rd.replace(
        "- **技能 `apelock-protect`**：教助手按场景选工具、处理 base64 产物、对不可逆操作先确认。\n",
        "- **配套 Skill**：本包不含 Skill，请另装 `apelock-protect-skill` 获得工具选择、产物落盘与危险操作确认引导。\n")
    rd += ("\n---\n\n## 独立 Connector 包说明\n\n"
           "本包**只有 Connector**（`mcp.json` + `vendor/`），不含 `skills/`。"
           "若未安装 `apelock-protect-skill`，助手仍可调用 26 个工具，但缺少字段契约与危险操作确认引导。\n"
           f"发布 / 联系邮箱：`{EMAIL}`。\n")
    _write(rd_path, rd)
    return dst, src_name


def _zip_dir(base, zip_path):
    if os.path.exists(zip_path):
        os.remove(zip_path)
    os.makedirs(os.path.dirname(zip_path), exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for dp, dns, fns in os.walk(base):
            dns[:] = [d for d in dns if d not in ("__pycache__", ".pytest_cache")]
            for fn in sorted(fns):
                fp = os.path.join(dp, fn)
                arc = os.path.join(os.path.basename(base), os.path.relpath(fp, base))
                zf.write(fp, arc.replace("\\", "/"))


def _zip_skill_upload(skill_dir, zip_path):
    """技能市场上传形态：zip 根目录直接放 SKILL.md，并补齐市场要求的 frontmatter 字段。"""
    src = os.path.join(skill_dir, "skills", "apelock-protect", "SKILL.md")
    text = _read(src)
    lines = text.splitlines()
    bars = [i for i, line in enumerate(lines) if line.strip() == "---"]
    if len(bars) < 2:
        raise SystemExit("SKILL.md 缺少 frontmatter 分隔符")
    q = lambda s: json.dumps(s, ensure_ascii=False)  # JSON 双引号字符串即合法 YAML 双引号标量
    extra = [
        "version: " + q(VERSION),
        "display_name: " + q("ApeLock 代码保护"),
        "display_name_en: " + q("ApeLock Code Protection"),
        "description_zh: " + q("当用户需要保护 Python/Java/C# 源码、加密 AI 模型、签发或校验许可证、查看/发版/交付构建、查机器指纹或运营统计时使用。依赖单独安装的 ApeLock Connector 插件；缺少时按本技能 §0 自动完成安装配置与验证后继续执行。"),
        "description_en: " + q("Protect Python/Java/C# source code, encrypt AI models, issue or validate licenses, manage builds and releases, and query machine fingerprints via the ApeLock Connector plugin."),
    ]
    lines[bars[1]:bars[1]] = extra
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    if os.path.exists(zip_path):
        os.remove(zip_path)
    os.makedirs(os.path.dirname(zip_path), exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr("SKILL.md", payload)


def build_split(out_dir, full=False):
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    release_dir = os.path.dirname(out_dir)

    skill = build_skill_package(out_dir)
    conns = []
    for _, name, center, _ in CONNECTORS:
        conns.append(build_connector_package(out_dir, _, name, center, full))

    manifest = {
        "name": "workbuddy-plugins-local",
        "description": "ApeLock WorkBuddy Skill and Connector split release marketplace",
        "plugins": (
            [{"name": SKILL_NAME, "source": "./" + SKILL_NAME,
              "description": "ApeLock Skill 独立包：场景引导与产物契约，需另装 Connector",
              "version": VERSION}] +
            [{"name": n, "source": "./" + n, "description": d, "version": VERSION}
             for _, n, _, d in CONNECTORS]
        ),
    }
    _write_json(os.path.join(out_dir, ".codebuddy-plugin", "marketplace.json"),
                manifest)

    hits = []
    for p in [skill] + [c[0] for c in conns]:
        hits.extend(os.path.relpath(os.path.join(dp, fn), out_dir)
                    for dp, dns, fns in os.walk(p)
                    for fn in fns
                    if any(b in fn.lower() for b in FORBIDDEN) or fn.lower().endswith(".lic"))
    if hits:
        raise SystemExit("发布包含敏感文件，已中止: " + ", ".join(hits))

    zips = []
    # 技能市场上传形态：zip 根目录直接是 SKILL.md（平台解析要求）
    skill_upload_zip = os.path.join(release_dir, "%s-%s.zip" % (SKILL_NAME, VERSION))
    _zip_skill_upload(skill, skill_upload_zip)
    zips.append(skill_upload_zip)
    # 插件形态备份（带顶层目录与 plugin.json，供本地市场/插件包使用）
    skill_plugin_zip = os.path.join(release_dir, "%s-plugin-%s.zip" % (SKILL_NAME, VERSION))
    _zip_dir(skill, skill_plugin_zip)
    for p, _ in conns:
        zp = os.path.join(release_dir, "%s-%s.zip" % (os.path.basename(p), VERSION))
        _zip_dir(p, zp)
        zips.append(zp)

    _write(os.path.join(out_dir, "README.md"), f"""# ApeLock WorkBuddy Skill / Connector 分离发布包 v{VERSION}

发布 / 联系邮箱：**{EMAIL}**

按 WorkBuddy 插件 1.0.0 规范拆为 **1 个纯 Skill 包 + 2 个纯 Connector 包**，可分别上架 Skill 市场与连接器市场：

| 包 | 内容 | 独立可用 |
|---|---|---|
| `apelock-protect-skill/` | 仅 `skills/apelock-protect/SKILL.md` | ❌ 需另装 Connector |
| `apelock-code-protection-connector/` | `mcp.json` + `vendor/`（本地离线，26 工具） | ✅ 工具可调用，缺 Skill 引导 |
| `apelock-code-protection-center-connector/` | 同上 + 中心代理授权表单 | ✅ 工具可调用，缺 Skill 引导 |

zip 归档（位于 `release/`）：
""" + "\n".join("- `%s`" % os.path.basename(z) for z in zips) + f"""

> `apelock-protect-skill-{VERSION}.zip` 是**技能市场上架专用**：zip 根目录直接是 `SKILL.md`（平台解析要求，无插件壳、无顶层目录）；
> `apelock-protect-skill-plugin-{VERSION}.zip` 保留插件目录形态，供本地插件市场安装。

**推荐安装组合**：`apelock-protect-skill` + `apelock-code-protection-connector`（对外交付），
或 `apelock-protect-skill` + `apelock-code-protection-center-connector`（团队中心代理）。

生成形态：`{"--full（含 vendored Nuitka，AGPL-3.0）" if full else "--slim（S1-S3）"}`。
校验方式：`validate_plugin.py <包目录>` 0 error；Connector 按 `mcp.json` stdio 握手 26 工具。
详见 `docs/WORKBUDDY_RELEASE_PACKAGE.md`。
""")

    print("SPLIT RELEASE dir:", out_dir)
    for p in [skill] + [c[0] for c in conns]:
        print("  package:", os.path.basename(p))
    for z in zips:
        print("  zip    :", z, "%.2f MB" % (os.path.getsize(z) / (1024 * 1024)))
    print("  secrets: 0")
    return out_dir, zips


def main():
    ap = argparse.ArgumentParser(description="生成 Skill 与 Connector 分离的 WorkBuddy 发布包")
    ap.add_argument("--out", default=os.path.join(ROOT, "release", "workbuddy-split"))
    ap.add_argument("--full", action="store_true")
    args = ap.parse_args()
    build_split(args.out, full=args.full)
    return 0


if __name__ == "__main__":
    sys.exit(main())
