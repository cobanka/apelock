# -*- coding: utf-8 -*-
"""APE-ASSET Protocol v1：统一资源逻辑协议与 Python 读取适配器（重构 S7）。

逻辑协议（docs/ASSET_PROTOCOL.md）把「资源集合」描述为与平台无关的
清单模型（protocol_version / profile / entries / kdf / binding /
capabilities / signature）；各运行端用不同物理 profile 承载同一模型：

* python     —— Python AssetBundle 适配器（v1/v2/v3 全读，支持流式与随机访问）
* desktop-v3 —— ApeBox Rust 适配器（v1/v2/v3 整文件读；输出 profile/capabilities）
* mcu-v1     —— K230/CanMV 子集（仅 APEASSET1，整文件读 + 解包到路径）
* c-v1       —— 轻量 C Loader 子集（APEASSET1，独立编译验证）

读取契约统一为 list/read/open/verify/close（上下文管理器自动 close）。
本模块只包装现有 AssetBundle，不改变物理格式，也不新增密钥算法。
"""

import io

PROTOCOL_VERSION = 1

PROFILE_PYTHON = "python"
PROFILE_DESKTOP = "desktop-v3"
PROFILE_MCU = "mcu-v1"
PROFILE_C = "c-v1"

# CLI `--target` → 逻辑 profile
TARGET_PROFILES = {
    "desktop": PROFILE_DESKTOP,
    "python": PROFILE_PYTHON,
    "k230": PROFILE_MCU,
}

# 能力位（逻辑清单 capabilities；按字母序稳定输出）
#   read               整文件读到内存
#   stream             逐块产出明文（不整文件驻留）
#   random_access      按块读取（v2 chunks）
#   compress           支持 zlib 解压（整文件或逐块）
#   chunked            支持分块物理格式
#   encrypted_manifest 支持清单体加密（APEASSET3）
#   verify             全量/分块 HMAC + 长度校验
#   memory_only        正常解锁不落明文盘
#   temp_file          受控临时文件（退出擦除；明文短暂落盘）
#   path_unpack        流式解密到调用方指定路径（明文落盘，调用方清理）
#   manifest_signature 预留：独立签名清单（当前未生成）
CAP_READ = "read"
CAP_STREAM = "stream"
CAP_RANDOM_ACCESS = "random_access"
CAP_COMPRESS = "compress"
CAP_CHUNKED = "chunked"
CAP_ENCRYPTED_MANIFEST = "encrypted_manifest"
CAP_VERIFY = "verify"
CAP_MEMORY_ONLY = "memory_only"
CAP_TEMP_FILE = "temp_file"
CAP_PATH_UNPACK = "path_unpack"
CAP_MANIFEST_SIGNATURE = "manifest_signature"

# 各 profile 的能力上限（供文档/矩阵测试；单容器按实际格式再裁剪）
PROFILE_CAPABILITIES = {
    PROFILE_PYTHON: tuple(sorted((
        CAP_READ, CAP_STREAM, CAP_RANDOM_ACCESS, CAP_COMPRESS, CAP_CHUNKED,
        CAP_ENCRYPTED_MANIFEST, CAP_VERIFY, CAP_MEMORY_ONLY, CAP_TEMP_FILE))),
    PROFILE_DESKTOP: tuple(sorted((
        CAP_READ, CAP_COMPRESS, CAP_CHUNKED, CAP_ENCRYPTED_MANIFEST,
        CAP_VERIFY))),
    PROFILE_MCU: tuple(sorted((
        CAP_READ, CAP_VERIFY, CAP_PATH_UNPACK))),
    PROFILE_C: tuple(sorted((
        CAP_READ, CAP_VERIFY))),
}

_PYTHON_BY_FMT = {
    1: (CAP_READ, CAP_STREAM, CAP_VERIFY, CAP_MEMORY_ONLY, CAP_TEMP_FILE),
    2: (CAP_READ, CAP_STREAM, CAP_RANDOM_ACCESS, CAP_COMPRESS, CAP_CHUNKED,
        CAP_VERIFY, CAP_MEMORY_ONLY, CAP_TEMP_FILE),
    3: (CAP_READ, CAP_STREAM, CAP_RANDOM_ACCESS, CAP_COMPRESS, CAP_CHUNKED,
        CAP_ENCRYPTED_MANIFEST, CAP_VERIFY, CAP_MEMORY_ONLY, CAP_TEMP_FILE),
}

_MEDIA_TYPES = {
    ".onnx": "application/onnx",
    ".npy": "application/x-npy",
    ".npz": "application/x-npz",
    ".json": "application/json",
    ".toml": "application/toml",
    ".yaml": "application/yaml",
    ".yml": "application/yaml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".txt": "text/plain",
    ".py": "text/x-python",
    ".kmodel": "application/x-kmodel",
    ".f32": "application/octet-stream",
    ".bin": "application/octet-stream",
}


def guess_media_type(name):
    """按资源名后缀推断媒体类型（逻辑元数据，不写入物理清单）。"""
    low = (name or "").lower()
    for ext, mt in _MEDIA_TYPES.items():
        if low.endswith(ext):
            return mt
    return "application/octet-stream"


class AssetInfo(object):
    """逻辑清单 entries[] 条目（明文大小/指纹/分块/压缩/加密套件）。"""
    __slots__ = ("name", "size", "sha256", "media_type", "chunks",
                 "compression", "cipher")

    def __init__(self, name, size, sha256="", media_type="", chunks=1,
                 compression="none", cipher="prf-hmac-sha256"):
        self.name = name
        self.size = int(size or 0)
        self.sha256 = sha256 or ""
        self.media_type = media_type or guess_media_type(name)
        self.chunks = int(chunks or 1)
        self.compression = compression or "none"
        self.cipher = cipher or "prf-hmac-sha256"

    def to_dict(self):
        return {
            "id": self.name,
            "name": self.name,
            "media_type": self.media_type,
            "size": self.size,
            "sha256": self.sha256,
            "chunks": self.chunks,
            "compression": self.compression,
            "cipher": self.cipher,
        }


class AssetReader(object):
    """统一读取契约（list/read/open/verify/close）。

    子类须提供 ``profile`` 属性与 ``capabilities()`` / ``list()`` /
    ``read()`` / ``verify()``。``open()`` 默认把 ``read()`` 包成 BytesIO。
    """
    protocol_version = PROTOCOL_VERSION

    def list(self):
        raise NotImplementedError

    def read(self, name):
        raise NotImplementedError

    def open(self, name):
        return io.BytesIO(self.read(name))

    def verify(self):
        raise NotImplementedError

    def capabilities(self):
        raise NotImplementedError

    def manifest(self, asset_set_id="", version="", signature=None):
        raise NotImplementedError

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


class PythonAssetReader(AssetReader):
    """Python 适配器：包装 apelock.assets.AssetBundle（v1/v2/v3 全读）。"""
    profile = PROFILE_PYTHON

    def __init__(self, path, bind_fp="", outer_key=b"", code_seed=b"",
                 bundle=None):
        from apelock.assets import AssetBundle
        if isinstance(outer_key, str):
            outer_key = bytes.fromhex(outer_key) if outer_key else b""
        if isinstance(code_seed, str):
            if code_seed.startswith("@"):
                with open(code_seed[1:], "rb") as f:
                    code_seed = f.read()
            else:
                code_seed = bytes.fromhex(code_seed) if code_seed else b""
        self._bind_fp = bind_fp or ""
        self._outer_key = outer_key or b""
        self._code_seed = code_seed or b""
        self._bundle = (bundle if bundle is not None else AssetBundle(
            path, bind_fp=self._bind_fp, outer_key=self._outer_key,
            code_seed=self._code_seed))
        self._fmt = int(getattr(self._bundle, "_fmt", 1) or 1)
        self._closed = False
        self._verified = 0

    def _require_open(self):
        if self._closed or self._bundle is None:
            raise ValueError("APE-Asset 读取器已关闭")

    def capabilities(self):
        return tuple(sorted(_PYTHON_BY_FMT.get(self._fmt, _PYTHON_BY_FMT[1])))

    def list(self):
        self._require_open()
        out = []
        for e in self._bundle.manifest.get("files", []):
            name = e.get("name", "")
            comp = "none"
            if e.get("chunk_comp") == 1:
                comp = "chunk-zlib"
            elif e.get("comp"):
                comp = "zlib"
            chunks = len(e["chunks"]) if "chunks" in e else 1
            out.append(AssetInfo(
                name=name, size=e.get("size", 0),
                sha256=e.get("fingerprint", ""),
                media_type=guess_media_type(name),
                chunks=chunks, compression=comp))
        return out

    def read(self, name):
        self._require_open()
        return self._bundle.read(name)

    def open(self, name):
        self._require_open()
        return self._bundle.open(name)

    def verify(self):
        """全量校验（逐块 HMAC + 长度）；通过返回 True，失败抛 ValueError。"""
        self._require_open()
        self._verified = self._bundle.verify_all()
        return True

    def verify_fast(self, samples=2):
        """采样快速校验（透明转发 AssetBundle.verify_fast）。"""
        self._require_open()
        return self._bundle.verify_fast(samples=samples)

    def _kdf_factors(self):
        out = []
        if self._bind_fp:
            out.append("bind_fp")
        if self._outer_key:
            out.append("outer_key")
        if self._code_seed:
            out.append("code_seed")
        return out

    def manifest(self, asset_set_id="", version="", signature=None):
        self._require_open()
        m = self._bundle.manifest
        return {
            "protocol_version": PROTOCOL_VERSION,
            "profile": self.profile,
            "asset_set_id": (asset_set_id or m.get("asset_set_id")
                             or m.get("build_id", "")),
            "version": str(version or m.get("asset_version")
                           or m.get("version", 1)),
            "build_id": m.get("build_id", ""),
            "entries": [i.to_dict() for i in self.list()],
            "kdf": {
                "algorithm": "SHA256(seed||nonce||ctx)",
                "factors": self._kdf_factors(),
                "context_tag": "|asset|",
            },
            "binding": {
                "mode": "machine_fp" if self._bind_fp else "none",
            },
            "capabilities": list(self.capabilities()),
            "signature": signature,
        }

    def close(self):
        self._bundle = None
        self._closed = True


def open_asset_set(path, bind_fp="", outer_key=b"", code_seed=b""):
    """打开任意 APE-Asset 容器（旧 v1/v2 与新 v3 全读）。"""
    return PythonAssetReader(path, bind_fp=bind_fp, outer_key=outer_key,
                             code_seed=code_seed)


def format_version(path):
    """只读魔数判断物理容器版本（1/2/3），非容器返回 0。"""
    try:
        with open(path, "rb") as f:
            head = f.read(10)
    except OSError:
        return 0
    if head == b"APEASSET3\n":
        return 3
    if head == b"APEASSET2\n":
        return 2
    if head == b"APEASSET1\n":
        return 1
    return 0
