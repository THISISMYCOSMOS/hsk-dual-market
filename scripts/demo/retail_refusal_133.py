"""Leave one mined, reverted settlement on HashKey testnet 133 that shows the QuoteChanged guard.

Flow: build the same 0.012 WHSK direct match as retail_testnet.py and pin both HSKSwap quotes, then move the
133 pool price with the smallest swap that changes a pinned quote (seller wallet, through the pool's router),
then send settleQuoted from the operator with an explicit gas limit (no estimateGas, no preflight). The
transaction is mined with status 0; the revert is decoded by replaying the call at block N-1 and matching
its selector to QuoteChanged. Balances of both traders are read at N-1 and N: nothing moves.

Default: rehearse on a disposable local Anvil fork of 133 (nothing is broadcast).
--live: broadcast on testnet 133 from the test wallets (needs the user's approval). Chain 177 is not supported.
"""

import argparse
import json
import tempfile
import time
from pathlib import Path

from web3 import Web3

from backend.app.execution.authorized import ROOT
from scripts.demo import retail_testnet as rt

FEE = 3000
SWAP_GAS_NOTE = "explicit gas limit, estimateGas and preflight skipped"
ROUTER_ABI = json.loads((ROOT / "contracts/out/IHSKSwap.sol/IRouter.json").read_text())["abi"]
QUOTER_ABI = json.loads((ROOT / "contracts/out/IHSKSwap.sol/IQuoter.json").read_text())["abi"]


def part(x, index, name):
    return x[name] if hasattr(x, "keys") else x[index]


def legs_of(contract, data):
    """(tokenIn, tokenOut, is_exact_in, size) per leg and the pinned benchmarks of a settleQuoted call."""
    _, args = contract.decode_function_input(data)
    plan, pinned = args["plan"], [int(b) for b in args["benchmarks"]]
    rows = []
    for i, leg in enumerate(part(plan, 2, "legs")):
        order = part(part(leg, 0, "signedOrder"), 0, "order")
        size = int(part(leg, 1, "directWHSK")) + (int(part(plan, 3, "dexWHSK")) if i == 0 else 0)
        rows.append((part(order, 2, "tokenIn"), part(order, 3, "tokenOut"), part(order, 4, "orderKind") == 0, size))
    return rows, pinned


def quotes(w3, quoter, rows, block="latest"):
    out = []
    for token_in, token_out, exact_in, size in rows:
        fn = quoter.functions.quoteExactInputSingle if exact_in else quoter.functions.quoteExactOutputSingle
        out.append(int(fn((token_in, token_out, size, FEE, 0)).call(block_identifier=block)[0]))
    return out


def swap_call(router, whsk, usdt, to, amount):
    return router.functions.exactInputSingle((whsk, usdt, FEE, to, amount, 0, 0))


def smallest_swap(fw, seller, router, quoter, tokens, whsk, usdt, rows, pinned):
    """Bisect the smallest WHSK->tUSDT swap (wei) after which some pinned quote differs, on a local fork."""
    fw.provider.make_request("anvil_setBalance", [seller, hex(10**18)])
    fw.provider.make_request("anvil_impersonateAccount", [seller])
    top = 10**17
    tokens[0].functions.deposit().transact({"from": seller, "value": top})
    tokens[0].functions.approve(router.address, top).transact({"from": seller})

    def changed(amount):
        snap = fw.provider.make_request("evm_snapshot", [])["result"]
        try:
            swap_call(router, whsk, usdt, seller, amount).transact({"from": seller, "gas": 1_000_000})
            return quotes(fw, quoter, rows) != pinned
        finally:
            fw.provider.make_request("evm_revert", [snap])

    if quotes(fw, quoter, rows) != pinned:
        raise RuntimeError("PINNED_QUOTE_ALREADY_STALE")
    lo, hi = 0, 10**12
    while not changed(hi):
        lo, hi = hi, hi * 10
        if hi > top:
            raise RuntimeError("NO_SWAP_CHANGES_QUOTE")
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (lo, mid) if changed(mid) else (mid, hi)
    return hi


def selectors(contract):
    return {Web3.to_hex(Web3.keccak(text=f"{e['name']}({','.join(i['type'] for i in e['inputs'])})")[:4]): e["name"]
            for e in contract.abi if e["type"] == "error"}


def replay_revert(w3, call, block):
    reply = w3.provider.make_request("eth_call", [call, hex(block)])
    data = (reply.get("error") or {}).get("data")
    if isinstance(data, dict):
        data = data.get("data")
    return data if isinstance(data, str) else None


def thaw(x):
    return [thaw(i) for i in x] if isinstance(x, (tuple, list)) else x


ORDER_MAX_FEE = 13  # index of maxFeeAmount in the Order struct


def tamper(args):
    args[2][0][0][0][ORDER_MAX_FEE] += 1000  # the operator raises a signed field; the signature no longer fits


def over_cap(args):
    args[2][0][3] = rt.FEE_CAP + 1  # service fee one micro-tUSDT above the seller's signed maximum


def not_better(args):
    args[2][0][2] = args[2][1][2] = 900  # a cross price that leaves the seller under its own DEX quote


def cancel_first(ctx, args):
    ctx["send"](ctx["seller"], ctx["contract"].functions.cancelOrder(args[2][0][0][0]))
    return [ctx["sent"][-1]]


# case -> (file slug, expected error, args edit, step before sending, send on chain 133)
CASES = {
    "quote-changed": ("quote-changed", "QuoteChanged", None, None, True),
    "tampered-order": ("tampered-order", "InvalidSignature", tamper, None, True),
    "cancelled-order": ("cancelled-order", "InactiveOrder", lambda a: None, cancel_first, True),
    "fee-over-cap": ("fee-over-cap", "FeeLimit", over_cap, None, True),
    # settle() returns NoTrade (status 1) for a price that is not better: no revert exists to record.
    "not-better": ("not-better", None, not_better, None, False),
}


def refusal(ctx, case):
    _, expected, edit, step, _live = CASES[case]
    w3, live, contract, auth = ctx["w3"], ctx["live"], ctx["contract"], ctx["auth"]
    seller, buyer, signer, send, sent = ctx["seller"], ctx["buyer"], ctx["signer"], ctx["send"], ctx["sent"]
    whsk, usdt, tokens, operator = ctx["whsk"], ctx["usdt"], ctx["tokens"], ctx["operator"]
    router = w3.eth.contract(address=Web3.to_checksum_address(rt.networks()["133"]["router"]), abi=ROUTER_ABI)
    quoter = w3.eth.contract(address=contract.functions.quoter().call(), abi=QUOTER_ABI)
    rows, pinned = legs_of(contract, ctx["tx"]["data"])
    data, swap, extra = ctx["tx"]["data"], None, []

    if case == "quote-changed":
        # Size the swap on a local fork of the current state; the live pool only sees the one swap below.
        if live:
            with tempfile.TemporaryDirectory() as tmp, rt.local_fork(tmp) as fw:
                fc = [fw.eth.contract(address=t.address, abi=t.abi) for t in tokens]
                amount = smallest_swap(fw, seller.address, fw.eth.contract(address=router.address, abi=ROUTER_ABI),
                                       fw.eth.contract(address=quoter.address, abi=QUOTER_ABI), fc, whsk, usdt,
                                       rows, pinned)
        else:
            snap = w3.provider.make_request("evm_snapshot", [])["result"]
            amount = smallest_swap(w3, seller.address, router, quoter, tokens, whsk, usdt, rows, pinned)
            w3.provider.make_request("evm_revert", [snap])
        # The seller holds the trade amount plus the swap amount, so the swap alone cannot make the trade fail.
        held = tokens[0].functions.balanceOf(seller.address).call()
        if held < rt.SELL + amount:
            send(seller, tokens[0].functions.deposit(), value=rt.SELL + amount - held)
        send(seller, tokens[0].functions.approve(router.address, amount))
        before = tokens[0].functions.balanceOf(seller.address).call()
        send(seller, swap_call(router, whsk, usdt, seller.address, amount))
        swap = dict(sent[-1], router=router.address, tokenIn=whsk, tokenOut=usdt, amountInWei=str(amount),
                    sellerWHSKBeforeSwap=str(before))
        if quotes(w3, quoter, rows) == pinned:
            raise RuntimeError("SWAP_DID_NOT_CHANGE_QUOTE")  # settleQuoted would succeed: stop before sending it
    else:
        args = thaw(ctx["plan"].arguments)
        args[1] = int(time.time()) + 900  # the 30 s plan expiry would otherwise race the extra steps
        if step:
            extra = step(ctx, args)
        edit(args)
        data = contract.encode_abi("settleQuoted", args=[args, pinned])

    # The settlement: explicit gas limit, no estimateGas, no eth_call preflight.
    call = {"from": operator, "to": contract.address, "value": 0, "data": data}
    gas_limit, gas_price = auth.gasLimit, ctx["tx"]["gasPrice"]
    operator_before = w3.eth.get_balance(operator)
    if live:
        if operator_before < 5 * 10**15:
            raise RuntimeError("OPERATOR_BALANCE_BELOW_0.005_HSK")
        pending, latest = (w3.eth.get_transaction_count(operator, s) for s in ("pending", "latest"))
        if pending != latest:
            raise RuntimeError("OPERATOR_NONCE_BUSY")
        raw = signer.sign_transaction(dict(call, gas=gas_limit, gasPrice=gas_price, chainId=133, nonce=latest))
        digest = w3.eth.send_raw_transaction(raw.raw_transaction)
    else:
        digest = w3.eth.send_transaction(dict(call, gas=gas_limit, gasPrice=gas_price))
    receipt = w3.eth.wait_for_transaction_receipt(digest, timeout=180)
    n = receipt.blockNumber
    replayed = replay_revert(w3, dict(call, gas=hex(gas_limit)), n - 1)
    selector = replayed[:10] if replayed else None

    def balances(block):
        return {who: {"whsk": str(tokens[0].functions.balanceOf(a).call(block_identifier=block)),
                      "tusdt": str(tokens[1].functions.balanceOf(a).call(block_identifier=block))}
                for who, a in (("seller", seller.address), ("buyer", buyer.address))}

    return dict(
        case=case, expectedError=expected,
        evidence="TESTNET_133" if live else "TESTNET_133_FORK_REHEARSAL",
        chainId=133, contract=contract.address, operator=operator,
        seller=seller.address, buyer=buyer.address, swap=swap, preSteps=extra,
        settlement=dict(tx=w3.to_hex(digest), block=n, status=receipt.status, gasUsed=receipt.gasUsed,
                        gasLimit=gas_limit, note=SWAP_GAS_NOTE,
                        operatorDebitWei=str(operator_before - w3.eth.get_balance(operator))),
        revert=dict(selector=selector, error=selectors(contract).get(selector), replayBlock=n - 1,
                    replayData=replayed),
        quotes=dict(pinned=[str(q) for q in pinned],
                    atInclusion=[str(q) for q in quotes(w3, quoter, rows, n - 1)],
                    legs=[dict(tokenIn=r[0], tokenOut=r[1], exactIn=r[2], sizeWei=str(r[3])) for r in rows]),
        balances=dict(blockBefore=n - 1, blockAfter=n, before=balances(n - 1), after=balances(n)),
        setupTxs=sent,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="broadcast on testnet 133 (needs approval)")
    parser.add_argument("--case", choices=list(CASES), help="one case (default: every case that reverts)")
    parser.add_argument("--out", type=Path, help="file for one case, or a directory for several")
    parser.add_argument("--seller", default="trader", help='keystore name, e.g. "demo/trader" (live only)')
    parser.add_argument("--buyer", default="trader-2", help='keystore name, e.g. "demo/trader-2" (live only)')
    args = parser.parse_args()
    names = [args.case] if args.case else [c for c, v in CASES.items() if v[1]]
    results = []
    for number, case in enumerate(names, 1):
        if args.live and not CASES[case][4]:
            raise SystemExit(f"{case} has no on-chain refusal; it is rehearsed on the fork only")
        hook = lambda ctx, case=case: refusal(ctx, case)
        if args.live:
            w3 = Web3(Web3.HTTPProvider(rt.RPC, request_kwargs={"timeout": 30}))
            if w3.eth.chain_id != 133:
                raise RuntimeError("NOT_CHAIN_133")
            result = rt.run(w3, live=True, seller_name=args.seller, buyer_name=args.buyer, intercept=hook)
        else:
            with tempfile.TemporaryDirectory() as tmp, rt.local_fork(tmp) as w3:
                result = rt.run(w3, live=False, intercept=hook)
        text = json.dumps(result, indent=2, default=str)
        if args.out:
            path = args.out if args.case else args.out / f"refusal-{list(CASES).index(case) + 1:02d}-{case}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text + "\n")
        print(text)
        results.append(result)
        if args.live and result["settlement"]["status"] != 0:
            raise SystemExit("UNEXPECTED_SUCCESS: stopping")


if __name__ == "__main__":
    main()
