# -*- coding: utf-8 -*-
"""按插件 mcp.json 的真实配置验证 connector 可被 stdio 加载。

WorkBuddy 的"安装/启用插件"是 UI 操作，本脚本不替代点击；它把配置层面的
不确定性收敛掉：用 mcp.json 里的 command/args/cwd/env 原样拉起 MCP Server，
走 initialize + tools/list，确认 WorkBuddy 加载时的启动条件成立。

用法：
    python scripts/verify_connector_config.py [插件目录 ...]

默认探测本地市场 workbuddy-plugins-local 下所有 apelock-* 插件。
退出码：全部 PASS 为 0，任一 FAIL 为 1。
"""
import json
import os
import subprocess
import sys
import tempfile

_PLUGIN_ROOT = "${PLUGIN_ROOT}"
_PLUGIN_DATA = "${PLUGIN_DATA}"


def _resolve(value, plugin_root, plugin_data):
    if not isinstance(value, str):
        return value
    return (value.replace(_PLUGIN_ROOT, plugin_root)
                 .replace(_PLUGIN_DATA, plugin_data))


def _rpc(proc, msg):
    proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    if not line:
        err = proc.stderr.read()
        raise RuntimeError("MCP Server 无响应: %s" % err.strip()[:300])
    return json.loads(line)


def verify(plugin_dir):
    """返回 (ok, detail_lines)。"""
    name = os.path.basename(os.path.normpath(plugin_dir))
    mj = os.path.join(plugin_dir, "mcp.json")
    if not os.path.isfile(mj):
        return False, ["%s: 缺少 mcp.json" % name]
    with open(mj, encoding="utf-8") as f:
        mcp = json.load(f)
    srv = mcp.get("mcpServers", {}).get("apelock")
    if not srv:
        return False, ["%s: mcp.json 无 apelock server" % name]

    plugin_data = os.path.join(tempfile.gettempdir(), "apelock_plugin_data")
    if not os.path.isdir(plugin_data):
        os.makedirs(plugin_data)
    # cwd 缺省时显式回落到插件目录，避免 Popen 用当前工作目录（跨盘符）
    cwd = _resolve(srv.get("cwd") or _PLUGIN_ROOT, plugin_dir, plugin_data)
    env = os.environ.copy()
    for key, value in srv.get("env", {}).items():
        env[key] = _resolve(value, plugin_dir, plugin_data)
    cmd = [srv["command"]] + list(srv.get("args", []))

    proc = None
    try:
        proc = subprocess.Popen(
            cmd, cwd=cwd, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, universal_newlines=True,
            encoding="utf-8", errors="replace")
        init = _rpc(proc, {
            "jsonrpc": "2.0", "method": "initialize",
            "params": {"protocolVersion": "2024-11-05"}, "id": 1})
        version = init.get("result", {}).get("protocolVersion")
        if not version:
            return False, ["%s: initialize 失败: %s" % (name, init)]
        tools = _rpc(proc, {
            "jsonrpc": "2.0", "method": "tools/list",
            "params": {}, "id": 2})
        count = len(tools.get("result", {}).get("tools", []))
        if count < 26:
            return False, ["%s: tools/list 仅 %d 个工具" % (name, count)]
        try:
            cwd_display = os.path.relpath(cwd, plugin_dir)
        except ValueError:  # Windows 跨盘符
            cwd_display = cwd
        return True, [
            "%s: PASS (version=%s, tools=%d, cwd=%s)"
            % (name, version, count, cwd_display)]
    except Exception as exc:  # noqa: BLE001 - 验证脚本需捕获所有启动失败
        return False, ["%s: FAIL (%s)" % (name, exc)]
    finally:
        if proc is not None:
            try:
                proc.stdin.close()
            except Exception:
                pass
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()


def main(argv):
    if argv:
        targets = argv
    else:
        market = os.path.join(
            os.path.expanduser("~"), ".workbuddy", "plugins",
            "marketplaces", "workbuddy-plugins-local")
        if not os.path.isdir(market):
            print("本地插件市场目录不存在: %s" % market)
            print("提示: 先用 register_plugin.py 注册插件到市场，"
                  "或显式传入插件目录参数（仓库 deploy/workbuddy-connector/ 下）。")
            return 1
        targets = [os.path.join(market, d) for d in sorted(os.listdir(market))
                   if d.startswith("apelock-")
                   and os.path.isfile(os.path.join(market, d, "mcp.json"))]
    if not targets:
        print("未找到可验证的 connector 插件目录")
        return 1

    failed = 0
    for target in targets:
        ok, lines = verify(target)
        for line in lines:
            print(line)
        if not ok:
            failed += 1
    print("RESULT: %s (%d/%d PASS)"
          % ("PASS" if failed == 0 else "FAIL", len(targets) - failed,
             len(targets)))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
