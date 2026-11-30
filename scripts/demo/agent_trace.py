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
from scripts.demo.institution import anvil, connection, demo, operator, ROOT


def negative_savings():
    from scripts.demo.compare_retail_policy import entry, NOW
    from backend.app.optimizer.search import compare, terms
    from backend.app.quote_engine.market import synthetic_snapshot

    seller, buyer = entry("seller", 1, True, 1), entry("buyer", 2, False, 1)
    market = synthetic_snapshot()
    base_costs = market.costs
    market.costs = lambda owner, route, legs: replace(
        base_costs(owner, route, legs),
        approval=450000 if route == "DIRECT_MATCH" else 0,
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


def recovery():
    """Crash the CLI between deployment and settlement on one persistent local chain, then rerun."""
    import json
    import subprocess
    import sys
    from web3 import Web3, IPCProvider

    def run(folder, ipc, crash=None, *extra):
        env = {k: v for k, v in os.environ.items() if k != "HSK_DEMO_CRASH_AT"}
        if crash:
            env["HSK_DEMO_CRASH_AT"] = crash
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts/demo/institution.py"), "--local-ipc", str(ipc),
             "--state-dir", str(folder), *extra],
            env=env, capture_output=True, text=True, timeout=300,
        )

    def creations(w3, sender):
        return sum(
            1
            for n in range(1, w3.eth.block_number + 1)
            for tx in w3.eth.get_block(n, full_transactions=True).transactions
            if tx["from"] == sender and tx["to"] is None
        )

    with tempfile.TemporaryDirectory() as tmp:
        ipc = Path(tmp) / "node.ipc"
        node = anvil(ipc)
        try:
            w3 = Web3(IPCProvider(str(ipc)))
            for crash in ("deploy-journaled", "deploy-broadcast", "funded"):
                folder = Path(tmp) / crash
                crashed = run(folder, ipc, crash)
                journal = json.loads((folder / "deployment.json").read_text())
                sender = operator(folder).address
                emit(
                    "CRASH_SIMULATED",
                    point=crash,
                    exit_code=crashed.returncode,
                    message=crashed.stderr.strip().splitlines()[-1] if crashed.stderr else "",
                    deployment_journal=journal["status"],
                    code_at_predicted_address=bool(w3.eth.get_code(journal["demo"])),
                    submission_journal=(folder / "submission.json").exists(),
                )
                resumed = run(folder, ipc)
                first = json.loads(resumed.stdout) if resumed.returncode == 0 else {}
                again = run(folder, ipc, None, "--new-run")
                second = json.loads(again.stdout) if again.returncode == 0 else {}
                ok = (
                    crashed.returncode != 0
                    and first.get("status") == second.get("status") == "Confirmed"
                    and first.get("contract") == second.get("contract")
                    and first.get("txHash") != second.get("txHash")
                    and second.get("deployment") == "reused"
                    and creations(w3, sender) == 1
                    and first.get("balancesReconciled") and second.get("balancesReconciled")
                )
                emit(
                    "RECOVERY_VERIFIED" if ok else "RECOVERY_FAILED",
                    point=crash,
                    first_run_deployment=first.get("deployment"),
                    second_run_deployment=second.get("deployment"),
                    contract=first.get("contract"),
                    contract_creations=creations(w3, sender),
                    settlements=[first.get("txHash"), second.get("txHash")],
                    errors=[r.stderr.strip()[-300:] for r in (resumed, again) if r.returncode],
                )
                if not ok:
                    raise RuntimeError("RECOVERY_FAILED")
        finally:
            node.terminate()
            node.wait(timeout=10)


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
            "institution-recovery",
            "security",
        ],
    )
    parser.add_argument("--submit-testnet", action="store_true")
    parser.add_argument(
        "--new-run",
        action="store_true",
        help="Archive a resolved institutional journal and settle again on the same deployment",
    )
    parser.add_argument(
        "--scenario", default="proposal", help="Institutional demo scenario"
    )
    parser.add_argument(
        "--json", action="store_true", help="Force JSON Lines even on a terminal"
    )
    args = parser.parse_args()
    if args.json:
        os.environ["HSK_TRACE_JSON"] = "1"
    if args.mode == "security":
        return failures()
    if args.mode == "institution-recovery":
        with tracing("Local EVM recovery"):
            return recovery()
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
                retail_fork(unequal=True, latest=args.mode == "retail-latest")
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
                result = demo(node, folder, local, args.scenario, "Sell", args.new_run)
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
                            "contract",
                            "deployment",
                            "institution",
                            "authorizedBy",
                            "counterpartyKeys",
                        )
                    },
                )


if __name__ == "__main__":
    os.umask(0o077)
    main()
