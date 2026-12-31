# -*- coding: utf-8 -*-
"""ApeLock 猿锁 · 外部时间源

用于防止用户回拨系统时钟绕过 --expiry / 许可证有效期。支持：

    system  本机 time.time()（默认，兼容旧行为）
    ntp     UDP NTP（默认 pool.ntp.org，端口 123）
    http    读取 HTTP 响应的 Date 头（默认使用 https://www.baidu.com）

外部时间源失败时默认 fail-closed（拒绝运行），可用 --time-fallback system
显式退回本机时间。生产环境建议 fail-closed。
"""

import email.utils
import ipaddress
import os
import socket
import time
import urllib.parse
import urllib.request


def _host_allowed(host):
    """校验主机名是否可作时间源。返回 None=通过，否则返回拒绝原因。

    解析出的**所有**地址都必须是公网地址（任一内网/回环/链路本地/
    保留/组播地址即拒绝）——只查首个结果挡不住 DNS 轮询/ rebinding。
    ``APELOCK_TIME_URL_ALLOWLIST``（逗号分隔主机名）可显式放行内网
    时间服务。
    """
    host = (host or "").lower()
    if not host:
        return "时间源缺少主机名"
    allow = os.environ.get("APELOCK_TIME_URL_ALLOWLIST", "")
    allow_hosts = [h.strip().lower()
                   for h in allow.replace("；", ",").split(",") if h.strip()]
    if allow_hosts and host in allow_hosts:
        return None
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError as e:
        return "时间源域名解析失败: %s" % e
    for info in infos:
        addr = info[4][0]
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            continue
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            return "时间源地址不允许指向内网/本机: %s" % addr
    return None


def _assert_public_time_host(url):
    """防 SSRF（v1.11.51）：http 时间源必须是 https 公网地址。"""
    u = urllib.parse.urlparse(url)
    if u.scheme != "https":
        raise RuntimeError("时间源必须使用 https（防 SSRF/明文）")
    reason = _host_allowed(u.hostname)
    if reason:
        raise RuntimeError(reason)


class _SSRFGuardRedirectHandler(urllib.request.HTTPRedirectHandler):
    """重定向逐跳复检——公网时间源 302 到内网/元数据地址时拒绝跟随。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _assert_public_time_host(newurl)
        return super().redirect_request(req, fp, code, msg, headers,
                                        newurl)


def ntp_time(server="pool.ntp.org", timeout=3.0):
    """返回 NTP 服务器给出的 Unix 时间（UTC 秒）。

    边界（v1.11.48 注记）：NTP/HTTP 时间源未经认证，可被网络层伪造，
    仅作时钟参考。默认 fallback=fail（取不到外部时间即拒绝）保持
    fail-closed；对时效敏感的部署应使用带认证的时间源。
    v1.11.51：NTP 主机同样做公网地址校验（防内网/元数据探测）。
    """
    import struct

    reason = _host_allowed(server)
    if reason:
        raise RuntimeError(reason)
    packet = b"\x1b" + 47 * b"\x00"     # LI=0 VN=3 Mode=3 (client)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.settimeout(timeout)
        sock.sendto(packet, (server, 123))
        data, _addr = sock.recvfrom(48)
    finally:
        sock.close()
    if len(data) < 48:
        raise RuntimeError("NTP 响应过短")
    seconds = struct.unpack("!12I", data[:48])[10]
    # NTP 纪元 1900-01-01，Unix 纪元 1970-01-01
    return float(seconds - 2208988800)


def http_time(url="https://www.baidu.com", timeout=5.0):
    """读取 HTTP Date 头并返回 Unix 时间。

    v1.11.51：重定向逐跳复检目标地址（默认 urlopen 会跟随 3xx 到
    内网/元数据地址，绕过初始 URL 校验）。
    """
    _assert_public_time_host(url)
    req = urllib.request.Request(
        url, headers={"User-Agent": "ApeLock/0.6 (+time-check)"})
    opener = urllib.request.build_opener(_SSRFGuardRedirectHandler())
    with opener.open(req, timeout=timeout) as resp:
        value = resp.headers.get("Date")
    if not value:
        raise RuntimeError("HTTP 响应缺少 Date 头")
    dt = email.utils.parsedate_to_datetime(value)
    if dt is None:
        raise RuntimeError("HTTP Date 头无法解析")
    if dt.tzinfo is None:
        import datetime
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.timestamp()


def _split_targets(raw, default):
    """多源字符串 → 列表（逗号/分号分隔，去空、去重、保序）。

    v1.11.69：对齐 PyArmor ``cfg nts`` 的「逗号分隔多个时间源」。
    单个源时返回 ``[default]`` 或 ``[源]``，行为与旧版完全一致。
    """
    items = []
    text = str(raw or "").replace("；", ",").replace(";", ",")
    for chunk in text.split(","):
        s = chunk.strip()
        if s and s not in items:
            items.append(s)
    return items or [default]


def now(source="system", url="", server="", timeout=5.0,
        fallback="fail"):
    """统一取时入口。失败时按 fallback（fail / system）处理。

    v1.11.69：``url`` / ``server`` 支持逗号分隔多个源，**逐个尝试**直到
    有一个成功。单源时行为与旧版一致。
    """
    source = (source or "system").lower()
    if source == "system":
        return time.time()
    if source == "ntp":
        fn, targets = ntp_time, _split_targets(server, "pool.ntp.org")
    elif source == "http":
        fn, targets = http_time, _split_targets(url, "https://www.baidu.com")
    else:
        raise ValueError("未知时间源: %s" % source)
    last = None
    for target in targets:
        try:
            return fn(target, timeout)
        except Exception as e:          # noqa: BLE001 —— 逐个源容错
            last = e
    if fallback == "system":
        return time.time()
    if last is not None:
        raise last
    raise RuntimeError("ApeLock: 外部时间源不可用")


def runtime_source(source="system", url="", server="", fn_name="_apel_now",
                   fallback="fail", timeout=6):
    """生成加载器内嵌的外部取时函数。失败时抛 RuntimeError（fail-closed）。

    v1.11.69：多源容错——目标列表逐个尝试，任一成功即返回；全失败才
    走 fallback。此前单源挂掉就等于验权失败（正常客户被锁在门外）。
    """
    source = (source or "system").lower()
    if source == "system":
        return "def %s():\n    import time as _ap_t\n    return _ap_t.time()\n\n" % fn_name

    if source == "ntp":
        targets = _split_targets(server, "pool.ntp.org")
        body = [
            "import socket as _ap_s, struct as _ap_st",
            "_ap_pkt = b'\\x1b' + 47 * b'\\x00'",
            "_ap_sock = _ap_s.socket(_ap_s.AF_INET, _ap_s.SOCK_DGRAM)",
            "try:",
            "    _ap_sock.settimeout(%r)" % (timeout,),
            "    _ap_sock.sendto(_ap_pkt, (_ap_tg, 123))",
            "    _ap_data, _ap_addr = _ap_sock.recvfrom(48)",
            "finally:",
            "    _ap_sock.close()",
            "if len(_ap_data) < 48:",
            "    raise RuntimeError('ApeLock: NTP 响应过短')",
            "_ap_ts = float(_ap_st.unpack('!12I', _ap_data[:48])[10]"
            " - 2208988800)",
        ]
    elif source == "http":
        targets = _split_targets(url, "https://www.baidu.com")
        body = [
            "import urllib.request as _ap_u, email.utils as _ap_e",
            "_ap_req = _ap_u.Request(",
            "    _ap_tg, headers={'User-Agent': 'ApeLock/0.6 (+time-check)'})",
            "with _ap_u.urlopen(_ap_req, timeout=%r) as _ap_resp:"
            % (timeout,),
            "    _ap_date = _ap_resp.headers.get('Date')",
            "if not _ap_date:",
            "    raise RuntimeError('ApeLock: HTTP 响应缺少 Date 头')",
            "import datetime as _ap_d",
            "_ap_dt = _ap_e.parsedate_to_datetime(_ap_date)",
            "if _ap_dt is None:",
            "    raise RuntimeError('ApeLock: HTTP Date 头无法解析')",
            "if _ap_dt.tzinfo is None:",
            "    _ap_dt = _ap_dt.replace(tzinfo=_ap_d.timezone.utc)",
            "_ap_ts = _ap_dt.timestamp()",
        ]
    else:
        raise ValueError("未知时间源: %s" % source)

    lines = [
        "def %s():" % fn_name,
        "    import time as _ap_t",
        "    _ap_targets = %r" % (list(targets),),
        "    _ap_err = None",
        "    for _ap_tg in _ap_targets:",
        "        try:",
    ]
    lines += ["            " + ln for ln in body]
    lines += [
        "            return _ap_ts",
        "        except Exception as _ap_e:",
        "            _ap_err = _ap_e",
        "    if %r == 'system':" % (fallback,),
        "        return _ap_t.time()",
        "    raise RuntimeError(",
        "        'ApeLock: 外部时间源不可用'",
        "        + (': ' + str(_ap_err) if _ap_err else ''))",
        "",
    ]
    return "\n".join(lines) + "\n"
