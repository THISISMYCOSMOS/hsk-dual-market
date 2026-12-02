"""Review #4: an API cancel must make the stored EIP-712 settlement order unusable on-chain.

Plain local Anvil (no network), the compiled Settlement with the mock DEX from Settlement.t.sol,
the real FORK-mode API, store and ForkExecution adapter."""

import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from eth_account import Account
from eth_account.messages import encode_typed_data
from fastapi.testclient import TestClient
from web3 import IPCProvider, Web3
from web3.exceptions import ContractLogicError

from backend.app.api.main import create_app
from backend.app.execution.fork import ForkExecution
from backend.app.execution.journal import Journal
from backend.app.execution.settlement import abi_order
from backend.app.orderbook.signatures import typed_data
from backend.app.quote_engine.market import synthetic_snapshot
from backend.app.schemas.orders import Order, register_pair

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "contracts/out"
UNIT = 10**18


def artifact(folder, name):
    path = OUT / (folder + ".sol") / (name + ".json")
    if not path.exists():
        subprocess.run(
            [shutil.which("forge") or str(Path.home() / ".foundry/bin/forge"), "build", "--offline", "--quiet"],
            cwd=ROOT / "contracts",
            check=True,
        )
    return json.loads(path.read_text())


@pytest.fixture
def chain(tmp_path):
    ipc = str(tmp_path / "anvil.ipc")
    anvil = shutil.which("anvil") or str(Path.home() / ".foundry/bin/anvil")
    proc = subprocess.Popen(
        [anvil, "--silent", "--port", "0", "--ipc", ipc, "--chain-id", "31337"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(200):
            if Path(ipc).exists():
                break
            time.sleep(0.05)
        yield Web3(IPCProvider(ipc, timeout=30))
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def deploy(w3, folder, name, *args):
    a = artifact(folder, name)
    tx = w3.eth.contract(abi=a["abi"], bytecode=a["bytecode"]["object"]).constructor(*args).transact(
        {"from": w3.eth.accounts[0], "gas": 8_000_000}
    )
    rec = w3.eth.wait_for_transaction_receipt(tx)
    assert rec.status == 1
    return w3.eth.contract(address=rec.contractAddress, abi=a["abi"])


def test_api_cancel_renounces_signed_settlement_order_onchain(chain, tmp_path):
    w3 = chain
    whsk, usdt = deploy(w3, "Settlement.t", "Token"), deploy(w3, "Settlement.t", "Token")
    dex = deploy(w3, "Settlement.t", "MockDex")
    operator = Account.create()
    w3.provider.make_request("anvil_setBalance", [operator.address, hex(10**20)])
    market = (whsk.address, usdt.address, dex.address, dex.address, dex.address)
    contract = deploy(w3, "Settlement", "Settlement", market, w3.eth.accounts[0], operator.address, w3.eth.accounts[0])
    register_pair(whsk.address, usdt.address)
    service = ForkExecution(
        w3, contract, operator, Journal(tmp_path / "journal.db"),
        gas_limit=2_000_000, fee_cap_wei=10**10, l1_upper_wei=0, budget_wei=10**19,
    )
    app = create_app("sqlite:///" + str(tmp_path / "orders.db"), "FORK", market=lambda: synthetic_snapshot(first_approval=False),
                     run_worker=False, fork_execution=service)
    api = TestClient(app)
    seller, buyer = Account.create(), Account.create()
    sender = w3.eth.accounts[0]
    for who, token, amount in ((seller, whsk, 1000 * UNIT), (buyer, usdt, 200 * 10**6)):
        token.functions.mint(who.address, amount).transact({"from": sender})
        w3.provider.make_request("anvil_setBalance", [who.address, hex(10**18)])
        w3.provider.make_request("anvil_impersonateAccount", [who.address])
        token.functions.approve(contract.address, amount).transact({"from": who.address})
    expiry = str(w3.eth.get_block("latest").timestamp + 3600)
    common = dict(nonce="1", expiry=expiry, timing="LIMIT", allowPartial=False, allowDex=False,
                  allowFallback=False, priority="SAVINGS", maxCost="100000", maxServiceFee="100000", minSaving="1")
    orders = [
        Order(maker=seller.address, tokenIn=whsk.address, tokenOut=usdt.address, kind="EXACT_IN",
              fixedAmount=str(1000 * UNIT), limitAmount=str(99_500_000), **common),
        Order(maker=buyer.address, tokenIn=usdt.address, tokenOut=whsk.address, kind="EXACT_OUT",
              fixedAmount=str(1000 * UNIT), limitAmount=str(100_500_000), **common),
    ]

    def sign(who, data):
        return "0x" + bytes(who.sign_message(encode_typed_data(full_message=data)).signature).hex()

    ids, legs = [], []
    for who, order in zip((seller, buyer), orders):
        reply = api.post("/orders", json=dict(
            order=order.model_dump(), signature=sign(who, typed_data(order)),
            settlementSignature=sign(who, service.typed(order)),
        ))
        assert reply.status_code == 200, reply.text
        ids.append(reply.json()["orderId"])
        proof = service.authorization(order, sign(who, service.typed(order)))
        legs.append(((abi_order(contract, proof["body"]), proof["signature"]), 1000 * UNIT, 100 * 10**6, 0))
    deadline = w3.eth.get_block("latest").timestamp + 600
    plan = (b"\x01" * 32, deadline, legs, 0, 0, False)
    settle = contract.functions.settle(plan)
    # The stored signatures settle as signed: mock DEX 99 / 101 USDT, direct 100 USDT.
    assert settle.call({"from": operator.address}) == 1

    cancel = api.post("/orders/" + ids[0] + "/cancel", json={"signature": sign(seller, typed_data(cancel=ids[0]))})
    assert cancel.status_code == 200 and cancel.json()["status"] == "CANCELLED"
    digest = service.authorization(orders[0], sign(seller, service.typed(orders[0])))["digest"]
    assert contract.functions.isOrderCancelled(digest).call()
    with pytest.raises(ContractLogicError):
        settle.call({"from": operator.address})
    # Only the seller's signature was renounced; the buyer's order stays live and OPEN.
    assert api.get("/orders/" + ids[1]).json()["status"] == "OPEN"
    assert w3.eth.get_transaction_count(operator.address) == 1
