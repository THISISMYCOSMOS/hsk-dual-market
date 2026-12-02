"""The extra (at least ten) 133 retail trades must each agree with themselves, and summary.json must agree with the trades."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "reports/dual-market/retail-trades-133"
FILES = sorted(DIR.glob("trade-*.json"))
CONTRACT = "0xC475AeFe40ce3555135B14F1ff8f2a72D281a695"


def sides(report):
    fills = list(report["fills"].values())
    seller = next(f for f in fills if f["spent"] == f["cumulativeWHSK"])
    buyer = next(f for f in fills if f["received"] == f["cumulativeWHSK"])
    return seller, buyer


def test_at_least_ten_contiguous_trade_files_exist():
    assert len(FILES) >= 10
    assert [f.name for f in FILES] == [f"trade-{n:02d}.json" for n in range(1, len(FILES) + 1)]


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_balances_fills_and_benchmarks_agree(path):
    record = json.loads(path.read_text(encoding="utf-8"))
    report = record["report"]
    assert record["evidence"] == "TESTNET_133" and record["chainId"] == 133
    assert record["contract"] == CONTRACT and record["route"] == "DIRECT_MATCH"
    assert record["receiptStatus"] == 1 and report["receiptStatus"] == 1
    assert record["settlementTx"] == report["txHash"] and record["block"] == report["block"]
    seller, buyer = sides(report)
    (seller_whsk0, seller_usdt0), (buyer_whsk0, buyer_usdt0) = report["blockBalancesBefore"]
    (seller_whsk1, seller_usdt1), (buyer_whsk1, buyer_usdt1) = report["blockBalancesAfter"]
    assert seller_whsk0 - seller_whsk1 == int(seller["spent"])
    assert seller_usdt1 - seller_usdt0 == int(seller["received"])
    assert buyer_whsk1 - buyer_whsk0 == int(buyer["received"])
    assert buyer_usdt0 - buyer_usdt1 == int(buyer["spent"])
    assert int(seller["received"]) > int(seller["benchmarkUSDT"])
    assert int(buyer["spent"]) < int(buyer["benchmarkUSDT"])
    assert int(buyer["spent"]) - int(seller["received"]) == int(seller["feeUSDT"]) + int(buyer["feeUSDT"])


def test_summary_totals_match_the_trade_files():
    summary = json.loads((DIR / "summary.json").read_text(encoding="utf-8"))
    records = [json.loads(f.read_text(encoding="utf-8")) for f in FILES]
    rows = {t["file"]: t for t in summary["trades"]}
    assert sorted(rows) == [f.name for f in FILES]
    both = 0
    for f, r in zip(FILES, records):
        seller, buyer = sides(r["report"])
        row = rows[f.name]
        assert row["settlementTx"] == r["settlementTx"] and row["block"] == r["block"]
        assert row["seller"] == r["seller"] and row["buyer"] == r["buyer"]
        assert row["sellerReceivedMicroUSDT"] == int(seller["received"])
        assert row["buyerSpentMicroUSDT"] == int(buyer["spent"])
        assert row["sellerBeatBenchmarkMicroUSDT"] == int(seller["received"]) - int(seller["benchmarkUSDT"])
        assert row["buyerBeatBenchmarkMicroUSDT"] == int(buyer["benchmarkUSDT"]) - int(buyer["spent"])
        assert row["operatorDebitWei"] == r["operatorDebitWei"]
        both += row["sellerBeatBenchmarkMicroUSDT"] > 0 and row["buyerBeatBenchmarkMicroUSDT"] > 0
    totals = summary["totals"]
    assert totals["trades"] == len(records)
    assert totals["bothSidesBeatBenchmark"] == both
    assert totals["totalWHSKVolumeRaw"] == str(sum(int(sides(r["report"])[0]["cumulativeWHSK"]) for r in records))
    assert totals["totalUSDTVolumeMicro"] == sum(int(sides(r["report"])[0]["received"]) for r in records)
    assert totals["totalOperatorDebitWei"] == str(sum(int(r["operatorDebitWei"]) for r in records))
    assert totals["totalFeesMicroUSDT"] == sum(
        int(s["feeUSDT"]) + int(b["feeUSDT"]) for s, b in (sides(r["report"]) for r in records))
