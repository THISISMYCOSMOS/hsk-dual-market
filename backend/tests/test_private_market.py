import json
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from eth_account import Account
from backend.app.economics.fees import common_fee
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


@pytest.fixture(autouse=True)
def preorder_keys(tmp_path_factory, monkeypatch):
    # Storage keys live outside the database folder; keep test keys out of the user's home.
    monkeypatch.setenv(
        "HSK_PRIVATE_PREORDER_KEY_DIR", str(tmp_path_factory.mktemp("preorder-keys"))
    )


def fixture(scenario="direct", **update):
    now = int(time.time())
    owner = Account.create()
    market = DemoMarket(owner.address, scenario, now)
    options = dict(
        peers=list(PEERS), routes=["Institution", "Market Maker"], rfq=["D", "E"]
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
    "case,labels,requests",
    [
        ("direct", ["Institution", "Institution"], 0),
        ("mixed", ["Institution", "Market Maker"], 0),
        ("costly", ["Market Maker"], 0),
        ("rfq", ["Institution", "Market Maker"], 2),
        ("no-response", [], 2),
    ],
)
def test_routing(case, labels, requests):
    m, a, o, now = fixture(case)
    env = encrypted(m, a, o)
    result = m.route(env, now)
    assert [l["label"] for l in result["legs"]] == labels
    assert result["details"]["rfqs"] == requests
    if case == "direct":
        assert (
            result["seller"] == 25.8
            and result["buyer"] is None
            and result["details"]["net"] == 77985.7
        )
    if case == "rfq":
        assert (
            result["details"]["rfqVolume"] == 8000
            and result["details"]["unfilledRecipients"] == 1
        )
        assert result["seller"] is None
    if case == "no-response":
        assert result["status"] == "No Better Route" and result["total"] is None
    with pytest.raises(ValueError):
        m.route(env, now)


def test_permissions_and_remaining():
    m, a, o, now = fixture(peers=["B", "D"], rfq=[], routes=["Market Maker"])
    assert m.route(encrypted(m, a, o), now)["legs"] == [
        {"label": "Market Maker", "qty": 10000}
    ]
    second = o.model_copy(
        update=dict(nonce=secrets.token_hex(16), id=secrets.token_hex(16))
    )
    assert m.route(encrypted(m, a, second), now)["status"] == "No Better Route"
    with pytest.raises(ValueError):
        m.adapter.request(o, 100, ["C"])
    with pytest.raises(ValueError):
        m.adapter.request(o, 100, list(PEERS))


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
    session = client.post(
        "/institutional/sessions", json={"signer": user.address}
    ).json()
    assert session["mode"] == "Simulated TEE" and session["attested"] is False
    o = intent(
        session["scope"],
        "A",
        "Sell",
        10000,
        SELL_FLOOR,
        session["expires"],
        peers=list(PEERS),
        routes=["Institution", "Market Maker"],
        rfq=[],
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


def test_rfq_one_shot_and_expiry():
    m, a, o, now = fixture("no-response")
    m.adapter.request(o, 10, ["D", "E"])
    with pytest.raises(ValueError, match="ALREADY_SENT"):
        m.adapter.request(o, 10, ["D"])
    with pytest.raises(ValueError):
        m.route(encrypted(m, a, o), o.expiry)


def test_fee_caps():
    assert common_fee([10000, 10000], [1, 1], [999, 999], 1001) == 300
    assert common_fee([10000, 10000], [1, 1], [999, 999], 11) == 5
    assert common_fee([10000, 10000], [1, 1], [4, 999], 1000) == 4
    assert common_fee([10000, 10000], [9998, 1], [999, 999], 1000) == 2
    assert common_fee([103, 97], [1, 1], [9, 9], 1000) == 2
    assert common_fee([104, 96], [1, 1], [9, 9], 1000) == 2
    assert common_fee([10000, 0], [1, 0], [999, 999], 1000) is None
    assert common_fee([90, 200], [91, 1], [999, 999], 1000) is None
    assert common_fee([100, 100], [1, 1], [9, 9], None) == 0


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
        return compare(entries[0], entries[1:], m, now)["selected"]["savings"]

    assert all(s["costs"]["service"] == "0" for s in selected("100"))
    m.paid_direct_cost = 149
    # Repricing can reach a lower policy fee than the midpoint. Check the
    # amount at the selected price, including the floor of the 3% cap.
    for cap in ("100", "5"):
        rows = selected(cap)
        gains = [int(row["conservativeSaving"]) for row in rows]
        assert min(gains) == 33
        assert all(s["costs"]["service"] == "0" for s in rows)
        assert sum(gains) == sum(int(r["conservativeSaving"]) for r in selected(None))
    assert all(s["costs"]["service"] == "0" for s in selected(None))
    order = terms(actors[0], maxServiceFee="5")
    with pytest.raises(ValueError):
        recover(
            typed_data(order.model_copy(update={"maxServiceFee": "6"})),
            sign(actors[0], order).signature,
            order.maker,
        )


def test_mock_rfq_payload_discloses_only_residual_and_pair():
    from dataclasses import asdict

    m, a, o, now = fixture("no-response")
    received = []

    def receive(peer, request):
        received.append((peer, asdict(request)))

    m.adapter.respond = receive
    m.route(encrypted(m, a, o), now)
    assert sorted(received) == [
        (p, {"asset": "USD/HKD", "side": "Sell", "quantity": 4000}) for p in ["D", "E"]
    ]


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


def test_private_preview_cannot_fill_or_solicit():
    for scenario in ("rfq", "direct"):
        market, owner, order, now = fixture(scenario)
        envelope = encrypted(market, owner, order)
        remaining = market.book.remaining.copy()
        quote = market.route(envelope, now, preview=True)
        assert market.book.remaining == remaining and not market.adapter.accepted
        assert not market.adapter.disclosures and quote["details"]["rfqs"] == 0
        assert order.id not in market.book.sealed
        trade = market.route(envelope, now)
        if scenario == "rfq":
            assert not quote["legs"] and trade["details"]["rfqs"] == 2
        else:
            assert quote["total"] == trade["total"] == 25.8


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
            rfq=[],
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
            rfq=[],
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


def proposal_order(scenario, **update):
    from backend.app.institutional.demo import PROPOSAL_FLOOR

    now = int(time.time())
    owner = Account.create()
    market = DemoMarket(owner.address, scenario, now)
    options = dict(
        peers=list(PEERS), routes=["Institution", "Market Maker"], rfq=["D", "E"]
    )
    order = intent(
        market.book.scope,
        "A",
        "Sell",
        10000,
        PROPOSAL_FLOOR,
        now + 300,
        asset="X",
        quoteCurrency="USD",
        **(options | update),
    )
    return market.route(encrypted(market, owner, order), now)


def test_proposal_case_reproduces_route_comparison():
    # Proposal 3-3 and image 05: B+C $998,600 best, B+D $997,800, D $996,000, E $995,000.
    result = proposal_order("proposal")
    comparison = result["routeComparison"]
    assert [(r["route"], r["gross"], r["selected"]) for r in comparison["rows"]] == [
        ("B + C", 998600, True),
        ("B + D", 997800, False),
        ("D", 996000, False),
        ("E", 995000, False),
    ]
    assert result["total"] == result["seller"] == comparison["extraVsBaseline"] == 2600
    assert comparison["baseline"] == "D" and result["details"]["rfqs"] == 0
    assert result["details"]["net"] == 998600 and result["routeCosts"]["total"] == 0
    assert result["asset"] == "X" and result["unit"] == "USD"
    assert comparison["note"] == "Virtual quotes, before costs. Not real institutional results."


def test_proposal_residual_requests_only_the_unmatched_volume():
    # Image 06: 8,000 direct, 2,000 by one RFQ to D and E: external request volume down 80%.
    result = proposal_order("proposal-residual")
    comparison = result["routeComparison"]
    assert [l["qty"] for l in result["legs"]] == [6000, 2000, 2000]
    assert comparison["directQty"] == 8000 and comparison["marketMakerQty"] == 2000
    assert comparison["externalRequestQty"] == 2000
    assert comparison["externalRequestReductionPct"] == 80
    assert result["details"]["rfqs"] == 2 and result["details"]["net"] == 998200


def test_proposal_scenario_rejects_other_pairs():
    now = int(time.time())
    owner = Account.create()
    market = DemoMarket(owner.address, "proposal", now, defer_book=True)
    order = intent(
        market.book.scope, "A", "Sell", 10000, SELL_FLOOR, now + 300,
        peers=list(PEERS), routes=["Institution", "Market Maker"], rfq=[],
    )
    with pytest.raises(ValueError, match="SCENARIO_PAIR_MISMATCH"):
        market.route(encrypted(market, owner, order), now)


def resting_preorder(store, now):
    from backend.app.institutional.preorders import Preorders

    owner = Account.create()
    market = DemoMarket(owner.address, "direct", now, defer_book=True)
    order = intent(
        market.book.scope, "A", "Buy", 10000, 7800000, now + 7200, timing="LIMIT",
        peers=list(PEERS), routes=["Institution", "Market Maker"], rfq=[],
    )
    envelope = seal(signed(order, owner), market.book.descriptor()["publicKey"])
    preorders = Preorders(store)
    assert preorders.submit("resting", market, envelope, now)["status"] == "OPEN"
    return preorders


def test_copied_preorder_folder_does_not_reveal_orders(tmp_path, tmp_path_factory, monkeypatch):
    import shutil
    from nacl.exceptions import CryptoError
    from backend.app.institutional.preorders import Preorders
    from backend.app.orderbook.store import Store

    data = tmp_path / "state"
    data.mkdir()
    now = int(time.time())
    preorders = resting_preorder(Store("sqlite:///" + str(data / "orders.db")), now)
    preorders.store.engine.dispose()
    copy = tmp_path / "copy"
    shutil.copytree(data, copy)
    assert not [p.name for p in copy.iterdir() if "key" in p.name]
    # Someone holding only the copied folder has no key for the TEE key and envelope stored there.
    monkeypatch.setenv("HSK_PRIVATE_PREORDER_KEY_DIR", str(tmp_path_factory.mktemp("thief")))
    with pytest.raises(CryptoError):
        Preorders(Store("sqlite:///" + str(copy / "orders.db"))).get("resting")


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
    assert resumed.get("resting")["status"] == "OPEN"
    resumed.step(now + 3605)
    assert resumed.get("resting")["status"] == "FILLED"


def test_storage_key_refuses_the_database_folder(tmp_path, monkeypatch):
    from backend.app.institutional.preorders import storage_key
    from backend.app.orderbook.store import Store

    monkeypatch.setenv("HSK_PRIVATE_PREORDER_KEY_DIR", str(tmp_path / "keys"))
    with pytest.raises(ValueError, match="PRIVATE_PREORDER_KEY_BESIDE_DATABASE"):
        storage_key(Store("sqlite:///" + str(tmp_path / "orders.db")))
