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
def test_direct_price_keeps_even_split_and_fee_matches_independent_caps(sell, floor, expense, cap):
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
        charge = min(
            expense // 2,
            3 * min(gains) // 100,
            *caps,
            *room,
            *fee_room,
            t.max_cost - t.cost.upper,
            m.max_cost - m.cost.upper,
        )
        return (sum(gains) - 2 * charge, -abs(gains[0] - gains[1])), charge

    # Without a split limit the price is the even split the signed limits allow; the fee is
    # the independent minimum of every cap at that price (the old repricing to cut the fee is gone).
    # 2026-12-01: the price moves inside both signed limits only to reach a larger fee.
    objective, actual_fee = score(price)
    assert actual_fee == fee
    assert price == initial or fee > score(initial)[1]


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


def test_signed_minimum_forcing_uneven_split_is_still_eligible(actors):
    # The 3% split rule was removed 2026-12-01. The buyer's signed 0.5 USDT floor forces
    # 148052 / 500000 (far uneven); both sides still beat the DEX, so the match is eligible.
    taker, makers = books(actors, [1000])
    makers = [
        replace(
            makers[0], order=makers[0].order.model_copy(update={"minSaving": "500000"})
        )
    ]
    result = compare(taker, makers, synthetic_snapshot(), int(time.time()))
    direct = next(c for c in result["candidates"] if c["kind"] == "DIRECT_MATCH")
    assert direct["eligible"] and direct["reason"] != "BENEFIT_SPLIT_DEVIATION"
    nets = [int(r["conservativeSaving"]) for r in direct["savings"]]
    assert all(n > 0 for n in nets) and nets[1] >= 500000


@pytest.mark.parametrize("sell", [True, False])
@pytest.mark.parametrize("floor", [1, 300000, 333000, 340000, 500000])
@pytest.mark.parametrize("expense,cap", [(None, 0), (10000, 100000), (10**6, 10**6)])
def test_selected_nets_positive_and_meet_floors_after_fees(actors, sell, floor, expense, cap):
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
    if expense is None or cap == 0:  # 2026-12-01: no confirmed cost or explicit cap 0, no fee room
        assert chosen is None
        return
    # No split limit: every floor the pair can honour stays executable.
    assert chosen is not None
    nets = [int(s["conservativeSaving"]) for s in chosen["savings"]]
    assert min(nets) >= 1 and nets[1] >= floor
    if chosen:
        # One common fee on both sides.
        fee = int(chosen["savings"][0]["costs"]["service"])
        assert all(int(s["costs"]["service"]) == fee for s in chosen["savings"])
