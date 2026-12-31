# -*- coding: utf-8 -*-
"""硬件密钥根（Hardware Root of Trust）
=====================================
把「许可证/密钥绑定到本机硬件」这件事抽象成可插拔 backend，让离线授权
不再只依赖可复制的软件指纹：

    tpm2      TPM 2.0（tpm2-tools CLI）：EK 公钥哈希做硬件身份，
              敏感数据用 TPM 密封（seal/unseal），离开本机 TPM 解不开
    dpapi     Windows DPAPI（CryptProtectData，机器作用域）：
              密钥由 OS 密钥库托管（有 TPM 时由 TPM 保护主密钥）
    keychain  macOS 登录钥匙串（security CLI）：设备+用户绑定

**诚实边界**（必须明说，否则就是误导客户）：

* 这不是 EAL5+/CC 认证的安全芯片方案。``tpm2`` 的身份是 EK 公钥哈希，
  强度取决于 TPM 本身与固件；``dpapi``/``keychain`` 的密钥由 OS 托管，
  管理员/root 在**本机**仍可解密（我们防的是「拷到别的机器」）。
* v1.11.81 起 ``hwroot_attest.attest/verify_quote`` 提供 TPM quote +
  PCR 策略校验（许可证 features 的 ``pcr`` / ``akhash``），但 seal 对象
  本身仍只绑 TPM 种子；是否要求 quote 由签发策略决定。
* macOS 上**未内置 Secure Enclave**：``keychain`` 只是设备绑定的软件
  密钥库。需要 SE 时通过 ``se_helper`` 协议接入用户自带签名 helper，
  见 docs/SE_HELPER_PROTOCOL.md；未核验 helper 签名，也不声称认证强度。
* 任何 seal 都要求先 ``probe()`` 成功；不可用时**明确报错**，绝不静默
  降级成「文件里的明文密钥」。
"""

import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile

BLOB_FORMAT = "APELOCK-HWROOT1"
PROVIDERS = ("tpm2", "dpapi", "keychain")
_TPM_EK_HANDLE = "0x81010001"


class HwRootError(Exception):
    """硬件密钥根不可用/操作失败（携带可直接展示的中文原因）。"""


# ================================================================ 执行器

def _run(argv, timeout=20):
    """默认执行器：返回 (rc, stdout+stderr)。不经过 shell。"""
    try:
        proc = subprocess.run(
            argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, "%s: %s" % (argv[0], exc)
    return proc.returncode, proc.stdout.decode("utf-8", "replace")


def _runner(runner):
    return runner or _run


# ================================================================ 纯解析

def parse_persistent_handles(text):
    """``tpm2_getcap handles-persistent`` 输出 → ["0x81010001", ...]。"""
    out = []
    for line in (text or "").splitlines():
        line = line.strip().lstrip("-").strip()
        if line.lower().startswith("0x") and len(line) >= 8:
            out.append(line.split()[0].lower())
    return out


def parse_ioreg_uuid(text):
    """``ioreg -rd1 -c IOPlatformExpertDevice`` 输出 → IOPlatformUUID。"""
    for line in (text or "").splitlines():
        if "IOPlatformUUID" in line and "=" in line:
            val = line.split("=", 1)[1].strip().strip('"')
            if val:
                return val
    return ""


def parse_machine_guid(text):
    """注册表导出的 MachineGuid 文本（容忍带/不带引号）。"""
    val = (text or "").strip().strip('"')
    return val if len(val) >= 8 else ""


def parse_tpm2_probe(handles_text, der_bytes):
    """把 tpm2 探测结果归一成 (hwid, handle)；不足则抛错。"""
    handles = parse_persistent_handles(handles_text)
    if not handles:
        raise HwRootError(
            "TPM 无持久化 EK 句柄；先执行 "
            "`tpm2_createek -c 0x81010001 -G rsa`（需 TPM 所有权）")
    handle = _TPM_EK_HANDLE if _TPM_EK_HANDLE in handles else handles[0]
    if not der_bytes:
        raise HwRootError("tpm2_readpublic 未返回 EK 公钥")
    return hashlib.sha256(der_bytes).hexdigest(), handle


# ================================================================ 探测

def _probe_tpm2(runner):
    rc, out = runner(["tpm2_getcap", "handles-persistent"])
    if rc != 0:
        raise HwRootError("tpm2-tools 不可用或 TPM 未就绪：%s"
                          % out.strip()[:160])
    handles = parse_persistent_handles(out)
    if not handles:
        raise HwRootError(
            "TPM 无持久化 EK；先执行 `tpm2_createek -c 0x81010001 -G rsa`")
    handle = _TPM_EK_HANDLE if _TPM_EK_HANDLE in handles else handles[0]
    fd, der = tempfile.mkstemp(suffix=".der")
    os.close(fd)
    try:
        rc, out = runner(["tpm2_readpublic", "-c", handle, "-f", "der",
                          "-o", der])
        if rc != 0:
            raise HwRootError("读取 TPM EK 失败：%s" % out.strip()[:160])
        try:
            with open(der, "rb") as f:
                data = f.read()
        except OSError as exc:
            raise HwRootError("读取 TPM EK 输出失败：%s" % exc)
        hwid, _ = parse_tpm2_probe(handles_text="\n".join(handles),
                                   der_bytes=data)
        return hwid, "TPM 2.0 EK（sha256，硬件不可迁移）", handle
    finally:
        try:
            os.unlink(der)
        except OSError:
            pass


def _probe_dpapi(runner):
    if sys.platform != "win32":
        raise HwRootError("DPAPI 仅在 Windows 可用")
    import winreg
    try:
        with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Cryptography", 0,
                winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            guid, _ = winreg.QueryValueEx(key, "MachineGuid")
    except OSError as exc:
        raise HwRootError("读取 MachineGuid 失败：%s" % exc)
    guid = parse_machine_guid(guid)
    if not guid:
        raise HwRootError("MachineGuid 为空，无法建立 DPAPI 绑定")
    hwid = hashlib.sha256(("dpapi:" + guid).encode()).hexdigest()
    return hwid, "Windows DPAPI（机器作用域，OS 密钥库托管）", guid


def _probe_keychain(runner):
    if sys.platform != "darwin":
        raise HwRootError("Keychain 仅在 macOS 可用")
    rc, out = runner(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"])
    if rc != 0:
        raise HwRootError("ioreg 不可用：%s" % out.strip()[:160])
    uuid = parse_ioreg_uuid(out)
    if not uuid:
        raise HwRootError("取不到 IOPlatformUUID")
    hwid = hashlib.sha256(("keychain:" + uuid).encode()).hexdigest()
    return hwid, "macOS Keychain（设备绑定；非 Secure Enclave）", uuid


_PROBES = {"tpm2": _probe_tpm2, "dpapi": _probe_dpapi,
           "keychain": _probe_keychain}


def _default_provider():
    if sys.platform == "win32":
        return "dpapi"
    if sys.platform == "darwin":
        return "keychain"
    return "tpm2"


def probe(provider="auto", runner=None):
    """探测单个 backend，返回 dict（不可用时 available=False + reason）。"""
    name = _default_provider() if provider in ("", "auto") else provider
    if name not in _PROBES:
        raise HwRootError("未知硬件密钥根 backend：%r（可选 %s）"
                          % (provider, " / ".join(PROVIDERS)))
    try:
        hwid, strength, ref = _PROBES[name](_runner(runner))
        return {"provider": name, "available": True, "hwid": hwid,
                "strength": strength, "ref": ref, "reason": ""}
    except HwRootError as exc:
        return {"provider": name, "available": False, "hwid": "",
                "strength": "", "ref": "", "reason": str(exc)}


def probe_all(runner=None):
    """按平台优先级列出所有 backend（不抛错，供 CLI/诊断使用）。"""
    rows = [probe(name, runner) for name in PROVIDERS]
    rows.sort(key=lambda r: (not r["available"], r["provider"]))
    return rows


def identity(provider="auto", runner=None):
    """取硬件身份（sha256 十六进制）。不可用即抛 HwRootError。"""
    row = probe(provider, runner)
    if not row["available"]:
        raise HwRootError("%s 不可用：%s" % (row["provider"], row["reason"]))
    return row["hwid"]


# ================================================================ 密封

def _seal_tpm2(secret, context, runner):
    fd, src = tempfile.mkstemp(suffix=".bin")
    with os.fdopen(fd, "wb") as f:
        f.write(secret)
    tmp = tempfile.mkdtemp(prefix="apelock-tpm-")
    try:
        primary = os.path.join(tmp, "primary.ctx")
        pub = os.path.join(tmp, "key.pub")
        priv = os.path.join(tmp, "key.priv")
        for argv in (
            ["tpm2_createprimary", "-C", "o", "-c", primary],
            ["tpm2_create", "-C", primary, "-u", pub, "-r", priv,
             "-i", src, "-p", context],
        ):
            rc, out = runner(argv)
            if rc != 0:
                raise HwRootError("TPM 密封失败（%s）：%s"
                                  % (argv[0], out.strip()[:200]))
        try:
            with open(pub, "rb") as f:
                pub_b = f.read()
            with open(priv, "rb") as f:
                priv_b = f.read()
        except OSError as exc:
            raise HwRootError("读取 TPM 密封对象失败：%s" % exc)
        return {"pub": base64.b64encode(pub_b).decode(),
                "priv": base64.b64encode(priv_b).decode()}
    finally:
        try:
            os.unlink(src)
        except OSError:
            pass
        _rmtree(tmp)


def _unseal_tpm2(payload, context, runner):
    tmp = tempfile.mkdtemp(prefix="apelock-tpm-")
    try:
        primary = os.path.join(tmp, "primary.ctx")
        pub = os.path.join(tmp, "key.pub")
        priv = os.path.join(tmp, "key.priv")
        obj = os.path.join(tmp, "key.ctx")
        out_path = os.path.join(tmp, "plain.bin")
        with open(pub, "wb") as f:
            f.write(base64.b64decode(payload["pub"]))
        with open(priv, "wb") as f:
            f.write(base64.b64decode(payload["priv"]))
        for argv in (
            ["tpm2_createprimary", "-C", "o", "-c", primary],
            ["tpm2_load", "-C", primary, "-u", pub, "-r", priv, "-c", obj],
            ["tpm2_unseal", "-c", obj, "-p", context, "-o", out_path],
        ):
            rc, out = runner(argv)
            if rc != 0:
                raise HwRootError("TPM 解封失败（%s）：%s"
                                  % (argv[0], out.strip()[:200]))
        try:
            with open(out_path, "rb") as f:
                return f.read()
        except OSError as exc:
            raise HwRootError("读取 TPM 解封结果失败：%s" % exc)
    finally:
        _rmtree(tmp)


def _dpapi_call(data, decrypt, entropy, machine_scope):
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _blob(raw):
        buf = ctypes.create_string_buffer(raw, len(raw))
        return _Blob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ent, _ent_buf = _blob(entropy) if entropy else (None, None)
    src, _src_buf = _blob(data)
    dst = _Blob()
    flags = 0x1  # CRYPTPROTECT_UI_FORBIDDEN
    if machine_scope:
        flags |= 0x4  # CRYPTPROTECT_LOCAL_MACHINE
    fn = crypt32.CryptUnprotectData if decrypt else crypt32.CryptProtectData
    ok = fn(ctypes.byref(src), None, ctypes.byref(ent) if ent else None,
            None, None, flags, ctypes.byref(dst))
    if not ok:
        raise HwRootError("DPAPI 调用失败（错误码 %d）"
                          % ctypes.get_last_error())
    try:
        return ctypes.string_at(dst.pbData, dst.cbData)
    finally:
        kernel32.LocalFree(dst.pbData)


def _seal_dpapi(secret, context, runner):
    return base64.b64encode(
        _dpapi_call(secret, False, context.encode(), True)).decode()


def _unseal_dpapi(payload, context, runner):
    if not isinstance(payload, str) or not payload:
        raise HwRootError("DPAPI 密封块缺少 payload")
    return _dpapi_call(base64.b64decode(payload), True,
                       context.encode(), True)


def _keychain_service(context):
    return "apelock:%s" % context


def _seal_keychain(secret, context, runner):
    # 边界：security CLI 只能从 argv 收密码，密钥会在极短时间内出现在本进程
    # 命令行里（同用户可读、root 可读）；且 NUL 字节会被截断，二进制密钥
    # 请用 tpm2/dpapi。这里只适合文本型密钥材料。
    rc, out = runner(["security", "add-generic-password", "-U", "-s",
                      _keychain_service(context), "-a", "apelock",
                      "-w", secret.decode("utf-8", "surrogateescape")])
    if rc != 0:
        raise HwRootError("Keychain 写入失败：%s" % out.strip()[:160])
    # 密文本身在钥匙串里，块内不留任何副本
    return ""


def _unseal_keychain(payload, context, runner):
    rc, out = runner(["security", "find-generic-password", "-s",
                      _keychain_service(context), "-a", "apelock", "-w"])
    if rc != 0:
        raise HwRootError("Keychain 读取失败：%s" % out.strip()[:160])
    return out.rstrip("\r\n").encode("utf-8", "surrogateescape")


_SEALERS = {"tpm2": (_seal_tpm2, _unseal_tpm2),
            "dpapi": (_seal_dpapi, _unseal_dpapi),
            "keychain": (_seal_keychain, _unseal_keychain)}


def _rmtree(path):
    for root, dirs, files in os.walk(path, topdown=False):
        for fn in files:
            try:
                os.unlink(os.path.join(root, fn))
            except OSError:
                pass
        for d in dirs:
            try:
                os.rmdir(os.path.join(root, d))
            except OSError:
                pass
    try:
        os.rmdir(path)
    except OSError:
        pass


def seal(secret, context="apelock", provider="auto", runner=None):
    """把 secret 密封到硬件/OS 密钥库，返回可落盘的 JSON 字典。

    ``context`` 同时作为 TPM 对象口令与 Keychain service 后缀：换 context
    即换命名空间，避免不同产品线互相解封。
    """
    if not isinstance(secret, (bytes, bytearray)) or not secret:
        raise HwRootError("待密封数据为空")
    row = probe(provider, runner)
    if not row["available"]:
        raise HwRootError("%s 不可用：%s" % (row["provider"], row["reason"]))
    sealer, _ = _SEALERS[row["provider"]]
    payload = sealer(bytes(secret), context, _runner(runner))
    return {
        "format": BLOB_FORMAT,
        "provider": row["provider"],
        "hwid": row["hwid"],
        "context": context,
        "payload": payload,
    }


def unseal(blob, context="apelock", runner=None):
    """解封 ``seal()`` 的结果；provider/context/硬件身份不符即拒绝。"""
    if not isinstance(blob, dict) or blob.get("format") != BLOB_FORMAT:
        raise HwRootError("不是 %s 密封块" % BLOB_FORMAT)
    provider = blob.get("provider", "")
    if provider not in _SEALERS:
        raise HwRootError("未知 backend：%r" % provider)
    if blob.get("context") != context:
        raise HwRootError("密封上下文不符（期望 %r，实际 %r）"
                          % (context, blob.get("context")))
    row = probe(provider, runner)
    if not row["available"]:
        raise HwRootError("%s 不可用：%s" % (provider, row["reason"]))
    if blob.get("hwid") != row["hwid"]:
        raise HwRootError("硬件身份不符：该密封块不属于本机（%s）" % provider)
    _, unsealer = _SEALERS[provider]
    return unsealer(blob.get("payload"), context, _runner(runner))


def render_probe(rows):
    """CLI 文本输出（不可用项带原因，避免「看起来支持」）。"""
    lines = ["硬件密钥根探测", "=" * 46]
    for r in rows:
        mark = "✅" if r["available"] else "❌"
        lines.append("%s %-9s %s" % (mark, r["provider"],
                                     r["strength"] or r["reason"]))
        if r["available"]:
            lines.append("    hwid: %s" % r["hwid"][:32])
    lines.append("")
    lines.append("边界：非 CC/EAL 认证；root/管理员在本机仍可解密，"
                 "防的是跨机器拷贝。")
    return "\n".join(lines)


def blob_to_json(blob):
    return json.dumps(blob, ensure_ascii=False, sort_keys=True, indent=2)


def blob_from_json(text):
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise HwRootError("密封块不是合法 JSON：%s" % exc)
    if not isinstance(data, dict):
        raise HwRootError("密封块必须是 JSON 对象")
    return data
