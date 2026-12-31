#!/usr/bin/env python3
"""C-VM opcode 跨版本对拍准备（v1.11.73 P1 / 3.15 正式腿）。

两种检查：

1. **不依赖解释器版本的不变量**：编译端 ``_CVM_SET`` 里每个 opcode 必须
   在当前 ``opcode.opmap`` 中存在且 < 256。v1.11.63 的越界写事故就是
   3.13 引入伪指令（>=256）后没守住这条。
2. **构建端支持时的原生 vs VM 差分**：同一批函数在 CPython 与 Py-VM
   上执行结果必须一致。3.15 尚未进 C-VM 声明层，此时只做第 1 项并
   列出「未识别 opcode」，不假装已对拍。

退出码 0=通过（或按声明跳过差分），1=不变量被破坏。
"""
import json
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from apelock.support_matrix import status_for  # noqa: E402

_CORPUS = (
    ("def f(x):\n    return x * 3 + 1\n", [(2,), (-1,)]),
    ("def f(a, b):\n    return a if a > b else b\n", [(3, 5), (9, 2)]),
    ("def f(xs):\n    t = 0\n    for x in xs:\n        t += x\n    return t\n",
     [((1, 2, 3),)]),
    ("def f(x):\n    try:\n        return 10 // x\n"
     "    except ZeroDivisionError:\n        return -1\n", [(2,), (0,)]),
)


def _invariants():
    import opcode
    from apelock.vmenc import _CVM_SET
    bad = sorted(n for n in _CVM_SET
                 if n not in opcode.opmap or opcode.opmap[n] >= 256)
    return {"checked": len(_CVM_SET), "invalid": bad}


def _differential():
    from apelock.vmenc import compile_to_vm
    from apelock.vmrun import _vm_exec
    fails = []
    for src, cases in _CORPUS:
        ns = {}
        exec(compile(src, "<parity>", "exec"), ns)
        fn = ns["f"]
        vb, meta = compile_to_vm(fn.__code__, random.Random(7))
        if vb is None:
            fails.append({"source": src, "error": "compile_to_vm returned None"})
            continue
        for args in cases:
            try:
                want = fn(*args)
            except Exception as e:                       # noqa: BLE001
                want = "RAISED:" + type(e).__name__
            try:
                got = _vm_exec(vb, meta, tuple(args), {},
                               lambda m: (_ for _ in ()).throw(RuntimeError(m)))
            except Exception as e:                       # noqa: BLE001
                got = "RAISED:" + type(e).__name__
            if repr(want) != repr(got):
                fails.append({"source": src, "args": repr(args),
                              "native": repr(want), "vm": repr(got)})
    return fails


def main():
    ver = sys.version_info[:2]
    rep = {"python": "%d.%d" % ver, "c_vm_status": status_for("c_vm", ver)}
    inv = _invariants()
    rep["invariants"] = inv
    if ver in ((3, 11), (3, 12), (3, 13), (3, 14)):
        rep["differential_failures"] = _differential()
    else:
        rep["differential_failures"] = []
        rep["note"] = ("该解释器未进入 C-VM 声明层，跳过差分；"
                       "仅做 opcode 白名单不变量检查。")
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 1 if inv["invalid"] or rep["differential_failures"] else 0


if __name__ == "__main__":
    sys.exit(main())
