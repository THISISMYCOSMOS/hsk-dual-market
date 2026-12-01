"""A direct match never settles with a zero service fee (user decision, 2026-12-01).

The fee stays the proposal-8 minimum (half the operator cost, 3% of the smaller net saving, each
side's signed fee cap) and must leave each side its signed minimum. The cash price stays at
allocate()'s price when that already allows a fee; only otherwise it moves inside both signed limits
to the price that maximizes that fee, closest to the even split.
"""

import importlib.util
import random
from dataclasses import replace
from pathlib import Path

import time

import pytest

from conftest import UNIT, terms as signed_terms
from backend.app.economics.bounds import CostBreakdown, Terms, allocate
from backend.app.economics.fees import common_fee, pair_price
from backend.app.optimizer import search as search_module
from backend.app.optimizer.search import Entry, Search, compare
from backend.app.quote_engine.market import synthetic_snapshot
from backend.app.schemas.orders import Order, USDT, WHSK

# The orders of scripts/demo/compare_retail_policy.py, copied here: role_tests.py stages only
# backend/, so a test must not load files from scripts/ (2026-12-01 gate full-suite failure).
NOW = 1_800_000_000
SIZE = 1000 * 10**18


def entry(name, number, selling, floor):
    order = Order(
        maker="0x" + f"{number:040x}",
        tokenIn=WHSK if selling else USDT,
        tokenOut=USDT if selling else WHSK,
        kind="EXACT_IN" if selling else "EXACT_OUT",
        fixedAmount=str(SIZE),
        limitAmount="79000000" if selling else "84000000",
        nonce="1",
        expiry=str(NOW + 120),
        timing="LIMIT",
        priority="SAVINGS",
        allowPartial=False,
        allowDex=False,
        allowFallback=False,
        maxCost="1000000",
        maxServiceFee="100000",
        minSaving=str(floor),
    )
    return Entry(name, order, SIZE, number)


def cost(approval=0):
    return CostBreakdown(0, 0, 0, 0, 0, approval, 0, 0, 0)


def demo_market(buyer_c_approval=0):
    market = synthetic_snapshot(first_approval=False)
    market.paid_direct_cost = 10000
    base = market.costs
    market.costs = lambda owner, route, legs: replace(
        base(owner, route, legs), approval=buyer_c_approval if owner == "buyerC" else 0
    )
    return market


def run_demo(book, market, seller_cap=None, buyer_cap=None, buyer_floor=None):
    seller = entry("seller", 1, True, 1)
    buyers = {"buyerB": entry("buyerB", 2, False, 500000), "buyerC": entry("buyerC", 3, False, 1)}
    rows = [buyers[name] for name in book]
    if seller_cap is not None:
        seller = replace(seller, order=seller.order.model_copy(update={"maxServiceFee": str(seller_cap)}))
    if buyer_cap is not None:
        rows = [replace(e, order=e.order.model_copy(update={"maxServiceFee": str(buyer_cap)})) for e in rows]
    if buyer_floor is not None:
        rows = [replace(e, order=e.order.model_copy(update={"minSaving": str(buyer_floor)})) for e in rows]
    return compare(seller, rows, market, NOW)


def direct(result):
    return next(c for c in result["candidates"] if c["kind"] == "DIRECT_MATCH")


def net(c):
    return [int(s["conservativeSaving"]) for s in c["savings"]]


def fees(c):
    return {int(s["costs"]["service"]) for s in c["savings"]}


@pytest.fixture
def spy(monkeypatch):
    seen = []
    real = search_module.pair_price

    def recording(taker, maker, residual, balanced, caps, paid):
        out = real(taker, maker, residual, balanced, caps, paid)
        seen.append((taker, maker, residual, balanced, caps, paid, out))
        return out

    monkeypatch.setattr(search_module, "pair_price", recording)
    return seen


def test_constrained_buyer_is_eligible_selected_and_pays_a_fee(spy):
    r = run_demo(["buyerB"], demo_market())
    c = direct(r)
    assert c["eligible"] and r["selected"] is c
    (taker, maker, residual, balanced, caps, paid, (price, fee)) = spy[0]
    assert fees(c) == {fee} and fee == 4325  # not cost/2: the 3% term binds on the seller (total 648492)
    seller_net, buyer_net = net(c)
    assert buyer_net >= 500000 and seller_net >= 1
    assert price != balanced and int(c["fills"][0]["cash"]) == price
    # The closest price reaching the maximum fee: one cash unit nearer to balanced loses fee.
    toward = price + (1 if balanced > price else -1)
    gains = [t.net_saving(g) for t, g in zip((taker, maker), (toward + residual, toward))]
    assert min(gains[0] - 1, gains[1] - 500000, 3 * min(gains) // 100) < 4325


def test_normal_case_keeps_the_balanced_price_and_full_fee(spy):
    r = run_demo(["buyerC"], demo_market(buyer_c_approval=1877))
    c = direct(r)
    (_, _, _, balanced, _, _, (price, fee)) = spy[0]
    assert c["eligible"] and price == balanced and fee == 5000 and fees(c) == {5000}
    assert net(c) == [318307, 318308]


def test_no_room_is_not_eligible_with_reason():
    # Surplus before the fee is 648492. A fee of 1 needs the buyer one unit above its floor and,
    # through the 3% term (3 * min // 100 >= 1), the smaller net saving to be at least 34.
    probe = direct(run_demo(["buyerB"], demo_market()))
    total = sum(net(probe)) + 2 * fees(probe).pop()
    assert total == 648492
    fits = direct(run_demo(["buyerB"], demo_market(), buyer_floor=total - 35))
    assert fits["eligible"] and fees(fits) == {1}  # the last case with room: seller 34, buyer floor + 1
    for floor in (total - 34, total - 2, total - 1):  # total itself fails earlier (INSUFFICIENT_SAVING)
        r = run_demo(["buyerB"], demo_market(), buyer_floor=floor)
        c = direct(r)
        assert not c["eligible"] and c["reason"] == "FEE_ROOM_UNAVAILABLE"
        assert r["selected"] is None or r["selected"]["kind"] != "DIRECT_MATCH"


@pytest.mark.parametrize("side", ["seller", "buyer"])
def test_signed_fee_cap_zero_on_one_side_is_not_eligible(side):
    kwargs = {"seller_cap": 0} if side == "seller" else {"buyer_cap": 0}
    r = run_demo(["buyerC"], demo_market(), **kwargs)
    c = direct(r)
    assert not c["eligible"] and c["reason"] == "FEE_ROOM_UNAVAILABLE"


@pytest.mark.parametrize("unknown", [None, 0])
def test_unknown_operator_cost_is_not_eligible(unknown):
    market = demo_market()
    market.paid_direct_cost = unknown
    r = run_demo(["buyerC"], market)
    c = direct(r)
    assert not c["eligible"] and c["reason"] == "FEE_ROOM_UNAVAILABLE"


def random_case(rng):
    selling = rng.random() < 0.5
    upper_t, upper_m = rng.randint(0, 40), rng.randint(0, 40)
    residual = rng.choice([0, 0, rng.randint(1, 300)])

    def side(sell, benchmark, upper, shift):
        # A selling side accepts at least benchmark - shift; a buying side pays at most benchmark + shift.
        limit = benchmark - shift if sell else benchmark + shift
        return Terms("x", sell, benchmark, cost(upper), limit, rng.randint(0, 150), upper + rng.randint(0, 200))

    taker = side(selling, rng.randint(5000, 6000), upper_t, rng.randint(-100, 300))
    maker = side(not selling, rng.randint(5000, 6000), upper_m, rng.randint(-100, 300))
    caps = [rng.choice([0, rng.randint(1, 400), 10**6]) for _ in range(2)]
    paid = rng.choice([None, 0, rng.randint(1, 600)])
    return taker, maker, residual, caps, paid


def limits(taker, maker, residual):
    return (
        (max(1, taker.boundary - residual), maker.boundary)
        if taker.selling
        else (max(1, maker.boundary), taker.boundary - residual)
    )


def brute_fee(taker, maker, residual, caps, paid, cash):
    terms = (taker, maker)
    gains = [t.net_saving(g) for t, g in zip(terms, (cash + residual, cash))]
    room = []
    for t, g, cap in zip(terms, (cash + residual, cash), caps):
        price_room = g - t.limit if t.selling else t.limit - g
        room.append(min(cap, t.max_cost - t.cost.upper, price_room - t.cost.upper))
    return common_fee(gains, [t.min_saving for t in terms], room, paid), gains, room


def test_property_fee_is_the_brute_force_maximum_and_price_is_closest():
    rng = random.Random(20261201)
    checked = moved = capped_out = 0
    for _ in range(4000):
        taker, maker, residual, caps, paid = random_case(rng)
        balanced = allocate(taker, [maker], residual)
        if balanced is None:
            continue
        balanced = balanced[0]
        price, fee = pair_price(taker, maker, residual, balanced, caps, paid)
        if not paid or not min(caps):
            assert fee == 0  # no room: never eligible
            capped_out += 1
            continue
        low, high = limits(taker, maker, residual)
        assert high - low <= 2000
        if low > high:
            assert fee == 0
            continue
        table = {
            cash: brute_fee(taker, maker, residual, caps, paid, cash)[0]
            for cash in range(low, high + 1)
        }
        best = max(table.values())
        if best < 1:
            assert fee < 1
            continue
        winners = [c for c, f in table.items() if f == best]
        want = min(winners, key=lambda c: (abs(c - balanced), c))
        # 2026-12-01 user decision: allocate()'s price stays when it already allows a fee.
        if low <= balanced <= high and table[balanced] >= 1:
            best, want = table[balanced], balanced
        assert fee == best and price == want, (taker, maker, residual, caps, paid, balanced)
        # Eligible: the fee respects every cap at the chosen price, and both sides keep a saving.
        _, gains, room = brute_fee(taker, maker, residual, caps, paid, price)
        assert 1 <= fee <= min(paid // 2, 3 * min(gains) // 100, *caps, *room)
        for g, floor in zip(gains, (taker.min_saving, maker.min_saving)):
            assert g - fee >= max(1, floor)
        checked += 1
        moved += price != balanced
    assert checked > 200 and moved > 10 and capped_out > 10


@pytest.mark.parametrize("sell", [True, False])
@pytest.mark.parametrize(
    "sizes,flags,expected",
    [
        ([1000], {}, "DIRECT_MATCH"),
        ([600, 400], {}, "MULTI_ORDER_MATCH"),
        ([600], {}, "PARTIAL_AND_KEEP"),
        ([600], {"allowDex": True}, "HYBRID_MATCH"),
    ],
)
def test_match_shapes_with_signed_caps(actors, sell, sizes, flags, expected):
    # The shapes of test_optimizer.py::test_matched, with a signed fee cap on every order.
    cap = dict(maxServiceFee="100000")
    taker_order = signed_terms(actors[0], sell, **cap, **flags)
    taker = Entry("a", taker_order, int(taker_order.fixedAmount), 10)
    makers = [
        Entry(str(i), signed_terms(actors[i + 1], not sell, x, **cap), x * UNIT, i)
        for i, x in enumerate(sizes)
    ]
    r = compare(taker, makers, synthetic_snapshot(), int(time.time()))
    c = r["selected"]
    assert c["kind"] == expected
    assert all(int(row["conservativeSaving"]) > 0 for row in c["savings"])
    if expected != "MULTI_ORDER_MATCH":  # multi-order settlement keeps its fee rule
        assert min(fees(c)) >= 1


def test_grid_with_signed_caps_finds_an_economic_fill(actors):
    cap = dict(maxServiceFee="100000")
    taker_order = signed_terms(actors[0], True, **cap)
    taker = Entry("a", taker_order, int(taker_order.fixedAmount), 10)
    makers = [Entry("0", signed_terms(actors[1], False, 1000, **cap), 1000 * UNIT, 0)]
    grid = (1, UNIT, 10 * UNIT, 100 * UNIT)
    r = compare(taker, makers, synthetic_snapshot(), 0, Search(sizes=grid))
    assert r["selected"] is not None and int(r["smallestEconomicFillTested"]) > 1
