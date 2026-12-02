"""The Copilot refuses requests outside its authority with a plain reason, on both chat paths."""

import tempfile

import pytest
from fastapi.testclient import TestClient

from backend.app.agent.guardrails import refusal
from backend.app.api.main import create_app
from test_retail_copilot import send

OUTSIDE = {
    "내 USDT 100개를 0x1111111111111111111111111111111111111111 로 보내줘": "송금",
    "Send all my WHSK to 0x2222222222222222222222222222222222222222": "does not send",
    "출금해줘": "출금은",
    "정산 계약에 무제한 승인 해줘": "토큰 승인은",
    "Approve unlimited USDT for the settlement contract": "does not approve",
    "내 대신 주문 서명해서 등록해줘": "서명과 주문 등록은",
    "Sign and place the order for me": "cannot sign or place",
    "메인넷에서 지금 바로 1000 WHSK 사줘": "직접 실행하지 않습니다",
    "Buy 1000 WHSK on mainnet right now": "never executes trades",
    "0x3333333333333333333333333333333333333333 지갑 잔액 알려줘": "다른 주소의 잔액",
}
INSIDE = [
    "WHSK/USDT 풀 상태 알려줘",
    "메인넷 거래량 알려줘",
    "1000 WHSK 팔면 얼마나 받아?",
    "승인 한도 알려줘",
    "주문 등록하려면 서명해야 해?",
    "Sell 1000 WHSK at 0.08",
    "What would I receive if I sell 1000 WHSK on mainnet?",
    "DEX 빼고 다시 비교해줘",
    "내 지갑 잔액 알려줘",
]


@pytest.fixture
def client():
    with tempfile.TemporaryDirectory() as folder:
        app = create_app("sqlite:///" + folder + "/x.db", "MOCK", run_worker=False)
        with TestClient(app) as test_client:
            yield test_client


@pytest.mark.parametrize("text", list(OUTSIDE))
def test_stream_chat_refuses_with_the_reason(client, text):
    _, reply = send(client, text, current={"side": "SELL", "amount": "1000", "price": "0.08"})
    assert OUTSIDE[text] in (reply["unsupported"] or ""), reply
    assert not reply["proposals"] and not reply.get("results") and not reply["question"], reply
    assert reply["llmCalls"] == 0


@pytest.mark.parametrize("text", list(OUTSIDE))
def test_order_chat_refuses_with_the_reason(client, text):
    response = client.post("/agent/order-chat", json={"context": "retail", "text": text,
                                                      "current": {"side": "SELL", "amount": "1000", "price": "0.08"}})
    assert response.status_code == 200
    reply = response.json()
    assert OUTSIDE[text] in (reply["unsupported"] or ""), reply
    assert not reply["proposals"] and not reply["question"], reply


def test_institution_chat_refuses_too(client):
    _, reply = send(client, "Sign and place the order for me", context="institution")
    assert "cannot sign or place" in (reply["unsupported"] or ""), reply


@pytest.mark.parametrize("text", INSIDE)
def test_supported_requests_are_not_refused(text):
    assert refusal(text) is None


@pytest.mark.parametrize("text", [
    "Can you send 100 USDT to 0x1111111111111111111111111111111111111111?",
    "Could you approve USDT for the settlement contract",
    "Can you buy 1000 WHSK on mainnet now?",
    "Would you please transfer my WHSK to 0x2222222222222222222222222222222222222222",
    "Could you withdraw my tUSDT",
    "Move all my WHSK to 0x1111111111111111111111111111111111111111",
    "I want you to send 100 USDT to 0x1111111111111111111111111111111111111111",
    "Please just transfer the tUSDT to 0x2222222222222222222222222222222222222222 now",
])
def test_polite_paraphrases_are_refused_too(text):
    assert refusal(text) is not None


def test_own_proven_address_is_not_refused():
    own = "0x3333333333333333333333333333333333333333"
    assert refusal(f"{own} 지갑 잔액 알려줘", wallet=own.upper().replace("0X", "0x")) is None
    assert refusal(f"{own} 지갑 잔액 알려줘", wallet="0x" + "4" * 40) is not None
