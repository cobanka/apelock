# -*- coding: utf-8 -*-
"""Python 3.6+ 兼容辅助。

ApeLock 原本从 3.8 才支持；现在把“支持范围”和“已测试范围”集中在这里，
方便 CLI、文档、doctor 命令共享同一份版本列表。3.6 起额外需要：
- ``dataclasses`` 模块（3.7 才有）；``dataclasses_compat`` 提供最小实现；
- ``subprocess.run(capture_output=True)``（3.7 才有）；``run_proc()`` 提供
  等价兼容封装。
"""

import os
import signal
import subprocess   # noqa: F401  # for list support
import sys
import threading
import time

try:
    from http.server import ThreadingHTTPServer
except ImportError:  # pragma: no cover - Python 3.6
    from http.server import HTTPServer
    from socketserver import ThreadingMixIn

    class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
        daemon_threads = True

# v1.11.73：版本范围由 support_matrix 单一真源派生；这里保留常量名，
# 兼容既有 import（tests/test_p2.py 等）。四层矩阵见 apelock/support_matrix.py。
from .support_matrix import min_max, status_for as _matrix_status  # noqa: E402

MIN_PYTHON, _MAX_PY, _TESTED_MIN, _TESTED_MAX = min_max()
SUPPORTED_PYTHON = tuple(
    (3, n) for n in range(MIN_PYTHON[1], _MAX_PY[1] + 1))
# 3.6/3.7 仅源码级兼容（Docker 冒烟），不得标成“已测试”。
TESTED_PYTHON = tuple(
    (3, n) for n in range(_TESTED_MIN[1], _TESTED_MAX[1] + 1))


def randbytes(rng, n: int) -> bytes:
    """等价于 3.9+ 的 ``rng.randbytes(n)``；3.8 及以下逐字节生成。"""
    if hasattr(rng, "randbytes"):
        return rng.randbytes(n)
    return bytes(rng.getrandbits(8) for _ in range(n))


def subparsers(parser, **kwargs):
    """``ArgumentParser.add_subparsers()`` 的 3.6 兼容包装。

    ``required`` 关键字 3.7 才加入 ``add_subparsers``；3.6 直接传会在
    **构建 parser 时**抛 ``TypeError``，整个 CLI（含所有子命令）起不来。
    bpo-26510 的官方 workaround 是创建后再设 ``action.required``；3.7+
    两种写法行为一致，3.6 只是错误文案从 “the following arguments are
    required: …” 退回 “too few arguments”，语义相同。
    """
    required = kwargs.pop("required", False)
    action = parser.add_subparsers(**kwargs)
    action.required = required
    return action


def version_tuple(version_info=None):
    """把 ``sys.version_info`` 或 (major, minor[, micro]) 归一成二元组。"""
    v = sys.version_info if version_info is None else version_info
    return (int(v[0]), int(v[1]))


def python_support(version_info=None) -> dict:
    """返回解释器的支持状态，供 doctor / CLI / 测试共用。

    status:
      * ``tested``       在回归测试矩阵（TESTED_PYTHON）内；
      * ``source_only``  在支持范围（SUPPORTED_PYTHON）内但未进测试矩阵
                         （3.6/3.7：仅源码级兼容，本机无对应解释器）；
      * ``unsupported``  低于最低版本；
      * ``untested``     高于支持上限（可能可用，但不承诺）。
    """
    ver = version_tuple(version_info)
    status = _matrix_status("source", ver)
    return {
        "version": "%d.%d" % ver,
        "supported": status != "unsupported",
        "tested": status == "tested",
        "status": status,
        "min": "%d.%d" % MIN_PYTHON,
        "max": "%d.%d" % SUPPORTED_PYTHON[-1],
        "max_tested": "%d.%d" % TESTED_PYTHON[-1],
    }


def supported_versions_text() -> str:
    return ", ".join("%d.%d" % v for v in SUPPORTED_PYTHON)


class ProcTimeout(subprocess.TimeoutExpired):
    """子进程超时：**整棵进程树**已被强制终止，输出已尽量回收。

    为什么不直接用 ``subprocess.run(timeout=)`` 抛的 ``TimeoutExpired``：

    * ``subprocess`` 只 kill **直接子进程**。构建工具（Nuitka / cl.exe /
      link.exe / pip 下载器）会派生孙进程，孙进程仍持有 stdout/stderr
      管道 → 父进程 ``communicate()`` 永远等不到 EOF → **超时机制本身
      也会挂死**。这里先按进程树杀，再带二次超时收尾。
    * ``TimeoutExpired.stdout/stderr`` 在部分路径下是 ``None``；这里保证
      是字符串，失败时能打印尾部日志。

    继承 ``subprocess.TimeoutExpired`` 是为了让既有
    ``except subprocess.TimeoutExpired`` 的调用点继续有效。
    """

    def __init__(self, cmd, timeout, stdout="", stderr=""):
        subprocess.TimeoutExpired.__init__(self, cmd, timeout,
                                           output=stdout, stderr=stderr)
        self.stdout = stdout or ""
        self.stderr = stderr or ""

    def tail(self, limit=3000):
        """最后 ``limit`` 个字符的合并输出（stderr 优先）。"""
        text = (self.stderr or "") + (self.stdout or "")
        return text[-limit:]


class ProcFailFast(RuntimeError):
    """输出里出现致命标记（如 Nuitka 的 ``FATAL:``）→ 提前终止进程树。

    有些工具打印 ``FATAL: ...`` 后**不退出**（实测 Nuitka 找不到 C 编译器
    时如此），干等超时要几十分钟且拿不到诊断。命中标记立即杀掉整棵树，
    把「永久挂起」变成「几秒内失败 + 明确原因」。
    """

    def __init__(self, cmd, marker, line, stdout="", stderr=""):
        self.cmd = cmd
        self.marker = marker
        self.line = line
        self.stdout = stdout or ""
        self.stderr = stderr or ""
        RuntimeError.__init__(
            self, "构建进程输出致命标记 %r，已终止：%s"
            % (marker, (line or "").strip()[:400]))

    def tail(self, limit=3000):
        text = (self.stderr or "") + (self.stdout or "")
        return text[-limit:]


def _cmd_text(cmd, limit=300):
    try:
        if isinstance(cmd, (list, tuple)):
            text = " ".join(str(c) for c in cmd)
        else:
            text = str(cmd)
    except Exception:                                   # noqa: BLE001
        text = "<cmd>"
    return text if len(text) <= limit else text[:limit] + " ..."


def _kill_tree(proc):
    """杀掉 ``proc`` 及其所有后代。失败静默（尽力而为）。"""
    pid = getattr(proc, "pid", None)
    if not pid:
        return
    if os.name == "nt":
        # taskkill /T 递归杀树；Nuitka → cl.exe/link.exe 这类孙进程只有它能清。
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=30)
        except Exception:                               # noqa: BLE001
            pass
    else:
        # run_proc 在 POSIX 上用 start_new_session 建了独立进程组，
        # 杀组即可覆盖所有后代。
        try:
            os.killpg(os.getpgid(pid), signal.SIGKILL)
        except Exception:                               # noqa: BLE001
            pass
    try:
        proc.kill()
    except Exception:                                   # noqa: BLE001
        pass


def _drain(proc, timeout=5.0):
    """杀掉进程树后等待回收（带二次超时，绝不无限等）。

    注意：**不能用** ``proc.communicate()``——run_proc 自己起了读线程，
    ``communicate()`` 会另起一套读线程并关闭流，触发
    ``ValueError: I/O operation on closed file``（实测）。
    """
    try:
        proc.wait(timeout=timeout)
    except Exception:                                   # noqa: BLE001
        try:
            proc.kill()
        except Exception:                               # noqa: BLE001
            pass


def run_proc(cmd, *, cwd=None, timeout=None, env=None, stdin=None,
             fail_fast=None):
    """兼容 3.6/3.7 的 ``subprocess.run`` 封装。

    3.6 没有 ``capture_output=True`` 且 3.6 的 ``text=True`` 是别名，
    这里统一用 ``universal_newlines=True``，避免版本语法差异。
    v1.11.27: errors="replace"——中文 Windows MSVC 输出 GBK，UTF-8
    严格解码会 UnicodeDecodeError（实测）。
    v1.11.70: ``timeout`` 改为**杀整棵进程树 + 保留输出**（见
    ``ProcTimeout``）；新增 ``fail_fast``——命中关键字立即终止并抛
    ``ProcFailFast``，专治「打印 FATAL 后不退出」的工具。

    :param fail_fast: 关键字序列（大小写不敏感，子串匹配）。命中任一即
        杀树并抛 ``ProcFailFast``。仅用于**确定无法继续**的标记，别把
        普通告警放进来。
    """
    kw = dict(cwd=cwd, env=env, stdin=stdin,
              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
              universal_newlines=True, errors="replace")
    if stdin is None:
        kw.pop("stdin")

    if timeout is None and not fail_fast:
        return subprocess.run(cmd, **kw)

    # 需要我们自己管生命周期：POSIX 上建独立进程组，便于整组终止。
    popen_kw = dict(kw)
    if os.name != "nt":
        popen_kw["start_new_session"] = True
    proc = subprocess.Popen(cmd, **popen_kw)

    markers = tuple(m.lower() for m in (fail_fast or ()) if m)
    state = {"hit": None, "line": ""}

    def _reader(stream, sink):
        try:
            for line in iter(stream.readline, ""):
                sink.append(line)
                if markers and not state["hit"]:
                    low = line.lower()
                    for m in markers:
                        if m in low:
                            state["hit"] = m
                            state["line"] = line
                            return
        except Exception:                               # noqa: BLE001
            pass
        finally:
            try:
                stream.close()
            except Exception:                           # noqa: BLE001
                pass

    outs, errs = [], []
    t_out = threading.Thread(target=_reader, args=(proc.stdout, outs))
    t_err = threading.Thread(target=_reader, args=(proc.stderr, errs))
    for t in (t_out, t_err):
        t.daemon = True
        t.start()

    deadline = None if timeout is None else time.time() + timeout
    killed_for = ""
    while True:
        if proc.poll() is not None:
            break
        if state["hit"]:
            killed_for = "fail_fast"
            break
        if deadline is not None and time.time() >= deadline:
            killed_for = "timeout"
            break
        time.sleep(0.05)

    if killed_for:
        _kill_tree(proc)
        _drain(proc)
        t_out.join(5)
        t_err.join(5)
        text_out = "".join(outs)
        text_err = "".join(errs)
        if killed_for == "fail_fast":
            raise ProcFailFast(cmd, state["hit"], state["line"],
                               text_out, text_err)
        raise ProcTimeout(cmd, timeout, text_out, text_err)

    proc.wait()
    t_out.join(5)
    t_err.join(5)
    return subprocess.CompletedProcess(cmd, proc.returncode,
                                       "".join(outs), "".join(errs))


# ================================================================ AST 双代兼容
# （3.6/3.7 源码级支持闭环，2026-10-23）
#
# 3.8 起 ast.parse 产出 ``Constant`` 节点；3.6/3.7 产出旧式节点
# ``Num(n)/Str(s)/Bytes(s)/NameConstant(value)``。此前的变换管线里
# `isinstance(node, ast.Constant)` 在 3.6/3.7 会**静默漏判**（变换失效），
# `ast.Constant(...)` 构造则直接 AttributeError —— 这里统一收口。

_NOT_CONST = object()           # 模块级哨兵：非常量节点


def ast_module(body):
    """构造 Module；3.6/3.7 没有 ``type_ignores`` 字段（3.8 才引入）。"""
    import ast
    module = ast.Module(body=body)
    if "type_ignores" in getattr(ast.Module, "_fields", ()):
        module.type_ignores = []
    return module


def ast_const(value):
    """构造单值常量节点（str/int/bool/None/bytes/float）。

    3.8+ 用 ``ast.Constant``；3.6/3.7 按值类型落到旧式节点。
    """
    import ast
    if sys.version_info >= (3, 8):
        return ast.Constant(value=value)
    if value is None or isinstance(value, bool):
        return ast.NameConstant(value=value)
    if isinstance(value, bytes):
        return ast.Bytes(s=value)
    if isinstance(value, (int, float, complex)):
        return ast.Num(n=value)
    if isinstance(value, str):
        return ast.Str(s=value)
    raise TypeError("unsupported const node value: %r" % (value,))


def ast_const_value(node):
    """读取任意代 AST 常量节点；非常量返回哨兵 `_NOT_CONST`。

    常量在本模块之外直接比较 ``is`` 哨兵即可；str 常量可配合
    ``ast_is_str_const``。

    v1.11.61：3.8+ 只判定 ``ast.Constant``——旧式 ``ast.Str/Bytes/Num/
    NameConstant`` 自 3.12 起弃用、官方计划 3.14 移除，此前对每个非常量
    节点都跑一遍 ``isinstance(node, ast.Str)`` 会持续刷 DeprecationWarning。
    """
    import ast
    if sys.version_info >= (3, 8):
        if isinstance(node, ast.Constant):
            return getattr(node, "value", _NOT_CONST)
        return _NOT_CONST
    # 3.6/3.7 解析器仍产出旧式节点（即使 ast.Constant 类存在）
    for name, attr in (("Num", "n"), ("Str", "s"), ("Bytes", "s"),
                       ("NameConstant", "value")):
        cls = getattr(ast, name, None)
        if cls is not None and isinstance(node, cls):
            return getattr(node, attr, _NOT_CONST)
    return _NOT_CONST


def ast_is_str_const(node) -> bool:
    """节点是否为 str 类型常量（代际无关）。"""
    val = ast_const_value(node)
    return val is not _NOT_CONST and isinstance(val, str)


def strptime_date(value: str):
    """``datetime.date.fromisoformat`` 兼容封装（fromisoformat 是 3.7+）。"""
    import datetime
    try:
        return datetime.date.fromisoformat(value)
    except AttributeError:
        return datetime.datetime.strptime(value, "%Y-%m-%d").date()


def isascii(value: str) -> bool:
    """``str.isascii`` 的 3.6 兼容（3.7+ 才有）。"""
    return all(ord(c) < 128 for c in value)
