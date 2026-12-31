# -*- coding: utf-8 -*-
"""授权中心令牌/租户作用域的纯函数（P4 fuzz 面）
==================================================
从 ``licserver`` 的内嵌 handler 里抽出来，使鉴权逻辑可以脱离 HTTP 服务器
做确定性模糊测试。语义保持原样：

* 租户令牌映射优先；能匹配 admin 令牌的作用域是 ``*``；未映射返回空串；
* ``admin`` 角色用 admin 令牌；``client`` 角色优先 client 令牌，缺省时
  admin 令牌是超集；两者都未配置时只有显式 allow_open_issue 才放行；
* 未指定租户时沿用令牌自身作用域；跨租户一律拒绝。
"""

import hmac


def resolve_scope(token: str, tenant_tokens: dict, admin_token: str = "") -> str:
    """令牌 → 租户作用域；``*`` 表示全权（兼容旧版 admin）。"""
    if not isinstance(token, str) or not token:
        return ""
    if token in (tenant_tokens or {}):
        return str(tenant_tokens[token])
    if admin_token and hmac.compare_digest(
            token.encode("utf-8"), admin_token.encode("utf-8")):
        return "*"
    return ""


def tenant_allowed(scope: str, asked: str):
    """返回 ``(ok, tenant)``；``asked`` 为空时沿用 scope。"""
    scope = scope or ""
    asked = (asked or "").strip()
    if not asked:
        return True, ("" if scope == "*" else scope)
    if scope == "*" or scope == asked:
        return True, asked
    return False, asked


def token_allowed(got: str, role: str, admin_token: str = "",
                  client_token: str = "", tenant_tokens: dict = None,
                  allow_open_issue: bool = False) -> bool:
    """令牌是否允许该角色；任何比较都使用常量时间。"""
    got = got or ""
    if got in (tenant_tokens or {}):
        return True
    if role == "admin":
        if not admin_token:
            return bool(allow_open_issue)
        return hmac.compare_digest(got.encode("utf-8"),
                                   admin_token.encode("utf-8"))
    if client_token:
        return hmac.compare_digest(got.encode("utf-8"),
                                   client_token.encode("utf-8"))
    if admin_token:
        return hmac.compare_digest(got.encode("utf-8"),
                                   admin_token.encode("utf-8"))
    return bool(allow_open_issue)
