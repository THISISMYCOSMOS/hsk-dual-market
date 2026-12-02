"""The browser's 133 token addresses must be the deployment's addresses in settlement.json."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_frontend_testnet_market_matches_settlement_json():
    source = (ROOT / "frontend/src/network.ts").read_text(encoding="utf-8")
    block = re.search(r"export const testnetMarket = \{(.*?)\} as const;", source, re.S)
    assert block, "testnetMarket not found in frontend/src/network.ts"
    fields = dict(re.findall(r'(\w+):\s*"?([^",\n]+)"?,', block[1]))
    tokens = json.loads((ROOT / "shared/networks/settlement.json").read_text(encoding="utf-8"))["133"]["retailTokens"]
    assert fields["chain"] == "133"
    assert fields["whsk"].lower() == tokens["WHSK"].lower()
    assert fields["usdt"].lower() == tokens["USDT"].lower()
