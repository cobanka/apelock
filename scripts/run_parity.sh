#!/usr/bin/env bash
# 跨平台 apebox ↔ apelock 机器指纹差分一键验证（Linux / macOS）
#
# 用法：
#   bash scripts/run_parity.sh
#
# 等价于：
#   python -m pip install cryptography
#   cd apebox && cargo build --release && cd ..
#   python apebox/tools/parity_test.py
#
# 期望输出：🎉 apebox ↔ apelock 全部差分通过
# 若指纹不一致，脚本会自动打印 system/hostname/arch/mac 组件对照，按
# docs/PARITY_CROSS_OS.md 定位分歧字段。

set -euo pipefail

# 定位仓库根（scripts/ 的上一级）
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo "[1/3] 安装 cryptography ..."
python3 -m pip install --quiet cryptography 2>/dev/null || \
python  -m pip install --quiet cryptography 2>/dev/null || \
pip    install --quiet cryptography

echo "[2/3] 编译 apebox (cargo build --release) ..."
( cd apebox && cargo build --release )

echo "[3/3] 运行跨语言差分 parity_test.py ..."
python3 apebox/tools/parity_test.py 2>&1 || python apebox/tools/parity_test.py
