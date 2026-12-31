# -*- coding: utf-8 -*-
"""生成 C-VM fuzz 种子语料（APVM v1 帧，v1.11.25）。

用 apelock.vmenc 对一组小函数生成**真实 VM 帧**，再按
scripts/fuzz/fuzz_vm.c 的格式序列化。libFuzzer/ASAN 驱动从这些
合法帧出发做变异，能更快覆盖解释器的真实路径。

用法:
    python scripts/fuzz/make_vm_seeds.py [输出目录]

注意：C-VM 仅 3.11–3.14 生成；用 3.12/3.13 运行本脚本。
"""
import os
import random
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from apelock.vmenc import compile_to_vm  # noqa: E402

OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "vm_seed_corpus")


def _value(v):
    """value 编码：None / int32 / utf8 / 空元组（其余按 None）。"""
    if v is None:
        return b"\x00"
    if isinstance(v, bool):
        return b"\x01" + struct.pack("<i", int(v))
    if isinstance(v, int) and -0x80000000 <= v <= 0x7FFFFFFF:
        return b"\x01" + struct.pack("<i", v)
    if isinstance(v, str):
        raw = v.encode("utf-8")
        return b"\x02" + struct.pack("<H", len(raw)) + raw
    if isinstance(v, tuple) and not v:
        return b"\x03"
    return b"\x00"


def _value_tuple(items):
    return struct.pack("<H", len(items)) + b"".join(_value(x) for x in items)


def _str_tuple(items):
    out = [struct.pack("<H", len(items))]
    for s in items:
        raw = str(s).encode("utf-8")
        out.append(struct.pack("<H", len(raw)) + raw)
    return b"".join(out)


def _int_tuple(items):
    return struct.pack("<H", len(items)) + b"".join(
        struct.pack("<H", int(x) & 0xFFFF) for x in items)


def encode_frame(vb, meta, args):
    """APVM v1：magic/version/argc + 5 个池 + code + opinv。"""
    argc = int(meta.get("argc", 0))
    body = b"".join([
        b"APVM", b"\x01", bytes([argc & 0xFF]),
        _value_tuple(meta.get("consts") or ()),
        _str_tuple(meta.get("names") or ()),
        _str_tuple(meta.get("vars") or ()),
        _int_tuple(meta.get("aperm") or ()),
        _value_tuple(args),
        struct.pack("<I", len(vb)) + vb,
        bytes(meta.get("op_inv") or ()),
    ])
    return body


def _put(name, data):
    with open(os.path.join(OUT, name), "wb") as f:
        f.write(data)


def f_add(a, b):
    return a + b


def f_cond(a):
    return 1 if a else 2


def f_loop(n):
    s = 0
    for i in range(n):
        s += i
    return s


def f_call(x):
    return len(x)


def f_attr(s):
    return s.upper()


def f_tuple(a, b):
    return (a, b)


def f_map(a, b):
    return {"a": a, "b": b}


def f_subscr(a, b):
    return a[b]


def f_cmp(a, b):
    return a < b


def f_unary(a):
    return -a


def f_const():
    return 42


_FUNCS = [
    ("add", f_add), ("cond", f_cond), ("loop", f_loop),
    ("call", f_call), ("attr", f_attr), ("tuple", f_tuple),
    ("map", f_map), ("subscr", f_subscr), ("cmp", f_cmp),
    ("unary", f_unary), ("const", f_const),
]


def main():
    os.makedirs(OUT, exist_ok=True)
    made = []
    for name, fn in _FUNCS:
        r = compile_to_vm(fn.__code__, random.Random(1))
        if not r:
            print("skip %s: compile_to_vm 不支持当前解释器" % name)
            continue
        vb, meta = r
        if meta.get("target") != "c" or meta.get("gen"):
            print("skip %s: target=%s" % (name, meta.get("target")))
            continue
        argc = int(meta.get("argc", 0))
        args = tuple(3 for _ in range(argc))
        _put(name + ".vm", encode_frame(vb, meta, args))
        made.append(name)
        # 截断变体：header 合法、code 少 2 字节
        if len(vb) >= 6:
            _put(name + "_trunc.vm",
                 encode_frame(vb[:-2], meta, args))
    # raw 兜底种子：identity opinv + 一小段任意字节
    _put("raw.bin", bytes(range(256)) + bytes(range(96)))
    print("vm seeds -> %s (%d frames + raw fallback)" % (OUT, len(made)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
