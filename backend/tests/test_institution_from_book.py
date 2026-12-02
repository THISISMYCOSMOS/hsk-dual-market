"""The settlement script reads the fill the app's limit book recorded, and its mandate binds those terms."""

import secrets
import tempfile
import time

import pytest
from eth_account import Account
from fastapi.testclient import TestClient

from backend.app.api.main import create_app
from backend.app.institutional.demo import intent
from backend.app.institutional.settlement import build_mandate
from backend.app.institutional.shared_book import SharedBook
from backend.app.orderbook.store import Store
from scripts.demo.institution_from_book import read_fill


@pytest.fixture
def book_db():
    with tempfile.TemporaryDirectory() as folder:
        db = folder + "/app.db"
        with TestClient(create_app("sqlite:///" + db, "MOCK", run_worker=False)):
            pass
        yield db, SharedBook(Store("sqlite:///" + db))


def order(side, price, qty=10000, asset="USD", currency="HKD"):
    return intent("s", "A", side, qty, price, int(time.time()) + 3600, asset=asset, quoteCurrency=currency,
                  peers=["B"], routes=["Institution"], timing="LIMIT")


def test_reads_the_latest_usd_hkd_fill_with_the_taker_limit_and_maker_price(book_db):
    db, book = book_db
    book.place(secrets.token_hex(32), order("Buy", 7_800_000))
    book.place(secrets.token_hex(32), order("Sell", 7_790_000))
    fill = read_fill(db)
    assert (fill["side"], fill["fill_qty"], fill["fill_price"], fill["limit_price"]) == ("Sell", 10000, 7_800_000, 7_790_000)


def test_no_fill_stops_before_any_chain_call(book_db):
    db, book = book_db
    book.place(secrets.token_hex(32), order("Buy", 7_780_000))
    book.place(secrets.token_hex(32), order("Sell", 7_790_000))  # does not cross
    with pytest.raises(SystemExit):
        read_fill(db)


def test_picks_the_latest_usd_hkd_fill_or_the_one_asked_for(book_db):
    db, book = book_db
    book.place(secrets.token_hex(32), order("Buy", 7_800_000))
    book.place(secrets.token_hex(32), order("Sell", 7_790_000))           # fill 1 at 7.80
    book.place(secrets.token_hex(32), order("Sell", 7_795_000, qty=500))
    book.place(secrets.token_hex(32), order("Buy", 7_810_000, qty=500))   # fill 2 at 7.795, taker Buy
    book.place(secrets.token_hex(32), order("Buy", 7_500_000, qty=1, currency="USD", asset="WHSK"))
    book.place(secrets.token_hex(32), order("Sell", 7_400_000, qty=1, currency="USD", asset="WHSK"))  # not USD/HKD
    latest = read_fill(db)
    assert (latest["id"], latest["side"], latest["fill_qty"], latest["fill_price"], latest["limit_price"]) == (
        2, "Buy", 500, 7_795_000, 7_810_000)
    first = read_fill(db, 1)
    assert (first["id"], first["side"], first["fill_price"], first["limit_price"]) == (1, "Sell", 7_800_000, 7_790_000)


def test_settle_sends_the_book_fill_terms_to_the_settlement(book_db, monkeypatch, tmp_path):
    import scripts.demo.institution_from_book as script

    db, book = book_db
    book.place(secrets.token_hex(32), order("Buy", 7_800_000))
    book.place(secrets.token_hex(32), order("Sell", 7_790_000))
    fill = read_fill(db)
    token = Account.create()

    class Contract:
        address = token.address

    class Deployment:
        asset = cash = settlement = Contract()

    class Eth:
        chain_id = 133

        def get_balance(self, _):
            return 1

    class W3:
        eth = Eth()

    sent = {}
    monkeypatch.setattr(script, "ensure_deployment", lambda *a, **k: Deployment())
    monkeypatch.setattr(script, "execute", lambda *args: sent.update(args=args) or {"status": "Confirmed"})
    assert script.settle(W3(), tmp_path, False, fill) == {"status": "Confirmed"}
    _, journal, _, _, request, plan, keys, route, _, mandate, _ = sent["args"]
    assert journal == tmp_path / "fills" / "1"
    assert (request.side, request.qty, request.price, request.expiry) == ("Sell", 10000, 7_790_000, fill["expiry"])
    assert [(leg.peer, leg.qty, leg.cash) for leg in plan.legs] == [("B", 10000, 10000 * 7_800_000)]
    assert (plan.gross, plan.net, plan.costs) == (78_000_000_000, 78_000_000_000, 0)
    assert (mandate["qty"], mandate["limitPrice"], mandate["buysAsset"]) == (10000, 7_790_000, False)
    assert mandate["counterparties"] == [keys["B"].address]
    assert route[0]["bookFill"] == 1


def test_the_mandate_carries_the_screen_order_terms(book_db):
    db, book = book_db
    book.place(secrets.token_hex(32), order("Buy", 7_800_000))
    book.place(secrets.token_hex(32), order("Sell", 7_790_000))
    fill = read_fill(db)
    request = intent("book-fill-1", "A", fill["side"], fill["fill_qty"], fill["limit_price"], fill["expiry"],
                     peers=["B"], routes=["Institution"])
    peer, owner = Account.create(), Account.create()
    mandate = build_mandate(request, owner.address, peer.address, peer.address, {"B": peer.address})
    assert (mandate["buysAsset"], mandate["qty"], mandate["limitPrice"], mandate["expiry"]) == (
        False, 10000, 7_790_000, fill["expiry"])
    assert mandate["counterparties"] == [peer.address]
