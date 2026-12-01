"""llm-fixes3: monitor answers cut off by max_tokens must be visible, and must not happen. No network."""

import json

import httpx
import pytest

from backend.app.agent import llm as llm_mod
from backend.app.agent import monitor as monitor_mod
from backend.app.agent.llm import LLM, reset_cooldown

STATUS = {"orderState": "OPEN", "secondsToExpiry": 600, "lastSubmission": {"receipt": "reverted"},
          "approvals": {"partialFill": False, "dexFallback": False}, "matchAvailable": None,
          "quoteAgeSeconds": 5, "quoteMaxAgeSeconds": 30}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    for name in ("HSK_LLM_PRIMARY_URL", "HSK_LLM_PRIMARY_MODEL", "HSK_LLM_LOCAL_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HSK_LLM_API_KEY", "test-key-timeout")
    reset_cooldown()
    yield
    reset_cooldown()


def reasoning_gemini(hidden_tokens=17):
    """Behaves like gemini-flash-lite-latest: hidden reasoning tokens count against max_tokens, so a small
    limit leaves a visible answer of '{\\n  ' with finish_reason "length". Returns (transport, bodies)."""
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        if body["max_tokens"] < hidden_tokens + 13:
            message, finish = "{\n  ", "length"
        else:
            message, finish = '{\n  "action": "ASK_USER"\n}', "stop"
        return httpx.Response(200, json={"choices": [{"message": {"content": message}, "finish_reason": finish}],
                                         "usage": {"prompt_tokens": 242, "completion_tokens": 3}})

    return httpx.MockTransport(handler), bodies


def test_monitor_budget_leaves_room_for_hidden_reasoning_tokens():
    transport, bodies = reasoning_gemini()
    out = monitor_mod.suggest(STATUS, LLM(transport=transport), providers=("primary",), allowed=monitor_mod.ACTIONS)
    assert out["source"] == "gemini" and out["action"] == "ASK_USER", (bodies[0]["max_tokens"], out["failures"])


def test_a_reply_that_cannot_be_used_is_recorded_with_its_reason(monkeypatch):
    monkeypatch.setitem(llm_mod.MAX_TOKENS, "monitor", 20)  # force the truncation
    transport, _ = reasoning_gemini()
    out = monitor_mod.suggest(STATUS, LLM(transport=transport), providers=("primary",), allowed=monitor_mod.ACTIONS)
    assert out["source"] == "rule"
    assert out["failures"] == [dict(provider="gemini", error="TRUNCATED", status=200, finishReason="length")]


@pytest.mark.parametrize("content,error", [
    ("not json", "INVALID_JSON"),
    ('{"action": "SELL_EVERYTHING"}', "ACTION_NOT_ALLOWED"),
])
def test_other_unusable_replies_get_their_own_reason(content, error):
    transport = httpx.MockTransport(lambda r: httpx.Response(
        200, json={"choices": [{"message": {"content": content}, "finish_reason": "stop"}], "usage": {}}))
    out = monitor_mod.suggest(STATUS, LLM(transport=transport), providers=("primary",), allowed=monitor_mod.ACTIONS)
    assert out["source"] == "rule" and [f["error"] for f in out["failures"]] == [error]


def test_primary_deadline_covers_geminis_measured_latency_tail():
    """Measured with a 20 s limit: 7 of 33 Gemini calls took over 4 s (p90 5.1 s). A 4 s deadline turned
    those into ReadTimeout plus a second, local call; the deadline must clear the p90."""
    assert llm_mod.PRIMARY_TIMEOUT >= 6.0
    seen = []

    def handler(request):
        seen.append(request.extensions["timeout"]["read"])
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}], "usage": {}})

    out = LLM(transport=httpx.MockTransport(handler)).ask("explain", [{"role": "user", "content": "x"}], text="x")
    assert out.source == "gemini" and seen == [llm_mod.PRIMARY_TIMEOUT] and seen[0] >= 6.0
