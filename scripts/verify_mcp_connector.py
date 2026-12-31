# -*- coding: utf-8 -*-
"""WorkBuddy connector 联调验证：以 stdio 驱动 ApeLock MCP Server 端到端。

模拟 connector 的启动方式（python -m apelock.mcp_server），依次：
1. initialize 握手
2. tools/list 核对 26 工具
3. tools/call service_info
4. tools/call protect_python（S1，临时密钥），产物 base64 解码落盘 + sha256 校验

用法：
    python scripts/verify_mcp_connector.py [输出目录]

退出码：0 全通过，1 失败。不修改仓库任何入库文件（密钥/产物都在临时目录）。
"""
import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _req(mid, method, params=None):
    msg = {"jsonrpc": "2.0", "id": mid, "method": method}
    if params is not None:
        msg["params"] = params
    return msg


def _send_all(p, messages):
    for m in messages:
        p.stdin.write(json.dumps(m, ensure_ascii=False) + "\n")
    p.stdin.close()
    lines = [json.loads(line) for line in p.stdout if line.strip()]
    return {r["id"]: r for r in lines if "id" in r}


def main():
    out_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        tempfile.gettempdir(), "apelock_mcp_verify")
    os.makedirs(out_dir, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="mcp_verify_keys_") as keys:
        # 生成临时密钥对，避免触碰仓库私钥
        from apelock.license import generate_keypair
        generate_keypair(keys)

        env = dict(os.environ)
        env["APELOCK_KEYS_DIR"] = keys
        env["PYTHONIOENCODING"] = "utf-8"

        src = "def hello(name):\n    return 'Hi, ' + name\n"
        messages = [
            _req(1, "initialize", {}),
            _req(2, "tools/list", {}),
            _req(3, "tools/call", {"name": "service_info",
                                    "arguments": {}}),
            _req(4, "tools/call", {"name": "protect_python", "arguments": {
                "source_code": src,
                "entry_name": "main.py",
                "level": "S1",
                "target_platform": "windows",
                "product": "MCPVERIFY",
            }}),
        ]

        p = subprocess.Popen(
            [sys.executable, "-m", "apelock.mcp_server"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=env, text=True,
            encoding="utf-8", errors="replace")
        resp = _send_all(p, messages)
        p.wait(timeout=180)

    ok = True
    r1 = resp.get(1, {})
    ver = r1.get("result", {}).get("protocolVersion")
    print("[1] initialize protocolVersion=%s" % ver)
    ok &= ver == "2024-11-05"

    tools = resp.get(2, {}).get("result", {}).get("tools", [])
    print("[2] tools/list count=%d" % len(tools))
    ok &= len(tools) == 26

    info_text = resp.get(3, {}).get("result", {}).get("content", [{}])[0].get(
        "text", "")
    info = json.loads(info_text) if info_text else {}
    print("[3] service_info=%s mode=%s" % (
        info.get("service"), info.get("center_mode", "")[:12]))
    ok &= info.get("service") == "ApeLock MCP Server"

    r4 = resp.get(4, {})
    content = r4.get("result", {}).get("content", [{}])[0].get("text", "")
    data = json.loads(content) if content else {}
    if r4.get("error") or data.get("isError"):
        print("[4] protect_python FAILED: %s" % (
            r4.get("error") or content[:200]))
        return 1
    arts = data.get("artifacts_base64", {})
    hashes = data.get("artifact_sha256", {})
    print("[4] protect_python level=%s build=%s artifacts=%d" % (
        data.get("level"), data.get("build_id"), len(arts)))
    ok &= bool(arts) and data.get("ok") is True

    for name, b64 in arts.items():
        blob = base64.b64decode(b64)
        dest = os.path.join(out_dir, name.replace("/", os.sep))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(blob)
        digest = hashlib.sha256(blob).hexdigest()
        match = digest == hashes.get(name)
        print("    %-40s %8d B sha256=%s" % (
            name, len(blob), "OK" if match else "MISMATCH"))
        ok &= match

    print("\nRESULT=%s  artifacts_dir=%s" % (
        "PASS" if ok else "FAIL", out_dir))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
