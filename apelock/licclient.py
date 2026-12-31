# -*- coding: utf-8 -*-
"""License Server 客户端（v1.11.8）。

从在线许可服务获取 .lic 内容并写入本地（或返回原始文本给调用方）。
"""


def activate(server_url: str, product: str = "APP",
             machine_fp: str = "", license_id: str = "",
             expiry: str = "", features: str = "",
             save_path: str = "", token: str = "", timeout: int = 30,
             tls_ca: str = "", insecure: bool = False) -> dict:
    """向 License Server 请求签发并返回（可选保存到 save_path）。

    ``tls_ca`` / ``insecure`` 用于内网自签授权中心（默认走系统 CA）。
    返回 {"ok": True, "license": "...", "path": "..."} 或 {"ok": False, ...}
    """
    import json
    import urllib.request
    body = json.dumps({
        "product": product, "bind": machine_fp, "id": license_id,
        "expiry": expiry, "features": features,
    }).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-ApeLock-Token"] = token
    req = urllib.request.Request(
        server_url.rstrip("/") + "/api/issue", data=body, headers=headers)
    kwargs = {"timeout": timeout}
    ctx = _ssl_context(tls_ca, insecure)
    if ctx is not None:
        kwargs["context"] = ctx
    with urllib.request.urlopen(req, **kwargs) as resp:
        result = json.loads(resp.read().decode("utf-8"))
    if result.get("ok") and save_path:
        with open(save_path, "w", encoding="utf-8") as f:
            f.write(result["license"])
        result["path"] = save_path
    return result


def validate(server_url: str, license_text: str, product: str = "APP",
             token: str = "", timeout: int = 30, tls_ca: str = "",
             insecure: bool = False) -> dict:
    """向 License Server 提交许可证内容进行远端校验。"""
    import json
    import urllib.request
    body = json.dumps({
        "license": license_text, "product": product,
    }).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-ApeLock-Token"] = token
    req = urllib.request.Request(
        server_url.rstrip("/") + "/api/validate", data=body, headers=headers)
    kwargs = {"timeout": timeout}
    ctx = _ssl_context(tls_ca, insecure)
    if ctx is not None:
        kwargs["context"] = ctx
    with urllib.request.urlopen(req, **kwargs) as resp:
        return json.loads(resp.read().decode("utf-8"))


# ================================================================ 心跳/上报

def _ssl_context(tls_ca: str = "", insecure: bool = False):
    """构建 TLS 上下文：默认走系统 CA；自签中心用 --tls-ca 或显式放行。"""
    import ssl
    if insecure:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    if tls_ca:
        return ssl.create_default_context(cafile=tls_ca)
    return None


def _post_json(url: str, payload: dict, token: str, timeout: int,
               tls_ca: str = "", insecure: bool = False) -> dict:
    import json
    import urllib.request
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-ApeLock-Token"] = token
    req = urllib.request.Request(url, data=body, headers=headers)
    ctx = _ssl_context(tls_ca, insecure)
    kwargs = {"timeout": timeout}
    if ctx is not None:
        kwargs["context"] = ctx
    with urllib.request.urlopen(req, **kwargs) as resp:
        return json.loads(resp.read().decode("utf-8"))


def heartbeat(server_url: str, license_text: str, product: str = "APP",
              machine_fp: str = "", token: str = "", timeout: int = 10,
              retries: int = 2, backoff: float = 1.0, tls_ca: str = "",
              insecure: bool = False) -> dict:
    """带重试与离线降级的运行期心跳。

    与 ``validate`` 的区别：**网络失败不抛异常**，而是返回
    ``{"ok": False, "offline": True, ...}``，让调用方按宽限策略继续运行
    （断网不该让正版用户直接停摆）。服务端明确拒绝（ok=false）时
    ``offline`` 为 False——那是真正的授权失败，应停止运行。

    返回 ``{ok, offline, attempts, result|error}``。
    """
    import time
    import urllib.error

    if not server_url:
        return {"ok": False, "offline": True, "attempts": 0,
                "error": "未配置授权中心地址"}
    payload = {"license": license_text, "product": product}
    if not machine_fp:
        # 必须带上**客户端本机**指纹：服务端在 bind 缺省时会用服务端自己的
        # 指纹比对，跨机部署必然误判为「机器不匹配」
        try:
            from .fingerprint import machine_fingerprint
            machine_fp = machine_fingerprint("base")
        except Exception:               # noqa: BLE001
            machine_fp = ""
    if machine_fp:
        payload["bind"] = machine_fp
    url = server_url.rstrip("/") + "/api/validate"
    last = ""
    attempts = 0
    for attempt in range(max(0, retries) + 1):
        attempts = attempt + 1
        try:
            result = _post_json(url, payload, token, timeout,
                                tls_ca, insecure)
        except urllib.error.HTTPError as exc:
            # 4xx = 服务端明确拒绝（令牌错/许可证被吊销）→ 不是「离线」，
            # 不能按宽限放行，必须让调用方停下
            detail = ""
            try:
                detail = exc.read().decode("utf-8", "replace")[:300]
            except Exception:           # noqa: BLE001
                pass
            if 400 <= exc.code < 500:
                return {"ok": False, "offline": False, "attempts": attempts,
                        "error": "授权中心拒绝（HTTP %d）: %s"
                                 % (exc.code, detail or "无响应体")}
            last = "HTTP %d" % exc.code
            if attempt < retries:
                try:
                    time.sleep(max(0.0, backoff) * (2 ** attempt))
                except Exception:       # noqa: BLE001
                    pass
            continue
        except Exception as exc:        # noqa: BLE001  网络层一律降级
            last = str(exc)
            if attempt < retries:
                try:
                    time.sleep(max(0.0, backoff) * (2 ** attempt))
                except Exception:       # noqa: BLE001
                    pass
            continue
        ok = bool(result.get("ok"))
        return {"ok": ok, "offline": False, "attempts": attempts,
                "result": result, "error": "" if ok
                else (result.get("error") or "服务端拒绝")}
    return {"ok": False, "offline": True, "attempts": attempts,
            "error": "授权中心不可达（按宽限继续）: %s" % last}


def report_usage(server_url: str, events, token: str = "", timeout: int = 15,
                 tls_ca: str = "", insecure: bool = False) -> dict:
    """把 APM 埋点批量上报到中心 ``/api/usage``（失败抛异常，由调用方决定
    是否保留本地 spool——``telemetry.flush`` 已实现「成功才删」）。"""
    if not server_url:
        raise ValueError("上报需要授权中心地址")
    return _post_json(server_url.rstrip("/") + "/api/usage",
                      {"events": list(events or [])}, token, timeout,
                      tls_ca, insecure)
