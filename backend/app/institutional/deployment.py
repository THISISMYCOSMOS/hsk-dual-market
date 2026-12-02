"""Deploy the institutional demo contracts once per chain and reuse them.

The deployment journal is written before broadcast and holds the signed bytes, the nonce and the
predicted contract address. After a crash the chain is re-queried (code at the address, receipt,
pending transaction, account nonce); only the identical signed transaction may be resent, so a
recovered run can never create a second deployment for the same journal.
"""

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

import rlp
from eth_utils import keccak, to_checksum_address
from web3 import Web3
from web3.exceptions import TimeExhausted, TransactionNotFound

from ..trace import emit

ROOT = Path(__file__).resolve().parents[3]
DEPLOY_GAS = 4_000_000
FUND_GAS = 1_000_000


def artifact(name, source):
    return json.loads((ROOT / f"contracts/out/{source}.sol/{name}.json").read_text())


def checkpoint(w3, name):
    """Test hook: simulate a process crash at a named step, on the local chain only."""
    if os.getenv("HSK_DEMO_CRASH_AT") == name and w3.eth.chain_id == 31337:
        raise SystemExit(f"SIMULATED_CRASH:{name}")


def write_atomic(file, values):
    tmp = file.with_name(file.name + ".tmp")
    with tmp.open("w") as f:
        json.dump(values, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, file)
    fd = os.open(file.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def archive(file, reason):
    target = file.with_name(f"{file.stem}.{reason}-{int(time.time() * 1000)}{file.suffix}")
    os.replace(file, target)
    return target


def create_address(sender, nonce):
    return to_checksum_address(keccak(rlp.encode([bytes.fromhex(sender[2:]), nonce]))[12:])


@dataclass
class Deployment:
    demo: object
    settlement: object
    asset: object
    cash: object
    code_hash: bytes
    how: str


def _contracts(w3, state):
    demo = w3.eth.contract(address=state["demo"], abi=artifact("InstitutionalDemo", "InstitutionalDemo")["abi"])
    token = artifact("DemoDeliveryToken", "InstitutionalDemo")["abi"]
    settlement = w3.eth.contract(
        address=state["settlement"],
        abi=artifact("InstitutionalSettlement", "InstitutionalSettlement")["abi"],
    )
    return (
        demo,
        settlement,
        w3.eth.contract(address=state["asset"], abi=token),
        w3.eth.contract(address=state["cash"], abi=token),
    )


def _finalize(w3, path, state, account, how):
    """Read the deployed addresses back from the chain and record them."""
    demo = w3.eth.contract(address=state["demo"], abi=artifact("InstitutionalDemo", "InstitutionalDemo")["abi"])
    if demo.functions.operator().call() != account.address:
        raise ValueError("DEPLOYMENT_OPERATOR_MISMATCH")
    state = state | dict(
        status="deployed",
        settlement=demo.functions.settlement().call(),
        asset=demo.functions.asset().call(),
        cash=demo.functions.cash().call(),
    )
    _, settlement, _, _ = _contracts(w3, state)
    if (
        settlement.functions.asset().call() != state["asset"]
        or settlement.functions.cashToken().call() != state["cash"]
    ):
        raise ValueError("DEPLOYMENT_ABI_MISMATCH")
    code_hash = Web3.keccak(w3.eth.get_code(state["settlement"]))
    if state.get("codeHash") not in (None, code_hash.hex()):
        raise ValueError("DEPLOYMENT_MISMATCH")
    state["codeHash"] = code_hash.hex()
    state.pop("raw", None)
    write_atomic(path, state)
    return Deployment(*_contracts(w3, state), code_hash, how)


def _wait(w3, tx_hash, timeout):
    try:
        return w3.eth.wait_for_transaction_receipt(tx_hash, timeout=timeout)
    except TimeExhausted:
        raise ValueError("DEPLOYMENT_PENDING") from None


def _recover(w3, path, state, account, timeout):
    """Resolve a journal written before a crash. Returns None when a fresh deployment is safe."""
    if state.get("status") == "deployed" and w3.eth.get_code(state["demo"]):
        return _finalize(w3, path, state, account, "reused")
    if w3.eth.get_code(state["demo"]):
        return _finalize(w3, path, state, account, "recovered-code")
    try:
        receipt = w3.eth.get_transaction_receipt(state["txHash"])
    except TransactionNotFound:
        receipt = None
    if receipt is not None:
        # Mined without code at the predicted address: the deployment reverted.
        archive(path, "failed")
        return None
    try:
        w3.eth.get_transaction(state["txHash"])
        known = True
    except TransactionNotFound:
        known = False
    if not known:
        if w3.eth.get_transaction_count(account.address, "latest") > state["nonce"]:
            # The nonce was used by another transaction; this deployment can never be mined.
            archive(path, "dropped")
            return None
        if not state.get("raw"):
            raise ValueError("DEPLOYMENT_UNRESOLVED")
        w3.eth.send_raw_transaction(bytes.fromhex(state["raw"].removeprefix("0x")))
        how = "recovered-rebroadcast"
    else:
        how = "recovered-receipt"
    receipt = _wait(w3, state["txHash"], timeout)
    if receipt.status != 1 or not w3.eth.get_code(state["demo"]):
        archive(path, "failed")
        raise ValueError("DEPLOYMENT_FAILED")
    return _finalize(w3, path, state, account, how)


def ensure_deployment(w3, folder, account, *, local, max_gas_price, timeout=180):
    path = Path(folder) / "deployment.json"
    chain = w3.eth.chain_id
    genesis = w3.eth.get_block(0).hash.hex()
    if path.exists():
        state = json.loads(path.read_text())
        if state.get("chain") != chain:
            raise ValueError("WRONG_DEPLOYMENT_CHAIN")
        if "genesis" not in state or "demo" not in state:
            # Journal of the per-run contract that seeded balances in its constructor; not reusable.
            if not local and "txHash" in state:
                try:
                    pending = w3.eth.get_transaction_receipt(state["txHash"]) is None
                except TransactionNotFound:
                    pending = True
                if pending:
                    raise ValueError("LEGACY_DEPLOYMENT_UNRESOLVED")
            archive(path, "legacy")
        elif state["genesis"] != genesis:
            if not local:
                raise ValueError("DEPLOYMENT_CHAIN_RESET")
            archive(path, "stale")
        elif state.get("operator") != account.address:
            raise ValueError("DEPLOYMENT_OPERATOR_MISMATCH")
        else:
            recovered = _recover(w3, path, state, account, timeout)
            if recovered:
                emit("DEPLOYMENT_READY", how=recovered.how, contract=recovered.settlement.address)
                return recovered
    fixture = artifact("InstitutionalDemo", "InstitutionalDemo")
    deploy = w3.eth.contract(abi=fixture["abi"], bytecode=fixture["bytecode"]["object"]).constructor()
    price = w3.eth.gas_price
    if price > max_gas_price or deploy.estimate_gas({"from": account.address}) > DEPLOY_GAS:
        raise ValueError("DEPLOYMENT_GAS_CAP")
    nonce = w3.eth.get_transaction_count(account.address, "pending")
    tx = deploy.build_transaction(
        {"from": account.address, "gas": DEPLOY_GAS, "gasPrice": price, "chainId": chain, "nonce": nonce}
    )
    raw = account.sign_transaction(tx)
    state = dict(
        status="sent",
        chain=chain,
        genesis=genesis,
        operator=account.address,
        nonce=nonce,
        demo=create_address(account.address, nonce),
        txHash=Web3.to_hex(raw.hash),
        raw=raw.raw_transaction.hex(),
    )
    write_atomic(path, state)
    emit("DEPLOYMENT_JOURNALED", tx_hash=state["txHash"], predicted=state["demo"])
    checkpoint(w3, "deploy-journaled")
    w3.eth.send_raw_transaction(raw.raw_transaction)
    checkpoint(w3, "deploy-broadcast")
    receipt = _wait(w3, raw.hash, timeout)
    if receipt.status != 1:
        archive(path, "failed")
        raise ValueError("DEPLOYMENT_FAILED")
    deployment = _finalize(w3, path, state, account, "deployed")
    emit("DEPLOYMENT_READY", how="deployed", contract=deployment.settlement.address, gas_used=receipt.gasUsed)
    checkpoint(w3, "deployed")
    return deployment


def fund(w3, deployment, account, needs, *, max_gas_price):
    """Mint only the test-token shortfall, so a rerun after a crash does not fund twice."""
    wallets, assets, cashes = [], [], []
    spender = deployment.settlement.address
    for wallet, (asset_need, cash_need) in needs.items():
        gaps = []
        for token, need in ((deployment.asset, asset_need), (deployment.cash, cash_need)):
            have = min(
                token.functions.balanceOf(wallet).call(),
                token.functions.allowance(wallet, spender).call(),
            )
            gaps.append(max(0, need - have))
        if any(gaps):
            wallets.append(wallet)
            assets.append(gaps[0])
            cashes.append(gaps[1])
    if not wallets:
        return None
    call = deployment.demo.functions.fund(wallets, assets, cashes)
    price = w3.eth.gas_price
    if price > max_gas_price or call.estimate_gas({"from": account.address}) > FUND_GAS:
        raise ValueError("FUNDING_GAS_CAP")
    tx = call.build_transaction(
        {
            "from": account.address,
            "gas": FUND_GAS,
            "gasPrice": price,
            "chainId": w3.eth.chain_id,
            "nonce": w3.eth.get_transaction_count(account.address, "pending"),
        }
    )
    raw = account.sign_transaction(tx)
    w3.eth.send_raw_transaction(raw.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(raw.hash, timeout=180)
    if receipt.status != 1:
        raise ValueError("FUNDING_FAILED")
    emit("TEST_TOKENS_FUNDED", wallets=len(wallets), tx_hash=Web3.to_hex(raw.hash))
    return Web3.to_hex(raw.hash)
