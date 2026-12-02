import json
from backend.app.agent.order_chat import Request, respond


def test_korean_quantity_and_decimal_duration():
    assert respond(Request(context="retail", text="2만개로"))["proposals"] == {"amount": "20000"}
    result = respond(Request(context="retail", text="1.5시간으로"))
    assert result["proposals"] == {}
    assert result["question"]


def test_bad_model_numbers_are_not_proposed():
    def chat(messages, tools, timeout, **kwargs):
        data = {"changes": [{"field": "amount", "value": "2"}, {"field": "hours", "value": "5"}],
                "unsupported": False}
        return {"content": json.dumps(data)}, {"total_tokens": 10}
    result = respond(Request(context="retail", text="2만개 1.5시간"), chat)
    assert result["proposals"] == {}
    assert result["question"]


def test_model_cannot_apply_unsupported_fields():
    def chat(messages, tools, timeout, **kwargs):
        data = {"changes": [{"field": "allowPartial", "value": True}], "unsupported": False}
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
        draft = {"changes": [{"field": "amount", "value": "23"}], "unsupported": False}
        return {"content": json.dumps(draft)}, {"total_tokens": 41}

    request = Request(context="retail", text="주문 수량 쪽을 23이라고 기록해 주세요", current={"amount": "24", "token": "private"},
                      orderToken="A"*32)
    first = respond(request, chat)
    again = respond(request, chat)
    assert first["proposals"] == again["proposals"] == {"amount": "23"}
    assert first["llmCalls"] == 1 and first["tokens"] == 41 and again["llmCalls"] == 0
    messages, tools, settings = calls[0]
    assert len(calls) == 1 and len(messages) == 2 and tools == [] and settings["max_tokens"] == 120
    assert json.loads(messages[1]["content"]) == {"message": request.text, "context": "retail", "current": {"amount": "24"}}


def test_ollama_uses_loopback_and_native_limits(monkeypatch):
    import httpx
    from backend.app.agent.orchestrator import Chat, configured

    def post(self, url, timeout, json):
        assert self.trust_env is False
        assert url == "http://127.0.0.1:11434/api/chat"
        assert json["options"]["num_predict"] == 120
        assert json["options"]["num_ctx"] == 2048 and json["think"] is False
        assert "tools" not in json and json["format"] == {"type": "object"}
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"message": {"content": "{}"}, "prompt_eval_count": 10, "eval_count": 3})

    monkeypatch.setattr(httpx.Client, "post", post)
    _, usage = Chat("qwen3:1.7b", "http://127.0.0.1:11434")([], [], 2, max_tokens=120, schema={"type": "object"})
    assert usage["total_tokens"] == 13
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "unused-test-key")
    assert configured() is None
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("HSK_OLLAMA_URL", "http://example.com:11434")
    assert configured() is None
    monkeypatch.setenv("HSK_OLLAMA_URL", "http://127.0.0.1:11434")
    monkeypatch.setenv("HSK_CHAT_MODEL", "test:cloud")
    assert configured(kind="chat") is None
    monkeypatch.setenv("HSK_TRADE_MODEL", "qwen3:1.7b")
    monkeypatch.setenv("HSK_CHAT_MODEL", "qwen2.5:3b")
    assert configured().model != configured(kind="chat").model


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



def test_order_chat_wallet_goal_and_monitor_facts():
    result = respond(Request(context="retail", text="지갑 잔액 알려줘"),
                     wallet=lambda _: {"WHSK balance": "4"})
    assert result["facts"] == {"WHSK balance": "4"} and result["llmCalls"] == 0
    def funding(request, target):
        assert target == 123456789
        return {"explanation": "ledger", "facts": {"Shortfall (USDT)": "23.456789"}}
    result = respond(Request(context="retail", text="목표 123.456789 USDT까지 얼마 남았어?"), funding=funding)
    assert result["facts"] == {"Target (USDT)": "123.456789", "Shortfall (USDT)": "23.456789"}
    result = respond(Request(context="retail", text="언제 체결돼?"),
                     lookup=lambda _: {"status": "OPEN", "matchingMs": 17})
    assert result["facts"]["Last matching scan"] == "17 ms"


def test_monitor_blocks_unapproved_model_actions_and_skips_pending_calls():
    from backend.app.agent.monitor import suggestion
    calls = []
    def predict(*args, **kwargs):
        calls.append(kwargs)
        return {"content": '{"action":"SUBMIT"}'}, {"total_tokens": 12}
    assert suggestion({"status": "PENDING_CONFIRMATION"}, predict) == ("CHECK_RECEIPT", 0, 0)
    assert suggestion({"status": "OPEN", "reason": "COST_BOUND_UNKNOWN"}, predict) == ("CHECK_QUOTE", 1, 12)
    assert calls[0]["max_tokens"] == 24 and "SUBMIT" not in str(calls[0]["schema"])



def test_safe_polite_phrasing_uses_validated_rules():
    from scripts.demo.local_ai_bench import CASES
    for text, expected in CASES:
        result = respond(Request(context="retail", text=text, current={"side": "SELL", "allowPartial": False}))
        assert result["proposals"] == expected
        assert result["llmCalls"] == 0
    assert respond(Request(context="retail", text="지정가를 0.03만큼 높여 줘"), use_model=False)["proposals"] == {}


def test_follow_up_uses_only_the_previous_topic_and_current_order_facts():
    def funding(_, target):
        return {"explanation": "Funding balance checked", "facts": {"Shortfall (USDT)": str(target // 10**6)}}

    ask = lambda text, followup=None: respond(
        Request(context="retail", current={"amount": "1000"}, text=text, continuation=followup),
        funding=funding, use_model=False,
    )
    prompt = ask("목표까지 얼마나 필요해?")
    assert prompt["continuation"] == {"topic": "goal", "target": None}
    goal = ask("1,200 USDT", prompt["continuation"])
    assert goal["facts"]["Target (USDT)"] == "1200"
    assert ask("그럼 지금은?", goal["continuation"])["facts"] == goal["facts"]
    assert ask("2 WHSK", goal["continuation"])["facts"] == {}
    assert ask("1,2 USDT", goal["continuation"])["facts"] == {}

    draft = ask("수량을 951개로")
    assert draft["continuation"] == {"topic": "draft", "field": "amount"}
    changed = ask("그럼 931로", draft["continuation"])
    assert changed["proposals"] == {"amount": "931"}
    assert changed["comparison"]["amount"]["relation"] == "conflict"
    assert ask("그럼 931로")["proposals"] == {}
