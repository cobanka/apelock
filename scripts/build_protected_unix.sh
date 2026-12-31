#!/usr/bin/env bash
# ============================================================
#  ApeLock 跨平台保护构建脚本（Linux / macOS）
#  Windows 请使用 build_exe.bat / build_runtime.bat
#  Usage: ./build_protected_unix.sh <src.py> [outdir]
# ============================================================
set -euo pipefail

SRC="${1:?请指定输入 Python 脚本，如: ./build_protected_unix.sh tool.py}"
OUTDIR="${2:-locked}"

if ! command -v python3 >/dev/null 2>&1; then
  echo "[ERROR] python3 未在 PATH 中，请先安装 Python 3.9+"
  exit 1
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

echo "============================================================"
echo " ApeLock 跨平台保护构建 ($(uname -s) $(uname -m))"
echo "============================================================"

# ---- 0. 依赖检查 ----
echo "[0/5] 检查依赖..."
python3 -c "import apelock" 2>/dev/null || {
  echo "[i] apelock 不可导入，尝试 pip install -e . ..."
  python3 -m pip install -e . || { echo "[ERROR] pip install -e . 失败"; exit 1; }
}

# ---- 1. 生成 Ed25519 密钥对（如未存在）----
KEYDIR="apelock_keys"
if [ ! -f "$KEYDIR/private.pem" ]; then
  echo "[1/5] 生成 Ed25519 密钥对 -> $KEYDIR/"
  python3 -m apelock genkeys -d "$KEYDIR" || { echo "[ERROR] genkeys 失败"; exit 1; }
else
  echo "[1/5] 密钥对已存在 ($KEYDIR/)，跳过生成"
fi

# ---- 2. 编译 C 运行时（--rt c 所需）----
RTDIR="apelock_runtime"
if [ ! -f "$RTDIR/__init__.py" ]; then
  echo "[2/5] 编译 C 运行时 -> $RTDIR/ （首次编译可能较慢）"
  python3 -m apelock build-runtime -d "$RTDIR" || { echo "[ERROR] build-runtime 失败"; exit 1; }
  echo "      ⚠️  分发前请删除 $RTDIR/salt.bin（构建端机密）"
else
  echo "[2/5] C 运行时已存在 ($RTDIR/)，跳过编译"
fi

# ---- 3. 混淆单文件（最高等级：rt c + strings + flatten + 断言 + 私有化）----
echo "[3/5] 混淆 $SRC -> $OUTDIR/"
mkdir -p "$OUTDIR"
BASENAME="$(basename "$SRC" .py)"
OUTPY="$OUTDIR/${BASENAME}_locked.py"

python3 -m apelock pack "$SRC" -o "$OUTPY" \
  --rt c \
  --strings \
  --flatten \
  --assert-call \
  --private \
  --anti-dump \
  --license "$KEYDIR/public.pem" \
  --product "$BASENAME" \
  --expiry 2030-12-31 \
  || { echo "[ERROR] pack 失败"; exit 1; }

# ---- 4. 签发许可证（如需机器绑定，请先运行 apelock fingerprint 获取指纹）----
LIC="$OUTDIR/${BASENAME}_locked.py.lic"
echo "[4/5] 签发许可证 -> $LIC（示例：未绑定机器，仅产品名+有效期）"
python3 -m apelock sign --key "$KEYDIR/private.pem" \
  --product "$BASENAME" \
  --expiry 2030-12-31 \
  -o "$LIC" || { echo "[ERROR] sign 失败"; exit 1; }

# ---- 5. 交付核对 ----
echo "[5/5] 交付配套核对..."
python3 -m apelock deliver-check "$OUTPY" \
  --lic "$LIC" \
  --pubkey "$KEYDIR/public.pem" \
  --runtime-dir "$RTDIR" || { echo "[WARN] 交付核发现问题，请检查上方输出"; }

echo "============================================================"
echo " DONE. 交付物目录: $OUTDIR/"
echo "   - $OUTPY             （混淆后的 Python 产物）"
echo "   - $LIC               （许可证 .lic）"
echo "   - $RTDIR/            （C 运行时，分发前删除 salt.bin）"
echo "   - $KEYDIR/public.pem （运行端验签公钥，随产物提供即可）"
echo "============================================================"
echo " 下一步：将 $OUTDIR/（不含 salt.bin、不含 private.pem）交付给客户"
echo "   客户端需：python3 $OUTPY  +  apelock_runtime/（*.pyd/.so） + *.lic"
