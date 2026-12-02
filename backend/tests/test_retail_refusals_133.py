"""Each mined refusal on testnet 133: status 0, the decoded error is the expected guard, no balance moved."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "reports/dual-market/retail-refusals-133"
FILES = sorted(DIR.glob("refusal-*.json"))
CONTRACT = "0xC475AeFe40ce3555135B14F1ff8f2a72D281a695"


def test_refusal_files_exist():
    assert FILES, "run scripts.demo.retail_refusal_133 --live first"


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_refusal_reverted_with_expected_error_and_nothing_moved(path):
    r = json.loads(path.read_text(encoding="utf-8"))
    assert r["evidence"] == "TESTNET_133" and r["chainId"] == 133 and r["contract"] == CONTRACT
    assert path.stem.endswith(r["case"])
    s = r["settlement"]
    assert s["status"] == 0 and s["gasUsed"] > 0 and s["block"] > 0 and s["tx"].startswith("0x")
    assert r["expectedError"] and r["revert"]["error"] == r["expectedError"]
    assert r["revert"]["selector"] == r["revert"]["replayData"][:10]
    b = r["balances"]
    assert b["blockBefore"] == s["block"] - 1 and b["blockAfter"] == s["block"]
    for side in ("seller", "buyer"):
        assert b["before"][side] == b["after"][side]
        assert set(b["before"][side]) == {"whsk", "tusdt"}
    if r["case"] == "quote-changed":
        assert r["quotes"]["atInclusion"] != r["quotes"]["pinned"]
        assert r["swap"]["tx"] and r["swap"]["block"] < s["block"]
    else:
        assert r["quotes"]["atInclusion"] == r["quotes"]["pinned"]  # fresh benchmarks: only the guard under test fires
