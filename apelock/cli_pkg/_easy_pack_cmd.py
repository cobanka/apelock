# -*- coding: utf-8 -*-
"""``apelock easy-pack`` —— 零门槛一键打包（M5）。

流程（每步可失败并返回 PACK_* 退出码）：
    依赖扫描 → 参数生成/校验 → [--dry-run 到此为止] → 环境预检 →
    Nuitka 编译（外部缺失时自动用随包内置 4.4.1） → 产物定位 → 启动冒烟 → 汇总报告

退出码（apelock.error_codes.ExitCode）：
    0 成功 / 2 用法错误 / 40 扫描 / 41 规划 / 42 编译 / 43 产物校验
"""

import json
import os
import subprocess
import sys
import time

from apelock.depscan import DependencyScanner
from apelock.error_codes import ExitCode
from apelock.packconfig import load_pack_config
from apelock.packer import VERSION
from apelock.packdiag import (PackDiag, diag_payload, exit_code_for,
                              parse_nuitka_error)
from apelock.packmap import (build_nuitka_args, project_info, sanitize_name,
                             validate_args)

_CODE_EXIT = {
    "NO_ENTRY": ExitCode.PACK_SCAN,
    "SYNTAX_ERROR": ExitCode.PACK_SCAN,
    "MISSING_LIB": ExitCode.PACK_SCAN,
    "PARAM_FORMAT": ExitCode.PACK_PLAN,
    "ICON_NOT_FOUND": ExitCode.PACK_PLAN,
}


def _emit(args, payload, text):
    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        sys.stdout.write(text)
        if not text.endswith("\n"):
            sys.stdout.write("\n")


def _fail(args, code, message, extra=None):
    payload = {"ok": False, "code": int(code), "error": message}
    if extra:
        payload.update(extra)
    _emit(args, payload, "错误: %s（退出码 %d）" % (message, int(code)))
    return int(code)


def _nuitka_available(timeout=120):
    """环境预检：外部 Nuitka 或随包内置 vendor 至少一个可用。

    v1.11.63：先探外部（快），再回退内置 4.4.1，干净构建机无需
    ``pip install nuitka``。二者都缺时仍返回 False，由上层报 PACK_COMPILE。
    """
    try:
        r = subprocess.run([sys.executable, "-m", "nuitka", "--version"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=timeout)
        if r.returncode == 0:
            return True
    except Exception:                       # noqa: BLE001
        pass
    try:
        from apelock import nuitka_tool
        return bool(nuitka_tool.builtin_version())
    except Exception:                       # noqa: BLE001
        return False


def _tail(path, limit=6000):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()[-limit:]
    except OSError:
        return ""


def _locate_artifact(project, onefile):
    outdir = project.get("outdir") or "."
    name = sanitize_name(project.get("name"))
    if onefile:
        return os.path.join(outdir, name + ".exe")
    return os.path.join(outdir, name + ".dist", name + ".exe")


def _write_build_manifest(source, product, command, gate_info):
    """写 ``<product>.apelock-build.json``；失败不拖垮已成功的构建。"""
    try:
        from apelock import nuitka_tool
        manifest = nuitka_tool.build_manifest(
            backend="nuitka-easy-pack",
            version=gate_info.get("version", ""),
            command=command,
            source=source,
            product=product,
            apelock_version=VERSION)
        path = nuitka_tool.manifest_path_for(product)
        return nuitka_tool.write_manifest(path, manifest), ""
    except Exception as e:                  # noqa: BLE001
        return "", str(e)


def cmd_easy_pack(args):
    path = getattr(args, "path", "")
    if not path or not os.path.exists(path):
        return _fail(args, ExitCode.USAGE, "路径不存在: %s" % path)

    base = path if os.path.isdir(path) else os.path.dirname(path)
    cfg = load_pack_config(base)

    def _cfg(key, default=""):
        return cfg.get(key, default)

    entry = getattr(args, "entry", "") or _cfg("entry", "")
    if entry and not os.path.isabs(entry):
        entry = os.path.join(base, entry)

    # 1) 依赖扫描
    scanner = DependencyScanner()
    if os.path.isdir(path):
        scan = scanner.scan_dir(path, entry=entry)
    else:
        scan = scanner.scan_file(path)

    # 2) 项目信息（CLI > apelock.toml [pack] > 默认）
    icon = getattr(args, "icon", "") or _cfg("icon", "")
    if icon and not os.path.isabs(icon):
        icon = os.path.join(base, icon)
    form = getattr(args, "form", None)
    if form == "sa":
        onefile = False
    elif form == "onefile":
        onefile = True
    else:
        onefile = bool(_cfg("onefile", True))
    console = getattr(args, "console", None)
    if console is None:
        console = cfg.get("console")
    outdir = getattr(args, "outdir", "") or _cfg("outdir", "")
    if outdir:
        outdir = os.path.abspath(os.path.join(base, outdir))
    project = project_info(
        scan,
        name=getattr(args, "name", "") or _cfg("name", ""),
        icon=icon,
        onefile=onefile,
        console=console,
        outdir=outdir,
    )

    # 3) 参数 + 校验
    nuitka_args = build_nuitka_args(scan, project)
    diags = validate_args(nuitka_args, project)
    hard = [d for d in diags if d["severity"] in ("FATAL", "ERROR")]
    if hard:
        first = hard[0]
        code = _CODE_EXIT.get(first["code"], ExitCode.PACK_PLAN)
        return _fail(args, code, "%s: %s" % (first["code"], first["msg"]),
                     {"diagnostics": diags, "report": scanner.get_report()})

    # 4) dry-run：只出计划
    if getattr(args, "dry_run", False):
        payload = {
            "ok": True, "dry_run": True,
            "scan": scan,
            "project": {k: project[k] for k in
                        ("entry", "root", "name", "icon", "onefile",
                         "console", "outdir")},
            "args": nuitka_args,
            "diagnostics": diags,
            "report": scanner.get_report(),
        }
        _emit(args, payload, scanner.get_report() + "\n\nNuitka 参数:\n  "
              + "\n  ".join(nuitka_args) + "\n")
        return 0

    # 5) 环境预检 + 版本闸门（v1.11.61）
    if not _nuitka_available():
        p = diag_payload(PackDiag.COMPILE_FAILED)
        return _fail(args, ExitCode.PACK_COMPILE,
                     "Nuitka 不可用（%s）" % p["impact"],
                     {"diag": p, "report": scanner.get_report()})
    try:
        from apelock.native import _gate_with_builtin_fallback
        gate_info = _gate_with_builtin_fallback(
            bool(getattr(args, "allow_untested_nuitka", False)))
    except Exception as e:                  # noqa: BLE001
        p = diag_payload(PackDiag.COMPILE_FAILED)
        return _fail(args, ExitCode.PACK_COMPILE,
                     "Nuitka 版本闸门未通过: %s" % e,
                     {"diag": p, "report": scanner.get_report()})

    # 6) 编译（输出落日志文件）
    outdir = project.get("outdir") or base
    os.makedirs(outdir, exist_ok=True)
    log_path = os.path.join(outdir, "build_%s.log"
                            % time.strftime("%Y%m%d_%H%M%S"))
    # v1.11.63：闸门回退到内置 vendor 时，编译命令必须走同一后端
    # （避免「闸门放行内置、命令仍找外部」的分裂）。
    if gate_info.get("source") == "builtin vendor":
        from apelock._nuitka_builtin import nuitka_prefix
        cmd = nuitka_prefix()
    else:
        cmd = [sys.executable, "-m", "nuitka"]
    cmd += nuitka_args
    t0 = time.time()
    rc = None
    with open(log_path, "w", encoding="utf-8") as logf:
        logf.write("$ %s\n\n" % " ".join(cmd))
        logf.flush()
        try:
            proc = subprocess.run(cmd, stdout=logf,
                                  stderr=subprocess.STDOUT,
                                  timeout=int(getattr(args, "timeout", 3600)),
                                  cwd=base)
            rc = proc.returncode
        except subprocess.TimeoutExpired:
            logf.write("\n[ERROR] 编译超时\n")
    seconds = round(time.time() - t0, 1)

    if rc != 0:
        tail = _tail(log_path)
        diag = parse_nuitka_error(tail) or PackDiag.COMPILE_FAILED
        p = diag_payload(diag)
        return _fail(args, exit_code_for(diag),
                     "编译失败（%s）" % p["impact"],
                     {"diag": p, "log": log_path, "seconds": seconds,
                      "stderr_tail": tail[-2000:],
                      "report": scanner.get_report()})

    # 7) 产物定位 + 冒烟
    exe = _locate_artifact(project, onefile)
    if not os.path.isfile(exe):
        p = diag_payload(PackDiag.COMPILE_FAILED)
        return _fail(args, ExitCode.PACK_VERIFY,
                     "产物未找到: %s" % exe,
                     {"diag": p, "log": log_path, "seconds": seconds})

    smoke_ok, smoke_msg = True, "跳过冒烟"
    if not getattr(args, "no_smoke", False):
        from apelock.smoke import post_build_smoke
        smoke_ok, smoke_msg = post_build_smoke(
            exe, seconds=float(getattr(args, "smoke_seconds", 8.0)))
        if not smoke_ok:
            return _fail(args, ExitCode.PACK_VERIFY,
                         "产物冒烟失败: %s" % smoke_msg,
                         {"log": log_path, "artifact": exe,
                          "seconds": seconds,
                          "report": scanner.get_report()})

    # 8) 构建清单（失败只告警，不影响已成功的产物）
    manifest, manifest_error = _write_build_manifest(
        project.get("entry") or path, exe, cmd, gate_info)

    # 9) 汇总
    payload = {
        "ok": True,
        "artifact": exe,
        "log": log_path,
        "seconds": seconds,
        "smoke": smoke_msg,
        "scan": scan,
        "project": {k: project[k] for k in
                    ("entry", "root", "name", "icon", "onefile",
                     "console", "outdir")},
        "args": nuitka_args,
        "diagnostics": diags,
        "nuitka": gate_info,
        "manifest": manifest,
    }
    if manifest_error:
        payload["manifest_error"] = manifest_error
    manifest_line = ("清单: %s\n" % manifest) if manifest else ""
    text = (scanner.get_report()
            + "\n\n[OK] 打包成功（%.1fs）\n产物: %s\n日志: %s\n冒烟: %s\n%s"
            % (seconds, exe, log_path, smoke_msg, manifest_line))
    if manifest_error:
        text += "警告: 构建清单写入失败: %s\n" % manifest_error
    _emit(args, payload, text)
    return 0

