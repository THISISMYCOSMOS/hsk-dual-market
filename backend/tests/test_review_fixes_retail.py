"""Independent-review fixes on the retail path (F1-F5). Each test fails on 65b1978 by assertion.

Item 1: synthetic (MOCK) costs. Item 2/3: on-chain cancel under failure (plain local Anvil, the
compiled Settlement, the real FORK-mode API, store and ForkExecution). Item 4: replay evidence
direction. Item 5: chain-133 market and deployment checks of the authorized executor."""

import copy
import json
import sqlite3
import time
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import terms
from eth_account import Account
from eth_account.messages import encode_typed_data
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_onchain_cancel import chain, deploy  # noqa: F401  (chain is a fixture)
from web3 import Web3
from web3.exceptions import TimeExhausted

from backend.app.api.main import create_app
from backend.app.api.retail import replay_evidence
from backend.app.economics.measured import first_approval_micro_usdt, settlement_micro_usdt
from backend.app.execution import authorized
from backend.app.execution.fork import ForkExecution
from backend.app.execution.journal import Journal
from backend.app.models import tables as db
from backend.app.optimizer.search import Entry, compare
from backend.app.orderbook.signatures import typed_data
from backend.app.quote_engine.market import synthetic_snapshot
from backend.app.schemas.orders import PAIRS, Order, register_pair

ROOT = Path(__file__).resolve().parents[2]
UNIT = 10**18
US = Decimal(10**6)


# ---- Item 1: MOCK / synthetic cost model ------------------------------------------------------


def test_synthetic_costs_are_the_users_approval_and_fee_only():
    market = synthetic_snapshot(first_approval=False)  # False: the allowance is stated as reused
    for route in ("DIRECT_MATCH", "HYBRID_MATCH", "MULTI_ORDER_MATCH", "PARTIAL_AND_KEEP", "DEX_ONLY"):
        for legs in (1, 2, 3):
            cost = market.costs("a", route, legs)
            # Allowance reused: no approval, and never a fixed settlement, network or buffer amount.
            assert {k: v for k, v in vars(cost).items() if v} == {}, (route, legs)
    # The operator pays the settlement transaction; it only caps the fee.
    assert market.paid_direct_cost == settlement_micro_usdt()


def test_synthetic_preview_numbers_follow_the_new_cost_model(app):
    api = TestClient(app)
    sell = api.post("/retail/preview", json=dict(mode="simulation", amount="1000")).json()
    buy = api.post("/retail/preview", json=dict(mode="simulation", amount="1000", side="Buy")).json()
    # MOCK tracks no allowances: each wallet is charged its measured first approval (round 2).
    approval = Decimal(first_approval_micro_usdt()) / US
    # 2026-12-01: the direct match now charges the minimum-fee-rule fee (totals 0.385102 / 0.385568 before).
    for reply, total, fee in ((sell, "0.37355", Decimal(5776) / US), (buy, "0.374002", Decimal(5783) / US)):
        assert reply["status"] == "Route Found"
        assert Decimal(str(reply["total"])) == Decimal(total)
        for costs, wallets in ((reply["routeCosts"], 2), (reply["traderCosts"], 1)):
            assert {k: Decimal(str(v)) for k, v in costs.items() if v} == {
                "approval": approval * wallets, "service": fee * wallets,
                "total": (approval + fee) * wallets}
    # A wallet's first approval is still its own measured cost (costly scenario, unchanged).
    costly = api.post("/retail/preview", json=dict(mode="simulation", amount="1000", scenario="costly")).json()
    assert Decimal(str(costly["details"]["approvalUSDT"])) * 10**6 == first_approval_micro_usdt()
    assert costly["total"] == 0 and costly["legs"] == []


def test_fee_is_equal_capped_at_half_the_operator_cost_and_keeps_the_split(actors):
    taker = terms(actors[0], True, maxServiceFee="100000")
    maker = terms(actors[1], False, 1000, maxServiceFee="100000", allowPartial=False)
    result = compare(Entry("a", taker, int(taker.fixedAmount), 1), [Entry("b", maker, 1000 * UNIT, 0)],
                     synthetic_snapshot(first_approval=False), int(time.time()))
    selected = result["selected"]
    assert selected["kind"] == "DIRECT_MATCH"
    fees = [int(row["costs"]["service"]) for row in selected["savings"]]
    assert fees[0] == fees[1]
    assert 0 < fees[0] <= settlement_micro_usdt() // 2
    a, b = (int(row["conservativeSaving"]) for row in selected["savings"])
    assert 100 * abs(a - b) <= 3 * (a + b)
    # Users bear nothing else: the whole cost record is the fee.
    assert all(
        {k: int(v) for k, v in row["costs"].items() if int(v)} == {"service": fees[0]}
        for row in selected["savings"]
    )


# ---- Item 4: replay evidence direction --------------------------------------------------------


def evidence_record(tmp_path, swap=()):
    record = json.loads((ROOT / "backend/fixtures/retail-replay.json").read_text())
    run = json.loads((ROOT / record["evidence"]).read_text())
    for side in swap:
        row = run[record["field"]][side]
        row["dexUSDT"], row["routedUSDT"] = row["routedUSDT"], row["dexUSDT"]
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(run))
    return record | {"evidence": str(path)}


def test_replay_evidence_checks_direction_per_side(tmp_path):
    sides = replay_evidence(evidence_record(tmp_path))
    assert sides["seller"]["routed"] > sides["seller"]["dex"]
    assert sides["buyer"]["routed"] < sides["buyer"]["dex"]
    # Reversed table: same absolute improvement, wrong direction. Each side alone, then both.
    for swap in (("seller",), ("buyer",), ("seller", "buyer")):
        with pytest.raises(ValueError, match="REPLAY_EVIDENCE_MISMATCH"):
            replay_evidence(evidence_record(tmp_path, swap))


# ---- Item 5: chain 133 market and deployment checks --------------------------------------------

MARKET = dict(
    usdt="0x1111111111111111111111111111111111111111",
    pool="0x2222222222222222222222222222222222222222",
)


# The reviewed testnet periphery of shared/networks/settlement.json (133); USDT and pool are
# still unrecorded there. Hermetic: the disposable role build has no shared/ directory.
CONFIG = {
    "133": {
        "retail": {
            "WHSK": "0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6",
            "router": "0xa6914E66690c6794244B5f66a09eAEbf66254237",
            "quoter": "0x73820d9eE5Bf1BfcD429580320FC7A374E8fa1cC",
            "USDT": "env HSK_TESTNET_USDT until recorded here",
            "pool": "env HSK_TESTNET_POOL until recorded here",
        }
    }
}


def retail_133():
    return CONFIG["133"]["retail"]


def fake_contract(**override):
    config = retail_133()
    values = dict(
        whsk=config["WHSK"], router=config["router"], quoter=config["quoter"], operator=None, **MARKET
    ) | override
    functions = SimpleNamespace(**{k: (lambda v=v: SimpleNamespace(call=lambda: v)) for k, v in values.items()})
    return SimpleNamespace(functions=functions, address="0x" + "33" * 20)


@pytest.fixture
def unrecorded(monkeypatch):
    monkeypatch.setattr(authorized, "networks", lambda: CONFIG)
    for name in ("HSK_TESTNET_USDT", "HSK_TESTNET_POOL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def configured(monkeypatch):
    config = copy.deepcopy(CONFIG)
    config["133"]["retail"].update(USDT=MARKET["usdt"], pool=MARKET["pool"])
    monkeypatch.setattr(authorized, "networks", lambda: config)
    return config


def test_testnet_usdt_and_pool_must_match_the_configured_market(configured):
    contract = fake_contract()
    before = set(PAIRS)
    whsk, usdt = authorized.checked_market(contract, 133)
    assert usdt == MARKET["usdt"]
    assert PAIRS == before  # verification alone admits no pair
    for wrong in (dict(usdt="0x" + "44" * 20), dict(pool="0x" + "55" * 20)):
        with pytest.raises(ValueError, match="MARKET_MISMATCH"):
            authorized.checked_market(fake_contract(**wrong), 133)


def test_testnet_market_must_be_configured(unrecorded, monkeypatch):
    with pytest.raises(ValueError, match="MARKET_UNCONFIGURED"):
        authorized.checked_market(fake_contract(), 133)
    # The deployment's addresses may come from the environment instead of the file.
    monkeypatch.setenv("HSK_TESTNET_USDT", MARKET["usdt"])
    monkeypatch.setenv("HSK_TESTNET_POOL", MARKET["pool"])
    assert authorized.checked_market(fake_contract(), 133)[1] == MARKET["usdt"]
    with pytest.raises(ValueError, match="MARKET_MISMATCH"):
        authorized.checked_market(fake_contract(usdt="0x" + "44" * 20), 133)


def authorization(operator, code_hash):
    config = retail_133()
    maker = Account.create().address
    order = Order(
        maker=maker, tokenIn=config["WHSK"], tokenOut=MARKET["usdt"], kind="EXACT_IN", fixedAmount=str(UNIT),
        limitAmount="70000", nonce="1", expiry=str(int(time.time()) + 3600), timing="IMMEDIATE",
        allowPartial=False, allowDex=True, allowFallback=False, priority="SAVINGS", maxCost="50000", minSaving="1",
    )
    return authorized.Authorization(
        chainId=133, contract="0x" + "33" * 20, codeHash=code_hash, operator=operator, approvedWallets=[maker],
        maxWHSKRaw=UNIT, gasLimit=2_000_000, gasPriceCapWei=10**10, operatorBudgetWei=10**18,
        expires=int(time.time()) + 600, participants=[authorized.Participant(order=order, reusedAllowance=True)],
    )


@pytest.fixture
def deployment(configured, monkeypatch):
    operator = Account.create().address
    contract = fake_contract(operator=operator)
    w3 = SimpleNamespace(
        eth=SimpleNamespace(chain_id=133, get_code=lambda address: b"runtime"),
        keccak=lambda data: b"\x22" * 32,
        to_hex=Web3.to_hex,
    )
    register_pair(retail_133()["WHSK"], MARKET["usdt"])  # lets the test build Order objects
    admitted = []
    monkeypatch.setattr(authorized, "register_pair", lambda *pair: admitted.append(pair))
    return SimpleNamespace(operator=operator, contract=contract, w3=w3, admitted=admitted)


def test_pair_is_not_registered_when_code_hash_or_operator_mismatch(deployment):
    good = "0x" + "22" * 32
    for operator, code_hash in ((deployment.operator, "0x" + "99" * 32), (Account.create().address, good)):
        auth = authorization(operator, code_hash)
        with pytest.raises(ValueError, match="DEPLOYMENT_OR_OPERATOR_MISMATCH"):
            authorized.prepare(deployment.w3, deployment.contract, auth)
        assert deployment.admitted == []


def test_pair_is_registered_once_the_deployment_checks_pass(deployment):
    auth = authorization(deployment.operator, "0x" + "22" * 32)
    # Unsigned participants stop the preparation right after admission.
    with pytest.raises(ValueError, match="ORDER_AUTHORITY_REQUIRED"):
        authorized.prepare(deployment.w3, deployment.contract, auth)
    assert deployment.admitted == [(retail_133()["WHSK"], MARKET["usdt"])]


# ---- Items 2 and 3: on-chain cancel under failure ----------------------------------------------


def sign(who, data):
    return "0x" + bytes(who.sign_message(encode_typed_data(full_message=data)).signature).hex()


@pytest.fixture
def fork(chain, tmp_path):  # noqa: F811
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
    db_path = tmp_path / "orders.db"
    app = create_app("sqlite:///" + str(db_path), "FORK", market=lambda: synthetic_snapshot(first_approval=False), run_worker=False,
                     fork_execution=service)
    api = TestClient(app, raise_server_exceptions=False)
    seller, buyer = Account.create(), Account.create()
    sender = w3.eth.accounts[0]
    for who, token, amount in ((seller, whsk, 1000 * UNIT), (buyer, usdt, 200 * 10**6)):
        token.functions.mint(who.address, amount).transact({"from": sender})
        w3.provider.make_request("anvil_setBalance", [who.address, hex(10**18)])
        w3.provider.make_request("anvil_impersonateAccount", [who.address])
        token.functions.approve(contract.address, amount).transact({"from": who.address})
    expiry = str(w3.eth.get_block("latest").timestamp + 3600)
    common = dict(nonce="1", expiry=expiry, timing="LIMIT", allowPartial=False, allowDex=False,
                  allowFallback=False, priority="SAVINGS", maxCost="100000", minSaving="1")
    orders = [
        Order(maker=seller.address, tokenIn=whsk.address, tokenOut=usdt.address, kind="EXACT_IN",
              fixedAmount=str(1000 * UNIT), limitAmount=str(99_500_000), **common),
        Order(maker=buyer.address, tokenIn=usdt.address, tokenOut=whsk.address, kind="EXACT_OUT",
              fixedAmount=str(1000 * UNIT), limitAmount=str(100_500_000), **common),
    ]
    ids = []
    for who, order in zip((seller, buyer), orders):
        reply = api.post("/orders", json=dict(
            order=order.model_dump(), signature=sign(who, typed_data(order)),
            settlementSignature=sign(who, service.typed(order)),
        ))
        assert reply.status_code == 200, reply.text
        ids.append(reply.json()["orderId"])
    worker = app.state.worker
    state = SimpleNamespace(
        w3=w3, contract=contract, operator=operator, service=service, api=api, ids=ids, worker=worker,
        store=worker.store, db_path=db_path, owners=(seller, buyer), orders=orders,
    )

    def cancel(index=0):
        who = state.owners[index]
        return api.post("/orders/" + ids[index] + "/cancel",
                        json={"signature": sign(who, typed_data(cancel=ids[index]))})

    def row(index=0):
        with worker.store.engine.connect() as conn:
            return dict(conn.execute(select(db.orders).where(db.orders.c.digest == ids[index])).mappings().one())

    def trail(index=0):
        with worker.store.engine.connect() as conn:
            return [r[0] for r in conn.execute(
                select(db.history.c.status).where(db.history.c.order_id == ids[index]).order_by(db.history.c.id))]

    def events(kind):
        with worker.store.engine.connect() as conn:
            return [r[0] for r in conn.execute(select(db.events.c.payload).where(db.events.c.kind == kind))]

    def cancelled(index=0):
        digest = bytes.fromhex(row(index)["settlement"]["digest"][2:])
        return contract.functions.isOrderCancelled(digest).call()

    state.cancel, state.row, state.trail, state.events, state.cancelled = cancel, row, trail, events, cancelled
    state.rpc = lambda method, *params: w3.provider.make_request(method, list(params))
    return state


def operator_nonce(fork):
    return fork.w3.eth.get_transaction_count(fork.operator.address)


def test_cancel_by_a_signer_that_is_not_the_order_executor_leaves_the_order_open(fork):
    fork.service.signer = Account.create()
    reply = fork.cancel()
    assert reply.status_code == 409 and reply.json()["detail"] == "NOT_ORDER_EXECUTOR"
    assert fork.row()["status"] == "OPEN" and fork.trail() == ["OPEN"]
    assert not fork.cancelled() and operator_nonce(fork) == 0


def test_cancel_is_refused_while_the_operator_nonce_is_pending(fork):
    with fork.store.write() as conn:
        eid = conn.execute(db.executions.insert().values(status="PENDING_CONFIRMATION")).inserted_primary_key[0]
    reply = fork.cancel()
    assert reply.status_code == 409 and reply.json()["detail"] == "OPERATOR_NONCE_PENDING"
    assert fork.row()["status"] == "OPEN" and not fork.cancelled() and operator_nonce(fork) == 0
    with fork.store.write() as conn:
        conn.execute(db.executions.update().where(db.executions.c.id == eid).values(status="FORK_CONFIRMED"))
    assert fork.cancel().json()["status"] == "CANCELLED"
    assert fork.cancelled()


def test_broadcast_failure_keeps_a_visible_pending_cancel_that_reconciles(fork, monkeypatch):
    eth = fork.w3.eth
    original = eth.send_raw_transaction

    def down(raw):
        raise ConnectionError("rpc unavailable")

    monkeypatch.setattr(eth, "send_raw_transaction", down)
    reply = fork.cancel()
    assert reply.status_code == 200 and reply.json()["status"] == "CANCEL_PENDING"
    record = fork.row()["settlement"]["cancel"]
    assert record["nonce"] == 0 and record["txHash"].startswith("0x")
    assert operator_nonce(fork) == 0 and not fork.cancelled()
    # The pending order is out of the book and cannot be planned against.
    assert [o["orderId"] for o in fork.api.get("/orderbook").json()] == [fork.ids[1]]
    quote = fork.api.post("/quotes", json={"orderId": fork.ids[1]}).json()["comparison"]
    assert all(f["orderId"] != fork.ids[0] for c in quote["candidates"] for f in c["fills"])
    # The node is back: the next poll sends the recorded transaction and resolves the order.
    monkeypatch.setattr(eth, "send_raw_transaction", original)
    for _ in range(50):  # the receipt may need a further poll after the rebroadcast
        assert fork.worker.step()
        if fork.row()["status"] != "CANCEL_PENDING":
            break
        time.sleep(0.1)
    assert fork.row()["status"] == "CANCELLED" and fork.cancelled()
    assert fork.trail() == ["OPEN", "CANCEL_PENDING", "CANCELLED"]
    assert [e["onchainCancelTx"] for e in fork.events("ORDER_CANCELLED")] == [record["txHash"]]


def test_receipt_timeout_leaves_pending_cancel_then_success_cancels(fork, monkeypatch):
    eth = fork.w3.eth
    original = eth.wait_for_transaction_receipt
    monkeypatch.setattr(eth, "wait_for_transaction_receipt", lambda tx, timeout=120, **kw: original(tx, timeout=0.3))
    fork.rpc("evm_setAutomine", False)  # the broadcast transaction stays in the mempool
    reply = fork.cancel()
    assert reply.status_code == 200 and reply.json()["status"] == "CANCEL_PENDING"
    assert fork.row()["status"] == "CANCEL_PENDING" and not fork.cancelled()
    # A poll without a receipt changes nothing; the operator nonce stays held for this cancel.
    fork.worker.step()
    assert fork.row()["status"] == "CANCEL_PENDING"
    other = fork.cancel(1)
    assert other.status_code == 409 and other.json()["detail"] == "OPERATOR_NONCE_PENDING"
    assert fork.row(1)["status"] == "OPEN"
    # Asking again for the same cancel only reports the pending state.
    assert fork.cancel().json()["status"] == "CANCEL_PENDING"
    fork.rpc("evm_mine")
    assert fork.worker.step()
    assert fork.row()["status"] == "CANCELLED" and fork.cancelled()
    assert fork.api.get("/orders/" + fork.ids[0]).json()["status"] == "CANCELLED"
    assert fork.row(1)["status"] == "OPEN"


def test_reverted_cancel_reopens_the_order(fork, monkeypatch):
    eth = fork.w3.eth
    original = eth.send_raw_transaction

    def revert_then_send(raw):
        # Replace the settlement code by a stub that reverts, so the cancel mines with status 0.
        fork.rpc("anvil_setCode", fork.contract.address, "0x60006000fd")
        return original(raw)

    monkeypatch.setattr(eth, "send_raw_transaction", revert_then_send)
    reply = fork.cancel()
    assert reply.status_code == 409 and reply.json()["detail"] == "ONCHAIN_CANCEL_FAILED"
    row = fork.row()
    assert row["status"] == "OPEN" and "cancel" not in row["settlement"]
    assert fork.trail() == ["OPEN", "CANCEL_PENDING", "OPEN"]
    pending = fork.events("ORDER_CANCEL_PENDING")
    assert [e["onchainCancelTx"] for e in fork.events("ORDER_CANCEL_FAILED")] == [e["onchainCancelTx"] for e in pending]
    assert operator_nonce(fork) == 1  # the reverted cancel consumed its nonce


def test_spent_nonce_of_an_unsent_cancel_reopens_the_order(fork, monkeypatch):
    eth = fork.w3.eth
    original = eth.send_raw_transaction

    def down(raw):
        raise ConnectionError("rpc unavailable")

    monkeypatch.setattr(eth, "send_raw_transaction", down)
    reply = fork.cancel()
    assert reply.status_code == 200 and reply.json()["status"] == "CANCEL_PENDING"
    monkeypatch.setattr(eth, "send_raw_transaction", original)
    fork.rpc("anvil_setNonce", fork.operator.address, "0x1")  # another transaction took nonce 0
    assert fork.worker.step()
    assert fork.row()["status"] == "OPEN" and not fork.cancelled()
    assert fork.trail() == ["OPEN", "CANCEL_PENDING", "OPEN"]
    assert len(fork.events("ORDER_CANCEL_FAILED")) == 1
    assert fork.cancel().json()["status"] == "CANCELLED" and fork.cancelled()


def test_cancel_is_recorded_before_broadcast_and_the_wait_holds_no_write_lock(fork, monkeypatch):
    eth = fork.w3.eth
    send, wait = eth.send_raw_transaction, eth.wait_for_transaction_receipt
    seen = {}

    def write_locked():
        probe = sqlite3.connect(fork.db_path, timeout=0.2)
        try:
            probe.execute("BEGIN IMMEDIATE")
            probe.rollback()
            return False
        except sqlite3.OperationalError:
            return True
        finally:
            probe.close()

    def spy_send(raw):
        raw = raw if isinstance(raw, bytes) else bytes.fromhex(raw[2:])
        row = fork.row()
        seen["sent"] = dict(status=row["status"], record=(row["settlement"] or {}).get("cancel"),
                            hash=Web3.to_hex(Web3.keccak(raw)))
        return send(raw)

    def spy_wait(tx, **kw):
        seen["locked"] = write_locked()
        return wait(tx, **kw)

    monkeypatch.setattr(eth, "send_raw_transaction", spy_send)
    monkeypatch.setattr(eth, "wait_for_transaction_receipt", spy_wait)
    reply = fork.cancel()
    assert reply.status_code == 200 and reply.json()["status"] == "CANCELLED"
    sent = seen["sent"]
    assert sent["status"] == "CANCEL_PENDING"
    assert sent["record"]["txHash"] == sent["hash"] and sent["record"]["nonce"] == 0
    assert seen["locked"] is False
