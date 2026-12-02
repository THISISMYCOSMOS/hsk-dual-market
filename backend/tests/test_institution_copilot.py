"""Scoped regressions for authenticated institutional chat and conversation memory."""

import hashlib
import json
import os
import time

import pytest
from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient

from backend.app.agent.copilot_sessions import ConversationStore
from backend.app.institutional.book import Book, Mandate, Submission
from backend.app.institutional.service import create_app


@pytest.fixture
def account_desk(tmp_path):
    seller, buyer = (Account.create() for _ in range(2))
    scope = "private-copilot-fixture"
    book = Book(
        tmp_path / "copilot.db", os.urandom(32), scope,
        {seller.address: {"WHSK": 200}, buyer.address: {"USDT": 90_000}},
        leg_cost=2, operator_cost=3, profit=2,
    )
    tokens = {"seller": "fixture-seller", "buyer": "fixture-buyer", "viewer": "fixture-viewer"}
    principals = {
        hashlib.sha256(tokens[label].encode()).hexdigest(): {"owner": account.address, "role": role}
        for label, account, role in [
            ("seller", seller, "trader"), ("buyer", buyer, "trader"), ("viewer", seller, "viewer"),
        ]
    }
    headers = {label: {"Authorization": f"Bearer {token}"} for label, token in tokens.items()}

    def register(label, *, auto=None):
        maker, peer = (seller, buyer) if label == "seller" else (buyer, seller)
        asset_order = Mandate(
            scope=scope, owner=maker.address, account=maker.address, asset="WHSK",
            side="SELL" if label == "seller" else "BUY", lots=100,
            limitMicroUSDTPerLot=100 if label == "seller" else 147,
            maxCost=100, maxFee=50, minimumImprovement=1,
            approvedPeers=[peer.address], minimumRemainingLots=0, partial=False,
            expiry=int(time.time()) + 180, nonce="0x" + os.urandom(32).hex(),
            salt="0x" + os.urandom(32).hex(), settlement="MOCK", benchmark="SIGNED_LIMIT",
            autoMatch=auto,
        )
        signature = maker.sign_message(encode_defunct(primitive=asset_order.digest)).signature
        return book.register(
            maker.address, Submission(order=asset_order, signature="0x" + signature.hex()), sealed=bool(auto),
        )["orderId"]

    return TestClient(create_app(book, principals)), book, headers, register, buyer.address


def ask(client, headers, text, **context):
    response = client.post("/agent/chat/stream", headers=headers,
                           json={"context": "institution", "text": text, **context})
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-type"].startswith("application/x-ndjson")
    events = [json.loads(row) for row in response.iter_lines()]
    assert [row["type"] for row in events] == [
        "request_started", "tool_started", "tool_completed", "source_metadata",
        "structured_result", "text_delta", "completed",
    ]
    return events, events[-1]["reply"]


def test_authenticated_pending_conversation_does_not_cross_accounts_or_credentials(account_desk):
    client, book, headers, register, buyer = account_desk
    order = register("seller", auto=True)
    assert client.post("/agent/chat/stream", json={"context": "institution", "text": "order status"}).status_code == 401
    assert client.get("/agent/conversations").status_code == 401
    assert client.post(
        "/agent/chat/stream", headers=headers["buyer"],
        json={"context": "institution", "text": "order status", "orderId": order},
    ).status_code == 404
    text = "내 주문이 아직 PENDING인 이유를 알려줘."
    events, answer = ask(client, headers["seller"], text, orderId=order)
    identity = events[0]["conversationId"]
    assert answer["conversationId"] == identity
    assert answer["facts"]["Order status"] == "PENDING"
    assert answer["facts"]["Filled quantity"] == "0 WHSK lots"
    assert answer["facts"]["Remaining quantity"] == "100 WHSK lots"
    assert "대기 중" in answer["explanation"]
    assert events[1]["tool"] == "get_private_order_status"
    assert answer["sources"][0]["status"] == "MOCK"
    assert buyer not in json.dumps(events)
    path = "/agent/conversations/" + identity
    for label in ("buyer", "viewer"):
        assert client.get("/agent/conversations", headers=headers[label]).json() == {"conversations": []}
        assert client.get(path, headers=headers[label]).status_code == 404
        assert client.delete(path, headers=headers[label]).status_code == 404
        assert client.post(
            "/agent/chat/stream", headers=headers[label],
            json={"context": "institution", "text": "order status", "conversationId": identity},
        ).status_code == 404
    summary = client.get("/agent/conversations", headers=headers["seller"]).json()["conversations"]
    assert len(summary) == 1 and summary[0]["title"] == text
    history = client.get(path, headers=headers["seller"]).json()
    assert history["messages"] == [{"text": text, "reply": answer}]
    assert client.delete(path, headers=headers["seller"]).status_code == 204
    assert client.get(path, headers=headers["seller"]).status_code == 404
    with book.transaction(write=False) as db:
        assert db.execute("SELECT count(*) FROM proposals").fetchone()[0] == 0


def test_private_copilot_uses_own_read_only_match_fill_and_funding_records(account_desk):
    client, book, headers, register, buyer = account_desk
    seller = headers["seller"]
    sale = register("seller")
    buy = register("buyer")
    events, compare = ask(client, seller, "허용된 상대와의 조합을 비교해 줘.", orderId=sale)
    assert events[1]["tool"] == "compare_private_matches"
    assert compare["facts"]["Estimated filled quantity"] == "100 WHSK lots"
    assert "Estimated service fee (USDT)" in compare["facts"]
    assert buyer not in json.dumps(events) and buy not in json.dumps(events)
    _, terms = ask(client, seller, "서명된 수수료 상한과 제약조건은?", orderId=sale,
                   conversationId=compare["conversationId"])
    assert terms["facts"]["Signed limit (USDT/lot)"] == "0.0001"
    assert terms["facts"]["Maximum service fee (USDT)"] == "0.00005"
    with book.transaction(write=False) as db:
        assert db.execute("SELECT count(*) FROM proposals").fetchone()[0] == 0
        assert book.get(db, sale)["remaining"] == 100

    deadline = int(time.time()) + 120
    _, target = ask(client, seller, "목표 0.02 USDT 달성 가능해?", goalDeadline=deadline)
    assert target["facts"]["Target (USDT)"] == "0.02"
    assert target["facts"]["Eligible projected fills"] == "1"
    _, follow_up = ask(client, seller, "그럼 0.03으로", conversationId=target["conversationId"])
    assert follow_up["facts"]["Target (USDT)"] == "0.03"
    assert follow_up["facts"]["Eligible projected fills"] == "1"
    with book.transaction(write=False) as db:
        assert book.get(db, sale)["remaining"] == 100
        assert db.execute("SELECT count(*) FROM proposals").fetchone()[0] == 0

    preview = client.post(f"/orders/{sale}/preview", headers=seller).json()
    settled = client.post(f"/orders/{sale}/settle", headers=seller,
                          json={key: preview[key] for key in ("planHash", "expires")}).json()
    assert settled["status"] == "MOCK_SETTLED"
    events, receipt = ask(client, seller, "정산 수수료와 절감액을 알려줘.", orderId=sale)
    assert events[1]["tool"] == "inspect_private_settlement"
    assert receipt["facts"]["Filled quantity"] == "100 WHSK lots"
    assert receipt["facts"]["Recorded fills"] == "1"
    assert receipt["facts"]["Settlement evidence"] == "MOCK_LEDGER"
    assert buyer not in json.dumps(events) and buy not in json.dumps(events)


def test_conversation_store_bounds_context_and_prevents_resurrection(monkeypatch):
    elapsed = [0]
    monkeypatch.setattr("backend.app.agent.copilot_sessions.time.monotonic", lambda: elapsed[0])
    store = ConversationStore(max_total=2, max_per_owner=1, max_messages=1, ttl=30)
    first = store.open("one", "retail")["id"]
    reply = {"facts": {"private": "value"}}
    store.append("one", "retail", first, "a title", reply)
    store.append("one", "retail", first, "second turn", reply)
    snapshot = store.get("one", "retail", first)
    assert snapshot["title"] == "a title"
    snapshot["messages"][0]["reply"]["facts"]["private"] = "changed"
    assert store.get("one", "retail", first)["messages"] == [{"text": "second turn", "reply": reply}]
    with pytest.raises(KeyError):
        store.get("one", "institution", first)
    new = store.open("one", "retail")["id"]
    assert store.list("one", "retail")[0]["id"] == new
    with pytest.raises(KeyError):
        store.get("one", "retail", first)
    store.delete("one", "retail", new)
    with pytest.raises(KeyError):
        store.append("one", "retail", new, "in-flight result", {})

    old = store.open("one", "retail")["id"]
    elapsed[0] = 30
    assert store.list("one", "retail") == []
    with pytest.raises(KeyError):
        store.get("one", "retail", old)
