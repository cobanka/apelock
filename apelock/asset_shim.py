# -*- coding: utf-8 -*-
"""APE-Asset 模型/媒体加载 shim（v1.11.6，P2.8/9）。

在**被保护代码**内部使用（与 AssetBundle 同目录，code_seed 由
加载器注入的 `_APELOCK_ASSET_SEED` 提供）。每个函数返回可直接
喂给推理框架的对象，不经过明文临时文件（除非框架强制路径）。

    from apelock.asset_shim import load_numpy, onnx_session
    arr = load_numpy(bundle, "weights.npy")       # ndarray
    sess = onnx_session(bundle, "model.onnx")     # InferenceSession

诚实边界：GPU 直解需要 cupy（可选依赖）；视频解码需 OpenCV/ffmpeg
（不在 shim 内实现——调用方用 stream() 逐帧喂数据）。
"""
import io



def load_numpy(bundle, name: str, dtype=None):
    """流式解密 → numpy.ndarray（不落盘）。"""
    import numpy as np
    data = bundle.read(name)
    arr = np.frombuffer(data, dtype=dtype) if dtype else np.load(
        io.BytesIO(data))
    return arr


def load_numpy_stream(bundle, name: str, dtype="float32",
                       shape=None):
    """大权重流式 → ndarray（逐块填充预分配缓冲，内存=数组大小）。"""
    import numpy as np
    if shape is None:
        raise ValueError("流式加载需提供 shape")
    arr = np.empty(shape, dtype=dtype)
    view = memoryview(arr).cast("B")
    pos = 0
    for chunk in bundle.stream(name):
        n = min(len(chunk), len(view) - pos)
        view[pos:pos + n] = chunk[:n]
        pos += n
    return arr


def onnx_session(bundle, name: str):
    """ONNX 推理会话（经受控临时文件；退出自动擦除）。"""
    import onnxruntime as ort
    with bundle.temp_file(name, ".onnx") as p:
        return ort.InferenceSession(p)


def load_torch(bundle, name: str):
    """torch.load（经受控临时文件）。"""
    import torch
    with bundle.temp_file(name, ".pt") as p:
        return torch.load(p, map_location="cpu")


def video_frames(bundle, name: str, height: int, width: int,
                 channels: int = 3):
    """逐帧 yield uint8 ndarray（流式解密 + 调用方解码）。

    假定资源是原始帧序列（无容器编码）；视频文件请先用 ffmpeg
    转为 raw RGB/YUV 流，或用 stream() 逐块喂给 cv2/decord。
    """
    import numpy as np
    frame_size = height * width * channels
    buf = b""
    for chunk in bundle.stream(name):
        buf += chunk
        while len(buf) >= frame_size:
            yield np.frombuffer(buf[:frame_size], dtype=np.uint8).reshape(
                height, width, channels)
            buf = buf[frame_size:]


def load_cuda(bundle, name: str, device: int = 0):
    """GPU 显存直解（可选依赖 cupy；无 GPU 时抛 ImportError）。

    明文只经过 CPU 内存的 bytes 中转（C 解锁→cupy.array），不落盘。
    """
    import cupy as cp
    with cp.cuda.Device(device):
        return cp.array(bundle.read(name))
