"""Equal, confirmed-cost recovery in integer settlement-token units."""

# 2026-12-01 user decision: a direct match never settles with a zero service fee.
MIN_SERVICE_FEE_MICRO = 1

def common_fee(gains, floors, caps, paid_direct_cost, shares=2):
    # Positive net savings and each signed floor still apply after charging.
    if any(g < max(1, floor) for g, floor in zip(gains, floors, strict=True)):
        return None
    return max(
        0,
        min(
            (paid_direct_cost or 0) // shares,
            3 * min(gains) // 100,
            *caps,
            *(g - max(1, m) for g, m in zip(gains, floors)),
        ),
    )


def pair_price(taker, maker, residual, balanced, signed_caps, paid_direct_cost):
    """Keep `balanced` when it already allows a fee; otherwise move inside both signed limits.

    2026-12-01 user decision: the price moves only when one side has no room at allocate()'s
    price. If `balanced` lies inside the limits and its fee is >= MIN_SERVICE_FEE_MICRO it is
    returned unchanged. Otherwise the price maximizing the common fee is picked: ties go to the price closest to the even split, then to the lower price. Returns
    (price, fee); a fee below MIN_SERVICE_FEE_MICRO means the pair has no fee room."""
    if not paid_direct_cost or not min(signed_caps):
        return balanced, 0

    terms = (taker, maker)
    floors = [t.min_saving for t in terms]
    cost_caps = [
        min(cap, t.max_cost - t.cost.upper) for t, cap in zip(terms, signed_caps)
    ]

    def gains_at(cash):
        return [t.net_saving(gross) for t, gross in zip(terms, (cash + residual, cash))]

    def room_at(cash):
        rooms = []
        for t, gross in zip(terms, (cash + residual, cash)):
            price_room = gross - t.limit if t.selling else t.limit - gross
            rooms.append(price_room - t.cost.upper)
        return rooms

    def fee_at(cash):
        caps = [min(cap, room) for cap, room in zip(cost_caps, room_at(cash))]
        fee = common_fee(gains_at(cash), floors, caps, paid_direct_cost)
        assert fee is not None  # every price queried is within both signed boundaries
        return fee

    low, high = (
        (max(1, taker.boundary - residual), maker.boundary)
        if taker.selling
        else (max(1, maker.boundary), taker.boundary - residual)
    )
    if low > high:
        return balanced, 0
    if low <= balanced <= high:
        kept = fee_at(balanced)
        if kept >= MIN_SERVICE_FEE_MICRO:
            return balanced, kept
    balanced = min(max(balanced, low), high)

    # fee(cash) >= t holds iff every term below is >= its threshold. Each term is linear in
    # cash with unit slope, so the set of such prices is one interval found by bisection.
    constraints = [  # (function of cash, threshold as a function of t)
        (lambda c, i=i: gains_at(c)[i], lambda t, i=i: max(1, floors[i]) + t) for i in (0, 1)
    ] + [
        (lambda c, i=i: gains_at(c)[i], lambda t: -(-100 * t // 3)) for i in (0, 1)
    ] + [
        (lambda c, i=i: room_at(c)[i], lambda t: t) for i in (0, 1)
    ]

    def interval(t):
        if min(paid_direct_cost // 2, *cost_caps) < t:
            return None
        a, b = low, high
        for fn, need in constraints:
            thr = need(t)
            if fn(low) <= fn(high):  # nondecreasing: acceptable from some price upward
                if fn(high) < thr:
                    return None
                lo, hi = low, high
                while lo < hi:
                    mid = (lo + hi) // 2
                    lo, hi = (lo, mid) if fn(mid) >= thr else (mid + 1, hi)
                a = max(a, lo)
            else:  # nonincreasing: acceptable up to some price
                if fn(low) < thr:
                    return None
                lo, hi = low, high
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    lo, hi = (mid, hi) if fn(mid) >= thr else (lo, mid - 1)
                b = min(b, lo)
        return (a, b) if a <= b else None

    best = MIN_SERVICE_FEE_MICRO
    found = interval(best)
    if found is None:
        return balanced, 0
    top = min(paid_direct_cost // 2, *cost_caps)
    while best < top:  # the largest threshold with a non-empty interval
        mid = (best + top + 1) // 2
        trial = interval(mid)
        if trial is None:
            top = mid - 1
        else:
            best, found = mid, trial
    a, b = found
    if balanced < a:
        cash = a
    elif balanced > b:
        cash = b
    else:
        cash = balanced
    return cash, fee_at(cash)


BIG = 10**30


def multi_price(taker, makers, residual, payments, signed_caps, paid_direct_cost):
    """Equal fee for the taker and every maker leg; each leg keeps its own cash amount.

    2026-12-01 user decision: allocate()'s payments are kept unchanged when the fee at them is
    already >= MIN_SERVICE_FEE_MICRO. Only otherwise the vector moves: it maximizes the common
    fee over the leg cash amounts inside every signed limit, then returns the vector closest (L1) to allocate()'s payments, ties to the lexicographically
    lower one. Returns (payments, fee); fee < MIN_SERVICE_FEE_MICRO means no fee room."""
    n = 1 + len(makers)
    if not paid_direct_cost or not min(signed_caps):
        return payments, 0
    terms = (taker, *makers)
    grosses = (sum(payments) + residual, *payments)
    if min(payments) >= 1:
        gains = [t.net_saving(g) for t, g in zip(terms, grosses)]
        caps = [
            min(
                cap,
                t.max_cost - t.cost.upper,
                (g - t.limit if t.selling else t.limit - g) - t.cost.upper,
            )
            for t, cap, g in zip(terms, signed_caps, grosses)
        ]
        kept = common_fee(
            gains, [t.min_saving for t in terms], caps, paid_direct_cost, n
        )
        if kept is not None and kept >= MIN_SERVICE_FEE_MICRO:
            return payments, kept
    const_top = min(
        paid_direct_cost // n,
        *(min(cap, t.max_cost - t.cost.upper) for t, cap in zip(terms, signed_caps)),
    )

    def bounds(t, f, offset):
        """Gross interval where t keeps gain >= max(1, floor) + f, 3% of it and price room f."""
        need = max(max(1, t.min_saving) + f, -(-100 * f // 3))
        net0 = t.net_saving(0)  # net saving is linear with unit slope in gross
        if t.selling:
            lo, hi = max(need - net0, f + t.limit + t.cost.upper), BIG
        else:
            lo, hi = -BIG, min(net0 - need, t.limit - t.cost.upper - f)
        return lo - offset, hi - offset

    def intervals(f):
        if f > const_top:
            return None
        legs = []
        for m in makers:
            lo, hi = bounds(m, f, 0)
            lo = max(1, lo)
            if lo > hi:
                return None
            legs.append((lo, hi))
        sl, sh = bounds(taker, f, residual)
        if max(sum(lo for lo, _ in legs), sl) > min(sum(hi for _, hi in legs), sh):
            return None
        return legs, sl, sh

    if const_top < MIN_SERVICE_FEE_MICRO or intervals(MIN_SERVICE_FEE_MICRO) is None:
        return payments, 0
    best, top = MIN_SERVICE_FEE_MICRO, const_top
    while best < top:
        mid = (best + top + 1) // 2
        if intervals(mid) is None:
            top = mid - 1
        else:
            best = mid
    legs, sl, sh = intervals(best)
    cash = [min(max(p, lo), hi) for p, (lo, hi) in zip(payments, legs)]
    total = sum(cash)
    if total < sl:  # raise the later legs first: the lexicographically lower vector
        need = sl - total
        for i in reversed(range(len(cash))):
            step = min(need, legs[i][1] - cash[i])
            cash[i] += step
            need -= step
    elif total > sh:
        need = total - sh
        for i in range(len(cash)):
            step = min(need, cash[i] - legs[i][0])
            cash[i] -= step
            need -= step
    return cash, best
