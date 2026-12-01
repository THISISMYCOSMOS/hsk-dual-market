"""Retail review fixes, round 2 (decisions 1-6). Every test fails on a515254 by assertion.

Decisions 1-4: on-chain cancel (plain local Anvil, the compiled Settlement, the real FORK-mode API,
store and ForkExecution). Decision 5: replay evidence signs. Decision 6: MOCK first approval."""

import json
import sqlite3
import time
from decimal import Decimal
from pathlib import Path

import pytest
from eth_account import Account
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_onchain_cancel import artifact, chain  # noqa: F401  (chain is a fixture)
from test_review_fixes_retail import fork, sign  # noqa: F401  (fork is a fixture)
from web3 import Web3

from backend.app.api.retail import replay_evidence
from backend.app.economics.bounds import CostBreakdown
from backend.app.economics.measured import first_approval_micro_usdt, settlement_micro_usdt
from backend.app.execution.settlement import abi_order
from backend.app.models import tables as db
from backend.app.orderbook.signatures import typed_data
from backend.app.quote_engine.market import MarketSnapshot, synthetic_snapshot
from backend.app.schemas.orders import Order

ROOT = Path(__file__).resolve().parents[2]
UNIT = 10**18


def operator_nonce(fork):
    return fork.w3.eth.get_transaction_count(fork.operator.address)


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


# ---- Decision 5: replay evidence signs ---------------------------------------------------------


def reversed_record(tmp_path, sides):
    """Sign-consistent but reversed table: routed worse than the DEX, negative gross."""
    record = json.loads((ROOT / "backend/fixtures/retail-replay.json").read_text())
    run = json.loads((ROOT / record["evidence"]).read_text())
    for side in sides:
        row = run[record["field"]][side]
        row["dexUSDT"], row["routedUSDT"] = row["routedUSDT"], row["dexUSDT"]
        gross = -int(row["grossImprovementUSDT"])
        row["grossImprovementUSDT"] = str(gross)
        row["netSavingUSDT"] = str(gross - int(row["approvalUSDT"]) - int(row["serviceFeeUSDT"]))
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(run))
    return record | {"evidence": str(path)}


def test_a_sign_consistent_reversed_replay_table_is_rejected(tmp_path):
    assert replay_evidence(reversed_record(tmp_path, ()))["seller"]["gross"] > 0
    for sides in (("seller",), ("buyer",), ("seller", "buyer")):
        with pytest.raises(ValueError, match="REPLAY_EVIDENCE_MISMATCH"):
            replay_evidence(reversed_record(tmp_path, sides))


# ---- Decision 6: MOCK first approval -----------------------------------------------------------


def test_mock_charges_each_wallets_first_approval_unless_the_allowance_is_reused():
    approval = first_approval_micro_usdt()
    assert approval > 0
    for route in ("DIRECT_MATCH", "HYBRID_MATCH", "MULTI_ORDER_MATCH", "PARTIAL_AND_KEEP"):
        assert synthetic_snapshot().costs("a", route, 2).approval == approval, route
        assert synthetic_snapshot(first_approval=False).costs("a", route, 2).approval == 0, route
    assert synthetic_snapshot().costs("a", "DEX_ONLY", 1).approval == 0  # no settlement contract


def test_mock_app_quote_carries_the_first_approval_of_both_wallets(app, actors):
    from conftest import sign as sign_order, terms

    api = TestClient(app)
    ids = []
    for order in (terms(actors[0], True, 1000, allowPartial=False), terms(actors[1], False, 1000, allowPartial=False)):
        reply = api.post("/orders", json=sign_order(actors[len(ids)], order).model_dump())
        assert reply.status_code == 200, reply.text
        ids.append(reply.json()["orderId"])
    comparison = api.post("/quotes", json={"orderId": ids[1]}).json()["comparison"]
    selected = comparison["selected"]
    assert selected["kind"] == "DIRECT_MATCH"
    approvals = [int(row["costs"]["approval"]) for row in selected["savings"]]
    assert approvals == [first_approval_micro_usdt()] * 2
    # Round-1 contract holds: a user's other cost is the fee only.
    for row in selected["savings"]:
        assert {k: int(v) for k, v in row["costs"].items() if int(v)} == {
            "approval": first_approval_micro_usdt(), "service": int(row["costs"]["service"])
        } or {k: int(v) for k, v in row["costs"].items() if int(v)} == {"approval": first_approval_micro_usdt()}
    db_ids = Decimal(selected["totalConservativeSavingUSDT"])
    assert db_ids > 0
