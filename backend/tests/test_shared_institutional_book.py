from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from backend.app.institutional.markets import ASSETS, is_official_limit_pair, market_catalog
from backend.app.institutional.private import Intent
from backend.app.institutional.shared_book import SharedBook
from backend.app.models.tables import institutional_limit_fills as fills
from backend.app.orderbook.store import Store


@pytest.fixture
def book(tmp_path):
    return SharedBook(Store("sqlite:///" + str(tmp_path / "institutional.db")))


def key(number):
    return f"{number:064x}"


def order(number, side, qty, price, *, asset="USD", currency="HKD", expiry=500):
    return Intent(
        scope="test", id=f"{number:032x}", maker="A", side=side, asset=asset,
        quoteCurrency=currency, qty=qty, price=price, expiry=expiry,
        peers=["B"], routes=["Institution"], nonce=f"{number:032x}",
        salt="a" * 64, timing="LIMIT",
    )


def test_buy_uses_price_time_priority_and_resting_price(book):
    book.place(key(1), order(1, "Sell", 4, 7_800_000), now=100)
    book.place(key(2), order(2, "Sell", 3, 7_700_000), now=101)
    book.place(key(3), order(3, "Sell", 3, 7_700_000), now=101)
    book.place(key(4), order(4, "Sell", 5, 7_900_000), now=102)
    assert book.depth("USD", "HKD", now=102) == {
        "asset": "USD", "quoteCurrency": "HKD", "bids": [],
        "asks": [
            {"price": "7.7", "quantity": "6"},
            {"price": "7.8", "quantity": "4"},
            {"price": "7.9", "quantity": "5"},
        ],
    }

    buyer = order(5, "Buy", 4, 7_850_000)
    receipt = book.place(key(5), buyer, now=103)
    assert receipt == {
        "status": "FILLED", "expiry": 500, "limitPrice": "7.85",
        "remainingQuantity": "0", "filledQuantity": "4",
        "result": {"side": "Buy", "asset": "USD", "unit": "HKD", "amount": 4},
        "fills": [
            {"price": "7.7", "quantity": "3", "notional": "23.1", "timestamp": 103},
            {"price": "7.7", "quantity": "1", "notional": "7.7", "timestamp": 103},
        ],
    }
    assert book.place(key(5), buyer, now=104) == receipt
    assert book.get(key(2), now=104)["status"] == "FILLED"
    assert book.get(key(2), now=104)["fills"] == receipt["fills"][:1]
    later_seller = book.get(key(3), now=104)
    assert later_seller["status"] == "OPEN"
    assert later_seller["remainingQuantity"] == "2"
    assert later_seller["fills"] == receipt["fills"][1:]
    assert book.get(key(1), now=104)["fills"] == []
    with book.store.engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(fills)) == 2


def test_sell_uses_highest_bid_in_the_same_pair_and_exact_lot_math(book):
    for number, asset, currency, price in [
        (1, "WETH", "USD", 300_000), (2, "WETH", "USD", 300_123),
        (3, "WETH", "HKD", 900_000), (4, "WBTC", "USD", 900_000),
    ]:
        request = order(number, "Buy", 3, price, asset=asset, currency=currency)
        book.place(key(number), request, now=100)

    assert book.depth("WETH", "USD", now=100)["bids"] == [
        {"price": "3001.23", "quantity": "0.0003"},
        {"price": "3000", "quantity": "0.0003"},
    ]
    seller = order(5, "Sell", 5, 300_001, asset="WETH", currency="USD")
    receipt = book.place(key(5), seller, now=101)
    assert receipt["status"] == "OPEN"
    assert receipt["limitPrice"] == "3000.01"
    assert receipt["remainingQuantity"] == "0.0002"
    assert receipt["filledQuantity"] == "0.0003"
    assert receipt["fills"] == [
        {"price": "3001.23", "quantity": "0.0003", "notional": "0.900369", "timestamp": 101},
    ]
    assert book.get(key(2), now=101)["fills"] == receipt["fills"]
    assert all(book.get(key(n), now=101)["fills"] == [] for n in (1, 3, 4))


def test_cancel_and_expiry_remove_only_the_unfilled_remainder(book):
    book.place(key(1), order(1, "Sell", 10, 7_800_000, expiry=102), now=100)
    book.place(key(2), order(2, "Buy", 3, 7_900_000), now=101)
    assert book.depth("USD", "HKD", now=102)["asks"] == []
    expired = book.get(key(1), now=102)
    assert expired["status"] == "EXPIRED"
    assert expired["remainingQuantity"] == "7"
    assert expired["filledQuantity"] == "3"
    for terminal in (1, 2):
        with pytest.raises(ValueError, match="ORDER_NOT_OPEN"):
            book.cancel(key(terminal), now=102)

    book.place(key(3), order(3, "Sell", 10, 7_800_000), now=102)
    book.place(key(4), order(4, "Buy", 3, 7_900_000), now=103)
    cancelled = book.cancel(key(3), now=104)
    assert cancelled["status"] == "CANCELLED"
    assert cancelled["fills"] == book.get(key(4), now=104)["fills"]
    assert cancelled["remainingQuantity"] == "7"
    assert book.get(key(3), now=501) == cancelled
    assert book.cancel(key(3), now=501) == cancelled
    assert book.cancel(key(10), now=104) is None
    assert book.get(key(10), now=104) is None
    assert book.depth("USD", "HKD", now=104)["asks"] == []
    assert book.place(key(5), order(5, "Buy", 9, 7_900_000), now=104)["fills"] == []
    with pytest.raises(ValueError, match="ORDER_EXPIRED"):
        book.place(key(6), order(6, "Sell", 1, 7_800_000, expiry=104), now=104)


def test_competing_clients_share_one_persistent_book(book):
    book.place(key(1), order(1, "Sell", 10, 7_800_000), now=100)
    url = str(book.store.engine.url)
    buyers = [SharedBook(Store(url)) for _ in range(2)]
    barrier = Barrier(2)

    def trade(index):
        number = index + 2
        barrier.wait(timeout=5)
        return buyers[index].place(key(number), order(number, "Buy", 7, 7_900_000), now=101)

    with ThreadPoolExecutor(2) as workers:
        receipts = list(workers.map(trade, range(2)))
    assert sorted(r["filledQuantity"] for r in receipts) == ["3", "7"]

    restarted = SharedBook(Store(url))
    seller = restarted.get(key(1), now=102)
    assert seller["status"] == "FILLED"
    assert seller["filledQuantity"] == "10"
    for index, receipt in enumerate(receipts, start=2):
        assert restarted.get(key(index), now=102) == receipt
        assert receipt["fills"][0] in seller["fills"]
    assert restarted.depth("USD", "HKD", now=102)["bids"] == [
        {"price": "7.9", "quantity": "4"},
    ]


def test_migration_replays_active_orders_by_creation_time(book):
    records = [
        (key(1), order(1, "Buy", 5, 7_900_000), 102),
        (key(2), order(2, "Sell", 7, 7_800_000), 101),
        (key(3), order(3, "Sell", 10, 7_700_000, expiry=105), 100),
    ]
    with book.store.write() as conn:
        book.import_legacy(records, now=105, conn=conn)

    receipt = book.get(key(1), now=105)
    assert receipt["fills"] == [
        {"price": "7.8", "quantity": "5", "notional": "39", "timestamp": 105},
    ]
    assert book.get(key(3), now=105) is None
    book.import_legacy(records, now=106)
    assert book.get(key(1), now=106) == receipt
    assert book.depth("USD", "HKD", now=106)["asks"] == [
        {"price": "7.8", "quantity": "2"},
    ]


@pytest.mark.parametrize("asset,currency,step,tick,min_qty,max_qty,min_cash,max_cash,decimals", [
    ("HSK", "USD", "0.01", "0.00001", "50", "500000", "10", "100000", 7),
    ("BTC", "USD", "0.00001", "0.01", "0.00001", "16", "10", "400000", 7),
    ("BTC", "HKD", "0.00001", "1", "0.00001", "8", "80", "1600000", 6),
    ("ETH", "USD", "0.0001", "0.01", "0.0001", "244", "10", "400000", 6),
    ("ETH", "HKD", "0.0001", "0.01", "0.0001", "122", "80", "1600000", 6),
])
def test_catalog_adds_official_units_without_changing_legacy_pairs(
    asset, currency, step, tick, min_qty, max_qty, min_cash, max_cash, decimals,
):
    catalog = {(pair["asset"], pair["currency"]): pair for pair in market_catalog()}
    assert is_official_limit_pair(asset, currency)
    assert not is_official_limit_pair("WBTC", "USD")
    assert asset not in ASSETS
    assert catalog[(asset, currency)] == {
        "asset": asset, "currency": currency, "lotDecimals": len(step.split(".")[1]),
        "defaultAmount": min_qty, "limits": {"Buy": "", "Sell": ""}, "official": True,
        "quantityStep": step, "minQuantity": min_qty, "maxQuantity": max_qty,
        "priceTick": tick, "minNotional": min_cash, "maxNotional": max_cash,
        "priceDecimals": decimals,
    }
    assert catalog[("USD", "HKD")] == {
        "asset": "USD", "currency": "HKD", "lotDecimals": 0,
        "defaultAmount": "10000", "limits": {"Buy": "7.81", "Sell": "7.79"},
    }


@pytest.mark.parametrize("asset,currency,lots,price,bid_delta,want_price,want_qty,want_cash", [
    ("HSK", "USD", 5_001, 20_001, 1, "0.20001", "50.01", "10.0025001"),
    ("BTC", "USD", 20, 6_000_001, 1, "60000.01", "0.0002", "12.000002"),
    ("BTC", "HKD", 20, 6_000_010, 10, "600001", "0.0002", "120.0002"),
    ("ETH", "USD", 40, 300_001, 1, "3000.01", "0.004", "12.00004"),
    ("ETH", "HKD", 40, 2_000_001, 1, "20000.01", "0.004", "80.00004"),
])
def test_official_pairs_preserve_tick_and_exact_fill_notional(
    book, asset, currency, lots, price, bid_delta, want_price, want_qty, want_cash,
):
    seller = order(1, "Sell", lots, price, asset=asset, currency=currency)
    buyer = order(2, "Buy", lots, price + bid_delta, asset=asset, currency=currency)
    receipt = book.place(key(1), seller, now=100)
    assert receipt["limitPrice"] == want_price
    assert receipt["remainingQuantity"] == want_qty
    assert book.depth(asset, currency, now=100)["asks"] == [
        {"price": want_price, "quantity": want_qty},
    ]
    assert book.depth("W" + asset, currency, now=100)["asks"] == []
    receipt = book.place(key(2), buyer, now=101)
    assert receipt["status"] == "FILLED"
    assert receipt["fills"] == [
        {"price": want_price, "quantity": want_qty, "notional": want_cash, "timestamp": 101},
    ]
    assert book.get(key(1), now=101)["fills"] == receipt["fills"]


@pytest.mark.parametrize("asset,currency,qty,price,error", [
    ("HSK", "USD", 4_999, 20_005, "ORDER_QUANTITY_OUT_OF_RANGE"),
    ("HSK", "USD", 5_000, 19_999, "ORDER_NOTIONAL_OUT_OF_RANGE"),
    ("HSK", "USD", 50_000_000, 20_001, "ORDER_NOTIONAL_OUT_OF_RANGE"),
    ("BTC", "USD", 1_600_001, 6_000_001, "ORDER_QUANTITY_OUT_OF_RANGE"),
    ("BTC", "HKD", 20, 6_000_001, "ORDER_PRICE_OFF_TICK"),
    ("BTC", "USD", 10, 6_000_001, "ORDER_NOTIONAL_OUT_OF_RANGE"),
    ("BTC", "USD", 1, 4_000_000_000_001, "ORDER_NOTIONAL_OUT_OF_RANGE"),
])
def test_reject_invalid_official_terms_without_creating_liquidity(book, asset, currency, qty, price, error):
    request = order(1, "Sell", qty, price, asset=asset, currency=currency)
    with pytest.raises(ValueError, match=error):
        book.place(key(1), request, now=100)
    assert book.get(key(1), now=100) is None
    assert book.depth(asset, currency, now=100)["asks"] == []


def test_official_notional_and_quantity_boundaries_are_inclusive(book):
    maximum = order(1, "Sell", 1, 4_000_000_000_000, asset="BTC", currency="USD")
    minimum = order(2, "Sell", 1_600_000, 63, asset="BTC", currency="USD")
    exact_minimum = order(3, "Sell", 1, 100_000_000, asset="BTC", currency="USD")
    assert book.place(key(1), maximum, now=100)["limitPrice"] == "40000000000"
    assert book.place(key(2), minimum, now=100)["remainingQuantity"] == "16"
    assert book.place(key(3), exact_minimum, now=100)["remainingQuantity"] == "0.00001"


def test_hsk_quantity_and_notional_boundaries_are_inclusive(book):
    minimum = order(1, "Sell", 5_000, 20_000, asset="HSK", currency="USD")
    maximum = order(2, "Buy", 50_000_000, 20_000, asset="HSK", currency="USD")
    assert book.place(key(1), minimum, now=100)["remainingQuantity"] == "50"
    receipt = book.place(key(2), maximum, now=101)
    assert receipt["result"]["amount"] == 500_000
    assert receipt["remainingQuantity"] == "499950"
    assert receipt["fills"] == [
        {"price": "0.2", "quantity": "50", "notional": "10", "timestamp": 101},
    ]
    assert book.depth("HSK", "USD", now=101)["bids"] == [
        {"price": "0.2", "quantity": "499950"},
    ]


def test_hsk_quantity_expansion_preserves_legacy_cap_and_rejects_unsupported_pair():
    with pytest.raises(ValidationError, match="QUANTITY_OUT_OF_RANGE"):
        order(1, "Buy", 50_000_001, 20_000, asset="HSK", currency="USD")
    with pytest.raises(ValidationError, match="QUANTITY_OUT_OF_RANGE"):
        order(2, "Buy", 10_000_001, 20_000, asset="WHSK", currency="USD")
    with pytest.raises(ValidationError, match="UNSUPPORTED_PAIR"):
        order(3, "Buy", 5_000, 20_000, asset="HSK", currency="HKD")


@pytest.mark.parametrize("asset", ["BTC", "HSK"])
def test_official_intents_require_local_limit_delivery_and_legacy_price_cap_is_preserved(asset):
    official = order(1, "Buy", 5_000, 20_001, asset=asset, currency="USD").model_dump()
    for changes in ({"timing": None}, {"delivery": "Local EVM"}, {"delivery": "HSK Testnet"}):
        with pytest.raises(ValidationError, match="OFFICIAL_LIMIT_ORDER_REQUIRED"):
            Intent.model_validate(official | changes)
    with pytest.raises(ValidationError, match="PRICE_OUT_OF_RANGE"):
        order(2, "Buy", 10, 10**10 + 1, asset="WBTC", currency="USD")
