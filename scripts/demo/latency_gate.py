"""Read-only go/no-go before a mainnet run: time what actually gates prepare() on chain 177.

prepare() needs (a) the quote reads to finish inside the quote window and (b) the preflight to see a
quote block no more than --snapshot-lag-blocks behind the head. eth_blockNumber latency alone (the
script's staleSnapshotRisk) measures neither. Per sample this replays the sequential reads of one
pricing pass of authorized.prepare(): head, cost read, three sequential QuoterV2 calls and one route
quote (the quote window), two gas-oracle reads, then the preflight head, eth_call, estimateGas and head.

PASS: worst quote phase <= 75% of --window-seconds, and worst blocks advanced over the whole pass
<= --lag-blocks - 1. Sends nothing.

Usage: python scripts/demo/latency_gate.py [--samples 7] [--window-seconds 6] [--lag-blocks 5]
"""
import argparse
import json
import statistics
import time
from pathlib import Path

from web3 import Web3

ROOT = Path(__file__).resolve().parents[2]
QUOTER = "0x603f70466fddbe3f238220b9a74fff419a2bbfdd"
WHSK = "0xb210d2120d57b758ee163cffb43e73728c471cf1"
USDT = "0xf1b50ed67a9e2cc94ad3c477779e2d4cbfff9029"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--rpc", default="https://mainnet.hsk.xyz")
    p.add_argument("--samples", type=int, default=7)
    p.add_argument("--window-seconds", type=float, default=6.0)
    p.add_argument("--lag-blocks", type=int, default=5)
    p.add_argument("--size", default="0.5")
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    w3 = Web3(Web3.HTTPProvider(a.rpc, request_kwargs={"timeout": 15}))
    if w3.eth.chain_id != 177:
        raise SystemExit("not chain 177")
    abi = json.loads((ROOT / "shared/abi/QuoterV2-177.json").read_text())
    q = w3.eth.contract(address=Web3.to_checksum_address(QUOTER), abi=abi)
    qty = int(float(a.size) * 10**18)
    sell = (Web3.to_checksum_address(WHSK), Web3.to_checksum_address(USDT), qty, 3000, 0)
    buy = (Web3.to_checksum_address(USDT), Web3.to_checksum_address(WHSK), qty, 3000, 0)
    oracle = w3.eth.contract(address=Web3.to_checksum_address("0x420000000000000000000000000000000000000F"),
                             abi=[dict(name="getL1FeeUpperBound", type="function", stateMutability="view",
                                       inputs=[dict(name="s", type="uint256")], outputs=[dict(type="uint256")])])
    rows = []
    for _ in range(a.samples):
        start = time.monotonic()
        head = w3.eth.get_block("latest")                      # attempt(): head for pricing
        w3.eth.get_block(head.number)                          # settlement_cost_wei reads
        quote_start = time.monotonic()                         # quote window starts (collect)
        q.functions.quoteExactOutputSingle(buy).call(block_identifier=head.number)   # approval cost, seller
        q.functions.quoteExactOutputSingle(buy).call(block_identifier=head.number)   # approval cost, buyer
        q.functions.quoteExactOutputSingle(buy).call(block_identifier=head.number)   # paid_direct_cost
        q.functions.quoteExactInputSingle(sell).call(block_identifier=head.number)   # route quotes (parallel)
        quote_seconds = time.monotonic() - quote_start
        oracle.functions.getL1FeeUpperBound(600).call(block_identifier=head.number)  # L1 upper bound
        oracle.functions.getL1FeeUpperBound(600).call(block_identifier=head.number)  # operator fee
        w3.eth.get_block("latest")                             # preflight: head
        q.functions.quoteExactInputSingle(sell).call(block_identifier=head.number)   # preflight eth_call
        q.functions.quoteExactInputSingle(sell).call(block_identifier=head.number)   # estimateGas
        latest = w3.eth.get_block("latest")                    # preflight: head again
        rows.append(dict(quoteSeconds=round(quote_seconds, 3), totalSeconds=round(time.monotonic() - start, 3),
                         blocksAdvanced=latest.number - head.number))
        time.sleep(0.5)
    quotes = [r["quoteSeconds"] for r in rows]
    blocks = [r["blocksAdvanced"] for r in rows]
    checks = dict(
        quoteWindow=max(quotes) <= a.window_seconds * 0.75,
        snapshotLag=max(blocks) <= a.lag_blocks - 1,
    )
    result = dict(rpc=a.rpc, samples=rows, worstQuoteSeconds=max(quotes),
                  medianTotalSeconds=statistics.median(r["totalSeconds"] for r in rows), worstBlocksAdvanced=max(blocks),
                  limits=dict(quoteSecondsMax=a.window_seconds * 0.75, blocksAdvancedMax=a.lag_blocks - 1), checks=checks,
                  verdict="PASS" if all(checks.values()) else "FAIL")
    text = json.dumps(result, indent=2)
    if a.out:
        a.out.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
