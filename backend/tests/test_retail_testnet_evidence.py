"""The 133 retail evidence files must agree with themselves: balances, fills, benchmarks and fees."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FILES = ["reports/dual-market/retail-testnet-trade.json", "reports/dual-market/retail-testnet-trade-demo.json"]


def sides(report):
    fills = list(report["fills"].values())
    seller = next(f for f in fills if f["spent"] == f["cumulativeWHSK"])
    buyer = next(f for f in fills if f["received"] == f["cumulativeWHSK"])
    return seller, buyer


@pytest.mark.parametrize("name", FILES)
def test_balances_fills_and_benchmarks_agree(name):
    record = json.loads((ROOT / name).read_text(encoding="utf-8"))
    report = record["report"]
    assert record["receiptStatus"] == 1 and report["receiptStatus"] == 1
    assert record["settlementTx"] == report["txHash"] and record["block"] == report["block"]
    seller, buyer = sides(report)
    (seller_whsk0, seller_usdt0), (buyer_whsk0, buyer_usdt0) = report["blockBalancesBefore"]
    (seller_whsk1, seller_usdt1), (buyer_whsk1, buyer_usdt1) = report["blockBalancesAfter"]
    # Balance changes between block N-1 and N are exactly the recorded fills.
    assert seller_whsk0 - seller_whsk1 == int(seller["spent"])
    assert seller_usdt1 - seller_usdt0 == int(seller["received"])
    assert buyer_whsk1 - buyer_whsk0 == int(buyer["received"])
    assert buyer_usdt0 - buyer_usdt1 == int(buyer["spent"])
    # Both sides beat their DEX-only benchmark after fees.
    assert int(seller["received"]) > int(seller["benchmarkUSDT"])
    assert int(buyer["spent"]) < int(buyer["benchmarkUSDT"])
    # What the buyer paid beyond what the seller got is exactly the two service fees.
    assert int(buyer["spent"]) - int(seller["received"]) == int(seller["feeUSDT"]) + int(buyer["feeUSDT"])


def test_the_app_shows_the_demo_trade_record():
    shown = json.loads((ROOT / "frontend/public/evidence/retail-testnet.json").read_text(encoding="utf-8"))
    recorded = json.loads((ROOT / "reports/dual-market/retail-testnet-trade-demo.json").read_text(encoding="utf-8"))
    assert shown == recorded
