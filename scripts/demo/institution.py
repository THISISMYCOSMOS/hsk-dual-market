"""One accepted synthetic private order, one final delivery-versus-payment transaction."""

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
from eth_account import Account
from backend.app.trace import emit
from backend.app.institutional.demo import (
    DemoMarket,
    PEERS,
    SELL_FLOOR,
    BUY_CEILING,
    intent,
)
from backend.app.institutional.markets import lot_size
from backend.app.institutional.private import seal, signed
from backend.app.institutional.settlement import HSKTestnetAdapter
from backend.app.institutional.onchain import Packet, Delivery, prepare as simulate_batch


def artifact(name, source):
    return json.loads((ROOT / f"contracts/out/{source}.sol/{name}.json").read_text())


@contextmanager
def connection(local):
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
    with tempfile.TemporaryDirectory() as d:
        ipc = Path(d) / "demo.ipc"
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
        try:
            for _ in range(100):
                if ipc.exists():
                    break
                time.sleep(0.05)
            yield Web3(IPCProvider(str(ipc)))
        finally:
            node.terminate()
            node.wait(timeout=10)


def operator(folder):
    folder.mkdir(exist_ok=True, parents=True, mode=0o700)
    wallet, password = folder / "operator.json", folder / "password"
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


def record(file, values):
    with file.open("x") as f:
        json.dump(values, f)
        f.flush()
        os.fsync(f.fileno())


def demo(w3, folder, local, scenario, side):
    account = operator(folder)
    if local:
        w3.provider.make_request("anvil_setBalance", [account.address, hex(10**19)])
    prior = folder / "submission.json"
    if prior.exists():
        previous = json.loads(prior.read_text())
        if previous.get("side", "Sell") != side:
            raise SystemExit(
                "Journal belongs to the opposite side; use its original side to reconcile."
            )
        return reconcile(w3, previous, local)
    if not w3.eth.get_balance(account.address):
        raise SystemExit(f"Testnet gas required · {account.address} · balance 0")
    if (folder / "deployment.json").exists():
        raise SystemExit(
            "Existing deployment attempt. Inspect its hash before starting a separate demo."
        )
    now = int(time.time())
    market = DemoMarket(account.address, scenario, now)
    wallets = {"A": account, **market.keys}
    request = intent(
        market.book.scope,
        "A",
        side,
        10000,
        BUY_CEILING if side == "Buy" else SELL_FLOOR,
        market.expires,
        peers=list(PEERS),
        routes=["Institution", "Market Maker"],
    )
    route = market.route(
        seal(signed(request, account), market.book.descriptor()["publicKey"])
    )
    if not market.last_plan:
        raise ValueError("NO_APPROVED_FULL_FILL")
    return execute(
        w3, folder, local, account, request, market.last_plan, wallets, route["legs"]
    )


def execute(w3, folder, local, account, request, plan, wallets, route):
    fixture = artifact("InstitutionalDemo", "InstitutionalDemo")
    deploy = w3.eth.contract(
        abi=fixture["abi"], bytecode=fixture["bytecode"]["object"]
    ).constructor(
        account.address,
        [wallets[leg.peer].address for leg in plan.legs],
        request.side == "Buy",
    )
    cap = int(os.getenv("HSK_TESTNET_MAX_GAS_PRICE_WEI", "3000000000"))
    price = w3.eth.gas_price
    if price > cap or deploy.estimate_gas({"from": account.address}) > 4_000_000:
        raise ValueError("DEPLOYMENT_GAS_CAP")
    tx = deploy.build_transaction(
        {
            "from": account.address,
            "gas": 4_000_000,
            "gasPrice": price,
            "chainId": w3.eth.chain_id,
            "nonce": w3.eth.get_transaction_count(account.address, "pending"),
        }
    )
    raw = account.sign_transaction(tx)
    record(
        folder / "deployment.json",
        {"txHash": w3.to_hex(raw.hash), "chain": w3.eth.chain_id},
    )
    w3.eth.send_raw_transaction(raw.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(raw.hash)
    if receipt.status != 1:
        raise ValueError("DEPLOYMENT_FAILED")
    address = (
        w3.eth.contract(address=receipt.contractAddress, abi=fixture["abi"])
        .functions.settlement()
        .call()
    )
    contract = w3.eth.contract(
        address=address,
        abi=artifact("InstitutionalSettlement", "InstitutionalSettlement")["abi"],
    )
    code_hash = Web3.keccak(w3.eth.get_code(address))
    adapter = HSKTestnetAdapter(w3, contract, code_hash, local_test=local)
    call, digest = adapter.accept(plan, request, wallets)

    simulation = None
    if local:
        batch, signatures = call.args
        asset = contract.functions.asset().call()
        cash = contract.functions.cashToken().call()
        packet = Packet(chainId=w3.eth.chain_id, contract=address, runtimeHash=w3.to_hex(code_hash),
                        asset=asset, cash=cash, nonce=w3.to_hex(batch[0]), deadline=batch[1],
                        initiator=batch[2], buysAsset=batch[3],
                        fills=[Delivery(counterparty=peer, assetRaw=str(q), cashRaw=str(c)) for peer,q,c in batch[4]],
                        signatures=[w3.to_hex(sig) for sig in signatures])
        simulation = simulate_batch(w3,packet,approved_contract=address,approved_hash=w3.to_hex(code_hash),
                                    approved_asset=asset,approved_cash=cash,expected_chain=w3.eth.chain_id)

    # Only final wallet flows enter the journal. Compare balances before and after inclusion.
    sign = 1 if request.side == "Buy" else -1
    flows = {account.address: [sign * request.qty, -sign * plan.gross]}
    for leg in plan.legs:
        flows[wallets[leg.peer].address] = [-sign * leg.qty, sign * leg.cash]
    journal = dict(
        contract=address,
        chain=w3.eth.chain_id,
        digest=digest.hex(),
        codeHash=code_hash.hex(),
        side=request.side,
        flows=flows,
        asset=request.asset,
        quoteCurrency=request.quoteCurrency,
        fullQuantity=float(request.qty * lot_size(request.asset)),
        route=route,
    )

    def persist(tx_hash):
        journal["txHash"] = tx_hash
        record(folder / "submission.json", journal)

    emit("RISK_VALIDATION_COMPLETED", passed=True, chain=w3.eth.chain_id)
    tx_hash = adapter.submit(call, account, 800000, cap, persist)
    emit("TRANSACTION_SUBMITTED", tx_hash=tx_hash, adapter=type(adapter).__name__)
    w3.eth.wait_for_transaction_receipt(tx_hash)
    result = reconcile(w3, journal, local)
    if simulation is not None:
        result["approvedAssetSimulation"] = simulation
    if result["status"] in ("Confirmed", "Failed"):
        emit(
            "TRANSACTION_CONFIRMED"
            if result["status"] == "Confirmed"
            else "TRANSACTION_FAILED",
            tx_hash=tx_hash,
            gas_used=result.get("gasUsed"),
        )
    return result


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
    return dict(
        **result,
        chainId=w3.eth.chain_id,
        evidence="LOCAL_EVM" if local else "HSK_TESTNET",
        contract=contract.address,
        side=journal["side"],
        fullQuantity=journal["fullQuantity"],
        asset=journal.get("asset", "USD"),
        quoteCurrency=journal.get("quoteCurrency", "HKD"),
        settlementInstrument="Test tokens only",
        route=journal["route"],
        balancesReconciled=True,
        walletDeltas=journal["flows"],
        assetLotSize=format(lot_size(journal.get("asset", "USD")), "f"),
        deltaUnits=[
            (journal.get("asset", "USD") + " lot")
            if journal.get("asset") in ("WETH", "WBTC")
            else journal.get("asset", "USD"),
            "micro-" + journal.get("quoteCurrency", "HKD"),
        ],
        realizedSavings=None,
        costs="Venue costs and savings remain synthetic",
    )


if __name__ == "__main__":
    os.umask(0o077)
    p = argparse.ArgumentParser()
    p.add_argument("--local", action="store_true")
    p.add_argument(
        "--serve",
        action="store_true",
        help="Serve the one-shot institutional settlement demo on localhost:5193",
    )
    p.add_argument(
        "--scenario", choices=["direct", "mixed", "costly"], default="direct"
    )
    p.add_argument("--side", choices=["Buy", "Sell"], default="Sell")
    p.add_argument("--port", type=int, default=5193)
    p.add_argument(
        "--state-dir", type=Path, default=ROOT / ".runtime/institution-testnet"
    )
    args = p.parse_args()
    with connection(args.local) as w3, tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) if args.local else args.state_dir
        if args.serve:
            os.environ.setdefault("HSK_ORDER_LOG", str(ROOT/".runtime/auto-trade.jsonl"))
            import uvicorn
            from fastapi import FastAPI
            from fastapi.staticfiles import StaticFiles
            from backend.app.api.main import create_app
            from backend.app.institutional.relay import DemoRelay

            account = operator(folder)
            if args.local:
                w3.provider.make_request(
                    "anvil_setBalance", [account.address, hex(10**19)]
                )
            if not w3.eth.get_balance(account.address):
                raise SystemExit(
                    f"Testnet gas required · {account.address} · balance 0"
                )
            if (folder / "deployment.json").exists():
                raise SystemExit(
                    "Existing deployment attempt. Use the CLI to reconcile the transaction."
                )
            network = "Local EVM" if args.local else "HSK Testnet"

            def journal_folder(side):
                if not args.local:
                    return folder
                path = folder / side
                path.mkdir(exist_ok=True)
                return path

            def submit(taker, plan, keys, summary):
                return execute(
                    w3,
                    journal_folder(taker.side),
                    args.local,
                    account,
                    taker,
                    plan,
                    {"A": account, **keys},
                    summary["legs"],
                )

            def reconcile_pending(side):
                journal = journal_folder(side) / "submission.json"
                if journal.exists():
                    return reconcile(w3, json.loads(journal.read_text()), args.local)
                return None

            sides = ("Sell", "Buy") if args.local else (args.side,)
            relay = DemoRelay(network, submit, reconcile_pending, sides)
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
        else:
            print(
                json.dumps(
                    demo(w3, folder, args.local, args.scenario, args.side), indent=2
                )
            )
