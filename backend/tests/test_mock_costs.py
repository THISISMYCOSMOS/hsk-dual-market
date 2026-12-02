"""R1a/R1b: MOCK costs come from the one mainnet-fork measurement, with main's fee rule unchanged."""

import json
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
MEASURED = ROOT / "backend/fixtures/retail-measured-costs.json"
US = 10**6


def measured():
    return json.loads(MEASURED.read_text())


def preview(app, **values):
    body = {"mode": "simulation", "amount": "1000"} | values
    return TestClient(app).post("/retail/preview", json=body).json()


def micro(value):
    return int(Decimal(str(value)) * US)


def test_fixture_is_the_fork_measurement_at_the_evidence_block():
    m = measured()
    assert (m["chainId"], m["block"]) == (177, 30592078)
    assert m["blockHash"] == "0x8e9ec7357cca666d04911b91bb3f5cf0292a7b4e5150a4e6febe30daa1280bda"
    assert int(m["gasPriceWei"]) == 500 * 10**9
    for token in ("WHSK", "USDT"):
        row = m["firstApproval"][token]
        assert 40_000 < row["gasUsed"] < 60_000
        assert int(row["totalWei"]) >= row["gasUsed"] * int(m["gasPriceWei"])
    assert 500_000 < m["settlement"]["gasUsed"] < 1_500_000
    assert int(m["settlement"]["microUSDT"]) > int(m["firstApproval"]["WHSK"]["microUSDT"]) > 0
    # The cited report is the run that produced these numbers.
    run = json.loads((ROOT / m["source"]).read_text())
    assert run["forkTx"] == m["settlement"]["tx"] and run["upstreamBlock"] == m["block"]


def test_mock_direct_match_charges_the_measured_operator_cost_as_service_fee(app):
    # Before: paid_direct_cost was 0, so every MOCK fee was 0.
    reply = preview(app, scenario="direct")
    assert reply["status"] == "Route Found"
    # Main's rule: total fee = operator cost + minimum profit (0 here), split equally.
    assert micro(reply["routeCosts"]["service"]) == int(measured()["settlement"]["microUSDT"])
    assert micro(reply["traderCosts"]["service"]) == int(measured()["settlement"]["microUSDT"]) // 2


def test_settlement_gas_is_not_charged_a_second_time_per_trader(app):
    # The operator's settlement transaction (L1 + L2 + settlement) is recovered only by the fee.
    reply = preview(app, scenario="direct")
    assert reply["routeCosts"]["network"] == 0
    assert reply["traderCosts"]["network"] == 0


def test_first_approval_is_its_own_line_item_outside_the_service_fee(app):
    m = measured()
    approvals = {int(r["microUSDT"]) for r in m["firstApproval"].values()}
    reply = preview(app, scenario="direct")
    # MOCK knows no token per trader: each wallet is charged the dearer measured first approval.
    first = max(approvals)
    assert micro(reply["routeCosts"]["approval"]) == 2 * first
    assert micro(reply["traderCosts"]["approval"]) == first
    assert micro(reply["routeCosts"]["service"]) == int(m["settlement"]["microUSDT"])


def test_reused_allowance_removes_the_approval_from_the_comparison(app):
    reply = preview(app, scenario="direct", allowanceApproved=True)
    assert reply["routeCosts"]["approval"] == 0
    assert reply["traderCosts"]["approval"] == 0
    assert micro(reply["routeCosts"]["service"]) == int(measured()["settlement"]["microUSDT"])


def test_costly_scenario_uses_the_measured_first_approval(app):
    reply = preview(app, scenario="costly")
    details = reply["details"]
    first = max(int(r["microUSDT"]) for r in measured()["firstApproval"].values())
    assert micro(details["approvalUSDT"]) == first
    # Measured costs exceed what a 1 WHSK direct fill saves: the original DEX route stands.
    assert reply["total"] == 0 and reply["legs"] == []
    assert reply["referenceLegs"] == [{"label": "DEX", "qty": 1000}]


def test_dex_baseline_comes_from_the_fixture_not_a_constant():
    from backend.app.quote_engine.market import synthetic_snapshot

    dex = measured()["dexSwap"]
    assert dex["gasUsed"] == min(dex["gasEstimate"].values())  # lower bound of the Quoter estimates
    assert int(dex["totalWei"]) == dex["gasUsed"] * int(measured()["gasPriceWei"])
    micro_cost = int(dex["microUSDT"])
    # Same block and gas price as the approval and settlement rows, priced beyond the old 150.
    assert micro_cost > 1_000
    cost = synthetic_snapshot().costs("x", "DEX_ONLY", 1)
    assert (cost.dex_lower, cost.l2, cost.l1) == (micro_cost, micro_cost, 0)
    assert cost.upper - cost.dex_lower == 0  # reference route: baseline credit cancels own gas


def test_original_dex_route_reports_the_measured_swap_cost(app):
    reply = preview(app, scenario="costly")
    assert micro(reply["routeCosts"]["benchmark"]) == int(measured()["dexSwap"]["microUSDT"])
    assert micro(reply["traderCosts"]["network"]) == int(measured()["dexSwap"]["microUSDT"])
