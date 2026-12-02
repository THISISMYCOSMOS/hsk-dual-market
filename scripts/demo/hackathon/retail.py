"""Capture retail execution on a disposable, block-pinned HSKSwap fork."""

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

import uvicorn
from eth_account import Account
from fastapi import HTTPException

from backend.app.api.main import create_app
from backend.app.economics.bounds import CostBreakdown
from backend.app.execution.fork import ForkExecution
from backend.app.execution.journal import Journal
from backend.app.quote_engine.market import MarketSnapshot
from backend.tests.fork_settlement import BLOCK, HASH, MARKET, fork, fund_token, rpc


ROOT = Path(__file__).resolve().parents[3]
UPSTREAM = "https://mainnet.hsk.xyz"
READ_METHODS = {"eth_chainId", "eth_getCode", "eth_getBlockByNumber", "eth_call"}
FEE_COST = 700
FEE_PROFIT = 500


def artifact(source, contract):
    path = ROOT / "contracts" / "out" / f"{source}.sol" / f"{contract}.json"
    return json.loads(path.read_text())


def service(w3, work):
    settlement = artifact("Settlement", "Settlement")
    operator = Account.create()
    deployer = w3.eth.accounts[0]
    rpc(w3, "anvil_setBalance", [operator.address, hex(10**20)])
    tx = w3.eth.contract(abi=settlement["abi"], bytecode=settlement["bytecode"]["object"])
    deployed = w3.eth.wait_for_transaction_receipt(
        tx.constructor(MARKET, deployer, operator.address, deployer)
        .transact({"from": deployer, "gas": 8_000_000})
    )
    if deployed.status != 1:
        raise RuntimeError("Local settlement deployment reverted")
    contract = w3.eth.contract(address=deployed.contractAddress, abi=settlement["abi"])
    token_abi = artifact("IHSKSwap", "IERC20")["abi"]
    base, quote = (w3.eth.contract(address=address, abi=token_abi) for address in MARKET[:2])
    actors = {"seller": Account.create(), "buyer": Account.create()}
    for (role, actor), token, amount in zip(actors.items(), (base, quote), (10**22, 1000 * 10**6)):
        rpc(w3, "anvil_setBalance", [actor.address, hex(10**19)])
        fund_token(w3, token, actor.address, amount)
        rpc(w3, "anvil_impersonateAccount", [actor.address])
        approved = w3.eth.wait_for_transaction_receipt(
            token.functions.approve(contract.address, amount).transact({"from": actor.address, "gas": 150000})
        )
        rpc(w3, "anvil_stopImpersonatingAccount", [actor.address])
        if approved.status != 1:
            raise RuntimeError(f"Local {role} allowance reverted")

    quoter = w3.eth.contract(address=MARKET[4], abi=artifact("IHSKSwap", "IQuoter")["abi"])

    def market():
        head = w3.eth.get_block("latest")

        def quote_at_block(selling, qty):
            src, dst = MARKET[:2] if selling else MARKET[1::-1]
            function = quoter.functions.quoteExactInputSingle if selling else quoter.functions.quoteExactOutputSingle
            return function((src, dst, qty, 3000, 0)).call(block_identifier=head.number)[0]

        return MarketSnapshot(
            w3.to_hex(head.hash), head.number, "FORK_SIMULATION", quote_at_block,
            lambda *_: CostBreakdown(0, 30, 120, 30, 5, 0, 0, 0, 10),
            paid_direct_cost=FEE_COST, minimum_operator_profit=FEE_PROFIT,
        )

    execution = ForkExecution(
        w3, contract, operator, Journal(work / "journal.db"), gas_limit=2_000_000,
        fee_cap_wei=w3.eth.gas_price * 2, l1_upper_wei=10**16, budget_wei=10**20,
    )
    app = create_app(f"sqlite:///{work / 'orders.db'}", "FORK", market=market, fork_execution=execution)

    @app.get("/integration/fork")
    def manifest():
        return dict(chainId=31337, upstreamBlock=BLOCK, anchor=HASH, contract=contract.address,
                    operator=operator.address, codeHash=w3.to_hex(w3.keccak(w3.eth.get_code(contract.address))),
                    executionVenue="Local Anvil IPC", costEvidence="Configured bounds")

    @app.post("/capture/rpc")
    def wallet_rpc(body: dict):
        if body.get("method") not in READ_METHODS or not isinstance(body.get("params"), list):
            raise HTTPException(403, "READ_METHOD_REQUIRED")
        return w3.provider.make_request(body["method"], body["params"])

    @app.get("/capture/transaction/{digest}")
    def transaction(digest: str):
        receipt = w3.eth.get_transaction_receipt(digest)
        if receipt["to"] != contract.address or receipt["from"] != operator.address:
            raise HTTPException(404, "NOT_LOCAL_SETTLEMENT")
        block = receipt.blockNumber

        def balances_at(block_number):
            return {role: {name: str(token.functions.balanceOf(actor.address).call(block_identifier=block_number))
                           for name, token in (("WHSK_raw", base), ("USDT_micro", quote))}
                    for role, actor in actors.items()}

        return dict(chainId=w3.eth.chain_id, transactionHash=w3.to_hex(receipt.transactionHash), status=receipt.status,
                    blockNumber=block, blockHash=w3.to_hex(receipt.blockHash), gasUsed=receipt.gasUsed,
                    effectiveGasPriceWei=str(receipt.effectiveGasPrice), gasPaidWei=str(receipt.gasUsed * receipt.effectiveGasPrice),
                    balancesBefore=balances_at(block - 1), balancesAfter=balances_at(block),
                    configuredOperatorCostMicroUSDT=FEE_COST, configuredOperatorProfitMicroUSDT=FEE_PROFIT)

    return app, actors


def export_trace(raw, output):
    common = ("time", "environment", "event", "stage_ms", "code", "line")
    fields = {
        "QUOTES_RECEIVED": ("block", "quote_ms", "responses", "available", "requested"),
        "INTENT_PARSED": ("side", "fixed"),
        "MARKET_DATA_RECEIVED": ("block", "block_hash"),
        "OPPOSITE_ORDER_FOUND": ("count", "quantities"),
        "ROUTE_CANDIDATES_GENERATED": ("routes",),
        "COST_ANALYSIS_COMPLETED": ("route", "total"),
        "ROUTE_REJECTED": ("route", "reason"),
        "OPTIMAL_ROUTE_SELECTED": ("route", "dex_fixed", "total", "criterion"),
        "RISK_VALIDATION_COMPLETED": ("passed", "gas_estimate"),
        "TRANSACTION_SUBMITTED": ("tx_hash",),
        "TRANSACTION_CONFIRMED": ("tx_hash", "block", "gas_used", "net_micro_usdt"),
    }
    if not raw.exists():
        return
    with raw.open() as source, output.open("w") as destination:
        for line in source:
            row = json.loads(line)
            if row["event"] in fields:
                record = {name: row[name] for name in common + fields[row["event"]] if name in row}
                destination.write(json.dumps(record) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("/private/tmp/hsk-hackathon/retail"))
    parser.add_argument("--ui-port", type=int, default=5291)
    parser.add_argument("--api-port", type=int, default=8871)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    output = args.out.resolve()
    anvil = shutil.which("anvil") or str(Path.home() / ".foundry/bin/anvil")
    with tempfile.TemporaryDirectory(prefix="hsk-retail-", dir="/tmp") as folder:
        work = Path(folder)
        trace = work / "order-engine.jsonl"
        os.environ["HSK_ORDER_LOG"] = str(trace)
        os.environ.pop("HSK_TRACE", None)
        env = {**os.environ, "AGENT_B_API": f"http://127.0.0.1:{args.api_port}", "HSK_VITE_PORT": str(args.ui_port),
               "HSK_PRIVATE_PORT": str(args.api_port)}
        with open(output / "vite.log", "w") as log:
            ui = subprocess.Popen(["node", "node_modules/vite/bin/vite.js", "--host", "127.0.0.1", "--port", str(args.ui_port)],
                                  cwd=ROOT / "frontend", env=env, stdout=log, stderr=subprocess.STDOUT)
            try:
                print(f"Preparing isolated fork {BLOCK} on Anvil", flush=True)
                with fork(work, anvil, UPSTREAM) as w3:
                    app, actors = service(w3, work)
                    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=args.api_port, log_level="warning"))
                    runner = threading.Thread(target=server.run, daemon=True)
                    runner.start()
                    try:
                        origin = f"http://127.0.0.1:{args.ui_port}"
                        for _ in range(100):
                            if ui.poll() is not None or not runner.is_alive():
                                raise RuntimeError("Retail capture services exited")
                            try:
                                with urlopen(origin + "/engine/agent/status", timeout=1) as response:
                                    status = json.load(response)
                                if status["mode"] == "FORK" and not status["mainnetBroadcastEnabled"]:
                                    break
                            except (URLError, OSError):
                                time.sleep(0.1)
                        else:
                            raise RuntimeError("Retail capture services unavailable")
                        print(f"Retail fork ready at {origin}", flush=True)
                        env.update({f"HSK_CAPTURE_{role.upper()}_KEY": w3.to_hex(actor.key) for role, actor in actors.items()})
                        subprocess.run(["node", str(Path(__file__).with_suffix(".cjs")), origin, str(output)],
                                       cwd=ROOT, env=env, check=True)
                    finally:
                        server.should_exit = True
                        runner.join(timeout=5)
            finally:
                export_trace(trace, output / "engine-trace.jsonl")
                ui.terminate()
                try:
                    ui.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    ui.kill()
                    ui.wait()


if __name__ == "__main__":
    main()
