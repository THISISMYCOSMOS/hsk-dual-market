"""Independently reconcile the isolated fixture and compare eligible plans."""

import json
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

from backend.app.institutional.book import Book


def verify(params):
    config = json.loads(Path(params["configPath"]).read_text())
    key = bytes.fromhex(Path(params["keyPath"]).read_text().strip())
    ledger = Path(params["ledgerPath"])
    balances = config["balances"]
    assert b'"approvedPeers"' not in ledger.read_bytes()
    assert b'"limitMicroUSDTPerLot"' not in ledger.read_bytes()
    assert all(owner.encode() not in ledger.read_bytes() for owner in balances)
    options = dict(
        leg_cost=config["legCost"], operator_cost=config["operatorCost"],
        profit=config["minimumProfit"],
    )
    book = Book(ledger, key, config["scope"], balances, **options)
    with book.transaction() as conn:
        rows = book.orders(conn)
        trades = defaultdict(list)
        deltas = defaultdict(lambda: defaultdict(int))
        for row in rows.values():
            for fill in row["fills"]:
                assert fill["evidence"] == "MOCK"
                trades[fill["tradeId"]].append(fill)
                deltas[fill["owner"]]["USDT"] += fill["cashDelta"]
                deltas[fill["owner"]][fill["asset"]] += fill["lotDelta"]
        for owner, starting in balances.items():
            wallet = book.get(conn, book.wallet_id(owner))
            for asset in starting.keys() | wallet.keys() | deltas[owner].keys():
                assert wallet.get(asset, 0) - starting.get(asset, 0) == deltas[owner][asset]
        assert len(trades) == 2
        for fills in trades.values():
            assert len(fills) == 3
            assert sum(fill["lotDelta"] for fill in fills) == 0
            assert sum(fill["cashDelta"] + fill["cost"] for fill in fills) == 0

    # Restore only original Case 4 mandates to a fresh local simulation to
    # independently evaluate the crossed single- and multi-partner candidates.
    with tempfile.TemporaryDirectory(dir=ledger.parent) as isolated:
        projection = Book(Path(isolated) / "verify.db", key, config["scope"], balances, **options)
        original = {
            identity: dict(order=rows[identity]["order"], remaining=rows[identity]["order"]["lots"], fills=[])
            for identity in params["orderIds"]
        }
        case4 = params["case4"]
        with projection.transaction() as conn:
            plans = projection.choices(conn, case4, original[case4], original, int(time.time()))
        fitted, alternate = plans[0], next(plan for plan in plans if len(plan) == 2)
        assert len(fitted) == 3
        assert fitted[0]["cashDelta"] == rows[case4]["fills"][0]["cashDelta"]
        assert fitted[0]["cashDelta"] > alternate[0]["cashDelta"]
        assert rows[params["pending"]]["remaining"] == 0
        return {"valid": True, "alternativeNetMicroUSDT": alternate[0]["cashDelta"]}


if __name__ == "__main__":
    print(json.dumps(verify(json.load(sys.stdin))))
