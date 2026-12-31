# -*- coding: utf-8 -*-
"""资源加载适配器（S7.3 可选）：ONNX Runtime / RKNN。

输入统一为 APE-ASSET Protocol v1 的读取器（`AssetReader`：Python 适配器
或任何提供 `read(name) -> bytes` 的对象）。

诚实边界（对齐 docs/ASSET_PROTOCOL.md §7）：
* ONNX Runtime：优先把 `read()` 得到的 bytes 直接交给 `InferenceSession`
  （内存字节，正常路径不落盘）；仅当后端拒绝 bytes 时才回退到受限临时文件。
* RKNN（rknnlite/rknn）：只接受文件路径。明文写入受限临时目录（0700 +
  0600 文件，`mkstemp` 语义），加载完成后在 `finally` 中尽力覆写删除；
  加载窗口内明文短暂落盘，不承诺内存级防取证。
* SDK 缺失时抛 ImportError；测试可注入 mock backend，不依赖本机 SDK。
"""

import os
import tempfile

# 已登记但尚未清理的受限临时文件：{path: parent_dir}
_REGISTERED_TEMPS = {}


def _shred_unlink(path):
    """尽力覆写后删除（用户态边界；非安全删除保证）。"""
    try:
        if os.path.isfile(path):
            n = os.path.getsize(path)
            with open(path, "r+b") as f:
                f.write(b"\x00" * n)
                f.flush()
    except OSError:
        pass
    try:
        os.remove(path)
    except OSError:
        pass


def materialize_restricted_temp(data, suffix=""):
    """把明文写入受限临时文件（0700 目录 + 0600 文件），并登记清理。

    返回临时文件路径；调用方须在 finally 中调用 `release_restricted_temp(path)`
    或依赖 `cleanup_registered_temps()` 兜底。
    """
    parent = tempfile.mkdtemp(prefix="apelock-asset-")
    try:
        os.chmod(parent, 0o700)
    except OSError:
        pass
    name = "asset" + (suffix or ".bin")
    path = os.path.join(parent, name)
    fd = None
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            fd = None
            f.write(data)
        _REGISTERED_TEMPS[path] = parent
        return path
    except Exception:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        _shred_unlink(path)
        try:
            os.rmdir(parent)
        except OSError:
            pass
        raise


def release_restricted_temp(path):
    """覆写删除已登记的受限临时文件（含其私有父目录）。"""
    parent = _REGISTERED_TEMPS.pop(path, None)
    _shred_unlink(path)
    if parent:
        try:
            os.rmdir(parent)
        except OSError:
            pass


def cleanup_registered_temps():
    """清理所有仍在登记的受限临时文件（兜底，正常路径应已逐个释放）。"""
    for p in list(_REGISTERED_TEMPS):
        release_restricted_temp(p)


def pending_temps():
    """返回当前登记未清理的临时文件列表（供自检/测试）。"""
    return list(_REGISTERED_TEMPS)


def load_onnx_session(reader, name, ort=None, **session_kwargs):
    """用 ONNX Runtime 加载资源为 InferenceSession（优先内存字节）。

    参数 ``ort`` 可注入 mock 模块/对象（需提供 ``InferenceSession``），
    缺省动态导入 ``onnxruntime``。SDK 缺失抛 ImportError。
    """
    if ort is None:
        try:
            import onnxruntime as ort
        except ImportError:
            raise ImportError(
                "load_onnx_session 需要 onnxruntime（S7.3 可选适配器）；"
                "请安装 onnxruntime 或注入 ort=")
    data = reader.read(name)
    try:
        return ort.InferenceSession(data, **session_kwargs)
    except Exception:
        # 旧版/部分后端只接受路径：回退受限临时文件（加载后立即清理）
        path = materialize_restricted_temp(data, ".onnx")
        try:
            return ort.InferenceSession(path, **session_kwargs)
        finally:
            release_restricted_temp(path)


def load_rknn_model(reader, name, rknn=None, init_runtime=False):
    """用 RKNN SDK 加载资源（路径型：受限临时文件 + 立即清理）。

    ``rknn`` 可为 SDK 类（如 ``RKNNLite``）、实例或返回实例的工厂；
    缺省依次尝试 ``rknnlite.api.RKNNLite`` / ``rknn.api.RKNN``。
    ``init_runtime=True`` 时在临时文件清理前调用 ``init_runtime()``。
    """
    if rknn is None:
        try:
            from rknnlite.api import RKNNLite as rknn
        except ImportError:
            try:
                from rknn.api import RKNN as rknn
            except ImportError:
                raise ImportError(
                    "load_rknn_model 需要 rknnlite 或 rknn SDK（S7.3 可选"
                    "适配器）；请安装 SDK 或注入 rknn=")
    data = reader.read(name)
    path = materialize_restricted_temp(data, ".rknn")
    try:
        model = rknn() if callable(rknn) else rknn
        load = getattr(model, "load_rknn", None)
        if load is None:
            raise AttributeError("RKNN backend 缺少 load_rknn(path)")
        load(path)
        if init_runtime:
            init = getattr(model, "init_runtime", None)
            if init is not None:
                init()
        return model
    finally:
        release_restricted_temp(path)
