# v1.1 跨平台矩阵 · Windows 端操作指引

## 前置（Windows 真机，一次性）
1. Python 3.9 x64（与生产一致）+ MSVC VS2022（14.44+）
2. `pip install cryptography`（pack 端需要）

## 构建流程（Windows 侧）
```
python -m apelock build-runtime --salt <salt.bin 路径> -d apelock_runtime_win
python -m apelock pack app.py -o app_locked.py --rt c --salt <salt.bin>
```
产物：`apelockrt.cp39-win_amd64.pyd`（与 Linux 的 .so 后缀互不干扰）。

## 跨平台合并（单目录多平台共存）
把各平台 build-runtime 产出的 `apelockrt.*` 文件复制进**同一个** `apelock_runtime/`：
```
apelock_runtime/
├── __init__.py
├── salt.bin                          # 各平台必须同一盐
├── apelockrt.cp39-win_amd64.pyd      # Windows 3.9（真机出）
├── apelockrt.cpython-312-x86_64-linux-gnu.so   # Linux 3.12（云出）
└── （可再加 mac darwin.so 等）
```
CPython 按「平台 + ABI」自动选对 .so/.pyd——**单目录全平台分发**（已验证：
Linux 解释器在含假 .pyd/.darwin 文件的目录里正常加载自己的 .so）。

## merge 全矩阵（版本 × 平台）
```
apelock merge py39_win py312_linux -o merged --launcher
# apelock_runtime（合并后多平台）放 merged/ 根；pyXY 目录放对应版本产物
```

## MSVC 兼容性（v1.1 审查结论）
- Ed25519 的 128 位算术走 `_umul128/_addcarry_u64` 内建（`_MSC_VER && _M_X64` 分支），
  非 x64 自动落 32 位半字路径——**无需修改源码**
- build_runtime 的 setup.py 已设 `/std:c17 /utf-8`（中文注释/字面量在 GBK 代码页安全）
- v1.1 已清理全部 -Wall/-Wextra 可见死代码；剩余 5 个警告为预留常量/函数（无害）
- C-VM（rt_vm_exec）为纯 C17：PyObject 栈机 + switch，无平台专属调用

## 注意
- Windows 侧 pack 前先跑一次 build-runtime 冒烟（确认 vm_exec 在导出列表）
- Linux/Windows 产物各自 pack 后用 merge 合并时，同盐是硬前提
