#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对外声明门禁：只拦「第一人称能力声明」里的禁用表述。

规则来源唯一：``docs/CLAIMS.md`` 第 2 节表格的「禁止说法」列。
扫描范围：``docs/**/*.md`` 与根目录 ``README.md``（CLAIMS.md 自身除外，
它本来就要列出禁用词）。

避免误伤：历史附录与对标文档里会出现「Virbox 有内核级防护」这类
**描述对方**的表述；门禁只在句子没有竞品语境（Virbox / VBP / PyArmor /
竞品 / 对手 / 对方）时才判违规。第一人称标志（ApeLock / ApeBox /
我们 / 本产品 / 本工具）会取消竞品豁免，防止把违规话术塞进对标句。
"""
import argparse
import os
import re
import sys

FORBIDDEN_TABLE = re.compile(r"^\|\s*(X-\d+)\s*\|")

COMPETITOR_WORDS = ("Virbox", "VBP", "PyArmor", "竞品", "对手", "对方")
FIRST_PERSON = ("ApeLock", "ApeBox", "我们", "本产品", "本工具", "本项目")


def load_forbidden(claims_path: str) -> list:
    """从 CLAIMS.md 的禁止表述表读取 (编号, 说法) 列表。"""
    out = []
    with open(claims_path, encoding="utf-8") as f:
        for line in f:
            if not FORBIDDEN_TABLE.match(line):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) < 2:
                continue
            cell = cells[1].strip()
            phrases = re.findall(r"「([^」]+)」|“([^”]+)”|\"([^\"]+)\"",
                                 cell)
            values = [a or b or c for a, b, c in phrases]
            if not values:
                values = [cell.strip("「」“”\"' ")]
            for value in values:
                if value:
                    out.append((cells[0], value))
    if not out:
        raise ValueError("CLAIMS.md 未解析到禁用表述表（检查 X-## 行）")
    return out


def _is_competitor_context(line: str) -> bool:
    if not any(w in line for w in COMPETITOR_WORDS):
        return False
    return not any(w in line for w in FIRST_PERSON)


def scan(root: str, forbidden, claims_rel: str = "docs/CLAIMS.md") -> list:
    """扫描 Markdown，返回 (路径, 行号, 编号, 说法, 原文) 列表。"""
    violations = []
    files = []
    docs = os.path.join(root, "docs")
    if os.path.isdir(docs):
        for base, _dirs, names in os.walk(docs):
            for name in names:
                if name.lower().endswith(".md"):
                    files.append(os.path.join(base, name))
    readme = os.path.join(root, "README.md")
    if os.path.isfile(readme):
        files.append(readme)

    skip_path = os.path.normcase(os.path.abspath(
        os.path.join(root, claims_rel)))
    for path in sorted(files):
        if os.path.normcase(os.path.abspath(path)) == skip_path:
            continue
        in_fence = False
        with open(path, encoding="utf-8", errors="replace") as f:
            for lineno, line in enumerate(f, 1):
                if line.lstrip().startswith("```"):
                    in_fence = not in_fence
                    continue
                if in_fence or _is_competitor_context(line):
                    continue
                for code, phrase in forbidden:
                    if phrase in line:
                        violations.append((os.path.relpath(path, root),
                                           lineno, code, phrase,
                                           line.strip()))
    return violations


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=".", help="仓库根目录")
    ap.add_argument("--claims", default="docs/CLAIMS.md",
                    help="CLAIMS.md 相对 root 的路径")
    args = ap.parse_args(argv)

    claims = os.path.join(args.root, args.claims)
    try:
        forbidden = load_forbidden(claims)
    except (OSError, ValueError) as e:
        print("claims-gate: 无法读取禁用表述表: %s" % e)
        return 2
    violations = scan(args.root, forbidden, args.claims)
    if violations:
        print("claims-gate: 发现 %d 处禁用表述（第一人称能力声明）:"
              % len(violations))
        for path, lineno, code, phrase, text in violations:
            print("  %s:%d [%s] %s\n    %s"
                  % (path, lineno, code, phrase, text[:160]))
        return 1
    print("claims-gate: OK（%d 条禁用表述，未发现第一人称违规）"
          % len(forbidden))
    return 0


if __name__ == "__main__":
    sys.exit(main())
