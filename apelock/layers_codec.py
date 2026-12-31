# -*- coding: utf-8 -*-
"""v1.11.57 P1-2：层表（layers）编码。

复盘报告 P1-2 指出：存根里的 ``layers`` 目前是明文 ``repr`` 元组
（``("prf", b"\\x..", b"\\x..", b"\\x..")``），静态 AST 解析可直接读出
每层的 masked_key / nonce / tag。把层表序列化成一个二进制块，再用每次
构建随机的 32B 掩码 XOR + hex 写入存根，可让「读源码拿层参数」不再
是看一眼就完成的事。

边界（诚实声明）：这不是密码学保护。掩码与数据都在存根里，读懂格式
后仍可还原；它只抬高静态分析成本，与 ``--rt c`` / 外部密钥 / 授权
信封叠加使用才有意义。真正让攻击者「拿到 layers 也解不开」的是盐/
外密钥不在同一处（P0-1），不是本模块。

格式（与 Python 解码器严格对偶）::

    blob[0]            = 层数 N
    每层:
      mode             = 1B（0=prf, 1=aes）
      len(masked_key)  = 1B
      masked_key       = len B
      len(nonce)       = 1B
      nonce            = len B
      len(tag)         = 1B（0 表示 None）
      tag              = len B

所有多字节长度均 < 256（masked_key=32、nonce=12/16、tag=32）。
"""

_MASK_LEN = 32
_MAX_LAYERS = 255


def encode_layers(layers, rng):
    """把 layers 编码成 ``(blob_hex, key_hex)``。

    ``rng`` 需提供 ``randrange(256)``（构建端使用传入的 random.Random，
    以保证可复现；调用方不要用全局 random）。
    """
    if len(layers) > _MAX_LAYERS:
        raise ValueError("layers 数量超过 255，无法编码")
    out = bytearray([len(layers)])
    for mode, masked_key, nonce, tag in layers:
        if mode not in ("prf", "aes"):
            raise ValueError("未知 layer mode: %r" % (mode,))
        if len(masked_key) > 255 or len(nonce) > 255:
            raise ValueError("layer 字段过长")
        out.append(1 if mode == "aes" else 0)
        out.append(len(masked_key))
        out += masked_key
        out.append(len(nonce))
        out += nonce
        if tag is None:
            out.append(0)
        else:
            if len(tag) > 255:
                raise ValueError("layer tag 过长")
            out.append(len(tag))
            out += tag
    key = bytes(rng.randrange(256) for _ in range(_MASK_LEN))
    blob = bytes(b ^ key[i % _MASK_LEN] for i, b in enumerate(out))
    return blob.hex(), key.hex()


def decode_layers(blob_hex: str, key_hex: str):
    """参考解码器（测试/构建端自检用）；与 :func:`decoder_source` 对偶。"""
    blob = bytes.fromhex(blob_hex)
    key = bytes.fromhex(key_hex)
    blob = bytes(b ^ key[i % _MASK_LEN] for i, b in enumerate(blob))
    out = []
    p = 1
    for _ in range(blob[0]):
        mode = "aes" if blob[p] else "prf"
        p += 1
        n = blob[p]; p += 1
        masked_key = blob[p:p + n]; p += n
        n = blob[p]; p += 1
        nonce = blob[p:p + n]; p += n
        n = blob[p]; p += 1
        tag = blob[p:p + n] if n else None
        p += n
        out.append((mode, masked_key, nonce, tag))
    return out


def encode_mask(mask, key_hex: str) -> str:
    """用层表同一把 32B 掩码 XOR ``mask``（C 存根的 ``mask`` 字段）。"""
    key = bytes.fromhex(key_hex)
    return bytes(b ^ key[i % _MASK_LEN]
                 for i, b in enumerate(mask)).hex()


def xor_decoder_source(fn: str) -> str:
    """生成单字段 XOR 解码函数源码（与 :func:`encode_mask` 对偶）。"""
    return (
        f"def {fn}(_h, _k):\n"
        f"    _k = bytes.fromhex(_k)\n"
        f"    return bytes(_x ^ _k[_i % {_MASK_LEN}] "
        f"for _i, _x in enumerate(bytes.fromhex(_h)))\n"
    )


def decoder_source(fn: str) -> str:
    """生成运行端解码函数源码（Python 3，无额外 import）。

    ``fn`` 应为随机名（与存根其他符号一致，降低可读性）。
    """
    return (
        f"def {fn}(_h, _k):\n"
        f"    _b = bytes.fromhex(_h)\n"
        f"    _k = bytes.fromhex(_k)\n"
        f"    _b = bytes(_x ^ _k[_i % {_MASK_LEN}] "
        f"for _i, _x in enumerate(_b))\n"
        f"    _o = []\n"
        f"    _p = 1\n"
        f"    for _ in range(_b[0]):\n"
        f"        _m = 'aes' if _b[_p] else 'prf'\n"
        f"        _p += 1\n"
        f"        _n = _b[_p]; _p += 1\n"
        f"        _mk = _b[_p:_p + _n]; _p += _n\n"
        f"        _n = _b[_p]; _p += 1\n"
        f"        _nc = _b[_p:_p + _n]; _p += _n\n"
        f"        _n = _b[_p]; _p += 1\n"
        f"        _tg = _b[_p:_p + _n] if _n else None\n"
        f"        _p += _n\n"
        f"        _o.append((_m, _mk, _nc, _tg))\n"
        f"    return _o\n"
    )
