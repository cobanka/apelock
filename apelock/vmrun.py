# -*- coding: utf-8 -*-
"""v0.9 VM 解释器（Python 栈机，精确 3.12 栈语义）。

本模块是"单一事实来源"：构建端用 inspect.getsource 把 _vm_exec 连同
BINOPS/CMPS 表注入产物加载器骨架（同源保证），本地可直接单测。

精确语义（3.12）：
* CALL：栈序 ...callable, self_or_null, [kw_marker], args...
  KW_NAMES 压哨兵元组 ("__ap_kw__", names 索引元组)，CALL 弹出组 kwargs；
* 名字类 oparg 随版本而异：LOAD_GLOBAL 全版本 (idx<<1)|flag；LOAD_ATTR
  3.11 裸索引、3.12+ (idx<<1)|flag；STORE_ATTR/DELETE_ATTR/STORE_GLOBAL/
  LOAD_NAME/STORE_NAME/IMPORT_* 全版本裸索引；COMPARE_OP 3.11 裸索引、
  3.12 >>4、3.13+ >>5（3.11–3.14 实测校准）；
* 每指令定长槽 [op:2B][arg:4B]，opcode 经 op_inv 反查 CPython 编号。
"""

import builtins as _blt
import opcode as _opmod
import operator as _operator
import sys

_BLT_DICT = _blt.__dict__
_MISSING = object()
# 局部变量「未绑定」哨兵（v1.11.18）：对应 CPython 的 NULL。
# 用途：LOAD_FAST_AND_CLEAR 保存/恢复推导式变量时区分「未绑定」与 None；
# 读取哨兵 → UnboundLocalError（与 CPython 一致，而非静默返回 None）。
_UNBOUND = object()


def _lget(L, V, i):
    """取局部变量；未绑定则抛 UnboundLocalError（CPython NULL 语义）。"""
    v = L[i]
    if v is _UNBOUND:
        raise UnboundLocalError(
            "local variable %r referenced before assignment"
            % (V[i] if V and i < len(V) else i))
    return v


def _vm_run(code, meta, args, g, refuse):
    """VM 帧驱动（可挂起）：生成器函数在 YIELD_VALUE 处 yield。

    code=槽序列 bytes；meta=编译元数据；args=实参元组。
    普通函数直接跑到 return；生成器按需 resume。
    """
    C, N, V = meta["consts"], meta["names"], meta["vars"]
    op_inv = meta["op_inv"]
    nslots = meta["nslots"]
    aperm = meta["aperm"]                      # 实参 i → 填充槽（池已乱序）
    argc = meta["argc"]                        # 位置参数个数（defaults 属参数区尾部）
    s = []
    L = [_UNBOUND] * len(V)
    d = meta.get("defaults") or ()
    base_i = argc - len(d)
    for _j, _dv in enumerate(d):               # 默认值先填（CPython 语义）
        L[aperm[base_i + _j]] = _dv
    for _i, _a in enumerate(args):             # 实参后填（覆盖同名槽）
        L[aperm[_i]] = _a
    # v1.11.3：闭包 cell 池。cells 由 dyn 定义点捕获（freevars 顺序）；
    # 编码 arg 已按 dperm 置换到 deref 槽。
    nderefs = meta.get("nderefs") or 0
    ncells = meta.get("ncells") or 0
    d_inv = meta.get("dperm") or ()
    D = [None] * nderefs
    cells_in = meta.get("cells") or ()
    for _ci, _cell in enumerate(cells_in):
        _k = ncells + _ci
        if _k < nderefs and _k < len(d_inv):
            D[d_inv[_k]] = _cell
    pc = 0
    kwn = None
    exc_tab = meta.get("exc") or []   # [(st,en,tg,dp,li)] 槽位区间（右开）
    exc_stack = []                    # 异常上下文栈（PUSH_EXC_INFO/POP_EXCEPT）
    v311 = sys.version_info >= (3, 11)
    v312 = sys.version_info >= (3, 12)
    v313 = sys.version_info >= (3, 13)
    # v1.11.62：CALL 栈布局在 3.13 反转（原误记为 3.14）：
    #   3.11–3.12 [so, callable, args]；3.13+ [callable, so, args]
    # 3.13 dis："name + NULL"，x(1) → LOAD_FAST x / PUSH_NULL / … / CALL。
    while pc < nslots:
        here = pc                     # 当前指令槽（异常表 unwind 用）
        b = code[pc * 6:(pc + 1) * 6]
        op = op_inv[b[0] | (b[1] << 8)]
        arg = int.from_bytes(b[2:6], "little")
        nm = _OPNAMES[op]
        pc += 1
        if _VM_TRACE:
            import sys as _ts
            _ts.stderr.write("[pyvm] pc=%d op=%s arg=%d sp=%d\n"
                             % (here, nm, arg, len(s)))
        try:
            if nm == "YIELD_VALUE":
                # 挂起：把产出值交给调用方；恢复时把 send 值压栈
                # （CPython 语义：YIELD_VALUE 的结果是 send 进来的值）
                _sent = yield s.pop()
                s.append(_sent)
            elif nm == "CALL_INTRINSIC_1":
                # 仅支持 INTRINSIC_STOPITERATION_ERROR（generator 退出转换）
                _v = s.pop()
                if arg == 3 and isinstance(_v, StopIteration):
                    s.append(RuntimeError(
                        "generator raised StopIteration"))
                else:
                    s.append(_v)
            elif nm == "LOAD_CONST":
                s.append(C[arg])
            elif nm == "RETURN_CONST":
                return C[arg]
            elif nm == "LOAD_FAST":
                s.append(_lget(L, V, arg))
            elif nm == "LOAD_FAST_CHECK":
                s.append(_lget(L, V, arg))
            elif nm == "LOAD_FAST_LOAD_FAST":
                a1, a2 = arg >> 4, arg & 0xF
                s.append(_lget(L, V, a1))
                s.append(_lget(L, V, a2))
            elif nm == "STORE_FAST_LOAD_FAST":
                a1, a2 = arg >> 4, arg & 0xF
                L[a1] = s.pop()
                s.append(_lget(L, V, a2))
            elif nm == "STORE_FAST_STORE_FAST":
                a1, a2 = arg >> 4, arg & 0xF
                v2 = s.pop()
                L[a1] = s.pop()
                L[a2] = v2
            elif nm == "STORE_FAST":
                L[arg] = s.pop()
            elif nm == "PRECALL":
                pass                       # 3.11：CALL 前置标记（栈布局不变）
            elif nm == "LOAD_SMALL_INT":
                s.append(arg)              # 3.14：arg 即小整数值
            elif nm == "LOAD_FAST_BORROW":
                s.append(_lget(L, V, arg))
            elif nm == "LOAD_FAST_BORROW_LOAD_FAST_BORROW":
                a1, a2 = arg >> 4, arg & 0xF
                s.append(_lget(L, V, a1))
                s.append(_lget(L, V, a2))
            elif nm == "STORE_FAST_BORROW_STORE_FAST_BORROW":
                a1, a2 = arg >> 4, arg & 0xF
                v2 = s.pop()
                L[a1] = s.pop()
                L[a2] = v2
            elif nm == "LOAD_GLOBAL":
                name = N[arg >> 1] if v311 else N[arg]
                v = g.get(name, _BLT_DICT.get(name, _MISSING))
                if v is _MISSING:
                    refuse("VM: global not found " + name)
                if v311 and (arg & 1):
                    # 调用形式：附加 self_or_null 槽。3.13 起 callable 在下、
                    # NULL 在上；3.11–3.12 相反。
                    if v313:
                        s.append(v)
                        s.append(None)
                    else:
                        s.append(None)
                        s.append(v)
                else:
                    s.append(v)
            elif nm == "STORE_GLOBAL":
                g[N[arg]] = s.pop()
            elif nm == "LOAD_ATTR":
                obj = s.pop()
                if v312:
                    name = N[arg >> 1]
                    if arg & 1:
                        # 调用形式：附加 self_or_null。用已绑定方法 + None，
                        # 3.13 起 callable 在下、3.11–3.12 相反。
                        if v313:
                            s.append(getattr(obj, name))
                            s.append(None)
                        else:
                            s.append(None)
                            s.append(getattr(obj, name))
                    else:
                        s.append(getattr(obj, name))
                else:
                    # 3.11：LOAD_ATTR 是裸索引（无 method 标志位）
                    s.append(getattr(obj, N[arg]))
            elif nm == "STORE_ATTR":
                setattr(s.pop(), N[arg], s.pop())
            elif nm == "LOAD_METHOD":
                # 仅 3.11 存在；arg 为裸名字索引。绑定方法 + NULL，
                # 3.11–3.13 布局：self_or_null 在下、callable 在上。
                ob = s.pop()
                s.append(None)
                s.append(getattr(ob, N[arg]))
            elif nm == "KW_NAMES":
                kwn = C[arg]
            elif nm == "CALL":
                # 本 ISA 设计：KW_NAMES 不压栈，名字存 kwn；
                # oparg 计数含 kwargs 值（在栈顶），先切 kw 值再取位置参数
                kwargs = None
                n_pos = arg
                if kwn is not None:
                    kv = s[-len(kwn):] if kwn else []
                    if kwn:
                        del s[-len(kwn):]
                    kwargs = dict(zip(kwn, kv))
                    n_pos = arg - len(kwn)
                    kwn = None
                a = s[-n_pos:] if n_pos else []
                if n_pos:
                    del s[-n_pos:]
                if v313:
                    so = s.pop()
                    f = s.pop()
                else:
                    f = s.pop()
                    so = s.pop()
                if f is None:   # 裸 TypeError 无法定位栈布局错误
                    refuse("VM: CALL 目标为 None（pc=%d so=%s）"
                           % (pc, type(so).__name__))
                if so is not None:
                    s.append(f(so, *a) if not kwargs else
                             f(so, *a, **kwargs))
                else:
                    s.append(f(*a) if not kwargs else f(*a, **kwargs))
            elif nm == "BINARY_OP":
                b = s.pop()
                a = s.pop()
                f = _BINOPS.get(arg)
                if f is not None:
                    s.append(f(a, b))
                else:
                    s.append(a[b])     # 3.14 NB_SUBSCRIPT（折叠的 BINARY_SUBSCR）
            elif nm == "BINARY_SUBSCR":
                k = s.pop()
                s.append(s.pop()[k])
            elif nm == "STORE_SUBSCR":
                if len(s) < 3:
                    refuse("VM: STORE_SUBSCR underflow pc=%d sp=%d trace=%s"
                           % (pc, len(s),
                              [_OPNAMES[op_inv[code[k*6] | (code[k*6+1] << 8)]]
                               for k in range(pc)]))
                k = s.pop()
                c = s.pop()
                c[k] = s.pop()
            elif nm == "COMPARE_OP":
                if len(s) < 2:
                    refuse("VM: COMPARE_OP underflow pc=%d nm=%s sp=%d slots_so_far=%s"
                           % (pc, nm, len(s),
                              [_OPNAMES[op_inv[code[k*6] | (code[k*6+1] << 8)]]
                               for k in range(pc)]))
                b = s.pop()
                a = s.pop()
                # 3.11：COMPARE_OP 为裸比较索引（0–5）；
                # 3.12：cmp 索引在 bit4+，低 4 位 TO_BOOL mask；
                # 3.13/3.14：索引在 bit5+，低 5 位为标志
                if sys.version_info < (3, 12):
                    lo = arg
                elif sys.version_info >= (3, 13):
                    lo = arg >> 5
                else:
                    lo = arg >> 4
                s.append(_CMPS[lo](a, b) if lo < 6 else (a == b))
            elif nm == "IS_OP":
                b = s.pop()
                a = s.pop()
                s.append(a is b if arg == 0 else a is not b)
            elif nm == "CONTAINS_OP":
                b = s.pop()
                a = s.pop()
                s.append(a in b if arg == 0 else a not in b)
            elif nm in ("POP_JUMP_IF_FALSE", "POP_JUMP_FORWARD_IF_FALSE"):
                if not s.pop():
                    pc = arg
            elif nm in ("POP_JUMP_IF_TRUE", "POP_JUMP_FORWARD_IF_TRUE"):
                if s.pop():
                    pc = arg
            elif nm in ("POP_JUMP_IF_NONE", "POP_JUMP_FORWARD_IF_NONE"):
                if s.pop() is None:
                    pc = arg
            elif nm in ("POP_JUMP_IF_NOT_NONE",
                        "POP_JUMP_FORWARD_IF_NOT_NONE"):
                if s.pop() is not None:
                    pc = arg
            elif nm == "JUMP_FORWARD" or nm == "JUMP_BACKWARD" \
                    or nm == "JUMP_BACKWARD_NO_INTERRUPT" or nm == "JUMP":
                pc = arg
            elif nm == "RETURN_VALUE":
                return s.pop()
            elif nm == "UNARY_NEGATIVE":
                s.append(-s.pop())
            elif nm == "UNARY_NOT":
                s.append(not s.pop())
            elif nm == "UNARY_INVERT":
                s.append(~s.pop())
            elif nm == "POP_TOP":
                s.pop()
            elif nm == "COPY":
                s.append(s[-arg])
            elif nm == "SWAP":
                s[-arg], s[-1] = s[-1], s[-arg]
            elif nm == "GET_ITER":
                s.append(iter(s.pop()))
            elif nm == "FOR_ITER":
                try:
                    s.append(next(s[-1]))
                except StopIteration:
                    # 3.12：耗尽时迭代器留在栈上，跳到 END_FOR 由它弹出
                    pc = arg
            elif nm == "END_FOR":
                # 3.12：耗尽跳到 END_FOR，由它弹迭代器；
                # 3.13/3.14：标记（弹出交给随后的 POP_TOP / POP_ITER）
                if not v313:
                    s.pop()
            elif nm == "POP_ITER":
                s.pop()                # 3.14：循环收尾弹迭代器
            elif nm == "CALL_KW":
                # 3.13：栈顶是名字 tuple（const），其下是 kw 值、位置参数、
                # self_or_null、callable；oparg = 位置参数 + kw 值总数
                names_t = s.pop()
                nkw = len(names_t)
                kv = s[-nkw:] if nkw else []
                if nkw:
                    del s[-nkw:]
                kwargs = dict(zip(names_t, kv))
                n_pos = arg - nkw
                a = s[-n_pos:] if n_pos else []
                if n_pos:
                    del s[-n_pos:]
                if v313:
                    so = s.pop()
                    f = s.pop()
                else:
                    f = s.pop()
                    so = s.pop()
                s.append(f(*a, **kwargs) if so is None
                         else f(so, *a, **kwargs))
            elif nm == "BUILD_LIST":
                n = arg
                xs = s[-n:] if n else []
                if n:
                    del s[-n:]
                s.append(list(xs))
            elif nm == "BUILD_TUPLE":
                n = arg
                xs = s[-n:] if n else []
                if n:
                    del s[-n:]
                s.append(tuple(xs))
            elif nm == "BUILD_MAP":
                n = arg
                xs = s[-2 * n:] if n else []
                if n:
                    del s[-2 * n:]
                s.append({xs[i]: xs[i + 1] for i in range(0, len(xs), 2)})
            elif nm == "BUILD_SLICE":
                n = arg
                xs = s[-n:] if n else []
                if n:
                    del s[-n:]
                s.append(slice(*xs))
            elif nm == "BUILD_SET":
                n = arg
                xs = s[-n:] if n else []
                if n:
                    del s[-n:]
                s.append(set(xs))
            elif nm == "BUILD_STRING":
                n = arg
                xs = s[-n:] if n else []
                if n:
                    del s[-n:]
                s.append("".join(xs))
            elif nm == "LIST_APPEND":
                _v = s.pop()              # 先弹值：CPython 语义为 POP 后 PEEK
                s[-arg].append(_v)
            elif nm == "SET_ADD":
                _v = s.pop()
                s[-arg].add(_v)
            elif nm == "MAP_ADD":
                _v = s.pop()              # value
                _k = s.pop()              # key
                s[-arg][_k] = _v
            elif nm == "UNPACK_SEQUENCE":
                _seq = list(s.pop())
                if len(_seq) != arg:
                    refuse("VM: UNPACK_SEQUENCE count mismatch")
                for _v in reversed(_seq):
                    s.append(_v)
            elif nm == "BUILD_CONST_KEY_MAP":
                _keys = s.pop()
                _vs = s[-arg:] if arg else []
                if arg:
                    del s[-arg:]
                s.append(dict(zip(_keys, _vs)))
            elif nm == "DICT_UPDATE":
                _upd = s.pop()
                s[-arg].update(_upd)
            elif nm == "LIST_EXTEND":
                _ext = s.pop()
                s[-arg].extend(_ext)
            elif nm == "LOAD_FAST_AND_CLEAR":
                # 压旧值并清空槽位（未绑定 → 压 _UNBOUND，等价 CPython NULL）；
                # 恢复由随后的 STORE_FAST 完成
                s.append(L[arg])
                L[arg] = _UNBOUND
            elif nm == "EXTENDED_ARG":
                pass
            elif nm == "LOAD_NAME":
                s.append(g[N[arg]])
            elif nm == "STORE_NAME":
                g[N[arg]] = s.pop()
            elif nm == "IMPORT_NAME":
                frm = s.pop()
                s.pop()                     # fromlist（仅弹栈维持栈平衡）
                mod = __import__(N[arg], g, None,
                                 None if frm == ("*",) else tuple(frm or ()), 0)
                s.append(mod)
            elif nm == "IMPORT_FROM":
                s.append(getattr(s[-1], N[arg]))
            elif nm == "FORMAT_VALUE":
                has_spec = bool(arg & 0x04)
                v = s.pop()
                sp = s.pop() if has_spec else ""
                v = {0: v, 1: str(v), 2: repr(v), 3: ascii(v)}[arg & 0x03]
                s.append(format(v, sp))
            elif nm == "FORMAT_SIMPLE":
                s.append(format(s.pop()))
            elif nm == "FORMAT_WITH_SPEC":
                sp = s.pop()
                s.append(format(s.pop(), sp))
            elif nm == "CONVERT_VALUE":
                k = arg & 3
                v = s.pop()
                s.append({0: float, 1: complex, 2: bool, 3: str}[k](v))
            elif nm == "LOAD_DEREF":
                _cell = D[arg]
                try:
                    s.append(_cell.cell_contents)
                except ValueError:
                    raise NameError("free variable referenced before "
                                    "assignment") from None
            elif nm == "STORE_DEREF":
                D[arg].cell_contents = s.pop()
            elif nm == "LOAD_CLOSURE":
                s.append(D[arg])
            elif nm == "MAKE_CELL":
                # 创建空 cell（随后 STORE_DEREF 填充）；已存在则保留
                if D[arg] is None:
                    D[arg] = _mkcell()
            elif nm == "COPY_FREE_VARS":
                pass            # cells 已从 meta 预置
            elif nm == "PUSH_EXC_INFO":
                # CPython 语义：[new_exc] → [prev_exc, new_exc]；当前异常入栈
                new = s.pop()
                prev = exc_stack[-1] if exc_stack else None
                exc_stack.append(new)
                s.append(prev)
                s.append(new)
            elif nm == "CHECK_EXC_MATCH":
                # [exc, type] → [exc, bool]：弹出类型，按实例匹配
                t = s.pop()
                s.append(isinstance(s[-1], t))
            elif nm == "POP_EXCEPT":
                # 弹出 prev_exc，恢复上一级异常上下文
                s.pop()
                if exc_stack:
                    exc_stack.pop()
            elif nm == "RERAISE":
                # arg=0: [exc] 重抛；arg=1: [lasti, exc] 先弹 exc 再弹 lasti
                exc = s.pop()
                for _ in range(arg):
                    s.pop()
                raise exc
            elif nm == "RAISE_VARARGS":
                # arg: 0=bare raise（重抛当前活跃异常）1=raise TOS
                # 2=raise TOS1 from TOS。raise 后由本函数 unwind 块查表分发。
                if arg == 0:
                    if exc_stack:
                        raise exc_stack[-1]
                    refuse("VM: bare raise without active exception")
                elif arg == 1:
                    raise s.pop()
                else:
                    cause = s.pop()
                    v = s.pop()
                    raise v from cause
            elif nm == "DELETE_FAST":
                # 槽置未绑定哨兵（except-as 清理/显式 del 后读取 →
                # UnboundLocalError，与 CPython 一致）
                # v1.11.66：CPython 的 DELETE_FAST 对**已未绑定**的槽抛
                # UnboundLocalError（`def f(): del x` 即触发），旧实现静默
                # 置哨兵 → 与 CPython/C-VM 分歧。except-as 清理总是先
                # STORE_FAST 再 DELETE_FAST，不会误伤。
                if L[arg] is _UNBOUND:
                    raise UnboundLocalError(
                        "local variable %r referenced before assignment"
                        % (V[arg] if V and arg < len(V) else arg))
                L[arg] = _UNBOUND
            elif nm in ("RESUME", "TO_BOOL", "NOP", "PUSH_NULL", "NOT_TAKEN"):
                if nm == "PUSH_NULL":
                    s.append(None)
            else:
                refuse("VM: unsupported opcode " + nm)
        except Exception as _e:
            # v1.12 H3：指令异常 → 查表 unwind。取覆盖 here 的最小跨度条目
            # （= 最内层处理器）。depth 截断 → 压 lasti（若标志）→ 压异常
            # → 跳 target。RERAISE 的 raise 会再次进入本块实现清理链。
            if not exc_tab:
                raise
            hit = None
            best = None
            for _h in exc_tab:
                if _h[0] <= here < _h[1]:
                    span = _h[1] - _h[0]
                    if best is None or span < best:
                        best = span
                        hit = _h
            if hit is None:
                raise
            del s[hit[3]:]
            if hit[4]:
                s.append(here)        # lasti 占位（traceback 行号 v1 不保证）
            s.append(_e)
            pc = hit[2]
    refuse("VM: no RETURN reached")


def _mkcell():
    """创建空 cell 的可移植方式（无第三方依赖）。"""
    _v = None

    def _inner():
        return _v
    return _inner.__closure__[0]


import os as _os_t
_VM_TRACE = bool(_os_t.environ.get("APELOCK_VM_TRACE"))


_BINOPS = {}   # 3.12 NB_* 子码（opcode._nb_ops 仅 3.11+；解释器本身只在 3.12 运行）
if hasattr(_opmod, "_nb_ops"):
    _BINOPS = {   # 3.12 NB_* 子码：程序化从 opcode._nb_ops 构建（零手写，杜绝错位）
    i: getattr(_operator, {
        "NB_ADD": "add", "NB_AND": "and_", "NB_FLOOR_DIVIDE": "floordiv",
        "NB_LSHIFT": "lshift", "NB_MATRIX_MULTIPLY": "matmul",
        "NB_MULTIPLY": "mul", "NB_OR": "or_", "NB_POWER": "pow",
        "NB_RSHIFT": "rshift", "NB_SUBTRACT": "sub",
        "NB_TRUE_DIVIDE": "truediv", "NB_XOR": "xor",
        "NB_REMAINDER": "mod", "NB_SUBSCRIPT": None,
        # v1.12 H3：inplace 族（+= 等增强赋值编译为 NB_INPLACE_*）——
        # 用 operator.i* 保持列表等可变对象的原地语义
        "NB_INPLACE_ADD": "iadd", "NB_INPLACE_AND": "iand",
        "NB_INPLACE_FLOOR_DIVIDE": "ifloordiv", "NB_INPLACE_LSHIFT": "ilshift",
        "NB_INPLACE_MATRIX_MULTIPLY": "imatmul", "NB_INPLACE_MULTIPLY": "imul",
        "NB_INPLACE_OR": "ior", "NB_INPLACE_POWER": "ipow",
        "NB_INPLACE_REMAINDER": "imod", "NB_INPLACE_RSHIFT": "irshift",
        "NB_INPLACE_SUBTRACT": "isub", "NB_INPLACE_TRUE_DIVIDE": "itruediv",
        "NB_INPLACE_XOR": "ixor",
    }.get(nm, "__nb_unsupported__"))
    for i, (nm, _sym) in enumerate(_opmod._nb_ops)
    if {"NB_ADD": "add", "NB_AND": "and_", "NB_FLOOR_DIVIDE": "floordiv",
        "NB_LSHIFT": "lshift", "NB_MATRIX_MULTIPLY": "matmul",
        "NB_MULTIPLY": "mul", "NB_OR": "or_", "NB_POWER": "pow",
        "NB_RSHIFT": "rshift", "NB_SUBTRACT": "sub",
        "NB_TRUE_DIVIDE": "truediv", "NB_XOR": "xor",
        "NB_REMAINDER": "mod",
        "NB_INPLACE_ADD": "iadd", "NB_INPLACE_AND": "iand",
        "NB_INPLACE_FLOOR_DIVIDE": "ifloordiv", "NB_INPLACE_LSHIFT": "ilshift",
        "NB_INPLACE_MATRIX_MULTIPLY": "imatmul", "NB_INPLACE_MULTIPLY": "imul",
        "NB_INPLACE_OR": "ior", "NB_INPLACE_POWER": "ipow",
        "NB_INPLACE_REMAINDER": "imod", "NB_INPLACE_RSHIFT": "irshift",
        "NB_INPLACE_SUBTRACT": "isub", "NB_INPLACE_TRUE_DIVIDE": "itruediv",
        "NB_INPLACE_XOR": "ixor"}.get(nm)
}
_CMPS = [_operator.lt, _operator.le, _operator.eq, _operator.ne,
         _operator.gt, _operator.ge]

_OPNAMES = [_opmod.opname[i] for i in range(256)]


def _vm_exec(code, meta, args, g, refuse):
    """执行 VM 码到完成并返回结果（非生成器入口，保持原签名）。"""
    _it = _vm_run(code, meta, args, g, refuse)
    try:
        while True:
            next(_it)
    except StopIteration as _e:
        return _e.value


class _vm_gen:
    """VM 生成器包装：驱动可挂起 VM 帧（send/throw/close）。"""

    def __init__(self, code, meta, args, g, refuse):
        self._it = _vm_run(code, meta, args, g, refuse)
        self._done = False

    def __iter__(self):
        return self

    def __next__(self):
        return self.send(None)

    def send(self, _v):
        try:
            return self._it.send(_v)
        except StopIteration as _e:
            self._done = True
            raise StopIteration(_e.value) from None

    def throw(self, *a):
        try:
            return self._it.throw(*a)
        except StopIteration:
            self._done = True
            raise

    def close(self):
        try:
            self._it.close()
        finally:
            self._done = True
