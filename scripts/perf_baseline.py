#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""P8（M8）：GA 集成路径轻量性能基线。

覆盖统一 Host 的核心往返（真实 loopback HTTP + SQLite）：
  * Host 启动耗时；
  * `system.health` RPC 平均/P95；
  * `workflow.create`（run=false，含 SQLite 持久化与幂等键）平均/P95；
  * `workflow.list` / `event.list`（游标分页）平均/P95；
  * 桌面桥接 `DesktopBridge.rpc` 往返平均/P95；
  * 可选 `--with-ide`：VS Code 插件 headless harness 一次 tree 场景耗时
    （需要 node；缺失则记 skipped-env）。

用法::

    python scripts/perf_baseline.py --quick --json
    python scripts/perf_baseline.py --with-ide

门限为宽松回归阈值（防数量级退化，不作为硬件跑分）；实测值写入 JSON，
文档快照见 `docs/BENCHMARKS.md`。退出码：0 达标 / 1 超阈值或运行失败。
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# 宽松回归门限（毫秒）：只拦数量级退化与明显死锁；CI 抖动下保留余量。
THRESHOLDS = {
    "host_start_ms": 15000.0,
    "health_avg_ms": 250.0,
    "health_p95_ms": 600.0,
    "workflow_create_avg_ms": 1500.0,
    "workflow_create_p95_ms": 4000.0,
    "workflow_list_avg_ms": 500.0,
    "event_list_avg_ms": 500.0,
    "desktop_bridge_avg_ms": 500.0,
    "ide_tree_ms": 30000.0,
}


def _percentile(values, pct):
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1,
                     int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


def _stats(samples):
    return {
        "count": len(samples),
        "total_ms": round(sum(samples), 3),
        "avg_ms": round(sum(samples) / len(samples), 3) if samples else 0.0,
        "p95_ms": round(_percentile(samples, 95), 3),
        "max_ms": round(max(samples), 3) if samples else 0.0,
    }


def _write(path, text):
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _project(root):
    _write(os.path.join(root, "app.py"), "print('perf-baseline')\n")
    _write(os.path.join(root, "apelock.toml"),
           'config_version = 2\n[project]\nentry = "app.py"\n'
           '[protection]\nlevel = "L1"\n')


def measure(quick=True, with_ide=False):
    from apelock.ide import build
    from apelock.rpc_client import RpcClient
    from apelock.service_host.host import ServiceHost
    from apelock.desktop.bridge import DesktopBridge

    tmp = tempfile.mkdtemp(prefix="apelock_perf_")
    metrics = {}
    skipped = []
    try:
        home = os.path.join(tmp, "host")
        ws = os.path.join(tmp, "ws")
        os.makedirs(home)
        os.makedirs(ws)
        _project(ws)

        t0 = time.perf_counter()
        host = ServiceHost(home=home, workspace=ws, auto_recover=False)
        host.start()
        host_start_ms = (time.perf_counter() - t0) * 1000.0
        metrics["host_start_ms"] = round(host_start_ms, 3)
        try:
            cli = RpcClient(home=home, workspace=ws, role="developer",
                            principal_id="cli:perf", auto_start=False)
            n_health = 60 if quick else 200
            samples = []
            for _ in range(n_health):
                t = time.perf_counter()
                cli.call("system.health")
                samples.append((time.perf_counter() - t) * 1000.0)
            st = _stats(samples)
            metrics["health"] = st
            metrics["health_avg_ms"] = st["avg_ms"]
            metrics["health_p95_ms"] = st["p95_ms"]

            n_wf = 15 if quick else 50
            samples = []
            for i in range(n_wf):
                t = time.perf_counter()
                cli.call("workflow.create",
                         {"project_path": ws, "run": False},
                         meta={"idempotency_key": "perf-%d" % i})
                samples.append((time.perf_counter() - t) * 1000.0)
            st = _stats(samples)
            metrics["workflow_create"] = st
            metrics["workflow_create_avg_ms"] = st["avg_ms"]
            metrics["workflow_create_p95_ms"] = st["p95_ms"]

            n_list = 20 if quick else 60
            samples = []
            for _ in range(n_list):
                t = time.perf_counter()
                cli.call("workflow.list", {"limit": 100})
                samples.append((time.perf_counter() - t) * 1000.0)
            st = _stats(samples)
            metrics["workflow_list"] = st
            metrics["workflow_list_avg_ms"] = st["avg_ms"]

            samples = []
            for i in range(n_list):
                t = time.perf_counter()
                cli.call("event.list", {"after_cursor": i, "limit": 200})
                samples.append((time.perf_counter() - t) * 1000.0)
            st = _stats(samples)
            metrics["event_list"] = st
            metrics["event_list_avg_ms"] = st["avg_ms"]

            bridge = DesktopBridge(home=home, workspace=ws, role="developer",
                                   principal_id="desktop:perf", timeout=15)
            samples = []
            for _ in range(n_list):
                t = time.perf_counter()
                env = bridge.rpc("system.health")
                if not env.get("ok"):
                    raise RuntimeError("桌面桥接调用失败: %r" % env)
                samples.append((time.perf_counter() - t) * 1000.0)
            st = _stats(samples)
            metrics["desktop_bridge"] = st
            metrics["desktop_bridge_avg_ms"] = st["avg_ms"]

            if with_ide:
                node = build.find_node()
                if not node:
                    skipped.append({"component": "ide-tree",
                                    "reason": "缺少 node"})
                else:
                    cmd = [node, os.path.join(
                        ROOT, "ide", "vscode", "test", "harness.js"),
                        "--scenario", "tree", "--home", home,
                        "--workspace", ws]
                    t = time.perf_counter()
                    proc = subprocess.run(cmd, stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE, timeout=120)
                    elapsed = (time.perf_counter() - t) * 1000.0
                    ok = proc.returncode == 0 and b'"ok":true' in proc.stdout
                    metrics["ide_tree_ms"] = round(elapsed, 3)
                    if not ok:
                        raise RuntimeError("IDE harness 失败: %s"
                                           % proc.stderr[-300:])
        finally:
            host.stop()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return metrics, skipped


def check(metrics, skipped):
    failures = []
    for key, limit in THRESHOLDS.items():
        if key not in metrics:
            continue
        val = float(metrics[key])
        if val > limit:
            failures.append("%s=%.1fms > 门限 %.1fms" % (key, val, limit))
    return {"ok": not failures, "failures": failures,
            "thresholds_ms": dict(THRESHOLDS), "skipped": skipped}


def main(argv=None):
    ap = argparse.ArgumentParser(description="GA 集成路径轻量性能基线")
    ap.add_argument("--quick", action="store_true",
                    help="较少采样（默认即轻量采样；保留兼容参数）")
    ap.add_argument("--full", action="store_true",
                    help="更多采样（本地基线记录用）")
    ap.add_argument("--with-ide", action="store_true",
                    help="额外测量 VS Code 插件 headless tree 场景")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    from apelock.packer import VERSION
    try:
        metrics, skipped = measure(quick=not args.full,
                                   with_ide=args.with_ide)
    except Exception as e:                               # noqa: BLE001
        sys.stderr.write("性能基线运行失败: %s\n" % e)
        return 1
    result = check(metrics, skipped)
    result.update({"version": VERSION, "metrics": metrics})
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for key in ("host_start_ms", "health_avg_ms", "health_p95_ms",
                    "workflow_create_avg_ms", "workflow_create_p95_ms",
                    "workflow_list_avg_ms", "event_list_avg_ms",
                    "desktop_bridge_avg_ms"):
            if key in metrics:
                print("%-28s %.2f ms（门限 %.0f）"
                      % (key, metrics[key], THRESHOLDS.get(key, 0)))
        if "ide_tree_ms" in metrics:
            print("%-28s %.2f ms" % ("ide_tree_ms", metrics["ide_tree_ms"]))
        for item in result["skipped"]:
            print("skipped-env %s: %s"
                  % (item["component"], item["reason"]))
        print("结果: %s" % ("达标" if result["ok"] else
                            "超阈值: " + "; ".join(result["failures"])))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
