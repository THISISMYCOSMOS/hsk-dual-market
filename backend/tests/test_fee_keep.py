"""allocate() prices stay when they already allow a fee (user decision, 2026-12-01).

"한쪽 여유가 없을 때만 서명 한도 안에서 가격을 옮긴다": multi_price / pair_price return allocate()'s
prices unchanged when the fee at them is >= MIN_SERVICE_FEE_MICRO; only when one side has no room
there do they maximize the fee over the signed limits, as before. The hard-coded numbers below were
computed with the c4dbf7f algorithm.
"""

import itertools
import math
import random

import pytest

from backend.app.economics.bounds import CostBreakdown, Terms, allocate
from backend.app.economics.fees import MIN_SERVICE_FEE_MICRO, multi_price, pair_price


def free(upper):
    return CostBreakdown(0, 0, 0, 0, 0, upper, 0, 0, 0)


def T(selling, benchmark, upper, limit, floor, max_cost):
    return Terms("x", selling, benchmark, free(upper), limit, floor, max_cost)


def test_multi_keeps_allocate_payments_when_they_allow_a_fee():
    taker = T(False, 602, 2, 644, 4, 20)
    makers = [T(True, 129, 2, 79, 1, 108), T(True, 106, 2, 68, 8, 187)]
    caps, paid = [30, 10**6, 30], 349
    payments = allocate(taker, makers, 0)
    assert payments == [218, 202]
    # c4dbf7f: multi_price(...) == ([231, 208], 3); the max-fee vector took the taker's share.
    assert multi_price(taker, makers, 0, payments, caps, paid) == ([218, 202], 2)


def test_pair_keeps_balanced_when_it_allows_a_fee():
    taker = T(True, 5017, 39, 4928, 99, 56)
    maker = T(False, 5371, 38, 5592, 137, 41)
    caps, paid = [142, 148], 165
    balanced = allocate(taker, [maker], 0)[0]
    assert balanced == 5194
    # c4dbf7f: pair_price(...) == (5193, 3).
    assert pair_price(taker, maker, 0, balanced, caps, paid) == (5194, 2)


def test_pair_moves_only_when_a_side_has_no_room_at_the_allocate_price():
    taker = T(True, 5421, 36, 5516, 0, 114)
    maker = T(False, 5727, 40, 5980, 141, 41)
    caps, paid, residual = [156, 10**6], 16, 22
    balanced = allocate(taker, [maker], residual)[0]
    assert balanced == 5546
    # The maker floor leaves no fee room at 5546; c4dbf7f and the new rule both give (5545, 1).
    assert pair_price(taker, maker, residual, balanced, caps, paid) == (5545, 1)


def test_multi_moves_only_when_a_leg_has_no_room_at_the_allocate_payments():
    taker = T(True, 103, 1, 105, 3, 236)
    makers = [T(False, 108, 0, 165, 6, 232), T(False, 115, 0, 159, 10, 253)]
    caps, paid = [19, 13, 16], 70
    payments = allocate(taker, makers, 0)
    assert payments == [80, 83]
    # No fee at [80, 83]; c4dbf7f and the new rule both give ([74, 81], 1).
    assert multi_price(taker, makers, 0, payments, caps, paid) == ([74, 81], 1)


def fee_for(all_terms, grosses, caps, paid):
    """Independent fee at given gross amounts; 0 when any limit or floor is violated."""
    gains = [t.net_saving(g) for t, g in zip(all_terms, grosses)]
    rooms = [
        (g - t.limit if t.selling else t.limit - g) - t.cost.upper
        for t, g in zip(all_terms, grosses)
    ]
    if min(rooms) < 0 or any(g < max(1, t.min_saving) for g, t in zip(gains, all_terms)):
        return 0
    return max(
        0,
        min(
            (paid or 0) // len(all_terms),
            3 * min(gains) // 100,
            *(min(c, t.max_cost - t.cost.upper) for t, c in zip(all_terms, caps)),
            *rooms,
            *(g - max(1, t.min_saving) for g, t in zip(gains, all_terms)),
        ),
    )


def random_case(rng, makers):
    selling = rng.random() < 0.5
    n = makers + 1
    residual = rng.choice([0, 0, rng.randint(1, 30)])
    uppers = [rng.randint(0, 3) for _ in range(n)]
    floors = [rng.choice([rng.randint(0, 12), rng.randint(0, 80)]) for _ in range(n)]

    def side(sell, benchmark, upper, floor):
        limit = benchmark - rng.randint(-5, 80) if sell else benchmark + rng.randint(-5, 80)
        return T(sell, benchmark, upper, limit, floor, upper + rng.randint(0, 300))

    maker_bench = [rng.randint(100, 140) for _ in range(makers)]
    target = 34 * n + rng.randint(-15, 150 if makers < 3 else 100)  # total net saving before the fee
    cashish = sum(maker_bench)
    if selling:
        taker_bench = cashish + residual - sum(uppers) - target
    else:
        taker_bench = cashish + residual + sum(uppers) + target
    taker = side(selling, taker_bench, uppers[0], floors[0])
    legs = [side(not selling, b, uppers[i + 1], floors[i + 1]) for i, b in enumerate(maker_bench)]
    caps = [rng.choice([rng.randint(1, 30), rng.randint(1, 200), 10**6]) for _ in range(n)]
    paid = rng.choice([rng.randint(1, 120), rng.randint(60, 900), rng.randint(300, 900)])
    return taker, legs, residual, caps, paid


def brute_today(all_terms, residual, caps, paid, payments):
    """c4dbf7f's choice: the maximum fee, then the vector L1-closest to payments, then lower."""
    k = len(all_terms) - 1
    total = sum(
        t.net_saving(g) for t, g in zip(all_terms, (sum(payments) + residual, *payments))
    )
    legs = []
    for t in all_terms[1:]:
        net0 = t.net_saving(0)
        legs.append(
            [g - net0 if t.selling else net0 - g for g in range(34, total - 34 * k + 1)]
        )
    if math.prod(map(len, legs)) > 150_000:
        return None  # too large to enumerate here
    best, winners = 0, []
    for cash in itertools.product(*legs):
        if min(cash) < 1:
            continue
        f = fee_for(all_terms, (sum(cash) + residual, *cash), caps, paid)
        if f > best:
            best, winners = f, []
        if f == best and f > 0:
            winners.append(list(cash))
    pick = min(
        winners, key=lambda v: (sum(abs(a - b) for a, b in zip(v, payments)), v), default=None
    )
    return best, pick


@pytest.mark.parametrize("makers,rounds", [(1, 1500), (2, 700), (3, 400)])
def test_property_allocate_prices_win_when_they_allow_a_fee(makers, rounds):
    rng = random.Random(20261202 + makers)
    kept = moved = ineligible = 0
    for _ in range(rounds):
        taker, legs, residual, caps, paid = random_case(rng, makers)
        payments = allocate(taker, legs, residual)
        if payments is None:
            continue
        all_terms = (taker, *legs)
        ctx = (taker, legs, residual, caps, paid, payments)
        at_allocate = (
            fee_for(all_terms, (sum(payments) + residual, *payments), caps, paid)
            if min(payments) >= 1
            else 0
        )
        if makers == 1:
            price, fee = pair_price(taker, legs[0], residual, payments[0], caps, paid)
            cash = [price]
        else:
            cash, fee = multi_price(taker, legs, residual, payments, caps, paid)
        if at_allocate >= MIN_SERVICE_FEE_MICRO:
            assert cash == payments and fee == at_allocate, ctx
            kept += 1
        else:
            brute = brute_today(all_terms, residual, caps, paid, payments)
            if brute is None:
                continue
            best, pick = brute
            if best < MIN_SERVICE_FEE_MICRO:
                assert fee < MIN_SERVICE_FEE_MICRO, ctx
                ineligible += 1
                continue
            assert fee == best and cash == pick, ctx
            moved += 1
        grosses = (sum(cash) + residual, *cash)
        gains = [t.net_saving(g) for t, g in zip(all_terms, grosses)]
        assert 1 <= fee <= min(caps)
        assert fee == fee_for(all_terms, grosses, caps, paid)
        assert all(g - fee >= max(1, t.min_saving) for g, t in zip(gains, all_terms))
    assert kept > 10 and moved > 2 and ineligible > 3, (kept, moved, ineligible)
