"""One source for per-transaction costs outside a live executor: the mainnet-fork measurement.

backend/fixtures/retail-measured-costs.json records real signed approval and settlement
receipts (reports/dual-market/retail-authorized-fork.json, mainnet fork at block 30,592,078), priced at that block's base fee (+ L1 data fee) and
converted to micro-USDT by the pinned DEX quote. The live executor (execution.authorized) never
uses these numbers; it prices each participant's own approval receipt and its own estimate."""

import json
from functools import lru_cache
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "fixtures/retail-measured-costs.json"


@lru_cache(maxsize=1)
def measured():
    return json.loads(SOURCE.read_text())


def first_approval_micro_usdt(token=None):
    """One wallet's first ERC-20 approval of the settlement contract (the dearer token if None)."""
    rows = measured()["firstApproval"]
    return int(rows[token]["microUSDT"]) if token else max(int(r["microUSDT"]) for r in rows.values())


def settlement_micro_usdt():
    """The whole settlement transaction, paid once by the operator."""
    return int(measured()["settlement"]["microUSDT"])


def dex_swap_micro_usdt():
    """One user's own DEX swap gas (lower bound: QuoterV2 pool-swap gasEstimate at the same block)."""
    return int(measured()["dexSwap"]["microUSDT"])


def settlement_gas_units():
    """Gas of the measured settlement transaction: the live executor's first guess only."""
    return int(measured()["settlement"]["gasUsed"])
