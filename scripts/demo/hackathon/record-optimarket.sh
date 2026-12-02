#!/usr/bin/env bash
set -euo pipefail
umask 077

repo="$(cd "$(dirname "$0")/../../.." && pwd)"
cd "$repo"

capture="${1:-$repo/.runtime/optimarket-capture}"
output="${2:-$repo/reports/optimarket-demo}"
mkdir -p "$capture" "$output"

if [[ "${OPTIMARKET_RENDER_ONLY:-0}" != 1 ]]; then
  export HSK_CAPTURE_URL="${HSK_CAPTURE_URL:-http://127.0.0.1:5199/}"
  export PATH="$HOME/.foundry/bin:$PATH"
  forge build --offline --root contracts --quiet

  node scripts/demo/hackathon/intro.cjs "$capture/intro"
  node scripts/demo/hackathon/optimarket-chat.cjs "$capture/chat"
  .runtime/venv/bin/python -m scripts.demo.hackathon.retail --out "$capture/retail"
  node scripts/demo/hackathon/institution.cjs "$capture/institution"

  .runtime/venv/bin/python - "$capture" <<'PY'
import asyncio
from decimal import Decimal
import json
from pathlib import Path
import sys

from backend.app.agent.mcp_client import verify

capture = Path(sys.argv[1])
case = json.loads((capture / "retail/evidence.json").read_text())["cases"][2]["receipt"]
cost = int(case["configuredOperatorCostMicroUSDT"])
profit = int(case["configuredOperatorProfitMicroUSDT"])
fees = [int(Decimal(participant["serviceFeeUSDT"]) * 10**6) for participant in case["participants"]]
result = asyncio.run(verify(cost, profit, fees))
assert result["covered"]
proof = {"tool": "check_fee_recovery", "operatorCostMicroUSDT": cost, "minimumProfitMicroUSDT": profit,
         "serviceFeesMicroUSDT": fees, "result": result}
(capture / "mcp-proof.json").write_text(json.dumps(proof, indent=2) + "\n")
PY
fi

node scripts/demo/hackathon/optimarket-timeline.cjs "$capture" "$output"
node scripts/demo/hackathon/render-video.cjs "$capture/timeline.json" "$output"
