# ApeLock 反破解加固说明 v1.11.57（P1-2 层表编码）

> 承接 v1.11.54（盐多分享）与 v1.11.56（wrap 纳入签名 / FP 覆盖默认关闭）。
> 本轮只做 **P1-2：抬高静态分析门槛**，并把 C 路径的验收真正跑通。

---

## 一、问题（复盘报告 P1-2 / 问题 6）

旧存根把层表直接写成明文元组：

```python
layers = (
    ('prf', b'\x..' * 32, b'\x..' * 16, b'\x..' * 32),
)
```

攻击者用 AST / 正则即可直接拿到每层的 `masked_key` / `nonce` / `tag`，
配合盐扫描（v1.11.54 已废）和明文 tag oracle（v1.11.56 未根治）离线解密。
报告明确说这一条是「weakened 但有用」：它不改变密码学边界，只抬高门槛。

## 二、实现

### 1. 新增层表编解码模块

`apelock/layers_codec.py`：

- `encode_layers(layers, rng)`：把层表序列化为紧凑二进制块
  （`层数 + [mode, len, masked_key, len, nonce, len, tag]…`），
  再用**每次构建随机生成的 32B 掩码** XOR，最后 hex 编码。
- `decode_layers(blob_hex, key_hex)`：参考解码器（测试/构建端自检）。
- `decoder_source(fn)`：生成运行端解码函数源码（无额外 import，
  函数名由调用方传入随机名）。
- `encode_mask(mask, key_hex)` / `xor_decoder_source(fn)`：用同一把
  32B 掩码把 C 存根的 `mask` 字段也编码（不再出现明文 32B）。

### 2. Python 加载器

`apelock/packer.py:134` `_layers_literal()` 改为返回
`<随机名>('<blob_hex>', '<key_hex>')`；`packer.py:1307-1308` 生成随机
解码函数名与源码，`packer.py:1320`（单层）与 `packer.py:1409`
（`raw_payload` 两层的外层）都走同一编码路径。

### 3. C 存根

`apelock/rt.py:841-848` 用 `encode_layers()` 生成编码层表，并用同一把
XOR 掩码编码 `mask` 字段；`rt.py:551` 在 `cfg = {...}` 之前插入
`{layers_dec}` 解码函数，C 运行时收到的仍是解码后的标准元组/字节
（C 端无需改动）。

### 4. 兼容性

- 编码只影响**生成文本的表示**，运行端解码后与旧格式逐字段一致；
  旧产物/旧运行时不受影响。
- 加载器自哈希基线仍按「行首锚定整行替换」工作：层表赋值仍是单行，
  `packer.py:1369` 的 `_sub_line` 与自校验正则不受影响。
- `layers` 为空时编码为 `b'\x00'`，解码为 `[]`。

## 三、边界（诚实声明）

掩码与编码数据都在存根里，读懂 `layers_codec` 格式后仍可还原层参数。
本项**不是**密码学保护，也不会让「拿到 layers」变成「解不开」；真正
让攻击者拿不到密钥的是 P0-1（外部密钥/短期票据）与 P3（服务端下沉）。
本项的价值是：AST 一眼可读 → 需要理解并实现一个解码器。

## 四、C 路径验收（本轮补做）

本机此前因 `apelock_runtime/*.pyd` 与 `.sig` 不匹配、且 PATH 无编译器，
C 路径 e2e 一直无法验收。本轮确认本机存在 VS 2022 Build Tools 与
uv 的 CPython 3.11，已用 `rt.build_runtime()` 重建 cp311 运行时并完成：

| 验收项 | 结果 |
|---|---|
| 新运行时二进制中是否存在等于真盐的连续 32B 窗口 | **0 命中**（多分享盐生效） |
| `--lic-wrap` 正确许可证启动 | 通过，输出 `WRAP47-OK` |
| 篡改 `.lic` 的 `wrap=` 值 | 拒绝，exit 3（签名无效） |
| 删除 `wrap_sig=1` 降级 | 拒绝，exit 3（签名无效） |
| 篡改存根 `payload` | 拒绝，exit 9（存根自完整性） |
| 普通 `--rt c` 产物运行 | 通过，输出 `E2E57-OK` |

> 注：仓库内 `apelock_runtime/apelockrt.cp311-win_amd64.pyd` 仍是旧构建，
> 与现有 `.sig` 不匹配；上述验收使用临时目录中的新构建，未覆盖仓库二进制。

可复跑：

```bash
# 用当前解释器重建运行时并跑全部验收（需要本机编译器 + cryptography）
python scripts/accept_c_runtime_round47.py

# 或复用已构建运行时
python scripts/accept_c_runtime_round47.py --rt-dir apelock_runtime
```

## 五、回归

```bash
python -m pytest tests/test_v1157_layers_encoding.py -q          # 7 passed
python -m pytest tests/test_v1156_round47_hardening.py \
  tests/test_v1154_antihack_hardening.py tests/test_v1128_hardening.py \
  tests/test_v1129_selfbind.py tests/test_v1133_security_followup.py \
  tests/test_v1134_security.py tests/test_v070.py tests/test_v112.py \
  tests/test_v1155_round46_hardening.py -q
# 126 passed, 4 skipped, 2 failed（均为既有运行时签名不匹配，与本次改动无关）
```

新增测试 `tests/test_v1157_layers_encoding.py` 锁定：

1. prf / aes-None-tag 编解码严格对偶；
2. 生成的解码函数与参考实现一致；
3. Python 加载器不再出现明文层表且可运行；
4. C 存根不再出现明文层表/明文 mask 且可编译；
5. 未知 mode 被拒绝。
