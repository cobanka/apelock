# ApeLock 构建函数级 profile（P5，v1.11.81）

## 用法

```bash
# 全局参数必须放在子命令前；关闭时不安装任何 hook（零开销）
apelock --profile build_profile.json pack app.py -o dist/

# 本地 WebUI 读取：填入 profile JSON 路径 → 「📊 读取」
apelock webui --port 8686
```

JSON 只含：`tool`、`kind`、`format`、时间、总耗时、每个函数的
**全名 / 调用次数 / 累计耗时 / 最大耗时**，以及一段范围边界说明。
不含参数、返回值、源码、许可证字段；不经任何网络通道上报。

## 范围（必须随数据一起引用）

这是 **ApeLock 构建进程自身**的函数级视图，**不是被保护代码的函数级
profile**，也不参与授权判定。原因见 `docs/DS_JAVA_SPIKE.md` §4：给被保护
代码插桩会触发加载器 `sys.getprofile()` 反调试检查，属于保护语义退化。
外部工具（Nuitka / javac / 链接器）的耗时仍由 apebox `--trace` 阶段视图
展示；两者在 WebUI 并排呈现，不混为一个口径。

## 开销基准

```bash
python benchmarks/build_profile_bench.py --gate
python benchmarks/build_profile_bench.py --pure-python
```

| 场景 | 实测（本机 3 次中位数） | 结论 |
|---|---|---|
| 代表性构建（含 6 次外部子进程） | off ≈ 3.06 s / on ≈ 3.21 s（+4.8%） | 通过 <15% |
| 纯 Python 密集 AST 变换（worst case） | off ≈ 0.04 s / on ≈ 0.27 s（+568%） | 不建议开启 |

`sys.setprofile` 对每个 Python 函数调用都会触发 hook，纯 Python 腿无法做到
15% 以内；这是工具自身测量的诚实数据，不把 worst case 藏掉。关闭路径
没有任何 hook，开销为 0。
