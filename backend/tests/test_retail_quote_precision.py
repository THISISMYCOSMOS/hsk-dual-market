from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from backend.app.api import retail
from backend.app.api.route_preview import RoutePreview, _preview_order


@pytest.mark.parametrize(
    "side,quantity,price,limit",
    [
        ("Sell", "9999999.989999999999999999", "9999999999.999999", "99999999899999990000001"),
        ("Buy", "9999999.010000000000000001", "9999999999.999999", "99999990099999990000000"),
        ("Sell", "4500000", "9999999999.000000000000000001", "44999999995500000000001"),
        ("Buy", "4500000", "9999999998.999999999999999999", "44999999995499999999999"),
        ("Sell", "0.000000000000000001", "1", "1"),
    ],
)
def test_simulated_and_fork_quotes_preserve_the_same_micro_usdt_bound(
    monkeypatch, side, quantity, price, limit
):
    seen = []

    def capture(initiator, *args):
        seen.append(initiator.order)
        return {"selected": None, "candidates": []}

    monkeypatch.setattr(retail, "compare", capture)
    terms = {"side": side, "amount": quantity, "limitPrice": price}
    retail.price_order(retail.Preview(mode="simulation", scenario="empty", **terms))
    preview = _preview_order(
        RoutePreview(**terms, maxCost="0.05", minSaving="0.001", allowDex=True),
        now=100,
    )
    assert len(seen) == 1
    assert seen[0].fixedAmount == preview.fixedAmount
    assert seen[0].limitAmount == preview.limitAmount == limit


@pytest.mark.parametrize(
    "side,net", [("Sell", Decimal("80.849742")), ("Buy", Decimal("81.151647"))]
)
def test_optimized_simulation_returns_estimated_trader_cash(side, net):
    result = retail.price_order(
        retail.Preview(mode="simulation", side=side, amount="1000", scenario="showcase")
    )
    assert result["status"] == "Route Found"
    assert result["details"]["referenceNet"] == net


def test_retail_live_quote_requires_valid_block_metadata(app, monkeypatch):
    block = {"hash": "0x" + "1" * 64}

    async def pinned_quote(*args):
        return 570000, block

    monkeypatch.setattr("backend.app.quote_engine.live.pinned_quote", pinned_quote)
    api = TestClient(app)
    body = {"side": "Sell", "amount": "7"}
    unavailable = api.post("/retail/live", json=body)
    assert unavailable.status_code == 503
    assert unavailable.json() == {"detail": "LIVE_QUOTE_UNAVAILABLE"}

    block["number"] = "0x64"
    available = api.post("/retail/live", json=body)
    assert available.status_code == 200
    assert available.headers["cache-control"] == "no-store"
    assert available.json()["details"]["block"] == 100
    assert available.json()["details"]["referenceNet"] == 0.57
