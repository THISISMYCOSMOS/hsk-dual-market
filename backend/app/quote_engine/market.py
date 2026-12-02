from dataclasses import dataclass, replace
import os
from functools import lru_cache
from typing import Callable
from ..economics.bounds import CostBreakdown
from ..economics.measured import dex_swap_micro_usdt, first_approval_micro_usdt, settlement_micro_usdt


@dataclass
class MarketSnapshot:
    block_hash: str
    block_number: int
    evidence: str
    quote: Callable  # (selling WHSK, amount WHSK raw) -> USDT raw
    costs: Callable  # (order ID, route, number of legs) -> CostBreakdown | None
    routes: tuple = ()  # (verified route identifier, quote callable); supplied only by market adapter

    paid_direct_cost: int | None = None  # verified operator expense, micro-USDT

    minimum_operator_profit: int = 0
    reused_settlement: frozenset[str] = frozenset()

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


def reuse_settlement_approvals(snapshot, order_ids):
    """Reuse settlement approval for matched routes while retaining DEX-router costs."""
    cost = snapshot.costs
    def adjusted(order_id, route, legs):
        value = cost(order_id, route, legs)
        if value is not None and order_id in order_ids and route not in {"DEX_ONLY", "VALID_DEX_ROUTE"}:
            return replace(value, approval=0)
        return value
    return replace(snapshot, costs=adjusted, reused_settlement=frozenset(order_ids))


def synthetic_snapshot(first_approval=True):
    """MOCK market. Costs are the mainnet-fork measurement (economics.measured).

    Per-trader cost fields of a matched route (micro-USDT):
      l1, l2, settlement  the operator's settlement transaction (L1 data fee, L2 execution,
                          settlement share). The operator pays it and recovers it only through
                          the fee (paid_direct_cost), so no per-trader amount exists: 0, not the
                          former 50 / 100 / 20 per leg, which charged it twice.
      verification 40     off-chain order verification. No measured counterpart: unchanged.
      margin 10           safety buffer. No measured counterpart: unchanged.
      approval            the wallet's own first ERC-20 approval of the settlement contract,
                          measured, a user cost shown apart from the service fee. Due once, so
                          first_approval=False states a reused allowance (MOCK tracks none).
    DEX_ONLY: the user pays its own swap gas. l2 = dex_lower = the measured lower bound (QuoterV2
    gasEstimate at the same block and gas price, fixture dexSwap); l1 = 0 because no swap receipt
    exists to price a data fee. The former synthetic 150 (l1 50 + l2 100) is gone. A matched
    route credits no DEX baseline (dex_lower 0): its savings stay conservative."""
    # Independent exact-in and exact-out quotes against the same constant-product reserves.
    base, stable = 10**24, 81_000 * 10**6

    def quote(selling, qty):
        if selling:
            return stable * (997 * qty) // (1000 * base + 997 * qty)
        if qty >= base:
            raise ValueError("insufficient fixture liquidity")
        return -(-(stable * qty * 1000) // ((base - qty) * 997))

    def cost(order_id, route, legs):
        if route == "DEX_ONLY":
            swap = dex_swap_micro_usdt()
            return CostBreakdown(swap, 0, swap, 0, 0, 0, 0, 0, 0)
        approval = first_approval_micro_usdt() if first_approval else 0
        return CostBreakdown(0, 0, 0, 0, 40, approval, 0, 0, 10)

    return MarketSnapshot("0x" + "ab" * 32, 1, "SYNTHETIC", quote, cost,
                          # Operator's measured cost of the whole settlement transaction.
                          paid_direct_cost=settlement_micro_usdt(),
                          minimum_operator_profit=int(os.getenv("HSK_MIN_OPERATOR_PROFIT_MICRO_USDT", "0")))
