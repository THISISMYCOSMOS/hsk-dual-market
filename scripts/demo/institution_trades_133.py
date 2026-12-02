"""Ten institutional limit-book fills settled on HashKey testnet 133, one delivery-versus-payment each.

Each pair of orders goes through the app's own limit book (SharedBook.place, the function behind the
Institutional tab's POST /preorders), so every fill is a real book match. The fill is then settled by
institution_from_book.settle under the institution's EIP-712 mandate (side, quantity, limit price,
expiry, one allowed counterparty). The test tokens for all fills are minted once up front in bulk.
Each result is recorded as fill-NN.json: tx, block, status, gas, terms and both wallets' balances of both
tokens at N-1 and N.

    python -m scripts.demo.institution_trades_133 --out DIR            # rehearsal on a fork of 133
    python -m scripts.demo.institution_trades_133 --live               # broadcast on 133 (needs go-ahead)
"""

import argparse
import json
import random
import secrets
import sys
import tempfile
import time
from pathlib import Path

from fastapi.testclient import TestClient
from web3 import Web3

from backend.app.api.main import create_app
from backend.app.institutional.demo import intent
from backend.app.institutional.deployment import artifact, ensure_deployment
from backend.app.institutional.shared_book import SharedBook
from backend.app.orderbook.store import Store
from scripts.demo import institution_evidence as ev
from scripts.demo.institution import gas_cap, institution, operator
from scripts.demo.institution_from_book import read_fill, settle

DEFAULT_OUT = ev.ROOT / "reports/dual-market/institution-trades-133"
COUNT = 10


def plan(count=COUNT):
    """Deterministic variety: both sides, 1,000-20,000 USD, distinct prices, limits 1-5 pips from the maker."""
    rng = random.Random(133)
    sides = ["Sell", "Buy"] * (count // 2)
    rng.shuffle(sides)
    offsets = rng.sample(range(-30, 31), count)
    rows = []
    for side, k in zip(sides, offsets):
        maker_price = 7_800_000 + k * 100  # one pip of USD/HKD is 0.0001 HKD = 100 micro-HKD
        pips = rng.randint(1, 5) * 100
        rows.append(dict(side=side, qty=rng.randint(1, 20) * 1000, makerPrice=maker_price,
                         limit=maker_price - pips if side == "Sell" else maker_price + pips))
    return rows


def order(side, price, qty):
    return intent("s", "A", side, qty, price, int(time.time()) + 3600, peers=["B"], routes=["Institution"],
                  timing="LIMIT")


def place(book, db, row):
    """Maker order first, then the institution's taker order; the book matches them."""
    maker_side = "Buy" if row["side"] == "Sell" else "Sell"
    book.place(secrets.token_hex(32), order(maker_side, row["makerPrice"], row["qty"]))
    book.place(secrets.token_hex(32), order(row["side"], row["limit"], row["qty"]))
    fill = read_fill(db)
    if (fill["side"], fill["fill_qty"], fill["fill_price"], fill["limit_price"]) != (
            row["side"], row["qty"], row["makerPrice"], row["limit"]):
        raise RuntimeError("BOOK_FILL_DIFFERS_FROM_ORDERS")
    return fill


def record_of(w3, deployment, result, fill, wallets, live, funding):
    contract = deployment.settlement
    receipt = w3.eth.get_transaction_receipt(result["txHash"])
    tx = w3.eth.get_transaction(result["txHash"])
    _, args = contract.decode_function_input(tx["input"])
    mandate, fills = args["m"], args["fills"]
    allowed = [Web3.to_checksum_address(a) for a in ev.part(mandate, 8, "counterparties")]
    delivery = fills[0]
    n = receipt.blockNumber
    token_addresses = ev.tokens(w3, deployment)
    contracts = token_addresses[2]
    wallets = [ev.part(mandate, 1, "institution"), ev.part(delivery, 0, "counterparty")]
    before, after = ev.balances(contracts, wallets, n - 1), ev.balances(contracts, wallets, n)
    quantity, cash = int(ev.part(delivery, 1, "qty")), int(ev.part(delivery, 2, "cash"))
    sell = not ev.part(mandate, 4, "buysAsset")
    sign = -1 if sell else 1  # the institution's asset delta per unit
    deltas = {}
    for w in wallets:
        deltas[w] = {t: int(after[w][t]) - int(before[w][t]) for t in ("asset", "cash")}
    inst, peer = wallets
    expected = {inst: {"asset": sign * quantity, "cash": -sign * cash}, peer: {"asset": -sign * quantity, "cash": sign * cash}}
    if deltas != expected or receipt.status != 1:
        raise RuntimeError(f"RECONCILIATION_FAILED {deltas} != {expected}")
    return dict(
        evidence="HSK_TESTNET" if live else "TESTNET_133_FORK_REHEARSAL",
        chainId=w3.eth.chain_id,
        contract=contract.address,
        assetToken=token_addresses[0], cashToken=token_addresses[1],
        what="An institutional limit order placed and matched in the app's limit book, settled in one "
             "delivery-versus-payment transaction under the institution's EIP-712 mandate",
        pair="USD/HKD",
        txHash=result["txHash"], block=n, status=receipt.status, gasUsed=receipt.gasUsed,
        l2FeeWei=result.get("l2FeeWei"), l1FeeWei=result.get("l1FeeWei"),
        relayer=tx["from"],
        side="Sell" if sell else "Buy",
        quantity=quantity,
        limitPrice=int(ev.part(mandate, 6, "limitPrice")),
        fillPrice=cash // quantity, cash=cash,
        expiry=int(ev.part(mandate, 7, "expiry")),
        allowedCounterparty=allowed[0], allowedCounterparties=allowed,
        institution=inst, counterparty=peer,
        bookFill=dict(id=fill["id"], takerOrderDigest=fill["taker"], makerOrderDigest=fill["maker"],
                      matchedAt=fill["timestamp"], takerOrderQty=fill["order_qty"]),
        units=dict(quantity="USD (test token units)", price="micro-HKD per USD", cash="micro-HKD (test token units)"),
        balances=dict(blockBefore=n - 1, blockAfter=n, before=before, after=after),
        deltas=deltas,
        bulkFundingTxs=funding,
        note="The demo tokens emit no Transfer events; balances are balanceOf at blocks N-1 and N.",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--live", action="store_true", help="broadcast on testnet 133")
    parser.add_argument("--out", type=Path, help="output folder (required for a rehearsal)")
    parser.add_argument("--count", type=int, default=COUNT)
    parser.add_argument("--only", type=int, help="run just this fill number")
    args = parser.parse_args()
    out = args.out or (DEFAULT_OUT if args.live else None)
    if out is None:
        raise SystemExit("A rehearsal needs --out outside the reports folder")
    out.mkdir(parents=True, exist_ok=True)
    rows = plan(args.count)
    with ev.chain(args.live) as (w3, state), tempfile.TemporaryDirectory() as tmp:
        account = operator(state)
        owner = institution(state)
        if not args.live:
            w3.provider.make_request("anvil_setBalance", [account.address, hex(10**19)])
        if w3.eth.get_balance(account.address) < ev.FLOOR_WEI:
            raise SystemExit("OPERATOR_BALANCE_BELOW_FLOOR")
        ev.guard(w3, account.address, args.live)
        deployment = ensure_deployment(w3, state, account, local=False, max_gas_price=gas_cap())
        wanted = [n for n in range(1, len(rows) + 1) if args.only in (None, n)]
        todo = [n for n in wanted if not (out / f"fill-{n:02d}.json").exists()]
        print(json.dumps(dict(chain=w3.eth.chain_id, relayer=account.address, balanceWei=w3.eth.get_balance(account.address),
                              contract=deployment.settlement.address, todo=todo)), flush=True)
        # One bulk mint for every pending fill: the institution's worst case, each counterparty's exact need.
        needs = {owner.address: [0, 0]}
        for n in todo:
            row, peer = rows[n - 1], ev.derived(state, f"trade-{n}").address
            cash_at_limit, cash = row["qty"] * row["limit"], row["qty"] * row["makerPrice"]
            if row["side"] == "Sell":
                needs[owner.address][0] += row["qty"]
                needs[peer] = (0, cash)
            else:
                needs[owner.address][1] += cash_at_limit
                needs[peer] = (row["qty"], 0)
        needs = {w: tuple(v) for w, v in needs.items() if any(v)}
        funding = ev.bulk_fund(w3, deployment, account, needs)
        print(json.dumps(dict(bulkFundingTxs=funding, wallets=len(needs))), flush=True)
        db = str(Path(tmp) / "book.db")
        with TestClient(create_app("sqlite:///" + db, "MOCK", run_worker=False)):
            pass
        book = SharedBook(Store("sqlite:///" + db))
        for n in todo:
            fill = place(book, db, rows[n - 1])
            fill = dict(fill, journal=f"trade-{n:02d}", counterparty=ev.derived(state, f"trade-{n}"))
            result = settle(w3, state, False, fill)
            if result.get("status") != "Confirmed" or not result.get("balancesReconciled"):
                raise SystemExit(f"fill {n} not confirmed: {result}")
            body = record_of(w3, deployment, result, fill, None, args.live, funding)
            (out / f"fill-{n:02d}.json").write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(dict(fill=n, tx=body["txHash"], block=body["block"], status=body["status"],
                                  side=body["side"], quantity=body["quantity"], fillPrice=body["fillPrice"],
                                  balanceWei=w3.eth.get_balance(account.address))), flush=True)


if __name__ == "__main__":
    sys.exit(main())
