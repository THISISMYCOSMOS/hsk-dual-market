"""One accepted synthetic RFQ batch, one final delivery-versus-payment transaction.

Keys: the institution (A) signs its private order and the on-chain settlement mandate with its own
key; the operator key only deploys the reusable demo contracts, mints test tokens and relays.
Counterparties B-E are server-generated mock keys (mock counterparty server, proposal section 6).
"""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from web3 import Web3, IPCProvider
from web3.exceptions import TransactionNotFound
from eth_account import Account
from backend.app.trace import emit
from backend.app.institutional.demo import (
    DemoMarket,
    PEERS,
    intent,
    limit_price,
    scenario_pair,
)
from backend.app.institutional.deployment import (
    artifact,
    checkpoint,
    ensure_deployment,
    fund,
)
from backend.app.institutional.markets import lot_size
from backend.app.institutional.private import seal, signed
from backend.app.institutional.settlement import (
    HSKTestnetAdapter,
    build_mandate,
    mandate_message,
    sign_mandate,
)

COUNTERPARTY_KEYS = "Server-generated mock keys (mock counterparty server)"
SCENARIOS = ["proposal", "proposal-residual", "direct", "mixed", "costly", "rfq"]


def gas_cap():
    return int(os.getenv("HSK_TESTNET_MAX_GAS_PRICE_WEI", "3000000000"))


@contextmanager
def connection(local, ipc=None):
    if not local:
        w3 = Web3(
            Web3.HTTPProvider(
                os.getenv("HSK_TESTNET_RPC", "https://testnet.hsk.xyz"),
                request_kwargs={"timeout": 15},
            )
        )
        if w3.eth.chain_id != 133:
            raise ValueError("TESTNET_REQUIRED")
        yield w3
        return
    if ipc:
        # An already running local anvil, so a crashed run can be resumed against the same chain.
        yield Web3(IPCProvider(str(ipc)))
        return
    with tempfile.TemporaryDirectory() as d:
        ipc = Path(d) / "demo.ipc"
        node = anvil(ipc)
        try:
            yield Web3(IPCProvider(str(ipc)))
        finally:
            node.terminate()
            node.wait(timeout=10)


def anvil(ipc):
    binary = shutil.which("anvil") or str(Path.home() / ".foundry/bin/anvil")
    node = subprocess.Popen(
        [
            binary,
            "--silent",
            "--port",
            "0",
            "--chain-id",
            "31337",
            "--ipc",
            str(ipc),
            "--mnemonic-random",
            "12",
        ],
        stdout=subprocess.DEVNULL,
    )
    for _ in range(100):
        if Path(ipc).exists():
            break
        time.sleep(0.05)
    return node


def keystore(folder, name):
    folder.mkdir(exist_ok=True, parents=True, mode=0o700)
    wallet, password = folder / f"{name}.json", folder / f"{name}.password"
    if name == "operator":
        password = folder / "password"  # original layout
    if not wallet.exists():
        key = Account.create()
        pw = secrets.token_urlsafe(40)
        with password.open("x") as f:
            f.write(pw)
        with wallet.open("x") as f:
            json.dump(key.encrypt(pw), f)
    return Account.from_key(
        Account.decrypt(json.loads(wallet.read_text()), password.read_text())
    )


def operator(folder):
    """Relayer: deploys, mints test tokens, pays gas. Never authorizes the institution's trade."""
    return keystore(folder, "operator")


def institution(folder):
    """Institution A's own key for the CLI demo (the browser path generates it client-side)."""
    return keystore(folder, "institution")


def record(file, values):
    with file.open("x") as f:
        json.dump(values, f)
        f.flush()
        os.fsync(f.fileno())


def previous_run(w3, folder, local, side, new_run):
    """Return the current journal's result, or None when a new run may start.

    An unresolved submission is never executed again; a resolved one is archived only on request.
    """
    prior = folder / "submission.json"
    if not prior.exists():
        return None
    previous = json.loads(prior.read_text())
    if previous.get("side", "Sell") != side:
        raise SystemExit(
            "Journal belongs to the opposite side; use its original side to reconcile."
        )
    result = reconcile(w3, previous, local)
    if not new_run or result["status"] not in ("Confirmed", "Failed"):
        return result
    (folder / "runs").mkdir(exist_ok=True)
    os.replace(prior, folder / "runs" / f"{previous['txHash']}.json")
    emit("PREVIOUS_RUN_ARCHIVED", tx_hash=previous["txHash"], status=result["status"])
    return None


def demo(w3, folder, local, scenario, side, new_run=False):
    account = operator(folder)
    owner = institution(folder)
    if local:
        w3.provider.make_request("anvil_setBalance", [account.address, hex(10**19)])
    if (result := previous_run(w3, folder, local, side, new_run)) is not None:
        return result
    if not w3.eth.get_balance(account.address):
        raise SystemExit(f"Testnet gas required · {account.address} · balance 0")
    deployment = ensure_deployment(w3, folder, account, local=local, max_gas_price=gas_cap())
    now = int(time.time())
    market = DemoMarket(owner.address, scenario, now)
    asset, currency = scenario_pair(scenario)
    request = intent(
        market.book.scope,
        "A",
        side,
        10000,
        limit_price(scenario, side),
        market.expires,
        asset=asset,
        quoteCurrency=currency,
        peers=list(PEERS),
        routes=["Institution", "Market Maker"],
        rfq=["D", "E"],
    )
    route = market.route(
        seal(signed(request, owner), market.book.descriptor()["publicKey"])
    )
    if not market.last_plan:
        raise ValueError("NO_APPROVED_FULL_FILL")
    # The institution signs the settlement mandate itself; the operator never holds this key path.
    mandate = build_mandate(
        request,
        owner.address,
        deployment.asset.address,
        deployment.cash.address,
        {p: k.address for p, k in market.keys.items()},
    )
    approval = sign_mandate(owner, w3.eth.chain_id, deployment.settlement.address, mandate)
    return execute(
        w3,
        folder,
        local,
        account,
        request,
        market.last_plan,
        market.keys,
        route,
        deployment,
        mandate,
        approval,
    )


def execute(w3, folder, local, account, request, plan, keys, summary, deployment, mandate, approval):
    adapter = HSKTestnetAdapter(
        w3, deployment.settlement, deployment.code_hash, local_test=local
    )
    buy = request.side == "Buy"
    needs = {mandate["institution"]: (0, request.qty * request.price) if buy else (request.qty, 0)}
    for leg in plan.legs:
        needs[keys[leg.peer].address] = (leg.qty, 0) if buy else (0, leg.cash)
    call, digest = adapter.accept(plan, request, mandate, approval, keys)
    fund(w3, deployment, account, needs, max_gas_price=gas_cap())
    checkpoint(w3, "funded")

    # Only final wallet flows enter the journal. Compare balances before and after inclusion.
    sign = 1 if buy else -1
    flows = {mandate["institution"]: [sign * request.qty, -sign * plan.gross]}
    for leg in plan.legs:
        flows[keys[leg.peer].address] = [-sign * leg.qty, sign * leg.cash]
    journal = dict(
        contract=deployment.settlement.address,
        chain=w3.eth.chain_id,
        digest=digest.hex(),
        codeHash=deployment.code_hash.hex(),
        side=request.side,
        flows=flows,
        asset=request.asset,
        quoteCurrency=request.quoteCurrency,
        fullQuantity=float(request.qty * lot_size(request.asset)),
        route=summary["legs"],
        routeComparison=summary.get("routeComparison"),
        institution=mandate["institution"],
        intent=mandate["intent"].hex(),
        limitPrice=request.price,
        expiry=request.expiry,
        deployment=deployment.how,
    )

    def persist(tx_hash, **sent):
        journal.update(txHash=tx_hash, **sent)
        record(folder / "submission.json", journal)

    emit(
        "RISK_VALIDATION_COMPLETED",
        passed=True,
        chain=w3.eth.chain_id,
        authorized_by="Institution EIP-712 mandate",
        operator_role="Relayer only",
        counterparty_keys=COUNTERPARTY_KEYS,
    )
    tx_hash = adapter.submit(call, account, 800000, gas_cap(), persist)
    emit("TRANSACTION_SUBMITTED", tx_hash=tx_hash, adapter=type(adapter).__name__)
    w3.eth.wait_for_transaction_receipt(tx_hash)
    result = reconcile(w3, journal, local)
    if result["status"] in ("Confirmed", "Failed"):
        emit(
            "TRANSACTION_CONFIRMED"
            if result["status"] == "Confirmed"
            else "TRANSACTION_FAILED",
            tx_hash=tx_hash,
            gas_used=result.get("gasUsed"),
        )
    return result


def resend(w3, journal):
    """A journaled settlement the node does not know: resend its identical bytes, or mark it dropped."""
    if not journal.get("raw"):
        return None
    try:
        w3.eth.get_transaction(journal["txHash"])
        return None
    except TransactionNotFound:
        pass
    if w3.eth.get_transaction_count(journal["sender"], "latest") > journal["nonce"]:
        return {"status": "Failed", "txHash": journal["txHash"], "reason": "NONCE_USED_ELSEWHERE"}
    w3.eth.send_raw_transaction(bytes.fromhex(journal["raw"].removeprefix("0x")))
    emit("TRANSACTION_REBROADCAST", tx_hash=journal["txHash"])
    return None


def reconcile(w3, journal, local):
    if w3.eth.chain_id != journal["chain"]:
        raise ValueError("WRONG_SETTLEMENT_CHAIN")
    contract = w3.eth.contract(
        address=journal["contract"],
        abi=artifact("InstitutionalSettlement", "InstitutionalSettlement")["abi"],
    )
    adapter = HSKTestnetAdapter(
        w3, contract, bytes.fromhex(journal["codeHash"]), local_test=local
    )
    result = adapter.status(journal["txHash"], bytes.fromhex(journal["digest"]))
    if result["status"] == "Submitting":
        return resend(w3, journal) or result
    if result["status"] != "Confirmed" or "flows" not in journal:
        return result
    token_abi = artifact("DemoDeliveryToken", "InstitutionalDemo")["abi"]
    tokens = [
        w3.eth.contract(address=fn().call(), abi=token_abi)
        for fn in (contract.functions.asset, contract.functions.cashToken)
    ]
    block = result["block"]
    for wallet, amounts in journal["flows"].items():
        for token, expected in zip(tokens, amounts, strict=True):
            balance = token.functions.balanceOf(wallet)
            if (
                balance.call(block_identifier=block)
                - balance.call(block_identifier=block - 1)
                != expected
            ):
                return dict(**(result | {"status": "Failed"}), balancesReconciled=False)
    asset = journal.get("asset", "USD")
    return dict(
        **result,
        chainId=w3.eth.chain_id,
        evidence="LOCAL_EVM" if local else "HSK_TESTNET",
        contract=contract.address,
        side=journal["side"],
        fullQuantity=journal["fullQuantity"],
        asset=asset,
        quoteCurrency=journal.get("quoteCurrency", "HKD"),
        settlementInstrument="Test tokens only",
        route=journal["route"],
        routeComparison=journal.get("routeComparison"),
        balancesReconciled=True,
        walletDeltas=journal["flows"],
        assetLotSize=format(lot_size(asset), "f"),
        deltaUnits=[
            (asset + " lot") if asset in ("WETH", "WBTC") else asset,
            "micro-" + journal.get("quoteCurrency", "HKD"),
        ],
        institution=journal.get("institution"),
        authorizedBy="Institution key · EIP-712 mandate (limit price, quantity, expiry, counterparties) checked on-chain",
        counterpartyKeys=COUNTERPARTY_KEYS,
        operatorRole="Relayer only: deploys once, mints test tokens, pays gas",
        deployment=journal.get("deployment"),
        realizedSavings=None,
        costs="Venue costs and savings remain synthetic",
    )


def serve(w3, folder, args):
    os.environ.setdefault("HSK_ORDER_LOG", str(ROOT / ".runtime/auto-trade.jsonl"))
    import uvicorn
    from fastapi import FastAPI
    from fastapi.staticfiles import StaticFiles
    from backend.app.api.main import create_app
    from backend.app.institutional.relay import DemoRelay

    account = operator(folder)
    if args.local:
        w3.provider.make_request("anvil_setBalance", [account.address, hex(10**19)])
    if not w3.eth.get_balance(account.address):
        raise SystemExit(f"Testnet gas required · {account.address} · balance 0")
    deployment = ensure_deployment(
        w3, folder, account, local=args.local, max_gas_price=gas_cap()
    )
    network = "Local EVM" if args.local else "HSK Testnet"

    def journal_folder(side):
        if not args.local:
            return folder
        path = folder / side
        path.mkdir(exist_ok=True)
        return path

    def authorized(taker, keys, approval):
        """The browser-held institution key must have signed this order's mandate."""
        signature = approval.get("signature")
        if not signature:
            raise ValueError("INSTITUTION_AUTHORIZATION_REQUIRED")
        mandate = build_mandate(
            taker,
            approval["institution"],
            deployment.asset.address,
            deployment.cash.address,
            {p: k.address for p, k in keys.items()},
        )
        try:
            signer = Account.recover_message(
                mandate_message(w3.eth.chain_id, deployment.settlement.address, mandate),
                signature=signature,
            )
        except Exception:
            raise ValueError("INSTITUTION_AUTHORIZATION_REQUIRED") from None
        if signer != mandate["institution"]:
            raise ValueError("INSTITUTION_AUTHORIZATION_REQUIRED")
        return mandate

    def submit(taker, plan, keys, summary, approval):
        mandate = authorized(taker, keys, approval)
        here = journal_folder(taker.side)
        if previous_run(w3, here, args.local, taker.side, True) is not None:
            raise ValueError("UNRESOLVED_SUBMISSION")
        signature = approval["signature"]
        return execute(
            w3,
            here,
            args.local,
            account,
            taker,
            plan,
            keys,
            summary,
            deployment,
            mandate,
            bytes.fromhex(signature.removeprefix("0x")),
        )

    def reconcile_pending(side):
        journal = journal_folder(side) / "submission.json"
        if journal.exists():
            return reconcile(w3, json.loads(journal.read_text()), args.local)
        return None

    sides = ("Sell", "Buy") if args.local else (args.side,)
    relay = DemoRelay(
        network,
        submit,
        reconcile_pending,
        sides,
        settlement=dict(
            chainId=w3.eth.chain_id,
            contract=deployment.settlement.address,
            asset=deployment.asset.address,
            cashToken=deployment.cash.address,
        ),
        validate=authorized,
    )
    engine = create_app(
        "sqlite:///" + str(folder / "orders.db"),
        "MOCK",
        institutional_relay=relay,
    )
    app = FastAPI(lifespan=engine.router.lifespan_context)
    app.mount("/engine", engine)
    app.mount("/", StaticFiles(directory=ROOT / "frontend/dist", html=True))
    print(
        f"{network} · http://127.0.0.1:{args.port} · one-shot execution code {relay.code}",
        flush=True,
    )
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    os.umask(0o077)
    p = argparse.ArgumentParser()
    p.add_argument("--local", action="store_true")
    p.add_argument(
        "--local-ipc",
        type=Path,
        help="Attach to a running local anvil IPC instead of a disposable one (uses --state-dir)",
    )
    p.add_argument(
        "--serve",
        action="store_true",
        help="Serve the institutional settlement demo on localhost:5193",
    )
    p.add_argument("--scenario", choices=SCENARIOS, default="proposal")
    p.add_argument("--side", choices=["Buy", "Sell"], default="Sell")
    p.add_argument(
        "--new-run",
        action="store_true",
        help="Archive a confirmed or failed journal and settle a new order on the same deployment",
    )
    p.add_argument("--port", type=int, default=5193)
    p.add_argument(
        "--state-dir", type=Path, default=ROOT / ".runtime/institution-testnet"
    )
    args = p.parse_args()
    if args.local_ipc:
        args.local = True
    with connection(args.local, args.local_ipc) as w3, tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) if args.local and not args.local_ipc else args.state_dir
        if args.serve:
            serve(w3, folder, args)
        else:
            print(
                json.dumps(
                    demo(w3, folder, args.local, args.scenario, args.side, args.new_run),
                    indent=2,
                    default=str,
                )
            )
