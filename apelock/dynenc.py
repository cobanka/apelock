# -*- coding: utf-8 -*-
"""v0.7-1 函数级动态加解密（--dyn cache/strict）。

构建端把白名单内的模块级函数从主 code 树中抽出，逐函数独立加密成条目；
原位置替换为存根。运行端存根调用时才解密重建真实函数体：

* cache  模式：首次调用解密并缓存，递归经 globals 回填加速；
* strict 模式：每次调用解密，用后擦除（缩小明文窗口，非真重加密）。

威胁对齐：整包版外层解密后整棵 code 树同时存在，hook marshal.loads 可一次
性 dump 全部；动态版内存中常驻的只有【骨架 + 密文函数表】，函数明文仅在
调用瞬间存在。诚实边界见 docs/V07_函数级动态加密设计.md。

构建端依赖 ast.unparse —— 与 --rft-only / native 相同的 3.9+ 构建端约束。
"""

import ast
import hashlib
import marshal
import zlib

from .packer import pack_payload

# co_flags 位（3.8+ 稳定）
_CO_GENERATOR = 0x20
_CO_COROUTINE = 0x80


class DynStats:
    """trace 统计：提取/回退明细。"""

    def __init__(self):
        self.extracted = []   # (函数名, kind)
        self.skipped = []     # (函数名, 原因)

    def summary(self):
        return "dyn extracted=%d skipped=%d" % (
            len(self.extracted), len(self.skipped))


def _default_is_safe(default):
    """默认值仅允许常量（def 时求值语义可安全搬进条目元数据）。"""
    return default is None or isinstance(default, ast.Constant)


def _bound_names(fn_node):
    """粗粒度收集作用域内直接绑定的名字（参数/赋值/定义/别名）。

    用于闭包捕获：嵌套函数引用到的外层变量必然是这条集合的子集
    （编译器只为被内层引用的变量建 cell；这里是保守超集）。
    """
    names = set()
    args = fn_node.args
    for a in (args.posonlyargs + args.args + args.kwonlyargs):
        names.add(a.arg)
    if args.vararg:
        names.add(args.vararg.arg)
    if args.kwarg:
        names.add(args.kwarg.arg)
    for n in ast.walk(fn_node):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            names.add(n.id)
    return names


def _mangled_fragment(fn, cls):
    """类方法提取片段的 name mangling 改写（v1.11.19 dyn 类属性修复）。

    cls 非空时把 ``__x``（ mangling 候选：双下划线开头、非 dunder 结尾）
    的 Attribute.attr / Name.id 改写为 ``_Cls__x``——与 CPython 类内
    编译语义一致，使提取出的独立片段引用与类内写入对称。"""
    if not cls:
        return ast.unparse(fn)
    import copy as _copy
    node = _copy.deepcopy(fn)

    def _fix(s):
        if s.startswith("__") and not s.endswith("__"):
            return "_" + cls + s
        return s

    for nd in ast.walk(node):
        if isinstance(nd, ast.Attribute):
            nd.attr = _fix(nd.attr)
        elif isinstance(nd, ast.Name):
            nd.id = _fix(nd.id)
    return ast.unparse(node)


def _select_functions(tree, stats, protect_cfg=None, src_module=""):
    """AST 白名单筛选（compile 后还有第二道 co_flags 复查）。

    v1.1 起包含顶层类的方法体（无装饰器/同步/常量默认值/非 dunder）；
    v1.11.2（改进项 9）起包含**嵌套函数（闭包）**：定义点的自由变量
    通过 ``(lambda: v).__closure__[0]`` 捕获真实 cell（与父作用域共享，
    nonlocal 写入语义保持）；生成器/带装饰器函数仍整函数回退。
    方法经存根透传 self，运行端 FunctionType(..., closure=cells) 重建。
    """
    picks = []

    def _pick(node, where, scope):
        name = node.name
        if protect_cfg is not None:
            from .protect_config import rule_for
            if rule_for(protect_cfg, "dyn", name, src_module) == "exclude":
                stats.skipped.append((name, "config-exclude"))
                return
        if node.decorator_list:
            stats.skipped.append((name, "decorator"))
            return
        # v1.11.4：生成器/async 不再整函数跳过——提取后按 co_flags 判定，
        # 走 dyn marshal 条目（调用时解密；每次迭代由真实解释器执行帧）。
        # 自身是否含 yield 由 _extract_code 的 kind 决定，这里不误伤
        # "包含嵌套生成器定义" 的普通函数。
        if not all(_default_is_safe(d) for d in
                   (node.args.defaults
                    + [d for d in node.args.kw_defaults if d is not None])):
            stats.skipped.append((name, "non-const-default"))
            return
        if where == "class" and name.startswith("__") and name.endswith("__"):
            stats.skipped.append((name, "dunder"))
            return
        picks.append(node)

    def _walk(node, scope, where):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _pick(node, where, scope)
            inner = scope | _bound_names(node)
            for stmt in node.body:
                _walk(stmt, inner, "nested")
        elif isinstance(node, ast.ClassDef):
            for stmt in node.body:
                _walk(stmt, scope, "class")
        else:
            for child in ast.iter_child_nodes(node):
                _walk(child, scope, where)

    for node in tree.body:
        _walk(node, frozenset(), "module")
    return picks


def _find_code(co, name):
    """在 code 常量树里定位名字匹配的函数 code（闭包会被包装一层）。"""
    for c in co.co_consts:
        if hasattr(c, "co_name") and c.co_name == name:
            return c
        if hasattr(c, "co_consts"):
            hit = _find_code(c, name)
            if hit is not None:
                return hit
    return None


def _extract_code(src_fragment, name, outer_names=()):
    """编译函数片段，返回 (函数 code object, kind, freevars)。

    outer_names 非空时用合成外层函数包裹片段，让原本的闭包变量成为
    真正的 freevars（独立编译会把它们误判为全局名）。合成外层函数的
    参数集合来自祖先作用域绑定名（保守超集，只有被引用的才进入
    co_freevars）。
    """
    if outer_names:
        params = ", ".join(sorted(outer_names))
        body = "".join("    " + ln for ln in src_fragment.splitlines(True))
        src = "def __ap_outer_scope(%s):\n%s" % (params, body)
    else:
        src = src_fragment
    mod = compile(src, "<apelock-dyn>", "exec")
    fn_code = _find_code(mod, name)
    if fn_code is None:
        raise ValueError("未在片段常量中定位到函数 code")
    if fn_code.co_flags & _CO_GENERATOR:
        return fn_code, "generator", fn_code.co_freevars
    if fn_code.co_flags & _CO_COROUTINE:
        return fn_code, "async", fn_code.co_freevars
    return fn_code, "sync", fn_code.co_freevars


def _defaults_literals(fn):
    """默认值 → 字面量表达式文本（嵌入 _DYN 表，eval 后即对象）。

    返回 (defaults_text, kwdefaults_text)；无默认值为 "None"。
    存的是**字面量表达式**（如 ("!", 2) / {"k": 1}），不是值的 repr——
    运行端从 _DYN 元组取出时已是元组/字典对象，无需二次解析。
    """
    if fn.args.defaults:
        d_text = "(" + ",".join(repr(d.value) for d in fn.args.defaults) + ",)"
    else:
        d_text = "None"
    pairs = [(a.arg, d.value) for a, d in
             zip(fn.args.kwonlyargs, fn.args.kw_defaults) if d is not None]
    if pairs:
        k_text = "{" + ",".join("%r: %r" % (k, v) for k, v in pairs) + "}"
    else:
        k_text = "None"
    return d_text, k_text


def _make_stub(idx, fn, kind):
    """存根：(*_apA, **_apK) 吞参数透传（签名细节由重建函数承接）。"""
    if kind == "async":
        src = "async def %s(*_apA, **_apK):\n    return await _apDynA(%d, _apA, _apK)\n" % (fn.name, idx)
    else:
        src = "def %s(*_apA, **_apK):\n    return _apDyn(%d, _apA, _apK)\n" % (fn.name, idx)
    stub = ast.parse(src).body[0]
    stub.body[0].col_offset = fn.body[0].col_offset
    return stub


def build_vm_runtime():
    from .vmenc import build_vm_runtime as _b
    return _b()


def dyn_transform(tree, rng, dyn_mode, dyn_ctx, stats, trace=None, vm=False, protect_cfg=None, src_module=""):
    """主入口：白名单提取 + 存根替换 + 条目加密。

    返回 (dyn_block_text, n_extracted)。dyn_block_text 拼进骨架顶部
    （imports 之后）：_DYN 密文表 + 运行时 _apDyn/_apDynA/_apUnlock。
    vm=True 时白名单函数优先 VM 化（kind="vm"），不支持的回退 marshal。
    """
    picks = _select_functions(tree, stats, protect_cfg=protect_cfg, src_module=src_module)
    if not picks:
        return "", 0

    # 闭包捕获所需的外层作用域绑定名（递归收集祖先函数绑定）
    _outer_names = {}

    def _collect_scopes(node, scope):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if scope:
                _outer_names[id(node)] = frozenset(scope)
            inner = scope | _bound_names(node)
            for stmt in node.body:
                _collect_scopes(stmt, inner)
        elif isinstance(node, ast.ClassDef):
            for stmt in node.body:
                _collect_scopes(stmt, scope)
        else:
            for child in ast.iter_child_nodes(node):
                _collect_scopes(child, scope)

    for _n in tree.body:
        _collect_scopes(_n, frozenset())

    class_fn_ids = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for sub in node.body:
                class_fn_ids.add(id(sub))

    entries = []
    name_map = []
    replaced = {}
    used_vm = False

    cell_regs = []          # (fn_node, idx, freevars) → 定义点捕获 cell

    # v1.11.19 修复：类方法提取后脱离类作用域，`self.__x` 的 name
    # mangling（_Cls__x）丢失——__init__（dunder，不被提取）在类内写
    # 入的是 mangled 名，提取出的方法读未 mangled 名 → AttributeError。
    # 提取前在片段副本上把 mangling 候选名改写为 _Cls__x（与 CPython
    # 类内编译语义一致；dunder 与普通名不受影响）。
    _cls_of = {}

    def _collect_cls(node, cls):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if cls:
                _cls_of[id(node)] = cls
            for stmt in node.body:
                _collect_cls(stmt, cls)
        elif isinstance(node, ast.ClassDef):
            for stmt in node.body:
                _collect_cls(stmt, node.name)
        else:
            for child in ast.iter_child_nodes(node):
                _collect_cls(child, cls)

    for _n in tree.body:
        _collect_cls(_n, None)

    for idx, fn in enumerate(picks):
        try:
            frag = _mangled_fragment(fn, _cls_of.get(id(fn)))
            fn_code, kind, freevars = _extract_code(
                frag, fn.name, outer_names=_outer_names.get(id(fn), ()))
        except (SyntaxError, ValueError) as e:
            stats.skipped.append((fn.name, "extract-fail:%s" % e))
            continue
        # v1.11.3：闭包也允许 VM 化（vmenc 编码 deref 池、vmrun 用
        # 定义点捕获的 cells）；无法 VM 时回退 marshal 条目。
        if freevars:
            cell_regs.append((fn, idx, freevars))
        # v0.9：VM 化优先（支持的子集函数体 → 随机化 ISA）
        entry_kind = "marshal"
        vm_payload = None
        vm_want = vm
        vm_required = False
        if vm and protect_cfg is not None:
            from .protect_config import rule_for
            rule = rule_for(protect_cfg, "vm", fn.name, src_module)
            if rule == "exclude":
                vm_want = False
            elif rule == "include":
                vm_required = bool(
                    (protect_cfg.get("vm") or {}).get("require", False))
        if vm_want:
            from . import vmenc
            try:
                r = vmenc.compile_to_vm(fn_code, rng)
            except Exception:
                r = None
            if r is None and vm_required:
                raise SystemExit(
                    "protect.vm require: %s 无法 VM 化（语义边界），见 trace" % fn.name)
            if r is not None:
                vm_bytes, vmeta = r
                vmeta["defaults"] = tuple(
                    d.value for d in fn.args.defaults)
                vmeta["kwdefaults"] = {
                    a.arg: d.value for a, d in
                    zip(fn.args.kwonlyargs, fn.args.kw_defaults)
                    if d is not None}
                vm_payload = (vm_bytes, vmeta)
                entry_kind = "vm"
                used_vm = True
        if vm_payload is not None:
            import json as _json
            import base64 as _b64l
            def _jenc(o):
                if isinstance(o, bytes):
                    return {"__ap_b64__": _b64l.b64encode(o).decode("ascii")}
                raise TypeError(repr(o))
            blob = zlib.compress(_json.dumps({
                "vm": vm_payload[0].hex(),
                "meta": vm_payload[1],
            }, default=_jenc).encode("utf-8"), 9)
            fp = hashlib.sha256(vm_payload[0]).hexdigest()
        else:
            blob = marshal.dumps(fn_code)   # v0.7-2：条目不压缩（C 端零 zlib 依赖）
            fp = hashlib.sha256(fn_code.co_code).hexdigest()
        b64_ct, layers = pack_payload(blob, 1, "prf", rng, bind_ctx=dyn_ctx)
        if vm_payload is not None:
            d_text, k_text = "None", "None"    # VM meta 内置 defaults
        else:
            d_text, k_text = _defaults_literals(fn)
        entries.append((idx, {
            "ct": b64_ct.decode("ascii"),
            "layers": [(s, n, t) for _m, s, n, t in layers],
            "fp": fp,
            "defaults": d_text,
            "kwdefaults": k_text,
            "name": fn.name,
            "kind": entry_kind,
            "cls": id(fn) in class_fn_ids,
        }))
        name_map.append(fn.name)
        replaced[id(fn)] = _make_stub(idx, fn, kind)
        stats.extracted.append((fn.name, entry_kind))
        if trace is not None:
            trace.append("dyn.extract %s kind=%s idx=%d bytes=%d"
                         % (fn.name, entry_kind, idx, len(b64_ct)))

    if not entries:
        return "", 0

    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            seq = getattr(node, field, None)
            if not isinstance(seq, list):
                continue
            for i, child in enumerate(seq):
                stub = replaced.get(id(child))
                if stub is not None:
                    seq[i] = stub
                    for _fn_node, _idx, _fv in cell_regs:
                        if _fn_node is child:
                            expr = "_apCellReg(%d, (%s))" % (
                                _idx,
                                ", ".join(
                                    "(lambda: %s).__closure__[0]" % v
                                    for v in _fv))
                            seq.insert(i + 1, ast.parse(expr).body[0])
    ast.fix_missing_locations(tree)

    tbl = "{" + ",".join(
        "%d: (%r, ((%s),), %r, %s, %s, %r, %r, %r)" % (
            idx, e["ct"],
            ",".join("(%r, %r, %r)" % (s, n, t) for s, n, t in e["layers"]),
            e["fp"], e["defaults"], e["kwdefaults"], e["name"], e["kind"],
            e["cls"])
        for idx, e in entries) + "}"
    block = (
        "\n# ---- ApeLock dyn: 加密函数表（明文 code 不在骨架内）----\n"
        "_DYN_CELLS = {}\n"
        "def _apCellReg(_i, _cells):\n"
        "    _DYN_CELLS[_i] = _cells\n"
        "_DYN = " + tbl + "\n"
        "_DYN_MODE = %r\n" % dyn_mode +
        "_DYN_NAMES = %r\n" % (name_map,) +
        (build_vm_runtime() if used_vm else "") +
        build_dyn_runtime(dyn_mode) + "\n")
    return block, len(entries)


def build_dyn_runtime(dyn_mode):
    """生成骨架内的 _apDyn/_apDynA/_apUnlock 运行时。

    依赖加载器全局符号（build_loader 在 dyn 模式下注入别名）：
    _apDk(seed,nonce) / _apKs(data,key,nonce) / _apRf(msg)。
    """
    lock_os = (
        "    try:\n"
        "        import sys as _ls, ctypes as _lc\n"
        "        if _ls.platform == 'win32':\n"
        "            _lc.windll.kernel32.VirtualLock(\n"
        "                _lc.c_char_p(bytes(_ctb)), len(_ctb))\n"
        "        elif _ls.platform.startswith('linux'):\n"
        "            _lc.CDLL(None).mlock(_lc.c_char_p(bytes(_ctb)), "
        "len(_ctb))\n"
        "    except Exception:\n"
        "        pass\n")

    check = (
        "    if not _apGd():\n"
        "        _apRf('ApeLock: environment integrity check failed', 6)\n"
        "    _ct, _ly, _fp, _df, _kw, _nm, _kd, _ic = _DYN[_i]\n"
        "    import base64 as _b64, marshal as _m, hashlib as _hh, hmac as _hm\n"
        "    import types as _ty\n"
        "    _ctb = _b64.b64decode(_ct)\n"
        + lock_os +
        "    if _kd == 'vm':\n"
        "        # v0.9 VM 条目：载荷 = zlib(json(vm_hex+meta))，PRF 解密\n"
        "        # 优先 C 通用接口 decrypt_blob，旧版运行时（无该接口）回退 Python\n"
        "        _x = bytearray(_ctb)\n"
        "        if _apRt is not None and hasattr(_apRt, 'decrypt_blob'):\n"
        "            try:\n"
        "                _pt = _apRt.decrypt_blob('prf', _ctb, _ly[0][0],\n"
        "                                         _ly[0][1], _ly[0][2], _apCtx())\n"
        "                _x = None\n"
        "            except RuntimeError as _e:\n"
        "                if not str(_e).startswith('APELOCK_GATE_UNARMED'):\n"
        "                    _apRf(str(_e))\n"
        "        if _x is not None:\n"
        "            for _s, _n, _t in reversed(_ly):\n"
        "                _k = _apDk(_s, _n)\n"
        "                if not _hm.compare_digest(_hm.new(_k, _x, _hh.sha256).digest(), _t):\n"
        "                    _apRf('ApeLock: dyn integrity check failed')\n"
        "                _x = bytearray(_apKs(_x, _k, _n))\n"
        "            _pt = bytes(_x)\n"
        "        import zlib as _zz, json as _js\n"
        "        _jm = _js.loads(_zz.decompress(_pt).decode('utf-8'))\n"
        "        _vb = bytes.fromhex(_jm['vm'])\n"
        "        if _hh.sha256(_vb).hexdigest() != _fp:\n"
        "            _apRf('ApeLock: vm integrity check failed', 14)\n"
        "        _mt = _jm['meta']\n"
        "        def _apJdec(o):\n"
        "            if isinstance(o, dict) and '__ap_b64__' in o:\n"
        "                return _b64.b64decode(o['__ap_b64__'])\n"
        "            if isinstance(o, list):\n"
        "                return [_apJdec(x) for x in o]\n"
        "            if isinstance(o, dict):\n"
        "                return {k: _apJdec(v) for k, v in o.items()}\n"
        "            return o\n"
        "        _mt = _apJdec(_mt)\n"
        "        # v1.11.29：JSON 会把 co_consts 里的 tuple 变成 list。\n"
        "        # C-VM 的 KW_NAMES 要求名字表是 tuple，LOAD_CONST 返回\n"
        "        # 元组常量时也必须保持 tuple 语义——递归还原。\n"
        "        def _apTup(o):\n"
        "            if isinstance(o, list):\n"
        "                return tuple(_apTup(x) for x in o)\n"
        "            if isinstance(o, dict):\n"
        "                return {k: _apTup(v) for k, v in o.items()}\n"
        "            return o\n"
        "        _mt['consts'] = [_apTup(_c) for _c in (_mt.get('consts') or [])]\n"
        "        _mt['defaults'] = tuple(_mt.get('defaults') or ())\n"
        "        _mt['kwdefaults'] = dict(_mt.get('kwdefaults') or {})\n"
        "        _fn = (_vb, _mt)\n"
        "    else:\n"
        "        _ctb = _b64.b64decode(_ct)\n"
        "        _c = None\n"
        "        if _apRt is not None and hasattr(_apRt, 'dyn_unlock'):\n"
        "            # v0.7-2 C 调度：派生/HMAC/解密/marshal 全在 .pyd 内\n"
        "            # 旧版运行时（无 dyn_unlock）回退纯 Python 路径\n"
        "            try:\n"
        "                _c = _apRt.dyn_unlock(_ctb, _ly[0][0], _ly[0][1],\n"
        "                                      _ly[0][2], _apCtx(), _fp)\n"
        "            except RuntimeError as _e:\n"
        "                if not str(_e).startswith('APELOCK_GATE_UNARMED'):\n"
        "                    _apRf(str(_e))\n"
        "        if _c is None:\n"
        "            _x = bytearray(_ctb)\n"
        "            for _s, _n, _t in reversed(_ly):\n"
        "                _k = _apDk(_s, _n)\n"
        "                if not _hm.compare_digest(_hm.new(_k, _x, _hh.sha256).digest(), _t):\n"
        "                    _apRf('ApeLock: dyn integrity check failed')\n"
        "                _x = bytearray(_apKs(_x, _k, _n))\n"
        "            _c = _m.loads(bytes(_x))\n"
        "            if _hh.sha256(_c.co_code).hexdigest() != _fp:\n"
        "                _apRf('ApeLock: code integrity check failed', 4)\n"
        "        _fn = _ty.FunctionType(_c, globals(), _nm or _c.co_name,\n"
        "                              None, _DYN_CELLS.get(_i))\n"
        "        if _df is not None:\n"
        "            _fn.__defaults__ = _df\n"
        "        if _kw is not None:\n"
        "            _fn.__kwdefaults__ = _kw\n")
    probe = (
        "try:\n"
        "    import apelock_runtime.apelockrt as _apRt\n"
        "except Exception:\n"
        "    _apRt = None\n")
    if dyn_mode == "strict":
        unlock = probe + (
            "def _apUnlock(_i):\n" + check +
            "    return _fn\n")
        call = (
            "def _apDyn(_i, _a, _k):\n"
            "    _fn = _apUnlock(_i)\n"
            "    try:\n"
            "        if _DYN[_i][6] == 'vm':\n"
            "            return _apVmCall(_i, _fn, _a, _k)\n"
            "        return _apCall(_fn, _a, _k)\n"
            "    finally:\n"
            "        _fn = None\n"
            "async def _apDynA(_i, _a, _k):\n"
            "    _fn = _apUnlock(_i)\n"
            "    try:\n"
            "        if _DYN[_i][6] == 'vm':\n"
            "            return _apVmCall(_i, _fn, _a, _k)\n"
            "        _r = _apCall(_fn, _a, _k)\n"
            "        if hasattr(_r, '__await__'):\n"
            "            return await _r\n"
            "        return _r\n"
            "    finally:\n"
            "        _fn = None\n")
    else:  # cache
        unlock = probe + (
            "_apCache = {}\n"
            "def _apUnlock(_i):\n"
            "    _fn = _apCache.get(_i)\n"
            "    if _fn is not None:\n"
            "        return _fn\n" + check +
            "    _apCache[_i] = _fn\n"
            "    if _nm and not _ic and _DYN[_i][6] != 'vm':\n"
            "        globals()[_nm] = _fn\n"
            "    return _fn\n")
        call = (
            "def _apDyn(_i, _a, _k):\n"
            "    _fn = _apUnlock(_i)\n"
            "    if _DYN[_i][6] == 'vm':\n"
            "        return _apVmCall(_i, _fn, _a, _k)\n"
            "    return _apCall(_fn, _a, _k)\n"
            "async def _apDynA(_i, _a, _k):\n"
            "    _fn = _apUnlock(_i)\n"
            "    if _DYN[_i][6] == 'vm':\n"
            "        return _apVmCall(_i, _fn, _a, _k)\n"
            "    _r = _apCall(_fn, _a, _k)\n"
            "    if hasattr(_r, '__await__'):\n"
            "        return await _r\n"
            "    return _r\n")
    common = (
        "def _apCall(_fn, _a, _k):\n"
        "    # PyQt5 信号会把额外参数（如 clicked(bool) 的 checked）传给\n"
        "    # 槽；dyn 还原的函数是普通函数（首参 self 由 stub 传入）。\n"
        "    # 按函数形参数截断位置参数，避免信号附加参数导致 TypeError\n"
        "    # （现象：双击交付的 exe 里点按钮/START 即 qFatal 退出）。\n"
        "    try:\n"
        "        _c = _fn.__code__\n"
        "        if not (_c.co_flags & 0x04) and _a and \\\n"
        "                len(_a) > _c.co_argcount:\n"
        "            _a = _a[:_c.co_argcount]\n"
        "    except Exception:\n"
        "        pass\n"
        "    return _fn(*_a, **_k)\n"
        "def _apVmCall(_i, _fn, _a, _k):\n"
        "    _vb, _mt = _fn\n"
        "    _cells = _DYN_CELLS.get(_i)\n"
        "    if _cells:\n"
        "        _mt['cells'] = _cells\n"
        "    _args = tuple(_a)\n"
        "    if _k:\n"
        "        # v1.11.29：VM 条目只接受位置参数。按 meta 里的参数名把\n"
        "        # 关键字参数重排成位置元组（旧版直接拼接 _k.values()，\n"
        "        # f(b=2, a=1) 会被按 dict 顺序错位绑定）。\n"
        "        _argc = _mt.get('argc', 0)\n"
        "        _names = _mt.get('vars') or ()\n"
        "        _ap = _mt.get('aperm') or ()\n"
        "        _slots = list(_args[:_argc])\n"
        "        _got = [True] * len(_slots)\n"
        "        for _kn, _kv in _k.items():\n"
        "            for _j in range(_argc):\n"
        "                if (_j < len(_ap) and _ap[_j] < len(_names)\n"
        "                        and _names[_ap[_j]] == _kn):\n"
        "                    while len(_slots) <= _j:\n"
        "                        _slots.append(None)\n"
        "                        _got.append(False)\n"
        "                    _slots[_j] = _kv\n"
        "                    _got[_j] = True\n"
        "                    break\n"
        "        _d = _mt.get('defaults') or ()\n"
        "        _need = _argc - len(_d)\n"
        "        if len(_slots) < _need or not all(_got[:_need]):\n"
        "            raise TypeError('missing required argument')\n"
        "        while len(_slots) < _argc:\n"
        "            _slots.append(None)\n"
        "            _got.append(False)\n"
        "        for _j in range(_argc):\n"
        "            if not _got[_j]:\n"
        "                _slots[_j] = _d[_j - _need]\n"
        "        _args = tuple(_slots)\n"

        "    if _mt.get('gen'):\n"
        "        return _vm_gen(_vb, _mt, _args, globals(),\n"
        "                       lambda _m: _apRf(_m, 14))\n"
        "    if _mt.get('target') == 'c' and _apRt is not None and hasattr(_apRt, 'vm_exec'):\n"
        "        # C 端 vm_exec 共 9 参：(code, op_inv, consts, argc, vars,\n"
        "        # aperm, args, g, names)；defaults 经 g['__ap_vm_defaults__']\n"
        "        # 传入（g 必须是真实 globals——LOAD_GLOBAL 在其中解析），\n"
        "        # 不能把只含 defaults 的小 dict 当作 g 传入。\n"
        "        globals()['__ap_vm_defaults__'] = _mt.get('defaults', ())\n"
        "        if _cells:\n"
        "            _nd = _mt.get('nderefs', 0)\n"
        "            _nc = _mt.get('ncells', 0)\n"
        "            _dp = _mt.get('dperm') or ()\n"
        "            _cs = [None] * _nd\n"
        "            for _k, _c in enumerate(_cells):\n"
        "                _cs[_dp[_nc + _k]] = _c\n"
        "            globals()['__ap_vm_cells__'] = _cs\n"
        "        globals()['__ap_vm_exc__'] = tuple(\n"
        "            tuple(_e) for _e in (_mt.get('exc') or ()))\n"
        "        try:\n"
        "            return _apRt.vm_exec(_vb, bytes(_mt['op_inv']), tuple(_mt['consts']),\n"
        "                                 _mt['argc'], tuple(_mt['vars']),\n"
        "                                 tuple(_mt['aperm']), _args, globals(),\n"
        "                                 tuple(_mt['names']))\n"
        "        except RuntimeError as _e:\n"
        "            if not str(_e).startswith('APELOCK_GATE_UNARMED'):\n"
        "                raise\n"
        "        finally:\n"
        "            globals().pop('__ap_vm_defaults__', None)\n"
        "            globals().pop('__ap_vm_cells__', None)\n"
        "            globals().pop('__ap_vm_exc__', None)\n"
        "    return _vm_exec(_vb, _mt, _args, globals(),\n"
        "                    lambda _m: _apRf(_m, 14))\n")
    return common + unlock + call


def analyze_functions(tree, protect_cfg=None, src_module="", vm=True,
                      seed=1):
    """v1.11.2：保护覆盖分析（vm-coverage / 交付报告用）。

    返回 [(名称, 归属, 说明)]，归属 ∈ C-VM / Py-VM / dyn-marshal / 回退。
    dyn-marshal 包含闭包（v1.11.2 起进入 dyn 加密，但 VM 解释器未覆盖
    LOAD_DEREF，因此走 marshal 条目、调用时解密）。
    """
    import random as _rnd
    stats = DynStats()
    picks = _select_functions(tree, stats, protect_cfg=protect_cfg,
                              src_module=src_module)
    _why = {
        "decorator": "装饰器函数（需保留装饰器语义）",
        "non-const-default": "非常量默认值（def 时求值语义）",
        "dunder": "类内双下划线方法",
        "config-exclude": "保护清单排除",
    }
    skipped_rows = [(n, "回退", _why.get(r, r)) for n, r in stats.skipped]
    if not picks:
        return skipped_rows

    outer_names = {}

    def _collect(node, scope):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if scope:
                outer_names[id(node)] = frozenset(scope)
            inner = scope | _bound_names(node)
            for stmt in node.body:
                _collect(stmt, inner)
        elif isinstance(node, ast.ClassDef):
            for stmt in node.body:
                _collect(stmt, scope)
        else:
            for child in ast.iter_child_nodes(node):
                _collect(child, scope)

    for n in tree.body:
        _collect(n, frozenset())

    rows = []
    for fn in picks:
        try:
            frag = ast.unparse(fn)
            code, kind, fv = _extract_code(
                frag, fn.name, outer_names=outer_names.get(id(fn), ()))
        except Exception as e:                              # noqa: BLE001
            rows.append((fn.name, "回退", "无法独立编译: %s" % e))
            continue
        if fv:
            rows.append((fn.name, "dyn-marshal",
                         "闭包（dyn 加密，调用时解密；VM 未覆盖 LOAD_DEREF）"))
            continue
        if kind == "generator" and vm:
            try:
                from . import vmenc
                _rg = vmenc.compile_to_vm(code, _rnd.Random(seed))
            except Exception:                               # noqa: BLE001
                _rg = None
            if _rg is not None:
                rows.append((fn.name, "Py-VM",
                             "生成器帧挂起（yield 由可挂起 VM 执行）"))
                continue
            rows.append((fn.name, "dyn-marshal",
                         "生成器（VM 编译未覆盖，dyn 加密调用时解密）"))
            continue
        if kind == "async":
            rows.append((fn.name, "dyn-marshal",
                         "async（dyn 加密，调用时解密；VM 未覆盖 await）"))
            continue
        if not vm:
            rows.append((fn.name, "dyn-marshal", "未启用 --vm"))
            continue
        try:
            from . import vmenc
            r = vmenc.compile_to_vm(code, _rnd.Random(seed))
        except Exception:                                   # noqa: BLE001
            r = None
        if r is None:
            rows.append((fn.name, "回退",
                         "语义边界（不支持指令/常量等）"))
        elif r[1].get("target") == "c":
            rows.append((fn.name, "C-VM", "纯计算/可调用子集"))
        else:
            rows.append((fn.name, "Py-VM", "扩展集（慢 50-100x）"))
    return rows + skipped_rows
