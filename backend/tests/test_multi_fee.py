"""Every participant of a multi-maker direct match pays the same, non-zero service fee.

User decision 2026-12-01 ("적용해"): the minimum-fee rule also applies to several counter orders.
Fee f is capped by paid_direct_cost // n (n = taker + makers), 3% of the smallest net saving, every
participant's signed cap, price room and floor margin. The leg cash vector maximizes f and then
stays L1-closest to allocate()'s payments (ties: lexicographically lower).
"""

import itertools
import random
import time

import pytest

from conftest import UNIT, terms as signed_terms
from backend.app.economics.bounds import CostBreakdown, Terms, allocate
from backend.app.economics import fees as fees_module
from backend.app.optimizer import search as search_module
from backend.app.optimizer.search import Entry, compare
from backend.app.quote_engine.market import synthetic_snapshot


def run(actors, floors=(1, 1, 1), caps=("100000",) * 3, paid=9000, sizes=(600, 400)):
    taker_order = signed_terms(actors[0], True, maxServiceFee=caps[0], minSaving=str(floors[0]))
    makers = [
        Entry(
            str(i),
            signed_terms(actors[i + 1], False, x, maxServiceFee=caps[i + 1], minSaving=str(floors[i + 1])),
            x * UNIT,
            i,
        )
        for i, x in enumerate(sizes)
    ]
    market = synthetic_snapshot(first_approval=False)
    market.paid_direct_cost = paid
    result = compare(Entry("a", taker_order, 1000 * UNIT, 10), makers, market, int(time.time()))
    return next(c for c in result["candidates"] if c["kind"] == "MULTI_ORDER_MATCH")


def nets(c):
    return [int(s["conservativeSaving"]) for s in c["savings"]]


def fees(c):
    return [int(s["costs"]["service"]) for s in c["savings"]]


@pytest.fixture
def spy(monkeypatch):
    seen = []
    real = getattr(search_module, "multi_price", None)

    def recording(taker, makers, residual, payments, caps, paid):
        out = real(taker, makers, residual, payments, caps, paid)
        seen.append((list(payments), caps, paid, out))
        return out

    if real is not None:
        monkeypatch.setattr(search_module, "multi_price", recording)
    return seen


def test_normal_two_makers_keep_allocate_payments_and_pay_an_equal_fee(actors, spy):
    c = run(actors)
    assert c["eligible"]
    assert spy, "the multi-maker fee path must run"
    payments, caps, paid, (chosen, fee) = spy[0]
    assert chosen == payments  # room for everyone: nothing moves
    assert [int(f["cash"]) for f in c["fills"]] == payments
    gains = [n + fee for n in nets(c)]
    assert fees(c) == [fee] * 3
    assert fee == min(paid // 3, 3 * min(gains) // 100, *caps) == 3000


def test_constrained_leg_moves_and_the_other_stays(actors, spy):
    c = run(actors, floors=(1, 150000, 1))
    assert c["eligible"] and spy
    payments, _, _, (chosen, fee) = spy[0]
    assert fee >= 1 and fees(c) == [fee] * 3
    # The second maker's price is moved; the first keeps allocate()'s amount.
    assert chosen[0] == payments[0] and chosen[1] != payments[1]
    assert all(n >= max(1, f) for n, f in zip(nets(c), (1, 150000, 1)))


def test_no_room_overall_is_not_eligible(actors):
    c = run(actors, floors=(1, 304710, 304710))
    assert not c["eligible"] and c["reason"] == "FEE_ROOM_UNAVAILABLE"


@pytest.mark.parametrize("who", [0, 1, 2])
def test_explicit_zero_cap_on_one_participant_is_not_eligible(actors, who):
    caps = ["100000"] * 3
    caps[who] = "0"
    c = run(actors, caps=tuple(caps))
    assert not c["eligible"] and c["reason"] == "FEE_ROOM_UNAVAILABLE"


def test_unknown_operator_cost_is_not_eligible(actors):
    for paid in (None, 0):
        c = run(actors, paid=paid)
        assert not c["eligible"] and c["reason"] == "FEE_ROOM_UNAVAILABLE"


def multi(taker, legs, residual, payments, caps, paid):
    fn = getattr(fees_module, "multi_price", None)  # absent before the multi-maker fee rule
    return fn(taker, legs, residual, payments, caps, paid) if fn else (payments, 0)


def free(upper):
    return CostBreakdown(0, 0, 0, 0, 0, upper, 0, 0, 0)


def brute(all_terms, residual, caps, paid, payments, total_gain):
    """Best fee over every cash vector whose participants all keep a gain of at least 34."""
    k = len(all_terms) - 1
    legs = []
    for t in all_terms[1:]:
        net0 = t.net_saving(0)
        legs.append(
            [
                g - net0 if t.selling else net0 - g
                for g in range(34, total_gain - 34 * k + 1)
            ]
        )

    def fee_at(cash):
        grosses = [sum(cash) + residual, *cash]
        gains = [t.net_saving(g) for t, g in zip(all_terms, grosses)]
        rooms = [
            (g - t.limit if t.selling else t.limit - g) - t.cost.upper
            for t, g in zip(all_terms, grosses)
        ]
        if any(c < 1 for c in cash) or min(rooms) < 0:
            return 0
        if any(g < max(1, t.min_saving) for g, t in zip(gains, all_terms)):
            return 0
        return max(
            0,
            min(
                paid // len(all_terms),
                3 * min(gains) // 100,
                *(min(cap, t.max_cost - t.cost.upper) for t, cap in zip(all_terms, caps)),
                *rooms,
                *(g - max(1, t.min_saving) for g, t in zip(gains, all_terms)),
            ),
        )

    best, winners = 0, []
    for cash in itertools.product(*legs):
        f = fee_at(list(cash))
        if f > best:
            best, winners = f, []
        if f == best and f > 0:
            winners.append(list(cash))
    pick = min(winners, key=lambda v: (sum(abs(a - b) for a, b in zip(v, payments)), v), default=None)
    return best, pick, fee_at


def random_case(rng, makers):
    selling = rng.random() < 0.5
    n = makers + 1
    residual = rng.choice([0, 0, rng.randint(1, 30)])
    uppers = [rng.randint(0, 3) for _ in range(n)]

    def side(sell, benchmark, upper, floor):
        limit = benchmark - rng.randint(-5, 60) if sell else benchmark + rng.randint(-5, 60)
        return Terms("x", sell, benchmark, free(upper), limit, floor, upper + rng.randint(0, 300))

    maker_bench = [rng.randint(100, 140) for _ in range(makers)]
    target = 34 * n + rng.randint(-15, 25)  # total net saving before the fee
    cashish = sum(maker_bench)
    # taker gain = (+/-)(gross - benchmark) - upper; the sum of every gain equals `target`
    if selling:
        taker_bench = cashish + residual - sum(uppers) - target
    else:
        taker_bench = cashish + residual + sum(uppers) + target
    floors = [rng.randint(0, 12) for _ in range(n)]
    taker = side(selling, taker_bench, uppers[0], floors[0])
    legs = [
        side(not selling, b, uppers[i + 1], floors[i + 1]) for i, b in enumerate(maker_bench)
    ]
    caps = [rng.choice([rng.randint(1, 20), 10**6, 10**6]) for _ in range(n)]
    paid = rng.choice([rng.randint(1, 120), rng.randint(60, 400)])
    return taker, legs, residual, caps, paid


@pytest.mark.parametrize("makers,rounds", [(2, 700), (3, 250)])
def test_property_fee_is_the_brute_force_maximum_and_vector_is_closest(makers, rounds):
    rng = random.Random(20261201 + makers)
    checked = moved = ineligible = 0
    for _ in range(rounds):
        taker, legs, residual, caps, paid = random_case(rng, makers)
        payments = allocate(taker, legs, residual)
        if payments is None:
            continue
        all_terms = (taker, *legs)
        total_gain = sum(
            t.net_saving(g) for t, g in zip(all_terms, (sum(payments) + residual, *payments))
        )
        cash, fee = multi(taker, legs, residual, payments, caps, paid)
        best, pick, fee_at = brute(all_terms, residual, caps, paid, payments, total_gain)
        if best < 1:
            assert fee < 1, (taker, legs, residual, caps, paid, payments)
            ineligible += 1
            continue
        assert fee == best and cash == pick, (taker, legs, residual, caps, paid, payments)
        grosses = (sum(cash) + residual, *cash)
        gains = [t.net_saving(g) for t, g in zip(all_terms, grosses)]
        assert 1 <= fee <= min(paid // len(all_terms), 3 * min(gains) // 100, *caps)
        assert all(g - fee >= max(1, t.min_saving) for g, t in zip(gains, all_terms))
        assert fee_at(cash) == fee
        checked += 1
        moved += cash != payments
    assert checked > 40 and moved > 5 and ineligible > 5
