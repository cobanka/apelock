# ApeLock 基准（P2）

基准脚本只测量 **构建耗时、产物启动耗时、产物大小**，不测量安全强度。
混淆强度不能用“跑分”证明；这里用于发现性能回归和给用户量级参考。

## 运行

```bat
python benchmarks/benchmark.py
python benchmarks/benchmark.py --quick
python benchmarks/benchmark.py --json
```

默认：每个场景构建 7 次取中位数，产物运行 5 次取中位数。
`--quick` 改为 3 次构建 / 3 次运行。

## 场景

| 场景 | 选项 |
|---|---|
| baseline | 不混淆 |
| strings | `--strings` |
| strings+rename | `--strings --rename` |
| strings+flatten | `--strings --flatten` |
| strings+flatten+assert | `--strings --flatten --assert-call` |

## 示例（Windows x64 / Python 3.9.13）

以下是一次本机样本，数值会随 CPU、磁盘、杀毒软件和 Python 版本变化：

```text
ApeLock benchmark  Python 3.9.13  builds=7 runs=5
case                        build(ms)    run(ms)      size(B)
--------------------------------------------------------------
baseline                         0.00     116.60          463
strings                          2.37     146.31         5335
strings+rename                   3.63     148.26         5371
strings+flatten                  3.17     139.17         5582
strings+flatten+assert          10.18     138.52         7921
```

（一次 Windows x64 / Python 3.9.13 本机样本；请以实际输出为准。）

### v1.11.19 `--obf-mode arith`（实测样本，同机同源码）

| 档 | 产物体积 | 构建耗时 | 运行耗时（20 万次整数运算循环，best-of-5） |
|---|---|---|---|
| default | 3,887 B | 1.13 s | 0.128 s |
| arith | 4,378 B（+13%） | 1.06 s | 0.168 s（1.31×） |

解读：体积 +13%（编码表 + 索引调用），运行时 1.31×（每常量一次函数
调用还原）；构建端无额外开销。收益 = marshal/co_consts 不再出现明文
整数常量（`12345`、`7` 等以 `(a, b, op)` 编码表 + 索引形式存在）。
诚实边界见 apelock/arith.py 模块 docstring（AST 层实现，不改控制流、
不提供抗动态分析保证；`is` 上下文整值全模块排除）。

## 解读

- `run_ms` 包含 Python 解释器启动，所以小脚本的绝对值主要反映启动开销。
- `--flatten` 会增加构建时间和产物体积；函数越复杂，收益/成本比越需要实测。
- `--assert-call` 会在函数入口增加令牌检查，适合关键函数，不建议无差别全量开启。
- C 运行时（`--rt c`）的构建/启动开销不在这个脚本里；它需要先 `build-runtime`，且与解释器 ABI 绑定。
