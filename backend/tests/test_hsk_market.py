import time

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.institutional import hsk_market


@pytest.fixture
def market(monkeypatch):
    info = {
        "symbol": "HSKUSD",
        "baseAsset": "HSK",
        "quoteAsset": "USD",
        "site": "HK",
        "status": "TRADING",
        "retailAllowed": False,
        "piAllowed": True,
        "corporateAllowed": True,
        "isAggregate": False,
        "filters": [
            {"filterType": "LOT_SIZE", "stepSize": "0.01", "minQty": "50", "maxQty": "500000",
             "marketOrderMinQty": "50", "marketOrderMaxQty": "50000"},
            {"filterType": "PRICE_FILTER", "tickSize": "0.00001"},
            {"filterType": "MIN_NOTIONAL", "minNotional": "10"},
            {"filterType": "TRADE_AMOUNT", "minAmount": "10", "maxAmount": "100000",
             "marketOrderMinAmount": "10", "marketOrderMaxAmount": "10000"},
        ],
    }
    depth = {
        "t": int(time.time() * 1000),
        "b": [["0.06", "300"], ["0.07", "150"]],
        "a": [["0.09", "100"], ["0.08", "100"]],
    }

    def route(request):
        assert request.method == "GET"
        assert request.url.scheme == "https"
        assert request.url.host == "api-pro.hashkey.com"
        assert request.url.params["symbol"] == info["symbol"]
        assert request.url.params["site"] == "HK"
        assert "authorization" not in request.headers
        if request.url.path == "/api/v1/exchangeInfo":
            return httpx.Response(200, json=info)
        assert request.url.path == "/quote/v1/depth/merged"
        return httpx.Response(200, json=depth)

    make_client = httpx.AsyncClient
    monkeypatch.setattr(
        hsk_market.httpx,
        "AsyncClient",
        lambda **kwargs: make_client(transport=httpx.MockTransport(route), **kwargs),
    )
    monkeypatch.setattr(hsk_market, "CACHE_SECONDS", 0)
    app = FastAPI()
    app.include_router(hsk_market.spot_api())
    with TestClient(app) as client:
        yield client, info, depth


def _quote(client, **changes):
    return client.post(
        "/institutional/hsk-usd/quote",
        json={"side": "Buy", "quantity": "200", **changes},
    )


def test_hsk_uses_professional_market_rules_and_best_price_levels(market):
    client, _, _ = market
    book = client.get("/institutional/hsk-usd")
    assert book.status_code == 200
    assert book.headers["cache-control"] == "no-store"
    assert book.json()["quantityStep"] == "0.01"
    assert book.json()["priceTick"] == "0.00001"
    assert book.json()["professionalOnly"] is True
    assert book.json()["bids"][0]["price"] == "0.07"
    assert book.json()["asks"][0]["price"] == "0.08"
    buy = _quote(client).json()
    assert buy["status"] == "FULL"
    assert buy["grossAmount"] == "17.00"
    assert buy["averagePrice"] == "0.08500000"
    assert buy["levels"] == [
        {"price": "0.08", "quantity": "100", "notional": "8.00"},
        {"price": "0.09", "quantity": "100", "notional": "9.00"},
    ]
    sell = _quote(client, side="Sell").json()
    assert sell["status"] == "FULL"
    assert sell["grossAmount"] == "13.50"
    assert sell["levels"][0]["price"] == "0.07"


def test_hsk_limit_filters_both_sides_without_claiming_an_order_was_placed(market):
    client, _, _ = market
    for side, limit, filled in [("Buy", "0.085", "100"), ("Sell", "0.065", "150")]:
        quote = _quote(client, side=side, limitPrice=limit).json()
        assert quote["status"] == "PARTIAL"
        assert quote["filledQuantity"] == filled
        assert quote["limitPrice"] == limit
    empty = _quote(client, limitPrice="0.07").json()
    assert empty["status"] == "NO_FILL"
    assert empty["remainingQuantity"] == "200"
    assert empty["averagePrice"] is None


@pytest.mark.parametrize("changes", [
    {"quantity": "49.99"},
    {"quantity": "50.001"},
    {"quantity": "50"},
    {"quantity": "50001"},
    {"quantity": "50", "limitPrice": "0.08"},
    {"limitPrice": "0.085001"},
])
def test_hsk_rejects_invalid_exchange_units_and_notional(market, changes):
    assert _quote(market[0], **changes).status_code == 422


def test_hsk_refuses_stale_and_restricted_market_responses(market):
    client, info, depth = market
    assert client.get("/institutional/hsk-usd").status_code == 200
    depth["t"] -= hsk_market.MAX_BOOK_AGE_MS + 1000
    assert _quote(client).status_code == 503
    depth["t"] = int(time.time() * 1000)
    info["retailAllowed"] = True
    assert client.get("/institutional/hsk-usd").status_code == 503
    info["retailAllowed"] = False
    info["status"] = "HALT"
    assert _quote(client).status_code == 503


def test_partial_market_quote_rejects_a_known_notional_above_the_maximum(market):
    client, _, depth = market
    depth["b"], depth["a"] = [], [["1000", "100"]]
    response = _quote(client)
    assert response.status_code == 422
    assert "Order value must be between" in response.json()["detail"]


def test_btc_hkd_uses_the_independent_hong_kong_fiat_book(market):
    client, info, depth = market
    info.update(symbol="BTCHKD", baseAsset="BTC", quoteAsset="HKD", retailAllowed=True)
    info["filters"] = [
        {"filterType": "LOT_SIZE", "stepSize": "0.00001", "minQty": "0.00001", "maxQty": "8",
         "marketOrderMinQty": "0.00001", "marketOrderMaxQty": "4"},
        {"filterType": "PRICE_FILTER", "tickSize": "1"},
        {"filterType": "MIN_NOTIONAL", "minNotional": "80"},
        {"filterType": "TRADE_AMOUNT", "minAmount": "80", "maxAmount": "1600000",
         "marketOrderMinAmount": "80", "marketOrderMaxAmount": "800000"},
    ]
    depth.update(b=[["450000", "0.01"]], a=[["451000", "0.01"]])
    path = "/institutional/spot/BTCHKD"
    book = client.get(path).json()
    assert (book["asset"], book["currency"], book["priceTick"]) == ("BTC", "HKD", "1")
    assert book["professionalOnly"] is False
    assert client.post(path + "/quote", json={"side": "Buy", "quantity": "0.0002"}).json()["grossAmount"] == "90.2000"
    too_small = client.post(path + "/quote", json={"side": "Buy", "quantity": "0.00001"})
    assert too_small.status_code == 422
    assert too_small.json()["detail"].endswith("HKD.")
