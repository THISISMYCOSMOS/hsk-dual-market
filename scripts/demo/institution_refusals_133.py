"""Five mined refusals of InstitutionalSettlement on HashKey testnet 133, one per guard.

Each case builds fresh, otherwise-valid terms, then breaks exactly one thing. The settlement is sent from the
operator relayer with an explicit gas limit (no estimateGas, no eth_call preflight), is mined with status 0,
and the revert is decoded by replaying the same call at block N-1. Balances of the institution and both
counterparties are read at N-1 and N: nothing moves.

  1 expired-mandate             mandate expiry in the past                       -> Expired
  2 counterparty-not-permitted  a wallet the mandate does not allow settles       -> CounterpartyNotPermitted
  3 limit-price-breached        fill price worse than the signed limit            -> LimitPriceBreached
  4 operator-signed-mandate     mandate signed by the relayer, not the institution -> Unauthorized
  5 already-settled             the same settled order sent a second time         -> InvalidBatch (used[intent])

    python -m scripts.demo.institution_refusals_133 --out DIR     # fork of 133 (nothing broadcast)
    python -m scripts.demo.institution_refusals_133 --live        # broadcast on 133
"""

import argparse
import json
import sys
import time
from pathlib import Path

from eth_account.messages import encode_defunct
from web3 import Web3

from backend.app.institutional.demo import intent
from backend.app.institutional.deployment import ensure_deployment
from backend.app.institutional.settlement import build_mandate, mandate_tuple, sign_mandate
from scripts.demo import institution_evidence as ev
from scripts.demo.institution import gas_cap, institution, operator

DEFAULT_OUT = ev.ROOT / "reports/dual-market/institution-refusals-133"
CASES = [
    ("expired-mandate", "Expired"),
    ("counterparty-not-permitted", "CounterpartyNotPermitted"),
    ("limit-price-breached", "LimitPriceBreached"),
    ("operator-signed-mandate", "Unauthorized"),
    ("already-settled", "InvalidBatch"),
]
QTY, LIMIT = 1000, 7_800_000
NOTE = "explicit gas limit; estimateGas and eth_call preflight skipped"


def terms(case, deployment, owner, relayer, allowed, other, chain_id):
    """(mandate, signature, fills, signers) for one case; every field valid except the one under test."""
    now = int(time.time())
    expiry = now - 120 if case == "expired-mandate" else now + 3600
    request = intent("refusal-" + case, "A", "Sell", QTY, LIMIT, expiry, peers=["B"], routes=["Institution"])
    mandate = build_mandate(request, owner.address, deployment.asset.address, deployment.cash.address,
                            {"B": allowed.address})
    signer = relayer if case == "operator-signed-mandate" else owner
    signature = sign_mandate(signer, chain_id, deployment.settlement.address, mandate)
    price = LIMIT - 1000 if case == "limit-price-breached" else LIMIT + 500  # a Sell must be paid at least the limit
    peer = other if case == "counterparty-not-permitted" else allowed
    return mandate, signature, [(peer.address, QTY, QTY * price)], [peer]


def calldata(deployment, mandate, signature, fills, signers):
    contract = deployment.settlement
    tuple_ = mandate_tuple(mandate)
    digest = contract.functions.digest(tuple_, fills).call()
    sigs = [s.sign_message(encode_defunct(primitive=digest)).signature for s in signers]
    return contract.encode_abi("settle", args=[tuple_, fills, bytes(signature), sigs])


def send(w3, account, to, data):
    """One transaction with an explicit gas limit; waits for the receipt and returns (hash, receipt, call)."""
    price = w3.eth.gas_price
    if price > gas_cap():
        raise RuntimeError("GAS_PRICE_ABOVE_CAP")
    nonce = w3.eth.get_transaction_count(account.address, "latest")
    call = {"from": account.address, "to": to, "value": 0, "data": data}
    raw = account.sign_transaction(dict(call, gas=ev.GAS_LIMIT, gasPrice=price, chainId=w3.eth.chain_id, nonce=nonce))
    digest = w3.eth.send_raw_transaction(raw.raw_transaction)
    return Web3.to_hex(digest), w3.eth.wait_for_transaction_receipt(digest, timeout=180), call


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--live", action="store_true", help="broadcast on testnet 133")
    parser.add_argument("--out", type=Path, help="output folder (required for a rehearsal)")
    parser.add_argument("--only", type=int, help="run just this case number (case 5 includes its first settlement)")
    args = parser.parse_args()
    out = args.out or (DEFAULT_OUT if args.live else None)
    if out is None:
        raise SystemExit("A rehearsal needs --out outside the reports folder")
    out.mkdir(parents=True, exist_ok=True)
    with ev.chain(args.live) as (w3, state):
        account, owner = operator(state), institution(state)
        if not args.live:
            w3.provider.make_request("anvil_setBalance", [account.address, hex(10**19)])
        ev.guard(w3, account.address, args.live)
        deployment = ensure_deployment(w3, state, account, local=False, max_gas_price=gas_cap())
        contract = deployment.settlement
        errors = ev.selectors(contract)
        allowed, other = ev.derived(state, "refusal-allowed"), ev.derived(state, "refusal-other")
        wallets = [owner.address, allowed.address, other.address]
        asset_address, cash_address, token_contracts = ev.tokens(w3, deployment)
        # One bulk mint covers every case, including the first settlement of case 5 and the retry after it.
        funding = ev.bulk_fund(w3, deployment, account, {
            owner.address: (2 * QTY, 0),
            allowed.address: (0, 2 * QTY * (LIMIT + 500)),
            other.address: (0, 2 * QTY * (LIMIT + 500)),
        })
        print(json.dumps(dict(chain=w3.eth.chain_id, relayer=account.address, fundingTxs=funding)), flush=True)
        for number, (case, expected) in enumerate(CASES, 1):
            file = out / f"refusal-{number:02d}-{case}.json"
            if file.exists() or args.only not in (None, number):
                continue
            mandate, signature, fills, signers = terms(case, deployment, owner, account, allowed, other, w3.eth.chain_id)
            data = calldata(deployment, mandate, signature, fills, signers)
            first = None
            if case == "already-settled":
                tx, receipt, _ = send(w3, account, contract.address, data)
                if receipt.status != 1:
                    raise SystemExit(f"first settlement of case 5 failed: {tx}")
                first = dict(tx=tx, block=receipt.blockNumber, status=receipt.status, gasUsed=receipt.gasUsed)
                print(json.dumps(dict(case=number, firstSettlement=first)), flush=True)
            balance_before = w3.eth.get_balance(account.address)
            tx, receipt, call = send(w3, account, contract.address, data)
            n = receipt.blockNumber
            replayed = ev.replay_revert(w3, dict(call, gas=hex(ev.GAS_LIMIT)), n - 1)
            selector = replayed[:10] if replayed else None
            body = dict(
                case=case, expectedError=expected,
                evidence="HSK_TESTNET" if args.live else "TESTNET_133_FORK_REHEARSAL",
                chainId=w3.eth.chain_id, contract=contract.address, relayer=account.address,
                assetToken=asset_address, cashToken=cash_address,
                terms=dict(side="Sell", quantity=QTY, limitPrice=LIMIT, fillPrice=fills[0][2] // QTY,
                           expiry=int(mandate["expiry"]), institution=owner.address,
                           allowedCounterparties=list(mandate["counterparties"]), settlingCounterparty=fills[0][0]),
                firstSettlement=first,
                settlement=dict(tx=tx, block=n, status=receipt.status, gasUsed=receipt.gasUsed,
                                gasLimit=ev.GAS_LIMIT, note=NOTE,
                                relayerDebitWei=str(balance_before - w3.eth.get_balance(account.address))),
                revert=dict(selector=selector, error=errors.get(selector), replayBlock=n - 1, replayData=replayed),
                balances=dict(blockBefore=n - 1, blockAfter=n, before=ev.balances(token_contracts, wallets, n - 1),
                              after=ev.balances(token_contracts, wallets, n)),
                fundingTxs=funding,
            )
            file.write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(dict(case=number, name=case, tx=tx, block=n, status=receipt.status,
                                  error=body["revert"]["error"], balanceWei=w3.eth.get_balance(account.address))), flush=True)
            if receipt.status != 0 or body["revert"]["error"] != expected:
                raise SystemExit(f"UNEXPECTED_RESULT in case {number}: stopping")


if __name__ == "__main__":
    sys.exit(main())
