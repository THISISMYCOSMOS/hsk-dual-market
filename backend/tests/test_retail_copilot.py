import json

from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient

from backend.app.agent.copilot import ToolChunks
from backend.app.agent.copilot_market import MarketTools
from backend.app.agent.copilot_retail import explicit_draft
from backend.app.agent.copilot_sessions import ConversationRequest
from backend.app.api.main import create_app

from conftest import sign, terms


def send(client, text, **fields):
    response = client.post("/agent/chat/stream", json={"context": "retail", "text": text, **fields})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-ndjson")
    events = [json.loads(line) for line in response.iter_lines()]
    assert events[0]["type"] == "request_started" and events[-1]["type"] == "completed", events
    return events, events[-1]["reply"]


def test_model_chunks_reject_noticeable_scope_changes():
    tool = "get_price_impact"
    bound = {tool: {"side": "SELL", "quantities": ["1000", "10000"], "refresh": False}}
    capture = ToolChunks(bound)
    for name, argument in ((tool, '{"side":"SELL",'), ("", '"size":"10000"}')):
        capture.add({"message": {"tool_calls": [
            {"index": 0, "function": {"name": name, "arguments": argument}},
        ]}})
    assert capture.checked() == [tool]
    capture = ToolChunks(bound)
    capture.add({"message": {"tool_calls": [
        {"function": {"name": tool, "arguments": {"side": "BUY", "size": "99999"}}},
    ]}})
    try:
        capture.checked()
        assert False, "unbound input accepted"
    except ValueError as exc:
        assert str(exc) == "TOOL_NOT_AUTHORIZED"


def test_grounded_stream_combines_native_tools_and_keeps_invalid_text_out(tmp_path, monkeypatch):
    sent = []
    calls = []

    class FakeModel:
        model = "qwen3:1.7b"

        async def stream_native(self, messages, **kwargs):
            sent.append(messages)
            if kwargs.get("tools"):
                yield {"message": {"thinking": "never forwarded"}}
                yield {"message": {"tool_calls": [
                    {"function": {"index": 0, "name": "get_price_impact", "arguments": {"size": "1000"}}},
                ]}, "done": True, "prompt_eval_count": 15, "eval_count": 10}
            else:
                yield {"message": {"content": '{"insights": ["invented 99 USDT", '}}
                yield {"message": {"content": '"get_price_impact"]}'}, "done": True, "eval_count": 10}

    def fake_call(self, name, arguments):
        calls.append((name, arguments))
        return {"state": "AVAILABLE", "facts": {"Estimated receive": "80.152412 USDT"},
                "source": {"network": "HashKey Chain Mainnet", "chainId": 177, "block": "30933287", "status": "LIVE"}}

    monkeypatch.setattr(MarketTools, "call", fake_call)
    app = create_app("sqlite:///" + str(tmp_path / "data.db"), "MOCK", run_worker=False, copilot_model=FakeModel)
    with TestClient(app) as client:
        events, reply = send(client, "1,000 WHSK를 판매하면 얼마나 받을 수 있어?")
        assert [item["type"] for item in events] == [
            "request_started", "tool_started", "tool_completed", "structured_result",
            "source_metadata", "text_delta", "completed",
        ]
        assert events[1]["selectedBy"] == "model"
        assert calls[0][1]["quantities"] == ["1000"]
        assert reply["modelTools"] == ["get_price_impact"] and reply["llmCalls"] == 2
        assert reply["results"][0]["facts"]["Estimated receive"] == "80.152412 USDT"
        assert "invented" not in str(events) and "never forwarded" not in str(events)
        assert "80.152412" in str(sent[1])
        _, later = send(client, "그러면 수량을 5,000개로 바꾸면?", conversationId=reply["conversationId"])
        assert calls[-1][1]["side"] == "SELL" and calls[-1][1]["quantities"] == ["5000"]
        assert later["modelTools"] == []
        assert len(client.get("/agent/conversations/" + reply["conversationId"]).json()["messages"]) == 2
        assert TestClient(app).get("/agent/conversations/" + reply["conversationId"]).status_code == 404


def test_read_only_routes_apply_prior_dex_choice_and_protect_signed_orders(app):
    owner, maker = Account.create(), Account.create()
    form = {"side": "SELL", "amount": "1000", "price": "0.079", "fee": "0.1",
            "serviceFee": "0.1", "saving": "0.000001", "allowDex": True}
    order = sign(maker, terms(maker, sell=False, size=1000)).model_dump()
    with TestClient(app) as trader, TestClient(app) as another:
        receipt = trader.post("/orders", json=order)
        assert receipt.status_code == 200
        order_id = receipt.json()["orderId"]
        _, first = send(trader, "1,000 WHSK를 가장 효율적으로 팔고 싶어.", current=form)
        assert first["results"][0]["tool"] == "compare_execution_routes"
        assert first["results"][0]["source"]["status"] == "MOCK"
        assert [row[0] for row in first["results"][0]["table"]["rows"]] == ["DEX", "Direct", "Hybrid"]
        for phrase in ("DEX를 사용하지 않는다면?", "DEX 빼고"):
            events, later = send(trader, phrase, conversationId=first["conversationId"])
            assert events[1]["tool"] == "compare_execution_routes"
            assert later["simulation"]["quantities"] == ["1000"] and not later["simulation"]["allowDex"]
            assert later["results"][0]["facts"]["DEX enabled"] == "No"
        assert another.post("/orders", json=order).json()["orderId"] == order_id
        _, denied = send(another, "내 주문 상태", orderId=order_id)
        assert denied["needsWalletProof"] and not denied["facts"]
        _, own = send(trader, "내 주문 상태", orderId=order_id)
        assert own["facts"]["Remaining quantity (WHSK)"] == "1000"
        attempt = another.post("/agent/wallet/challenge", json={"walletAddress": maker.address}).json()["message"]
        wrong = owner.sign_message(encode_defunct(text=attempt)).signature
        assert another.post("/agent/wallet/verify", json={"walletAddress": maker.address, "signature": "0x" + wrong.hex()}).status_code == 401
        attempt = another.post("/agent/wallet/challenge", json={"walletAddress": maker.address}).json()["message"]
        proof = maker.sign_message(encode_defunct(text=attempt)).signature
        verified = another.post("/agent/wallet/verify", json={"walletAddress": maker.address, "signature": "0x" + proof.hex()})
        assert verified.status_code == 200
        _, now_owned = send(another, "내 주문 상태", orderId=order_id)
        assert now_owned["facts"]["Remaining quantity (WHSK)"] == "1000"
        assert len(trader.get("/orders").json()) == 1
        assert trader.get("/executions").json() == []


def test_combined_explicit_draft_does_not_grant_unspecified_permissions():
    request = ConversationRequest(context="retail", text="1,000 WHSK를 최소 0.08 USDT 이상에 팔도록 설정해 줘.")
    draft = explicit_draft(request)
    assert draft["proposals"] == {"amount": "1000", "side": "SELL", "price": "0.08"}


def test_stream_tool_validation_failure_ends_with_error_event(tmp_path):
    app = create_app(f"sqlite:///{tmp_path / 'orders.db'}", "MOCK", run_worker=False, copilot_model=lambda: None)
    form = {"side": "BUY", "price": "0.08", "fee": "0.1", "serviceFee": "0.1", "saving": "0", "allowDex": True}
    with TestClient(app) as client:
        response = client.post("/agent/chat/stream", json={
            "context": "retail", "current": form, "text": "Compare routes to buy 0.000001 WHSK",
        })
        assert response.status_code == 200
        events = [json.loads(line) for line in response.iter_lines()]
    assert events[0]["type"] == "request_started", events
    assert events[-1] == {"type": "error", "message": "INVALID_LIMIT_PRICE"}, events
