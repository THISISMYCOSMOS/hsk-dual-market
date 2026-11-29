"""Equal, confirmed-cost recovery in integer settlement-token units."""


def common_fee(gains, floors, caps, paid_direct_cost):
    # Positive net savings and each signed floor still apply after charging.
    if any(g < max(1, floor) for g, floor in zip(gains, floors, strict=True)):
        return None
    return max(
        0,
        min(
            (paid_direct_cost or 0) // 2,
            3 * min(gains) // 100,
            *caps,
            *(g - max(1, m) for g, m in zip(gains, floors)),
        ),
    )


def pair_price(taker, maker, residual, balanced, signed_caps, paid_direct_cost):
    """Maximize the two net gains after applying the fee policy at each cash price."""
    if not paid_direct_cost or not min(signed_caps):
        return balanced, 0

    terms = (taker, maker)
    floors = [t.min_saving for t in terms]
    cost_caps = [
        min(cap, t.max_cost - t.cost.upper) for t, cap in zip(terms, signed_caps)
    ]

    def fee_at(cash):
        gains, caps = [], []
        for t, gross, cap in zip(terms, (cash + residual, cash), cost_caps):
            gains.append(t.net_saving(gross))
            price_room = gross - t.limit if t.selling else t.limit - gross
            caps.append(min(cap, price_room - t.cost.upper))
        fee = common_fee(gains, floors, caps, paid_direct_cost)
        assert fee is not None  # every price queried is within both signed boundaries
        return fee

    balanced_fee = fee_at(balanced)
    if balanced_fee == 0:
        return balanced, 0
    low, high = (
        (max(1, taker.boundary - residual), maker.boundary)
        if taker.selling
        else (max(1, maker.boundary), taker.boundary - residual)
    )
    ends = [(low, fee_at(low)), (high, fee_at(high))]
    minimum = min(fee for _, fee in ends)
    if balanced_fee == minimum:
        return balanced, minimum

    # Before service fees the sum is constant. A fee above any threshold requires
    # ALL caps (constant, rising or falling with cash) to exceed it, a single
    # interval even after integer rounding. Its complement contains the minimum.
    prices = []
    for edge, fee in ends:
        if fee != minimum:
            continue
        inside, outside = edge, balanced
        while abs(outside - inside) > 1:
            mid = (inside + outside) // 2
            if fee_at(mid) == minimum:
                inside = mid
            else:
                outside = mid
        prices.append(inside)

    def gap(cash):
        return abs(taker.net_saving(cash + residual) - maker.net_saving(cash))

    return min(prices, key=gap), minimum
