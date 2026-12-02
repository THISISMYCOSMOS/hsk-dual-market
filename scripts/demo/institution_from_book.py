"""Settle on HashKey testnet 133 an institutional limit order that was placed and matched in the app.

The app's institutional limit book (table institutional_limit_fills) records each match with its
quantity and price. This script takes one USD/HKD fill, turns the taker order into the institution's
signed settlement mandate (side, filled quantity, the order's limit price, its expiry, one allowed
counterparty) and settles it in one delivery-versus-payment transaction.

Keys: the institution key and the counterparty key are test keys held by this script, standing in
for the two order owners. The operator key only deploys the demo contracts, mints test tokens and
relays. Test tokens represent USD lots and micro-HKD.

    python -m scripts.demo.institution_from_book --db app.db --local         # rehearsal on anvil
    python -m scripts.demo.institution_from_book --db app.db                 # chain 133
"""

import argparse
import json
import sqlite3
import time
from pathlib import Path

from eth_account import Account

from scripts.demo.institution import ROOT, connection, execute, gas_cap, institution, operator, reconcile
from backend.app.institutional.demo import intent
from backend.app.institutional.deployment import ensure_deployment
from backend.app.institutional.routing import Leg, Plan
from backend.app.institutional.settlement import build_mandate, sign_mandate

PAIR = ("USD", "HKD")


def read_fill(db, fill_id=None):
    """The fill and both orders, read-only. The latest USD/HKD fill unless an id is given."""
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    query = """
        SELECT f.id, f.qty AS fill_qty, f.price AS fill_price, f.timestamp,
               t.side, t.asset, t.currency, t.price AS limit_price, t.qty AS order_qty, t.expiry,
               t.token_digest AS taker, m.token_digest AS maker, m.price AS maker_price
        FROM institutional_limit_fills f
        JOIN institutional_limit_orders t ON t.id = f.taker_id
        JOIN institutional_limit_orders m ON m.id = f.maker_id
        WHERE t.asset = ? AND t.currency = ? {}
        ORDER BY f.id DESC LIMIT 1"""
    args = list(PAIR)
    if fill_id is not None:
        query, args = query.format("AND f.id = ?"), args + [fill_id]
    else:
        query = query.format("")
    row = con.execute(query, args).fetchone()
    con.close()
    if row is None:
        raise SystemExit("No USD/HKD fill in the institutional limit book")
    return dict(row)


def settle(w3, folder, local, fill):
    """One fill becomes one mandate-checked settlement. A journal per fill prevents a second send."""
    journal_folder = folder / "fills" / str(fill.get("journal", fill["id"]))
    journal_folder.mkdir(parents=True, exist_ok=True)
    prior = journal_folder / "submission.json"
    if prior.exists():
        return reconcile(w3, json.loads(prior.read_text()), local)
    if fill["expiry"] <= int(time.time()) + 60:
        raise SystemExit("The order has expired; place a new one in the app")
    account = operator(folder)
    owner = institution(folder)
    if local:
        w3.provider.make_request("anvil_setBalance", [account.address, hex(10**19)])
    if not w3.eth.get_balance(account.address):
        raise SystemExit(f"Testnet gas required · {account.address} · balance 0")
    deployment = ensure_deployment(w3, folder, account, local=local, max_gas_price=gas_cap())
    # The institution's order as placed in the app: its side and limit, for the quantity that matched.
    request = intent(
        "book-fill-" + str(fill["id"]), "A", fill["side"], fill["fill_qty"], fill["limit_price"],
        fill["expiry"], peers=["B"], routes=["Institution"],
    )
    cash = fill["fill_qty"] * fill["fill_price"]
    plan = Plan(legs=(Leg(order=fill["maker"], peer="B", qty=fill["fill_qty"], cash=cash),),
                gross=cash, costs=0, net=cash)
    # A caller that pre-funded the counterparty wallet in bulk passes its key; otherwise a fresh one.
    keys = {"B": fill.get("counterparty") or Account.create()}
    mandate = build_mandate(request, owner.address, deployment.asset.address, deployment.cash.address,
                            {"B": keys["B"].address})
    approval = sign_mandate(owner, w3.eth.chain_id, deployment.settlement.address, mandate)
    route = [dict(label="Limit book match", peer="B", quantity=fill["fill_qty"], price=fill["fill_price"],
                  bookFill=fill["id"])]
    return execute(w3, journal_folder, local, account, request, plan, keys, route, deployment, mandate, approval)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", type=Path, required=True, help="the app's SQLite database")
    parser.add_argument("--fill", type=int, help="fill id (default: the latest USD/HKD fill)")
    parser.add_argument("--local", action="store_true", help="settle on a disposable local anvil")
    parser.add_argument("--state-dir", type=Path, default=ROOT / ".runtime/institution-book")
    args = parser.parse_args()
    fill = read_fill(args.db, args.fill)
    print(json.dumps(dict(fill=fill), indent=2), flush=True)
    with connection(args.local) as w3:
        folder = args.state_dir / ("local" if args.local else "testnet")
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        print(json.dumps(dict(fill=fill["id"], result=settle(w3, folder, args.local, fill)), indent=2, default=str))


if __name__ == "__main__":
    main()
