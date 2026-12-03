"""Upper bound on how often opposite WHSK/USDT swaps on the HSKSwap mainnet pool could have been matched.

Implements docs/demo-day/matching-frequency-preregistration.md exactly (committed before any swap data was read).
Read-only against HSK mainnet 177. Raw logs, tx senders and block times are cached so a rerun does not refetch.

Usage: python scripts/demo/matching_frequency.py [--cache DIR] [--out reports/dual-market/mainnet-matching-frequency-20261204.json]
"""
import argparse
import json
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from web3 import Web3

ROOT = Path(__file__).resolve().parents[2]
RPC = "https://mainnet.hsk.xyz"
POOL = Web3.to_checksum_address("0x4ff515761864e7838B0AdB8b5b2B8B7A068905dC")
WHSK = "0xb210d2120d57b758ee163cffb43e73728c471cf1"
USDT = "0xf1b50ed67a9e2cc94ad3c477779e2d4cbfff9029"
START, END, LAST90_START = 17_714_162, 30_986_400, 27_098_400
TOPIC = Web3.keccak(text="Swap(address,address,int256,int256,uint160,uint128,int24)")
TEAM = {a.lower() for a in ("0xF0A348cD209D9EEe916Cd6aF9aC7F67932150fFf", "0x0AdAA2FF60624D2aCAD636C33f9593B621E146f3",
                            "0x0bBD1f8877B6c14BBCfab2901e6E08806657168a", "0x38708a4c3C109E02aBcae61c95e77415235a9027")}
BOT_MIN_SWAPS = 50
WINDOWS = [0, 5, 30, 150, 1800]
FEE = 0.003
GAS_USDT_PER_SETTLEMENT = 0.025
BREAK_EVEN_WHSK = 80
CHUNK = 2000


def retry(fn, *a, tries=6):
    for n in range(tries):
        try:
            return fn(*a)
        except Exception:
            if n == tries - 1:
                raise
            time.sleep(1.5 * (n + 1))


def batched(keys, method, params, pick, store, path, size=50):
    """JSON-RPC batches of `size`, 8 in flight, cache written after every round (fetch-only change, 12/4)."""
    import requests
    def one(chunk):
        body = [dict(jsonrpc="2.0", id=i, method=method, params=params(k)) for i, k in enumerate(chunk)]
        for n in range(6):
            try:
                out = requests.post(RPC, json=body, timeout=60).json()
                by_id = {r["id"]: r for r in out}
                return {k: pick(by_id[i]["result"]) for i, k in enumerate(chunk)}
            except Exception:
                time.sleep(1.5 * (n + 1))
        raise RuntimeError(f"{method} batch failed")
    chunks = [keys[i:i + size] for i in range(0, len(keys), size)]
    for r in range(0, len(chunks), 8):
        with ThreadPoolExecutor(8) as ex:
            for got in ex.map(one, chunks[r:r + 8]):
                store.update(got)
        path.write_text(json.dumps(store))


def fetch(w3, cache):
    logs_path, tx_path, blk_path = cache / "logs.json", cache / "senders.json", cache / "blocks.json"
    if logs_path.exists():
        logs = json.loads(logs_path.read_text())
    else:
        def get(lo):
            hi = min(END, lo + CHUNK - 1)
            out = retry(lambda: w3.eth.get_logs(dict(address=POOL, topics=[TOPIC], fromBlock=lo, toBlock=hi)))
            return [dict(block=lg["blockNumber"], logIndex=lg["logIndex"], tx=lg["transactionHash"].to_0x_hex(),
                         data=lg["data"].to_0x_hex()) for lg in out]
        with ThreadPoolExecutor(8) as ex:
            logs = [r for chunk in ex.map(get, range(START, END + 1, CHUNK)) for r in chunk]
        logs_path.write_text(json.dumps(logs))
    senders = json.loads(tx_path.read_text()) if tx_path.exists() else {}
    need = sorted({lg["tx"] for lg in logs} - senders.keys())
    batched(need, "eth_getTransactionByHash", lambda h: [h], lambda r: r["from"].lower(), senders, tx_path)
    blocks = json.loads(blk_path.read_text()) if blk_path.exists() else {}
    need = sorted({str(lg["block"]) for lg in logs} - blocks.keys())
    batched(need, "eth_getBlockByNumber", lambda b: [hex(int(b)), False], lambda r: int(r["timestamp"], 16),
            blocks, blk_path)
    return logs, senders, blocks


def decode(logs, senders, blocks):
    swaps = []
    for lg in sorted(logs, key=lambda r: (r["block"], r["logIndex"])):
        raw = bytes.fromhex(lg["data"][2:])
        a0 = int.from_bytes(raw[0:32], "big", signed=True)   # WHSK (token0)
        a1 = int.from_bytes(raw[32:64], "big", signed=True)  # USDT (token1)
        if a0 == 0 or a1 == 0:
            continue
        qty, usdt = abs(a0) / 1e18, abs(a1) / 1e6
        swaps.append(dict(block=lg["block"], logIndex=lg["logIndex"], tx=lg["tx"], sender=senders[lg["tx"]],
                          side="sell" if a0 > 0 else "buy", qty=qty, usdt=usdt, price=usdt / qty,
                          ts=blocks[str(lg["block"])]))
    return swaps


def match(swaps, window):
    queues = {"sell": [], "buy": []}
    pairs = []
    for s in swaps:
        opp = "buy" if s["side"] == "sell" else "sell"
        for side in ("sell", "buy"):
            queues[side] = [e for e in queues[side] if e["block"] >= s["block"] - window and e["rem"] > 1e-12]
        rem = s["qty"]
        for e in queues[opp]:
            if rem <= 1e-12:
                break
            if e["sender"] == s["sender"] or e["rem"] <= 1e-12:
                continue
            m = min(rem, e["rem"])
            e["rem"] -= m
            rem -= m
            pairs.append(dict(qty=m, usdt=m * (s["price"] + e["price"]) / 2, ts=s["ts"], block=s["block"]))
        if rem > 1e-12:
            queues[s["side"]].append(dict(block=s["block"], sender=s["sender"], rem=rem, price=s["price"]))
    return pairs


def summarize(swaps, window):
    pairs = match(swaps, window)
    vol = sum(s["qty"] for s in swaps)
    mq, mu = sum(p["qty"] for p in pairs), sum(p["usdt"] for p in pairs)
    gross = mu * FEE * 2
    big = [p for p in pairs if p["qty"] >= BREAK_EVEN_WHSK]
    monthly = defaultdict(lambda: dict(pairs=0, matchedWHSK=0.0, matchedUSDT=0.0))
    for p in pairs:
        k = datetime.fromtimestamp(p["ts"], timezone.utc).strftime("%Y-%m")
        monthly[k]["pairs"] += 1
        monthly[k]["matchedWHSK"] += p["qty"]
        monthly[k]["matchedUSDT"] += p["usdt"]
    return dict(
        windowBlocks=window, windowSeconds=window * 2,
        swaps=len(swaps), volumeWHSK=round(vol, 4), volumeUSDT=round(sum(s["usdt"] for s in swaps), 4),
        pairs=len(pairs), matchedWHSK=round(mq, 4), matchedShareOfVolume=round(mq / vol, 6) if vol else 0,
        matchedUSDT=round(mu, 4), grossSavingsUpperBoundUSDT=round(gross, 4),
        netSavingsUpperBoundUSDT=round(gross - len(pairs) * GAS_USDT_PER_SETTLEMENT, 4),
        pairsAtLeast80WHSK=len(big), matchedWHSKInPairsAtLeast80=round(sum(p["qty"] for p in big), 4),
        netSavingsUpperBoundPairsAtLeast80USDT=round(sum(p["usdt"] for p in big) * FEE * 2
                                                     - len(big) * GAS_USDT_PER_SETTLEMENT, 4),
        monthly={k: {kk: round(vv, 4) if isinstance(vv, float) else vv for kk, vv in v.items()}
                 for k, v in sorted(monthly.items())},
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cache", type=Path, default=ROOT / ".runtime/matching-cache")
    p.add_argument("--out", type=Path, default=ROOT / "reports/dual-market/mainnet-matching-frequency-20261204.json")
    a = p.parse_args()
    a.cache.mkdir(parents=True, exist_ok=True)
    w3 = Web3(Web3.HTTPProvider(RPC, request_kwargs={"timeout": 60}))
    if w3.eth.chain_id != 177:
        raise SystemExit("not chain 177")
    logs, senders, blocks = fetch(w3, a.cache)
    all_swaps = decode(logs, senders, blocks)
    a_sample = [s for s in all_swaps if s["sender"] not in TEAM]
    counts = Counter(s["sender"] for s in a_sample)
    bots = {k for k, v in counts.items() if v >= BOT_MIN_SWAPS}
    b_sample = [s for s in a_sample if s["sender"] not in bots]
    samples = dict(A_excludingTeam=a_sample, B_excludingTeamAndFrequentSenders=b_sample)
    result = dict(
        preregistration="docs/demo-day/matching-frequency-preregistration.md (commit 5629c69)",
        rpc=RPC, pool=POOL, fromBlock=START, toBlock=END, last90FromBlock=LAST90_START,
        rawSwapLogs=len(logs), decodedSwaps=len(all_swaps),
        teamSwapsExcluded=len(all_swaps) - len(a_sample),
        distinctSendersA=len(counts), frequentSenders=dict(threshold=BOT_MIN_SWAPS, count=len(bots),
                                                           swaps=sum(counts[b] for b in bots)),
        assumptions=dict(
            upperBound="assumes both sides used the service and would wait the window",
            pairUSDTValue="matched WHSK x mean of the two swaps' execution prices",
            grossSavings="matched USDT value x 0.30% x 2 sides (pool fee only, no price impact)",
            gasPerSettlementUSDT=GAS_USDT_PER_SETTLEMENT, breakEvenWHSK=BREAK_EVEN_WHSK),
        results={},
    )
    for name, sw in samples.items():
        last90 = [s for s in sw if s["block"] >= LAST90_START]
        result["results"][name] = dict(
            fullPeriod=[summarize(sw, w) for w in WINDOWS],
            last90Days=[{k: v for k, v in summarize(last90, w).items() if k != "monthly"} for w in WINDOWS])
    a.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "results"}, indent=2))
    for name, r in result["results"].items():
        print(name)
        for row in r["fullPeriod"]:
            print(" ", {k: v for k, v in row.items() if k != "monthly"})


if __name__ == "__main__":
    main()
