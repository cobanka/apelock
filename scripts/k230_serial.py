# -*- coding: utf-8 -*-
"""K230/CanMV 串口文件传输工具（msh 通道，v1.11.17 真机验证用）。

背景：CanMV-K230 串口 A（CH342 COMx）是 RT-Thread msh 控制台（µPy REPL
走 IDE 通道）。msh 无 wget/ymodem，echo 建新文件有缺陷，但
`cp <现有文件> <dst>` + `echo "str" <dst>`（追加、不换行）可用——
用"打底 + 追加 marker + base64"把任意文件送进 /sdcard：

    python scripts/k230_serial.py --port COM35 probe
    python scripts/k230_serial.py --port COM35 push <本地文件> /sdcard/<名>
    python scripts/k230_serial.py --port COM35 exec-main     # reboot 并读结果

设备端 main.py 自举：读自身 → 找 MARK → b64 解码 → exec 真脚本；
真脚本再把数据段写出为普通文件/执行测试。
"""

import argparse
import base64
import os
import re
import sys
import time

import serial


class K230Serial:
    def __init__(self, port, baud=115200):
        self.s = serial.Serial(port, baud, timeout=0.5)

    def close(self):
        self.s.close()

    def cmd(self, c, wait=1.0):
        """发送一条 msh 命令并返回输出。"""
        self.s.reset_input_buffer()
        self.s.write((c + "\r\n").encode())
        time.sleep(wait)
        return self.s.read(65536).decode("utf-8", "replace")

    def wait_prompt(self, timeout=60):
        """等 msh 提示符（reboot 后）。"""
        t0 = time.time()
        buf = ""
        while time.time() - t0 < timeout:
            self.s.write(b"\r\n")
            time.sleep(1.0)
            buf += self.s.read(4096).decode("utf-8", "replace")
            if "msh" in buf[-64:] and ">" in buf[-8:]:
                return True
        return False

    def file_size(self, path):
        out = self.cmd("ls " + os.path.dirname(path) or "/", 1.2)
        want = os.path.basename(path)
        for ln in out.splitlines():
            parts = ln.split()
            if len(parts) >= 2 and parts[0] == want:
                try:
                    return int(parts[1])
                except ValueError:
                    pass
        return None

    BREADCRUMB = (";_R=open('/sdcard/apelock_result.txt','w');"
                  "_R.write('boot=parse-ok\n');_R.close()")

    BREADCRUMB = (";_R=open('/sdcard/apelock_result.txt','w');"
                  "_R.write('boot=parse-ok\\n');_R.close()")

    def push(self, local_path, dst, base_src="/sdcard/.rec_state.txt",
             chunk=24, pace=0.35, gzip_data=True, log=print):
        """传输任意文件：cp 打底 + 追加合法 Python 自举表达式。

        产物文件保持可 parse（µPy auto_load 直接跑 main.py）：
            <打底内容（恰好是合法赋值行）>
            _A=('APELOCKMK|<hexlen>|<gz-b64 隐式拼接>');<面包屑>;exec(解包)

        关键约束（实测）：msh 控制台行缓冲 64B——**每条 echo 命令总长
        ≤60 字符**（参数块 ≤24），逐条慢发（批量发送溢出 UART RX 产生
        NUL 污染）；cp 对已存在文件不截断（先 rm）；载荷 gzip 后传输。
        尾部 exec 语句同样按 ≤24 字符分片（拼在同一行，最终整行合法）。
        """
        with open(local_path, "rb") as f:
            data = f.read()
        if gzip_data:
            import gzip as _gz
            data = _gz.compress(data, 9)
        b64 = base64.b64encode(data).decode("ascii")
        head = "APELOCKMK|" + format(len(b64), "x") + "|"
        if gzip_data:
            tail = (";exec(__import__('uzlib').decompress("
                    "__import__('binascii').a2b_base64("
                    "_A.split('|')[2]), 15))")
        else:
            tail = (";exec(__import__('binascii').a2b_base64("
                    "_A.split('|')[2]))")
        tail_full = self.BREADCRUMB + tail
        self.cmd("rm %s" % dst, 0.5)          # cp 对已存在文件不截断（实测）
        self.cmd("cp %s %s" % (base_src, dst), 0.8)

        def _emit(arg):
            """发送一条 echo 并等待命令完成（回显校验 + 提示符同步）。

            实测：SD 写入可能超过固定间隔——必须等 msh 提示符返回才算
            上一条命令完成，否则并发写文件产生 NUL 污染/丢片。"""
            assert len('echo "' + arg + '" ' + dst) <= 60, arg
            want = 'echo "%s" %s' % (arg, dst)
            for attempt in range(4):
                self.s.reset_input_buffer()
                self.s.write((want + "\r\n").encode())
                buf = ""
                t0 = time.time()
                while time.time() - t0 < 4.0:
                    try:
                        buf += self.s.read(1024).decode("utf-8", "replace")
                    except Exception as e:            # noqa: BLE001
                        # 串口瞬时抢占（IDE 自动连接等）：恢复后重试本条
                        log("    串口异常(%s)，1s 后恢复" % type(e).__name__)
                        time.sleep(1.0)
                        try:
                            self.s.close()
                        except Exception:             # noqa: BLE001
                            pass
                        self.s.port = self.s.port     # 触发重开
                        self.s.open()
                    if "msh" in buf[-12:]:
                        break
                    time.sleep(0.05)
                if want in buf and "\x00" not in buf:
                    return True
                log("    重发(%d): %r" % (attempt + 1, arg[:20]))
            raise RuntimeError("echo 校验失败（4 次重发仍污染）: %r" % arg)

        pieces = [head] + [b64[i:i + chunk]
                           for i in range(0, len(b64), chunk)]
        n_cmd = len(pieces) + 1 + (len(tail_full) + chunk - 1) // chunk
        done = 0
        for i, p in enumerate(pieces):
            if i == 0:
                _emit('_A=(\'')                # 开头：字符串起点
            else:
                _emit('\'%s\'' % p)            # 隐式拼接片段
            done += 1
            if done % 40 == 0:
                log("  %d/%d" % (done, n_cmd))
        # 收尾：闭括号 + 面包屑 + exec（分片追加进同一行）
        for j in range(0, len(tail_full), chunk):
            _emit(tail_full[j:j + chunk])
            done += 1
            if done % 40 == 0:
                log("  %d/%d" % (done, n_cmd))
        base = self.file_size(base_src) or 0
        want = base + 4 + 2 * len(pieces) + len(head) + len(b64) + \
            len(tail_full)
        got = self.file_size(dst)
        log("  %s: 设备 %s B / 期望 %s B" % (dst, got, want))
        return got == want

    def _verify_written(self, dst, expect_text):
        """cat 回读并校验已写文本（剥 NUL 噪声后精确比对追加部分）。"""
        out = self.cmd("cat " + dst, 3.0).replace(chr(0), "")
        i = out.find("seg=1")
        body = out[i:] if i >= 0 else out
        body = body.split("msh />")[0].rstrip("\r\n ").rstrip()
        written = body[43:]          # 打底 .rec_state.txt 43B + 换行口径
        return written == expect_text

    def extract(self, dst):
        """读回设备文件并解出 push 的原始内容（验证通道无污染）。"""
        out = self.cmd("cat " + dst, 4.0).replace(chr(0), "")
        m = re.search(r"APELOCKMK\|([0-9a-f]+)\|", out)
        if not m:
            return None
        b64 = out[m.end():]
        b64 = b64.split("\nmsh")[0].split("\r\nmsh")[0]
        b64 = re.sub(r"[^A-Za-z0-9+/=]", "", b64)
        raw = base64.b64decode(b64[:int(m.group(1), 16)])
        if raw[:2] == b"\x1f\x8b":
            import gzip
            raw = gzip.decompress(raw)
        return raw


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM35")
    sub = ap.add_subparsers(dest="op")
    sub.add_parser("probe")
    p = sub.add_parser("push")
    p.add_argument("local")
    p.add_argument("dst")
    sub.add_parser("exec-main")
    args = ap.parse_args()

    k = K230Serial(args.port)
    try:
        if args.op == "probe":
            print(k.cmd("ls /sdcard"))
        elif args.op == "push":
            ok = k.push(args.local, args.dst)
            sys.exit(0 if ok else 1)
        elif args.op == "exec-main":
            print(k.cmd("rm /sdcard/apelock_result.txt", 0.6))
            print("reboot...")
            k.cmd("reboot", 2.0)
            time.sleep(18)               # 等大核 µPy 起来
            ok = k.wait_prompt()
            print("msh ready:", ok)
            time.sleep(3)                # 再给 µPy auto_load 一点时间
            print(k.cmd("cat /sdcard/apelock_result.txt", 2.0))
    finally:
        k.close()


if __name__ == "__main__":
    main()
