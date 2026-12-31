#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 argparse 树生成 `docs/CLI参数完整手册.md` 的 ApeLock 部分（S1.3）。

用法::

    python scripts/gen_cli_docs.py            # 重写手册第一部分
    python scripts/gen_cli_docs.py --check    # 只检查同步性（漂移退出 1）

规则（docs/REFACTOR_PLAN_APELOCK_APEBOX.md S1.3 / §10）：
  * 第一部分（ApeLock）完全由 `apelock.cli_pkg._main_parser.build_parser()`
    遍历生成，禁止手改；
  * 第二部分（ApeBox，Rust 手写参数解析）保留现有手册中
    `## 第二部分：ApeBox` 之后的静态文本不变；
  * `--check` 与 `tests/test_cli_docs_sync.py` 只归一化版本号行，其余
    任何差异（命令/参数/帮助文本/默认值）都视为漂移。
"""
import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

MANUAL_REL = os.path.join("docs", "CLI参数完整手册.md")
PART2_MARK = "## 第二部分：ApeBox"
VERSION_RE = re.compile(r"版本 [0-9][0-9A-Za-z.+-]*")


def normalize(text):
    """版本号行归一化（仅用于同步比对，不用于写盘）。"""
    return VERSION_RE.sub("版本 X", text)


def _version():
    from apelock.packer import VERSION
    return VERSION


def _subparsers_action(parser):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action
    return None


def _choice_help(sub_action):
    out = {}
    for action in getattr(sub_action, "_choices_actions", []):
        name = getattr(action, "dest", "")
        if name:
            out[name] = getattr(action, "help", "") or ""
    return out


def _clean(text):
    return " ".join(str(text or "").split())


def _cell(text):
    return _clean(text).replace("|", "\\|") or "—"


def _fmt_default(action):
    if not action.option_strings:
        return "—"
    default = action.default
    if default is argparse.SUPPRESS or default is None:
        return "—"
    if isinstance(default, bool):
        return "`%s`" % ("True" if default else "False")
    if isinstance(default, (int, float)):
        return "`%s`" % default
    if isinstance(default, str):
        return "`%s`" % json.dumps(default, ensure_ascii=False)
    if isinstance(default, (list, tuple)):
        return "`%s`" % json.dumps(list(default), ensure_ascii=False)
    return "`%s`" % default


def _param_rows(parser):
    rows = []
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            continue
        if isinstance(action, argparse._HelpAction) or action.dest == "help":
            continue
        if action.help is argparse.SUPPRESS:
            continue
        if action.option_strings:
            name = ", ".join("`%s`" % opt for opt in action.option_strings)
        else:
            name = "`%s` *(位置参数)*" % (action.metavar or action.dest)
        desc = _cell(action.help) if action.help else "—"
        if action.choices:
            desc += " ｜ 可选: " + ", ".join(
                "`%s`" % c for c in action.choices)
        rows.append((name, desc, _fmt_default(action)))
    return rows


def _render_cmd(path, parser, parent_help, depth, out, counters):
    level = min(3 + 2 * depth, 6)
    title = ("apelock " + " ".join(path)) if depth == 0 else " ".join(path)
    out.append("%s `%s`" % ("#" * level, title))
    out.append("")
    desc = _clean(parser.description or parent_help)
    if desc:
        out.append(desc)
        out.append("")
    rows = _param_rows(parser)
    counters["commands"] += 1
    counters["params"] += len(rows)
    if not rows:
        out.append("_（无额外参数）_")
        out.append("")
    else:
        out.append("| 参数 | 说明 | 默认值 |")
        out.append("|---|---|---|")
        for name, desc_, default in rows:
            out.append("| %s | %s | %s |" % (name, desc_, default))
        out.append("")
    sub = _subparsers_action(parser)
    if sub is not None:
        sub_help = _choice_help(sub)
        for sname in sub.choices:
            _render_cmd(path + [sname], sub.choices[sname],
                        sub_help.get(sname, ""), depth + 1, out, counters)


def _global_line(ap):
    parts = []
    for action in ap._actions:
        if not action.option_strings or isinstance(action, argparse._HelpAction):
            continue
        opts = action.option_strings
        if opts == ["--version"]:
            parts.append("`--version`（版本号）")
        elif opts == ["--profile"]:
            parts.append("`--profile FILE`（性能采样）")
        else:
            parts.append("`%s`" % ", ".join(opts))
    return "全局参数：" + "、".join(parts) + "。"


def render_part1():
    """渲染第一部分（ApeLock），返回 (text, counters)。

    生成时临时移除 `APELOCK_PACK_FORMAT`：该环境变量会改变 `pack --format`
    的默认值（测试/CI 逃生舱），手册必须记录产品默认值而非运行环境影响。
    """
    from apelock.cli_pkg._main_parser import build_parser
    old_fmt = os.environ.pop("APELOCK_PACK_FORMAT", None)
    try:
        ap = build_parser()
    finally:
        if old_fmt is not None:
            os.environ["APELOCK_PACK_FORMAT"] = old_fmt
    top_sub = _subparsers_action(ap)
    if top_sub is None:
        raise ValueError("apelock parser 缺少子命令")
    top_help = _choice_help(top_sub)
    counters = {"commands": 0, "params": 0}
    out = []
    for name in top_sub.choices:
        _render_cmd([name], top_sub.choices[name], top_help.get(name, ""),
                    0, out, counters)
    index_rows = [(name, _cell(top_help.get(name) or
                               (top_sub.choices[name].description or "")))
                  for name in top_sub.choices]
    head = [
        "# ApeLock & ApeBox 完整使用说明",
        "",
        "> 第一部分 ApeLock 由 argparse 定义自动生成（版本 %s）；"
        "第二部分 ApeBox 是独立 Rust CLI（v1.0.0，手写参数解析），由 "
        "`apebox/crates/apebox-cli/src/main.rs` 静态整理。两者共享同一套 "
        "Ed25519 密钥 / .lic 许可证 / 机器指纹。" % _version(),
        "",
        "## 第一部分：ApeLock（Python CLI）",
        "",
        "命令格式：`apelock <命令> [子命令] [参数]`。",
        "",
        _global_line(ap),
        "",
        "共 **%d** 条命令（含子命令）、**%d** 个参数定义"
        "（不含 `-h/--help` 与全局参数）。" % (counters["commands"],
                                               counters["params"]),
        "",
        "## 命令索引",
        "",
        "| 命令 | 说明 |",
        "|---|---|",
    ]
    for name, desc in index_rows:
        head.append("| `apelock %s` | %s |" % (name, desc))
    head += ["", "## 参数详解", ""]
    return "\n".join(head + out), counters


def render(existing_text):
    """返回新的手册全文：重算第一部分 + 保留第二部分静态文本。"""
    idx = existing_text.find(PART2_MARK)
    if idx < 0:
        raise ValueError("现有手册缺少第二部分标记：%s" % PART2_MARK)
    part1, _counters = render_part1()
    tail = existing_text[idx:]
    return part1.rstrip("\n") + "\n\n" + tail.lstrip("\n")


def _read(path):
    with open(path, "r", encoding="utf-8", newline="") as f:
        text = f.read()
    return text.replace("\r\n", "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=os.path.join(ROOT, MANUAL_REL),
                    help="手册路径（默认 docs/CLI参数完整手册.md）")
    ap.add_argument("--check", action="store_true",
                    help="只比对不同步性，不写盘（漂移退出 1）")
    args = ap.parse_args(argv)
    if not os.path.isfile(args.out):
        print("gen_cli_docs: 找不到手册：%s" % args.out, file=sys.stderr)
        return 2
    existing = _read(args.out)
    try:
        new = render(existing)
    except Exception as e:                          # noqa: BLE001
        print("gen_cli_docs: 生成失败：%s" % e, file=sys.stderr)
        return 2
    if args.check:
        if normalize(new) == normalize(existing):
            print("gen_cli_docs: OK（手册与 argparse 树同步）")
            return 0
        old_lines = existing.splitlines()
        new_lines = new.splitlines()
        shown = 0
        for i in range(max(len(old_lines), len(new_lines))):
            a = old_lines[i] if i < len(old_lines) else "<EOF>"
            b = new_lines[i] if i < len(new_lines) else "<EOF>"
            if a != b:
                print("  line %d:\n    - %s\n    + %s" % (i + 1, a, b))
                shown += 1
                if shown >= 5:
                    break
        print("gen_cli_docs: 手册已漂移，请运行 python scripts/gen_cli_docs.py")
        return 1
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(new)
    print("gen_cli_docs: 已生成 %s" % args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
