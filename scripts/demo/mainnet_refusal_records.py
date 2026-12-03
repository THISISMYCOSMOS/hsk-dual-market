"""Two deliberate refusal records from the deployed QuotedRetailSettlement on HSK mainnet 177.

(a) NO_TRADE      settleQuoted with benchmarks equal to the HSKSwap quotes (no QuoteChanged), a seller leg
                  and an opposite buyer leg (different owners) matched directly at the midpoint, but both
                  signed orders ask for minImprovementAmount far above what the match gives. _settle returns
                  Result.NoTrade and the contract emits PlanResult(planId, 0). No funds move.
(b) QUOTE_CHANGED the same kind of plan with benchmarks[0] off by 1: settleQuoted reverts QuoteChanged().

The seller and buyer are fresh throwaway keys generated in memory: they hold nothing and approve nothing.
Before the NoTrade return the contract only checks signatures, nonces, deadlines and fill quantities
(OrderValidation._validate), fee caps, quotes and limits; every transfer (_move) comes after it.

Default: rehearse both on a local Anvil fork of the latest 177 block, impersonating the operator.
Nothing is sent to mainnet.

--live: sends at most one transaction per case from the operator keystore. Run only with the user's
        explicit approval. Per case: read the quotes at the head, build and sign, eth_call the exact
        transaction, and send only if the eth_call shows the expected outcome ((a) returns NoTrade = 0,
        (b) reverts with the QuoteChanged selector). Explicit gas limit, base-fee cap, per-case HSK budget.
"""

import argparse
import json
import secrets
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import retail_mainnet as rm  # noqa: E402  (also puts the repo root on sys.path and shims fcntl)

from eth_account import Account  # noqa: E402
from eth_account.messages import encode_typed_data  # noqa: E402
from web3 import Web3  # noqa: E402
from web3.logs import DISCARD  # noqa: E402

from backend.app.execution.settlement import abi_order, chain_message  # noqa: E402

CONTRACT = "0xeccf705833986F223C1F2B3a58b28205bab37C08"
OPERATOR = "0x0bBD1f8877B6c14BBCfab2901e6E08806657168a"
CODE_HASH = "0x20a7dea070f41dbc84a0c9cabb47261400c14d9625a6a4e3eeebf3aa91dc1c63"  # read from 177, 2026-12-03
QUOTE_CHANGED = "0x" + Web3.keccak(text="QuoteChanged()").hex().removeprefix("0x")[:8]
POOL_SWAP_TOPIC = Web3.keccak(text="Swap(address,address,int256,int256,uint160,uint128,int24)")
GWEI, UNIT = 10**9, 10**18
DEFAULT_SIZE = "0.5"                   # WHSK per leg
DEFAULT_MIN_IMPROVEMENT = 1_000_000    # micro-USDT (1 USDT) signed by both orders: far above the match
DEFAULT_GAS_LIMIT = 600_000
DEFAULT_PRIORITY_GWEI = "0.001"
DEFAULT_MAX_BASE_FEE_GWEI = "600"
DEFAULT_BUDGET_HSK = "0.5"             # per case: gas limit x max fee + L1 upper bound + operator fee
CASES = ("no_trade", "quote_changed")


def log(*parts):
    print("[refusal-records]", *parts, file=sys.stderr, flush=True)


def now_iso():
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------- orders and plan


def sign_order(w3, contract, account, body):
    msg = chain_message(contract, rm.CHAIN_ID, body)
    signed = account.sign_message(encode_typed_data(full_message=msg))
    return (abi_order(contract, body), bytes(signed.signature)), w3.to_hex(signed.message_hash)


def build_case(w3, contract, market, operator, case, size, min_improvement, block):
    """Quotes at `block`, two fresh unfunded signers, one direct seller/buyer match at the midpoint."""
    head = w3.eth.get_block(block)
    sell_q, buy_q = market.quote(True, size, head.number), market.quote(False, size, head.number)
    mid = (sell_q + buy_q) // 2
    improvement = dict(seller=mid - sell_q, buyer=buy_q - mid)
    if case == "no_trade" and max(improvement.values()) >= min_improvement:
        raise SystemExit(f"STOP the direct match would clear minImprovementAmount {min_improvement}: {improvement}")
    seller, buyer = Account.create(), Account.create()  # in memory only; never funded, never approve
    whsk, usdt = market.whsk.address, market.usdt.address
    common = dict(validAfter=0, deadline=head.timestamp + 600, partiallyFillable=False, allowDexFallback=False,
                  executionPriority=0, maxFeeAmount=0, minImprovementAmount=min_improvement,
                  allowedExecutor=operator, allowDex=False)
    sell_min = sell_q * (10_000 - rm.SLIPPAGE_BPS) // 10_000
    buy_max = -(-buy_q * (10_000 + rm.SLIPPAGE_BPS) // 10_000)
    bodies = [
        dict(owner=seller.address, recipient=seller.address, tokenIn=whsk, tokenOut=usdt, orderKind=0,
             amountIn=size, amountOut=sell_min, nonce=secrets.randbits(64), immediate=True, **common),
        dict(owner=buyer.address, recipient=buyer.address, tokenIn=usdt, tokenOut=whsk, orderKind=1,
             amountIn=buy_max, amountOut=size, nonce=secrets.randbits(64), immediate=False, **common),
    ]
    signed, digests = [], []
    for who, body in zip((seller, buyer), bodies):
        s, d = sign_order(w3, contract, who, body)
        if w3.to_hex(contract.functions.orderHash(s[0]).call(block_identifier=head.number)) != d:
            raise SystemExit("STOP ORDER_DIGEST_MISMATCH: local EIP-712 digest differs from orderHash()")
        signed.append(s)
        digests.append(d)
    legs = [(signed[0], size, mid, 0), (signed[1], size, mid, 0)]
    deadline = head.timestamp + 120
    seed = b"hsk-refusal-record/" + case.encode() + bytes(head.hash) + b"".join(bytes.fromhex(d[2:]) for d in digests)
    plan_id = Web3.keccak(seed)
    plan = (plan_id, deadline, legs, 0, 0, False)
    benchmarks = [sell_q, buy_q]
    if case == "quote_changed":
        benchmarks[0] += 1
    data = contract.encode_abi("settleQuoted", args=[plan, benchmarks])
    return dict(
        data=data, plan_id=w3.to_hex(plan_id),
        record=dict(
            quoteBlock=head.number, quoteBlockHash=w3.to_hex(head.hash), sizeWHSK=rm.hsk(size),
            dexSellQuoteMicroUSDT=sell_q, dexBuyQuoteMicroUSDT=buy_q, directMatchMicroUSDT=mid,
            improvementAtMatchMicroUSDT=improvement, minImprovementAmountMicroUSDT=min_improvement,
            benchmarks=benchmarks, benchmarkNote=("benchmarks[0] = on-chain quote + 1" if case == "quote_changed"
                                                  else "benchmarks = on-chain quotes"),
            planId=w3.to_hex(plan_id), executionDeadline=deadline,
            seller=dict(address=seller.address, orderDigest=digests[0], amountInWHSK=size, minUSDT=sell_min),
            buyer=dict(address=buyer.address, orderDigest=digests[1], amountOutWHSK=size, maxUSDT=buy_max),
            signersNote="fresh in-memory keys, unfunded, no approvals; keys are discarded",
            calldataBytes=len(bytes.fromhex(data[2:])),
        ),
    )


# ---------------------------------------------------------------- calls and costs


def raw_call(w3, tx, block="latest"):
    params = {k: (hex(v) if isinstance(v, int) else v) for k, v in tx.items() if k in ("from", "to", "data", "gas")}
    out = w3.provider.make_request("eth_call", [params, block if isinstance(block, str) else hex(block)])
    if "error" in out:
        err = out["error"]
        data = err.get("data")
        if isinstance(data, dict):
            data = data.get("data")
        return dict(reverted=True, data=data, message=err.get("message"))
    return dict(reverted=False, result=out["result"])


def describe_call(contract, out):
    if out["reverted"]:
        sel = (out["data"] or "")[:10].lower()
        return dict(outcome="REVERT", selector=sel, error=rm.error_names(contract).get(sel, out["message"]))
    value = int(out["result"], 16) if out["result"] not in ("0x", None) else None
    return dict(outcome="RETURN", result=value, resultName={0: "NoTrade", 1: "Optimized"}.get(value))


def expected(case, call):
    if case == "no_trade":
        return call["outcome"] == "RETURN" and call["result"] == 0
    return call["outcome"] == "REVERT" and call["selector"] == QUOTE_CHANGED


def l1_costs(w3, raw, gas_used, block="latest"):
    oracle = rm.gas_oracle(w3)
    row = dict(signedTxBytes=len(raw))
    for key, fn in (("l1FeeWei", lambda: oracle.functions.getL1Fee(raw).call(block_identifier=block)),
                    ("l1FeeUpperBoundWei", lambda: oracle.functions.getL1FeeUpperBound(len(raw)).call(
                        block_identifier=block)),
                    ("operatorFeeWei", lambda: oracle.functions.getOperatorFee(gas_used).call(block_identifier=block))):
        try:
            row[key] = fn()
        except Exception as exc:  # predeploy without that method on this hardfork
            row[key] = None
            row[key + "Error"] = str(exc)[:120]
    return row


def cost_summary(market, gas_used, base_fee, l1, block="latest"):
    l2 = gas_used * base_fee
    l1_fee, op_fee = l1.get("l1FeeWei") or 0, l1.get("operatorFeeWei") or 0
    total = l2 + l1_fee + op_fee
    try:
        total_usdt = rm.usdt(market.quote(False, total, block))
    except Exception:
        total_usdt = None
    return dict(gasUsed=gas_used, baseFeeGwei=str(Decimal(base_fee) / GWEI), l2HSK=rm.hsk(l2),
                l1DataFeeHSK=rm.hsk(l1_fee), l1DataFeeUpperBoundHSK=rm.hsk(l1.get("l1FeeUpperBoundWei") or 0),
                operatorFeeHSK=rm.hsk(op_fee), totalHSK=rm.hsk(total), totalUSDTAtPool=total_usdt)


def decode_events(w3, contract, receipt):
    rows = []
    for ev in (contract.events.PlanResult, contract.events.OrderFilled, contract.events.DirectTrade,
               contract.events.DexTrade):
        for e in ev().process_receipt(receipt, errors=DISCARD):
            if e["address"] == contract.address:
                rows.append(dict(event=e["event"], args={k: (w3.to_hex(v) if isinstance(v, bytes) else v)
                                                        for k, v in e["args"].items()}))
    return rows, [dict(address=lg["address"], topic0=w3.to_hex(lg["topics"][0])) for lg in receipt["logs"]]


def pool_activity(rpc, blocks=1800, chunk=450):
    """Swaps on the WHSK/USDT pool over the last `blocks` mainnet blocks (read-only, against mainnet)."""
    w3 = Web3(Web3.HTTPProvider(rpc, request_kwargs={"timeout": 30}))
    head = w3.eth.block_number
    swaps = []
    for start in range(head - blocks + 1, head + 1, chunk):
        logs = w3.eth.get_logs(dict(address=Web3.to_checksum_address(rm.MARKET["pool"]), topics=[POOL_SWAP_TOPIC],
                                    fromBlock=start, toBlock=min(head, start + chunk - 1)))
        swaps += [lg["blockNumber"] for lg in logs]
    with_swap = len(set(swaps))
    return dict(rpc=rpc, toBlock=head, blocks=blocks, approxMinutes=round(blocks * 2 / 60, 1), swaps=len(swaps),
                blocksWithSwap=with_swap,
                shareOfBlocksWithSwap=round(with_swap / blocks, 4),
                note="(a) reverts QuoteChanged instead of NoTrade if a swap lands between the quote read and "
                     "inclusion; per block that chance is about shareOfBlocksWithSwap")


# ---------------------------------------------------------------- one case (shared by fork and live)


class Sender:
    """fork: Anvil-impersonated operator via eth_sendTransaction. live: operator key, raw transaction."""

    def __init__(self, w3, operator, account=None, fork=False, pinned_base_fee=None):
        self.w3, self.operator, self.account, self.fork, self.pinned = w3, operator, account, fork, pinned_base_fee

    def transaction(self, data, gas_limit, max_fee, priority, nonce):
        return {"from": self.operator, "to": Web3.to_checksum_address(CONTRACT), "data": data, "value": 0,
                "gas": gas_limit, "maxFeePerGas": max_fee, "maxPriorityFeePerGas": priority, "nonce": nonce,
                "chainId": rm.CHAIN_ID, "type": 2}

    def raw_for_l1(self, tx):
        """The signed bytes that the L1 fee is charged on. On the fork, a same-shape stand-in signature."""
        key = self.account or Account.create()
        return bytes(key.sign_transaction({k: v for k, v in tx.items() if k != "from"}).raw_transaction)

    def send(self, tx, raw):
        if self.fork:
            if self.pinned:  # Anvil lowers the base fee of empty blocks; mainnet sits at its 500 gwei floor
                self.w3.provider.make_request("anvil_setNextBlockBaseFeePerGas", [hex(self.pinned)])
            return self.w3.eth.send_transaction(tx)
        return self.w3.eth.send_raw_transaction(raw)


def run_case(ctx, case, out, checkpoint):
    w3, contract, market, args, sender = ctx["w3"], ctx["contract"], ctx["market"], ctx["args"], ctx["sender"]
    size, cap = int(Decimal(args.size) * UNIT), int(Decimal(args.max_base_fee_gwei) * GWEI)
    priority = int(Decimal(args.priority_fee_gwei) * GWEI)
    budget = int(Decimal(args.budget_hsk) * UNIT)
    nonce = w3.eth.get_transaction_count(sender.operator, "pending")
    attempts = []
    out.update(case=case, expected=("eth_call returns NoTrade (0); receipt status 1 with PlanResult(planId, 0)"
                                    if case == "no_trade" else
                                    f"eth_call and receipt revert with QuoteChanged() {QUOTE_CHANGED}"),
               attempts=attempts, sent=False)
    for n in range(1, args.attempts + 1):
        if not ctx["fork"]:
            rm.wait_next_head(w3)  # read, build and eth_call at the start of a fresh 2 s block
        t0 = time.monotonic()
        head = w3.eth.get_block("latest")
        if head.baseFeePerGas > cap:
            attempts.append(dict(attempt=n, stop=f"BASE_FEE {Decimal(head.baseFeePerGas) / GWEI} gwei > cap"))
            out["stop"] = "BASE_FEE_ABOVE_CAP"
            return out
        built = build_case(w3, contract, market, sender.operator, case, size, args.min_improvement, head.number)
        tx = sender.transaction(built["data"], args.gas_limit, cap, priority, nonce)
        raw = sender.raw_for_l1(tx)
        call = describe_call(contract, raw_call(w3, tx, "latest"))
        row = dict(attempt=n, block=head.number, baseFeeGwei=str(Decimal(head.baseFeePerGas) / GWEI),
                   ethCall=call, secondsReadToCall=round(time.monotonic() - t0, 2))
        attempts.append(row)
        if not expected(case, call):
            if case == "no_trade" and call.get("selector") == QUOTE_CHANGED and n < args.attempts:
                log(f"{case} attempt {n}: eth_call hit QuoteChanged (pool moved); reading again, nothing sent")
                continue
            out["stop"] = f"UNEXPECTED_ETH_CALL {call}"
            return out
        l1 = l1_costs(w3, raw, args.gas_limit)
        worst = args.gas_limit * cap + (l1.get("l1FeeUpperBoundWei") or l1.get("l1FeeWei") or 0) \
            + (l1.get("operatorFeeWei") or 0)
        row["worstCaseHSK"] = rm.hsk(worst)
        if worst > budget:
            out["stop"] = f"BUDGET worst case {rm.hsk(worst)} HSK > --budget-hsk {args.budget_hsk}"
            return out
        if w3.eth.get_balance(sender.operator) < worst:
            out["stop"] = "OPERATOR_BALANCE below the worst case"
            return out
        out.update(build=built["record"], gasLimit=args.gas_limit, maxFeePerGasGwei=str(Decimal(cap) / GWEI),
                   priorityFeeGwei=args.priority_fee_gwei, nonce=nonce, ethCallBeforeSend=call)
        if args.dry_run:
            out["stop"] = "DRY_RUN (eth_call only, nothing sent)"
            return out
        out["tx"] = w3.to_hex(Web3.keccak(raw)) if not ctx["fork"] else None
        out["sent"] = True
        out["sentAt"] = now_iso()
        checkpoint()  # the hash is on disk before the broadcast
        digest = sender.send(tx, raw)
        out["tx"] = w3.to_hex(digest)
        checkpoint()
        log(f"{case}: sent {out['tx']}")
        break
    else:
        out["stop"] = "ATTEMPTS_EXHAUSTED (nothing sent)"
        return out

    receipt = w3.eth.wait_for_transaction_receipt(digest, timeout=180)
    block = w3.eth.get_block(receipt.blockNumber)
    events, logs = decode_events(w3, contract, receipt)
    l1 = l1_costs(w3, raw, receipt.gasUsed, receipt.blockNumber)
    out.update(status=receipt.status, block=receipt.blockNumber, blocksAfterQuote=receipt.blockNumber
               - out["build"]["quoteBlock"], gasUsed=receipt.gasUsed,
               effectiveGasPriceGwei=str(Decimal(receipt.effectiveGasPrice) / GWEI), events=events, rawLogs=logs,
               cost=cost_summary(market, receipt.gasUsed, ctx.get("reference_base_fee") or receipt.effectiveGasPrice,
                                 l1, receipt.blockNumber),
               blockBaseFeeGwei=str(Decimal(block.baseFeePerGas) / GWEI),
               l1Oracle={k: (str(v) if isinstance(v, int) else v) for k, v in l1.items()})
    if "l1Fee" in receipt:  # charged by the chain (live only; Anvil does not charge it)
        fee = receipt["l1Fee"]
        out["l1FeeChargedHSK"] = rm.hsk(int(fee, 16) if isinstance(fee, str) else fee)
    if receipt.status != 1:
        replay = describe_call(contract, raw_call(w3, tx, receipt.blockNumber - 1))
        out["revertOnReplay"] = replay
        out["revertReason"] = replay.get("error")
    plan_results = [e["args"]["result"] for e in events if e["event"] == "PlanResult"]
    if case == "no_trade":
        out["asExpected"] = receipt.status == 1 and plan_results == [0] and len(logs) == 1
    else:
        out["asExpected"] = receipt.status == 0 and out["revertOnReplay"].get("selector") == QUOTE_CHANGED
    out["executedPlanAfter"] = contract.functions.executedPlan(bytes.fromhex(out["build"]["planId"][2:])).call()
    checkpoint()
    log(f"{case}: status {receipt.status}, gas {receipt.gasUsed}, events {[e['event'] for e in events]}, "
        f"as expected: {out['asExpected']}")
    return out


def funds_snapshot(w3, market, contract, case_rec):
    """Token balances/allowances of the two signers and of the contract: evidence that nothing moved."""
    rows = {}
    for who in ("seller", "buyer"):
        a = case_rec["build"][who]["address"]
        rows[who] = dict(HSK=w3.eth.get_balance(a), WHSK=market.whsk.functions.balanceOf(a).call(),
                         USDT=market.usdt.functions.balanceOf(a).call(),
                         whskAllowance=market.whsk.functions.allowance(a, contract.address).call(),
                         usdtAllowance=market.usdt.functions.allowance(a, contract.address).call())
    rows["contract"] = dict(WHSK=market.whsk.functions.balanceOf(contract.address).call(),
                            USDT=market.usdt.functions.balanceOf(contract.address).call())
    return rows


# ---------------------------------------------------------------- modes


def verify(w3, contract, operator, args):
    return rm.verify_deployment(w3, contract, expected_hash=args.code_hash, admin=rm.TEAM_ADMIN,
                                fee_recipient=rm.TEAM_ADMIN, operator=operator,
                                skip_build_compare=args.skip_build_compare)


def run_cases(ctx, result, checkpoint):
    result["cases"] = {}
    for case in ctx["args"].cases.split(","):
        rec = result["cases"].setdefault(case, {})
        run_case(ctx, case, rec, checkpoint)
        if rec.get("build") and rec.get("status") is not None:
            rec["fundsAfter"] = funds_snapshot(ctx["w3"], ctx["market"], ctx["contract"], rec)
        if not rec.get("asExpected"):
            log(f"{case}: stopping ({rec.get('stop') or 'unexpected receipt'})")
            break


def run_fork(args):
    started = now_iso()
    with rm.local_fork(args.rpc, args.fork_block) as w3:
        head = w3.eth.get_block("latest")
        operator = Web3.to_checksum_address(OPERATOR)
        w3.provider.make_request("anvil_impersonateAccount", [operator])
        contract, market = rm.settlement(w3, CONTRACT), rm.Market(w3)
        result = dict(evidence="MAINNET_177_FORK_REHEARSAL_REFUSAL_RECORDS",
                      note="Local Anvil fork of 177; operator impersonated; nothing was sent to mainnet.",
                      chainId=rm.CHAIN_ID, rpc=args.rpc, forkBlock=head.number,
                      forkBaseFeeGwei=str(Decimal(head.baseFeePerGas) / GWEI), startedAt=started,
                      contract=CONTRACT, operator=operator, quoteChangedSelector=QUOTE_CHANGED)
        result["deployment"] = verify(w3, contract, operator, args)
        bal = w3.eth.get_balance(operator)
        result["operatorHSKAtFork"] = rm.hsk(bal)
        if bal < UNIT:
            w3.provider.make_request("anvil_setBalance", [operator, hex(UNIT)])
            result["operatorBalanceNote"] = "fork only: anvil_setBalance to 1 HSK (mainnet balance was lower)"
        sender = Sender(w3, operator, fork=True, pinned_base_fee=head.baseFeePerGas)
        ctx = dict(w3=w3, contract=contract, market=market, args=args, sender=sender, fork=True,
                   reference_base_fee=head.baseFeePerGas)
        run_cases(ctx, result, lambda: None)
        cases = result["cases"].values()
        result["noFundsOrApprovalsNeeded"] = bool(cases) and all(
            c.get("asExpected") and "fundsAfter" in c
            and not any(v for w in ("seller", "buyer") for v in c["fundsAfter"][w].values()) for c in cases)
    try:
        result["poolActivity"] = pool_activity(args.rpc)
    except Exception as exc:
        result["poolActivity"] = dict(error=str(exc)[:200])
    result["finishedAt"] = now_iso()
    return result


def run_live(args):
    if not (args.operator_keystore and args.operator_password_file):
        raise SystemExit("STOP --operator-keystore and --operator-password-file are required for --live")
    out_path = args.out or rm.ROOT / "reports/dual-market" / (
        "mainnet-refusal-records-live-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + ".json")
    w3 = Web3(Web3.HTTPProvider(args.rpc, request_kwargs={"timeout": 30}))
    if w3.eth.chain_id != rm.CHAIN_ID:
        raise SystemExit("STOP CHAIN_ID_MISMATCH")
    operator = rm.load_keystore(args.operator_keystore, args.operator_password_file)
    if operator.address.lower() != OPERATOR.lower():
        raise SystemExit(f"STOP OPERATOR_KEY_MISMATCH: keystore is {operator.address}, contract operator {OPERATOR}")
    contract, market = rm.settlement(w3, CONTRACT), rm.Market(w3)
    result = dict(evidence="MAINNET_177_LIVE_REFUSAL_RECORDS", chainId=rm.CHAIN_ID, rpc=args.rpc, startedAt=now_iso(),
                  contract=CONTRACT, operator=operator.address, quoteChangedSelector=QUOTE_CHANGED,
                  limits=dict(gasLimit=args.gas_limit, maxBaseFeeGwei=args.max_base_fee_gwei,
                              priorityFeeGwei=args.priority_fee_gwei, budgetHSKPerCase=args.budget_hsk,
                              attempts=args.attempts, dryRun=args.dry_run))

    def checkpoint():
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")

    result["deployment"] = verify(w3, contract, operator.address, args)
    result["operatorHSKBefore"] = rm.hsk(w3.eth.get_balance(operator.address))
    result["rpcLatency"] = rm.rpc_latency(w3)
    try:
        result["poolActivity"] = pool_activity(args.rpc, blocks=900)
    except Exception as exc:
        result["poolActivity"] = dict(error=str(exc)[:200])
    checkpoint()
    log(f"LIVE on 177: contract {CONTRACT}, operator {operator.address}, cases {args.cases}")
    ctx = dict(w3=w3, contract=contract, market=market, args=args, fork=False,
               sender=Sender(w3, operator.address, account=operator))
    run_cases(ctx, result, checkpoint)
    result["operatorHSKAfter"] = rm.hsk(w3.eth.get_balance(operator.address))
    result["finishedAt"] = now_iso()
    checkpoint()
    log(f"wrote {out_path}")
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--live", action="store_true", help="send on mainnet 177 (needs the user's approval)")
    p.add_argument("--dry-run", action="store_true", help="live: read, build and eth_call only; never send")
    p.add_argument("--rpc", default=rm.DEFAULT_RPC)
    p.add_argument("--out", type=Path)
    p.add_argument("--cases", default=",".join(CASES), help="comma list of no_trade,quote_changed (in order)")
    p.add_argument("--size", default=DEFAULT_SIZE, help="WHSK per leg")
    p.add_argument("--min-improvement", type=int, default=DEFAULT_MIN_IMPROVEMENT, help="micro-USDT, both orders")
    p.add_argument("--gas-limit", type=int, default=DEFAULT_GAS_LIMIT)
    p.add_argument("--max-base-fee-gwei", default=DEFAULT_MAX_BASE_FEE_GWEI, help="also the maxFeePerGas")
    p.add_argument("--priority-fee-gwei", default=DEFAULT_PRIORITY_GWEI)
    p.add_argument("--budget-hsk", default=DEFAULT_BUDGET_HSK, help="per case, worst case incl. L1 upper bound")
    p.add_argument("--attempts", type=int, default=5, help="read-build-eth_call tries per case (never resends)")
    p.add_argument("--code-hash", default=CODE_HASH)
    p.add_argument("--skip-build-compare", action="store_true")
    p.add_argument("--fork-block", type=int)
    p.add_argument("--operator-keystore", type=Path)
    p.add_argument("--operator-password-file", type=Path)
    args = p.parse_args()
    if any(c not in CASES for c in args.cases.split(",")):
        raise SystemExit(f"--cases: choose from {CASES}")
    if not 1 <= args.attempts <= 20:
        raise SystemExit("--attempts must be 1..20")
    if args.live:
        result = run_live(args)
    else:
        if args.dry_run:
            raise SystemExit("--dry-run is for --live")
        result = run_fork(args)
        out = args.out or rm.ROOT / "reports/dual-market" / (
            "mainnet-refusal-rehearsal-" + datetime.now(timezone.utc).strftime("%Y%m%d") + ".json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
        log(f"wrote {out}")
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
