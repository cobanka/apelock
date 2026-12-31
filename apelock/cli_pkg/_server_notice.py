# -*- coding: utf-8 -*-
"""公开客户端包对在线服务端/Web 管理端命令的降级提示。

公开分发（PyPI）只含打包与本地验签客户端；在线证书签发/验证服务、
Web 打包中心、Service Host 等服务端能力在私有服务端环境提供。
"""

# 仅服务端命令（主命令）
SERVER_ONLY_COMMANDS = frozenset((
    "licserver", "center", "webui", "service", "desktop", "ide", "mcp",
))

# license 组中的服务端子命令
SERVER_ONLY_LICENSE_SUBS = frozenset((
    "server", "center",
))


def server_only_notice(label: str) -> int:
    """输出明确降级提示并返回退出码 2（usage 级别，非崩溃）。"""
    print("[apelock] 命令 `%s` 属于在线服务端 / Web 管理端能力，" % label)
    print("          未随公开客户端包分发；请在私有服务端环境运行。")
    print("          客户端打包与本地验签不受影响"
          "（apelock protect / build / license verify 等）。")
    return 2


def host_available() -> bool:
    """Service Host 模块是否随当前分发包提供。"""
    import importlib.util
    return (importlib.util.find_spec("apelock.service_host") is not None
            and importlib.util.find_spec("apelock.core_v2") is not None)
