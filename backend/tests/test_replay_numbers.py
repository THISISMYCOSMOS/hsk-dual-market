"""The retail Historical Replay serves the numbers of the single mainnet-fork evidence run."""

import json
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
US = Decimal(10**6)
TABLE = json.loads(
    (ROOT / "reports/dual-market/retail-authorized-fork.json").read_text()
)["table"]
FIELDS = {
    "dex": "dexUSDT",
    "routed": "routedUSDT",
    "gross": "grossImprovementUSDT",
    "approval": "approvalUSDT",
    "net": "netSavingUSDT",
}


def replay(app):
    response = TestClient(app).post(
        "/retail/preview", json={"mode": "replay", "amount": "1000"}
    )
    assert response.status_code == 200
    return response.json()


def test_replay_serves_evidence_table_per_side(app):
    body = replay(app)
    for side in ("seller", "buyer"):
        for key, field in FIELDS.items():
            assert Decimal(str(body["evidence"][side][key])) == Decimal(TABLE[side][field]) / US, (side, key)
        assert Decimal(str(body[side])) == Decimal(TABLE[side]["netSavingUSDT"]) / US
    expected = (Decimal(TABLE["seller"]["netSavingUSDT"]) + Decimal(TABLE["buyer"]["netSavingUSDT"])) / US
    assert Decimal(str(body["total"])) == expected == Decimal(TABLE["usersNetUSDT"]) / US


def test_replay_fixture_holds_no_independent_figures():
    fixture = json.loads((ROOT / "backend/fixtures/retail-replay.json").read_text())
    assert not {k for k in fixture if "Reported" in k}
    assert (fixture["evidence"], fixture["field"]) == (
        "reports/dual-market/retail-authorized-fork.json",
        "table",
    )
    assert json.loads((ROOT / fixture["evidence"]).read_text())["upstreamBlock"] == fixture["block"]
