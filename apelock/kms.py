# -*- coding: utf-8 -*-
"""salt/密钥来源插件点（v1.11.25，项 4）。

默认路径：直接读 apelock_runtime/salt.bin 文件。大规模部署可接入
云 KMS（AWS KMS / Azure Key Vault / HashiCorp Vault）——通过环境
变量 APELOCK_KMS_BACKEND 切换后端，无需改调用方代码。

用法（构建端/CI）：
    # 1. 默认（文件）——现有行为不变
    from apelock.rt import find_salt, load_salt
    salt = load_salt(find_salt())

    # 2. 环境变量注入（CI/容器）
    export APELOCK_KMS_BACKEND=env
    export APELOCK_SALT_HEX=<64 位 hex>

    # 3. HTTP（HashiCorp Vault KV v2 / 自建密钥服务）
    export APELOCK_KMS_BACKEND=http
    export APELOCK_KMS_URL=https://vault:8200/v1/secret/data/apelock
    export APELOCK_KMS_TOKEN=<vault-token>

    # 4. 自定义插件
    export APELOCK_KMS_BACKEND=mymodule.myclass
    # mymodule.py: class myclass: def load(self) -> bytes: ...

    # 统一接口（自动按 APELOCK_KMS_BACKEND 分派）：
    from apelock.kms import load_salt_kms
    salt = load_salt_kms()

诚实边界：
- HTTP 后端用 urllib（标准库），无 mTLS/retry——生产接入 Vault 请
  走 Agent sidecar 或环境变量注入
- 插件点只管 **salt/密钥获取**，不管生成/轮换（轮换见
  docs/SALT_ROTATION.md）
- env 后端的 hex 值可以通过进程列表泄露（/proc/*/environ）——
  高安全场景用 Vault sidecar
"""

import os

_BACKEND_ENV = "APELOCK_KMS_BACKEND"


def _backend_name() -> str:
    """后端名：env 变量 > 默认 file（保留大小写，插件模块路径区分大小写）。"""
    return os.environ.get(_BACKEND_ENV, "file").strip()


def _builtin_backend(name: str) -> str:
    """内置后端名比较用小写；插件模块路径保持原样。"""
    return name.lower()


def backend_name() -> str:
    """当前 KMS 后端名（默认 file）。供构建端/`apelock kms` 展示。"""
    return _backend_name()


def load_salt_kms() -> bytes:
    """统一入口：按 APELOCK_KMS_BACKEND 分派到具体后端，返回 32B 盐。

    与 apelock.rt.load_salt 等价，但来源可插拔。
    抛 RuntimeError（而非静默返回 None）——调用方需要知道缺盐原因。
    """
    backend = _backend_name()
    kind = _builtin_backend(backend)
    if kind == "file":
        return _load_from_file()
    if kind == "env":
        return _load_from_env()
    if kind == "http":
        return _load_from_http()
    if kind == "vault":
        return _load_from_vault()
    # 自定义插件：APELOCK_KMS_BACKEND=mypkg.mybackend.MyKMS
    if "." in backend:
        return _load_from_plugin(backend)
    raise RuntimeError(
        "未知 KMS 后端: %s（支持 file/env/http/vault 或模块路径）" % backend)


# ================================================================ file（默认）

def _load_from_file() -> bytes:
    from .rt import find_salt, load_salt
    path = find_salt()
    if not path:
        raise RuntimeError(
            "salt.bin 未找到（后端=file）。请先 apelock build-runtime "
            "或设置 %s=env/http" % _BACKEND_ENV)
    return load_salt(path)


# ================================================================ env

def _load_from_env() -> bytes:
    import binascii
    hex_val = os.environ.get("APELOCK_SALT_HEX", "")
    if not hex_val:
        raise RuntimeError(
            "APELOCK_SALT_HEX 未设置（后端=env 需要 64 位 hex）")
    salt = binascii.unhexlify(hex_val.replace(" ", ""))
    if len(salt) != 32:
        raise RuntimeError("APELOCK_SALT_HEX 长度须 64 hex（32B），"
                           "实际 %d B" % len(salt))
    return salt


# ================================================================ http

def _load_from_http() -> bytes:
    import json as _json
    import urllib.request as _ur
    url = os.environ.get("APELOCK_KMS_URL", "")
    token = os.environ.get("APELOCK_KMS_TOKEN", "")
    key_field = os.environ.get("APELOCK_KMS_FIELD", "salt")
    if not url:
        raise RuntimeError("APELOCK_KMS_URL 未设置（后端=http）")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = _ur.Request(url, headers=headers)
    import binascii
    with _ur.urlopen(req, timeout=30) as resp:
        data = _json.loads(resp.read().decode("utf-8"))
    # 兼容两种格式：{"salt": "<hex>"} 或 {"data": {"salt": {"salt": "<hex>"}}
    node = data.get("data", data)
    if "data" in node and isinstance(node["data"], dict):
        node = node["data"]     # Vault KV v2 包了一层 data
    hex_val = node.get(key_field, "")
    if not hex_val:
        raise RuntimeError("HTTP 密钥响应缺少字段: %s" % key_field)
    salt = binascii.unhexlify(hex_val.replace(" ", ""))
    if len(salt) != 32:
        raise RuntimeError("HTTP 密钥长度须 32B，实际 %d B" % len(salt))
    return salt


# ================================================================ vault

def _load_from_vault() -> bytes:
    """HashiCorp Vault KV v2 快捷后端（等价 http + Vault 路径约定）。"""
    addr = os.environ.get("VAULT_ADDR", "")
    token = os.environ.get("VAULT_TOKEN", "")
    mount = os.environ.get("VAULT_MOUNT", "secret")
    path = os.environ.get("VAULT_SECRET_PATH", "apelock")
    if not addr or not token:
        raise RuntimeError("VAULT_ADDR / VAULT_TOKEN 未设置（后端=vault）")
    os.environ["APELOCK_KMS_URL"] = (
        addr.rstrip("/") + "/v1/" + mount + "/data/" + path)
    os.environ["APELOCK_KMS_TOKEN"] = token
    return _load_from_http()


# ================================================================ 自定义插件

def _load_from_plugin(module_path: str) -> bytes:
    import importlib
    mod_name, _, cls_name = module_path.rpartition(".")
    if not mod_name:
        raise RuntimeError("自定义 KMS 后端格式: 模块.类名，实际: %s"
                           % module_path)
    try:
        mod = importlib.import_module(mod_name)
        cls = getattr(mod, cls_name)
    except (ImportError, AttributeError) as e:
        raise RuntimeError("KMS 插件加载失败: %s → %s" % (module_path, e))
    instance = cls()
    salt = instance.load()
    if not isinstance(salt, bytes) or len(salt) != 32:
        raise RuntimeError("KMS 插件返回值须为 32B bytes，实际: %s"
                           % type(salt).__name__)
    return salt


# ================================================================ CLI

def cmd_kms(args) -> int:
    """apelock kms：测试 KMS 后端连通性 + 打印当前盐指纹。"""
    from .packer import VERSION
    print("ApeLock %s · KMS 后端" % VERSION)
    print("  后端: %s" % _backend_name())
    try:
        salt = load_salt_kms()
        fp = __import__("hashlib").sha256(salt).hexdigest()[:16]
        print("  状态: ✅ 已获取（指纹 %s…）" % fp)
        return 0
    except Exception as e:                                  # noqa: BLE001
        print("  状态: ❌ %s" % e)
        return 1
