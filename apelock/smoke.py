# -*- coding: utf-8 -*-
"""产物冒烟（v1.11.1，改进项 1）。

交付检查单里的"能跑起来"不能只靠 import（APELOCK_NO_MAIN）；本模块
真正启动产物并给出机器可判定的结论：

    alive  进程在 N 秒后仍存活（GUI/服务型产物）→ 启动成功
    exit   进程在 N 秒内自行退出，且退出码 == 期望值（CLI 型产物）

GUI 产物默认注入 QT_QPA_PLATFORM=offscreen（若调用方未显式设置），
避免在无人值守的机器上弹窗。

注意：alive 判据只能证明"进程活着"，不能证明界面渲染完全正确；
它是"门禁通过 + 载荷启动"的最小可靠门线。
"""
import collections
import os
import re
import subprocess
import sys
import threading
import time


class _BoundedTail:
    """线程安全的字节尾部缓冲：只保留最后 keep 字节（N33）。

    输出量一大时，全量缓冲会让内存线性增长；这里只留尾部窗口，
    append 均摊 O(1)（deque 左端弹出）。
    """

    def __init__(self, keep):
        self.keep = keep
        self._buf = collections.deque()
        self._len = 0
        self.lock = threading.Lock()

    def append(self, data):
        if not data:
            return
        with self.lock:
            self._buf.append(data)
            self._len += len(data)
            while self._len > self.keep and len(self._buf) > 1:
                self._len -= len(self._buf.popleft())

    def value(self):
        with self.lock:
            return b"".join(self._buf)


def _drain_tail(pipe, tail):
    """后台排空管道并写入有界尾部缓冲；不等待 EOF 也不会阻塞主流程。"""
    # read1 在数据一到就返回，避免 read(n) 等到凑满 n 字节才交付
    # （wait_output 依赖逐行/及时可见）。
    read = getattr(pipe, "read1", None) or pipe.read
    try:
        while True:
            chunk = read(8192)
            if not chunk:
                break
            tail.append(chunk)
    except (OSError, ValueError):
        # ValueError：主线程在子进程退出/被杀后关闭管道的竞态。
        pass
    finally:
        try:
            pipe.close()
        except OSError:
            pass


def _kill(proc):
    # N46：run_smoke 命中/超时只 proc.kill() 会留下产物派生的子进程。
    # 先按进程树结束（Windows taskkill /T），再兜底 proc.kill()。
    try:
        _kill_pid(getattr(proc, "pid", 0))
    except Exception:            # noqa: BLE001
        pass
    try:
        proc.kill()
    except Exception:            # noqa: BLE001
        pass
    try:
        proc.wait(timeout=5)
    except Exception:            # noqa: BLE001
        pass


def _kill_pid(pid):
    """按 PID 结束进程（Windows 连子进程树一起结束）。

    N20：旧实现调用不存在的 ``signal.kill``，异常被吞掉，导致
    ``shellec_smoke`` 启动的 EXE 永远不会被回收。Windows 用
    ``taskkill /T`` 结束整棵树；其他平台退回 ``os.kill``。
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if sys.platform == "win32":
        try:
            # N36：taskkill 失败（进程已退出/权限不足）不能当成成功，
            # 否则调用方会以为树已回收；失败时继续走 os.kill 兜底。
            r = subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)],
                               stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=15)
            if r.returncode == 0:
                return True
        except Exception:        # noqa: BLE001
            pass
    try:
        import signal as _s
        os.kill(pid, _s.SIGTERM)
        return True
    except Exception:            # noqa: BLE001
        return False


def _same_name_pids(name):
    """当前同名进程 PID 集合；查询失败返回 None（N21 区分“失败”与“空”）。"""
    try:
        out = subprocess.run(
            ["tasklist", "/FI",
             "IMAGENAME eq " + name.replace('"', ""),
             "/FO", "CSV", "/NH"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
    except Exception:            # noqa: BLE001
        return None
    # N39：tasklist 非 0 退出（拒绝访问/策略拦截）意味着查询失败，必须
    # 返回 None 而不是空集——否则既有同名进程会被当成“新启动”，收尾时
    # 被 taskkill /T 误杀。
    if out.returncode != 0:
        return None
    pids = set()
    # CSV 行： "name","pid","session","#","mem" —— 直接按字节取 PID，
    # 不依赖控制台代码页（中文 Windows 下 tasklist 输出是 GBK）。
    for m in re.finditer(rb'^"[^"]*","(\d+)"', out.stdout or b"", re.M):
        pids.add(int(m.group(1)))
    return pids


def run_smoke(path: str, seconds: float = 5.0, expect: str = "alive",
              exit_code: int = 0, env_extra=None, gui: bool = True,
              cwd: str = "", wait_output: str = "") -> dict:
    """启动产物并判定。返回 {ok, status, rc, seconds, stderr_tail}。

    expect: "alive"（超时仍活）或 "exit"（自行退出，rc==exit_code）。
    wait_output: 正则；stdout 命中即成功（CLI 产物"跑通"的更强判据）。
    """
    env = dict(os.environ)
    if gui and "QT_QPA_PLATFORM" not in env:
        env["QT_QPA_PLATFORM"] = "offscreen"
    for k, v in (env_extra or {}).items():
        env[k] = str(v)

    cmd = [sys.executable, path] if path.lower().endswith(".py") else [path]
    t0 = time.time()
    # N26：正则必须在 Popen 之前编译——非法正则若在启动后抛错，
    # 子进程已运行且无人回收（CLI 只捕获 ValueError，会直接 traceback）。
    pat = None
    if wait_output:
        import re as _re
        try:
            pat = _re.compile(wait_output)
        except _re.error as e:
            raise ValueError("wait_output 正则非法: %s" % e)
    # N33：stdout/stderr 都只保留尾部窗口。stdout 用于 wait_output 匹配，
    # 留 256KB 足以覆盖跨行模式；stderr 留 64KB 供失败诊断。两者都由
    # 后台线程排空，避免管道写满导致子进程阻塞。旧实现把 stdout 全部
    # 行存进 list 并每行 join+正则（内存线性增长、CPU 近似 O(n²)），
    # stderr 落临时文件则可能写满磁盘。
    out_tail = _BoundedTail(256 * 1024) if wait_output else None
    err_tail = _BoundedTail(64 * 1024)
    proc = subprocess.Popen(
        cmd, stdout=(subprocess.PIPE if wait_output
                     else subprocess.DEVNULL),
        stderr=subprocess.PIPE, env=env, cwd=cwd or None, close_fds=True)
    out_th = None
    if out_tail is not None:
        out_th = threading.Thread(target=_drain_tail,
                                  args=(proc.stdout, out_tail),
                                  daemon=True)
        out_th.start()
    err_th = threading.Thread(target=_drain_tail,
                              args=(proc.stderr, err_tail), daemon=True)
    err_th.start()

    def _out_text():
        return out_tail.value().decode("utf-8", "replace")

    status, rc = "", None
    matched = False
    if wait_output:
        deadline = t0 + seconds
        while time.time() < deadline:
            if pat.search(_out_text()):
                matched = True
                break
            if proc.poll() is not None:
                break
            time.sleep(0.05)
        # 进程可能刚写完最后一行就退出：给读线程一个短暂的收尾窗口，
        # 避免“命中行已输出但 matched=False”的竞态。
        if not matched and proc.poll() is not None:
            out_th.join(timeout=0.5)
            if pat.search(_out_text()):
                matched = True
        if matched:
            status = "matched"
            _kill(proc)
        elif proc.poll() is not None:
            rc = proc.returncode
            status = "exit"
        else:
            status = "alive"
            _kill(proc)
    else:
        try:
            rc = proc.wait(timeout=seconds)
            status = "exit"
        except subprocess.TimeoutExpired:
            status = "alive"
            rc = None
            _kill(proc)
    elapsed = time.time() - t0
    err_th.join(timeout=0.5)
    err = err_tail.value()
    try:
        if proc.stdout is not None:
            proc.stdout.close()
    except Exception:            # noqa: BLE001
        pass
    try:
        if proc.stderr is not None:
            proc.stderr.close()
    except Exception:            # noqa: BLE001
        pass
    if isinstance(err, bytes):
        tail = err.decode("utf-8", "replace").strip().splitlines()[-3:]
    else:
        tail = str(err).strip().splitlines()[-3:]

    if wait_output:
        ok = matched
    elif expect == "alive":
        ok = status == "alive"
    elif expect == "exit":
        ok = status == "exit" and rc == exit_code
    else:
        raise ValueError("expect 只能是 alive / exit")
    return {"ok": ok, "status": status, "rc": rc,
            "seconds": round(elapsed, 2), "stderr_tail": tail,
            "matched": matched}


def shellec_smoke(path: str, seconds: float = 10.0) -> dict:
    """双击路径冒烟（os.startfile = ShellExecuteEx）。

    onefile 产物经 ShellExecuteEx（双击）启动时，COM 输入同步状态会沿
    父/子进程传播，Qt 的 OLE 初始化/事件循环内 COM 调用可能失败
    （0x8001010d）→ 程序无声退出（终端启动正常）。此冒烟用与双击完全
    相同的启动路径验证；失败说明应改用 standalone 文件夹交付、做代码
    签名或加杀软白名单。
    """
    import time as _t
    if sys.platform != "win32":
        return {"ok": True, "status": "skip", "rc": None, "seconds": 0,
                "stderr_tail": "非 Windows，跳过"}
    name = os.path.basename(path)
    t0 = _t.time()

    def _pids():
        return _same_name_pids(name)

    # F42-d：启动前先快照同名 PID，只认“新出现”的进程——避免把用户
    # 早已在运行的同类程序误判为存活并在收尾时 SIGTERM 掉。
    # N21：查询失败不能当成“没有同名进程”，否则既有进程会被误认成
    # 新启动（N20 修好后会被误杀）。重试后仍失败则明确返回 error。
    before = None
    for _ in range(3):
        before = _pids()
        if before is not None:
            break
        _t.sleep(0.1)
    if before is None:
        return {"ok": False, "status": "error", "rc": None, "seconds": 0,
                "stderr_tail": "tasklist 不可用，无法建立 PID 基线"
                               "（无法可靠判定，已跳过）"}
    try:
        os.startfile(path)               # ShellExecuteEx —— 与双击同路径
    except Exception as e:               # noqa: BLE001
        return {"ok": False, "status": "error", "rc": None, "seconds": 0,
                "stderr_tail": repr(e)}
    deadline = _t.time() + seconds
    alive = False
    startup_pid = None
    queried = False
    while _t.time() < deadline:
        _t.sleep(0.5)
        now = _pids()
        if now is None:
            continue
        queried = True
        if startup_pid is None:
            new = now - before
            if new:
                startup_pid = min(new)
                alive = True
        elif startup_pid in now:
            alive = True
        else:
            alive = False
            break
    if startup_pid is None and not queried:
        return {"ok": False, "status": "error", "rc": None,
                "seconds": round(_t.time() - t0, 1),
                "stderr_tail": "tasklist 不可用，无法确认进程状态"}
    # 仅杀自己启动且仍存活的进程；已退出则不碰（避免 PID 复用误杀）。
    if startup_pid is not None and alive:
        _kill_pid(startup_pid)
    return {"ok": alive, "status": "alive" if alive else "died",
            "rc": None, "seconds": round(_t.time() - t0, 1),
            "stderr_tail": "" if alive else "进程在双击路径下未存活"}


def post_build_smoke(path: str, seconds: float = 3.0, gui: bool = True):
    """构建后冒烟（--smoke SEC）：存活即通过；自行以 0 退出也算通过。"""
    info = run_smoke(path, seconds=seconds, expect="alive", gui=gui)
    if info["ok"]:
        return True, "存活 %.1fs（载荷进入运行态）" % info["seconds"]
    if info["status"] == "exit" and info["rc"] == 0:
        return True, "运行完成并退出 rc=0"
    # v1.11.51：双击路径冒烟（ShellExecuteEx）—— onefile 产物在
    # ShellExecute 启动链路下可能因 COM 输入同步状态传播而崩溃
    # （0x8001010d，无声退出）。用与双击完全相同的路径再验证一次。
    if sys.platform == "win32" and path.lower().endswith(".exe"):
        se = shellec_smoke(path, seconds=max(10.0, seconds))
        if not se["ok"]:
            return False, ("双击路径启动失败（COM 0x8001010d 类）——"
                           "该环境对 onefile 自解压有限制；建议改用 "
                           "standalone 文件夹交付，或对 exe 做代码签名/"
                           "加杀软白名单。详情: " + se["stderr_tail"])
    if info["status"] == "exit":
        return False, "提前退出 rc=%s（%s）" % (
            info["rc"], " | ".join(info["stderr_tail"]) or "无 stderr")
    return False, "未能在 %.1fs 内启动" % seconds
