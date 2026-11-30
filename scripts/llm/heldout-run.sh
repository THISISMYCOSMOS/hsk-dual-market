#!/usr/bin/env bash
# Usage: hsk-heavy scripts/llm/heldout-run.sh   (starts llama-server, runs the held-out evaluation, stops it)
set -euo pipefail
cd "$(dirname "$0")/../.."
MODEL=${HSK_LLM_GGUF:-/mnt/c/Users/parks/hsk-llm/qwen2.5-3b-instruct-q4_k_m.gguf}
THREADS=${THREADS:-6}
~/llm/bin/llama-server -m "$MODEL" --load-mode none -t "$THREADS" -tb "$THREADS" -c 2048 -np 1 \
  --host 127.0.0.1 --port 8080 > /tmp/llama-server.log 2>&1 < /dev/null &
LS=$!
trap 'kill $LS 2>/dev/null || true' EXIT
for _ in $(seq 1 120); do curl -sf http://127.0.0.1:8080/health >/dev/null && break; sleep 2; done
OUT=reports/llm-bench/$(date -u +%Y%m%dT%H%M%SZ)-heldout.json
mkdir -p reports/llm-bench
.runtime/venv/bin/python scripts/llm/heldout_eval.py --out "$OUT" > /dev/null
echo "results: $OUT"
