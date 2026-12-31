# v0.9 VMC 自定义虚拟机 · 设计稿（2026-10-23）

## 定位
对 AI 泛化最硬的对抗层：函数体翻译为**随机化自定义 ISA**，明文 CPython 字节码不存在。
dis/uncompyle6/pycdc 全部失效（无 CPython opcode 语义锚点）；AI 无预训练语料，须先逆向
per-build 随机置换表 + 解释器本身，且每构建 ISA 不同 → 攻击无法批量复用。
函数体替换为自定义 VM 码，无需编译器。

## 架构（"编码栈机"——CPython 字节码透明重编码）
```
构建端:
  白名单函数 co_code (dis.get_instructions)
  → 逐指令: opcode → perm_build[opcode]（per-build 随机置换）
           → arg 重编码: 索引类（consts/varnames/names）过随机置换表；
             跳转 → 绝对槽索引重算；纯语义 arg（BINARY_OP 子码等）原样保留
  → 定长槽编码 [op:2B][arg:4B] = 6B/槽
  → VM 码整块 PRF 加密（复用 dyn 条目通道, kind="vm"）
运行端:
  _apUnlock 解出 vm_bytes + meta（置换逆表/常量池/名字池/槽表 全部随条目加密）
  → _apVMRun: Python 栈机循环（3.12 dis 语义），RETURN_VALUE 出栈
```

## 多态
* opcode 置换表 per-build 随机（rng）→ 同函数两次构建 VM 码完全不同
* consts/names/varnames 索引置换 per-function 随机
* 置换表随外层载荷加密，不落产物明文

## 白名单 v0.9.1（不满足 → 回退 dyn marshal 条目）
1. dynenc 现有筛选（模块级/无装饰器/无生成器/常量默认值/无闭包）
2. **新增**：try/except/finally 允许（v1.12 H3：异常表 unwind 仿真；C 端
   暂不支持——含异常表的函数强制 target=py）
3. **新增**：opcode 全集 ⊆ VM 支持集（保守枚举，见下）
4. 支持集：LOAD_CONST/LOAD_FAST/STORE_FAST/LOAD_GLOBAL/STORE_GLOBAL/
   LOAD_ATTR/STORE_ATTR/DELETE_ATTR/LOAD_METHOD/CALL(3.11+ PRECALL)/
   BINARY_OP/BINARY_SUBSCR/STORE_SUBSCR/COMPARE_OP/IS_OP/CONTAINS_OP/
   POP_JUMP_IF_FALSE/TRUE/NONE_OR_JUMP/JUMP_FORWARD/BACKWARD/JUMP_ABSOLUTE/
   RETURN_VALUE/RETURN_CONST/UNARY_NEGATIVE/NOT/POP_TOP/SWAP/COPY/
   BUILD_LIST/TUPLE/MAP/SLICE/SETUP_ANNOTATIONS/GET_ITER/FOR_ITER(容器版)/
   LIST_APPEND/MAP_ADD/SET_ADD/DUP_TOP 等（构建端实测裁剪）

## 诚实边界
* Python 层解释器性能 ~50-100×（仅关键函数白名单启用；C 化 v0.9-2 达 ~5-10×）
* VM 是"提高成本"不是"不可逆"：拿到 ISA+置换表可逆
* 异常表 v1 已模拟（3.11-3.14 差分通过；bare except 不捕获
  SystemExit/KeyboardInterrupt、traceback 行号不精确是诚实边界）；
  **args/kwargs 透传同 dyn**
* VM 码绑定构建端同小版本（与 marshal 条目一致）

## 验收
1. 语义：算术/分支/循环/属性/容器/跨函数调用 与 --strings --flatten --rft 协同
2. 多态：同函数两次构建 VM 码逐字节不同
3. 攻击视角：产物中无 CPython 字节码可被 dis 识别；pycdc/uncompyle6 对 VM 条目无输出
4. 回退：with/async/except* 等支持集外指令自动落 dyn marshal 条目，行为不变
