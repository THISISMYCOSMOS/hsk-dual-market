"""Equal, confirmed-cost recovery in integer settlement-token units."""

# Proposal 2-3: the post-fee benefit split deviates at most 3% of the post-fee net total.
SPLIT_TOLERANCE_BPS = 300


def split_ok(gains):
    """Two sides' post-fee net gains (requester, whole opposite side) within the 3% band.

    |a - b| <= 3% x (a + b). A 1 micro-unit gap is the indivisible remainder of an odd total."""
    a, b = gains
    gap = abs(a - b)
    return a + b > 0 and (gap <= 1 or 10_000 * gap <= SPLIT_TOLERANCE_BPS * (a + b))


def split_fee_cap(gains):
    """Largest common per-side fee that keeps split_ok (proposal 8: lower or waive the fee).

    An equal fee leaves the gap unchanged and lowers the total by 2 x fee. Negative: infeasible."""
    total, gap = sum(gains), abs(gains[0] - gains[1])
    if gap <= 1:
        return total
    return (SPLIT_TOLERANCE_BPS * total - 10_000 * gap) // (2 * SPLIT_TOLERANCE_BPS)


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

    def gains_at(cash):
        return [t.net_saving(gross) for t, gross in zip(terms, (cash + residual, cash))]

    def fee_at(cash):
        gains, caps = gains_at(cash), []
        for t, gross, cap in zip(terms, (cash + residual, cash), cost_caps):
            price_room = gross - t.limit if t.selling else t.limit - gross
            caps.append(min(cap, price_room - t.cost.upper))
        caps.append(split_fee_cap(gains))
        fee = common_fee(gains, floors, caps, paid_direct_cost)
        assert fee is not None  # every price queried is within both signed boundaries
        return fee

    # Signed floors can force the balanced price itself out of the band; the caller rejects it.
    if not split_ok(gains_at(balanced)):
        return balanced, 0
    balanced_fee = fee_at(balanced)
    if balanced_fee == 0:
        return balanced, 0
    low, high = (
        (max(1, taker.boundary - residual), maker.boundary)
        if taker.selling
        else (max(1, maker.boundary), taker.boundary - residual)
    )

    # Only prices whose fee-free split is inside the band are candidates. The gap grows
    # monotonically away from the balanced price, so each side of the band is one interval.
    def band_edge(limit):
        if split_ok(gains_at(limit)):
            return limit
        inside, outside = balanced, limit
        while abs(outside - inside) > 1:
            mid = (inside + outside) // 2
            if split_ok(gains_at(mid)):
                inside = mid
            else:
                outside = mid
        return inside

    low, high = band_edge(low), band_edge(high)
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
