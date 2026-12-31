# -*- coding: utf-8 -*-
"""
ApeLock 猿锁 · import 提取模块
================================
将源码「模块顶层」的 import 语句提取出来，重新生成到混淆产物的
加载器头部。作用有两个：

1. **PyInstaller / Nuitka 兼容**：混淆后 payload 是 marshal 字节码，
   静态分析看不到任何依赖；把顶层 import 明文保留在产物中，
   打包工具（PyInstaller / Nuitka / cx_Freeze）才能正确追踪第三方库。
2. **依赖可见性**：使用者拿到产物也能看出需要 pip install 什么。

仅提取「模块顶层」的 import：
- 语义零改动 —— 顶层 import 本来就是无条件执行的，二次 import 命中缓存无副作用
- 函数内部的延迟 import 保持原位，避免循环导入 / 启动行为改变
"""

import ast


def _render_import(node: ast.AST) -> str:
    """把 Import / ImportFrom 节点还原成单行源码（不依赖 3.9+ unparse）。"""
    names = []
    for alias in node.names:
        names.append(alias.name + (f" as {alias.asname}" if alias.asname else ""))
    if isinstance(node, ast.Import):
        return "import " + ", ".join(names)
    module = "." * (getattr(node, "level", 0) or 0) + (node.module or "")
    return f"from {module} import " + ", ".join(names)


def extract_top_level_imports(tree: ast.AST) -> list:
    """按原始顺序提取模块顶层 import / from-import 语句文本（去重）。"""
    lines = []
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            # __future__ 只影响编译选项，不是运行期依赖；写进加载器头部
            # 还会触发 "must occur at the beginning of the file"。
            if (isinstance(node, ast.ImportFrom)
                    and node.module == "__future__"):
                continue
            try:
                text = _render_import(node)
            except Exception:
                # 防御性兜底：极端节点也不应让整次混淆失败
                continue
            lines.append((getattr(node, "lineno", 0), text))
    lines.sort(key=lambda t: t[0])

    seen = set()
    out = []
    for _, text in lines:
        if text not in seen:
            seen.add(text)
            out.append(text)
    return out


def format_imports_block(import_lines: list, indent: str = "# ") -> str:
    """把 import 行拼成加载器中的代码块；空列表返回空串。"""
    if not import_lines:
        return ""
    header = f"{indent}---- 保留原始顶层 import（供 PyInstaller / Nuitka 依赖分析）----"
    body = "\n".join(import_lines)
    return f"{header}\n{body}"
