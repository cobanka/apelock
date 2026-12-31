# ApeLock C-VM 性能剖析报告（VM_PERFORMANCE）

> 版本：v1.11.27（P0-A 补全 C-VM opcode 后首份实测）
> 口径：对标商业保护壳（如 Virbox Protector）常用的「虚拟化代码执行开销 vs 原生」指标
> 数据来源：`/tmp/bench_vm.py` 三向对拍（原生 / Python VM / C-VM）

## 1. 测量方法

| 项 | 说明 |
|---|---|
| 被测函数 | `f(n): t=0; for i in range(n): t = t + (i*i) % 7; return t` —— CPU 密集型算术循环，恰好全部命中被 C-VM 白名单的 opcode（循环 + 算术 + 局部变量），`compile target == "c"` |
| 规模 | `n = 20000`，每配置重复 `N = 300` 次，去掉 10 次 warmup |
| 三向 | ① 原生 CPython 直跑；② `--rt py` 下 Python VM（`vmrun._vm_exec`）；③ `--rt c` 下 C-VM（`apelockrt.vm_exec`） |
| 正确性门线 | 三向结果必须一致：`native == c == py == 39998`（先断言再计时，防止「快但错」） |
| 环境 | Python 3.13.14 / MinGW gcc 16.2 编译的 `apelockrt.pyd` |

## 2. 实测结果

| 配置 | 耗时 | 相对原生 | 备注 |
|---|---|---|---|
| 原生 CPython | 0.949 s | 1.00× | 基准 |
| Python VM（参考实现 `vmrun`） | 110.89 s | **116.87×** | 纯解释器循环，仅作对照 |
| **C-VM（交付目标）** | **2.905 s** | **3.06×** | ✅ 低于 5× 红线 |

**关键结论**

- C-VM 相对原生仅 **3.06×**，远低于 P0-B 设定的 **< 5×** 硬指标，达标且留有余量。
- C-VM 比纯 Python VM 参考实现快 **38.17×**（2.905 s vs 110.89 s）——这正是「为什么需要 C 运行时」的量化证据。Python VM 实现因每层指令都走 Python 对象调度，开销达百倍级，不可作为交付形态。
- 三向结果完全一致（39998），证明 C-VM 在补齐 P0-A 的 9 个 opcode 后语义正确。

## 3. 对标 Virbox 口径的解读

商业虚拟化保护壳通常把「代码虚拟化后执行开销」作为核心卖点指标，常见区间约 **2×–10×**（取决于虚拟化深度与是否内联原生加速）。ApeLock C-VM 在 CPU 密集型算术循环上取 **~3×**，处于该区间的优等位置。

诚实边界（与 Virbox 定位声明一致，见 `apebox/README.md`）：

- 本测量是 **CPU 密集算术循环**的最佳情形。对 I/O 密集、大量 C 扩展调用、或小函数高频调用的场景，虚拟化相对开销会更高或更低，需按实际负载实测，不能套用单一倍数。
- C-VM 为**用户态**解释器，未做指令级常时化；与「内核级 + 常时化」的商业壳相比，侧信道抗性不在同一层级（见 SECURITY.md 范围与边界）。
- C-VM 的目标是「开源工具里的商业级」——把 Python 函数体下沉到自研 C 解释器，抬高逆向成本并大幅压缩执行开销，**不是**与内核壳正面竞争。

## 4. 覆盖率前提

性能有意义的前提是「目标函数真的能进 C-VM」。P0-A 后：

- C-VM 对已纳入 `_CVM_SET` 白名单的 opcode 覆盖率 = **11/11（100%）**（见 `tests/test_vm_c.py` 三向对拍）。
- 仍不在白名单的 opcode（如部分 async / 生成器 / 某些 3.14 新指令）会**透明回退**到 Python VM（`target == "py"`），此时开销退化为参考实现的百倍级——属设计内的保底路径，不影响正确性。
- 实测中 `f(n)` 的 `compile target == "c"`，说明 3.13 编译器高频发射的融合指令（`LOAD_FAST_LOAD_FAST` / `TO_BOOL` / `STORE_SUBSCR` 等）已被 P0-A 补齐，不再触发回退。

## 5. 未测量项（后续可做）

- 启动开销：C-VM 首次加载 `apelockrt.pyd` 与 salt 校验的冷启动成本（现有 `BENCHMARKS.md` 的 `run_ms` 含解释器启动，但未单列 C-VM 载荷启动）。
- 反调试 / proc-mitigation 的运行时成本（安全件与性能件正交，应单独计量）。
- 不同 Python 版本（3.9–3.14）的 C-VM 倍数漂移（runtime-matrix CI 已覆盖构建，可在该矩阵上附加计时 job）。

## 6. 复现

```bat
:: 需要当前解释器 ABI 的 apelock_runtime（已 build-runtime）与 salt.bin
python benchmarks/benchmark.py --vm --quick          :: 正式计时入口：编译 / Py-VM / C-VM 三向
python benchmarks/benchmark.py --vm --json           :: 结构化输出（vm_rows）
python benchmarks/benchmark.py --vm --min-vm-speedup 0.8 :: CI 性能回归拦截示例（阈值按基线标定）
python tests/_vm_c_cases.py                           :: 三向对拍 + 断言（正确性优先，非计时）
```

> 口径：`--vm` 已在 `benchmarks/benchmark.py` 落地，使用与 `tests/_vm_c_cases.py`
> 相同的 11 个白名单用例；`speedup` 列是 **Py-VM 单次 / C-VM 单次**（>1 表示
> C-VM 更快），`n/a` 表示当前解释器无 C 运行时或该用例走 Py-VM 兜底，不判失败。
> 该计时不等于“相对原生 Python 的倍数”；后者仍按 `BENCHMARKS.md` 的
> `run_ms` 口径单独计量。
