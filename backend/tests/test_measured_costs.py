"""C-3: one measured source for first-approval and settlement costs outside the live executor."""

from decimal import Decimal

from fastapi.testclient import TestClient

from backend.app.economics.measured import (
    first_approval_micro_usdt,
    measured,
    settlement_micro_usdt,
)


def test_fixture_is_a_fork_measurement_at_the_evidence_block():
    m = measured()
    assert (m["chainId"], m["block"]) == (177, 30592078)
    assert m["blockHash"] == "0x8e9ec7357cca666d04911b91bb3f5cf0292a7b4e5150a4e6febe30daa1280bda"
    assert int(m["gasPriceWei"]) == 500 * 10**9  # baseFeePerGas of block 30,592,078
    for token in ("WHSK", "USDT"):
        row = m["firstApproval"][token]
        # ERC-20 approve gas, valued at the block's gas price plus the L1 data fee.
        assert 40_000 < row["gasUsed"] < 60_000
        assert int(row["totalWei"]) >= row["gasUsed"] * int(m["gasPriceWei"])
        assert int(row["microUSDT"]) > 0
    assert 500_000 < m["settlement"]["gasUsed"] < 1_500_000
    assert settlement_micro_usdt() > first_approval_micro_usdt() > 0


def test_costly_scenario_uses_the_measured_first_approval(app):
    reply = TestClient(app).post(
        "/retail/preview",
        json=dict(mode="simulation", amount="1000", scenario="costly"),
    ).json()
    details = reply["details"]
    assert Decimal(str(details["approvalUSDT"])) * 10**6 == first_approval_micro_usdt()
    assert details["counterorderWHSK"] == "1"
    # Measured first approvals exceed what a 1 WHSK direct fill saves: no match executes.
    assert reply["total"] == 0 and reply["legs"] == []
    assert reply["referenceLegs"] == [{"label": "DEX", "qty": 1000}]
