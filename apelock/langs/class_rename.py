# -*- coding: utf-8 -*-
"""跨文件类名重命名（v1.6，Java/C#，保守符号表）。

策略（对标 apelock Python RFT 的"宁可少改，不可改错"）：
1. 扫描目录内全部 .java/.cs，收集类声明（`class X` / `interface X` /
   `record X` / `enum X`）；
2. 候选 = 声明唯一（全项目仅一处声明）且：
   - 不与所在文件基名相同（Java public class 绑定文件名）；
   - 不在保留名单（Object/String/List 等常见反射/序列化目标由调用方
     传入 exclude）；
   - 名字长度 ≥ 4（避免误伤短通用词）；
3. 重命名：对全部文件中**独立标识符 token** 等于该类名的位置替换为
   随机名（词法层，与既有 clike 管线一致的 token 流改写）；
4. 明确边界：字符串/注解值中的类名（反射 Class.forName("X")）不改
   ——调用方须自测反射路径；泛型/静态导入中同名 token 会被一致替换
   （这正是跨文件一致性的含义）。

返回 (输出文件映射, 重命名映射)；由 langs.obfuscate_source 的
rename_classes 参数消费（与 strings/rename 复用同一词法层）。
"""

import os

_DECL_KEYWORDS = ("class", "interface", "record", "enum")


def scan_class_decls(files_tokens):
    """files_tokens: [(path, tokens)] → {类名: 声明次数} 与 {类名: 文件}。"""
    decl_count = {}
    decl_file = {}
    for path, tokens in files_tokens:
        # 声明扫描用紧凑流：去注释/空白（class 与名字之间夹 ws token）
        sig = [t for t in tokens
               if t.kind not in ("comment", "ws")]
        n = len(sig)
        for i, t in enumerate(sig):
            if t.text in _DECL_KEYWORDS and i + 1 < n \
                    and sig[i + 1].kind == "ident":
                name = sig[i + 1].text
                decl_count[name] = decl_count.get(name, 0) + 1
                decl_file.setdefault(name, path)
    return decl_count, decl_file


def build_rename_map(decl_count, decl_file, exclude=(), rng=None,
                     min_len=4):
    """生成 {原名: 新名}（唯一声明 + 保守过滤）。"""
    import string
    excluded = set(exclude or ())
    out = {}
    for name, cnt in decl_count.items():
        if cnt != 1:
            continue
        base = os.path.basename(decl_file[name])
        stem = os.path.splitext(base)[0]
        if name == stem:                 # Java public class 绑定文件名
            continue
        if name in excluded or len(name) < min_len:
            continue
        for _ in range(128):
            new = "_C" + "".join(rng.choice(string.ascii_lowercase
                                            + string.digits)
                                 for _ in range(8)) if rng else name
            if new not in decl_count and new not in out.values():
                out[name] = new
                break
    return out


def apply_class_renames(tokens, rename_map):
    """token 流内替换标识符（字符串/注释 token 不动）。返回替换数。"""
    n = 0
    for t in tokens:
        if t.kind == "ident" and t.text in rename_map:
            t.text = rename_map[t.text]
            n += 1
    return n


def rename_classes_in_dir(files_tokens, exclude=(), rng=None):
    """一站式：扫描 + 建映射 + 全量替换（原地改 token）。

    files_tokens: [(path, tokens)]（词法由调用方产出，复用 langs.lex）
    返回 (rename_map, {path: 替换数})。
    """
    decl_count, decl_file = scan_class_decls(files_tokens)
    rename_map = build_rename_map(decl_count, decl_file, exclude, rng)
    counts = {}
    for path, tokens in files_tokens:
        counts[path] = apply_class_renames(tokens, rename_map)
    return rename_map, counts
