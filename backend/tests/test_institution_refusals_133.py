"""Each mined institutional refusal on 133: status 0, decoded error equals the expected one, balances unchanged.

INSTITUTION_REFUSALS_DIR points the test at another folder (a fork rehearsal).
"""

import json
import os
from pathlib import Path

import pytest
from web3 import Web3

ROOT = Path(__file__).resolve().parents[2]
DIR = Path(os.getenv("INSTITUTION_REFUSALS_DIR") or ROOT / "reports/dual-market/institution-refusals-133")
LIVE = "INSTITUTION_REFUSALS_DIR" not in os.environ
FILES = sorted(DIR.glob("refusal-*.json"))
CONTRACT = "0x52bE78f52492d6Ce4f0A0E39d32f0BA2396e211D"
ERRORS = ["Unauthorized", "Expired", "QuantityMismatch", "LimitPriceBreached", "CounterpartyNotPermitted",
          "InvalidBatch", "TransferFailed"]
SELECTOR = {Web3.to_hex(Web3.keccak(text=f"{name}()")[:4]): name for name in ERRORS}


def test_refusal_files_exist():
    assert len(FILES) >= 1
    cases = {json.loads(f.read_text(encoding="utf-8"))["case"] for f in FILES}
    assert len(cases) == len(FILES)


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_refused_with_the_expected_error_and_nothing_moved(path):
    r = json.loads(path.read_text(encoding="utf-8"))
    assert r["chainId"] == 133 and r["contract"] == CONTRACT
    assert r["evidence"] == ("HSK_TESTNET" if LIVE else r["evidence"])
    assert r["case"] in path.name
    s, v, b = r["settlement"], r["revert"], r["balances"]
    assert s["status"] == 0 and s["gasLimit"] > 0 and s["tx"].startswith("0x")
    assert v["replayBlock"] == s["block"] - 1 == b["blockBefore"] and b["blockAfter"] == s["block"]
    assert v["selector"] == v["replayData"][:10] and SELECTOR[v["selector"]] == v["error"] == r["expectedError"]
    assert b["before"] == b["after"]
    if r["case"] == "already-settled":
        assert r["firstSettlement"]["status"] == 1 and r["firstSettlement"]["block"] < s["block"]
