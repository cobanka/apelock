# -*- coding: utf-8 -*-
"""ApeLock 猿锁 · 构建钩子/插件（P1）

配置文件 ``apelock.json``（放在项目根或当前目录）：

    {
      "pre_build":  ["python tools/gen_version.py"],
      "post_build": ["python tools/sign_artifacts.py"]
    }

钩子通过 shell 执行，失败即中止构建。它不是 Python 插件 API，但足够
覆盖 CI 中常见的“生成版本号/上传/签名”步骤；复杂扩展请直接调
``apelock.core.obfuscate_source``。

**信任边界**：``apelock.json`` 与钩子命令属于构建侧代码，等同于在构建
机上运行任意命令。只加载自己仓库/可信 CI 检出的配置；不要对不可信
源码执行 ``apelock`` 构建。钩子有超时保护，但不做沙箱隔离。
"""

import json
import os
import subprocess


def find_config(explicit: str = "", start: str = "") -> str:
    if explicit:
        return explicit if os.path.exists(explicit) else ""
    cur = os.path.abspath(start or os.getcwd())
    if os.path.isfile(cur):
        cur = os.path.dirname(cur)
    for _ in range(8):
        cand = os.path.join(cur, "apelock.json")
        if os.path.exists(cand):
            return cand
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return ""


def load_config(path: str = "", start: str = "") -> dict:
    p = find_config(path, start)
    if not p:
        return {}
    with open(p, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("apelock.json 顶层必须是对象")
    return data


def run_hooks(config: dict, event: str, cwd: str = "") -> int:
    commands = config.get(event) or []
    if isinstance(commands, str):
        commands = [commands]
    # N34：hook 必须有超时，否则 apelock.json 里的命令一旦挂起，CLI
    # 构建会永久卡住。默认 10 分钟，可用环境变量覆盖（0/负值 = 不限）。
    try:
        timeout = float(os.environ.get("APELOCK_HOOK_TIMEOUT_SECONDS",
                                       "600"))
    except ValueError:
        timeout = 600.0
    if timeout <= 0:
        timeout = None
    for cmd in commands:
        if not cmd:
            continue
        print("🔧 hook[%s]: %s" % (event, cmd))
        try:
            r = subprocess.run(cmd, shell=True, cwd=cwd or None,
                               universal_newlines=True,
                               encoding="utf-8", errors="replace",
                               timeout=timeout)
        except subprocess.TimeoutExpired:
            raise RuntimeError(
                "hook 超时（%s，>%ss），已终止" % (cmd, timeout))
        if r.returncode != 0:
            raise RuntimeError("hook 失败（%s，退出码 %d）" % (cmd, r.returncode))
    return 0
