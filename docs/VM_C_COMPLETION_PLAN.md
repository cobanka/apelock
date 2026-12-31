# VM 全集 C 化 + opcode 适配 — 收口方案（v1.11.25+）

> 本文档基于 `apelock/runtime_src/apelockrt.c` 的 `rt_vm_exec`（C-VM 引擎）与
> `apelock/vmrun.py`（Python-VM）代码实证。**路线图文字已落后于代码**：
> C-VM 在代码层面已实现调用/属性/容器/全局等核心子集，并适配了 3.11–3.14
> 的 opcode 漂移。剩余工作是「补齐缺失 opcode + 三向对拍 + 性能 <5×」，
> 属跨 8 解释器 + C 引擎 + 性能调优的大工程，**需在 CI 环境验证**。

## 一、C-VM 现状（已覆盖，代码实证）

实现位置：`rt_vm_exec` 的 `g_vmext_ok` 扩展块（`apelockrt.c` 3070–3289）+ `default` 硬编码分支（3318–3442）+ `g_vm_cls` 分类表（case 1–13）。

| 类别 | 已实现 opcode（C 端） |
|---|---|
| 栈/一元 | POP_TOP, PUSH_NULL, COPY, SWAP, NOP, UNARY_NEGATIVE, UNARY_NOT |
| 局部 | LOAD_FAST, STORE_FAST, DELETE_FAST, LFB/LFB_LFB/SFBSF（局部批量取/存） |
| 全局 | LOAD_GLOBAL（含 `__builtins__` dict/module 双形态解析） |
| 属性 | LOAD_ATTR, LOAD_METHOD |
| 容器构建 | BUILD_LIST, BUILD_TUPLE, BUILD_MAP, BINARY_SUBSCR（下标取值） |
| 调用 | CALL, CALL_KW, KW_NAMES（含 pos/kw 拆分、self_or_null） |
| 运算 | BINARY_OP（全 `_nb_ops` 子码 + INPLACE 族，v1.11.3 修过兼容性缺陷） |
| 比较 | COMPARE_OP（3.11/3.12/3.13+ cmp 位移已适配） |
| 跳转 | POP_JUMP_IF_FALSE/TRUE, JUMP_FORWARD, JUMP_BACKWARD |
| 迭代 | GET_ITER, FOR_ITER, END_FOR（3.12 弹/3.13+ 标记）, POP_ITER, PJ_IF_NONE/NOT_NONE |
| 返回 | RETURN_VALUE, RETURN_CONST, LOAD_CONST |
| 异常 | exc_tab + `vm_c_unwind`（PUSH_EXC_INFO/CATCH/POP_EXCEPT/RAISE_VARARGS） |
| 闭包 | cells（g_vm_cls 5–9：LOAD_DEREF/STORE_DEREF/MAKE_CELL/LOAD_CLOSURE） |
| 其他 | RESUME(151) 空操作；死循环保险（step>10⁷ 报错） |

### 3.11–3.14 opcode 适配（已做）
- **编号漂移**：`ensure_opnums()` 经 `opcode.opmap` 运行期解析一次（apelockrt.c 2731 注释），不硬编码编号。
- **LOAD_ATTR / LOAD_METHOD**：3.12+ `(idx<<1)|flag` 语义（3109–3135）。
- **COMPARE_OP**：3.11 裸 cmp / 3.12 bit4 / 3.13+ bit5（3393–3395）。
- **END_FOR**：3.12 弹迭代器 / 3.13+ 标记（3277–3284）。
- **CALL / CALL_KW**：跨版本统一参数约定。

## 一·补、既存 bug 修复（v1.11.26）

审计发现 `_CVM_SET` 曾声明 4 个 opcode，但 C 端 `rt_vm_exec` 未实现；而运行端
`dynenc.py` 生成的 `_apVmCall` 对 `target=="c"` 只有 `try/finally`、**无 except 回退**。
后果：含这些指令、且其余指令全在白名单的**纯小函数**会被判 `target="c"`，
运行期直接抛 `ApeLock: vm opcode unsupported in C`，函数调用失败。

| opcode | C 端 | 触发场景 |
|---|---|---|
| `IS_OP`（`a is b`） | ❌ 未实现 | 含 `is` 的函数 |
| `CONTAINS_OP`（`a in b`） | ❌ 未实现 | 含 `in` 的函数 |
| `UNARY_INVERT`（`~a`） | ❌ 未实现 | 含 `~` 的函数 |
| `JUMP_BACKWARD_NO_INTERRUPT` | ❌ 未实现 | try/finally、部分循环收尾 |

**本次修复（可本地验证）**：
1. 从 `_CVM_SET` 移出这 4 个 → 含它们的函数退回 Python VM，正常执行（牺牲少量 C 加速，保正确）。
2. 新增静态回归测试 `tests/test_cvm_whitelist_consistency.py`：断言
   `_CVM_SET ⊆ apelockrt.c 实现痕迹`，锁死"白名单声明但 C 未实现"这类不一致。

> 为什么不在本次直接给 C 端补这 4 个分支：当前开发环境**无 C 编译器**
> （gcc/clang/cl/tcc 均无）、无 8 版本 Python、无 Windows 目标，写完无法编译/回归。
> 按「先测试稳定性再重构」，先修白名单保正确；C 端实现随下节 P0 在 CI 补齐，
> 补齐后把 4 个加回 `_CVM_SET`（测试会守住这两步同步）。

## 二、缺口（未实现 → 编译端让含这些 opcode 的函数退回 Python-VM）

> `rt_vm_exec` 遇未实现 opcode 走 `default → vm_fail`（3442，直接报错，**非运行时回退**）；
> 回退在**编译端**（`vmenc.py`）选择哪些函数走 C-VM / Python-VM。

### A. 赋值类（最优先，否则含属性/容器赋值的函数无法进 C-VM）
- `STORE_ATTR` / `DELETE_ATTR`
- `STORE_SUBSCR` / `DELETE_SUBSCR`（容器下标赋值 `a[i]=x`）
- `STORE_GLOBAL` / `DELETE_GLOBAL`
- `STORE_NAME` / `DELETE_NAME` / `LOAD_NAME`（边缘兼容路径）

### B. 推导式 / 集合 / 字典
- `LIST_APPEND`, `LIST_EXTEND`, `SET_ADD`, `MAP_ADD`（列表/集合/字典推导）
- `BUILD_SET`, `BUILD_CONST_KEY_MAP`, `DICT_UPDATE`/`DICT_MERGE`, `SET_UPDATE`

### C. 字符串 / 格式化 / 成员
- `FORMAT_VALUE`, `BUILD_STRING`（f-string）
- `CONTAINS_OP`, `IS_OP`（`in` / `is`）

### D. 解包 / 序列
- `UNPACK_SEQUENCE`, `UNPACK_EX`
- `LIST_TO_TUPLE`（边缘）, `GET_LEN`（`len()`）

### E. 异常细粒度（部分已由 `vm_c_unwind` 覆盖，但缺）
- `CHECK_EXC_MATCH`, `CLEANUP_THROW`, `RERAISE`（3.11+ 异常处理重构）
- `WITH_EXCEPT_START`, `LOAD_ASSERTION_ERROR`

### F. 反射 / 匹配 / 导入（边缘，多数函数不会触发）
- `MATCH_CLASS`, `MATCH_KEYS`（3.10+ 模式匹配）
- `IMPORT_NAME`, `IMPORT_FROM`
- `COPY_FREE_VARS`（闭包边界）

### G. 3.14 新增指令核对
- 对照 CPython 3.14 `opcode` 表补：CALL 变体 / ENTER_EXECUTOR 识别 / 任何新增分支
  （编译端应已剥离 ENTER_EXECUTOR，但 C-VM 要能安全跳过或识别）。

## 三、实现骨架（在 `rt_vm_exec` 的 `g_vmext_ok` 块新增分支）

栈/引用约定（沿用现有）：推栈 `stack[sp_n++] = x; Py_INCREF(x)`；弹栈 `v = stack[--sp_n]`；
接管引用用 `PyTuple_SET_ITEM` / `PyList_SET_ITEM` 模式；失败 `goto vm_op_error`，资源 `goto vm_fail`。
每个新 opcode 还需在 `ensure_opnums()` 注册对应 `OG_*` 常量（参考现有 `OG_LOAD_ATTR` 等）。

```c
/* 在 g_vmext_ok 块的 if (c_op == OG_BSUBSCR) 之后追加 */

if (c_op == OG_STORE_ATTR) {                 /* a.x = v */
    Py_ssize_t idx = (PY_VERSION_HEX >= 0x030C0000) ? (arg >> 1) : arg;
    const char *nm = PyUnicode_AsUTF8(PyTuple_GET_ITEM(names, idx));
    PyObject *val = stack[--sp_n];           /* 值 */
    PyObject *obj = stack[--sp_n];           /* 对象 */
    int rc = nm ? PyObject_SetAttrString(obj, nm, val) : -1;
    Py_DECREF(val); Py_DECREF(obj);
    if (rc < 0) goto vm_op_error;
    continue;
}
if (c_op == OG_STORE_SUBSCR) {               /* a[k] = v */
    PyObject *val = stack[--sp_n];
    PyObject *key = stack[--sp_n];
    PyObject *obj = stack[--sp_n];
    int rc = PyObject_SetItem(obj, key, val);
    Py_DECREF(val); Py_DECREF(key); Py_DECREF(obj);
    if (rc < 0) goto vm_op_error;
    continue;
}
if (c_op == OG_LIST_APPEND) {                /* list.append(TOS1) */
    PyObject *v = stack[--sp_n];
    PyObject *lst = stack[sp_n - 1];         /* 留在栈（推导式语义） */
    int rc = PyList_Append(lst, v);
    Py_DECREF(v);
    if (rc < 0) goto vm_op_error;
    continue;
}
if (c_op == OG_MAP_ADD) {                    /* dict[k]=v（推导式） */
    PyObject *v = stack[--sp_n];
    PyObject *k = stack[--sp_n];
    PyObject *d = stack[sp_n - 1];
    int rc = PyDict_SetItem(d, k, v);
    Py_DECREF(v); Py_DECREF(k);
    if (rc < 0) goto vm_op_error;
    continue;
}
if (c_op == OG_UNPACK_SEQUENCE) {            /* 解包可迭代 */
    PyObject *it = stack[--sp_n];
    PyObject *seq = PySequence_Fast(it, "not iterable");
    Py_DECREF(it);
    if (!seq) goto vm_op_error;
    Py_ssize_t n = PySequence_Fast_GET_SIZE(seq);
    if (n != arg) { Py_DECREF(seq);
        PyErr_SetString(PyExc_ValueError, "ApeLock vm: unpack size");
        goto vm_op_error; }
    for (Py_ssize_t j = arg - 1; j >= 0; j--) {
        PyObject *e = PySequence_Fast_GET_ITEM(seq, j);
        Py_INCREF(e); stack[sp_n++] = e;
    }
    Py_DECREF(seq);
    continue;
}
if (c_op == OG_CONTAINS_OP) {                /* a in b / a not in b */
    PyObject *b = stack[--sp_n];
    PyObject *a = stack[--sp_n];
    int r = PySequence_Contains(b, a);
    Py_DECREF(a); Py_DECREF(b);
    if (r < 0) goto vm_op_error;
    PyObject *res = PyBool_FromLong((r != 0) ^ (arg & 1));
    if (!res) goto vm_fail;
    stack[sp_n++] = res;
    continue;
}
if (c_op == OG_IS_OP) {                      /* a is b / a is not b */
    PyObject *b = stack[--sp_n];
    PyObject *a = stack[--sp_n];
    int r = (a == b) ^ (arg & 1);
    Py_DECREF(a); Py_DECREF(b);
    PyObject *res = PyBool_FromLong(r);
    if (!res) goto vm_fail;
    stack[sp_n++] = res;
    continue;
}
if (c_op == OG_UNARY_INVERT) {               /* ~a（修复 4 缺口之一） */
    PyObject *a2 = stack[--sp_n];
    PyObject *r2 = PyNumber_Invert(a2);
    Py_DECREF(a2);
    if (!r2) goto vm_op_error;
    stack[sp_n++] = r2;
    continue;
}
if (c_op == OG_JB_NO_INTERRUPT) {            /* 修复 4 缺口之一：同 JUMP_BACKWARD */
    pc = arg;                                /* （独立编号，需单独注册 OG_） */
    continue;
}
if (c_op == OG_SET_ADD) {                    /* set.add(TOS1[-arg]) */
    PyObject *v = stack[--sp_n];
    PyObject *st = stack[sp_n - arg];
    int rc = PySet_Add(st, v);
    Py_DECREF(v);
    if (rc < 0) goto vm_op_error;
    continue;
}
if (c_op == OG_BUILD_SET) {                  /* set(...) */
    Py_ssize_t n = arg;
    r = PySet_New(NULL);
    if (!r) goto vm_fail;
    while (n > 0) {
        PyObject *e = stack[--sp_n];
        int rc = PySet_Add(r, e);
        Py_DECREF(e);
        if (rc < 0) { Py_DECREF(r); goto vm_op_error; }
        n--;
    }
    stack[sp_n++] = r;
    continue;
}
if (c_op == OG_GET_LEN) {                    /* len(TOS) */
    PyObject *o = stack[--sp_n];
    Py_ssize_t n = PyObject_Length(o);
    Py_DECREF(o);
    if (n < 0) goto vm_op_error;
    PyObject *res = PyLong_FromSsize_t(n);
    if (!res) goto vm_fail;
    stack[sp_n++] = res;
    continue;
}
/* FORMAT_VALUE / BUILD_STRING 需按 3.11+ fmt spec 字节编码，
   建议先实现 BUILD_STRING（拼接）再处理 FORMAT_VALUE 的 !r/!s/:fmt，
   参考 vmrun.py 的同名分支保持语义一致。 */
```

## 四、验收（路线图硬指标）

1. **三向对拍**：同一函数分别「直接 CPython」「Python-VM (`vmrun.py`)」「C-VM (`rt_vm_exec`)」
   跑，断言返回值与 `pickle` 一致。扩展 `tests/test_vm_fuzz.py`：生成随机小函数 → 三路执行比对。
2. **性能**：C-VM 相对直接执行的减速 **<5×**（当前 50–100×）。优化方向：
   - `LOAD_GLOBAL` 字符串查找缓存（当前每次 `GetItemString`，可建 name→obj 缓存表）；
   - 减少 `PyObject` 临时引用增减；
   - opcode 分派内联 / 热点分支前置。

## 五、CI 回归命令（需 8 解释器 + cargo + Windows）

```bash
# Python 回归（3.8–3.14 全绿，各版本按能力自动 skip）
python -m unittest discover -s tests
# VM 专项
python -m unittest tests.test_vm_fuzz -v
# 跨语言差分 + apebox 自检（Authenticode verify-self 需 Windows）
cd apebox && cargo test --release && python tools/parity_test.py
```

## 六、分阶段收口

| 阶段 | 内容 | 验收 |
|---|---|---|
| P0 | 补 A 赋值类（STORE_ATTR/STORE_SUBSCR/STORE_GLOBAL）+ B 推导式（LIST_APPEND/MAP_ADD/SET_ADD/BUILD_SET） | 覆盖绝大多数业务函数可走 C-VM |
| P1 | 补 C/D（FORMAT_VALUE/BUILD_STRING/UNPACK_*/IS_OP/CONTAINS_OP/GET_LEN） | 含 f-string/解包的函数可走 C-VM |
| P2 | 补 E/F（异常细粒度 + 模式匹配 + 导入）+ G（3.14 新指令核对） | 全 opcode 覆盖 |
| P3 | 性能优化到 <5× + 三向对拍全绿 | 达成路线图验收 |

> 注：本文档为方案与骨架，**未直接改 `apelockrt.c` 引擎**（避免在无 8 版本回归/
> cargo/Windows 的环境产出无法验证的危险代码）。按「先测试稳定性再重构」节奏，
> 在 CI 环境按 P0→P3 推进并跑第五节命令即可收口。
