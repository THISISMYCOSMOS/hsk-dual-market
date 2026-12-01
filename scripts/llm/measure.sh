#!/usr/bin/env bash
# Run under the shared heavy lock: start llama-server, measure, stop llama-server.
# Usage: hsk-heavy scripts/llm/measure.sh <local|testnet> [idle_s] [load_s]
set -euo pipefail
cd "$(dirname "$0")/../.."
MODEL=${HSK_LLM_GGUF:-/mnt/c/Users/parks/hsk-llm/qwen2.5-3b-instruct-q4_k_m.gguf}
THREADS=${THREADS:-6}
echo "lock acquired $(date -u +%T)"
~/llm/bin/llama-server -m "$MODEL" --load-mode none -t "$THREADS" -tb "$THREADS" -c 2048 -np 1 \
  --host 127.0.0.1 --port 8080 > /tmp/llama-server.log 2>&1 < /dev/null &
LS=$!
trap 'kill $LS 2>/dev/null || true' EXIT
for _ in $(seq 1 120); do curl -sf http://127.0.0.1:8080/health >/dev/null && break; sleep 2; done
curl -sf http://127.0.0.1:8080/health >/dev/null || { echo "llama-server not ready"; tail -5 /tmp/llama-server.log; exit 1; }
echo "llama-server ready, threads=$THREADS"
scripts/llm/run-bench.sh "$@"
