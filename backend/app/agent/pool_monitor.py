"""Observations from the verified HSKSwap WHSK/USDT pool (read-only mainnet)."""

from decimal import Decimal, localcontext
from threading import Lock
import time
from typing import Literal

from pydantic import BaseModel

from ..blockchain.rpc import A


SOURCE = "HashKey Chain mainnet (177) · HSKSwap"
POOL = A["pool"]
PAIR = {A["WHSK"], A["USDT"]}
Q192 = 2**192


class PoolView(BaseModel):
    state: Literal["AVAILABLE", "UNAVAILABLE"]
    source: str = SOURCE
    block: str | None = None
    checkedAt: int
    observedAt: int | None = None
    explanation: str
    facts: dict[str, str]


def pool_view(provider):
    response = provider.get_pool_state(POOL)
    row = response["data"]
    block = response["block_number"]
    if (
        response["error"] or response["evidence"] != "OBSERVED_MAINNET"
        or response["chain_id"] != 177 or not response["block_hash"]
        or type(block) is not int or block < 1 or row["pool"] != POOL
        or {row["token0"], row["token1"]} != PAIR
    ):
        raise ValueError("POOL_DATA_UNAVAILABLE")
    mark, liquidity, fee = int(row["sqrt_price_x96"]), int(row["active_liquidity"]), row["fee"]
    observed_at, checked_at = row["block_timestamp"], int(time.time())
    if not 0 < mark < 2**160 or not 0 <= liquidity < 2**128 or not 0 <= fee < 10**6:
        raise ValueError("INVALID_POOL_STATE")
    if not 0 < observed_at <= checked_at + 60:
        raise ValueError("INVALID_POOL_BLOCK_TIME")
    with localcontext() as context:
        context.prec = 60
        price = Decimal(mark**2) / Q192
        whsk_price = (price if row["token0"] == A["WHSK"] else 1 / price) * 10**12
        fee_percent = Decimal(fee) / 10**4
    return PoolView(
        state="AVAILABLE", block=str(block), checkedAt=checked_at, observedAt=observed_at,
        explanation=(
            "Spot ratio and active liquidity from the latest observed block."
            if checked_at - observed_at <= 300
            else "The latest block returned by the RPC is more than five minutes old."
        ),
        facts={
            "Pair": "WHSK / USDT",
            "Pool": POOL,
            "Spot ratio": f"{whsk_price:.8g} USDT per WHSK",
            "Pool fee": f"{fee_percent.normalize():f}%",
            "Active liquidity (L)": f"{liquidity:,}",
        },
    )


class PoolMonitor:
    """Share one RPC observation between the card and questions from this process."""

    def __init__(self, provider):
        self._provider = provider
        self._lock = Lock()
        self._view = None
        self._refresh_at = 0.0

    @staticmethod
    def _unavailable(explanation):
        return PoolView(state="UNAVAILABLE", checkedAt=int(time.time()), explanation=explanation, facts={})

    def view(self):
        if self._provider is None:
            return self._unavailable("Mainnet pool data is unavailable in this execution mode.")
        if not self._lock.acquire(timeout=1):
            return self._view or self._unavailable("Checking the HashKey Chain pool block.")
        try:
            if time.monotonic() < self._refresh_at:
                return self._view
            try:
                self._view = pool_view(self._provider())
            except (OSError, RuntimeError, TypeError, ValueError, KeyError, IndexError, ArithmeticError):
                self._view = self._unavailable("Unable to verify an observation. The pool will be checked again shortly.")
            self._refresh_at = time.monotonic() + (12 if self._view.state == "AVAILABLE" else 5)
            return self._view
        finally:
            self._lock.release()
