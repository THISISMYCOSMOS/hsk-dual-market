from dataclasses import dataclass
from functools import lru_cache
from typing import Callable
from ..economics.bounds import CostBreakdown
from ..economics.measured import first_approval_micro_usdt, settlement_micro_usdt


@dataclass
class MarketSnapshot:
    block_hash: str
    block_number: int
    evidence: str
    quote: Callable  # (selling WHSK, amount WHSK raw) -> USDT raw
    costs: Callable  # (order ID, route, number of legs) -> CostBreakdown | None
    routes: tuple = ()  # (verified route identifier, quote callable); supplied only by market adapter

    paid_direct_cost: int | None = None  # verified operator expense, micro-USDT

    def __post_init__(self):
        source = self.quote

        @lru_cache(maxsize=256)
        def checked(selling, quantity):
            if quantity == 0:
                return 0
            value = source(selling, quantity)
            if type(value) is not int or not 0 <= value < 2**256:
                raise ValueError("invalid DEX quote")
            return value

        self.quote = checked


def synthetic_snapshot(first_approval=True):
    # Independent exact-in and exact-out quotes against the same constant-product reserves.
    base, stable = 10**24, 81_000 * 10**6

    def quote(selling, qty):
        if selling:
            return stable * (997 * qty) // (1000 * base + 997 * qty)
        if qty >= base:
            raise ValueError("insufficient fixture liquidity")
        return -(-(stable * qty * 1000) // ((base - qty) * 997))

    def cost(order_id, route, legs):
        # The operator pays the settlement transaction and recovers it only through the fee, so
        # no per-user settlement, network or buffer amount exists. A user's own cost is the
        # measured first approval of the settlement contract, due once per wallet unless the
        # allowance is already reused. MOCK tracks no allowances, so the conservative default is
        # the first approval; first_approval=False states a reused allowance (the fee is added
        # after allocation).
        approval = first_approval_micro_usdt() if first_approval and route != "DEX_ONLY" else 0
        return CostBreakdown(0, 0, 0, 0, 0, approval, 0, 0, 0)

    return MarketSnapshot(
        "0x" + "ab" * 32,
        1,
        "SYNTHETIC",
        quote,
        cost,
        # Operator's direct cost of the whole settlement transaction: caps the fee at half.
        paid_direct_cost=settlement_micro_usdt(),
    )
