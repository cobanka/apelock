# -*- coding: utf-8 -*-
"""主机侧分发服务：等设备 HELLO(chipid) → 自动构建交付包 → WiFi 下发
→ 接收真机测试结果。

用法: python scripts/k230/host_server.py
（在 run_on_device.py 于 IDE 运行前启动）
"""
import os
import socket
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
OUT = os.environ.get("APELOCK_K230_OUT", os.path.join(HERE, "_out"))


def recvn(c, n):
    b = b""
    while len(b) < n:
        d = c.recv(n - len(b))
        if not d:
            raise OSError("eof")
        b += d
    return b


def build(uid):
    r = subprocess.run([sys.executable,
                        os.path.join(HERE, "build_bundle.py"), uid],
                       capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=ROOT)
    print(r.stdout[-1500:])
    if r.returncode != 0:
        print(r.stderr[-800:])
        raise RuntimeError("build failed")


def main():
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", 8899))
    srv.listen(4)
    print("[server] listening :8899 ...")

    while True:
        try:
            c, addr = srv.accept()
        except Exception as e:
            print("[server] accept error:", e)
            continue
        try:
            _serve_one(c, addr, srv)
        except Exception as e:
            print("[server] connection error:", type(e).__name__, e)
        finally:
            try:
                c.close()
            except Exception:
                pass


def _serve_one(c, addr, srv):
    c.settimeout(240)
    n = int.from_bytes(recvn(c, 4), "big")
    hello = recvn(c, n).decode()
    print("[server] hello from", addr, ":", hello)
    uid = hello.split()[1]
    build(uid)
    with open(os.path.join(OUT, "FILES.txt")) as f:
        files = [x.strip() for x in f if x.strip()]
    for fn in files:
        p = os.path.join(OUT, fn)
        data = open(p, "rb").read()
        fnb = fn.encode()
        c.send(len(fnb).to_bytes(4, "big") + fnb)
        c.send(len(data).to_bytes(4, "big") + data)
        print("[server] sent", fn, len(data))
    c.send(len(b"#DONE").to_bytes(4, "big") + b"#DONE")
    print("[server] files sent; waiting for result...")

    c2, addr2 = srv.accept()
    c2.settimeout(180)
    try:
        n = int.from_bytes(recvn(c2, 4), "big")
        result = recvn(c2, n).decode("utf-8", "replace")
        print("[server] === RESULT from", addr2, "===")
        print(result)
        with open(os.path.join(OUT, "device_result.txt"), "w",
                  encoding="utf-8") as f:
            f.write(result)
        print("[server] result saved to _out/device_result.txt")
    finally:
        c2.close()


if __name__ == "__main__":
    main()
