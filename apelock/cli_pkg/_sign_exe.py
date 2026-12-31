# -*- coding: utf-8 -*-
"""Authenticode 代码签名自动化（CI 友好）。

设计边界（诚实声明）：
- **证书由用户/组织自备**，仓库与 PyPI 包内不包含任何代码签名证书；
- Windows 使用 `signtool`（Windows SDK），其他平台优先 `osslsigncode`；
- 支持从环境变量读取 PFX 路径（`--pfx-env`）或 base64（`--pfx-b64-env`），
  便于 GitHub Actions / GitLab CI 用 secrets 注入；
- 默认加 RFC 3161 时间戳（证书过期后签名仍有效）；
- 签名后用同一工具做一次验证，`--require-verify` 时失败即返回非 0。

用法：
    apelock sign-exe dist/app.exe --pfx cert.pfx
    APEBOX_PFX_B64=... apelock sign-exe dist/*.exe --require-verify
    apelock sign-exe app.exe --pfx cert.pfx --dry-run
"""

import base64
import os
import shutil
import subprocess
import sys
import tempfile

DEFAULT_TIMESTAMP = "http://timestamp.digicert.com"
# N35：签名/验签工具必须有超时，否则 signtool 卡住（等待时间戳服务器、
# 证书对话框等）会让整个签名流程无法退出。
_SIGN_TIMEOUT_SECONDS = 600


def _run_tool(cmd):
    """执行签名工具；超时抛 RuntimeError（由主流程转成返回码）。"""
    try:
        return subprocess.run(cmd, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True,
                              errors="replace", timeout=_SIGN_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            "签名工具超时（>%ss）: %s"
            % (_SIGN_TIMEOUT_SECONDS, cmd[0]))


def find_signtool():
    """返回 signtool 路径；未安装返回 None。"""
    for name in ("signtool", "signtool.exe"):
        p = shutil.which(name)
        if p:
            return p
    return None


def find_osslsigncode():
    return shutil.which("osslsigncode")


def build_signtool_args(files, pfx, password=None, timestamp=None,
                        description=""):
    """构造 signtool 参数（纯函数，便于测试；不含临时路径处理）。"""
    args = ["sign", "/fd", "SHA256", "/f", str(pfx)]
    if password:
        args += ["/p", password]
    if description:
        args += ["/d", description]
    if timestamp:
        args += ["/tr", timestamp, "/td", "SHA256"]
    args += [str(f) for f in files]
    return args


def build_osslsigncode_args(src, pfx, password=None, timestamp=None,
                            description="", out=None):
    """构造单文件 osslsigncode 参数（该工具一次只处理一个 -in/-out）。"""
    args = ["sign", "-pkcs12", str(pfx), "-h", "sha256"]
    if password:
        args += ["-pass", password]
    if description:
        args += ["-n", description]
    if timestamp:
        args += ["-ts", timestamp]
    args += ["-in", str(src), "-out", str(out or src)]
    return args


def _resolve_pfx(args):
    """返回 (路径, 是否临时文件)。优先级与 apebox sign 一致。"""
    if getattr(args, "pfx", ""):
        return args.pfx, False
    env_name = getattr(args, "pfx_env", "")
    if env_name:
        p = os.environ.get(env_name)
        if not p:
            raise ValueError("环境变量 %s 未设置" % env_name)
        return p, False
    b64_env = getattr(args, "pfx_b64_env", "") or (
        "APEBOX_PFX_B64" if os.environ.get("APEBOX_PFX_B64") else "")
    if b64_env:
        raw = os.environ.get(b64_env)
        if not raw:
            raise ValueError("环境变量 %s 未设置" % b64_env)
        try:
            data = base64.b64decode(raw, validate=True)
        except Exception as exc:  # noqa: BLE001
            raise ValueError("PFX base64 解码失败: %s" % exc)
        fd, path = tempfile.mkstemp(prefix="apelock_pfx_", suffix=".pfx")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
        except Exception:
            try:
                os.unlink(path)
            except OSError:
                pass
            raise
        return path, True
    p = os.environ.get("APEBOX_PFX_PATH")
    if p:
        return p, False
    raise ValueError(
        "缺少证书：--pfx CERT.pfx / --pfx-env VAR / --pfx-b64-env VAR"
        "（或设置 APEBOX_PFX_PATH / APEBOX_PFX_B64）；"
        "仓库不包含任何代码签名证书")


def cmd_sign_exe(args) -> int:
    files = [f for f in getattr(args, "files", []) if f]
    if not files:
        print("❌ 缺少待签名文件", file=sys.stderr)
        return 2
    for f in files:
        if not os.path.isfile(f):
            print(f"❌ 文件不存在: {f}", file=sys.stderr)
            return 2

    pwd_env = getattr(args, "pwd_env", "") or "APEBOX_PFX_PWD"
    password = os.environ.get(pwd_env) or None
    if getattr(args, "no_timestamp", False):
        timestamp = None
    else:
        timestamp = getattr(args, "timestamp", "") or DEFAULT_TIMESTAMP
    description = getattr(args, "desc", "") or "ApeLock deliverable"

    temp_pfx = False
    try:
        pfx, temp_pfx = _resolve_pfx(args)
    except ValueError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 2
    if not os.path.isfile(pfx):
        print(f"❌ 证书文件不存在: {pfx}", file=sys.stderr)
        if temp_pfx:
            _safe_unlink(pfx)
        return 2

    tool = getattr(args, "tool", "") or ""
    signtool = tool if tool else find_signtool()
    ossl = None if signtool else find_osslsigncode()

    try:
        if signtool:
            cmd = [signtool] + build_signtool_args(
                files, pfx, password, timestamp, description)
            verify = [signtool, "verify", "/pa", "/all"] + files
            if getattr(args, "dry_run", False):
                print(" ".join(_redact(cmd)))
                return 0
            print("🔏 签名: " + " ".join(_redact(cmd)))
            r = _run_tool(cmd)
            if r.returncode != 0:
                print((r.stdout or "") + (r.stderr or ""), file=sys.stderr)
                print("❌ 签名失败", file=sys.stderr)
                return 1
            r = _run_tool(verify)
            ok = r.returncode == 0
            msg = ((r.stdout or "") + (r.stderr or "")).strip()
        elif ossl:
            if getattr(args, "dry_run", False):
                for f in files:
                    print(" ".join(_redact(build_osslsigncode_args(
                        f, pfx, password, timestamp, description,
                        out=f + ".signed"))))
                return 0
            for f in files:
                out = f + ".signed"
                cmd = [ossl] + build_osslsigncode_args(
                    f, pfx, password, timestamp, description, out=out)
                print("🔏 签名: " + " ".join(_redact(cmd)))
                r = _run_tool(cmd)
                if r.returncode != 0:
                    print((r.stdout or "") + (r.stderr or ""),
                          file=sys.stderr)
                    print("❌ 签名失败: " + f, file=sys.stderr)
                    _safe_unlink(out)
                    return 1
                os.replace(out, f)
            r = _run_tool([ossl, "verify"] + files)
            ok = r.returncode == 0
            msg = ((r.stdout or "") + (r.stderr or "")).strip()
        else:
            print("❌ 未找到 signtool（Windows SDK）或 osslsigncode",
                  file=sys.stderr)
            return 2

        if ok:
            print("✅ 验签通过: " + ", ".join(files))
        else:
            if getattr(args, "require_verify", False):
                print("❌ 签名后验证失败: " + msg, file=sys.stderr)
                return 1
            print("⚠️  签名后验证未通过（自签测试证书可忽略）: " + msg,
                  file=sys.stderr)
        return 0
    except RuntimeError as exc:
        # N35：签名/验签工具超时——打印可读错误并返回非 0，不抛 traceback。
        print(f"❌ {exc}", file=sys.stderr)
        return 1
    finally:
        if temp_pfx:
            _safe_unlink(pfx)


def _redact(cmd):
    out = []
    for i, a in enumerate(cmd):
        if i > 0 and cmd[i - 1] in ("/p", "-pass"):
            out.append("***")
        else:
            out.append(a)
    return out


def _safe_unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass
