"""Developer terminal for real engine calls and isolated settlement demonstrations."""

import argparse
from dataclasses import replace
import os
import tempfile
import time
from pathlib import Path
from eth_account import Account
from backend.app.trace import tracing, emit
from backend.app.institutional.demo import DemoMarket, intent, PEERS, SELL_FLOOR
from backend.app.institutional.private import signed, seal
from backend.app.api.retail import preview, Preview
from backend.tests.authorized_fork import run as retail_fork
from scripts.demo.institution import connection, demo, operator, ROOT


def negative_savings():
    from scripts.demo.compare_retail_policy import entry, NOW
    from backend.app.optimizer.search import compare, terms
    from backend.app.quote_engine.market import synthetic_snapshot

    from backend.app.economics.measured import first_approval_micro_usdt

    def one_whsk(e):
        # 1 WHSK orders at the same limit prices: the benefit is ~0.0005 USDT in total.
        o = e.order
        order = o.model_copy(
            update=dict(fixedAmount=str(10**18), limitAmount=str(int(o.limitAmount) // 1000))
        )
        return replace(e, order=order, remaining=10**18)

    seller, buyer = one_whsk(entry("seller", 1, True, 1)), one_whsk(entry("buyer", 2, False, 1))
    market = synthetic_snapshot()
    base_costs = market.costs
    approval = first_approval_micro_usdt()  # measured on the mainnet fork, not assumed
    market.costs = lambda owner, route, legs: replace(
        base_costs(owner, route, legs),
        approval=approval if route == "DIRECT_MATCH" else 0,
    )
    result = compare(seller, [buyer], market, NOW)
    selected = result["selected"]
    direct = next(c for c in result["candidates"] if c["kind"] == "DIRECT_MATCH")
    pair = [
        terms(order, order.remaining, market, "DIRECT_MATCH", 1)
        for order in (seller, buyer)
    ]
    # At a common cash price the transfer cancels from the combined gain.
    combined = sum(t.net_saving(pair[0].benchmark) for t in pair)
    emit(
        "RISK_VALIDATION_COMPLETED",
        case="negative_savings",
        total_micro_usdt=combined,
        blocked=selected is None,
        transaction_submitted=False,
        reason=direct["reason"],
    )
    if combined >= 0 or selected is not None:
        raise RuntimeError("EXPECTED_BLOCK_MISSING")


def duplicate_submission():
    with tempfile.TemporaryDirectory() as tmp, connection(True) as w3:
        folder = Path(tmp)
        first = demo(w3, folder, True, "mixed", "Sell")
        sender = operator(folder).address
        nonce = w3.eth.get_transaction_count(sender)
        prior_block = w3.eth.block_number
        again = demo(w3, folder, True, "mixed", "Sell")
        blocked = (
            first["status"] == again["status"] == "Confirmed"
            and first["txHash"] == again["txHash"]
            and w3.eth.get_transaction_count(sender) == nonce
            and w3.eth.block_number == prior_block
        )
        emit(
            "RISK_VALIDATION_COMPLETED",
            case="duplicate",
            blocked=blocked,
            original_confirmed_tx=first["txHash"],
            transaction_submitted=not blocked,
            reason="EXISTING_SUBMISSION_JOURNAL",
        )
        if not blocked:
            raise RuntimeError("DUPLICATE_SUBMISSION")


def failures():
    for case in (
        "quantity_changed",
        "wrong_signature",
        "quote_expired",
        "unauthorized_peer",
        "duplicate",
        "negative_savings",
    ):
        with tracing("Isolated validation"):
            if case == "negative_savings":
                negative_savings()
                continue
            if case == "duplicate":
                duplicate_submission()
                continue
            now = int(time.time())
            actor = Account.create()
            # Seed signed counterquotes that expire before the still-valid taker.
            market = DemoMarket(
                actor.address, "mixed", now - 590 if case == "quote_expired" else now
            )
            market.expires = now + 600
            peers = ["C"] if case == "unauthorized_peer" else list(PEERS)
            order = intent(
                market.book.scope,
                "A",
                "Sell",
                10000,
                SELL_FLOOR,
                now + 120,
                peers=peers,
                routes=["Institution", "Market Maker"],
                rfq=[],
            )
            payload = signed(
                order, Account.create() if case == "wrong_signature" else actor
            )
            if case == "quantity_changed":
                payload["order"]["qty"] -= 1
            envelope = seal(payload, market.book.descriptor()["publicKey"])
            try:
                result = market.route(
                    envelope, now + 11 if case == "quote_expired" else now
                )
                blocked = result["status"] == "No Better Route" and case in (
                    "quote_expired",
                    "unauthorized_peer",
                )
                reason = {
                    "quote_expired": "NO_VALID_UNEXPIRED_OFFER",
                    "unauthorized_peer": "NO_APPROVED_COUNTERPARTY",
                }.get(case, result["status"])
            except ValueError as exc:
                reason = str(exc)
                blocked = (
                    case in ("quantity_changed", "wrong_signature")
                    and reason == "PRIVATE_ORDER_REJECTED"
                )
            emit(
                "RISK_VALIDATION_COMPLETED",
                case=case,
                blocked=blocked,
                reason=reason,
                transaction_submitted=False,
            )
            if not blocked:
                raise RuntimeError("EXPECTED_BLOCK_MISSING")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode",
        choices=[
            "retail-fork",
            "retail-latest",
            "historical",
            "institution-local",
            "institution-testnet",
            "security",
        ],
    )
    parser.add_argument("--submit-testnet", action="store_true")
    parser.add_argument(
        "--json", action="store_true", help="Force JSON Lines even on a terminal"
    )
    args = parser.parse_args()
    if args.json:
        os.environ["HSK_TRACE_JSON"] = "1"
    if args.mode == "security":
        return failures()
    with tracing(
        {
            "retail-fork": "Local Fork",
            "retail-latest": "Local Fork (latest)",
            "historical": "Historical Replay",
            "institution-local": "Local EVM",
            "institution-testnet": "HSK Testnet",
        }[args.mode]
    ):
        if args.mode == "historical":
            record = preview(Preview(mode="replay", amount="1000"))
            emit(
                "HISTORICAL_RESULT",
                **{k: record[k] for k in ("status", "total", "details")},
            )
        elif args.mode in ("retail-fork", "retail-latest"):
            try:
                retail_fork(latest=args.mode == "retail-latest")
            except ValueError as exc:
                if str(exc) in (
                    "NO_BETTER_ROUTE",
                    "OPERATOR_COST_EXCEEDS_BENEFIT",
                    "EXPIRED_OR_GAS_CAP",
                ):
                    emit(
                        "RISK_VALIDATION_COMPLETED",
                        passed=False,
                        reason=str(exc),
                        settlement_submitted=False,
                    )
                    return
                raise
        else:
            local = args.mode == "institution-local"
            with tempfile.TemporaryDirectory() as tmp, connection(local) as node:
                folder = Path(tmp) if local else ROOT / ".runtime/institution-testnet"
                if not local:
                    balance = node.eth.get_balance(operator(folder).address)
                    emit(
                        "NETWORK_CHECK", chain_id=node.eth.chain_id, balance_wei=balance
                    )
                    if not args.submit_testnet or not balance:
                        emit(
                            "SUBMISSION_SKIPPED",
                            reason="TESTNET_FUNDS_REQUIRED"
                            if not balance
                            else "PREVIEW_ONLY",
                        )
                        return
                result = demo(node, folder, local, "mixed", "Sell")
                emit(
                    {
                        "Confirmed": "TRANSACTION_CONFIRMED",
                        "Submitting": "TRANSACTION_PENDING",
                        "Failed": "TRANSACTION_FAILED",
                    }[result["status"]],
                    **{
                        k: v
                        for k, v in result.items()
                        if k
                        in (
                            "status",
                            "chainId",
                            "txHash",
                            "block",
                            "gasUsed",
                            "l2FeeWei",
                            "l1FeeWei",
                            "balancesReconciled",
                        )
                    },
                )


if __name__ == "__main__":
    os.umask(0o077)
    main()
