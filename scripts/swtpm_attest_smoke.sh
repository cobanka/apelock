#!/usr/bin/env bash
# swtpm 端到端冒烟：启动软件 TPM → quote → 验签 → 篡改拒绝。
# 缺工具时打印 SKIP 并退出 0（本机开发）；CI 先安装工具，因此缺工具即失败。
set -euo pipefail

if ! command -v swtpm >/dev/null 2>&1 || ! command -v tpm2_startup >/dev/null 2>&1; then
  echo "SKIP: 需要 swtpm 与 tpm2-tools"
  exit 0
fi

PORT="${SWTPM_PORT:-2321}"
TMP="$(mktemp -d -t apelock-swtpm-XXXXXX)"
cleanup() {
  if [ -n "${SWTPM_PID:-}" ]; then kill "$SWTPM_PID" 2>/dev/null || true; fi
  rm -rf "$TMP"
}
trap cleanup EXIT

swtpm socket --tpm2 --server type=tcp,port="$PORT" \
  --ctrl type=tcp,port="$((PORT + 1))" \
  --flags not-need-init --tpmstate dir="$TMP" &
SWTPM_PID=$!
export TPM2TOOLS_TCTI="socket:host=127.0.0.1,port:$PORT"
tpm2_startup -c
export APELOCK_SWTPM=1
python -m unittest tests.test_v1181_p2_swtpm -v
