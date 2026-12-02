"""Each institutional 133 settlement record must agree with itself: status 1, deltas = quantity and quantity x price.

INSTITUTION_TRADES_DIR points the test at another folder (a fork rehearsal); only the default folder must hold
live HSK_TESTNET evidence.
"""

import json
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DIR = Path(os.getenv("INSTITUTION_TRADES_DIR") or ROOT / "reports/dual-market/institution-trades-133")
LIVE = "INSTITUTION_TRADES_DIR" not in os.environ
FILES = sorted(DIR.glob("fill-*.json"))
CONTRACT = "0x52bE78f52492d6Ce4f0A0E39d32f0BA2396e211D"


def test_a_contiguous_set_of_fill_files_exists():
    assert len(FILES) >= 1
    assert [f.name for f in FILES] == [f"fill-{n:02d}.json" for n in range(1, len(FILES) + 1)]


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_status_deltas_and_price_agree(path):
    r = json.loads(path.read_text(encoding="utf-8"))
    assert r["chainId"] == 133 and r["contract"] == CONTRACT
    assert r["evidence"] == ("HSK_TESTNET" if LIVE else r["evidence"])
    assert r["status"] == 1 and r["gasUsed"] > 0 and r["txHash"].startswith("0x")
    b = r["balances"]
    assert b["blockAfter"] == b["blockBefore"] + 1 == r["block"]
    inst, peer, q, price = r["institution"], r["counterparty"], r["quantity"], r["fillPrice"]
    assert r["allowedCounterparty"] == peer and inst != peer
    assert r["cash"] == q * price
    sign = -1 if r["side"] == "Sell" else 1
    delta = {w: {t: int(b["after"][w][t]) - int(b["before"][w][t]) for t in ("asset", "cash")} for w in (inst, peer)}
    assert delta == r["deltas"]
    assert delta[inst] == {"asset": sign * q, "cash": -sign * q * price}
    assert delta[peer] == {"asset": -sign * q, "cash": sign * q * price}
    # The fill price is never worse than the institution's signed limit.
    assert price >= r["limitPrice"] if r["side"] == "Sell" else price <= r["limitPrice"]
    assert r["expiry"] > 0 and r["bookFill"]["id"] >= 1
