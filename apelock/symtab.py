# -*- coding: utf-8 -*-
"""
ApeLock 猿锁 · 跨模块符号表（RFT，加固项 5）
=============================================
解决的问题
-----------
原 `--rename` 只做「函数体内局部变量」重命名（各文件独立、互不感知）。
跨模块调用（如 `from ..app import get_registry`）的函数名/类名保持明文，
反编译后语义一眼可读。

本模块实现**两趟、跨文件一致**的模块级符号重命名：

    pass 1  scan_tree()  —— 扫描全部文件，建立模块索引与符号定义表
    pass 2  build_map()  —— 统一分配新名（同一 (文件, 名字) 唯一映射）
    pass 3  rename_file()—— 用同一张表改写每个文件的 AST

安全边界（宁可少改，不可改错）
------------------------------
**只重命名**：模块级 def / async def / class / 顶层赋值名。

**绝不重命名**（这是规避真实事故的关键）：
- 所有形参名与关键字实参名 —— 跨模块 `f(param=x)` 的 param 即形参，
  改了必崩；Pydantic / FastAPI 大量依赖 kwargs
- 类属性与实例属性（Pydantic 字段名、ORM 列名、JSON key 都在这里）
- 局部变量（由既有 `--rename` 负责）
- 装饰器名、基类名的**引用侧**（可能是外部符号）

**命中任一条件即放弃该符号**：
1. dunder（`__x__`）或下划线开头（弱私有 / 反射取用概率高）
2. 出现在 `__all__` 列表
3. 在任何文件中作为**字符串常量**出现（getattr/setattr、SQL、路由键、
   `Depends()`、注册表、日志分类名…… 一律保守放弃）
4. 名字与内置名 / 关键字 / 本包内模块名 / import 别名冲突
5. 该名字在本包内被 ≥2 个文件定义为模块级符号，且存在跨文件 import
   —— 无法判定来源，保守放弃
6. 该名字被用作类的基类或装饰器引用（可能是外部同名符号）
7. 该名字出现在任何 `ast.Attribute` 的 attr 中，且无法证明它指向本包符号
   （见 `_attr_blocklist`）

跨模块引用如何同步
------------------
- `from .mod import NAME` / `from pkg.mod import NAME`：解析 mod 到具体文件，
  按 (文件, NAME) 取新名，同时改写 import 别名与本地使用点
- `import pkg.mod as m` + `m.NAME` ：记录别名 → 模块文件，改写 Attribute.attr
"""
import ast
import builtins
import keyword
import os
import re

from .compat import ast_is_str_const, ast_const_value

_BUILTIN_NAMES = set(dir(builtins))
_KEYWORDS = set(keyword.kwlist) | set(getattr(keyword, "softkwlist", ()))


# ------------------------------------------------------------------ 模块索引

def build_module_index(srcdir: str) -> tuple:
    """扫描 srcdir，返回 (index, alias)。

    index : {点分模块名: 绝对路径}，模块名以 srcdir 的目录名作为根包，
            例如 srcdir=.../testpkg → "testpkg"、"testpkg.core_mod"、
            "testpkg.routers.devices"。根包必须登记，否则顶层 __init__.py
            无法参与相对导入解析（首版实现就栽在这里）。
    alias : {去根前缀的点分名: 路径}，用于宽松匹配绝对导入写法
            （如代码里写 `from recycler_server.db import ...`，而 srcdir
            目录名恰为 recycler_server 时两者一致；不一致时靠 alias 兜底）。
    """
    index, alias = {}, {}
    srcdir = os.path.abspath(srcdir)
    root_name = os.path.basename(srcdir)
    for dirpath, dirs, files in os.walk(srcdir):
        dirs[:] = [d for d in dirs
                   if d not in ("__pycache__", "locked", ".git", "out_of_scope")
                   and not d.startswith(".")]
        for fn in files:
            if not fn.endswith(".py"):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, srcdir)
            parts = rel[:-3].split(os.sep)
            is_init = parts[-1] == "__init__"
            if is_init:
                parts = parts[:-1]
                if not parts:                 # 顶层 __init__.py = 根包
                    index[root_name] = full
                    alias[root_name] = full
                    continue
            mod = ".".join([root_name] + parts)
            index[mod] = full
            alias[".".join(parts)] = full
    return index, alias


def _index_name(index: dict, alias: dict, name: str):
    """把 alias 里的相对模块名解析成 index 的规范键。"""
    if name in index:
        return name
    path = alias.get(name)
    if not path:
        return None
    path = os.path.abspath(path)
    for mod, full in index.items():
        if os.path.abspath(full) == path:
            return mod
    return None


def _resolve(index: dict, alias: dict, cur_mod: str, level: int, mod: str):
    """把 `from ..x.y import z` 解析成 index 里的点分模块名。

    语义对齐 CPython：模块 a.b.c 中
        level=1 → 包上下文 a.b      level=2 → a      level=3 → 顶层
    __init__.py 自身就代表所在包，因此不再退一层。
    """
    if level == 0:
        return _index_name(index, alias, mod)
    if not cur_mod:
        return None
    pkg_parts = cur_mod.split(".")
    if cur_mod in index and _is_pkg(index, cur_mod):
        base = pkg_parts          # __init__.py 自身即包
    else:
        base = pkg_parts[:-1]     # 普通模块：父包
    up = level - 1
    if up:
        base = base[:len(base) - up] if len(base) > up else []
    if not base:
        return None
    target = ".".join(base + ([mod] if mod else []))
    if target in index:
        return target
    t2 = ".".join(base[1:] + ([mod] if mod else [])) if len(base) > 1 else ""
    return _index_name(index, alias, t2) if t2 else None


def _is_pkg(index: dict, mod: str) -> bool:
    return index.get(mod, "").endswith("__init__.py")


def _file_to_mod(index: dict, path: str) -> str:
    p = os.path.abspath(path)
    for m, f in index.items():
        if os.path.abspath(f) == p:
            return m
    return os.path.basename(p)[:-3]


# ------------------------------------------------------------------ pass 1

class _Scanner(ast.NodeVisitor):
    """收集单文件的符号定义与「禁用证据」。"""

    def __init__(self):
        self.path = ""
        self.defined = set()        # 模块级 def/class/赋值名
        self.strings = set()        # 全部字符串常量
        self.in_all = set()         # __all__ 里出现的名字
        self.dyn = set()            # getattr/… 的字符串参数与 global 声明
        self.imports = []           # [(level, module, [(name, asname)])]
        self.aliases = {}           # {模块别名: (level, module)}
        self.attrs = set()          # 所有 Attribute.attr（保守证据）
        self.base_or_deco = set()   # 基类 / 装饰器引用的名字
        self.star_imports = []      # [(level, module)]
        self.classes = {}           # {类名: {methods, attrs, bases, decorators}}
        self.attr_refs = []         # [(文件, 所在类或'', base名, attr)]
        self.name_loads = set()     # 所有 Load 上下文的裸名字
        self.class_stack = []

    # ---- 字符串常量：任何符号名出现在字符串里就放弃该符号 ----
    def visit_Constant(self, node):
        if isinstance(node.value, str):
            self.strings.add(node.value)
        self.generic_visit(node)

    def visit_Str(self, node):
        """3.6/3.7 旧式字符串节点（3.8+ 由 visit_Constant 接管）。"""
        self.strings.add(node.s)
        self.generic_visit(node)

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load):
            self.name_loads.add(node.id)
        self.generic_visit(node)

    def visit_ImportFrom(self, node):
        self.imports.append((node.level or 0, node.module or "",
                             [(a.name, a.asname) for a in node.names]))
        if any(a.name == "*" for a in node.names):
            self.star_imports.append((node.level or 0, node.module or ""))
        self.generic_visit(node)

    def visit_Import(self, node):
        for a in node.names:
            self.aliases[a.asname or a.name.split(".")[0]] = (0, a.name)
        self.generic_visit(node)

    def visit_Attribute(self, node):
        self.attrs.add(node.attr)
        base = node.value
        base_id = base.id if isinstance(base, ast.Name) else ""
        self.attr_refs.append(
            (self.path,
             self.class_stack[-1] if self.class_stack else "",
             base_id, node.attr))
        self.generic_visit(node)

    def visit_ClassDef(self, node):
        info = {
            "methods": set(),
            "attrs": set(),
            "bases": [],
            "decorators": set(),
            "decorated": bool(node.decorator_list),
            "method_decorators": {},
        }
        for b in node.bases:
            if isinstance(b, ast.Name):
                info["bases"].append(b.id)
                self.base_or_deco.add(b.id)
            elif isinstance(b, ast.Attribute):
                info["bases"].append("<attr>")
        for d in node.decorator_list:
            if isinstance(d, ast.Name):
                info["decorators"].add(d.id)
                self.base_or_deco.add(d.id)
            elif isinstance(d, ast.Attribute):
                info["decorators"].add("<attr>")
        for stmt in node.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                info["methods"].add(stmt.name)
                decos = set()
                for d in stmt.decorator_list:
                    if isinstance(d, ast.Name):
                        decos.add(d.id)
                        info["decorators"].add(d.id)
                        self.base_or_deco.add(d.id)
                    elif isinstance(d, ast.Attribute):
                        decos.add(d.attr)
                info["method_decorators"][stmt.name] = decos
            elif isinstance(stmt, ast.Assign):
                for t in stmt.targets:
                    if isinstance(t, ast.Name):
                        info["attrs"].add(t.id)
            elif isinstance(stmt, ast.AnnAssign) and isinstance(
                    stmt.target, ast.Name):
                info["attrs"].add(stmt.target.id)
        self.classes[node.name] = info
        self.class_stack.append(node.name)
        self.generic_visit(node)
        self.class_stack.pop()
        return node

    def _scan_scope(self, node):
        """模块级 or 类体：收集定义名（不下潜到函数体）。"""
        for stmt in getattr(node, "body", []):
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                self.defined.add(stmt.name)
                if isinstance(stmt, ast.ClassDef):
                    # 只记录类名本身；**不下潜类体** —— 方法名与类属性名
                    # 一旦改名，`obj.method()` 这类 Attribute 引用无法同步
                    # （Attribute.attr 只在确认指向本包模块时才改），必然断裂。
                    # Pydantic 字段、ORM 列名也都在类体里，本就不该动。
                    for b in stmt.bases:
                        if isinstance(b, ast.Name):
                            self.base_or_deco.add(b.id)
                    for d in stmt.decorator_list:
                        if isinstance(d, ast.Name):
                            self.base_or_deco.add(d.id)
            elif isinstance(stmt, ast.Assign):
                for t in stmt.targets:
                    if isinstance(t, ast.Name):
                        self.defined.add(t.id)
                    elif isinstance(t, ast.Tuple):
                        for e in t.elts:
                            if isinstance(e, ast.Name):
                                self.defined.add(e.id)
            elif isinstance(stmt, ast.AnnAssign) and isinstance(
                    stmt.target, ast.Name):
                self.defined.add(stmt.target.id)

    def visit_Module(self, node):
        self._scan_scope(node)
        for stmt in node.body:
            if isinstance(stmt, ast.Assign):
                for t in stmt.targets:
                    if isinstance(t, ast.Name) and t.id == "__all__":
                        if isinstance(stmt.value, (ast.List, ast.Tuple)):
                            for e in stmt.value.elts:
                                key = ast_const_value(e)
                                if isinstance(key, str):
                                    self.in_all.add(key)
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                for d in stmt.decorator_list:
                    if isinstance(d, ast.Name):
                        self.base_or_deco.add(d.id)
        self.generic_visit(node)


def scan_source(src: str) -> _Scanner:
    sc = _Scanner()
    sc.visit(ast.parse(src))
    return sc


# ------------------------------------------------------------------ pass 2

def _matches(name, patterns):
    for pat in patterns or ():
        if not pat:
            continue
        try:
            if re.search(pat, name):
                return True
        except re.error:
            if pat == name:
                return True
    return False


def _imported_classes(scans, index, alias, path):
    """{本地类名/别名: (目标文件, 原类名)}，用于跨文件 Class.member 解析。"""
    sc = scans.get(path)
    if sc is None:
        return {}
    cur_mod = _file_to_mod(index, path)
    out = {}
    for level, mod, names in sc.imports:
        target = _resolve(index, alias, cur_mod, level, mod)
        if not target or target not in index:
            continue
        tfile = os.path.abspath(index[target])
        tscan = scans.get(tfile)
        if tscan is None:
            continue
        for nm, asn in names:
            if nm == "*":
                continue
            if nm in tscan.classes:
                out[asn or nm] = (tfile, nm)
    return out


def _member_safe(path, cls, member, scans, imported_classes,
                 all_attr_refs, all_strings, all_name_loads,
                 subclassed, exclude_patterns):
    """判断一个方法/类属性是否能在全项目范围内安全重命名。"""
    info = scans[path].classes[cls]
    if info.get("decorated"):
        return False, "class-decorator"
    if any(b not in ("", "object") for b in info.get("bases", ())):
        return False, "has-base"
    if (path, cls) in subclassed:
        return False, "subclassed"
    if member.startswith("_") or member.endswith("__"):
        return False, "dunder/private"
    if member in _BUILTIN_NAMES or member in _KEYWORDS:
        return False, "builtin/keyword"
    if _matches(member, exclude_patterns):
        return False, "rft-exclude"
    if any(member in s for s in all_strings):
        return False, "string-literal"
    if member in all_name_loads:
        return False, "bare-name"
    decos = info.get("method_decorators", {}).get(member, set())
    if decos - {"staticmethod", "classmethod"}:
        return False, "member-decorator"
    for rpath, rclass, base_id, attr in all_attr_refs:
        if attr != member:
            continue
        if base_id in ("self", "cls"):
            if rclass != cls:
                return False, "self-in-other-class"
            continue
        if not base_id:
            return False, "unknown-base"
        # Class.member：只允许指向同一个类（本文件或 import 别名）
        if rpath == path and base_id == cls:
            continue
        if imported_classes.get(rpath, {}).get(base_id) == (path, cls):
            continue
        return False, "class-attribute"
    return True, ""


def build_map(scans: dict, index: dict, rng, alias: dict = None,
              exclude_mod_names=True, rename_methods=False,
              rename_attributes=False, rft_all=False,
              exclude_patterns=(), return_members=False,
              keep_public_names=False):
    """扫描结果 → 重命名映射。

    返回 (mapping, stats)；return_members=True 时返回
    (mapping, member_map, stats)。

    mapping      {(文件路径, 原名): 新名}
    member_map   {(文件路径, 类原名, 成员原名): 新名}

    keep_public_names: ``dir --keep-names`` 的包级语义——``__all__`` 导出名
    与包 ``__init__.py`` 的 re-export 名一律不参与 RFT（即使 rft_all=True），
    保证外部 ``from pkg import X`` / ``from pkg import *`` 仍然可用。
    """
    alias = alias or {}
    # 1) 汇总全局证据
    all_strings = set()
    all_attrs = set()
    all_deco = set()
    all_attr_refs = []
    all_name_loads = set()
    for path, sc in scans.items():
        sc.path = sc.path or path
        all_strings |= sc.strings
        all_attrs |= sc.attrs
        all_deco |= sc.base_or_deco
        all_attr_refs.extend(sc.attr_refs)
        all_name_loads |= sc.name_loads

    # 2) 统计每个名字被多少文件定义为模块级符号
    owner_count = {}
    for path, sc in scans.items():
        for name in sc.defined:
            owner_count.setdefault(name, set()).add(path)

    # 3) 跨文件 import 的名字（必须能唯一定位来源）
    imported_names = {}     # {name: set(来源文件)}
    imported_classes = {}   # {path: {本地类名: (目标文件, 原类名)}}
    for path, sc in scans.items():
        imported_classes[path] = _imported_classes(scans, index, alias, path)
        cur_mod = _file_to_mod(index, path)
        for level, mod, names in sc.imports:
            target = _resolve(index, alias, cur_mod, level, mod)
            if not target:
                continue
            tfile = index[target]
            tscan = scans.get(tfile)
            if tscan is None:
                continue
            for nm, _as in names:
                if nm in tscan.defined:
                    imported_names.setdefault(nm, set()).add(tfile)

    # v1.11.72：--keep-names 的包级语义。收集公开 API 名：
    #   1) 任一模块的 __all__ 列表；
    #   2) 包 __init__.py 中 from .mod import X（含 as 别名）的 re-export。
    # 这些名字即使 --rft-all 也不改名，外部 import 路径保持稳定。
    public_names = set()
    if keep_public_names:
        for path, sc in scans.items():
            public_names |= sc.in_all
            if os.path.basename(path) == "__init__.py":
                for _level, _mod, names in sc.imports:
                    for nm, asname in names:
                        if nm != "*":
                            public_names.add(asname or nm)

    # 4) 候选筛选
    used = set()
    for sc in scans.values():
        used |= sc.defined | sc.attrs | set(sc.aliases)
        used |= set(sc.name_loads)
        for cls, info in sc.classes.items():
            used.add(cls)
            used |= info.get("methods", set()) | info.get("attrs", set())
        for _l, _m, names in sc.imports:
            used |= {a or n for n, a in names}
    used |= _BUILTIN_NAMES | _KEYWORDS
    if exclude_mod_names:
        used |= {m.split(".")[-1] for m in index}

    mapping = {}
    skipped = {}
    for path, sc in scans.items():
        for name in sorted(sc.defined):
            key = (path, name)
            if name.startswith("_") or (name.endswith("__")):
                skipped[key] = "dunder/private"
                continue
            if keep_public_names and name in public_names:
                skipped[key] = "public-API(keep-names)"
                continue
            if name in sc.in_all and not rft_all:
                skipped[key] = "__all__"
                continue
            if name in _BUILTIN_NAMES or name in _KEYWORDS:
                skipped[key] = "builtin/keyword"
                continue
            if _matches(name, exclude_patterns):
                skipped[key] = "rft-exclude"
                continue
            if name in all_deco:
                skipped[key] = "decorator/base"
                continue
            # 字符串里出现过（含子串，保守）
            if any(name in s for s in all_strings):
                skipped[key] = "string-literal"
                continue
            # 被跨文件 import 但来源不唯一
            if name in imported_names and len(imported_names[name]) > 1:
                skipped[key] = "ambiguous-origin"
                continue
            new = _fresh_name(rng, used)
            if not new:
                skipped[key] = "no-free-name"
                continue
            mapping[key] = new
            used.add(new)

    # 5) 方法 / 类属性映射（v0.6.0）
    member_map = {}
    member_skipped = 0
    if rename_methods or rename_attributes:
        # 找出项目内被继承的类：一旦有子类，成员引用可能来自子类实例，
        # 为保守起见整个类的成员都不改。
        subclassed = set()
        for path, sc in scans.items():
            for cls, info in sc.classes.items():
                for base in info.get("bases", ()):
                    target = None
                    if base in sc.classes:
                        target = (path, base)
                    else:
                        target = imported_classes.get(path, {}).get(base)
                    if target:
                        subclassed.add(target)
        for path, sc in scans.items():
            for cls, info in sorted(sc.classes.items()):
                candidates = set()
                if rename_methods:
                    candidates |= info.get("methods", set())
                if rename_attributes:
                    candidates |= info.get("attrs", set())
                for member in sorted(candidates):
                    ok, _why = _member_safe(
                        path, cls, member, scans, imported_classes,
                        all_attr_refs, all_strings, all_name_loads,
                        subclassed, exclude_patterns)
                    if not ok:
                        member_skipped += 1
                        continue
                    new = _fresh_name(rng, used)
                    if not new:
                        member_skipped += 1
                        continue
                    member_map[(path, cls, member)] = new
                    used.add(new)

    stats = {"candidates": sum(len(s.defined) for s in scans.values()),
             "renamed": len(mapping), "skipped": len(skipped),
             "members": len(member_map), "member_skipped": member_skipped}
    if return_members:
        return mapping, member_map, stats
    return mapping, stats


def _fresh_name(rng, used):
    for _ in range(32):
        new = "_" + "".join(rng.choice("abcdefghijklmnopqrstuvwxyz")
                            for _ in range(11))
        if new not in used:
            return new
    return ""


# ------------------------------------------------------------------ pass 3

class _GlobalRenamer(ast.NodeTransformer):
    """按 (文件, 原名) 映射改写：定义名、Name 引用、成员、跨模块 import。"""

    def __init__(self, mapping: dict, cur_file: str, index: dict,
                 scans: dict, alias_mod: dict, alias: dict = None,
                 member_map: dict = None, rename_all: bool = False):
        self.mapping = mapping
        self.cur = os.path.abspath(cur_file)
        self.index = index
        self.alias = alias or {}
        self.scans = scans
        self.alias_mod = alias_mod     # {别名: 模块文件}
        self.member_map = member_map or {}
        self.rename_all = rename_all
        self.count = 0
        # 本文件内由 import 引入的符号：原名 → 新名。
        self.local_map = {}
        self.class_stack = []          # [(类原名, 类新名)]
        self.class_alias = {}          # {本地类名（可能是新名）: (文件, 类原名)}

    def prepass(self, tree):
        """第一趟：先改写 import 语句并记录本地绑定名的变化。"""
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                self._fix_importfrom(node)
        self._build_class_alias(tree)

    def _build_class_alias(self, tree):
        sc = self.scans.get(self.cur)
        if sc is not None:
            for old in sc.classes:
                new = self.mapping.get((self.cur, old), old)
                self.class_alias[new] = (self.cur, old)
        cur_mod = _file_to_mod(self.index, self.cur)
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom):
                continue
            target = _resolve(self.index, self.alias, cur_mod,
                              node.level or 0, node.module or "")
            if not target or target not in self.index:
                continue
            tfile = os.path.abspath(self.index[target])
            tscan = self.scans.get(tfile)
            if tscan is None:
                continue
            for a in node.names:
                if a.name == "*":
                    continue
                local = a.asname or a.name
                old_cls = a.name
                if old_cls not in tscan.classes:
                    # import 侧可能已被 prepass 改成新名，反向找回原名
                    for (f, old), new in self.mapping.items():
                        if f == tfile and new == a.name and old in tscan.classes:
                            old_cls = old
                            break
                if old_cls in tscan.classes:
                    self.class_alias[local] = (tfile, old_cls)

    def _fix_importfrom(self, node):
        cur_mod = _file_to_mod(self.index, self.cur)
        target = _resolve(self.index, self.alias, cur_mod, node.level or 0,
                          node.module or "")
        tfile = self.index.get(target) if target else None
        for a in node.names:
            if a.name == "*":
                continue
            if tfile and (os.path.abspath(tfile), a.name) in self.mapping:
                old = a.name
                a.name = self.mapping[(os.path.abspath(tfile), old)]
                self.count += 1
                if a.asname is None:      # 无别名时本地绑定名随之改变
                    self.local_map[old] = a.name
        return node

    def _new(self, file_key, name):
        return self.mapping.get((os.path.abspath(file_key), name))

    def _member(self, file_key, cls, name):
        return self.member_map.get((os.path.abspath(file_key), cls, name))

    # ---- 跨模块 import：改写导入名（prepass 已做过，这里幂等）----
    def visit_ImportFrom(self, node):
        return self._fix_importfrom(node)

    # ---- 定义侧 ----
    def visit_FunctionDef(self, node):
        if self.class_stack:
            old_cls = self.class_stack[-1][0]
            new = self._member(self.cur, old_cls, node.name)
            if new:
                node.name = new
                self.count += 1
        else:
            new = self._new(self.cur, node.name)
            if new:
                node.name = new
                self.count += 1
        self.generic_visit(node)
        return node

    def visit_AsyncFunctionDef(self, node):
        return self.visit_FunctionDef(node)

    def visit_ClassDef(self, node):
        old = node.name
        new = self._new(self.cur, old)
        if new:
            node.name = new
            self.count += 1
        self.class_stack.append((old, new or old))
        self.generic_visit(node)
        self.class_stack.pop()
        return node

    def _rewrite_all_value(self, value):
        if not isinstance(value, (ast.List, ast.Tuple, ast.Set)):
            return
        for elt in value.elts:
            if not ast_is_str_const(elt):
                continue
            key = ast_const_value(elt)
            if isinstance(key, str) and (self.cur, key) in self.mapping:
                new = self.mapping[(self.cur, key)]
                # 写回：Constant 用 .value；3.6/3.7 旧式 Str 用 .s
                if isinstance(elt, getattr(ast, "Constant", ())):
                    elt.value = new
                else:
                    elt.s = new
                self.count += 1

    def visit_Assign(self, node):
        if not self.class_stack:
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__all__":
                    self._rewrite_all_value(node.value)
            self.generic_visit(node)
            return node
        old_cls = self.class_stack[-1][0]
        for target in node.targets:
            if isinstance(target, ast.Name):
                new = self._member(self.cur, old_cls, target.id)
                if new:
                    target.id = new
                    self.count += 1
            else:
                self.visit(target)
        self.visit(node.value)
        return node

    def visit_AnnAssign(self, node):
        if self.class_stack and isinstance(node.target, ast.Name):
            new = self._member(self.cur, self.class_stack[-1][0],
                               node.target.id)
            if new:
                node.target.id = new
                self.count += 1
            self.visit(node.value)
            return node
        self.generic_visit(node)
        return node

    # ---- 引用侧：Name ----
    def visit_Name(self, node):
        if node.id in self.local_map:
            node.id = self.local_map[node.id]
            self.count += 1
            return node
        new = self._new(self.cur, node.id)
        if new:
            node.id = new
            self.count += 1
        return node

    # ---- 引用侧：Attribute ----
    def visit_Attribute(self, node):
        self.generic_visit(node)
        base = node.value
        if isinstance(base, ast.Name):
            # ① 模块别名.mod.NAME
            if base.id in self.alias_mod:
                new = self._new(self.alias_mod[base.id], node.attr)
                if new:
                    node.attr = new
                    self.count += 1
                    return node
            # ② self.member / cls.member
            if base.id in ("self", "cls") and self.class_stack:
                new = self._member(self.cur, self.class_stack[-1][0],
                                   node.attr)
                if new:
                    node.attr = new
                    self.count += 1
                    return node
            # ③ Class.member（本文件类或 import 进来的类）
            target = self.class_alias.get(base.id)
            if target:
                tfile, old_cls = target
                new = self._member(tfile, old_cls, node.attr)
                if new:
                    node.attr = new
                    self.count += 1
        return node


def _expand_star_imports(tree, mapping, cur_file, index, scans, alias):
    """把 `from mod import *` 保留，同时追加显式 `new as old` 别名。

    这样跨模块 RFT 改了模块内定义名，星号导入方的旧名字仍然可用；
    不会因为无法静态枚举未知导出而改变运行时语义。
    """
    cur = os.path.abspath(cur_file)
    cur_mod = _file_to_mod(index, cur)
    out = []
    changed = False
    for stmt in tree.body:
        if not isinstance(stmt, ast.ImportFrom):
            out.append(stmt)
            continue
        if not any(a.name == "*" for a in stmt.names):
            out.append(stmt)
            continue
        target = _resolve(index, alias, cur_mod, stmt.level or 0,
                          stmt.module or "")
        tfile = os.path.abspath(index[target]) if target in index else ""
        tscan = scans.get(tfile) if tfile else None
        if tscan is None:
            out.append(stmt)
            continue
        exported = tscan.in_all or {
            n for n in tscan.defined if not n.startswith("_")}
        aliases = []
        for old in sorted(exported):
            new = mapping.get((tfile, old))
            if new:
                aliases.append(ast.alias(name=new, asname=old))
        out.append(stmt)
        if aliases:
            out.append(ast.ImportFrom(module=stmt.module, names=aliases,
                                      level=stmt.level))
            changed = True
    if changed:
        tree.body = out
    return tree


def rename_file(tree: ast.AST, mapping: dict, cur_file: str, index: dict,
                scans: dict, alias: dict = None, member_map: dict = None,
                rename_all: bool = False) -> tuple:
    """就地改写 AST。返回 (tree, 改名次数)。"""
    alias = alias or {}
    cur = os.path.abspath(cur_file)
    cur_mod = _file_to_mod(index, cur)
    alias_mod = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                key = a.asname or a.name.split(".")[0]
                tgt = _resolve(index, alias, cur_mod, 0, a.name)
                if tgt and tgt in index:
                    alias_mod[key] = index[tgt]
        elif isinstance(node, ast.ImportFrom):
            tgt = _resolve(index, alias, cur_mod, node.level or 0,
                           node.module or "")
            if tgt and tgt in index:
                for a in node.names:
                    if a.name not in ("*",):
                        key = a.asname or a.name
                        # 导入的是子模块对象（from pkg import mod）
                        sub = ".".join([tgt, a.name]) if tgt else ""
                        if sub in index:
                            alias_mod[key] = index[sub]
    if rename_all:
        tree = _expand_star_imports(tree, mapping, cur, index, scans, alias)
    r = _GlobalRenamer(mapping, cur, index, scans, alias_mod, alias,
                       member_map=member_map, rename_all=rename_all)
    r.prepass(tree)
    r.visit(tree)
    ast.fix_missing_locations(tree)
    return tree, r.count
