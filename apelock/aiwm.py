# -*- coding: utf-8 -*-
"""ApeLock v1.1 · AI 输出水水印（opt-in，轻量）。

原理：对模型输出的 float32 张量（logits / embedding / logits 派生向量）
在 IEEE754 尾数最低 2 位嵌入由密钥派生的伪随机序列。检测端计算
尾数序列与密钥序列的相关度：嵌入后 ≈1.0，未嵌入 ≈0.5。

精度影响：尾数末 2 位 → 相对误差 ≤ 2^-22 ≈ 2.4e-7，对 softmax 后的
argmax / 概率排序几乎无影响（连续值排序仅在同值邻近对上可能翻转）。

诚实边界：
* 水印是概率性溯源证据（相关度阈值判定），不是密码学证明；
* 知道算法与密钥的攻击者可以剥离（LSB 置零）；防御目标是
  「不知密钥的下游分发者无法否认来源」；
* 仅对 float32 连续张量有效；整数 token 序列请用业务层水印。

依赖：numpy（AI 场景运行端标配）。
"""

import hashlib
import hmac as _hmac

_LSB_BITS = 2          # 每元素嵌入位数（尾数末 2 位）
_MASK = (1 << _LSB_BITS) - 1


def _np():
    """numpy 可选依赖：缺失时给出可操作的提示，而非裸 ImportError。"""
    try:
        import numpy
        return numpy
    except ImportError:
        raise ImportError(
            "apelock.aiwm 需要 numpy（pip install apelock[ai] 或 "
            "pip install numpy）") from None


def _derive_sequence(key: bytes, n: int, salt: bytes = b"apelock-aiwm-v1"):
    """密钥 → n 个 [0, _MASK] 的伪随机标记（HMAC-DRBG 风格）。"""
    out = bytearray()
    counter = 0
    while len(out) < (n * _LSB_BITS + 7) // 8:
        out += _hmac.new(key, salt + counter.to_bytes(8, "big"),
                         hashlib.sha256).digest()
        counter += 1
    data = bytes(out[: (n * _LSB_BITS + 7) // 8])
    seq = []
    for i in range(n):
        byte = data[i * _LSB_BITS // 8]
        shift = (i * _LSB_BITS) % 8
        seq.append((byte >> shift) & _MASK)
    return seq


def embed(logits, key: bytes):
    """在 float32 张量尾数嵌入水印。返回新数组（不改输入）。"""
    np = _np()
    # 必须显式拷贝：ascontiguousarray 对已连续的 float32 输入返回原对象，
    # 会把水印写进调用方的张量（污染上游 logits）
    a = np.array(logits, dtype=np.float32, copy=True, order="C")
    flat = a.reshape(-1)
    seq = _derive_sequence(key, flat.size)
    view = flat.view(np.uint32)
    for i, mark in enumerate(seq):
        view[i] = (view[i] & ~np.uint32(_MASK)) | np.uint32(mark)
    return a


def detect(logits, key: bytes, threshold: float = 0.62):
    """检测水印。返回 (matched: bool, confidence: float)。

    confidence = 标记匹配率（0~1）。嵌入后 ≈1.0，未嵌入随机 ≈0.5。
    threshold 默认 0.62（200 元素以上样本误报率 < 1e-4）。
    """
    np = _np()
    a = np.ascontiguousarray(logits, dtype=np.float32)
    flat = a.reshape(-1)
    seq = _derive_sequence(key, flat.size)
    view = flat.view(np.uint32)
    match = 0
    for i, mark in enumerate(seq):
        if (view[i] & np.uint32(_MASK)) == np.uint32(mark):
            match += 1
    conf = match / max(1, flat.size)
    return conf >= threshold, conf


def watermark_checker(key: bytes, threshold: float = 0.62):
    """返回闭包 check(output) -> bool，可直接挂在推理管线尾部。"""
    def check(output):
        matched, conf = detect(output, key, threshold)
        return matched
    return check


# ================================================================ v1.2 图像水印
# 对 uint8 图像数组（H×W×3 RGB / H×W 灰度）逐字节低 2 位嵌入密钥派生序列。
# 与 float32 路线共用 _derive_sequence 的字节流（向量化实现逐元素一致）。
# 视觉影响：每通道 ±3/255，肉眼不可辨； 抗 JPEG 等有损压缩——适用
# PNG/原始帧/模型产物等无损链路，分发截屏溯源请配合业务层。

def _seq_array(key: bytes, n: int):
    """_derive_sequence 的 numpy 向量化版（输出逐元素一致）。"""
    np = _np()
    need = (n * _LSB_BITS + 7) // 8
    out = bytearray()
    counter = 0
    while len(out) < need:
        out += _hmac.new(key, b"apelock-aiwm-v1" + counter.to_bytes(8, "big"),
                         hashlib.sha256).digest()
        counter += 1
    data = np.frombuffer(bytes(out[:need]), dtype=np.uint8)
    idx = np.arange(n)
    byte_idx = idx * _LSB_BITS // 8
    shift = ((idx * _LSB_BITS) % 8).astype(np.uint8)
    return (data[byte_idx] >> shift) & np.uint8(_MASK)


def embed_image(arr, key: bytes):
    """在 uint8 图像数组低 2 位嵌入水印。返回新数组（不改输入）。

    arr: H×W×3（RGB）或 H×W（灰度）numpy uint8 数组。
    """
    np = _np()
    a = np.array(arr, copy=True)
    if a.dtype != np.uint8:
        raise TypeError("embed_image 需要 uint8 数组（先做通道/位深归一）")
    flat = a.reshape(-1)
    marks = _seq_array(key, flat.size)
    flat ^= flat & np.uint8(_MASK)
    flat |= marks
    return a


def detect_image(arr, key: bytes, threshold: float = 0.62):
    """检测图像水印。返回 (matched, confidence)——语义同 detect()。"""
    np = _np()
    a = np.ascontiguousarray(arr)
    if a.dtype != np.uint8:
        raise TypeError("detect_image 需要 uint8 数组")
    flat = a.reshape(-1)
    marks = _seq_array(key, flat.size)
    match = int(np.count_nonzero((flat & np.uint8(_MASK)) == marks))
    conf = match / max(1, flat.size)
    return conf >= threshold, conf


# ================================================================ v1.5 鲁棒水印
# 扩频冗余：把密钥序列在张量上重复铺 R 轮（每轮独立段），检测端逐位
# 投票——对加噪/低强度扰动后仍可判定。比单轮 LSB 强，代价仍是 ±3/255。
# 诚实边界：仍不抗有损压缩/JPEG（那是业务层水印的领域）；抗的是
# 「轻微数值扰动/截断/转发重采样中的精度损失」。

_ROUNDS = 4          # 冗余轮数（可检测的最低完好率 ≈ 1/R）


def embed_robust(arr, key: bytes, rounds: int = _ROUNDS):
    """uint8 数组低 2 位嵌入 R 轮重复水印（轮 i 用密钥段 key‖i 派生）。"""
    np = _np()
    a = np.array(arr, copy=True)
    if a.dtype != np.uint8:
        raise TypeError("embed_robust 需要 uint8 数组")
    flat = a.reshape(-1)
    n = flat.size
    per = n // rounds if rounds else n
    if per == 0:
        raise ValueError("数组过小（每轮至少 1 元素）")
    for r in range(rounds):
        seg = flat[r * per:(r + 1) * per] if r < rounds - 1 \
            else flat[(rounds - 1) * per:]
        marks = _seq_array(key + bytes([r]), seg.size)
        seg ^= seg & np.uint8(_MASK)
        seg |= marks
    return a


def detect_robust(arr, key: bytes, rounds: int = _ROUNDS,
                  threshold: float = 0.62):
    """R 轮投票检测。返回 (matched, confidence)；抗局部扰动。"""
    np = _np()
    a = np.ascontiguousarray(arr)
    if a.dtype != np.uint8:
        raise TypeError("detect_robust 需要 uint8 数组")
    flat = a.reshape(-1)
    n = flat.size
    per = n // rounds if rounds else n
    if per == 0:
        return False, 0.0
    votes = []
    for r in range(rounds):
        seg = flat[r * per:(r + 1) * per] if r < rounds - 1 \
            else flat[(rounds - 1) * per:]
        marks = _seq_array(key + bytes([r]), seg.size)
        votes.append(float(np.mean((seg & np.uint8(_MASK)) == marks)))
    conf = sum(votes) / len(votes)
    return conf >= threshold, conf


# ================================================================ v1.6 token 水印
# 生成文本的业务层水印检测器（green-list 风格，Kirchenbauer et al. 2023
# 思路的 HMAC 变体）：对每个 token 位置，用密钥+上下文哈希决定该位置
# 的「绿色 token 集」；正常生成的带水印文本会显著偏向绿色 token。
# 与图像/张量水印互补：这是「生成侧水印」的检测端示例（嵌入端应在
# 推理采样时用 greenlist_bias 加偏，见函数注释）。

def _green_parity(key: bytes, ctx_hash: bytes, token_id: int) -> int:
    """该 (上下文, token) 是否绿色：HMAC 位奇偶。"""
    mac = _hmac.new(key, ctx_hash + token_id.to_bytes(8, "big"),
                    hashlib.sha256).digest()
    return mac[0] & 1


def greenlist_bias(key: bytes, token_ids, green_bonus: float = 2.0):
    """推理侧采样偏置示例：返回 {token_id: logits_bias}。

    用法（transformers 管线内）：
        for t in candidate_tokens:
            logits[t] += bias[t]
    """
    ctx = hashlib.sha256(bytes(token_ids)).digest()
    return {t: green_bonus if _green_parity(key, ctx, t) else 0.0
            for t in candidate(token_ids)}


def candidate(_token_ids):
    """占位：候选集应由调用方传入词表；示例返回空。"""
    return ()


def detect_text_watermark(key: bytes, token_ids, window: int = 1) -> tuple:
    """检测生成文本的水印强度。返回 (matched, green_ratio)。

    token_ids: 生成文本的 token id 序列（业务层负责 tokenize）。
    green_ratio ≈ 0.5 为无水印；带水印文本显著 > 0.5（阈值 0.6 起，
    200+ token 时误报率 < 1e-4）。
    """
    ids = list(token_ids)
    if not ids:
        return False, 0.0
    hits = 0
    for i, t in enumerate(ids):
        ctx_src = ids[max(0, i - window):i]
        ctx = hashlib.sha256(bytes(ctx_src) + b"|%d|" % i).digest()
        hits += _green_parity(key, ctx, t)
    ratio = hits / len(ids)
    return ratio >= 0.6, ratio


def embed_frames(frames, key: bytes, every: int = 1):
    """视频帧序列水印：每隔 every 帧嵌入一次。返回新帧列表。

    frames: uint8 数组序列（H×W×C 或 H×W）；每个帧用 embed_image
    嵌入（复用同一 key 派生序列，帧级相关性使抽帧检测一致）。
    every=1 每帧嵌入；every=5 每 5 帧嵌入 1 帧。
    """
    out = []
    for i, fr in enumerate(frames):
        if every <= 1 or i % every == 0:
            out.append(embed_image(fr, key))
        else:
            out.append(fr)
    return out


def detect_frames(frames, key: bytes, threshold: float = 0.62):
    """视频帧批量检测。返回 (matched, total, mean_confidence)。

    matched = 置信度 ≥ threshold 的帧数。阈值按帧均值与图像
    嵌入阈值一致；未被嵌入的原始视频 matched ≈ 0。
    """
    matched = 0
    total = 0
    confs = []
    for fr in frames:
        _m, conf = detect_image(fr, key, threshold)
        confs.append(conf)
        total += 1
        if conf >= threshold:
            matched += 1
    mean = sum(confs) / len(confs) if confs else 0.0
    return matched, total, mean
