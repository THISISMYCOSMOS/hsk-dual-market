"""Compare discovery policies on identical synthetic supply, permissions, costs and order size."""

import json
import statistics
from time import perf_counter, time
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from eth_account import Account
from backend.app.institutional.demo import DemoMarket, PEERS, SELL_FLOOR, UNIT, intent
from backend.app.institutional.private import seal, signed
from backend.app.institutional.routing import plans, discover


def run():
    now = int(time())
    owner = Account.create()
    market = DemoMarket(owner.address, "direct", now)
    book = market.book
    order = intent(
        book.scope,
        "A",
        "Sell",
        10000,
        SELL_FLOOR,
        market.expires,
        peers=list(PEERS),
        rfq=["D", "E"],
        routes=["Institution", "Market Maker"],
    )
    valid = signed(order, owner)
    tampered = {**valid, "order": {**valid["order"], "qty": 9999}}
    try:
        book.open(seal(tampered, book.descriptor()["publicKey"]), now)
    except ValueError:
        detected = True
    else:
        raise AssertionError("tampering accepted")
    rows = []
    for model, recipients in [
        ("General RFQ", list(PEERS)),
        ("Two RFQs", ["D", "E"]),
        ("Private first", []),
        ("Rules with identical private access", []),
    ]:
        durations = []
        for _ in range(7):
            start = perf_counter()
            if recipients:
                # Same executable quote terms as the private book. New full-size RFQ to each approved venue.
                replies = [o for o in book.offers(now) if o.maker in recipients]
                plan = plans(order, replies, book.remaining, market.costs, now)[0]
            else:
                plan, _ = discover(book, order, market.adapter, market.costs, now)
            durations.append((perf_counter() - start) * 1000)
        selected = {l.peer for l in plan.legs}
        rows.append(
            dict(
                model=model,
                grossHKD=plan.gross / UNIT,
                executionCostHKD=plan.costs / UNIT,
                netHKD=plan.net / UNIT,
                filled=sum(l.qty for l in plan.legs),
                requests=len(recipients),
                recipients=len(set(recipients)),
                unfilledRecipients=len(set(recipients) - selected),
                requestedVolume=len(recipients) * order.qty,
                fieldsDisclosed=["currency pair", "side", "requested USD"]
                if recipients
                else [],
                medianSearchMs=round(statistics.median(durations), 3),
                tamperingDetected=detected if not recipients else None,
            )
        )
    return dict(
        evidence="SYNTHETIC",
        asset="USD",
        unit="HKD",
        quantity=order.qty,
        timing="Local processing, seven repetitions. RFQ network latency and client signatures excluded.",
        rows=rows,
        incrementalModelSaving=0,
        actualHSKInstitutionDemand=None,
    )


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
