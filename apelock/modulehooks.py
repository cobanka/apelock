# -*- coding: utf-8 -*-
"""按模块脚本补丁（v1.11.72，对齐 PyArmor ``hooks/<module>.py``）。

与 ``--runtime-patch FILE`` 的区别：后者是**全局一个文件**，注入到每个
模块；本模块按模块路径查找 ``.hooks/`` 下的源码，只注入对应模块。

匹配规则（按优先级，命中第一个即停止）：

    ``pkg/card.py`` → ``.hooks/pkg.card.py`` → ``.hooks/pkg/card.py`` → ``.hooks/card.py``
    ``pkg/__init__.py`` → ``.hooks/pkg.__init__.py`` → ``.hooks/pkg.py``
                          → ``.hooks/pkg/__init__.py``

自动发现：从源文件/源目录向上找 ``.hooks``（最多 8 层），显式
``--hooks-dir DIR`` 或 ``APELOCK_HOOKS_DIR`` 优先。钩子源码是**构建期可信
代码**：语法错、future import、越界路径一律 fail-closed。
"""

import ast
import os
import tokenize

from .dataclasses_compat import replace as _dc_replace

DEFAULT_HOOK_DIR = ".hooks"
HOOKS_ENV = "APELOCK_HOOKS_DIR"


def discover_hooks_dir(explicit: str = "", start: str = "") -> str:
    """返回可用的 hooks 目录绝对路径；未找到返回空串。

    显式路径不存在时直接报错——静默忽略会让「写了 hook 但没生效」
    变成最难查的一类构建事故。
    """
    raw = explicit or os.environ.get(HOOKS_ENV, "")
    if raw:
        p = os.path.abspath(raw)
        if not os.path.isdir(p):
            raise ValueError("--hooks-dir 目录不存在: %s" % p)
        return p
    cur = os.path.abspath(start or os.getcwd())
    if os.path.isfile(cur):
        cur = os.path.dirname(cur)
    for _ in range(8):
        cand = os.path.join(cur, DEFAULT_HOOK_DIR)
        if os.path.isdir(cand):
            return cand
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return ""


def _dotted_from_rel(rel: str) -> str:
    stem = (rel or "").replace("\\", "/")
    if stem.lower().endswith(".py"):
        stem = stem[:-3]
    return stem.strip("/").replace("/", ".")


def find_hook(hooks_dir: str, module_rel: str,
              module_dotted: str = "") -> str:
    """在 hooks_dir 中找对应模块的 hook 路径，未命中返回空串。"""
    if not hooks_dir or not module_rel:
        return ""
    rel = module_rel.replace("\\", "/").strip("/")
    if rel.lower().endswith(".py"):
        rel = rel[:-3]
    if not rel:
        return ""
    dotted = module_dotted or _dotted_from_rel(rel)
    cands = [dotted + ".py"]
    if dotted.endswith(".__init__"):
        cands.append(dotted[:-len(".__init__")] + ".py")
        cands.append(rel + "/__init__.py")
    cands.append(rel + ".py")
    cands.append(os.path.basename(rel) + ".py")

    root = os.path.abspath(hooks_dir)
    seen = set()
    for cand in cands:
        if cand in seen:
            continue
        seen.add(cand)
        full = os.path.abspath(os.path.join(root, *cand.split("/")))
        try:
            inside = os.path.commonpath(
                [os.path.normcase(root), os.path.normcase(full)]) == \
                os.path.normcase(root)
        except ValueError:                      # 不同盘符（Windows）
            inside = False
        if not inside:
            continue
        if os.path.isfile(full):
            return full
    return ""


def load_hook(path: str) -> str:
    """读取并构建期校验 hook 源码；失败即抛异常（fail-closed）。"""
    with tokenize.open(path) as f:
        src = f.read()
    try:
        tree = ast.parse(src, path)
    except SyntaxError as e:
        raise ValueError("模块 hook 语法错误 %s: %s" % (path, e)) from None
    for node in tree.body:
        # 注入点位于模块 docstring/future import 之后；hook 自己再写
        # future import 会触发 SyntaxError，这里给出可操作的报错。
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            raise ValueError(
                "模块 hook %s 含 from __future__ import；钩子注入位置在"
                "模块体内部，不允许 future import" % path)
    try:
        compile(tree, path, "exec")
    except SyntaxError as e:
        raise ValueError("模块 hook 编译失败 %s: %s" % (path, e)) from None
    return src


def build_hook_source(src: str, path: str) -> str:
    """生成可拼进 prefix 的源码块（会被一起 marshal 加壳）。"""
    label = os.path.basename(path)
    body = src if not src or src.endswith("\n") else src + "\n"
    return ("\n# ---- ApeLock module hook: %s ----\n%s"
            "# ---- end module hook ----\n" % (label, body))


def attach_module_hook(opts, src_name: str):
    """按当前模块找到 hook 并挂到 Options 上；未命中则原样返回。"""
    if not getattr(opts, "hooks_dir", ""):
        return opts
    rel = getattr(opts, "module_rel", "") or os.path.basename(src_name)
    dotted = getattr(opts, "module_dotted", "") or \
        os.path.splitext(rel)[0].replace("\\", ".").replace("/", ".")
    path = find_hook(opts.hooks_dir, rel, dotted)
    if not path:
        return opts
    return _dc_replace(opts, module_hook=load_hook(path),
                       module_hook_path=path)
