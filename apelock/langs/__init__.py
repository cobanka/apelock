# -*- coding: utf-8 -*-
"""多语言源码混淆后端注册表。"""

import hashlib
import os
import random

from ..compat import randbytes
from .base import LangResult
from .csharp import CSHARP
from .java import JAVA
from .clike import lex, _significant
from .clike_arith import helper_source as _arith_helper_source
# P1：clike arith 升级为表达式 AST 判定（旧 token 级实现保留给既有测试）
from .clike_expr import encrypt_ints_ast as _encrypt_ints
from .clike_flatten import flatten_source as _flatten_source
from .clike_strings import (_encrypt_strings, _fresh_name,
                            _namespace_at_end, _reconstruct)
from .clike_rename import rename_tokens

_CONFIGS = {"java": JAVA, "csharp": CSHARP}
_EXT = {".py": "python", ".pyw": "python",
        ".java": "java", ".cs": "csharp"}


def _file_seed(seed, src_name):
    """同一 --seed 下为每个文件派生不同种子，避免注入类同名冲突。"""
    if seed is None:
        return None
    tag = hashlib.sha256((src_name or "").encode("utf-8")).digest()
    return (int(seed) ^ int.from_bytes(tag[:8], "big")) & 0xFFFFFFFFFFFFFFFF


def detect_language(path):
    """按扩展名判断语言；未知返回 None。"""
    return _EXT.get(os.path.splitext(path or "")[1].lower())


def language_extensions(lang):
    if lang == "python":
        return (".py", ".pyw")
    if lang in _CONFIGS:
        return _CONFIGS[lang].extensions
    return ()


def structure_ok(src, lang):
    """轻量结构检查：括号是否配对（字符串/注释内的括号不计）。"""
    cfg = _CONFIGS.get(lang)
    if cfg is None:
        return True
    sig = _significant(lex(src, cfg))
    pairs = {")": "(", "]": "[", "}": "{"}
    stack = []
    for t in sig:
        if t.text in ("(", "[", "{"):
            stack.append(t.text)
        elif t.text in pairs:
            if not stack or stack.pop() != pairs[t.text]:
                return False
    return not stack


def obfuscate_sources(files, lang, *, strings=False, rename=False,
                      rename_params=False, rename_classes=False, seed=None,
                      keep_comments=False, exclude_classes=(),
                      arith=False, flatten=False):
    """多文件混淆（v1.6）：先做跨文件类名重命名（保守符号表），
    再逐文件走既有管线。files: [(name, src_text)]。

    返回 [(name, LangResult)]；跨文件映射在各结果的 warnings[0] 汇报。
    """
    from .clike import lex
    from .class_rename import rename_classes_in_dir
    import random as _random
    cfg = _CONFIGS.get(lang)
    if cfg is None:
        raise ValueError(f"不支持的语言: {lang}")
    tokenized = [(name, lex(text, cfg)) for name, text in files]
    class_map = {}
    if rename_classes:
        rng = _random.Random(_file_seed(seed, "classes"))
        class_map, counts = rename_classes_in_dir(
            tokenized, exclude=exclude_classes, rng=rng)
        if not class_map:
            pass
    out = []
    for name, tokens in tokenized:
        text = "".join(t.text for t in tokens)
        lr = obfuscate_source(
            text, name, lang, strings=strings, rename=rename,
            rename_params=rename_params, seed=seed,
            keep_comments=keep_comments, arith=arith, flatten=flatten)
        if class_map:
            lr.warnings.insert(
                0, "跨文件类名重命名 ×%d：%s" % (
                    len(class_map),
                    ", ".join("%s→%s" % kv for kv in
                              list(class_map.items())[:5])))
        out.append((name, lr))
    return out


def obfuscate_source(src_text, src_name, lang, *, strings=False,
                     rename=False, rename_params=False, seed=None,
                     keep_comments=False, arith=False, flatten=False):
    """混淆 Java / C# 源码，返回 LangResult。"""
    cfg = _CONFIGS.get(lang)
    if cfg is None:
        raise ValueError(f"不支持的语言: {lang}")

    rng = random.Random(_file_seed(seed, src_name))
    tokens = lex(src_text, cfg)
    sig = _significant(tokens)
    warnings = []

    used = {t.text for t in sig if t.kind == "ident"}
    helper_name = _fresh_name(rng, used)
    used.add(helper_name)
    key = randbytes(rng, 16)

    namespace = _namespace_at_end(sig, cfg)
    n_strings = 0
    n_arith = 0
    arith_table = None
    arith_helper = None
    helper_needed = False
    if strings:
        if lang == "java" and os.path.basename(src_name) in (
                "module-info.java", "package-info.java"):
            warnings.append(
                f"{os.path.basename(src_name)} 不能注入辅助类，已跳过字符串加密")
        else:
            n_strings = _encrypt_strings(tokens, sig, cfg, rng, helper_name,
                                         key, namespace, warnings)
            helper_needed = n_strings > 0

    n_renamed = 0
    if rename:
        n_renamed = rename_tokens(tokens, sig, cfg, rng,
                                  {helper_name}, warnings,
                                  rename_params=rename_params)

    # v1.11.24：整数常量算术混淆（arith 的 clike 移植）
    if arith and lang in ("java", "csharp"):
        arith_helper = _fresh_name(rng, used)
        used.add(arith_helper)
        n_arith, arith_table = _encrypt_ints(
            tokens, sig, cfg, rng, namespace, warnings, used,
            arith_helper)

    # P1：控制流平坦化放在 arith 之后——arith 改写的解码调用也会被
    # 状态机原样搬进 case 块，不需要二次解析。
    n_flatten = 0
    if flatten and lang in ("java", "csharp"):
        n_flatten = _flatten_source(tokens, sig, cfg, rng, used, warnings)

    out = _reconstruct(tokens, keep_comments)
    if helper_needed:
        out = out.rstrip() + "\n" + cfg.helper_source(key, helper_name)
    if arith_helper and n_arith > 0:
        out = out.rstrip() + "\n" + _arith_helper_source(
            arith_helper, lang, arith_table)

    if not structure_ok(out, lang):
        warnings.append("结构检查未通过：括号可能不平衡，请人工复核")

    return LangResult(output=out, lang=lang, n_strings=n_strings,
                      n_renamed=n_renamed, n_arith=n_arith,
                      n_flatten=n_flatten, warnings=warnings)
