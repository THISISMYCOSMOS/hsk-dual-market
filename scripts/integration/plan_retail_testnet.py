"""Read-only planner for contracts/script/DeployRetailTestnet.s.sol on HashKey testnet (133).

Amounts are a fixed ratio of the deployer's live balance, never the whole faucet amount.
Prints KEY=VALUE lines for the forge script environment. Sends no transaction.
"""

import argparse
import math
import os

from eth_utils import keccak, to_checksum_address
import rlp
from web3 import Web3

WHSK = "0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6"
ROUTER = "0xa6914E66690c6794244B5f66a09eAEbf66254237"
QUOTER = "0x73820d9eE5Bf1BfcD429580320FC7A374E8fa1cC"
SPACING = 60  # 0.30% fee tier
Q96 = 2**96


def created(sender, nonce):
    return to_checksum_address(keccak(rlp.encode([bytes.fromhex(sender[2:]), nonce]))[12:])


def tick_at(raw_price):
    return math.floor(math.log(raw_price) / math.log(1.0001))


def sqrt_at(tick):
    return int(math.sqrt(1.0001**tick) * Q96)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("deployer")
    p.add_argument("--traders", required=True, help="comma-separated trader addresses")
    p.add_argument("--price", type=float, default=0.08, help="tUSDT per WHSK (test price)")
    p.add_argument("--seed-ratio", type=float, default=0.40, help="share of balance wrapped into the pool")
    p.add_argument("--reserve-ratio", type=float, default=0.30, help="share of balance kept for gas")
    p.add_argument("--band", type=float, default=0.5, help="liquidity range +/- around the price")
    p.add_argument("--trader-tusdt", type=float, default=1.0)
    a = p.parse_args()
    if a.seed_ratio + a.reserve_ratio > 1:
        raise SystemExit("seed + reserve ratio exceeds the balance")
    w3 = Web3(Web3.HTTPProvider(os.getenv("HSK_TESTNET_RPC", "https://testnet.hsk.xyz"), request_kwargs={"timeout": 10}))
    if w3.eth.chain_id != 133:
        raise SystemExit("HSK testnet (133) required")
    deployer = to_checksum_address(a.deployer)
    balance = w3.eth.get_balance(deployer)
    wrap = int(balance * a.seed_ratio)
    tusdt = created(deployer, w3.eth.get_transaction_count(deployer))
    whsk_is_token0 = int(WHSK, 16) < int(tusdt, 16)
    # raw price = token1 raw units per token0 raw unit (WHSK 18 decimals, tUSDT 6)
    raw = a.price * 1e6 / 1e18 if whsk_is_token0 else 1e18 / (a.price * 1e6)
    tick = tick_at(raw)
    width = math.floor(math.log(1 + a.band) / math.log(1.0001) / SPACING) * SPACING
    lower = (tick // SPACING) * SPACING - width
    upper = (tick // SPACING) * SPACING + SPACING + width
    sp, sl, su = math.sqrt(raw) * Q96, sqrt_at(lower), sqrt_at(upper)
    # liquidity bound by the WHSK side, with a 2% haircut for rounding
    if whsk_is_token0:
        liq = wrap * sp * su / (su - sp) / Q96
        usdt_needed = liq * (sp - sl) / Q96
    else:
        liq = wrap * Q96 / (sp - sl)
        usdt_needed = liq * (su - sp) / (sp * su) * Q96
    liq = int(liq * 0.98)
    seed_usdt = math.ceil(usdt_needed * 1.02) + 1
    traders = [to_checksum_address(t) for t in a.traders.split(",") if t]
    env = dict(
        DEPLOYER=deployer, HSK_TESTNET_WHSK=WHSK, HSK_TESTNET_ROUTER=ROUTER, HSK_TESTNET_QUOTER=QUOTER,
        SEED_WHSK_WEI=wrap, SEED_TUSDT_RAW=seed_usdt, TRADER_TUSDT_RAW=int(a.trader_tusdt * 1e6),
        TRADERS=",".join(traders), SQRT_PRICE_X96=int(sp), TICK_LOWER=lower, TICK_UPPER=upper,
        LIQUIDITY=liq, TUSDT_EXPECTED=tusdt,
    )
    for k, v in env.items():
        print(f"{k}={v}")
    print(f"# balance={balance / 1e18} HSK seed={wrap / 1e18} WHSK reserve>={a.reserve_ratio:.0%} "
          f"whsk_is_token0={whsk_is_token0} transactions_sent=0")


if __name__ == "__main__":
    main()
