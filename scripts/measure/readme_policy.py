"""README policy measurement: DEX route vs our routes, old vs new engine, by size.

PYTHONPATH selects the engine revision. Run once per revision, the second run writes the report:

  PYTHONPATH=/tmp/rev-287d12b python scripts/measure/readme_policy.py --label old --out /tmp/readme-old.json
  PYTHONPATH=. python scripts/measure/readme_policy.py --label new --baseline /tmp/readme-old.json \
      --report reports/dual-market/readme-measurement

Market quotes are SYNTHETIC_QUOTE (constant-product fixture with the measured first-approval cost);
no recorded multi-size quote loader exists in the engine. Counter orders are always synthetic.
No network or chain access. Clock and inputs are fixed.
"""

import argparse
import hashlib
import json
import statistics
from math import ceil, floor
from pathlib import Path

NOW = 1_800_000_000
WAD = 10**18
SIZES = ["0.03", "1", "10", "100", "1000"]
SHAPES = ["same_size", "partial_60", "two_orders", "none"]
FLOORS = ["0", "1", "25pct", "100pct"]  # "0": taker floor 0 (the engine allows DEX fallback only then)
CAPS = ["absent", "0", "1000"]
MODES = ["IMMEDIATE_FALLBACK", "LIMIT_SAVINGS"]
SIDES = ["Sell", "Buy"]
DIRECT_KINDS = {"DIRECT_MATCH", "MULTI_ORDER_MATCH", "HYBRID_MATCH", "PARTIAL_AND_KEEP"}
SHORT = {
    "DEX_ONLY": "DEX_ONLY",
    "VALID_DEX_ROUTE": "DEX_ROUTE",
    "DIRECT_MATCH": "DIRECT",
    "MULTI_ORDER_MATCH": "MULTI",
    "HYBRID_MATCH": "HYBRID",
    "PARTIAL_AND_KEEP": "PARTIAL",
    None: "none",
}
REASON_ORDER = ["BENEFIT_SPLIT_DEVIATION", "FEE_ROOM_UNAVAILABLE", "INSUFFICIENT_SAVING"]
ENGINE_FILES = Path(__file__).resolve()


def case_grid(quote):
    """Pure input records (no engine objects), so both revisions hash identically."""
    cases = []
    for side in SIDES:
        for size in SIZES:
            raw = int(round(float(size) * 1e6)) * 10**12  # exact WHSK raw units, 6 decimals
            for shape in SHAPES:
                parts = {
                    "same_size": [raw],
                    "partial_60": [raw * 6 // 10],
                    "two_orders": [raw * 6 // 10, raw - raw * 6 // 10],
                    "none": [],
                }[shape]
                matched = sum(parts) or raw
                for floor_name in FLOORS:
                    for cap in CAPS:
                        for mode in MODES:
                            cases.append(
                                dict(
                                    id=len(cases),
                                    side=side,
                                    sizeWHSK=size,
                                    sizeRaw=str(raw),
                                    shape=shape,
                                    counterRaw=[str(p) for p in parts],
                                    floor=floor_name,
                                    feeCap=cap,
                                    mode=mode,
                                    floors=floors_for(side, raw, parts, matched, floor_name, quote),
                                )
                            )
    return cases


def surplus_half(qty, quote):
    """Even-split expected saving of an order matching `qty` (fixture quotes only)."""
    if qty <= 0:
        return 0
    return max(0, (quote(False, qty) - quote(True, qty)) // 2)


def floors_for(side, raw, parts, matched, name, quote):
    expected = [surplus_half(matched, quote)] + [surplus_half(p, quote) for p in parts]
    if name == "0":
        return [0] + [1] * (len(expected) - 1)
    if name == "1":
        return [1] * len(expected)
    pct = 25 if name == "25pct" else 100
    return [max(1, e * pct // 100) for e in expected]


def input_hash(cases):
    body = json.dumps(cases, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


def run_case(case, engine):
    Order, Entry, compare = engine["Order"], engine["Entry"], engine["compare"]
    WHSK, USDT, market = engine["WHSK"], engine["USDT"], engine["market"]
    taker_sells = case["side"] == "Sell"
    cap = None if case["feeCap"] == "absent" else case["feeCap"]
    size = int(case["sizeRaw"])

    def order(number, selling, qty, floor_value, taker):
        rate = 79000 if selling else 84000
        limit = -(-rate * qty // WAD) if selling else rate * qty // WAD
        fast = taker and case["mode"] == "IMMEDIATE_FALLBACK"
        return Order(
            maker="0x" + f"{number:040x}",
            tokenIn=WHSK if selling else USDT,
            tokenOut=USDT if selling else WHSK,
            kind="EXACT_IN" if selling else "EXACT_OUT",
            fixedAmount=str(qty),
            limitAmount=str(max(1, limit)),
            nonce="1",
            expiry=str(NOW + 120),
            timing="IMMEDIATE" if fast else "LIMIT",
            allowPartial=(not fast) if taker else False,
            allowDex=bool(taker),
            allowFallback=bool(fast),
            priority="SPEED" if fast else "SAVINGS",
            maxCost="1000000",
            maxServiceFee=cap,
            minSaving=str(floor_value),
        )

    taker_order = order(1, taker_sells, size, case["floors"][0], True)
    taker = Entry("taker", taker_order, size, 0)
    makers = [
        Entry(f"counter{i + 1}", order(2 + i, not taker_sells, int(q), case["floors"][1 + i], False), int(q), i + 1)
        for i, q in enumerate(case["counterRaw"])
    ]
    result = compare(taker, makers, market, NOW)
    chosen = result["selected"]
    candidates = result["candidates"]
    direct = [c for c in candidates if c["kind"] in DIRECT_KINDS]
    reasons = sorted({c["reason"] for c in direct if not c["eligible"] and c["reason"]})
    if not makers:
        blocked = "NO_COUNTER_ORDER"
    elif chosen and chosen["kind"] in DIRECT_KINDS:
        blocked = None
    elif not direct:
        blocked = "NO_DIRECT_CANDIDATE"
    else:
        known = [r for r in REASON_ORDER if r in reasons]
        blocked = (known or reasons or ["UNKNOWN"])[0]
    row = dict(
        id=case["id"],
        quoteLabel="SYNTHETIC_QUOTE",
        counterLabel="SYNTHETIC",
        selected=SHORT[chosen["kind"] if chosen else None],
        directSelected=bool(chosen and chosen["kind"] in DIRECT_KINDS),
        blockedReason=blocked,
        allReasons=reasons,
        counters=len(makers),
        participantNets=[],
        participantFees=[],
        operatorDirectCost=market.paid_direct_cost,
        recovery=None,
        movedFromEvenSplit=None,
    )
    if chosen:
        nets = [int(s["conservativeSaving"]) for s in chosen["savings"]]
        fees = [int(s["costs"]["service"]) for s in chosen["savings"]]
        row.update(participantNets=nets, participantFees=fees)
        if row["directSelected"] and market.paid_direct_cost:
            row["recovery"] = sum(fees) / market.paid_direct_cost
        row["movedFromEvenSplit"] = moved(engine, taker, makers, chosen, market)
    return row


def moved(engine, taker, makers, chosen, market):
    """Did the engine leave allocate()'s even split? None when not a direct selection."""
    if chosen["kind"] not in DIRECT_KINDS:
        return None
    try:
        search, allocate = engine["search"], engine["allocate"]
        fills = [(e, int(f["fixed"])) for f in chosen["fills"] for e in makers if e.id == f["orderId"]]
        size = int(chosen["fixedFilled"])
        residual = int(chosen["dexFixed"])
        route = chosen["kind"]
        t = search.terms(taker, size, market, route, len(fills))
        ms = [search.terms(e, q, market, route, 1) for e, q in fills]
        rest = market.quote(taker.order.selling, residual) if residual else 0
        even = allocate(t, ms, rest)
        return [int(f["cash"]) for f in chosen["fills"]] != even
    except Exception:
        return None


def load_engine():
    import backend
    from backend.app.economics.bounds import allocate
    from backend.app.optimizer import search
    from backend.app.optimizer.search import Entry, compare
    from backend.app.quote_engine.market import synthetic_snapshot
    from backend.app.schemas.orders import Order, USDT, WHSK

    market = synthetic_snapshot()
    market.paid_direct_cost = int(market.paid_direct_cost)
    return dict(
        Order=Order, Entry=Entry, compare=compare, WHSK=WHSK, USDT=USDT, market=market,
        search=search, allocate=allocate, backend_path=str(Path(list(backend.__path__)[0]).resolve()),
    )


def measure(label):
    engine = load_engine()
    market = engine["market"]
    cases = case_grid(market.quote)
    rows, dropped = [], []
    for case in cases:
        try:
            rows.append(run_case(case, engine))
        except Exception as exc:  # unsupported combination: counted, not hidden
            dropped.append(dict(id=case["id"], error=type(exc).__name__ + ": " + str(exc)[:120]))
    return dict(
        label=label,
        enginePath=engine["backend_path"],
        marketBlockHash=market.block_hash,
        operatorDirectCostMicroUSDT=market.paid_direct_cost,
        inputHash=input_hash(cases),
        inputCount=len(cases),
        cases=cases,
        rows=rows,
        dropped=dropped,
    )


# ---- report (pure Python, no engine) --------------------------------------------------------


def med(values):
    return int(statistics.median(values)) if values else None


def counter_net(row):
    return sum(row["participantNets"][1:])


def table_overall(cases, old, new):
    out = {}
    for name, run in (("old", old), ("new", new)):
        rows = run["rows"]
        with_counter = [r for r in rows if r["counters"]]
        blocked = {}
        for r in with_counter:
            if not r["directSelected"]:
                blocked[r["blockedReason"]] = blocked.get(r["blockedReason"], 0) + 1
        out[name] = dict(
            total=len(rows),
            withCounterOrder=len(with_counter),
            directSelected=sum(r["directSelected"] for r in rows),
            dexOnlySelected=sum(r["selected"] in ("DEX_ONLY", "DEX_ROUTE") for r in rows),
            noRoute=sum(r["selected"] == "none" for r in rows),
            blockedByReason=dict(sorted(blocked.items())),
            dropped=len(run["dropped"]),
        )
    o = {r["id"]: r for r in old["rows"]}
    n = {r["id"]: r for r in new["rows"]}
    out["newSettlesOldDidNot"] = [i for i in n if i in o and n[i]["directSelected"] and not o[i]["directSelected"]]
    out["oldSettlesNewDidNot"] = [i for i in n if i in o and o[i]["directSelected"] and not n[i]["directSelected"]]
    return out


def table_sizes(cases, old, new):
    sizes = {}
    for name, run in (("old", old), ("new", new)):
        for size in SIZES:
            ids = {c["id"] for c in cases if c["sizeWHSK"] == size}
            rows = [r for r in run["rows"] if r["id"] in ids and r["counters"]]
            sel = [r for r in rows if r["directSelected"]]
            fees = [r["participantFees"][0] for r in sel]
            sizes.setdefault(size, {})[name] = dict(
                casesWithCounter=len(rows),
                directSelected=len(sel),
                share=round(len(sel) / len(rows), 4) if rows else None,
                takerNetMedian=med([r["participantNets"][0] for r in sel]),
                takerNetMin=min([r["participantNets"][0] for r in sel], default=None),
                counterNetMedian=med([counter_net(r) for r in sel]),
                counterNetMin=min([counter_net(r) for r in sel], default=None),
                feeMedian=med(fees),
                recoveryMedian=round(statistics.median([r["recovery"] for r in sel]), 4) if sel else None,
                selectedWithFeeGE1=sum(1 for r in sel if r["participantFees"][0] >= 1),
            )
    smallest = {}
    for name, run in (("old", old), ("new", new)):
        by_id = {r["id"]: r for r in run["rows"]}
        hit = [
            float(c["sizeWHSK"])
            for c in cases
            if c["id"] in by_id and by_id[c["id"]]["directSelected"] and by_id[c["id"]]["participantFees"][0] >= 1
        ]
        smallest[name] = min(hit) if hit else None
    return sizes, smallest


def table_worse(cases, old, new):
    o = {r["id"]: r for r in old["rows"]}
    rows = []
    for r in new["rows"]:
        p = o.get(r["id"])
        if not p or not r["participantNets"] or not p["participantNets"]:
            continue
        d_taker = r["participantNets"][0] - p["participantNets"][0]
        d_counter = counter_net(r) - counter_net(p)
        if d_taker < 0 or d_counter < 0:
            rows.append(dict(id=r["id"], oldSelected=p["selected"], newSelected=r["selected"],
                             takerDelta=d_taker, counterDelta=d_counter,
                             newFees=r["participantFees"], oldFees=p["participantFees"]))
    return rows


def limits(cases, old, new, sizes, smallest, overall):
    lines = []
    lines.append(f"Smallest size with a selected direct match and fee >= 1: old {smallest['old']}, new {smallest['new']} WHSK (this grid).")
    for size in SIZES:
        n = sizes[size]["new"]
        if n["directSelected"] == 0:
            lines.append(f"Size {size} WHSK: the new engine selects no direct route in any of {n['casesWithCounter']} cases with a counter order.")
        elif n["recoveryMedian"] is not None and n["recoveryMedian"] < 1:
            lines.append(f"Size {size} WHSK: median operator cost recovery is {n['recoveryMedian']:.1%} (< 100%).")
    zero = [r["id"] for r in new["rows"] if r["directSelected"] and min(r["participantFees"]) < 1]
    lines.append(f"New engine direct selections with a zero fee: {len(zero)}.")
    lines.append(f"Cases the new engine blocks that the old one settled: {len(overall['oldSettlesNewDidNot'])}.")
    lines.append(f"Cases the new engine settles that the old one did not: {len(overall['newSettlesOldDidNot'])}.")
    if overall["new"]["dropped"] or overall["old"]["dropped"]:
        lines.append(f"Dropped combinations (invalid input): old {overall['old']['dropped']}, new {overall['new']['dropped']}.")
    return lines


def write_report(base, new, old, path):
    if old["inputHash"] != new["inputHash"]:
        raise SystemExit("input hashes differ: the two runs did not use identical inputs")
    cases = new["cases"]
    overall = table_overall(cases, old, new)
    sizes, smallest = table_sizes(cases, old, new)
    worse = table_worse(cases, old, new)
    lim = limits(cases, old, new, sizes, smallest, overall)
    data = dict(
        labels=dict(quotes="SYNTHETIC_QUOTE (constant-product fixture, measured costs)", counterOrders="SYNTHETIC"),
        inputHash=new["inputHash"], inputCount=new["inputCount"],
        engines=dict(old=old["enginePath"], new=new["enginePath"]),
        operatorDirectCostMicroUSDT=new["operatorDirectCostMicroUSDT"],
        grid=dict(sides=SIDES, sizesWHSK=SIZES, shapes=SHAPES, floors=FLOORS, feeCaps=CAPS, takerModes=MODES),
        overall=overall, bySize=sizes, smallestSizeFeeGE1=smallest, worseCases=worse, limits=lim,
        runs=dict(old=old, new=new),
    )
    Path(str(base) + ".json").write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    Path(str(base) + ".md").write_text(markdown(data, overall, sizes, worse, lim))


def markdown(d, overall, sizes, worse, lim):
    o, n = overall["old"], overall["new"]
    cost = d["operatorDirectCostMicroUSDT"]
    L = ["# README policy measurement", ""]
    L += [
        "Old = commit 287d12b (3% benefit-split rule). New = current worktree (split removed, minimum fee, equal fee for every participant of a multi-party match).",
        "",
        "## Data labels",
        "- Quotes: **SYNTHETIC_QUOTE**. The engine has no loader for recorded multi-size mainnet quotes; the fixture pool (81,000 USDT per WHSK, 0.3% fee) is used with the measured first-approval cost (backend/fixtures/retail-measured-costs.json, mainnet-fork block 30,592,078). Every row carries this label.",
        "- Counter orders: **SYNTHETIC** in every row.",
        f"- Operator direct cost per settlement: {cost} micro-USDT (measured). Recovery = total fees / this cost.",
        f"- Input set: {d['inputCount']} cases, sha256 `{d['inputHash']}` (identical for both runs; verified before writing).",
        "- Units: micro-USDT unless stated. Net saving = saving vs the DEX route after all costs and fees.",
        "",
        "## Reproduce",
        "```",
        "git -C ~/hsk-wt/retail archive 287d12b | tar -x -C /tmp/rev-287d12b   # once",
        "PYTHONPATH=/tmp/rev-287d12b python scripts/measure/readme_policy.py --label old --out /tmp/readme-old.json",
        "PYTHONPATH=. python scripts/measure/readme_policy.py --label new --baseline /tmp/readme-old.json --report reports/dual-market/readme-measurement",
        "```",
        "",
        "## Grid and denominators",
        f"Sides {d['grid']['sides']}, sizes {d['grid']['sizesWHSK']} WHSK, counter shapes {d['grid']['shapes']}, signed minimum net saving {d['grid']['floors']} (0 = taker 0 and counters 1, the only way the engine lets the DEX fallback win; 25pct/100pct of each side's expected even-split saving), signed fee cap {d['grid']['feeCaps']} (absent = maxCost), taker modes {d['grid']['takerModes']}. Denominator of tables 1-2: cases that have at least one counter order (the `none` shape only has a DEX route).",
        "",
        "## 1. Overall",
        "| | old | new |",
        "|---|---|---|",
        f"| cases total | {o['total']} | {n['total']} |",
        f"| cases with a counter order (denominator) | {o['withCounterOrder']} | {n['withCounterOrder']} |",
        f"| direct route selected (any kind) | {o['directSelected']} / {o['withCounterOrder']} | {n['directSelected']} / {n['withCounterOrder']} |",
        f"| DEX route selected | {o['dexOnlySelected']} / {o['total']} | {n['dexOnlySelected']} / {n['total']} |",
        f"| no route | {o['noRoute']} / {o['total']} | {n['noRoute']} / {n['total']} |",
        f"| dropped (invalid input) | {o['dropped']} | {n['dropped']} |",
        "",
        "Blocked cases (counter order present, no direct route selected), by reason:",
        "",
        "| reason | old | new |",
        "|---|---|---|",
    ]
    for reason in sorted(set(o["blockedByReason"]) | set(n["blockedByReason"])):
        L.append(f"| {reason} | {o['blockedByReason'].get(reason, 0)} | {n['blockedByReason'].get(reason, 0)} |")
    L += [
        "",
        f"New engine settles a direct match the old one did not: {len(overall['newSettlesOldDidNot'])} cases. Old settles, new does not: {len(overall['oldSettlesNewDidNot'])} cases.",
        "",
        "## 2. By size (cases with a counter order)",
        "Net savings are for selected direct routes; counter side = sum over counter orders.",
        "",
        "| size WHSK | engine | direct / cases | taker net median (min) | counter net median (min) | fee median | recovery median | selected with fee>=1 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for size, v in sizes.items():
        for eng in ("old", "new"):
            s = v[eng]
            rec = "-" if s["recoveryMedian"] is None else f"{s['recoveryMedian']:.1%}"
            L.append(
                f"| {size} | {eng} | {s['directSelected']} / {s['casesWithCounter']} | {s['takerNetMedian']} ({s['takerNetMin']}) | {s['counterNetMedian']} ({s['counterNetMin']}) | {s['feeMedian']} | {rec} | {s['selectedWithFeeGE1']} |"
            )
    L += ["", f"Smallest size where a direct match is selected with fee >= 1: old {d['smallestSizeFeeGE1']['old']}, new {d['smallestSizeFeeGE1']['new']} WHSK.", ""]
    L += ["## 3. Worse cases", f"Cases where the taker or the counter side nets less in the new engine than in the old one (both selected a route): **{len(worse)}**. Full list in the JSON (`worseCases`).", ""]
    by = {}
    for w in worse:
        by.setdefault((w["oldSelected"], w["newSelected"]), []).append(w)
    L += ["| old route | new route | cases | worst taker delta | worst counter delta |", "|---|---|---|---|---|"]
    for (a, b), ws in sorted(by.items()):
        L.append(f"| {a} | {b} | {len(ws)} | {min(w['takerDelta'] for w in ws)} | {min(w['counterDelta'] for w in ws)} |")
    L += ["", "Largest 15 total losses:", "", "| case | old -> new | taker delta | counter delta | new fees |", "|---|---|---|---|---|"]
    for w in sorted(worse, key=lambda w: w["takerDelta"] + w["counterDelta"])[:15]:
        L.append(f"| {w['id']} | {w['oldSelected']} -> {w['newSelected']} | {w['takerDelta']} | {w['counterDelta']} | {w['newFees']} |")
    L += ["", "## 4. Limits found"] + [f"- {x}" for x in lim]
    L += ["", "Counter orders and quotes are synthetic; none of these numbers is an observed mainnet result.", ""]
    return "\n".join(L)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    run = measure(args.label)
    if args.out:
        args.out.write_text(json.dumps(run, sort_keys=True) + "\n")
    if args.report:
        write_report(args.report, run, json.loads(args.baseline.read_text()), args.report)


if __name__ == "__main__":
    main()
