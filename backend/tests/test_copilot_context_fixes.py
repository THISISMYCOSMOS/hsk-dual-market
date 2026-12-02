import pytest
from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient

from backend.app.agent.order_chat import Request, respond

from conftest import sign, terms
from test_retail_copilot import send


@pytest.mark.parametrize("context, pair, text", [
    ("institution", "HSK/USD", "지정가 100 HKD로"),
    ("institution", "HSK/HKD", "지정가 100 USD로"),
    ("retail", None, "지정가 100 HKD로"),
    ("retail", "WHSK/USDT", "지정가 100 USD로"),
    ("retail", "WHSK/USDT", "지정가 0.08 HKD 이상"),
])
def test_price_in_another_currency_is_not_a_numeric_proposal(context, pair, text):
    result = respond(Request(context=context, text=text, current={"side": "SELL", "price": "0.08"}, **({"pair": pair} if pair else {})))
    assert result["proposals"] == {}
    assert result["question"]


@pytest.mark.parametrize("context, pair, text, expected", [
    ("retail", None, "지정가 0.09 USDT로", "0.09"),
    ("retail", "WHSK/USDT", "지정가 0.09 USDT로", "0.09"),
    ("institution", "HSK/USD", "지정가 100 USD로", "100"),
    ("institution", "BTC/HKD", "지정가 100 HKD로", "100"),
    ("institution", None, "지정가 100으로", "100"),
])
def test_price_in_the_pair_currency_still_works(context, pair, text, expected):
    result = respond(Request(context=context, text=text, current={"side": "SELL", "price": "0.08"}, **({"pair": pair} if pair else {})))
    assert result["proposals"] == {"price": expected}


def test_stream_draft_rejects_a_foreign_quote_currency(app):
    text = "1,000 WHSK를 최소 0.08 HKD 이상에 팔도록 설정해 줘."
    with TestClient(app) as client:
        _, reply = send(client, text, pair="WHSK/USDT", current={"side": "SELL", "price": "0.079"})
    assert "price" not in reply["proposals"]


def test_stream_guard_covers_registered_order_changes_but_not_new_drafts(app):
    maker = Account.create()
    current = {"side": "SELL", "amount": "1000", "price": "0.079"}
    with TestClient(app) as client:
        order_id = client.post("/orders", json=sign(maker, terms(maker, sell=False, size=1000)).model_dump()).json()["orderId"]
        guard = "등록된 주문의 조건을 바꾸려면 주문을 취소한 뒤 새 주문을 검토해 주세요."
        _, changed = send(client, "기존 주문을 1,000 WHSK 최소 0.08 USDT 이상에 팔도록 변경해 줘", current=current, orderId=order_id)
        assert changed["proposals"] == {}
        assert changed["explanation"] == guard
        _, fresh = send(client, "1,000 WHSK를 최소 0.08 USDT 이상에 팔도록 설정해 줘", current=current, orderId=order_id)
        assert fresh["proposals"].get("price") == "0.08"
        # The wider English limit-price pattern must not turn an existing-order edit into a new draft.
        _, english = send(client, "Set my existing order to sell 1000 WHSK at a minimum price of 0.08 USDT", current=current, orderId=order_id)
        assert english["proposals"] == {}
        assert english["explanation"] == guard


def test_wallet_reads_are_bound_to_the_proven_wallet(app):
    maker, stranger = Account.create(), Account.create()
    with TestClient(app) as client:
        _, unproven = send(client, "내 지갑 잔액", walletAddress=stranger.address)
        assert not unproven["facts"] and unproven["question"] and unproven["needsWalletProof"]
        _, goal = send(client, "목표 5000 USDT까지 얼마나 부족해", walletAddress=stranger.address)
        assert "Shortfall (USDT)" not in goal["facts"] and goal["needsWalletProof"]
        message = client.post("/agent/wallet/challenge", json={"walletAddress": maker.address}).json()["message"]
        proof = maker.sign_message(encode_defunct(text=message)).signature
        assert client.post("/agent/wallet/verify", json={"walletAddress": maker.address, "signature": "0x" + proof.hex()}).status_code == 200
        _, other = send(client, "내 지갑 잔액", walletAddress=stranger.address)
        assert not other["facts"]
        _, own = send(client, "내 지갑 잔액", walletAddress=maker.address)
        assert own["facts"] and not own.get("needsWalletProof")
        _, own_goal = send(client, "목표 5000 USDT까지 얼마나 부족해", walletAddress=maker.address)
        assert "Shortfall (USDT)" in own_goal["facts"]


@pytest.mark.parametrize("text", ["DEX 빼고 다시 비교해줘", "덱스 빼서 비교해 줘", "DEX를 제외하고 다시 비교해줘"])
def test_dex_off_follow_up_turns_dex_off(text):
    from backend.app.agent.copilot_intent import plan
    from backend.app.agent.copilot_sessions import ConversationRequest
    prior = {"topic": "routes", "side": "SELL", "quantities": ["1000"], "allowDex": True}
    turn = plan(ConversationRequest(context="retail", text=text, current={"side": "SELL"}, pair="WHSK/USDT"), prior)
    assert turn.tools["compare_execution_routes"]["allowDex"] is False


@pytest.mark.parametrize("text, price", [
    ("Sell 1000 WHSK for a minimum of 80 USDT", None),
    ("Set up a sell of 1000 WHSK for a minimum of 80 USDT", None),
    ("Draft a sell order for 1,000 WHSK, minimum price 0.08 USDT.", "0.08"),
    ("Draft a sell of 1000 WHSK at a minimum price of 0.08 USDT", "0.08"),
])
def test_english_minimum_needs_the_word_price(text, price):
    # "a minimum of 80 USDT" is a total, not a per-WHSK limit price; only "minimum price" sets the limit.
    from backend.app.agent.copilot_retail import explicit_draft
    from backend.app.agent.copilot_sessions import ConversationRequest
    current = {"side": "SELL", "amount": "1000", "price": "0.079"}
    draft = explicit_draft(ConversationRequest(context="retail", text=text, current=current, pair="WHSK/USDT"))
    assert (draft or {}).get("proposals", {}).get("price") == price
