# -*- coding: utf-8 -*-
"""硬件锁（加密狗）抽象层
========================
ApeLock 不自研驱动，而是把「硬件锁」抽象成**可插拔 provider**，让许可证
绑定到一个由硬件承载、难以复制的标识上：

    file:<令牌文件或目录>    U 盘/移动介质上的供应商签名令牌 + 卷序列号
    cmd:<命令模板>           厂商 SDK 命令行桥（Sentinel/Rockey/Virbox/
                             Thales 都自带 CLI），模板用 {action} {nonce}
    pkcs11:<模块>[:<key id>] PKCS#11 令牌/智能卡（经 pkcs11-tool 标准工具）
    hwroot[:<backend>]       本机硬件密钥根（TPM 2.0 EK / DPAPI / Keychain，
                             见 ``apelock/hwroot.py``）

绑定时把 ``dongle=<id>`` 写进许可证 ``features``（格式零变更，见
``license_policy``）；校验时重新探测硬件并比对 ID，不一致即拒绝。

**诚实边界**（必须明说，否则就是误导客户）：

* ``file`` 是「移动介质绑定」，不是安全芯片。令牌文件本身可复制；我们额外
  把**卷序列号**签进许可证（``dvol=``），换一根 U 盘即失效，但同一根 U 盘
  上把文件复制到另一台机器仍可复用。要真正防复制必须用 ``cmd``/``pkcs11``
  接真实加密狗（密钥在狗内，永不出狗）。
* ``cmd``/``pkcs11`` 的安全强度等于所接厂商硬件的强度，ApeLock 只负责
  绑定与校验链路，不提供驱动、不提供狗内固件。
* ``hwroot`` 把许可证绑到**本机** TPM EK / OS 密钥库身份：它防的是「拷到
  另一台机器」，不是「同一台机器上的管理员」。没有 CC/EAL 认证，也
  不做 TPM 远程证明——强度如实写在 ``hwroot.probe()`` 的 strength 里。
"""

import base64
import hashlib
import hmac
import os
import shlex
import subprocess
import sys
import tempfile

TOKEN_NAME = ".apelock-dongle"
TOKEN_MAGIC = "APELOCK-DONGLE1"
TOKEN_HEAD = "# ApeLock Dongle Token v1"
TOKEN_FIELDS = ("format", "serial", "product", "vendor", "model",
                "secret", "issued")

SPEC_KINDS = ("file", "cmd", "pkcs11", "hwroot")


class DongleError(Exception):
    """硬件锁探测/校验失败（携带可直接展示给用户的中文原因）。"""


class DongleInfo(object):
    """一次成功探测的结果。"""

    __slots__ = ("serial", "vendor", "model", "provider", "dongle_id",
                 "volume", "extra")

    def __init__(self, serial, vendor="", model="", provider="",
                 dongle_id="", volume="", extra=None):
        self.serial = serial
        self.vendor = vendor
        self.model = model
        self.provider = provider
        self.dongle_id = dongle_id
        self.volume = volume
        self.extra = extra or {}

    def as_dict(self):
        return {
            "serial": self.serial,
            "vendor": self.vendor,
            "model": self.model,
            "provider": self.provider,
            "dongle_id": self.dongle_id,
            "volume": self.volume,
        }

    def __repr__(self):
        return ("DongleInfo(provider=%r, serial=%r, dongle_id=%r)"
                % (self.provider, self.serial, self.dongle_id))


# ================================================================ 卷序列号

def _windows_volume_id(path):
    """Windows 卷序列号（GetVolumeInformationW，8 位十六进制）。"""
    import ctypes
    from ctypes import wintypes

    drive = os.path.splitdrive(os.path.abspath(path))[0]
    if not drive:
        return ""
    root = drive + "\\"
    serial = wintypes.DWORD(0)
    ok = ctypes.windll.kernel32.GetVolumeInformationW(
        ctypes.c_wchar_p(root), None, 0, ctypes.byref(serial),
        None, None, None, 0)
    if not ok:
        return ""
    return "%08X" % (serial.value & 0xFFFFFFFF)


def _linux_volume_id(path):
    """Linux：挂载点 → 设备 → /dev/disk/by-uuid 反查（无需外部命令）。"""
    target = os.path.realpath(path)
    device = ""
    best = ""
    try:
        with open("/proc/mounts", "r", encoding="utf-8",
                  errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 2:
                    continue
                mount = parts[1].replace("\\040", " ")
                if target == mount or target.startswith(
                        mount.rstrip("/") + "/"):
                    if len(mount) >= len(best):
                        best = mount
                        device = parts[0]
    except OSError:
        return ""
    if device:
        by_uuid = "/dev/disk/by-uuid"
        try:
            real_dev = os.path.realpath(device)
            for name in os.listdir(by_uuid):
                try:
                    if os.path.realpath(os.path.join(by_uuid, name)) == real_dev:
                        return name.replace("-", "").upper()
                except OSError:
                    continue
        except OSError:
            pass
    return ""


def _darwin_volume_id(path):
    """macOS：diskutil 取 Volume UUID（无 diskutil 时返回空）。"""
    try:
        proc = subprocess.run(
            ["diskutil", "info", os.path.abspath(path)],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        if "Volume UUID" in line:
            return line.split(":", 1)[1].strip().replace("-", "").upper()
    return ""


def volume_id(path: str) -> str:
    """挂载卷的硬件序列号；拿不到时回落到 ``st_dev``（明确标注为弱标识）。

    Windows = 卷序列号；Linux = 文件系统 UUID；macOS = Volume UUID。
    三者都能做到「换介质即变」。回落值仅保证「同一台机器同一挂载点稳定」。
    """
    if not path:
        return ""
    path = os.path.abspath(path)
    try:
        if os.name == "nt":
            got = _windows_volume_id(path)
        elif sys.platform == "darwin":
            got = _darwin_volume_id(path)
        else:
            got = _linux_volume_id(path)
    except Exception:        # noqa: BLE001  探测失败一律降级
        got = ""
    if got:
        return got
    try:
        st = os.stat(path)
    except OSError:
        return ""
    return "SDEV%X" % (st.st_dev & 0xFFFFFFFFFFFF)


def dongle_id(serial: str, product: str = "", volume: str = "") -> str:
    """硬件锁稳定标识（32 位十六进制）。

    不含机器指纹——同一根狗插到任何机器都是同一个 ID，这正是「人跟狗走」
    的语义。卷序列号参与时，换介质即换 ID。
    """
    raw = "apelock.dongle|%s|%s|%s" % (serial or "", product or "",
                                       volume or "")
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


# ================================================================ 令牌文件

def _token_canonical(fields: dict) -> bytes:
    out = (TOKEN_MAGIC + "\n").encode("utf-8")
    for key in TOKEN_FIELDS:
        out += ("%s=%s\n" % (key, fields.get(key, ""))).encode("utf-8")
    return out


def _token_path(spec_path: str) -> str:
    """把 file: 规格解析成令牌文件路径（目录则取目录下固定文件名）。"""
    path = os.path.abspath(spec_path)
    if os.path.isdir(path):
        return os.path.join(path, TOKEN_NAME)
    return path


def provision_token(priv_key, dest: str, *, serial: str = "",
                    product: str = "APP", vendor: str = "ApeLock",
                    model: str = "USB-TOKEN", issued: str = "") -> dict:
    """供应商侧：生成签名令牌（写入 U 盘根目录）。

    返回 ``{"path","serial","dongle_id"}``。令牌内含 32 字节挑战应答密钥
    ——它随令牌文件一起可被复制，故 ``file`` provider 必须叠加卷序列号。
    """
    import datetime
    import secrets

    serial = serial or secrets.token_hex(16)
    secret = secrets.token_bytes(32)
    fields = {
        "format": "1",
        "serial": serial,
        "product": product,
        "vendor": vendor,
        "model": model,
        "secret": base64.b64encode(secret).decode("ascii"),
        "issued": issued or datetime.date.today().isoformat(),
    }
    sig = priv_key.sign(_token_canonical(fields))
    lines = [TOKEN_HEAD]
    for key in TOKEN_FIELDS:
        lines.append("%s=%s" % (key, fields[key]))
    lines.append("signature=%s" % base64.b64encode(sig).decode("ascii"))
    text = "\n".join(lines) + "\n"

    path = _token_path(dest)
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)
    return {
        "path": path,
        "serial": serial,
        "dongle_id": dongle_id(serial, product, ""),
    }


def read_token(path: str, pub32: bytes = b"") -> dict:
    """读令牌并（给了公钥时）验签。验签失败抛 DongleError。"""
    target = _token_path(path)
    if not os.path.isfile(target):
        raise DongleError("未找到硬件锁令牌: %s" % target)
    if os.path.getsize(target) > 64 * 1024:
        raise DongleError("硬件锁令牌异常过大: %s" % target)
    fields = {}
    sig = b""
    with open(target, "r", encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            if key == "signature":
                try:
                    sig = base64.b64decode(val.strip())
                except Exception:       # noqa: BLE001
                    raise DongleError("硬件锁令牌签名不是合法 base64")
            elif key in TOKEN_FIELDS:
                fields[key] = val.strip()
    if fields.get("format") != "1":
        raise DongleError("不是 APELOCK-DONGLE1 令牌")
    if not fields.get("serial"):
        raise DongleError("硬件锁令牌缺少 serial")
    if pub32:
        from .license import _ed25519_verify_raw
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import (
                Ed25519PublicKey)
            Ed25519PublicKey.from_public_bytes(pub32).verify(
                sig, _token_canonical(fields))
        except ImportError:
            if not _ed25519_verify_raw(pub32, _token_canonical(fields), sig):
                raise DongleError("硬件锁令牌验签失败")
        except Exception:       # noqa: BLE001
            if not _ed25519_verify_raw(pub32, _token_canonical(fields), sig):
                raise DongleError("硬件锁令牌验签失败")
    return fields


# ================================================================ Provider

class Provider(object):
    """provider 契约：probe 给身份，challenge 给挑战应答。"""

    kind = ""

    def available(self) -> bool:
        raise NotImplementedError

    def probe(self):
        raise NotImplementedError

    def challenge(self, nonce: str) -> str:
        raise NotImplementedError


class FileProvider(Provider):
    """移动介质令牌：签名令牌文件 + 卷序列号。"""

    kind = "file"

    def __init__(self, path: str, pub32: bytes = b"", product: str = ""):
        self.path = _token_path(path)
        self.pub32 = pub32
        self.product = product

    def available(self) -> bool:
        return os.path.isfile(self.path)

    def _fields(self):
        return read_token(self.path, self.pub32)

    def probe(self):
        fields = self._fields()
        product = fields.get("product") or self.product
        volume = volume_id(os.path.dirname(self.path) or ".")
        return DongleInfo(
            serial=fields.get("serial", ""),
            vendor=fields.get("vendor", ""),
            model=fields.get("model", ""),
            provider=self.kind,
            dongle_id=dongle_id(fields.get("serial", ""), product, ""),
            volume=volume,
            extra={"product": product},
        )

    def challenge(self, nonce: str) -> str:
        fields = self._fields()
        try:
            secret = base64.b64decode(fields.get("secret", ""))
        except Exception:       # noqa: BLE001
            raise DongleError("硬件锁令牌缺少挑战应答密钥")
        if not secret:
            raise DongleError("硬件锁令牌缺少挑战应答密钥")
        return hmac.new(secret, nonce.encode("utf-8"),
                        hashlib.sha256).hexdigest()


class CommandProvider(Provider):
    """厂商 SDK 桥：执行命令模板，从 stdout 读 ``key=value``。

    模板必须含 ``{action}``（probe/challenge），可含 ``{nonce}``。
    厂商 CLI 需要输出 ``serial=...``；challenge 需输出 ``response=...``。
    """

    kind = "cmd"

    def __init__(self, template: str, timeout: int = 15,
                 product: str = ""):
        self.template = (template or "").strip()
        self.timeout = timeout
        self.product = product
        if "{action}" not in self.template:
            raise DongleError("cmd 硬件锁模板必须含 {action} 占位符")

    def available(self) -> bool:
        return bool(self.template)

    def _run(self, action: str, nonce: str = "") -> dict:
        cmd = self.template.replace("{action}", action).replace(
            "{nonce}", nonce)
        try:
            argv = shlex.split(cmd, posix=(os.name != "nt"))
        except ValueError as exc:
            raise DongleError("硬件锁命令模板无法解析: %s" % exc)
        if not argv:
            raise DongleError("硬件锁命令模板为空")
        try:
            proc = subprocess.run(
                argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=self.timeout)
        except FileNotFoundError:
            raise DongleError("找不到硬件锁命令: %s" % argv[0])
        except subprocess.TimeoutExpired:
            raise DongleError("硬件锁命令超时（%d 秒）" % self.timeout)
        except OSError as exc:
            raise DongleError("硬件锁命令执行失败: %s" % exc)
        text = proc.stdout.decode("utf-8", "replace")
        out = {}
        for line in text.splitlines():
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                key, _, val = line.partition("=")
                out[key.strip().lower()] = val.strip()
        if proc.returncode != 0 and not out:
            err = proc.stderr.decode("utf-8", "replace").strip()
            raise DongleError("硬件锁命令返回 %d: %s"
                              % (proc.returncode, err[:200] or "无输出"))
        return out

    def probe(self):
        out = self._run("probe")
        serial = out.get("serial") or out.get("id") or ""
        if not serial:
            raise DongleError("硬件锁命令未返回 serial")
        product = out.get("product") or self.product
        return DongleInfo(
            serial=serial,
            vendor=out.get("vendor", ""),
            model=out.get("model", ""),
            provider=self.kind,
            dongle_id=dongle_id(serial, product, ""),
            volume=out.get("volume", ""),
            extra={"product": product},
        )

    def challenge(self, nonce: str) -> str:
        out = self._run("challenge", nonce)
        resp = out.get("response") or out.get("signature") or ""
        if not resp:
            raise DongleError("硬件锁命令未返回 response")
        return resp


class Pkcs11Provider(Provider):
    """PKCS#11 令牌/智能卡：经标准工具 ``pkcs11-tool`` 取序列号与签名。

    ``pkcs11:<模块路径>[:<key id>]``；需要系统已安装 OpenSC（pkcs11-tool）。
    challenge 用 CKM_SHA256_RSA_PKCS 对 nonce 做签名，由调用方用厂商公钥
    验签——密钥始终在令牌内，不出卡。
    """

    kind = "pkcs11"

    def __init__(self, module: str, key_id: str = "", timeout: int = 20):
        self.module = module
        self.key_id = key_id
        self.timeout = timeout

    def available(self) -> bool:
        if not self.module or not os.path.exists(self.module):
            return False
        try:
            proc = subprocess.run(
                ["pkcs11-tool", "--version"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=10)
            return proc.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def probe(self):
        if not self.available():
            raise DongleError(
                "PKCS#11 不可用：模块 %r 不存在或未安装 pkcs11-tool"
                % self.module)
        proc = subprocess.run(
            ["pkcs11-tool", "--module", self.module, "--list-token-slots"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=self.timeout)
        text = proc.stdout.decode("utf-8", "replace")
        serial = ""
        label = ""
        for line in text.splitlines():
            line = line.strip()
            low = line.lower()
            if low.startswith("serial num"):
                serial = line.split(":", 1)[-1].strip()
            elif low.startswith("token label"):
                label = line.split(":", 1)[-1].strip()
        if not serial:
            raise DongleError("PKCS#11 令牌未返回序列号（未插卡？）")
        return DongleInfo(serial=serial, vendor="PKCS#11", model=label,
                          provider=self.kind,
                          dongle_id=dongle_id(serial, "", ""),
                          volume="")

    def challenge(self, nonce: str) -> str:
        if not self.available():
            raise DongleError("PKCS#11 不可用（模块或 pkcs11-tool 缺失）")
        with tempfile.TemporaryDirectory(prefix="apelock_p11_") as td:
            src = os.path.join(td, "nonce.bin")
            dst = os.path.join(td, "sig.bin")
            with open(src, "wb") as f:
                f.write(nonce.encode("utf-8"))
            argv = ["pkcs11-tool", "--module", self.module, "--sign",
                    "--mechanism", "SHA256-RSA-PKCS",
                    "--input-file", src, "--output-file", dst]
            if self.key_id:
                argv += ["--id", self.key_id]
            proc = subprocess.run(argv, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE,
                                  timeout=self.timeout)
            if proc.returncode != 0 or not os.path.isfile(dst):
                err = proc.stderr.decode("utf-8", "replace").strip()
                raise DongleError("PKCS#11 签名失败: %s"
                                  % (err[:200] or "无输出"))
            with open(dst, "rb") as f:
                return f.read().hex()


class HwrootProvider(Provider):
    """本机硬件密钥根：TPM EK / DPAPI / Keychain 的硬件身份。

    ``hwroot`` / ``hwroot:tpm2`` / ``hwroot:dpapi`` / ``hwroot:keychain``。
    与 ``file`` 的区别是**不可迁移**：换机器即换 ID；与 ``cmd``/``pkcs11``
    的区别是**不需要买第三方狗**。挑战应答不由它提供——需要「密钥不出硬件」
    时用 ``license hwroot seal/unseal`` 把密钥密封到 TPM。
    """

    kind = "hwroot"

    def __init__(self, backend: str = "auto", product: str = ""):
        self.backend = (backend or "auto").strip() or "auto"
        self.product = product

    def available(self) -> bool:
        from . import hwroot
        return bool(hwroot.probe(self.backend)["available"])

    def probe(self):
        from . import hwroot
        row = hwroot.probe(self.backend)
        if not row["available"]:
            raise DongleError("硬件密钥根不可用: %s" % row["reason"])
        return DongleInfo(
            serial=row["hwid"][:32],
            vendor="ApeLock",
            model=row["strength"],
            provider=self.kind,
            dongle_id=dongle_id(row["hwid"], self.product, ""),
            volume="",
            extra={"hwid": row["hwid"], "backend": row["provider"]},
        )

    def challenge(self, nonce: str) -> str:
        raise DongleError(
            "硬件密钥根不提供挑战应答；需要密钥不出硬件请用 "
            "`apelock license hwroot seal/unseal`")


# ================================================================ 规格解析

def parse_spec(spec: str):
    """``file:x`` / ``cmd:y`` / ``pkcs11:z`` / ``hwroot[:b]`` → (kind, value)。

    未知前缀（如 ``bogus:x``）直接报错，而不是当成文件路径——否则用户会
    看到「未找到令牌: ./bogus:x」这种毫无信息量的错误。单字母前缀（``E:``）
    视为 Windows 盘符，仍按文件处理。
    """
    text = (spec or "").strip()
    if not text:
        raise DongleError("硬件锁规格为空")
    low = text.lower()
    if low == "hwroot":
        # 允许裸写：--dongle hwroot 等价于 hwroot:auto（选本机默认 backend）
        return "hwroot", "auto"
    for kind in SPEC_KINDS:
        prefix = kind + ":"
        if low.startswith(prefix):
            return kind, text[len(prefix):]
    head, sep, _rest = text.partition(":")
    if sep and len(head) > 1:
        raise DongleError("未知硬件锁类型 %r（支持 %s）"
                          % (head, " / ".join(k + ":" for k in SPEC_KINDS)))
    return "file", text


def resolve(spec: str, pub32: bytes = b"", product: str = "",
            timeout: int = 15) -> Provider:
    """把规格字符串实例化成 provider（fail-closed：不认识就抛）。"""
    kind, value = parse_spec(spec)
    if not value:
        raise DongleError("硬件锁规格缺少参数: %r" % spec)
    if kind == "file":
        return FileProvider(value, pub32, product)
    if kind == "cmd":
        return CommandProvider(value, timeout=timeout, product=product)
    if kind == "pkcs11":
        module, _, key_id = value.partition(":")
        return Pkcs11Provider(module.strip(), key_id.strip(), timeout=timeout)
    if kind == "hwroot":
        return HwrootProvider(value, product=product)
    raise DongleError("未知硬件锁类型: %s" % kind)


def probe(spec: str, pub32: bytes = b"", product: str = "",
          timeout: int = 15):
    """探测一次，返回 DongleInfo；失败抛 DongleError。"""
    return resolve(spec, pub32, product, timeout).probe()


def probe_all(specs, pub32: bytes = b"", product: str = "") -> list:
    """依次探测多个规格，跳过失败项（用于「自动找狗」）。"""
    found = []
    for spec in specs or []:
        try:
            found.append(probe(spec, pub32, product))
        except DongleError:
            continue
    return found


def enforce(fields: dict, spec: str = "", pub32: bytes = b"",
            product: str = "") -> str:
    """许可证 + 硬件锁联合校验。返回错误文本，None = 通过。

    * 许可证未绑定硬件锁 → 直接通过（不是硬件锁许可）；
    * 绑定了但没给 ``spec`` → 拒绝（不能靠「没插狗」蒙混过关）；
    * 探测到的 dongle_id / 卷序列号与许可证不一致 → 拒绝。
    """
    from .license_policy import parse_entitlements

    ent = parse_entitlements((fields or {}).get("features") or "")
    expected = str(ent.get("dongle") or "").strip()
    if not expected:
        return None
    if not spec:
        return ("许可证绑定硬件锁 %s…，但未指定硬件锁（--dongle "
                "file:<路径> / cmd:<命令> / pkcs11:<模块> / hwroot）"
                % expected[:8])
    try:
        info = probe(spec, pub32, product or (fields or {}).get("product", ""))
    except DongleError as exc:
        return "硬件锁不可用: %s" % exc
    if info.dongle_id != expected:
        return ("硬件锁不匹配（许可证要求 %s…，当前 %s…）"
                % (expected[:8], info.dongle_id[:8]))
    want_vol = str(ent.get("dvol") or "").strip()
    if want_vol and info.volume and want_vol != info.volume:
        return ("硬件锁介质不匹配（许可证要求卷 %s，当前 %s）"
                % (want_vol, info.volume))
    return None
