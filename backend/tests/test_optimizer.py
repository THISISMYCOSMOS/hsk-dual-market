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
    assert int(r["smallestEconomicFillTested"]) in grid[1:]
    assert int(r["smallestEconomicFillTested"]) > 1
    limited = compare(a, b, m, 0, Search(max_combinations=1, sizes=grid))
    assert limited["truncated"] and limited["selected"] == r["selected"]
    assert not r["globalOptimum"]


def test_permission_and_immediate(actors):
    a, b = books(actors, [600], timing="IMMEDIATE", allowPartial=True)
    assert compare(a, b, synthetic_snapshot(), 0)["selected"] is None
    a, b = books(
        actors, [], allowDex=True, allowFallback=True, minSaving="0", timing="IMMEDIATE", priority="SPEED"
    )
    assert compare(a, b, synthetic_snapshot(), 0)["selected"]["kind"] == "DEX_ONLY"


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
    from backend.app.economics.fees import pair_price

    cost = CostBreakdown(1, 1, 1, 0, 0, 0, 0, 0, 0)
    seller = Terms("seller", True, 900, cost, 905, floor, 30)
    buyer = Terms("buyer", False, 1110, cost, 1100, 2, 25)
    t, m = (seller, buyer) if sell else (buyer, seller)
    residual = 11  # primary's separate DEX cash leg
    caps = [cap, 10]
    initial = allocate(t, [m], residual)[0]
    price, fee = pair_price(t, m, residual, initial, caps, expense)

    # Independent integer price sweep, including each user's price headroom.
    def score(cash):
        values = [cash + residual, cash]
        gains = [term.net_saving(gross) for term, gross in zip((t, m), values)]
        room = [
            (gross - term.limit if term.selling else term.limit - gross)
            - term.cost.upper
            for term, gross in zip((t, m), values)
        ]
        fee_room = [g - max(1, term.min_saving) for g, term in zip(gains, (t, m))]
        if min(*room, *fee_room) < 0:
            return None
        # Proposal 2-3: post-fee split within 3% of the post-fee total (1 unit indivisible).
        gap, total = abs(gains[0] - gains[1]), sum(gains)
        if gap > 1 and 100 * gap > 3 * total:
            return None
        split_cap = total if gap <= 1 else (3 * total - 100 * gap) // 6
        charge = min(
            expense // 2,
            3 * min(gains) // 100,
            *caps,
            *room,
            *fee_room,
            t.max_cost - t.cost.upper,
            m.max_cost - m.cost.upper,
            split_cap,
        )
        return (sum(gains) - 2 * charge, -abs(gains[0] - gains[1])), charge

    feasible = [value for cash in range(1, 1200) if (value := score(cash)) is not None]
    if not feasible:
        # Signed floors leave no price inside the band: the engine must reject the pair.
        gains = [term.net_saving(g) for term, g in zip((t, m), (price + residual, price))]
        assert fee == 0 and 100 * abs(gains[0] - gains[1]) > 3 * sum(gains)
        return
    objective, actual_fee = score(price)
    assert objective == max(value[0] for value in feasible)
    assert actual_fee == fee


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


def test_signed_minimum_forcing_split_beyond_3pct_is_rejected(actors):
    # Proposal 2-3: the post-fee split must stay within 3% of the post-fee total. The buyer's
    # signed 0.5 USDT floor forces 148052 / 500000, so the direct match is not executable.
    taker, makers = books(actors, [1000])
    makers = [
        replace(
            makers[0], order=makers[0].order.model_copy(update={"minSaving": "500000"})
        )
    ]
    result = compare(taker, makers, synthetic_snapshot(), int(time.time()))
    assert result["selected"] is None
    direct = next(c for c in result["candidates"] if c["kind"] == "DIRECT_MATCH")
    assert not direct["eligible"] and direct["reason"] == "BENEFIT_SPLIT_DEVIATION"


def split_within_band(nets):
    # Independent restatement: |a - b| <= 3% (a + b), or the indivisible 1 micro-unit.
    a, b = nets[0], sum(nets[1:])
    return a + b > 0 and (abs(a - b) <= 1 or 100 * abs(a - b) <= 3 * (a + b))


@pytest.mark.parametrize("sell", [True, False])
@pytest.mark.parametrize("floor", [1, 300000, 333000, 340000, 500000])
@pytest.mark.parametrize("expense,cap", [(None, 0), (10000, 100000), (10**6, 10**6)])
def test_selected_split_stays_within_3pct_after_fees(actors, sell, floor, expense, cap):
    taker, makers = books(actors, [1000], sell, maxServiceFee=str(cap))
    makers = [
        replace(
            makers[0],
            order=makers[0].order.model_copy(
                update={"minSaving": str(floor), "maxServiceFee": str(cap)}
            ),
        )
    ]
    market = synthetic_snapshot(first_approval=False)
    market.paid_direct_cost = expense
    chosen = compare(taker, makers, market, int(time.time()))["selected"]
    # A floor near the balanced half (324026) stays executable; far above it is rejected.
    assert (chosen is not None) == (floor <= 333000)
    if chosen:
        nets = [int(s["conservativeSaving"]) for s in chosen["savings"]]
        assert split_within_band(nets) and min(nets) >= 1
        assert nets[1] >= floor
        # The fee was lowered or waived rather than breaking the band.
        fee = int(chosen["savings"][0]["costs"]["service"])
        assert all(int(s["costs"]["service"]) == fee for s in chosen["savings"])
