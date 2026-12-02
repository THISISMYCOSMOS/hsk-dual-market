import json
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from eth_account import Account
from backend.app.institutional.demo import (
    DemoMarket,
    PEERS,
    SELL_FLOOR,
    BUY_CEILING,
    intent,
)
from backend.app.institutional.private import seal, signed
from backend.app.quote_engine.window import collect
from backend.app.quote_engine.market import synthetic_snapshot
from backend.app.optimizer.search import Search, select_candidate
from conftest import terms
from backend.app.optimizer.search import Entry


def fixture(scenario="direct", **update):
    now = int(time.time())
    owner = Account.create()
    market = DemoMarket(owner.address, scenario, now)
    options = dict(
        peers=list(PEERS), routes=["Institution", "Market Maker"]
    )
    order = intent(
        market.book.scope,
        "A",
        "Sell",
        10000,
        SELL_FLOOR,
        now + 300,
        **(options | update),
    )
    return market, owner, order, now


def encrypted(market, owner, order):
    return seal(signed(order, owner), market.book.descriptor()["publicKey"])


@pytest.mark.parametrize(
    "case,labels",
    [
        ("direct", ["Institution", "Institution"]),
        ("mixed", ["Institution", "Market Maker"]),
        ("costly", ["Market Maker"]),
    ],
)
def test_routing(case, labels):
    m, a, o, now = fixture(case)
    env = encrypted(m, a, o)
    result = m.route(env, now)
    assert [l["label"] for l in result["legs"]] == labels
    if case == "direct":
        assert (
            result["seller"] == 25.8
            and result["buyer"] is None
            and result["details"]["net"] == 77985.7
        )
    with pytest.raises(ValueError):
        m.route(env, now)


def test_permissions_and_remaining():
    m, a, o, now = fixture(peers=["B", "D"], routes=["Market Maker"])
    assert m.route(encrypted(m, a, o), now)["legs"] == [
        {"label": "Market Maker", "qty": 10000}
    ]
    second = o.model_copy(
        update=dict(nonce=secrets.token_hex(16), id=secrets.token_hex(16))
    )
    assert m.route(encrypted(m, a, second), now)["status"] == "No Better Route"


@pytest.mark.parametrize(
    "edit",
    [
        "qty",
        "price",
        "asset",
        "quoteCurrency",
        "salt",
        "sig",
        "expiry",
        "hash",
        "scope",
    ],
)
def test_integrity(edit):
    m, a, o, now = fixture()
    payload = signed(o, a)
    if edit == "sig":
        payload = signed(o, Account.create())
    elif edit == "hash":
        payload["commitment"] = "00" * 32
    else:
        payload["order"][edit] = {
            "qty": 1,
            "price": 2,
            "asset": "USDT",
            "quoteCurrency": "USDT",
            "salt": "00" * 32,
            "expiry": now,
            "scope": "X",
        }[edit]
    with pytest.raises(ValueError, match="PRIVATE_ORDER_REJECTED"):
        m.route(seal(payload, m.book.descriptor()["publicKey"]), now)


def test_encrypted_api(app, caplog, monkeypatch):
    client = TestClient(app)
    user = Account.create()
    assert (
        client.post(
            "/institutional/sessions",
            json={"signer": user.address, "requireAttestation": True},
        ).status_code
        == 409
    )
    assert client.post("/institutional/sessions", json={"signer": user.address, "scenario": "rfq"}).status_code == 422
    session = client.post(
        "/institutional/sessions", json={"signer": user.address}
    ).json()
    assert session["mode"] == "Private demo" and session["attested"] is False
    o = intent(
        session["scope"],
        "A",
        "Sell",
        10000,
        SELL_FLOOR,
        session["expires"],
        peers=list(PEERS),
        routes=["Institution", "Market Maker"],
    )
    envelope = seal(signed(o, user), session["publicKey"]).hex()

    def forbidden(*args, **kwargs):
        pytest.fail("external planner/network call")

    monkeypatch.setattr("socket.socket.connect", forbidden)
    body = {"ciphertext": envelope}
    assert client.post("/institutional/route", json=body).status_code == 401
    headers = {"Authorization": "Bearer " + session["token"]}
    with ThreadPoolExecutor(2) as pool:
        replies = list(
            pool.map(
                lambda _: client.post(
                    "/institutional/route", headers=headers, json=body
                ),
                range(2),
            )
        )
    assert sorted(r.status_code for r in replies) == [200, 409]
    output = (
        caplog.text
        + "".join(r.text for r in replies)
        + client.get("/orderbook").text
        + client.get("/agent/events").text
    )
    for secret in [o.salt, o.id, o.nonce, user.key.hex(), session["token"], envelope]:
        assert secret not in output


def test_expired_order_rejected():
    m, a, o, now = fixture()
    with pytest.raises(ValueError):
        m.route(encrypted(m, a, o), o.expiry)


def test_partial_quote_window(actors):
    m = synthetic_snapshot()
    source = m.quote

    def slow(sell, qty):
        if not sell:
            time.sleep(0.25)
        return source(sell, qty)

    m.quote = slow
    a, b = (
        Entry(str(i), o, int(o.fixedAmount), i)
        for i, o in enumerate([terms(actors[0]), terms(actors[1], False)])
    )
    start = time.monotonic()
    available = collect(lambda: m, a, [b], int(time.time()), Search(), seconds=0.08)
    assert time.monotonic() - start < 0.23
    assert (
        available.quote(True, a.remaining) > 0
        and available.quote(False, b.remaining) == 0
    )


def test_joint_policy(actors):
    o = terms(actors[0])
    entry = Entry("a", o, 10, 0)

    def c(first, total):
        return dict(
            eligible=True,
            kind="DIRECT_MATCH",
            fixedFilled="10",
            fills=[{}],
            savings=[
                {"conservativeSaving": str(first)},
                {"conservativeSaving": str(total - first)},
            ],
            totalConservativeSavingUSDT=str(total),
        )

    a, b = c(100, 195), c(99, 201)
    assert select_candidate(entry, [a, b]) == b
    skewed, balanced = c(1, 200), c(99, 200)
    assert select_candidate(entry, [skewed, balanced]) == balanced
    higher_partial = c(1, 201) | {"kind": "PARTIAL_AND_KEEP", "fixedFilled": "9"}
    assert select_candidate(entry, [balanced, higher_partial]) == higher_partial
    fast = Entry(entry.id, o.model_copy(update={"priority": "SPEED"}), 10, 0)
    assert select_candidate(fast, [balanced, higher_partial]) == higher_partial


def test_live_fees_need_signed_caps_and_confirmed_expense(actors):
    from backend.app.optimizer.search import compare
    from backend.app.orderbook.signatures import typed_data, recover
    from conftest import sign

    m = synthetic_snapshot()
    now = int(time.time())

    def selected(cap):
        orders = [
            terms(actors[0], maxServiceFee=cap),
            terms(actors[1], False, maxServiceFee=cap),
        ]
        entries = [
            Entry(str(i), o, int(o.fixedAmount), i) for i, o in enumerate(orders)
        ]
        return compare(entries[0], entries[1:], m, now)["selected"]

    m.paid_direct_cost = 0  # MOCK now measures the settlement cost; zero expense means zero fee
    assert all(s["costs"]["service"] == "0" for s in selected("100")["savings"])
    m.paid_direct_cost = 149
    m.minimum_operator_profit = 4
    rows = selected("100")["savings"]
    assert sum(int(r["costs"]["service"]) for r in rows) == 153
    assert min(int(r["conservativeSaving"]) for r in rows) >= 1
    assert selected("5") is None
    assert selected(None) is None
    m.paid_direct_cost = None
    assert selected("100") is None
    order = terms(actors[0], maxServiceFee="5")
    with pytest.raises(ValueError):
        recover(
            typed_data(order.model_copy(update={"maxServiceFee": "6"})),
            sign(actors[0], order).signature,
            order.maker,
        )


def test_retail_previews_respect_precision_costs_and_replay(app):
    client = TestClient(app)

    def preview(**values):
        return client.post(
            "/retail/preview", json={"mode": "simulation", "amount": "1000", **values}
        )

    assert preview(scenario="direct").json()["legs"] == [
        {"label": "Direct", "qty": 1000}
    ]
    assert preview(amount="600.25").json()["legs"] == [
        {"label": "Direct", "qty": 600},
        {"label": "DEX", "qty": 0.25},
    ]
    assert preview(amount="0.000000000000000001").json()["total"] is None
    assert preview(amount="0").status_code == 422
    original = preview(scenario="costly").json()
    assert original["total"] == 0 and original["referenceLegs"] == [{"label":"DEX","qty":1000}] and original["legs"] == []
    assert original["details"]["referenceOnly"] and original["details"]["referenceNet"] > 0
    assert preview(mode="replay", amount="999").json()["total"] is None
    assert preview(mode="replay").json()["total"] == 0.28893984


def test_live_quote_is_hash_pinned_and_does_not_hold_after_early_replies():
    import asyncio
    import httpx
    from eth_abi import encode
    from backend.app.quote_engine.live import FACTORY, POOL, pinned_quote

    block = "0x" + "ef" * 32
    requests = []

    def handler(req):
        batch = json.loads(req.content)
        requests.append(batch)
        if len(requests) == 1:
            values = ["0xb1", {"number": "0x100", "hash": block}]
        else:
            assert all(
                call["params"][1] == {"blockHash": block, "requireCanonical": True}
                for call in batch
            )
            values = [
                "0x"
                + encode(
                    ["uint256", "uint160", "uint32", "uint256"],
                    [80000000, 2**95, 1, 20],
                ).hex(),
                FACTORY,
                POOL,
                "0x12",
                "0x6",
            ]
        return httpx.Response(
            200,
            json=[{"id": i, "result": v} for i, v in reversed(list(enumerate(values)))],
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await pinned_quote(client, True, 1000 * 10**18)

    assert asyncio.run(run())[0] == 80000000 and len(requests) == 2


def test_private_preview_cannot_fill():
    market, owner, order, now = fixture()
    envelope = encrypted(market, owner, order)
    remaining = market.book.remaining.copy()
    quote = market.route(envelope, now, preview=True)
    assert market.book.remaining == remaining and not market.adapter.accepted
    assert order.id not in market.book.sealed
    assert quote["total"] == market.route(envelope, now)["total"] == 25.8


@pytest.mark.parametrize("side", ["Sell", "Buy"])
def test_rotating_books_follow_signed_limits_and_costs(side):
    from backend.app.api.retail import preview, Preview

    for i in range(5):
        req = Preview(
            mode="simulation", scenario="showcase", amount="1000", side=side, sample=i
        )
        retail = preview(req)
        itemized = retail["routeCosts"]
        assert itemized["total"] == pytest.approx(
            sum(v for k, v in itemized.items() if k not in {"total", "benchmark"})
        )
        assert retail["total"] == retail["seller"] + retail["buyer"] > 0
        assert len(retail["legs"]) == (1 if i == 4 else 2)
        if i < 4:
            assert not preview(req.model_copy(update={"allowDex": False}))["legs"]
        owner = Account.create()
        now = int(time.time())
        market = DemoMarket(owner.address, "showcase", now, i)
        order = intent(
            market.book.scope,
            "A",
            side,
            10000,
            SELL_FLOOR if side == "Sell" else BUY_CEILING,
            now + 60,
            peers=list(PEERS),
            routes=["Institution", "Market Maker"],
        )
        institutional = market.route(encrypted(market, owner, order), now)
        net, baseline = (institutional["details"][k] for k in ("net", "baseline"))
        assert institutional["total"] == pytest.approx(
            net - baseline if side == "Sell" else baseline - net
        )
        assert institutional["total"] > 0 and institutional["asset"] == "USD"
        assert institutional["unit"] == "HKD"
        costs = institutional["routeCosts"]
        assert costs["total"] == institutional["details"]["quoteCost"]
        assert costs["total"] == pytest.approx(
            costs["service"] + costs["settlement"] + costs["network"]
        )
        assert len(institutional["legs"]) == (1 if i == 4 else 2)


def test_private_preorder_restarts_retry_and_expiry(tmp_path, monkeypatch):
    log = tmp_path / "orders.jsonl"
    monkeypatch.setenv("HSK_ORDER_LOG", str(log))
    from backend.app.institutional.preorders import Preorders
    from backend.app.orderbook.store import Store

    db = "sqlite:///" + str(tmp_path / "orders.db")
    original = Preorders(Store(db))
    owner = Account.create()
    now = int(time.time())

    def place(token, price, expiry):
        market = DemoMarket(owner.address, "direct", now, defer_book=True)
        order = intent(
            market.book.scope,
            "A",
            "Buy",
            10000,
            price,
            expiry,
            timing="LIMIT",
            peers=list(PEERS),
            routes=["Institution", "Market Maker"],
        )
        envelope = seal(signed(order, owner), market.book.descriptor()["publicKey"])
        with pytest.raises(ValueError):
            market.route(envelope, now)
        first = original.submit(token, market, envelope, now)
        assert original.submit(token, market, envelope, now) == first
        return first

    assert place("immediate", 7810000, now + 60)["status"] == "FILLED"
    assert place("resting", 7800000, now + 7200)["status"] == "OPEN"
    assert place("expires", 7000000, now + 3)["status"] == "OPEN"
    original.store.engine.dispose()
    resumed = Preorders(Store(db))
    assert resumed.get("other") is None
    resumed.step(now + 3605)
    result = resumed.get("resting")
    assert result["status"] == "FILLED"
    assert result["result"]["details"]["net"] <= 78000
    assert resumed.get("expires")["status"] == "EXPIRED"
    resumed.step(now + 3610)
    assert resumed.get("resting") == result
    rows = [json.loads(line) for line in log.read_text().splitlines()]
    steps = [r["event"] for r in rows if r["trace_id"] == resumed.id("resting")]
    assert steps.index("ORDER_OPEN") < steps.index("CONDITIONS_RECHECKED") < steps.index("ORDER_FILLED")
    assert steps.count("ORDER_FILLED") == 1
    assert any(r["event"] == "ORDER_EXPIRED" and r["trace_id"] == resumed.id("expires") for r in rows)


@pytest.mark.parametrize("scenario,filled", [("direct", True), ("rfq", False)])
def test_restore_stored_v2_preorder(scenario, filled):
    from eth_account.messages import encode_defunct
    from eth_utils import keccak
    from backend.app.institutional.preorders import Preorders

    market, owner, order, now = fixture()
    fields = order.model_copy(update={"timing": "LIMIT"}).model_dump()
    fields["rfq"] = ["D", "E"]
    raw = json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()
    digest = keccak(b"HSK Private FX Intent v2\0" + raw)
    payload = dict(order=fields, commitment=digest.hex(),
                   signature=owner.sign_message(encode_defunct(primitive=digest)).signature.hex())
    envelope = seal(payload, market.book.descriptor()["publicKey"])
    with pytest.raises(ValueError):
        market.route(envelope, now, preorder=True)
    request = dict(signer=owner.address, scope=market.book.scope, key=bytes(market.book.key).hex(),
                   envelope=envelope.hex(), sample=0, scenario=scenario)
    result = Preorders(None).evaluate(request, now, 0)
    assert bool(result["legs"]) == filled


def test_legacy_open_order_can_trade_in_shared_book(tmp_path, caplog):
    from sqlalchemy import select

    from backend.app.api.main import create_app
    from backend.app.institutional.preorders import Preorders
    from backend.app.models.tables import private_preorders
    from backend.app.orderbook.store import Store

    url = "sqlite:///" + str(tmp_path / "institutional.db")
    legacy = Preorders(Store(url))
    now = int(time.time())
    expiry = now + 3600
    owner = Account.create()

    def envelope(scope, public_key, side, qty, price):
        order = intent(
            scope, "A", side, qty, price, expiry,
            asset="WETH", quoteCurrency="HKD", timing="LIMIT",
            peers=["B", "C", "D", "E"], routes=["Institution", "Market Maker"],
        )
        return seal(signed(order, owner), public_key)

    old_views = {}
    for token, price in (("old-open", 2500000), ("old-filled", 2200000)):
        market = DemoMarket(owner.address, "showcase", now, defer_book=True)
        keys = market.book.descriptor()
        old_views[token] = legacy.submit(
            token, market, envelope(keys["scope"], keys["publicKey"], "Sell", 10000, price), now,
        )
    assert old_views["old-open"]["status"] == "OPEN"
    assert old_views["old-filled"]["status"] == "FILLED"
    unreadable = legacy.id("old-unreadable")
    with legacy.store.write() as conn:
        conn.execute(private_preorders.insert().values(
            id=unreadable, status="OPEN", created=now, next_check=now, expiry=expiry,
            request="g1.broken", view=legacy.pack(old_views["old-open"]),
        ))
    legacy.store.engine.dispose()

    def authenticated(token):
        return {"Authorization": "Bearer " + token}

    with TestClient(create_app(url, "MOCK", run_worker=False)) as client:
        path = "/institutional/preorders"
        depth = "/institutional/orderbook?asset=WETH&quoteCurrency=HKD"
        assert client.get(path).status_code == 404
        assert client.get(path, headers=authenticated("old-unreadable")).status_code == 404
        assert "Could not restore 1 legacy institutional orders" in caplog.text
        assert client.get(path, headers=authenticated("old-filled")).json() == old_views["old-filled"]
        assert client.get(depth).json()["asks"] == [{"price": "25000", "quantity": "1"}]
        session = client.post(
            "/institutional/sessions", json={"signer": owner.address, "purpose": "preorder"},
        ).json()
        body = {"ciphertext": envelope(
            session["scope"], session["publicKey"], "Buy", 8000, 2500000,
        ).hex()}
        buy = client.post(path, headers=authenticated(session["token"]), json=body).json()
        sell = client.get(path, headers=authenticated("old-open")).json()
        assert buy["status"] == "FILLED"
        assert sell["filledQuantity"] == "0.8"
        assert sell["remainingQuantity"] == "0.2"
        assert buy["fills"] == sell["fills"]
        assert client.post(path, headers=authenticated(session["token"]), json=body).json() == buy
        assert client.get(depth).json()["asks"] == [{"price": "25000", "quantity": "0.2"}]

    with TestClient(create_app(url, "MOCK", run_worker=False)) as restarted:
        assert restarted.get(path, headers=authenticated("old-open")).json() == sell
    with legacy.store.engine.connect() as conn:
        assert conn.scalar(select(private_preorders.c.request).where(private_preorders.c.id == unreadable)) == "g1.broken"


def test_signed_official_limit_api_validates_and_matches_exact_btc_cash(app):
    seller, buyer = Account.create(), Account.create()
    expiry = int(time.time()) + 3600

    with TestClient(app) as client:
        path = "/institutional/preorders"
        depth = "/institutional/orderbook?asset=BTC&quoteCurrency=USD"

        def terms(owner, side, qty, price, purpose="preorder"):
            session = client.post(
                "/institutional/sessions", json={"signer": owner.address, "purpose": purpose},
            ).json()
            order = intent(
                session["scope"], "A", side, qty, price, expiry,
                asset="BTC", quoteCurrency="USD", timing="LIMIT",
                peers=list(PEERS), routes=["Institution", "Market Maker"],
            )
            headers = {"Authorization": "Bearer " + session["token"]}
            body = {"ciphertext": seal(signed(order, owner), session["publicKey"]).hex()}
            return headers, body

        invalid_headers, invalid = terms(seller, "Sell", 10, 6_000_001)
        response = client.post(path, headers=invalid_headers, json=invalid)
        assert response.status_code == 422
        assert response.json()["detail"] == "ORDER_NOTIONAL_OUT_OF_RANGE"
        assert client.get(depth).json()["asks"] == []

        wrong_headers, wrong = terms(seller, "Sell", 20, 6_000_001, purpose="trading")
        assert client.post("/institutional/route", headers=wrong_headers, json=wrong).status_code == 409
        assert client.get(depth).json()["asks"] == []

        sell_headers, sell = terms(seller, "Sell", 20, 6_000_001)
        assert client.post(path, headers=sell_headers, json=sell).json()["status"] == "OPEN"
        assert client.get(depth).json()["asks"] == [{"price": "60000.01", "quantity": "0.0002"}]

        buy_headers, buy = terms(buyer, "Buy", 20, 6_000_002)
        buy_receipt = client.post(path, headers=buy_headers, json=buy).json()
        sell_receipt = client.get(path, headers=sell_headers).json()
        assert buy_receipt["status"] == sell_receipt["status"] == "FILLED"
        assert buy_receipt["fills"] == sell_receipt["fills"]
        assert len(buy_receipt["fills"]) == 1
        assert buy_receipt["fills"][0]["notional"] == "12.000002"
        assert client.get(depth).json()["asks"] == []
        assert client.get(depth).json()["bids"] == []


def test_failed_delivery_start_leaves_the_book_untouched():
    market, owner, order, now = fixture()

    class Refusing:
        network = "Mock"

        def check(self, taker, keys=None, approval=None):
            raise ValueError("ONE_SHOT_SCOPE")

        def start(self, taker, plan, keys, summary, approval=None):
            raise ValueError("ONE_SHOT_SCOPE")

    env = encrypted(market, owner, order)
    remaining = market.book.remaining.copy()
    with pytest.raises(ValueError, match="ONE_SHOT_SCOPE"):
        market.route(env, now, delivery=Refusing())
    assert {k: v for k, v in market.book.remaining.items() if k in remaining} == remaining
    assert market.book.remaining[order.id] == order.qty
    assert not market.adapter.accepted


def test_relay_releases_the_side_only_when_nothing_settled():
    from fastapi import HTTPException
    from backend.app.institutional.relay import DemoRelay

    def boom(*args):
        raise RuntimeError("rpc down")

    relay = DemoRelay("Local EVM", boom, lambda side: None, ["Sell"])
    market, owner, order, now = fixture()
    delivery = relay.authorize(relay.code, "t1")
    taker = type("T", (), dict(side="Sell", qty=10000, asset="USD", quoteCurrency="HKD"))
    delivery.start(taker, None, {}, {"side": "Sell", "details": {}}, {"signature": "0x"})
    relay.jobs["t1"][1].exception()
    assert relay.result("Bearer t1")["status"] == "Failed"
    assert "Sell" in relay.available_sides


def resting_preorder(store, now, price=7800000, token="resting"):
    from backend.app.institutional.preorders import Preorders

    owner = Account.create()
    market = DemoMarket(owner.address, "direct", now, defer_book=True)
    order = intent(
        market.book.scope, "A", "Buy", 10000, price, now + 7200, timing="LIMIT",
        peers=list(PEERS), routes=["Institution", "Market Maker"],
    )
    envelope = seal(signed(order, owner), market.book.descriptor()["publicKey"])
    preorders = Preorders(store)
    status = preorders.submit(token, market, envelope, now)["status"]
    assert status == ("FILLED" if price >= 7810000 else "OPEN")
    return preorders


def test_copied_preorder_folder_does_not_reveal_orders(tmp_path, tmp_path_factory, monkeypatch):
    import shutil
    from backend.app.institutional.preorders import Preorders
    from backend.app.orderbook.store import Store

    data = tmp_path / "state"
    data.mkdir()
    now = int(time.time())
    preorders = resting_preorder(Store("sqlite:///" + str(data / "orders.db")), now, 7810000, "filled")
    assert preorders.get("filled")["status"] == "FILLED"
    preorders.store.engine.dispose()
    copy = tmp_path / "copy"
    shutil.copytree(data, copy)
    assert not [p.name for p in copy.iterdir() if "key" in p.name]
    # Someone holding only the copied folder has no key for the TEE key and envelope stored there.
    monkeypatch.setenv("HSK_PRIVATE_PREORDER_KEY_DIR", str(tmp_path_factory.mktemp("thief")))
    # The stored receipt cannot be read without the key kept outside the copied folder.
    assert Preorders(Store("sqlite:///" + str(copy / "orders.db"))).get("filled") is None


def test_preorder_key_moves_out_of_database_folder_and_rechecks(tmp_path, monkeypatch):
    from backend.app.institutional.preorders import Preorders, storage_key
    from backend.app.orderbook.store import Store

    monkeypatch.setenv("HSK_ORDER_LOG", str(tmp_path / "orders.jsonl"))
    data = tmp_path / "state"
    data.mkdir()
    legacy = data / "orders.db.preorder-key"
    key = secrets.token_bytes(32)
    legacy.write_bytes(key)
    db = "sqlite:///" + str(data / "orders.db")
    now = int(time.time())
    first = resting_preorder(Store(db), now)
    # The earlier key next to the database is moved, not discarded: existing records still decrypt.
    assert not legacy.exists()
    first.store.engine.dispose()
    resumed = Preorders(Store(db))
    assert storage_key(resumed.store) == key
    assert resumed.get("resting") is None  # open orders are served by the shared book, not this receipt reader
    resumed.step(now + 3605)
    assert resumed.get("resting")["status"] == "FILLED"


def test_storage_key_refuses_the_database_folder(tmp_path, monkeypatch):
    from backend.app.institutional.preorders import storage_key
    from backend.app.orderbook.store import Store

    monkeypatch.setenv("HSK_PRIVATE_PREORDER_KEY_DIR", str(tmp_path / "keys"))
    with pytest.raises(ValueError, match="PRIVATE_PREORDER_KEY_BESIDE_DATABASE"):
        storage_key(Store("sqlite:///" + str(tmp_path / "orders.db")))
