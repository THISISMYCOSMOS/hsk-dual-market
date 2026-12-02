import json
from backend.app.agent.order_chat import Request, respond


def test_korean_quantity_and_decimal_duration():
    assert respond(Request(context="retail", text="2만개로"))["proposals"] == {"amount": "20000"}
    result = respond(Request(context="retail", text="1.5시간으로"))
    assert result["proposals"] == {}
    assert result["question"]


def test_bad_model_numbers_are_not_proposed():
    def chat(messages, tools, timeout, **kwargs):
        data = dict(amount="2", hours="5", price=None, side=None, allowPartial=None, allowDex=None,
                    fee=None, serviceFee=None, saving=None, allowAutoExecution=None, priceRelation=None, question=None, unsupported=None)
        return {"content": json.dumps(data)}, {"total_tokens": 10}
    result = respond(Request(context="retail", text="2만개 1.5시간"), chat)
    assert result["proposals"] == {}
    assert result["question"]


def test_model_cannot_apply_unsupported_fields():
    def chat(messages, tools, timeout, **kwargs):
        data = dict(amount=None, hours=None, price=None, side=None, allowPartial=True, allowDex=None,
                    fee=None, serviceFee=None, saving=None, allowAutoExecution=None, priceRelation=None, question=None, unsupported=None)
        return {"content": json.dumps(data)}, {}
    result = respond(Request(context="institution", text="부분 체결 허용"), chat)
    assert result["proposals"] == {}
    assert result["unsupported"]


def test_complete_rules_skip_model_and_return_conflicts():
    def unexpected(*args, **kwargs):
        raise AssertionError("rules should handle this message")

    draft = respond(Request(context="retail", text="부분 체결 안 돼, 수수료 0.02까지만",
                            current={"allowPartial": True, "serviceFee": "0.05"}), unexpected)
    assert draft["llmCalls"] == 0
    assert draft["proposals"] == {"allowPartial": False, "serviceFee": "0.02"}
    assert set((d["relation"], d["effect"]) for d in draft["comparison"].values()) == {("conflict", "strengthen")}
    loosened = respond(Request(context="institution", text="지정가를 99로", current={"side": "SELL", "price": "100"}))
    assert loosened["comparison"]["price"] == {"relation": "conflict", "effect": "weaken"}


def test_reason_and_ambiguous_or_unsupported_requests_have_no_draft():
    reason = respond(Request(context="retail", text="왜 999개가 미체결이야?"),
                     lookup=lambda request: {"status": "OPEN", "reason": "FEE_CAP_OR_COST_LIMIT"})
    assert "수수료" in reason["explanation"] and "999" not in reason["explanation"]
    assert reason["llmCalls"] == 0 and not reason["proposals"]
    unclear = respond(Request(context="retail", text="수수료 비싸면 기다려"))
    assert unclear["question"] and not unclear["proposals"]
    unsupported = respond(Request(context="retail", text="수량 2000개, 위험 성향을 높여"))
    assert unsupported["unsupported"] and not unsupported["proposals"]


def test_model_cache_and_compact_input_only():
    calls = []

    def chat(messages, tools, timeout, **settings):
        calls.append((messages, tools, settings))
        from backend.app.agent.order_chat import Draft
        draft = dict.fromkeys(Draft.model_fields)
        draft["amount"] = "23"
        return {"content": json.dumps(draft)}, {"total_tokens": 41}

    request = Request(context="retail", text="주문 수량을 23으로 둬 주세요", current={"amount": "24", "token": "private"},
                      orderToken="A"*32)
    first = respond(request, chat)
    again = respond(request, chat)
    assert first["proposals"] == again["proposals"] == {"amount": "23"}
    assert first["llmCalls"] == 1 and first["tokens"] == 41 and again["llmCalls"] == 0
    messages, tools, settings = calls[0]
    assert len(calls) == 1 and len(messages) == 2 and tools == [] and settings["max_tokens"] == 120
    assert json.loads(messages[1]["content"]) == {"message": request.text, "context": "retail", "current": {"amount": "24"}}


def test_openai_chat_without_tools_uses_completion_token_limit(monkeypatch):
    import httpx
    from backend.app.agent.orchestrator import Chat

    def post(url, headers, timeout, json):
        assert url == "https://api.openai.com/v1/chat/completions"
        assert json["max_completion_tokens"] == 120
        assert "tools" not in json and "max_tokens" not in json
        assert json["response_format"]["json_schema"]["strict"] is True
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices": [{"message": {"content": "{}"}}]})

    monkeypatch.setattr(httpx, "post", post)
    Chat("model", "test")([], [], 2, max_tokens=120, schema={"type": "object"})


def test_draft_blocks_incompatible_direction_fees_and_changes_to_existing_orders():
    cases = (
        Request(context="retail", text="0.08 USDT 이하", current={"side": "SELL"}),
        Request(context="retail", text="최대 비용 0.02 이상"),
        Request(context="retail", text="최소 절감액 0.02 이하"),
        Request(context="retail", text="매수로", current={"side": "SELL", "price": "0.08"}),
        Request(context="institution", text="기존 주문 831개로", orderToken="A"*32),
    )
    for request in cases:
        result = respond(request)
        assert not result["proposals"] and result["llmCalls"] == 0
        assert result["question"] or result["unsupported"] or result["explanation"]
