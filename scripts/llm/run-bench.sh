#!/usr/bin/env bash
# Usage: scripts/llm/run-bench.sh <local|testnet> [idle_s] [load_s]
# Starts the institutional app, measures it with and without LLM load, stops the app.
# Wrap with `hsk-heavy` (or flock) so no other heavy job runs during the measurement.
set -euo pipefail
cd "$(dirname "$0")/../.."
MODE=${1:?local or testnet}; IDLE=${2:-60}; LOAD=${3:-120}
LLM=${HSK_LLM_BASE_URL:-http://127.0.0.1:8080/v1}
PY=.runtime/venv/bin/python
OUT=reports/llm-bench/$(date -u +%Y%m%dT%H%M%SZ)-$MODE
mkdir -p "$OUT"

curl -sf "${LLM%/v1}/health" >/dev/null || { echo "LLM server not ready at $LLM"; exit 1; }

flag=""; [ "$MODE" = local ] && flag="--local"
setsid "$PY" scripts/demo/institution.py --serve --side Sell $flag > "$OUT/app.log" 2>&1 < /dev/null &
APP=$!
trap 'kill -- -$APP 2>/dev/null || true' EXIT
for _ in $(seq 1 120); do
  curl -sf http://127.0.0.1:5193/engine/institutional/execution >/dev/null && break
  kill -0 $APP 2>/dev/null || { echo "app exited:"; tail -5 "$OUT/app.log"; exit 1; }
  sleep 1
done
curl -sf http://127.0.0.1:5193/engine/institutional/execution >/dev/null || { echo "app not ready"; exit 1; }

START=$(python3 -c "import time;print(time.time()+10)")
"$PY" scripts/llm/bench.py probe --start "$START" --idle "$IDLE" --load "$LOAD" --out "$OUT/probe.jsonl" &
P=$!
python3 scripts/llm/bench.py load --start "$START" --idle "$IDLE" --load "$LOAD" --endpoint "$LLM" \
  --runtime "llama.cpp b12857 CPU (WSL)" --model qwen2.5-3b-instruct-q4_k_m --out "$OUT/llm.jsonl" &
L=$!
wait $P $L
python3 scripts/llm/bench.py report --probe "$OUT/probe.jsonl" --llm "$OUT/llm.jsonl" --out "$OUT/summary.json"
echo "results: $OUT"
