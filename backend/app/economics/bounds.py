from dataclasses import dataclass


@dataclass(frozen=True)
class CostBreakdown:
    """USDT raw per user/fill; DEX baseline costs are LOWER bounds."""

    dex_lower: int
    l1: int
    l2: int
    settlement: int
    verification: int
    approval: int
    service: int
    other: int
    margin: int

    def __post_init__(self):
        if any(type(v) is not int or v < 0 for v in vars(self).values()):
            raise ValueError("cost bounds must be nonnegative integers")

    @property
    def upper(self):
        return sum(vars(self).values()) - self.dex_lower


@dataclass(frozen=True)
class Terms:
    order_id: str
    selling: bool
    benchmark: int
    cost: CostBreakdown
    limit: int
    min_saving: int
    max_cost: int
    reused_settlement_approval: bool = False

    @property
    def boundary(self):
        """Lowest acceptable gross receipt or highest acceptable gross spend."""
        shift = self.cost.upper - self.cost.dex_lower + max(1, self.min_saving)
        if self.selling:
            return max(self.limit + self.cost.upper, self.benchmark + shift)
        return min(self.limit - self.cost.upper, self.benchmark - shift)

    def net_saving(self, gross):
        gain = (gross - self.benchmark) * (1 if self.selling else -1)
        return gain + self.cost.dex_lower - self.cost.upper

    def result(self, gross):
        return dict(
            orderId=self.order_id,
            token="USDT",
            gross=str(gross),
            dexGross=str(self.benchmark),
            conservativeSaving=str(self.net_saving(gross)),
            costs={k: str(v) for k, v in vars(self.cost).items()},
            costSummary=dict(
                transactionMicroUSDT=str(self.cost.upper - self.cost.approval),
                setupApprovalMicroUSDT=str(self.cost.approval),
                settlementApprovalReused=self.reused_settlement_approval,
            ),
        )


def allocate(taker, makers, residual):
    """Meet all signed limits before splitting free micro-USDT; conserve every unit."""
    if any(t.cost.upper > t.max_cost for t in [taker, *makers]):
        return None
    cash = [max(1, m.boundary) if m.selling else m.boundary for m in makers]
    if min(cash) <= 0:
        return None
    sign = 1 if taker.selling else -1
    surplus = sign * (sum(cash) + residual - taker.boundary)
    if surplus < 0:
        return None
    # Equalize the primary gain and the combined opposite-side gain inside signed boundaries.
    primary_gain = taker.net_saving(sum(cash) + residual)
    opposite_gain = sum(m.net_saving(v) for m, v in zip(makers, cash))
    target_primary = (primary_gain + opposite_gain) // 2
    redistribution = min(surplus, max(0, primary_gain - target_primary))
    # Transferable cash moves gain from the primary to the opposite side one
    # micro-USDT at a time. Saturate small buyer legs before splitting the rest.
    indices = (
        sorted(range(len(cash)), key=cash.__getitem__)
        if taker.selling
        else range(len(cash))
    )
    for position, i in enumerate(indices):
        legs_left = len(cash) - position
        delta = (redistribution + legs_left - 1) // legs_left
        if taker.selling:
            delta = min(cash[i] - 1, delta)
        cash[i] -= sign * delta
        redistribution -= delta
    return cash
