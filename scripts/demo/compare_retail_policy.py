"""Print a deterministic retail routing snapshot. PYTHONPATH selects the engine revision."""

import argparse
import json
from pathlib import Path
from dataclasses import replace

from backend.app.optimizer.search import Entry, compare
from backend.app.quote_engine.market import MarketSnapshot, synthetic_snapshot
from backend.app.economics.bounds import CostBreakdown
from backend.app.schemas.orders import Order, USDT, WHSK

NOW = 1_800_000_000
MEASURED = Path(__file__).resolve().parents[2] / "backend/fixtures/retail-measured-costs.json"
SIZE = 1000 * 10**18


def entry(name, number, selling, floor):
    order = Order(
        maker="0x" + f"{number:040x}",
        tokenIn=WHSK if selling else USDT,
        tokenOut=USDT if selling else WHSK,
        kind="EXACT_IN" if selling else "EXACT_OUT",
        fixedAmount=str(SIZE),
        limitAmount="79000000" if selling else "84000000",
        nonce="1",
        expiry=str(NOW + 120),
        timing="LIMIT",
        priority="SAVINGS",
        allowPartial=False,
        allowDex=False,
        allowFallback=False,
        maxCost="1000000",
        maxServiceFee="100000",
        minSaving=str(floor),
    )
    return Entry(name, order, SIZE, number)


def snapshot():
    market = synthetic_snapshot()
    market.paid_direct_cost = 10000  # assumed confirmed expense in this fixture
    costs = market.costs
    # Buyer C still needs a first approval: its measured mainnet-fork cost, not an assumption.
    # Read from this checkout so a baseline engine on PYTHONPATH gets the identical input.
    measured = json.loads(MEASURED.read_text())
    approval = int(measured["firstApproval"]["USDT"]["microUSDT"])
    market.costs = lambda owner, route, legs: replace(
        costs(owner, route, legs), approval=approval if owner == "buyerC" else 0
    )
    seller = entry("seller", 1, True, 1)
    buyers = [entry("buyerB", 2, False, 500000), entry("buyerC", 3, False, 1)]
    cases = {}
    for name, book in (
        ("constrained_buyer", buyers[:1]),
        ("both_buyers", buyers),
        ("fee_sensitive", buyers[1:]),
    ):
        result = compare(seller, book, market, NOW)
        selected = result["selected"]
        cases[name] = dict(
            directCandidates={
                c["fills"][0]["orderId"]: c["reason"] or "eligible"
                for c in result["candidates"]
                if c["kind"] == "DIRECT_MATCH" and c["fills"]
            },
            eligibleDirect=sum(
                c["eligible"]
                for c in result["candidates"]
                if c["kind"] == "DIRECT_MATCH"
            ),
            selected=None,
        )
        if selected:
            seller_row, buyer_row = selected["savings"]
            fees = sum(int(row["costs"]["service"]) for row in selected["savings"])
            cases[name]["selected"] = dict(
                buyer=buyer_row["orderId"],
                directCash=int(selected["fills"][0]["cash"]),
                sellerNet=int(seller_row["conservativeSaving"]),
                buyerNet=int(buyer_row["conservativeSaving"]),
                totalNet=int(selected["totalConservativeSavingUSDT"]),
                participantCosts=[row["costs"] for row in selected["savings"]],
                operatorExpense=market.paid_direct_cost,
                operatorFeeRevenue=fees,
                operatorUnrecovered=market.paid_direct_cost - fees,
            )
    return dict(evidence="SYNTHETIC", cashUnit="micro-USDT", cases=cases)


def replay_fork(path):
    # Both engine revisions receive identical signed-order projections, pinned
    # DEX quotes and user costs from the disposable fork execution.
    evidence = json.loads(path.read_text())
    chosen = evidence["comparison"]
    book, quotes, costs = [], {}, {}
    for index, (body, row) in enumerate(
        zip(evidence["orders"], chosen["savings"], strict=True)
    ):
        order = Order(**body)
        book.append(Entry(row["orderId"], order, int(order.fixedAmount), index))
        quotes[order.selling, int(order.fixedAmount)] = int(row["dexGross"])
        costs[row["orderId"]] = CostBreakdown(
            **{k: int(v) for k, v in row["costs"].items()}
        )
    direct_cash = sum(int(fill["cash"]) for fill in chosen["fills"])
    quotes[book[0].order.selling, int(chosen["dexFixed"])] = (
        int(chosen["savings"][0]["gross"]) - direct_cash
    )
    market = MarketSnapshot(
        evidence["snapshotHash"],
        int(evidence["snapshotBlock"]),
        "FORK_SIMULATION",
        lambda selling, size: quotes[selling, size],
        lambda owner, *_: costs[owner],
    )
    result = compare(book[0], book[1:], market, evidence["snapshotTime"])
    route = result["selected"]
    return dict(
        eligibleRoutes=sum(c["eligible"] for c in result["candidates"]),
        reasons=[c["reason"] for c in result["candidates"] if not c["eligible"]],
        netSavings=[int(row["conservativeSaving"]) for row in route["savings"]]
        if route
        else None,
        totalNet=int(route["totalConservativeSavingUSDT"]) if route else None,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fork-evidence", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            replay_fork(args.fork_evidence) if args.fork_evidence else snapshot(),
            indent=2,
        )
    )
