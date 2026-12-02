"""Read wallet facts from the same ledger or chain used by order validation."""

import httpx
from sqlalchemy import select
from web3 import Web3
from web3.exceptions import Web3Exception

from ..models import tables as db
from ..schemas.orders import USDT, WHSK

ASSETS = (("WHSK", WHSK, 18), ("USDT", USDT, 6))


def units(raw, decimals=6):
    value = int(raw)
    whole, fraction = divmod(abs(value), 10**decimals)
    prefix = "-" if value < 0 else ""
    if not fraction:
        return f"{prefix}{whole}"
    tail = f"{fraction:0{decimals}d}".rstrip("0")
    return f"{prefix}{whole}.{tail}"


def mock_state(worker, wallet):
    amounts = {WHSK: worker.limits.balance_whsk, USDT: worker.limits.balance_usdt}
    allowances = dict.fromkeys(amounts, worker.limits.allowance)
    with worker.store.engine.connect() as conn:
        receipts = conn.scalars(select(db.executions.c.receipt).where(db.executions.c.status == "MOCK_CONFIRMED"))
        for receipt in receipts:
            for row in receipt["walletDeltas"]:
                if row["maker"].lower() == wallet and row["token"] in amounts:
                    amounts[row["token"]] += int(row["change"])
                    allowances[row["token"]] -= int(row["debited"])
    return "MOCK", amounts, allowances, None


def fork_state(fork, wallet):
    eth = fork.w3.eth
    block = eth.block_number
    maker = wallet[2:].rjust(64, "0")
    spender = fork.contract.address[2:].rjust(64, "0")

    def call(token, data):
        value = eth.call({"to": Web3.to_checksum_address(token), "data": data}, block_identifier=block)
        if len(value) != 32:
            raise ValueError("INVALID_TOKEN_RESPONSE")
        return int.from_bytes(value, "big")

    balances = {token: call(token, "0x70a08231" + maker) for _, token, _ in ASSETS}
    allowances = {token: call(token, "0xdd62ed3e" + maker + spender) for _, token, _ in ASSETS}
    return "FORK_SIMULATION", balances, allowances, block


def snapshot(worker, wallet, provider, spender=None):
    wallet = wallet.lower()
    try:
        if worker.mode == "MOCK":
            evidence, balances, allowances, block = mock_state(worker, wallet)
        elif worker.fork:
            evidence, balances, allowances, block = fork_state(worker.fork, wallet)
        else:
            state = provider().get_wallet_snapshot(wallet, spender)
            if state.get("evidence") != "OBSERVED_MAINNET":
                return None
            evidence, block = state["evidence"], state["block_number"]
            balances, allowances = state["data"]["balances"], state["data"]["allowances"]
    except (httpx.HTTPError, OSError, Web3Exception, KeyError, ValueError, TypeError):
        return None
    facts = {"Source": evidence}
    if block is not None:
        facts["Block"] = str(block)
    for label, token, decimals in ASSETS:
        facts[f"{label} balance"] = units(balances[token], decimals)
        if token in allowances:
            value = int(allowances[token])
            facts[f"{label} settlement allowance"] = "Unlimited" if value == 2**256 - 1 else units(value, decimals)
    return facts, int(balances[USDT])
