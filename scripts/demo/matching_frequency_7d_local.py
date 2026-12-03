"""Read-only: how often opposite-direction swaps on the HSKSwap WHSK/USDT pool overlap in time.

7-day, run on the local PC, NOT pre-registered (exploratory). Result: reports/dual-market/matching-frequency-7d-local-not-preregistered-20261204.json.

For each fixed window of W blocks (bucket = block // W), matchable WHSK = min(WHSK sold to pool, WHSK bought
from pool) in that bucket. Reports share of swaps/volume that had an opposite swap in the same bucket.
Usage (from the repo root): python match_freq.py <days> <out.json>
"""
import json, sys, time
from collections import defaultdict
from decimal import Decimal
sys.path.insert(0, ".")
from web3 import Web3
from scripts.demo.retail_mainnet import MARKET

DAYS = float(sys.argv[1]); OUT = sys.argv[2]
WINDOWS = (1, 5, 30, 150)
w3 = Web3(Web3.HTTPProvider("https://mainnet.hsk.xyz", request_kwargs={"timeout": 60}))
assert w3.eth.chain_id == 177
pool = Web3.to_checksum_address(MARKET["pool"])
pool_abi = [{"type": "function", "name": n, "stateMutability": "view", "inputs": [],
             "outputs": [{"name": "", "type": "address"}]} for n in ("token0", "token1")]
pc = w3.eth.contract(address=pool, abi=pool_abi)
t0, t1 = pc.functions.token0().call(), pc.functions.token1().call()
whsk = Web3.to_checksum_address(MARKET["WHSK"]); usdt = Web3.to_checksum_address(MARKET["USDT"])
assert {t0, t1} == {whsk, usdt}, (t0, t1)
whsk_is_0 = t0 == whsk
TOPIC = w3.keccak(text="Swap(address,address,int256,int256,uint160,uint128,int24)")

head = w3.eth.block_number
t_head = w3.eth.get_block(head).timestamp
span = int(DAYS * 86400 / 2)
start = head - span + 1
t_start = w3.eth.get_block(start).timestamp

def signed(word):
    v = int.from_bytes(word, "big")
    return v - (1 << 256) if v >= 1 << 255 else v

logs, chunk, b = [], 5000, start
while b <= head:
    e = min(head, b + chunk - 1)
    try:
        logs += w3.eth.get_logs(dict(address=pool, topics=[TOPIC], fromBlock=b, toBlock=e))
        b = e + 1
    except Exception as exc:
        if chunk <= 100:
            raise
        chunk //= 2
swaps = []
for lg in logs:
    data = bytes(lg["data"])
    a0, a1 = signed(data[0:32]), signed(data[32:64])
    aw, au = (a0, a1) if whsk_is_0 else (a1, a0)
    # pool perspective: positive = token into the pool
    side = "SELL_WHSK" if aw > 0 else "BUY_WHSK"
    swaps.append(dict(block=lg["blockNumber"], tx=w3.to_hex(lg["transactionHash"]), side=side,
                      whsk=abs(aw), usdt=abs(au)))
froms = {}
for s in swaps:
    if s["tx"] not in froms:
        froms[s["tx"]] = w3.eth.get_transaction(s["tx"])["from"]
    s["from"] = froms[s["tx"]]

U = Decimal(10**18)
total_w = sum(s["whsk"] for s in swaps)
res = dict(pool=pool, token0=t0, token1=t1, fromBlock=start, toBlock=head,
           days=round((t_head - t_start) / 86400, 3), swaps=len(swaps),
           sells=sum(s["side"] == "SELL_WHSK" for s in swaps), buys=sum(s["side"] == "BUY_WHSK" for s in swaps),
           distinctSenders=len({s["from"] for s in swaps}),
           totalWHSK=str(Decimal(total_w) / U), totalUSDT=str(Decimal(sum(s["usdt"] for s in swaps)) / 10**6),
           windows={})
for W in WINDOWS:
    buckets = defaultdict(lambda: dict(sell=0, buy=0, n_sell=0, n_buy=0, senders=set()))
    for s in swaps:
        k = buckets[s["block"] // W]
        if s["side"] == "SELL_WHSK":
            k["sell"] += s["whsk"]; k["n_sell"] += 1
        else:
            k["buy"] += s["whsk"]; k["n_buy"] += 1
        k["senders"].add(s["from"])
    both = [k for k in buckets.values() if k["n_sell"] and k["n_buy"]]
    both_distinct = [k for k in both if len(k["senders"]) > 1]
    matchable = sum(min(k["sell"], k["buy"]) for k in both)
    matchable_d = sum(min(k["sell"], k["buy"]) for k in both_distinct)
    swaps_in_both = sum(k["n_sell"] + k["n_buy"] for k in both)
    res["windows"][f"{W}blocks_{W*2}s"] = dict(
        bucketsWithSwaps=len(buckets), bucketsWithBothSides=len(both),
        bucketsWithBothSidesDistinctSenders=len(both_distinct),
        swapsInBothSideBuckets=swaps_in_both,
        shareOfSwapsWithOppositeInWindow=round(swaps_in_both / len(swaps), 4) if swaps else None,
        matchableWHSK=str(Decimal(matchable) / U),
        matchableShareOfVolume=round(matchable * 2 / total_w, 4) if total_w else None,
        matchableWHSKDistinctSenders=str(Decimal(matchable_d) / U))
res["note"] = ("fixed buckets of W blocks (block // W); matchable = min(sold, bought) WHSK per bucket; "
               "share of volume counts both legs (2 x matchable / total). Pool perspective: SELL_WHSK = WHSK into pool.")
json.dump(dict(result=res, swaps=swaps), open(OUT, "w"), indent=1, default=str)
print(json.dumps(res, indent=1, default=str))
