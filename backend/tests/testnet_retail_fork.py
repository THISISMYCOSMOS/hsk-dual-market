"""Prove the chain-133 retail path end to end on a disposable local Anvil fork of HSK testnet.

Runs the same forge scripts the operator broadcasts to testnet (DeployTestnetMarket,
DeployQuoted), then the reviewed one-shot executor for chain 133: its CLI route preview and its
prepare/submit/reconcile path with real signed approvals and settlement. Only the local fork
receives transactions; the public testnet is read for the fork anchor only."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from eth_account import Account
from web3 import Web3
from .authorized_fork import ROOT, artifact, approve, send, settle
from .fork_settlement import fork, rpc
from ..app.execution.authorized import admit_market
from ..app.schemas.orders import Order
from ..app.trace import emit

TESTNET = os.getenv("HSK_TESTNET_FORK_RPC", "https://testnet.hsk.xyz")
PORT = int(os.getenv("HSK_TESTNET_FORK_PORT", "8763"))
EVIDENCE = ROOT / "reports/dual-market/retail-testnet-fork.json"
FORGE = shutil.which("forge") or str(Path.home() / ".foundry/bin/forge")
WHSK_ABI = [
    {"type": "function", "name": "deposit", "stateMutability": "payable", "inputs": [], "outputs": []},
]


def forge_script(name, env, url, key, gas_price):
    """The operator's exact command shape, pointed at the local fork instead of testnet."""
    out = subprocess.run(
        [FORGE, "script", f"script/{name}.s.sol:{name}", "--rpc-url", url, "--broadcast",
         "--slow", "--private-key", key, "--with-gas-price", str(gas_price), "--json"],
        cwd=ROOT / "contracts",
        env={**os.environ, **env},
        capture_output=True,
        text=True,
    )
    if out.returncode:
        raise RuntimeError(f"{name} failed: {out.stderr[-1500:]} {out.stdout[-1500:]}")
    for line in out.stdout.splitlines():
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict) and "returns" in data:
            return {k: v["value"] for k, v in data["returns"].items()}
    raise RuntimeError(f"{name}: no return values in forge output")


def run():
    upstream = Web3(Web3.HTTPProvider(TESTNET, request_kwargs={"timeout": 15}))
    if upstream.eth.chain_id != 133:
        raise ValueError("WRONG_CHAIN")
    head = upstream.eth.get_block("latest")
    anchor, expected = head.number, Web3.to_hex(head.hash)
    emit("FORK_ANCHOR", block=anchor, block_hash=expected, chain_id=133)
    url = f"http://127.0.0.1:{PORT}"
    with (
        tempfile.TemporaryDirectory() as d,
        fork(Path(d), shutil.which("anvil") or str(Path.home() / ".foundry/bin/anvil"),
             TESTNET, anchor, expected, port=PORT) as w3,
    ):
        rpc(w3, "anvil_setChainId", [133])
        # Anvil suggests 0.875 x base fee + 1 gwei tip, which exceeds a ~1 gwei testnet base fee.
        # Mine every transaction at 10 gwei (>= 8 gwei keeps the suggestion under the cap).
        gas_price = max(10 * 10**9, w3.eth.get_block(anchor).baseFeePerGas)
        # Stand-ins for the user's faucet-funded wallets.
        deployer, operator, seller, buyer = (Account.create() for _ in range(4))
        for who, hsk in ((deployer, 100), (operator, 10), (seller, 10), (buyer, 10)):
            rpc(w3, "anvil_setBalance", [who.address, hex(hsk * 10**18)])
        market = forge_script(
            "DeployTestnetMarket",
            dict(DEPLOYER=deployer.address, USDT_MICRO_PER_WHSK="80713",
                 LIQUIDITY_WHSK=str(20 * 10**18), MINT_TO=buyer.address,
                 MINT_USDT_MICRO=str(1_000_000)),
            url, deployer.key.hex(), gas_price,
        )
        usdt, pool = Web3.to_checksum_address(market["usdt"]), Web3.to_checksum_address(market["pool"])
        deployed = forge_script(
            "DeployQuoted",
            dict(TESTNET_USDT=usdt, TESTNET_POOL=pool, DEPLOYER=deployer.address,
                 PAUSE_ADMIN=deployer.address, SETTLEMENT_OPERATOR=operator.address,
                 FEE_RECIPIENT=deployer.address, DEPLOY_BUDGET_WEI=str(10**17),
                 GAS_PRICE_CAP_WEI=str(3 * gas_price)),
            url, deployer.key.hex(), gas_price,
        )
        quoted = artifact("QuotedRetailSettlement", "QuotedRetailSettlement")
        contract = w3.eth.contract(address=Web3.to_checksum_address(deployed["deployed"]), abi=quoted["abi"])
        # The same on-chain admission the CLI runs before parsing testnet orders: the freshly
        # deployed market is the configured one, and operator and code hash are checked too.
        os.environ["HSK_TESTNET_USDT"], os.environ["HSK_TESTNET_POOL"] = usdt, pool
        whsk, _ = admit_market(
            w3, contract, 133, operator.address, w3.to_hex(w3.keccak(w3.eth.get_code(contract.address)))
        )
        erc20 = artifact("IHSKSwap", "IERC20")["abi"]
        tokens = [w3.eth.contract(address=a, abi=erc20) for a in (whsk, usdt)]
        wrap = w3.eth.contract(address=whsk, abi=WHSK_ABI).functions.deposit().build_transaction(
            {"from": seller.address, "value": 10**18, "gas": 100_000, "gasPrice": gas_price, "nonce": 0}
        )
        send(w3, seller, {k: wrap[k] for k in ("to", "data", "gas", "value")}, gas_price)
        expiry = max(int(time.time()), w3.eth.get_block("latest").timestamp) + 3600
        actors, orders, approvals = [seller, buyer], [], []
        for i, (actor, size, limit) in enumerate(((seller, 10**18, 70_000), (buyer, 6 * 10**17, 60_000))):
            amount = size if i == 0 else limit
            approvals.append(approve(w3, actor, tokens[i], contract.address, amount, gas_price))
            orders.append(Order(
                maker=actor.address, tokenIn=tokens[i].address, tokenOut=tokens[1 - i].address,
                kind="EXACT_IN" if i == 0 else "EXACT_OUT", fixedAmount=str(size),
                limitAmount=str(limit), nonce="1", expiry=str(expiry),
                timing="IMMEDIATE" if i == 0 else "LIMIT", allowPartial=False, allowDex=i == 0,
                allowFallback=False, priority="SAVINGS", maxCost="50000", minSaving="1",
            ))
        preview = {}

        def cli_preview(auth):
            # The operator-facing CLI on chain 133, read-only, against this fork's HTTP RPC.
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
                f.write(auth.model_dump_json())
            out = subprocess.run(
                [sys.executable, "-m", "backend.app.execution.authorized", f.name],
                cwd=ROOT, env={**os.environ, "HSK_TESTNET_RPC": url, "PYTHONPATH": str(ROOT)},
                capture_output=True, text=True,
            )
            os.unlink(f.name)
            if out.returncode:
                raise RuntimeError("CLI preview failed: " + out.stderr[-1500:])
            preview.update(json.loads(out.stdout.strip().splitlines()[-1]))
            assert preview["status"] == "Route Found"

        result = settle(w3, contract, operator, actors, orders, approvals,
                        chain_id=133, gas_price=gas_price, on_authorized=cli_preview)
        return dict(
            evidence="TESTNET_FORK",
            upstream=TESTNET,
            upstreamBlock=anchor,
            upstreamBlockHash=expected,
            evidenceGasPriceWei=str(gas_price),
            deployment=dict(testUSDT=usdt, pool=pool, liquidity=market["liquidity"],
                            settlement=contract.address,
                            codeHash=w3.to_hex(w3.keccak(w3.eth.get_code(contract.address)))),
            cliPreview=dict(status=preview["status"], gasEstimate=preview["gasEstimate"],
                            selected=preview["comparison"]["selected"]["kind"]),
            **result,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--write-evidence", action="store_true")
    out = run()
    text = json.dumps(out, indent=2)
    if parser.parse_args().write_evidence:
        EVIDENCE.write_text(text + "\n")
    print(text)
