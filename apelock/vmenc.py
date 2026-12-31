# -*- coding: utf-8 -*-
"""v0.9 VMC：CPython 3.12 字节码 → 随机化自定义 ISA（编码栈机）。

构建端把白名单函数的 co_code 逐指令重编码：
* opcode → per-build 随机置换（多态核心）；
* arg：索引类（consts/varnames/names）过 per-function 随机置换，
  3.11+ 的 flag 位保留；跳转重算绝对槽索引；纯语义 arg（BINARY_OP 子码等）保留；
* 定长槽 [op:2B][arg:4B]。
运行端解释器 = apelock/vmrun.py 的 _vm_exec（单一事实来源），构建时经
inspect.getsource 注入产物骨架（同源可单测）。

诚实边界见 docs/V09_VMC设计.md：Python 解释器慢 50-100×、可逆档、
异常表 v1 已模拟（try/except/finally + 显式 raise，3.11-3.14 差分
通过；bare except 捕获 SystemExit/KeyboardInterrupt 不在 v1 范围）、
绑定构建端同小版本（3.11–3.14 实测）。
"""

import dis
import os
import opcode as _opmod
import sys

_SLOT = 6          # [op:2B][arg:4B]

# 支持集（构建端实测裁剪；不在集内 → 回退 dyn marshal 条目）
_SUPPORTED = {
    "NOP", "POP_TOP", "PUSH_NULL", "RETURN_VALUE", "RETURN_CONST",
    "LOAD_CONST", "LOAD_FAST", "STORE_FAST", "DELETE_FAST",
    "LOAD_FAST_LOAD_FAST", "STORE_FAST_LOAD_FAST", "STORE_FAST_STORE_FAST",
    "LOAD_FAST_CHECK",
    "LOAD_GLOBAL", "STORE_GLOBAL",
    "LOAD_ATTR", "STORE_ATTR", "LOAD_METHOD", "STORE_SUBSCR",
    "BINARY_OP", "BINARY_SUBSCR", "BINARY_SLICE",
    "COMPARE_OP", "IS_OP", "CONTAINS_OP",
    "POP_JUMP_IF_FALSE", "POP_JUMP_IF_TRUE", "POP_JUMP_IF_NONE",
    "POP_JUMP_IF_NOT_NONE", "JUMP_FORWARD", "JUMP_BACKWARD",
    "JUMP_BACKWARD_NO_INTERRUPT",
    # 3.11 跳转别名 + 3.13/3.14 NOT_TAKEN 空操作
    "POP_JUMP_FORWARD_IF_FALSE", "POP_JUMP_FORWARD_IF_TRUE",
    "POP_JUMP_FORWARD_IF_NONE", "POP_JUMP_FORWARD_IF_NOT_NONE",
    "NOT_TAKEN",
    "UNARY_NEGATIVE", "UNARY_NOT", "UNARY_INVERT",
    "GET_ITER", "FOR_ITER", "END_FOR",
    "BUILD_LIST", "BUILD_TUPLE", "BUILD_MAP", "BUILD_SET",
    "LIST_APPEND", "MAP_ADD", "SET_ADD",
    "COPY", "SWAP", "RESUME", "TO_BOOL",
    "FORMAT_SIMPLE", "FORMAT_WITH_SPEC", "FORMAT_VALUE", "CONVERT_VALUE",
    "BUILD_STRING",
    "KW_NAMES", "CALL", "CALL_KW", "IMPORT_NAME", "IMPORT_FROM",
    "PRECALL",                    # 3.11：CALL 前置标记（等价 nop）
    "LOAD_SMALL_INT",             # 3.14：arg 即整数值
    "LOAD_FAST_BORROW",           # 3.14：同 LOAD_FAST（借用语义对我们透明）
    "LOAD_FAST_BORROW_LOAD_FAST_BORROW",   # 3.14 融合对（4 位×2 打包）
    "STORE_FAST_BORROW_STORE_FAST_BORROW", # 3.14 融合对
    "JUMP",                       # 3.14：绝对跳转（取代 FORWARD/BACKWARD）
    "POP_ITER",                  # 3.14：循环收尾弹迭代器
    # ---- v1.12 H3：异常处理（简单 try/except；仅 py 端解释器执行）----
    "PUSH_EXC_INFO", "CHECK_EXC_MATCH", "POP_EXCEPT", "RERAISE",
    "RAISE_VARARGS",
    # ---- v1.11.3：闭包（deref 池；cells 由 dyn 定义点捕获）----
    "LOAD_DEREF", "STORE_DEREF", "MAKE_CELL", "COPY_FREE_VARS",
    "LOAD_CLOSURE",
    # ---- v1.11.10：覆盖率扩展 ----
    "UNPACK_SEQUENCE", "BUILD_CONST_KEY_MAP", "LOAD_NAME",
    "DICT_UPDATE", "LIST_EXTEND", "EXTENDED_ARG",
    # 3.12+ 推导式内联（PEP 709）：保存/清空再恢复循环变量；
    # 与 SWAP/STORE_FAST 组合，VM 栈机可直接承载（v1.12 差分验证）
    "LOAD_FAST_AND_CLEAR",

    # ---- v1.11.5：生成器帧挂起（YIELD 由 _vm_run 协程实现）----
    "YIELD_VALUE", "CALL_INTRINSIC_1",
}
_JUMP = {
    "POP_JUMP_IF_FALSE", "POP_JUMP_IF_TRUE", "POP_JUMP_IF_NONE",
    "POP_JUMP_IF_NOT_NONE", "JUMP_FORWARD", "JUMP_BACKWARD",
    "JUMP_BACKWARD_NO_INTERRUPT", "FOR_ITER", "JUMP",
    "POP_JUMP_FORWARD_IF_FALSE", "POP_JUMP_FORWARD_IF_TRUE",
    "POP_JUMP_FORWARD_IF_NONE", "POP_JUMP_FORWARD_IF_NOT_NONE",
}
# arg 是「索引 << 1 | flag」的指令（3.11+）
_FLAG_IDX = {"LOAD_GLOBAL", "LOAD_ATTR", "LOAD_METHOD", "STORE_ATTR",
             "DELETE_ATTR", "IMPORT_NAME", "IMPORT_FROM", "KW_NAMES"}
_IDX_CONSTS = {"LOAD_CONST", "KW_NAMES"}
_IDX_VARS = {"LOAD_FAST", "STORE_FAST", "DELETE_FAST", "LOAD_FAST_CHECK"}
# 3.13 融合指令：arg 打包两个 4 位局部索引（v1 << 4 | v2）；
# 编译器仅在两个索引都 < 16 时生成融合形式（v1.1 实测 3.13.6）
_IDX_VARS_FUSED = {"LOAD_FAST_LOAD_FAST", "STORE_FAST_LOAD_FAST",
                   "STORE_FAST_STORE_FAST"}
_IDX_NAMES = {"LOAD_GLOBAL", "STORE_GLOBAL", "LOAD_ATTR", "STORE_ATTR",
              "DELETE_ATTR", "LOAD_METHOD", "IMPORT_NAME", "IMPORT_FROM",
              "KW_NAMES"}

_CACHE = _opmod.opmap.get("CACHE", 0)
_V311 = sys.version_info >= (3, 11)


def _exc_varint(it):
    """CPython 异常表 varint：低 6 位为值，bit6(0x40) 为连续位。"""
    b = next(it)
    val = b & 63
    while b & 64:
        b = next(it)
        val = (val << 6) + (b & 63)
    return val


def _parse_exc_table(raw):
    """解析 co_exceptiontable → [(start, end, target, depth, lasti)]。

    与 CPython dis._parse_exception_table 同格式：start/length/target
    为 varint×2 的字节偏移，end 为右开界；dl 的 bit0 是 lasti 标志。
    """
    it = iter(raw)
    out = []
    try:
        while True:
            start = _exc_varint(it) * 2
            length = _exc_varint(it) * 2
            end = start + length
            target = _exc_varint(it) * 2
            dl = _exc_varint(it)
            out.append((start, end, target, dl >> 1, bool(dl & 1)))
    except StopIteration:
        return out


# v0.9-2 C-VM 核心子集（纯计算函数：无调用/属性/容器/全局引用）
_CVM_SET = {
    "NOP", "POP_TOP", "RESUME", "RETURN_VALUE", "RETURN_CONST",
    "LOAD_CONST", "LOAD_FAST", "STORE_FAST",
    "BINARY_OP", "COMPARE_OP",
    # v1.11.27-fix：IS_OP / CONTAINS_OP / UNARY_INVERT / JUMP_BACKWARD_NO_INTERRUPT
    # 现已在 apelockrt.c 的 switch(g_op_kind) 实现，重新纳入 C-VM 白名单，
    # 使含 in / is / not in / ~ / 无中断向后跳转的函数可走更快的 C 解释器。
    "IS_OP", "CONTAINS_OP", "UNARY_INVERT", "JUMP_BACKWARD_NO_INTERRUPT",
    # v1.11.27-fix：3.11-3.14 编译器高频发射的融合/布尔指令，补齐 C-VM 实现后
    # 纳入，避免绝大多数真实函数因 LOAD_FAST_LOAD_FAST / TO_BOOL / STORE_SUBSCR
    # 等被迫退回 Python VM。
    "LOAD_FAST_LOAD_FAST", "TO_BOOL", "STORE_SUBSCR",
    "STORE_FAST_LOAD_FAST", "STORE_FAST_STORE_FAST",
    "POP_JUMP_IF_FALSE", "POP_JUMP_IF_TRUE",
    "JUMP_FORWARD", "JUMP_BACKWARD",
    "UNARY_NEGATIVE", "UNARY_NOT",
    "COPY", "SWAP",
    # ---- v1.7 vmext：可调用子集（C 端动态 opcode 解析 + 差分验证）----
    "PUSH_NULL", "LOAD_SMALL_INT", "LOAD_GLOBAL", "LOAD_ATTR",
    "CALL", "KW_NAMES", "CALL_KW",
    "BUILD_LIST", "BUILD_TUPLE", "BUILD_MAP", "BINARY_SUBSCR",
    "POP_JUMP_IF_NONE", "POP_JUMP_IF_NOT_NONE",
    "GET_ITER", "FOR_ITER", "END_FOR", "POP_ITER",
    # v1.11.4：闭包（cells 经 globals 传入 C 解释器）
    "LOAD_DEREF", "STORE_DEREF", "LOAD_CLOSURE", "MAKE_CELL",
    "COPY_FREE_VARS",
    # v1.11.5：异常 unwind（异常表经 globals 传入 C 解释器）
    "PUSH_EXC_INFO", "CHECK_EXC_MATCH", "POP_EXCEPT", "RERAISE",
    "DELETE_FAST",
    # v1.11.63：推导式（PEP 709 内联进宿主函数）+ try/finally 的
    # LOAD_FAST_CHECK。补齐后含推导式/try-finally 的函数不再整体掉回
    # Py-VM（此前占真实业务函数的大头）。
    "LOAD_FAST_AND_CLEAR", "LOAD_FAST_CHECK",
    "LIST_APPEND", "SET_ADD", "MAP_ADD", "BUILD_SET",
    "LIST_EXTEND", "DICT_UPDATE",
    # v1.9.1：3.11 LOAD_METHOD 与 3.14 BORROW 对已有 C 处理器
}
# v1.11.63：3.13+ 的 opcode.opmap 里混有**伪指令**（JUMP=256 …
# STORE_FAST_MAYBE_NULL=267，含 LOAD_CLOSURE=258 / LOAD_METHOD=259）。
# 伪指令永远不出现在真实字节码中，留在白名单里既无用又危险：C 端
# ensure_opnums 会把 258 当成 opcode 去写 g_vm_cls[256]（越界写）。
# 这里统一按「真实 opcode」过滤，语义不变（dis 本就不会产出伪指令）。
_CVM_SET = {_n for _n in _CVM_SET
            if _n in _opmod.opmap and _opmod.opmap[_n] < 256}


def compile_to_vm(fn_code, rng):
    """编译函数 code object → (vm_bytes, meta, target)；不支持返回 None。

    target = "c"（核心子集，C 解释器执行）/ "py"（扩展集，Python 解释器）。
    meta = {"consts", "names", "vars", "op_inv", "nslots", "py"}
    全部索引已置换；op_inv[slot_op] = cpython_op。
    """
    if sys.version_info[:2] not in ((3, 11), (3, 12), (3, 13), (3, 14)):
        return None
    # v1.11.5：生成器可 VM 化（帧挂起）；协程/异步生成器仍回退
    _CO_GEN = 0x20
    _CO_COROUTINE = 0x80
    _CO_ASYNC_GEN = 0x200
    # v1.11.29：*args / **kwargs / keyword-only 参数需要 VM 帧在入口完整
    # 执行 CPython 的参数绑定（填充可变参数槽、kwdefaults）。旧版只按
    # 位置参数填 slot，未绑定槽读成 None → 大文件工程常见的
    # ``def f(a, b=0, *args, **kw)`` 在 VM 里执行 ``sorted(kw)`` 时抛
    # TypeError / UnboundLocalError。这里保守回退 marshal（dyn 仍加密），
    # 待参数绑定完整实现后再放开。
    _CO_VARARGS = 0x04
    _CO_VARKEYWORDS = 0x08
    flags = fn_code.co_flags
    if flags & (_CO_COROUTINE | _CO_ASYNC_GEN):
        return None
    if flags & (_CO_VARARGS | _CO_VARKEYWORDS) or \
            fn_code.co_kwonlyargcount > 0:
        return None
    is_gen = bool(flags & _CO_GEN)
    try:
        ins = list(dis.get_instructions(fn_code))
    except Exception:
        return None
    ins = [x for x in ins if x.opcode != _CACHE]
    if is_gen and len(ins) >= 2 and ins[0].opname == "RETURN_GENERATOR"             and ins[1].opname == "POP_TOP":
        # 生成器入口由 _vm_gen 包装承担；去掉 RETURN_GENERATOR/POP_TOP
        ins = ins[2:]
    if not ins:
        return None
    for x in ins:
        if x.opname not in _SUPPORTED:
            return None
        if x.opname == "CALL_INTRINSIC_1" and (x.arg or 0) != 3:
            return None      # 仅支持 STOPITERATION_ERROR 内建
    # v1.11.3：闭包 deref 池（cellvars + freevars；arg 为 localsplus 索引）
    nvars = len(fn_code.co_varnames)
    ncells = len(fn_code.co_cellvars)
    nderefs = ncells + len(fn_code.co_freevars)
    d_perm = list(range(nderefs))
    if nderefs:
        rng.shuffle(d_perm)
    d_inv = [0] * nderefs
    for _j, _p in enumerate(d_perm):
        d_inv[_p] = _j

    # v0.9-2 分级：核心子集（无调用/属性/容器/全局）→ C 解释器
    target = "c" if all(x.opname in _CVM_SET for x in ins) else "py"
    # v1.11.4：闭包可由 C-VM 执行（cells 经 globals['__ap_vm_cells__']
    # 传入；deref 池由 _apVmCall 按槽位序展开）
    if is_gen:
        target = "py"      # 生成器帧挂起仅在 Python VM 实现

    op_perm = list(range(256))
    rng.shuffle(op_perm)                       # slot_op = op_perm[cp_op]
    op_inv = [0] * 256
    for c, s in enumerate(op_perm):
        op_inv[s] = c
    c_perm = list(range(len(fn_code.co_consts)))
    rng.shuffle(c_perm)
    c_inv = [0] * len(c_perm)                  # inv[arg_in] = arg_out
    for j, p in enumerate(c_perm):
        c_inv[p] = j
    n_perm = list(range(len(fn_code.co_names)))
    rng.shuffle(n_perm)
    n_inv = [0] * len(n_perm)
    for j, p in enumerate(n_perm):
        n_inv[p] = j
    v_perm = list(range(len(fn_code.co_varnames)))
    rng.shuffle(v_perm)
    v_inv = [0] * len(v_perm)
    for j, p in enumerate(v_perm):
        v_inv[p] = j

    off2slot = {}
    slot = 0
    for x in ins:
        off2slot[x.offset] = slot
        slot += 1
    nslots = slot

    # ---- v1.12 H3：异常表 → 槽位区间（py 端解释器 unwind 用）----
    # 覆盖区间 [start, end) 的字节偏移映射为槽位右开区间 [st_slot, en_slot)；
    # 任一 start/target 偏移落在 CACHE 等未建槽指令上 → 整体回退 marshal。
    exc_entries = []
    if fn_code.co_exceptiontable:
        import bisect as _bs
        offs_sorted = sorted(off2slot)
        for (st, en, tg, dp, li) in _parse_exc_table(fn_code.co_exceptiontable):
            if st not in off2slot or tg not in off2slot:
                return None
            st_slot = off2slot[st]
            tg_slot = off2slot[tg]
            en_idx = _bs.bisect_left(offs_sorted, en)
            en_slot = en_idx if en_idx < len(offs_sorted) else nslots
            if en_slot <= st_slot:
                return None
            exc_entries.append([st_slot, en_slot, tg_slot, dp, 1 if li else 0])
        if not exc_entries:
            return None
        # v1.11.5：异常 unwind 已下沉 C 解释器（target 由支持集决定）；
        # 3.11 的异常表路径未做 C 端实测 → 保守回退 Python VM
        if sys.version_info[:2] == (3, 11):
            target = "py"

    out = bytearray()
    for x in ins:
        s_op = op_perm[x.opcode]
        nm = x.opname
        arg = x.arg or 0
        if nm == "RETURN_CONST":
            arg = c_inv[arg] if arg < len(c_inv) else arg
        elif nm in _IDX_CONSTS:
            arg = c_inv[arg] if arg < len(c_inv) else arg
        elif nm == "LOAD_NAME":
            arg = n_inv[arg] if arg < len(n_inv) else arg
        elif nm == "LOAD_FAST_AND_CLEAR":
            arg = v_inv[arg] if arg < len(v_inv) else arg
        elif nm in ("LOAD_DEREF", "STORE_DEREF", "MAKE_CELL",
                    "LOAD_CLOSURE"):
            k = arg - nvars
            arg = d_inv[k] if 0 <= k < nderefs else arg
        elif nm in _IDX_VARS or nm == "LOAD_FAST_BORROW":
            arg = v_inv[arg] if arg < len(v_inv) else arg
        elif nm in _IDX_VARS_FUSED or nm.endswith(
                "_BORROW_LOAD_FAST_BORROW") or nm.endswith(
                "_BORROW_STORE_FAST_BORROW"):
            a1, a2 = arg >> 4, arg & 0xF
            arg = ((v_inv[a1] if a1 < len(v_inv) else a1) << 4
                   | (v_inv[a2] if a2 < len(v_inv) else a2))
        elif nm == "KW_NAMES" and sys.version_info[:2] == (3, 11):
            arg = c_inv[arg] if arg < len(c_inv) else arg
        elif nm == "LOAD_METHOD" and sys.version_info[:2] == (3, 11):
            arg = n_inv[arg] if arg < len(n_inv) else arg  # 3.11 裸索引
        elif nm in _IDX_NAMES:
            # 名字索引的位移/标志位规则随版本与指令而异（3.11–3.14 实测）：
            #   LOAD_GLOBAL : 3.11+ 统一 (idx<<1)|flag
            #   LOAD_ATTR   : 3.11 裸索引；3.12+ (idx<<1)|flag（低位 method 标志）
            #   其余（STORE_ATTR/DELETE_ATTR/STORE_GLOBAL/IMPORT_*/STORE_NAME）：
            #   全版本裸索引——此前统一按 (idx<<1) 处理，3.11 属性/全局写入
            #   与所有版本的 STORE_ATTR 都取错名字（v1.12 差分实证修复）
            _shift = (nm == "LOAD_GLOBAL" and _V311) or \
                     (nm == "LOAD_ATTR" and sys.version_info >= (3, 12))
            if _shift:
                idx, flag = arg >> 1, arg & 1
                arg = (n_inv[idx] if idx < len(n_inv) else idx) << 1 | flag
            else:
                arg = n_inv[arg] if arg < len(n_inv) else arg
        elif nm in _JUMP:
            arg = off2slot.get(x.argval, 0)   # argval=绝对目标 offset（3.12 统一）
        out += s_op.to_bytes(2, "little") + arg.to_bytes(4, "little")

    meta = {
        # 配套关系：arg_out = perm_inv[arg_in]，池 D[j] = orig[perm[j]]
        # → D[arg_out] = orig[perm[perm_inv[arg_in]]] = orig[arg_in]（闭环）
        "consts": [fn_code.co_consts[i] for i in c_perm],
        "names": [fn_code.co_names[i] for i in n_perm],
        "vars": [fn_code.co_varnames[i] for i in v_perm],
        "aperm": list(v_inv),    # 实参 i → 槽 v_inv[i]（与 LOAD_FAST 编码一致）
        "argc": fn_code.co_argcount,
        "op_inv": op_inv,
        "nslots": nslots,
        "target": target,
        "exc": exc_entries,
        "nderefs": nderefs, "ncells": ncells, "dperm": d_inv,
        "gen": is_gen,
        "py": "%d.%d" % sys.version_info[:2],
    }
    return bytes(out), meta


def build_vm_runtime():
    """注入产物骨架的解释器源码（同源 vmrun 模块整体源码）。

    直读文件而非 inspect.getsource：linecache 会缓存旧内容，
    同进程内多次构建时会把旧版解释器打进产物（v1.1 olfactometer 调试实证）。
    """
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vmrun.py")
    with open(path, encoding="utf-8") as f:
        return f.read() + "\n"
