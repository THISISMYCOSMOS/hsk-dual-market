"""The 3% benefit-split rule was removed on 2026-12-01 (user decision).

A direct match settles whenever BOTH sides beat the DEX pool after every cost and each side
meets its own signed minimum net saving. How unevenly the benefit is split never blocks it.
"""

from dataclasses import replace
import time
import pytest
from conftest import UNIT, terms
from backend.app.optimizer.search import Entry, compare
from backend.app.quote_engine.market import synthetic_snapshot

SPLIT_CODE = "BENEFIT_SPLIT_DEVIATION"


def run(actors, sizes=(1000,), sell=True, taker_floor=1, maker_floor=1, cap=0, allow_dex=False):
    """Taker sells (or buys) 1000; one counterparty per size. Returns (result, direct-or-best)."""
    flags = dict(allowDex=True) if allow_dex else {}
    taker_terms = terms(actors[0], sell, maxServiceFee=str(cap), minSaving=str(taker_floor), **flags)
    taker = Entry("a", taker_terms, int(taker_terms.fixedAmount), 10)
    makers = []
    for i, x in enumerate(sizes):
        o = terms(actors[i + 1], not sell, x, maxServiceFee=str(cap), minSaving=str(maker_floor))
        makers.append(Entry(str(i), o, x * UNIT, i))
    market = synthetic_snapshot(first_approval=False)
    return compare(taker, makers, market, int(time.time()))


def candidate(result, kind):
    return next(c for c in result["candidates"] if c["kind"] == kind)


def nets(c):
    return [int(s["conservativeSaving"]) for s in c["savings"]]


def total_surplus(actors, sell=True):
    # Surplus before any service fee (a signed cap makes the fee non-zero; add it back).
    c = candidate(run(actors, sell=sell, cap=10**6), "DIRECT_MATCH")
    return sum(nets(c)) + 2 * int(c["savings"][0]["costs"]["service"])


@pytest.mark.parametrize("cap", [0, 10**6])
@pytest.mark.parametrize("sell", [True, False])
def test_recorded_uneven_hybrid_case_is_eligible_and_selected(actors, sell, cap):
    # Shape of the recorded fork case (EXECUTION.md): the taker sells 1000 and may use the DEX
    # for the rest, the other side takes 600 and signs a 0.22 USDT minimum. The gap is far above 3%.
    r = run(actors, sizes=(600,), sell=sell, maker_floor=220000, cap=cap, allow_dex=True)
    hybrid = candidate(r, "HYBRID_MATCH")
    if cap == 0:  # 2026-12-01: no signed fee cap means no room for the minimum service fee
        assert not hybrid["eligible"] and hybrid["reason"] == "FEE_ROOM_UNAVAILABLE"
        assert r["selected"] is None
        return
    assert hybrid["eligible"] and hybrid["reason"] != SPLIT_CODE
    assert r["selected"] is not None and r["selected"]["kind"] == "HYBRID_MATCH"
    a, b = nets(r["selected"])
    assert a >= 1 and b >= 220000
    assert 100 * abs(a - b) > 3 * (a + b)  # the split really is beyond the old 3% band


@pytest.mark.parametrize("cap", [0, 10**6])
@pytest.mark.parametrize("sell", [True, False])
def test_direct_with_forced_far_uneven_split_is_selected(actors, sell, cap):
    r = run(actors, sell=sell, maker_floor=600000, cap=cap)
    direct = candidate(r, "DIRECT_MATCH")
    if cap == 0:  # 2026-12-01: no signed fee cap means no room for the minimum service fee
        assert not direct["eligible"] and direct["reason"] == "FEE_ROOM_UNAVAILABLE"
        assert r["selected"] is None
        return
    assert direct["eligible"] and direct["reason"] != SPLIT_CODE
    assert r["selected"]["kind"] == "DIRECT_MATCH"
    a, b = nets(direct)
    assert a >= 1 and b >= 600000 and 100 * abs(a - b) > 3 * (a + b)


@pytest.mark.parametrize("sell", [True, False])
def test_side_with_net_saving_not_above_zero_is_not_eligible(actors, sell):
    # The counterparty floor takes the whole surplus except `left` micro-units for the taker.
    total = total_surplus(actors, sell)
    ok = run(actors, sell=sell, maker_floor=total - 1)
    # 2026-12-01: leaving the taker exactly 1 unit also leaves no room for the minimum fee.
    assert candidate(ok, "DIRECT_MATCH")["reason"] == "FEE_ROOM_UNAVAILABLE" and ok["selected"] is None
    for floor in (total, total + 1):
        r = run(actors, sell=sell, maker_floor=floor)
        direct = candidate(r, "DIRECT_MATCH")
        assert not direct["eligible"] and direct["reason"] != SPLIT_CODE
        assert r["selected"] is None or r["selected"]["kind"] != "DIRECT_MATCH"


@pytest.mark.parametrize("sell", [True, False])
def test_side_below_its_signed_minimum_is_not_eligible(actors, sell):
    # Both signed minimums together are exactly the surplus (eligible, huge gap) or one unit more.
    total = total_surplus(actors, sell)
    fits = run(actors, sell=sell, taker_floor=total // 10, maker_floor=total - total // 10)
    direct = candidate(fits, "DIRECT_MATCH")
    # 2026-12-01: no signed fee cap (cap 0) leaves no room for the minimum service fee.
    assert not direct["eligible"] and direct["reason"] == "FEE_ROOM_UNAVAILABLE"
    r = run(actors, sell=sell, taker_floor=total // 10, maker_floor=total - total // 10 + 1)
    direct = candidate(r, "DIRECT_MATCH")
    assert not direct["eligible"] and direct["reason"] != SPLIT_CODE
    assert r["selected"] is None or r["selected"]["kind"] != "DIRECT_MATCH"


@pytest.mark.parametrize("cap", [0, 10**6])
@pytest.mark.parametrize("floor", [1, 200000])
@pytest.mark.parametrize("sell", [True, False])
def test_even_split_price_is_kept_when_inside_both_limits(actors, sell, floor, cap):
    r = run(actors, sell=sell, taker_floor=floor, maker_floor=floor, cap=cap)
    chosen = r["selected"]
    if cap == 0:  # 2026-12-01: no signed fee cap means no room for the minimum service fee
        assert chosen is None
        assert candidate(r, "DIRECT_MATCH")["reason"] == "FEE_ROOM_UNAVAILABLE"
        return
    assert chosen["kind"] == "DIRECT_MATCH"
    a, b = nets(chosen)
    assert abs(a - b) <= 1 and min(a, b) >= floor
    fee = {s["costs"]["service"] for s in chosen["savings"]}
    assert len(fee) == 1 and fee != {"0"}
