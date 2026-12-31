# -*- coding: utf-8 -*-
"""ApeLock 构建流水线函数级仪表（P5，v1.11.81）
================================================
opt-in：``apelock --profile out.json pack …``。只在构建进程内挂
``sys.setprofile``，记录**函数全名、调用次数、累计/最大耗时**；不记录参数、
返回值、文件名或许可证字段，也不上报到任何服务端。

**范围边界（来自 P3 决策门）**：这是 ApeLock **自身**的构建性能视图，
不是被保护代码的函数级 profile。给被保护代码插桩会触发加载器的
``sys.getprofile()`` 反调试检查，属于保护语义退化，明确不做。

* 默认（无 --profile）不安装任何 hook，开销为零；
* 只统计 ``apelock.*`` 模块（可用 prefixes 扩展给测试/基准）；
* 不跨子进程/线程：Nuitka/javac 等外部工具的耗时仍由 apebox `--trace`
  的阶段视图展示，两者在 WebUI 并排呈现。
"""

import datetime
import json
import os
import sys
import time

PROFILE_FORMAT = "apelock-build-functions/1"
DEFAULT_PREFIXES = ("apelock.",)


class ProfileError(Exception):
    """profile 文件不合法或写入失败。"""


def _qualname(frame) -> str:
    code = frame.f_code
    qual = getattr(code, "co_qualname", None) or code.co_name
    return "%s.%s" % (frame.f_globals.get("__name__", "?"), qual)


class FunctionProfiler:
    """上下文管理器：进入时挂 profile hook，退出时写 JSON。"""

    def __init__(self, output: str, prefixes=DEFAULT_PREFIXES):
        if not output:
            raise ProfileError("profile 输出路径不能为空")
        self.output = output
        self.prefixes = tuple(prefixes) or DEFAULT_PREFIXES
        self._stats = {}
        self._stack = {}
        self._previous = None
        self._started = 0
        self._elapsed_ns = 0

    def __enter__(self):
        self._started = time.perf_counter_ns()
        self._previous = sys.getprofile()
        sys.setprofile(self._hook)
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            sys.setprofile(self._previous)
        finally:
            self._elapsed_ns = time.perf_counter_ns() - self._started
            self._write()
        return False

    def _hook(self, frame, event, arg):
        if event == "call":
            name = _qualname(frame)
            if name.startswith(self.prefixes):
                self._stack[frame] = (name, time.perf_counter_ns())
        elif event == "return" and frame in self._stack:
            name, start = self._stack.pop(frame)
            spent = time.perf_counter_ns() - start
            row = self._stats.setdefault(
                name, {"name": name, "calls": 0, "total_ns": 0, "max_ns": 0})
            row["calls"] += 1
            row["total_ns"] += spent
            row["max_ns"] = max(row["max_ns"], spent)
        # c_call/c_return/c_exception 不记录：避免把第三方 C 库噪声算进来。

    def as_dict(self) -> dict:
        rows = []
        for name in sorted(self._stats):
            row = self._stats[name]
            rows.append({
                "name": name,
                "calls": row["calls"],
                "total_ms": round(row["total_ns"] / 1e6, 3),
                "avg_ms": round(row["total_ns"] / row["calls"] / 1e6, 3),
                "max_ms": round(row["max_ns"] / 1e6, 3),
            })
        rows.sort(key=lambda r: (-r["total_ms"], r["name"]))
        return {
            "tool": "apelock",
            "kind": "build-functions",
            "format": PROFILE_FORMAT,
            "at": datetime.datetime.now().isoformat(timespec="seconds"),
            "total_ms": round(self._elapsed_ns / 1e6, 3),
            "functions": rows,
            "boundary": ("仅 ApeLock 构建进程自身的函数计数与耗时；"
                         "不包含被保护代码的函数级 profile，不参与授权判定。"),
        }

    def _write(self) -> None:
        text = json.dumps(self.as_dict(), ensure_ascii=False, indent=2,
                          sort_keys=True)
        directory = os.path.dirname(os.path.abspath(self.output))
        os.makedirs(directory, exist_ok=True)
        tmp = self.output + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, self.output)


def load_profile(path: str, max_bytes: int = 2 * 1024 * 1024) -> dict:
    """WebUI 读取 profile：校验格式与大小，不执行任何内容。"""
    if not os.path.isfile(path):
        raise ProfileError("profile 文件不存在")
    if os.path.getsize(path) > max_bytes:
        raise ProfileError("profile 文件超过 %d 字节" % max_bytes)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (ValueError, UnicodeError) as exc:
        raise ProfileError("profile 不是合法 JSON：%s" % exc)
    if not isinstance(data, dict) or data.get("format") != PROFILE_FORMAT:
        raise ProfileError("不是 %s 文件" % PROFILE_FORMAT)
    if not isinstance(data.get("functions"), list):
        raise ProfileError("profile 缺少 functions 数组")
    return data
