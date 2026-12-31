# -*- coding: utf-8 -*-
"""上架后自动装一次验证：扫描本机已安装的 ApeLock 连接器并端到端握手。

背景：连接器市场/Skill 市场上架后，`${PLUGIN_ROOT}` 变量替换是否正确、
`vendor/apelock/` 是否完整、26 个工具能否握手，只有在真机安装后才能确认。
本脚本扫描本机 WorkBuddy 插件目录（含各 marketplace 子树）与用户级
`~/.workbuddy/mcp.json`，找到 ApeLock 连接器配置后按其声明的 cwd/env 做
变量展开，实际启动 `python -m apelock.mcp_server` 完成
initialize → tools/list → service_info 验证，无需手动翻目录。

用法：
    python scripts/verify_workbuddy_install.py [--root DIR] [--timeout 30] [--json]

退出码：0 至少一个连接器验证通过；1 找到但全部验证失败；2 未找到已安装连接器。

只读扫描 + 临时子进程验证，不修改 WorkBuddy 配置与仓库文件。
"""
import argparse
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time

EXPECTED_TOOLS = 26
REQUIRED_TOOLS = ("service_info", "protect_python", "manage_build_node")
SERVER_MARKER = "apelock.mcp_server"


def _candidate_roots(explicit):
    """返回待扫描根目录列表；explicit 优先，否则用默认 WorkBuddy 目录。"""
    roots = []
    if explicit:
        roots.append(os.path.abspath(explicit))
        return roots
    home = os.path.expanduser("~")
    roots.append(os.path.join(home, ".workbuddy", "plugins"))
    # 用户级 mcp.json 兜底配置单独处理（无插件壳）
    roots.append(os.path.join(home, ".workbuddy"))
    return roots


def _is_apelock_server(srv):
    if not isinstance(srv, dict):
        return False
    args = srv.get("args") or []
    return any(SERVER_MARKER in str(a) for a in args) or \
        SERVER_MARKER in str(srv.get("command", ""))


def _scan_mcp_json(path):
    """解析一个 mcp.json，返回 [(server_name, server_cfg)]；仅 ApeLock server。"""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        return None, "解析失败: %s" % exc
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if not isinstance(servers, dict):
        return None, "无 mcpServers 键"
    hits = [(name, cfg) for name, cfg in servers.items()
            if _is_apelock_server(cfg)]
    if not hits:
        return None, None  # 非 ApeLock 的 mcp.json，静默跳过
    return hits, None


def _find_candidates(roots):
    """扫描根目录树，返回候选 [(mcp_json_path, server_name, server_cfg)]。"""
    seen = set()
    out = []
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dp, dns, fns in os.walk(root):
            # 插件缓存/回收类目录不扫，避免误报陈旧配置
            dns[:] = [d for d in dns if d not in (
                "node_modules", "__pycache__", ".git", "trash", "disabled")]
            if "mcp.json" in fns:
                path = os.path.join(dp, "mcp.json")
                hits, err = _scan_mcp_json(path)
                if err:
                    continue
                for name, cfg in hits or []:
                    key = (path, name)
                    if key not in seen:
                        seen.add(key)
                        out.append((path, name, cfg))
    return out


def _expand(value, plugin_root, warnings):
    """展开 ${PLUGIN_ROOT}/${PLUGIN_DATA}/${ENV_VAR}；未配置的环境变量置空并记录警告。

    ${PLUGIN_DATA} 为宿主侧插件数据目录变量，验证模式用一次性临时目录替代，
    避免读取或写入用户真实密钥目录（握手验证不需要持久密钥）。
    """
    if not isinstance(value, str):
        return value
    out = value.replace("${PLUGIN_ROOT}", plugin_root)
    tmp_data = None
    if "${PLUGIN_DATA}" in out:
        tmp_data = tempfile.mkdtemp(prefix="apelock_verify_data_")
        out = out.replace("${PLUGIN_DATA}", tmp_data)
        warnings.append("PLUGIN_DATA 以临时目录替代（验证模式不触碰真实密钥）")
    while "${" in out:
        start = out.index("${")
        end = out.find("}", start)
        if end < 0:
            break
        name = out[start + 2:end]
        val = os.environ.get(name, "")
        if not val:
            warnings.append("env %s 未配置（以空值启动；如为中心代理版请在"
                            "连接器授权表单填写）" % name)
        out = out[:start] + val + out[end + 1:]
    return out


def _pump(stream, q):
    try:
        for line in iter(stream.readline, ""):
            q.put(line.rstrip("\n"))
    finally:
        q.put(None)


def _expect(q, mid, deadline):
    """从行队列中取 id 匹配的 JSON-RPC 响应，超时返回 None。"""
    while True:
        remain = deadline - time.time()
        if remain <= 0:
            return None
        try:
            line = q.get(timeout=remain)
        except queue.Empty:
            return None
        if line is None:
            return None
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(msg, dict) and msg.get("id") == mid:
            return msg


def _verify_candidate(path, name, srv, timeout):
    """按 mcp.json 声明实际启动 server 并握手；返回 (ok, detail)。"""
    plugin_root = os.path.dirname(os.path.abspath(path))
    warnings = []
    detail = {"mcp_json": path, "server": name,
              "cwd_raw": srv.get("cwd", ""), "warnings": warnings}

    command = str(srv.get("command") or "python")
    if shutil.which(command) is None and command in ("python", "python3"):
        command = sys.executable
        warnings.append("PATH 中无 %s，改用当前解释器 %s"
                        % (srv.get("command"), sys.executable))
    args = [str(a) for a in (srv.get("args") or [])]
    cwd = _expand(srv.get("cwd") or "", plugin_root, warnings)
    if cwd and not os.path.isdir(cwd):
        detail["error"] = "cwd 不存在: %s（${PLUGIN_ROOT}=%s）" % (cwd, plugin_root)
        return False, detail
    if not cwd:
        warnings.append("mcp.json 无 cwd（轻壳形态），依赖本机 pip 安装的 apelock")

    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    for k, v in (srv.get("env") or {}).items():
        env[str(k)] = str(_expand(v, plugin_root, warnings))

    detail["cwd"] = cwd or "(none)"
    detail["command"] = command
    try:
        proc = subprocess.Popen(
            [command] + args, cwd=cwd or None, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8",
            errors="replace", bufsize=1)
    except OSError as exc:
        detail["error"] = "启动失败: %s" % exc
        return False, detail

    qo, qe = queue.Queue(), queue.Queue()
    threads = [threading.Thread(target=_pump, args=(proc.stdout, qo), daemon=True),
               threading.Thread(target=_pump, args=(proc.stderr, qe), daemon=True)]
    for t in threads:
        t.start()
    deadline = time.time() + timeout
    ok, err = True, ""

    def _send(msg):
        try:
            proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
            proc.stdin.flush()
            return True
        except OSError:
            return False

    try:
        if not _send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                      "params": {"protocolVersion": "2024-11-05"}}):
            raise RuntimeError("stdin 已关闭（server 启动即退出）")
        init = _expect(qo, 1, deadline)
        if init is None:
            raise RuntimeError("initialize 无响应（%.0fs 超时）" % timeout)
        proto = (init.get("result") or {}).get("protocolVersion")
        detail["protocolVersion"] = proto
        if proto != "2024-11-05":
            ok = False
            err = "protocolVersion=%s" % proto
        _send({"jsonrpc": "2.0", "method": "notifications/initialized"})

        if not _send({"jsonrpc": "2.0", "id": 2, "method": "tools/list",
                      "params": {}}):
            raise RuntimeError("stdin 已关闭")
        tools_resp = _expect(qo, 2, deadline)
        tools = ((tools_resp or {}).get("result") or {}).get("tools") or []
        names = [t.get("name") for t in tools if isinstance(t, dict)]
        detail["tools"] = len(tools)
        detail["missing_tools"] = [t for t in REQUIRED_TOOLS if t not in names]
        if len(tools) != EXPECTED_TOOLS:
            ok = False
            err = err or "工具数 %d != %d" % (len(tools), EXPECTED_TOOLS)
        elif detail["missing_tools"]:
            ok = False
            err = err or "缺关键工具: %s" % ",".join(detail["missing_tools"])

        _send({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
               "params": {"name": "service_info", "arguments": {}}})
        info_resp = _expect(qo, 3, deadline)
        content = (((info_resp or {}).get("result") or {})
                   .get("content") or [{}])[0].get("text", "")
        info = {}
        if content:
            try:
                info = json.loads(content)
            except json.JSONDecodeError:
                info = {}
        detail["service_info"] = {k: info.get(k) for k in
                                  ("service", "version", "center_mode")}
        if info.get("service") != "ApeLock MCP Server":
            ok = False
            err = err or "service_info 返回异常: %s" % (content[:120] or "空")
    except RuntimeError as exc:
        ok, err = False, str(exc)
    finally:
        try:
            proc.stdin.close()
        except OSError:
            pass
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        # 收集 stderr 尾部便于定位启动失败
        tail = []
        while True:
            try:
                line = qe.get_nowait()
            except queue.Empty:
                break
            if line and len(tail) < 5:
                tail.append(line)
        if tail:
            detail["stderr_tail"] = tail[-5:]

    detail["ok"] = ok
    detail["error"] = err
    return ok, detail


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="上架安装后自动验证 ApeLock WorkBuddy 连接器（握手 26 工具）")
    ap.add_argument("--root", help="自定义扫描根目录（默认 ~/.workbuddy/plugins 与 ~/.workbuddy）")
    ap.add_argument("--timeout", type=float, default=30.0,
                    help="单连接器握手总超时秒数（默认 30）")
    ap.add_argument("--json", action="store_true", help="输出 JSON 报告")
    args = ap.parse_args(argv)

    roots = _candidate_roots(args.root)
    candidates = _find_candidates(roots)
    report = {"roots": roots, "candidates_found": len(candidates),
              "results": [], "pass": False}
    if not candidates:
        print("未找到已安装的 ApeLock 连接器（扫描根: %s）" % ", ".join(roots))
        print("请先在 WorkBuddy 连接器市场安装 'ApeLock 代码保护'，或按 SKILL.md §0 步骤 3 兜底配置 ~/.workbuddy/mcp.json，然后重跑本脚本。")
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2

    any_ok = False
    for i, (path, name, srv) in enumerate(candidates, 1):
        ok, detail = _verify_candidate(path, name, srv, args.timeout)
        any_ok = any_ok or ok
        report["results"].append(detail)
        print("[candidate %d] %s (%s)" % (i, path, name))
        print("    cwd=%s  tools=%s  protocolVersion=%s" % (
            detail.get("cwd"), detail.get("tools", "-"),
            detail.get("protocolVersion", "-")))
        for w in detail.get("warnings") or []:
            print("    WARN: %s" % w)
        if detail.get("stderr_tail"):
            print("    stderr: %s" % " | ".join(detail["stderr_tail"]))
        print("    -> %s%s" % ("PASS" if ok else "FAIL: %s" % detail.get("error"),
                               "" if ok else ""))
    report["pass"] = any_ok
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    print("\nRESULT=%s (%d/%d 通过)" % (
        "PASS" if any_ok else "FAIL", sum(1 for r in report["results"] if r["ok"]),
        len(report["results"])))
    return 0 if any_ok else 1


if __name__ == "__main__":
    sys.exit(main())
