"""Recorded on-chain executor cancel under failure (R2).

Plain local Anvil, the compiled Settlement, the real FORK-mode API, store and ForkExecution.
Orders carry a signed maxServiceFee: main treats an absent cap as 0."""

import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from eth_account import Account
from eth_account.messages import encode_typed_data
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_onchain_cancel import artifact, chain, deploy  # noqa: F401  (chain is a fixture)
from web3 import Web3

from backend.app.api.main import create_app
from backend.app.economics.bounds import CostBreakdown
from backend.app.economics.measured import settlement_micro_usdt
from backend.app.execution.fork import ForkExecution
from backend.app.execution.journal import Journal
from backend.app.execution.settlement import abi_order
from backend.app.models import tables as db
from backend.app.orderbook.signatures import typed_data
from backend.app.quote_engine.market import MarketSnapshot, synthetic_snapshot
from backend.app.schemas.orders import Order, register_pair

ROOT = Path(__file__).resolve().parents[2]
UNIT = 10**18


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
                  allowFallback=False, priority="SAVINGS", maxCost="100000", maxServiceFee="100000", minSaving="1")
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


def reject_cancel(fork, index=0):
    """The node refuses the raw cancel transaction: the operator cannot pay its gas."""
    fork.rpc("anvil_setBalance", fork.operator.address, "0x0")
    reply = fork.cancel(index)
    fork.rpc("anvil_setBalance", fork.operator.address, hex(10**20))
    return reply


def hold_cancels_in_the_mempool(fork, monkeypatch):
    """The next cancel is accepted by the node but not mined; the receipt wait gives up quickly."""
    eth = fork.w3.eth
    original = eth.wait_for_transaction_receipt
    monkeypatch.setattr(eth, "wait_for_transaction_receipt", lambda tx, timeout=120, **kw: original(tx, timeout=0.3))
    fork.rpc("evm_setAutomine", False)


# ---- Decision 1: stale cancel outcomes ---------------------------------------------------------


def test_a_late_outcome_of_an_older_cancel_record_is_ignored(fork, monkeypatch):
    reply = reject_cancel(fork)
    assert reply.status_code == 409 and reply.json()["detail"] == "ONCHAIN_CANCEL_REJECTED"
    first = fork.row()
    assert first["status"] == "CANCEL_FAILED"
    r1 = first["settlement"]["cancel"]
    # Another transaction takes nonce 0; the user cancels again and the second record stays pending.
    fork.rpc("anvil_setNonce", fork.operator.address, "0x1")
    hold_cancels_in_the_mempool(fork, monkeypatch)
    reply = fork.cancel()
    assert reply.status_code == 200 and reply.json()["status"] == "CANCEL_PENDING"
    second = fork.row()
    r2 = second["settlement"]["cancel"]
    assert r2["nonce"] == 1 and r2["txHash"] != r1["txHash"]
    trail = fork.trail()
    # R1's outcome arrives late (its poll started before R2 was recorded): nothing may change.
    for outcome in ("FAILED", "REJECTED", "CANCELLED"):
        assert fork.store.settle_cancel(first, (outcome, r1["txHash"])) is None
        row = fork.row()
        assert row["status"] == "CANCEL_PENDING" and row["settlement"]["cancel"] == r2
        assert fork.trail() == trail
    assert fork.events("ORDER_CANCEL_FAILED") == [] and fork.events("ORDER_CANCELLED") == []


# ---- Decision 2: a cancel that cannot land must not block other orders -------------------------


def test_a_rejected_cancel_is_cancel_failed_and_releases_the_nonce_guard(fork):
    reply = reject_cancel(fork)
    assert reply.status_code == 409 and reply.json()["detail"] == "ONCHAIN_CANCEL_REJECTED"
    row = fork.row()
    r1 = row["settlement"]["cancel"]
    assert row["status"] == "CANCEL_FAILED"  # visible, record kept
    assert r1["nonce"] == 0 and r1["txHash"].startswith("0x") and not r1.get("sent")
    assert fork.trail() == ["OPEN", "CANCEL_PENDING", "CANCEL_FAILED"]
    assert fork.api.get("/orders/" + fork.ids[0]).json()["status"] == "CANCEL_FAILED"
    assert not fork.cancelled() and operator_nonce(fork) == 0
    # Out of the book and not settleable.
    assert [o["orderId"] for o in fork.api.get("/orderbook").json()] == [fork.ids[1]]
    # A polling pass neither rebroadcasts nor reopens it while the nonce is unspent.
    fork.worker.step()
    assert fork.row()["status"] == "CANCEL_FAILED" and operator_nonce(fork) == 0
    # The global guard is released: another order's cancel goes through (it takes nonce 0).
    other = fork.cancel(1)
    assert other.status_code == 200 and other.json()["status"] == "CANCELLED"
    assert operator_nonce(fork) == 1
    # The user may cancel again: a new record (nonce 1).
    again = fork.cancel()
    assert again.status_code == 200 and again.json()["status"] == "CANCELLED"
    r2 = fork.row()["settlement"]["cancel"]
    assert r2["nonce"] == 1 and r2["txHash"] != r1["txHash"] and fork.cancelled()
    assert fork.trail() == ["OPEN", "CANCEL_PENDING", "CANCEL_FAILED", "CANCEL_PENDING", "CANCELLED"]


def test_another_order_settles_after_a_rejected_cancel_and_reconcile_reopens_the_old_one(fork):
    w3 = fork.w3
    assert reject_cancel(fork).json()["detail"] == "ONCHAIN_CANCEL_REJECTED"
    assert fork.row()["status"] == "CANCEL_FAILED"
    # A new seller meets the resting buyer: planned and settled although a rejected cancel exists.
    whsk_address = fork.contract.functions.whsk().call()
    whsk = w3.eth.contract(address=whsk_address, abi=artifact("Settlement.t", "Token")["abi"])
    seller = Account.create()
    whsk.functions.mint(seller.address, 1000 * UNIT).transact({"from": w3.eth.accounts[0]})
    fork.rpc("anvil_setBalance", seller.address, hex(10**18))
    fork.rpc("anvil_impersonateAccount", seller.address)
    whsk.functions.approve(fork.contract.address, 1000 * UNIT).transact({"from": seller.address})
    template = fork.orders[0]
    order = Order(**(template.model_dump() | dict(maker=seller.address, nonce="7")))
    reply = fork.api.post("/orders", json=dict(
        order=order.model_dump(), signature=sign(seller, typed_data(order)),
        settlementSignature=sign(seller, fork.service.typed(order)),
    ))
    assert reply.status_code == 200, reply.text
    # Quotes of the chain's own MockDex (99 / 101 USDT per 1000 WHSK) pinned to the head, as a plan requires.
    def head_market():
        head = w3.eth.get_block("latest")
        return MarketSnapshot(
            Web3.to_hex(head.hash), head.number, "FORK_SIMULATION",
            lambda sell, qty: qty * 99 // 10**15 if sell else qty * 101 // 10**15,
            lambda *_: CostBreakdown(0, 0, 0, 0, 0, 0, 0, 0, 0),
            paid_direct_cost=settlement_micro_usdt(),
        )

    fork.worker.market = head_market
    for _ in range(40):
        fork.worker.step()
        if fork.api.get("/orders/" + fork.ids[1]).json()["status"] == "FILLED":
            break
        time.sleep(0.1)
    assert fork.api.get("/orders/" + fork.ids[1]).json()["status"] == "FILLED"
    assert operator_nonce(fork) == 1  # the settlement spent the nonce the rejected cancel recorded
    # Now the old cancel can never land: the next poll reopens the order.
    for _ in range(5):
        fork.worker.step()
        if fork.row()["status"] != "CANCEL_FAILED":
            break
    row = fork.row()
    assert row["status"] == "OPEN" and "cancel" not in row["settlement"]
    assert fork.trail() == ["OPEN", "CANCEL_PENDING", "CANCEL_FAILED", "OPEN"]
    assert len(fork.events("ORDER_CANCEL_FAILED")) == 1 and not fork.cancelled()


# ---- Decision 3: reconcile reads isOrderCancelled whatever the receipt status ------------------


def cancel_on_chain_by_the_owner(fork, index=0):
    maker = fork.owners[index].address
    body = fork.row(index)["settlement"]["body"]
    fork.contract.functions.cancelOrder(abi_order(fork.contract, body)).transact({"from": maker})


def test_a_reverted_operator_cancel_still_cancels_when_the_order_is_cancelled_on_chain(fork, monkeypatch):
    eth = fork.w3.eth
    original, code = eth.send_raw_transaction, eth.get_code(fork.contract.address)

    def revert_then_cancel_as_owner(raw):
        fork.rpc("anvil_setCode", fork.contract.address, "0x60006000fd")  # the operator's cancel reverts
        sent = original(raw)
        eth.wait_for_transaction_receipt(sent, timeout=5)
        fork.rpc("anvil_setCode", fork.contract.address, Web3.to_hex(code))
        cancel_on_chain_by_the_owner(fork)  # the owner cancelled the order on-chain meanwhile
        return sent

    monkeypatch.setattr(eth, "send_raw_transaction", revert_then_cancel_as_owner)
    reply = fork.cancel()
    record = fork.row()["settlement"]["cancel"]
    assert eth.get_transaction_receipt(record["txHash"]).status == 0
    assert fork.cancelled()
    assert reply.status_code == 200 and reply.json()["status"] == "CANCELLED"
    assert fork.trail() == ["OPEN", "CANCEL_PENDING", "CANCELLED"]
    assert [e["onchainCancelTx"] for e in fork.events("ORDER_CANCELLED")] == [record["txHash"]]


def test_reconcile_cancels_a_pending_order_that_is_cancelled_on_chain(fork, monkeypatch):
    hold_cancels_in_the_mempool(fork, monkeypatch)
    assert fork.cancel().json()["status"] == "CANCEL_PENDING"
    code = fork.w3.eth.get_code(fork.contract.address)
    fork.rpc("anvil_setCode", fork.contract.address, "0x60006000fd")
    fork.rpc("evm_mine")  # the operator's cancel mines with status 0
    fork.rpc("anvil_setCode", fork.contract.address, Web3.to_hex(code))
    record = fork.row()["settlement"]["cancel"]
    assert fork.w3.eth.get_transaction_receipt(record["txHash"]).status == 0
    fork.rpc("evm_setAutomine", True)
    cancel_on_chain_by_the_owner(fork)
    assert fork.cancelled() and fork.row()["status"] == "CANCEL_PENDING"
    assert fork.worker.step()
    assert fork.row()["status"] == "CANCELLED"
    assert fork.trail() == ["OPEN", "CANCEL_PENDING", "CANCELLED"]


# ---- Decision 4: chain reads happen before the write transaction -------------------------------


def test_begin_cancel_reads_the_chain_before_the_write_transaction(fork, monkeypatch):
    eth = fork.w3.eth
    call, count = eth.call, eth.get_transaction_count
    seen = []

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

    def spy_call(*args, **kw):
        seen.append(("eth_call", write_locked()))
        return call(*args, **kw)

    def spy_count(address, block="latest"):
        seen.append(("count:" + str(block), write_locked()))
        return count(address, block)

    monkeypatch.setattr(eth, "call", spy_call)
    monkeypatch.setattr(eth, "get_transaction_count", spy_count)
    reply = fork.cancel()
    assert reply.status_code == 200 and reply.json()["status"] == "CANCELLED"
    kinds = [kind for kind, _ in seen]
    # orderHash, isOrderCancelled and the pending nonce were all read, none under the write lock.
    assert kinds.count("eth_call") >= 2 and "count:pending" in kinds
    assert [kind for kind, locked in seen if locked] == []
