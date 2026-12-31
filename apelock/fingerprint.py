# -*- coding: utf-8 -*-
"""ApeLock 猿锁 · 机器指纹（可组合绑定项）

v0.6.0 起支持在基础指纹之外叠加磁盘、IP、域名，解决“只绑一台机器”
在虚拟桌面 / 容器 / 多网卡环境下过于脆弱的问题。

组件：
    base    系统 / 主机名 / 架构 / 稳定 MAC（与 v0.5.1 完全一致）
    disk    系统卷序号（Windows）或根文件系统设备号（POSIX）
    ip      本机出口网卡 IP（UDP connect 探测，不实际发包）
    domain  FQDN / Windows 域 / 主机名

默认只用 base，保证既有 --bind 指纹不变。
"""

import hashlib
import os
import platform
import socket
import uuid

COMPONENTS = ("base", "disk", "ip", "domain", "guid")


def parse_components(value="base"):
    """把 "base,disk,ip" / ("base", "ip") 规范成去重元组。"""
    if value is None:
        value = "base"
    if isinstance(value, str):
        raw = [x.strip().lower() for x in value.split(",") if x.strip()]
    else:
        raw = [str(x).strip().lower() for x in value if str(x).strip()]
    if not raw:
        raw = ["base"]
    out = []
    for item in raw:
        if item not in COMPONENTS:
            raise ValueError(
                "未知指纹组件: %s（可选: %s）" % (item, ", ".join(COMPONENTS)))
        if item not in out:
            out.append(item)
    return tuple(out)


def _mac_address():
    """取稳定 MAC；uuid.getnode() 随机回退时返回 None。"""
    node = uuid.getnode()
    if node >> 40 & 0x01:          # 多播位=1 → 是随机数，不是真 MAC
        return None
    return "{:012x}".format(node)


def _disk_serial():
    """系统卷 / 根文件系统的稳定标识。失败返回空串（不阻断构建）。"""
    try:
        if os.name == "nt":
            import ctypes
            vol = ctypes.c_uint(0)
            name = ctypes.create_unicode_buffer(261)
            fs = ctypes.create_unicode_buffer(261)
            root = (os.environ.get("SystemDrive") or "C:") + "\\"
            ok = ctypes.windll.kernel32.GetVolumeInformationW(
                ctypes.c_wchar_p(root), name, 261, ctypes.byref(vol),
                None, None, fs, 261)
            if ok:
                return "{:08x}".format(vol.value)
            return ""
        return format(os.stat("/").st_dev, "x")
    except Exception:               # noqa: BLE001
        return ""


def _local_ip():
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            # 不会真的发包：只是让内核选出口网卡。
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
        finally:
            sock.close()
    except Exception:               # noqa: BLE001
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:           # noqa: BLE001
            return ""


def _domain():
    try:
        name = socket.getfqdn()
    except Exception:               # noqa: BLE001
        name = ""
    if not name:
        name = (os.environ.get("USERDNSDOMAIN")
                or os.environ.get("USERDOMAIN") or "")
    return name


def _machine_guid():
    """Windows MachineGuid（装机即固定，换网卡 / 改 MAC / 重装软件均不变）。

    这是比 MAC 更稳的机器锚点：uuid.getnode() 在多网卡 Windows 下跨进程
    非确定（适配器序不稳定 + 多播位被置位时静默回退随机数），不适合做
    一机一码主锚点。其它平台（非 Windows）返回空串，不阻断构建。
    """
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\Microsoft\Cryptography") as k:
            return winreg.QueryValueEx(k, "MachineGuid")[0].strip()
    except Exception:               # noqa: BLE001
        return ""


def fingerprint_parts(components="base"):
    """返回参与哈希的字符串列表；顺序固定，构建端/运行端必须一致。"""
    comps = parse_components(components)
    parts = []
    if "base" in comps:
        parts.extend([platform.system(), platform.node(),
                      platform.machine() or ""])
        mac = _mac_address()
        if mac:
            parts.append(mac)
    if "disk" in comps:
        val = _disk_serial()
        if val:
            parts.append("disk:" + val)
    if "ip" in comps:
        val = _local_ip()
        if val:
            parts.append("ip:" + val)
    if "domain" in comps:
        val = _domain()
        if val:
            parts.append("domain:" + val)
    if "guid" in comps:
        val = _machine_guid()
        if val:
            parts.append("guid:" + val)
    return parts


def machine_fingerprint(components="base"):
    """本机指纹（32 位十六进制）。默认与 v0.5.1 完全一致。"""
    raw = "|".join(fingerprint_parts(components))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def runtime_source(components="base", fn_name="_apel_fp"):
    """生成与 machine_fingerprint 逐字节等价的自包含运行时代码。

    插入加载器后由加载器调用；不要依赖调用方已有的 import 别名。
    """
    comps = parse_components(components)
    return """\
def {fn}():
    import platform as _ap_p, uuid as _ap_u, hashlib as _ap_h, os as _ap_o
    try:
        import socket as _ap_s
    except Exception:
        _ap_s = None
    _ap_comps = {comps!r}
    _ap_parts = []
    if "base" in _ap_comps:
        _ap_node = _ap_u.getnode()
        _ap_mac = None if (_ap_node >> 40) & 1 else '{{:012x}}'.format(_ap_node)
        _ap_parts.extend([_ap_p.system(), _ap_p.node(), _ap_p.machine() or ''])
        if _ap_mac:
            _ap_parts.append(_ap_mac)
    if "disk" in _ap_comps:
        _ap_disk = ''
        try:
            if _ap_o.name == 'nt':
                import ctypes as _ap_c
                _ap_vol = _ap_c.c_uint(0)
                _ap_vn = _ap_c.create_unicode_buffer(261)
                _ap_fs = _ap_c.create_unicode_buffer(261)
                _ap_root = (_ap_o.environ.get('SystemDrive') or 'C:') + '\\\\'
                _ap_ok = _ap_c.windll.kernel32.GetVolumeInformationW(
                    _ap_c.c_wchar_p(_ap_root), _ap_vn, 261,
                    _ap_c.byref(_ap_vol), None, None, _ap_fs, 261)
                if _ap_ok:
                    _ap_disk = format(_ap_vol.value, '08x')
            else:
                _ap_disk = format(_ap_o.stat('/').st_dev, 'x')
        except Exception:
            _ap_disk = ''
        if _ap_disk:
            _ap_parts.append('disk:' + _ap_disk)
    if "ip" in _ap_comps and _ap_s is not None:
        _ap_ip = ''
        try:
            _ap_sock = _ap_s.socket(_ap_s.AF_INET, _ap_s.SOCK_DGRAM)
            try:
                _ap_sock.connect(('8.8.8.8', 80))
                _ap_ip = _ap_sock.getsockname()[0]
            finally:
                _ap_sock.close()
        except Exception:
            try:
                _ap_ip = _ap_s.gethostbyname(_ap_s.gethostname())
            except Exception:
                _ap_ip = ''
        if _ap_ip:
            _ap_parts.append('ip:' + _ap_ip)
    if "domain" in _ap_comps:
        _ap_dom = ''
        if _ap_s is not None:
            try:
                _ap_dom = _ap_s.getfqdn()
            except Exception:
                _ap_dom = ''
        if not _ap_dom:
            _ap_dom = (_ap_o.environ.get('USERDNSDOMAIN')
                       or _ap_o.environ.get('USERDOMAIN') or '')
        if _ap_dom:
            _ap_parts.append('domain:' + _ap_dom)
    if "guid" in _ap_comps:
        _ap_guid = ''
        try:
            import winreg as _ap_w
            _ap_gk = _ap_w.OpenKey(_ap_w.HKEY_LOCAL_MACHINE, 'SOFTWARE\\\\Microsoft\\\\Cryptography')
            _ap_guid = _ap_w.QueryValueEx(_ap_gk, 'MachineGuid')[0].strip()
            _ap_w.CloseKey(_ap_gk)
        except Exception:
            _ap_guid = ''
        if _ap_guid:
            _ap_parts.append('guid:' + _ap_guid)
    return _ap_h.sha256('|'.join(_ap_parts).encode('utf-8')).hexdigest()[:32]


""".format(fn=fn_name, comps=comps)
