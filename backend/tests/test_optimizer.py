from dataclasses import replace
import time
import pytest
from conftest import UNIT, terms
from backend.app.optimizer.search import Entry, Search, compare
from backend.app.quote_engine.market import synthetic_snapshot
from backend.app.economics.bounds import CostBreakdown


def books(actors, sizes, sell=True, **kw):
    taker = terms(actors[0], sell, **kw)
    return Entry("a", taker, int(taker.fixedAmount), 10), [
        Entry(str(i), terms(actors[i + 1], not sell, x), x * UNIT, i) for i, x in enumerate(sizes)
    ]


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
def test_matched(actors, sell, sizes, flags, expected):
    a, b = books(actors, sizes, sell, **flags)
    r = compare(a, b, synthetic_snapshot(), int(time.time()))
    c = r["selected"]
    assert c["kind"] == expected
    assert all(int(s["conservativeSaving"]) > 0 for s in c["savings"])
    assert sum(int(f["fixed"]) for f in c["fills"]) + int(c["dexFixed"]) + int(c["remaining"]) == a.remaining
    if expected == "PARTIAL_AND_KEEP":
        assert c["savings"][0]["dexGross"] == str(synthetic_snapshot().quote(sell, int(c["fixedFilled"])))


def test_limits(actors):
    a, b = books(actors, [1000], limitAmount="200000000")
    assert compare(a, b, synthetic_snapshot(), 0)["selected"] is None
    a, b = books(actors, [1000])
    a = replace(a, order=a.order.model_copy(update={"minSaving": str(10**20)}))
    assert compare(a, b, synthetic_snapshot(), 0)["selected"] is None


def test_cost_upper_and_losing_maker(actors):
    a, b = books(actors, [1000])
    m = synthetic_snapshot()
    m.costs = lambda *_: None
    r = compare(a, b, m, 0)
    assert r["selected"] is None
    assert all(c["reason"] == "COST_BOUND_UNKNOWN" for c in r["candidates"])
    m.costs = lambda id_, *_: CostBreakdown(0, 0, 0, 0, 0, 0, 0, 10**9 if id_ != "a" else 0, 0)
    assert compare(a, b, m, 0)["selected"] is None


def test_grid_and_budget(actors):
    a, b = books(actors, [1000])
    grid = (1, UNIT, 10 * UNIT, 100 * UNIT)
    m = synthetic_snapshot()
    r = compare(a, b, m, 0, Search(sizes=grid))
    # Measured MOCK costs (settlement fee + first approval) make every grid fill below the full
    # 1000 WHSK uneconomic; before them 1 WHSK and up already paid.
    assert int(r["smallestEconomicFillTested"]) == 1000 * UNIT
    limited = compare(a, b, m, 0, Search(max_combinations=1, sizes=grid))
    assert limited["truncated"] and limited["selected"] == r["selected"]
    assert not r["globalOptimum"]


def test_permission_and_immediate(actors):
    a, b = books(actors, [600], timing="IMMEDIATE", allowPartial=True)
    assert compare(a, b, synthetic_snapshot(), 0)["selected"] is None
    a, b = books(
        actors, [], allowDex=True, allowFallback=True, minSaving="0", timing="IMMEDIATE", priority="SPEED"
    )
    assert compare(a, b, synthetic_snapshot(), 0)["selected"] is None


def test_rounding_and_string_boundary(actors):
    import pydantic

    assert terms(actors[0], fixedAmount="3", limitAmount="5").limit(1) == 2
    assert terms(actors[0], False, fixedAmount="3", limitAmount="5").limit(1) == 1
    for v in [0, 1, 1.5, "01", "-1", str(2**256)]:
        with pytest.raises(pydantic.ValidationError):
            terms(actors[0], fixedAmount=v)


@pytest.mark.parametrize("sell", [True, False])
@pytest.mark.parametrize("floor", [1, 43, 104])
@pytest.mark.parametrize("expense,cap", [(0, 20), (40, 0), (2, 1), (40, 20)])
def test_direct_price_matches_exhaustive_net_then_gap(sell, floor, expense, cap):
    from backend.app.economics.bounds import Terms, allocate
    from backend.app.economics.fees import price_with_fees

    cost = CostBreakdown(1, 1, 1, 0, 0, 0, 0, 0, 0)
    seller = Terms("seller", True, 900, cost, 905, floor, 30)
    buyer = Terms("buyer", False, 1110, cost, 1100, 2, 25)
    t, m = (seller, buyer) if sell else (buyer, seller)
    residual = 11  # primary's separate DEX cash leg
    caps = [cap, 10]
    solution, reason = price_with_fees(t, [m], residual, caps, expense, 0)
    scores = []
    for fee in range(min(expense, caps[0]) + 1):
        second = expense - fee
        if second > caps[1]:
            continue
        for cash in range(800, 1150):
            gains = []
            for term, gross, f in ((t, cash + residual, fee), (m, cash, second)):
                gain = term.net_saving(gross) - f
                room = gross - term.limit if term.selling else term.limit - gross
                if gain < max(1, term.min_saving) or term.cost.upper + f > min(term.max_cost, room):
                    break
                gains.append(gain)
            if len(gains) == 2:
                scores.append((sum(gains), -abs(gains[0] - gains[1])))
    if scores:
        terms_, (price,) = solution
        gains = [term.net_saving(gross) for term, gross in zip(terms_, (price + residual, price))]
        assert (sum(gains), -abs(gains[0] - gains[1])) == max(scores)
    else:
        assert solution is None and reason


def test_multi_price_redistributes_when_small_buy_leg_reaches_one():
    from backend.app.economics.bounds import Terms, allocate

    free = CostBreakdown(*(0,) * 9)
    seller = Terms("s", True, 100, free, 1, 1, 0)
    buyers = [
        Terms("b1", False, 3, free, 2, 1, 0),
        Terms("b2", False, 1000, free, 999, 1, 0),
    ]
    cash = allocate(seller, buyers, 0)
    assert min(cash) >= 1
    assert (
        abs(
            seller.net_saving(sum(cash))
            - sum(b.net_saving(p) for b, p in zip(buyers, cash))
        )
        <= 1
    )


def test_signed_minimum_forces_unequal_but_profitable_direct_fill(actors):
    taker, makers = books(actors, [1000])
    makers = [
        replace(
            makers[0], order=makers[0].order.model_copy(update={"minSaving": "500000"})
        )
    ]
    result = compare(taker, makers, synthetic_snapshot(), int(time.time()))
    chosen = result["selected"]
    assert chosen["kind"] == "DIRECT_MATCH"
    assert [int(s["conservativeSaving"]) for s in chosen["savings"]] == [105984, 500000]  # measured MOCK costs: fee 38648 + approvals 2x1880 + 2x50
