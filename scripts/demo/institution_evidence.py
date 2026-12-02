"""Shared pieces of the institutional evidence scripts on HashKey testnet 133 (trades and refusals).

Chain 133 only: every entry point refuses any other chain id, so mainnet 177 can never be reached.
Default is a disposable local Anvil fork of 133 with a copy of the keystores (nothing is broadcast and
the real state directory is untouched). --live broadcasts on 133 from the shared operator relayer, and a
guard in front of every raw send re-checks the relayer's pending/latest nonce and balance.
"""

import contextlib
import json
import os
import secrets
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from eth_utils import keccak
from eth_account import Account
from web3 import IPCProvider, Web3

from backend.app.institutional.deployment import artifact
from scripts.demo.institution import ROOT, gas_cap

RPC = os.getenv("HSK_TESTNET_RPC", "https://testnet.hsk.xyz")
STATE = ROOT / ".runtime/institution-book/testnet"
FLOOR_WEI = 5 * 10**15  # stop below 0.005 HSK
GAS_LIMIT = 800_000
KEEP = ("operator.json", "password", "institution.json", "institution.password", "deployment.json")


def fork_binary():
    return shutil.which("anvil") or str(Path.home() / ".foundry/bin/anvil")


@contextlib.contextmanager
def chain(live):
    """(w3, state directory). Live: the real state directory. Otherwise a fork of 133 and a state copy."""
    if live:
        w3 = Web3(Web3.HTTPProvider(RPC, request_kwargs={"timeout": 30}))
        require_133(w3)
        yield w3, STATE
        return
    with tempfile.TemporaryDirectory() as tmp:
        ipc = str(Path(tmp) / "node.ipc")
        proc = subprocess.Popen([fork_binary(), "--quiet", "--port", "0", "--ipc", ipc, "--fork-url", RPC],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            for _ in range(300):
                if proc.poll() is not None:
                    raise RuntimeError("anvil: " + proc.stderr.read().decode()[-500:])
                if Path(ipc).exists():
                    break
                time.sleep(0.1)
            w3 = Web3(IPCProvider(ipc, timeout=90))
            require_133(w3)
            state = Path(tmp) / "state"
            state.mkdir(mode=0o700)
            for name in KEEP:
                shutil.copyfile(STATE / name, state / name)
            yield w3, state
        finally:
            proc.terminate()
            proc.wait(timeout=10)


def require_133(w3):
    if w3.eth.chain_id != 133:
        raise RuntimeError("NOT_CHAIN_133")


def derived(state, label):
    """A test wallet key derived from a private seed in the state directory (created on first use)."""
    seed = state / "evidence-seed"
    if not seed.exists():
        fd = os.open(seed, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_hex(32))
    return Account.from_key(keccak(seed.read_text().encode() + label.encode()))


def guard(w3, operator_address, live):
    """Before every raw send: chain 133, no pending transaction ahead of ours, balance above the floor."""
    send = w3.eth.send_raw_transaction

    def guarded(raw):
        require_133(w3)
        pending, latest = (w3.eth.get_transaction_count(operator_address, s) for s in ("pending", "latest"))
        if pending != latest:
            raise RuntimeError(f"OPERATOR_NONCE_BUSY pending={pending} latest={latest}")
        balance, price = w3.eth.get_balance(operator_address), w3.eth.gas_price
        if balance < FLOOR_WEI + GAS_LIMIT * price:
            raise RuntimeError(f"OPERATOR_BALANCE_NEAR_FLOOR {balance} wei")
        return send(raw)

    w3.eth.send_raw_transaction = guarded


def tokens(w3, deployment):
    abi = artifact("DemoDeliveryToken", "InstitutionalDemo")["abi"]
    return deployment.asset.address, deployment.cash.address, [
        w3.eth.contract(address=a, abi=abi) for a in (deployment.asset.address, deployment.cash.address)]


def balances(contracts, wallets, block):
    return {w: {"asset": str(contracts[0].functions.balanceOf(w).call(block_identifier=block)),
                "cash": str(contracts[1].functions.balanceOf(w).call(block_identifier=block))} for w in wallets}


def bulk_fund(w3, deployment, operator, needs):
    """Mint the test tokens for every wallet in as few operator transactions as the gas cap allows."""
    from backend.app.institutional.deployment import fund

    items, hashes, size = list(needs.items()), [], len(needs)
    while items:
        chunk = dict(items[:size])
        try:
            tx = fund(w3, deployment, operator, chunk, max_gas_price=gas_cap())
        except ValueError as error:
            if str(error) != "FUNDING_GAS_CAP" or size == 1:
                raise
            size = max(1, size // 2)
            continue
        if tx:
            hashes.append(tx)
        items = items[len(chunk):]
    return hashes


def part(x, index, name):
    return x[name] if hasattr(x, "keys") else x[index]


def selectors(contract):
    return {Web3.to_hex(Web3.keccak(text=f"{e['name']}({','.join(i['type'] for i in e['inputs'])})")[:4]): e["name"]
            for e in contract.abi if e["type"] == "error"}


def replay_revert(w3, call, block):
    reply = w3.provider.make_request("eth_call", [call, hex(block)])
    data = (reply.get("error") or {}).get("data")
    if isinstance(data, dict):
        data = data.get("data")
    return data if isinstance(data, str) else None
