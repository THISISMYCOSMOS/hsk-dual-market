"""Fixes after the independent review of the LLM roles (items 1-8 of specs/llm-fixes.md).

No test touches the network: every model call goes through httpx.MockTransport.
"""

import http.server
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from eth_account import Account
from fastapi.testclient import TestClient
from sqlalchemy import update

from backend.app.agent import explain as explain_mod
from backend.app.agent import intent_llm, monitor as monitor_mod
from backend.app.agent.intent import Intent
from backend.app.agent import llm as llm_mod
from backend.app.agent.llm import LLM
from backend.app.models import tables as db
from conftest import sign, terms

ROOT = Path(__file__).resolve().parents[2]
KEY = "test-key-SENTINEL-4d2b81"
PRIMARY_HOST = "generativelanguage.googleapis.com"
NO_PRICE_FIELDS = {"side": None, "whskAmount": None, "price": None, "priceRelation": None, "hours": None, "allowPartial": None}


def chat(content, finish_reason="stop"):
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": content}, "finish_reason": finish_reason}],
              "usage": {"prompt_tokens": 11, "completion_tokens": 7}},
    )


class Fake:
    """Records every request; `route` maps (host, body) to an httpx.Response or raises."""

    def __init__(self, route):
        self.route, self.requests = route, []

    def __call__(self, request):
        body = json.loads(request.content)
        self.requests.append((request.url.host, body))
        return self.route(request.url.host, body)

    @property
    def hosts(self):
        return [h for h, _ in self.requests]

    def llm(self):
        return LLM(transport=httpx.MockTransport(self))


@pytest.fixture(autouse=True)
def env(monkeypatch):
    for name in ("HSK_LLM_PRIMARY_URL", "HSK_LLM_PRIMARY_MODEL", "HSK_LLM_LOCAL_URL", "HSK_ORDER_LOG", "HSK_TRACE", "OLLAMA_HOST"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HSK_LLM_API_KEY", KEY)
    reset_cooldown()  # the 429 cool-down is process-wide; no test may inherit another one's
    yield
    reset_cooldown()


def reset_cooldown():
    getattr(llm_mod, "reset_cooldown", lambda: None)()


def answer(**fields):
    return chat(json.dumps(dict(NO_PRICE_FIELDS, **fields), ensure_ascii=False))


def ask_local(fake, **kw):
    return fake.llm().ask("explain", [{"role": "user", "content": "q"}], text="q", **kw)


# ------------------------------------------------ 1. the rule-first shortcut must not trust a misread

def test_item1_misread_sentences_go_to_the_llm_and_end_correct_or_flagged():
    # "2만개": the regex reads the amount as 2
    fake = Fake(lambda h, b: answer(side="SELL", whskAmount="20000", price="0.08", priceRelation="이상"))
    d = intent_llm.draft("WHSK 2만개 매도, 0.08 USDT 이상", fake.llm())
    assert (d["llmCalls"], d["fields"]["whskAmount"], d["flagged"]) == (1, "20000", ["whskAmount"])

    # "1천개"
    fake = Fake(lambda h, b: answer(side="BUY", whskAmount="1000", price="0.079", priceRelation="이하"))
    d = intent_llm.draft("WHSK 1천개 매수, 0.079 USDT 이하", fake.llm())
    assert (d["llmCalls"], d["fields"]["whskAmount"], d["flagged"]) == (1, "1000", ["whskAmount"])

    # "1.5시간": the regex reads the hours as 5; a whole-number hours field cannot hold 1.5
    fake = Fake(lambda h, b: answer(side="SELL", whskAmount="100", price="0.08", priceRelation="이상", hours="1.5"))
    d = intent_llm.draft("WHSK 100개 매도, 0.08 USDT 이상, 1.5시간", fake.llm())
    assert d["llmCalls"] == 1 and d["fields"]["hours"] is None and d["flagged"] == ["hours"]

    # a correction: the regex keeps the first price
    fake = Fake(lambda h, b: answer(side="BUY", whskAmount="300", price="0.075", priceRelation="이하"))
    d = intent_llm.draft("0.079 USDT 이하 아니고 0.075 USDT 이하로 WHSK 300개 매수", fake.llm())
    assert (d["llmCalls"], d["fields"]["price"], d["flagged"]) == (1, "0.075", ["price"])


@pytest.mark.parametrize(
    "text",
    [
        "WHSK 2만개 매도, 0.08 USDT 이상",
        "WHSK 1천개 매수, 0.079 USDT 이하",
        "WHSK 2만 5천개 매도, 0.08 USDT 이상",
        "WHSK 100개 매도, 0.08 USDT 이상, 오백개는 남겨",
        "WHSK 100개 매도, 0.08 USDT 이상, 이만 오천 개",
        "WHSK 100개 매도, 0.08 USDT 이상, 천 개",
        "WHSK 100개 매도, 0.08 USDT 이상, 1.5시간",
        "WHSK 100개 매도, 0.08 USDT 이상, 30분",
        "WHSK 100개 매도, 0.08 USDT 이상, 2시간 30분",
        "WHSK 100개 매도, 0.08 USDT 이상, 3일",
        "WHSK 100개 매도, 0.08 USDT 이상, 하루",
        "0.079 USDT 이하 아니고 0.075 USDT 이하로 WHSK 300개 매수",
        "WHSK 300개 말고 500개 매수, 0.079 USDT 이하",
        "WHSK 300개 매수, 0.079 USDT 이하 대신 0.075 USDT 이하",
        "WHSK 300개 매수, 0.079 USDT 이하 정정: 0.075 USDT 이하",
        "WHSK 300개 매수, 0.079 USDT 이하가 아니라 0.075 USDT 이하",
    ],
)
def test_item1_no_shortcut_when_the_regex_can_misread(text):
    fake = Fake(lambda h, b: chat("{}"))
    d = intent_llm.draft(text, fake.llm())
    assert len(fake.requests) == 1 and d["llmCalls"] == 1, text


@pytest.mark.parametrize(
    "text,expected",
    [
        ("WHSK 400개 매도, 0.08 USDT 이상", dict(side="SELL", whskAmount="400", price="0.08", priceRelation="이상", hours=None, allowPartial=None)),
        # 이상 / 이하 / 이내 are bound words, not Korean numerals
        ("WHSK 400개 매수, 0.079 USDT 이하, 3시간 이내", dict(side="BUY", whskAmount="400", price="0.079", priceRelation="이하", hours="3", allowPartial=None)),
    ],
)
def test_item1_clean_sentences_still_take_the_shortcut(text, expected):
    fake = Fake(lambda h, b: pytest.fail("the LLM must not be called"))
    d = intent_llm.draft(text, fake.llm())
    assert fake.requests == []
    assert (d["llmCalls"], d["source"], d["flagged"], d["inferred"], d["fields"]) == (0, "rule", [], [], expected)


@pytest.mark.parametrize(
    "text,suspect",
    [
        # round 2: when the shortcut is refused, every field the regex filled is flagged
        ("WHSK 2만개 매도, 0.08 USDT 이상", ["side", "whskAmount", "price", "priceRelation"]),
        ("WHSK 100개 매도, 0.08 USDT 이상, 1.5시간", ["side", "whskAmount", "price", "priceRelation", "hours"]),
        ("WHSK 100개 매도, 0.08 USDT 이상, 2시간 30분", ["side", "whskAmount", "price", "priceRelation", "hours"]),
        ("0.079 USDT 이하 아니고 0.075 USDT 이하로 WHSK 300개 매수", ["side", "whskAmount", "price", "priceRelation"]),
        ("WHSK 500개 매도, 최소 0.08 USDT 이상", ["side", "whskAmount", "price", "priceRelation"]),
    ],
)
def test_item1_when_the_llm_fails_every_distrusted_field_is_flagged(text, suspect):
    for failing in (
        Fake(lambda h, b: (_ for _ in ()).throw(httpx.ConnectError("down"))),  # unreachable
        Fake(lambda h, b: chat(json.dumps({"side": "HOLD"}))),  # schema violation
    ):
        d = intent_llm.draft(text, failing.llm())
        assert d["source"] == "rule" and d["llmError"] in ("UNAVAILABLE", "INVALID_SCHEMA")
        assert d["flagged"] == suspect, (text, d["flagged"])


# ------------------------------------------------ 3. explanation guard

FACTS = {"userType": "retail", "status": "Filled", "order": "SELL 1000 WHSK", "routes": "1 routes", "sellerReceived": "80.713128 USDT"}


@pytest.mark.parametrize("word", ["삼천", "이만", "오백", "천 원", "이만 오천", "백만"])
def test_item3_guard_rejects_korean_number_words(word):
    text = f"1000 WHSK 주문이 체결되었고 80.713128 USDT를 받았습니다. 수수료는 {word} USDT입니다."
    ok, reasons = explain_mod.guard(text, FACTS, ["80.713128"])
    assert not ok and "KOREAN_NUMBER" in reasons, (word, reasons)


def test_item3_a_korean_number_word_that_is_in_the_facts_is_allowed():
    facts = dict(FACTS, note="삼천")
    text = "1000 WHSK 주문이 체결되었고 80.713128 USDT를 받았습니다. 삼천 기준입니다."
    assert explain_mod.guard(text, facts, ["80.713128"]) == (True, [])
    assert not explain_mod.guard(text, FACTS, ["80.713128"])[0]


def test_item3_ordinary_korean_is_not_taken_for_a_number():
    text = "이 주문은 체결되었고 1000 WHSK를 매도해 80.713128 USDT를 받았습니다. 이상 없이 끝났습니다."
    assert explain_mod.guard(text, FACTS, ["80.713128"]) == (True, [])


def test_item3_required_numbers_match_whole_tokens():
    text = "1000 WHSK를 매도해 80.713128 USDT를 받았습니다. 경로가 있습니다."
    ok, reasons = explain_mod.guard(text, FACTS, ["80.713128", "1"])
    assert not ok and reasons == ["MISSING_REQUIRED"]  # "1" is not satisfied by "1000"
    ok, reasons = explain_mod.guard("1,000 WHSK를 매도해 80.713128 USDT를 받았습니다. 경로는 1개입니다.", FACTS, ["1000", "80.713128", "1"])
    assert (ok, reasons) == (True, [])  # commas are ignored


# ------------------------------------------------ 4. the monitor sees every execution that includes the order

@pytest.fixture
def two_orders(app):
    client = TestClient(app)
    fake = Fake(lambda h, b: chat(json.dumps({"action": "ASK_USER"})))  # only a reverted run needs the model
    app.state.llm = fake.llm()
    ids = []
    for nonce in ("1", "2"):
        maker = Account.create()
        ids.append(client.post("/orders", json=sign(maker, terms(maker, nonce=nonce)).model_dump()).json()["orderId"])
    return app, client, ids, fake


def insert_execution(app, primary, status, *, counterparty=None, reserve=None):
    with app.state.worker.store.write() as conn:
        qid = conn.execute(db.quotes.insert().values(order_id=primary, comparison={})).inserted_primary_key[0]
        pid = conn.execute(db.plans.insert().values(quote_id=qid, plan={})).inserted_primary_key[0]
        eid = conn.execute(db.executions.insert().values(plan_id=pid, status=status)).inserted_primary_key[0]
        if counterparty:
            conn.execute(db.fills.insert().values(order_id=counterparty, execution_id=eid, fixed="1"))
        if reserve:
            conn.execute(update(db.orders).where(db.orders.c.digest == reserve).values(reservation=str(pid)))
    return eid


def test_item4_pending_transaction_of_a_counterparty_order_means_recheck(two_orders):
    app, client, (primary, other), fake = two_orders
    insert_execution(app, primary, "PENDING_CONFIRMATION", counterparty=other)
    for order_id in (primary, other):
        body = client.post("/agent/monitor", json={"orderId": order_id}).json()
        assert body["status"]["lastSubmission"] == {"receipt": None}, order_id
        assert body["action"] == "RECHECK_STATUS" and body["allowed"] == ["RECHECK_STATUS"], order_id
    assert fake.requests == []


def test_item4_a_reserved_counterparty_without_a_fill_yet_is_also_rechecked(two_orders):
    app, client, (primary, other), _ = two_orders
    insert_execution(app, primary, "PENDING_CONFIRMATION", reserve=other)  # fork: fills are written at confirmation
    body = client.post("/agent/monitor", json={"orderId": other}).json()
    assert body["status"]["lastSubmission"] == {"receipt": None} and body["action"] == "RECHECK_STATUS"


def test_item4_confirmed_and_failed_executions_as_counterparty(two_orders):
    app, client, (primary, other), _ = two_orders
    insert_execution(app, primary, "MOCK_CONFIRMED", counterparty=other)
    assert client.post("/agent/monitor", json={"orderId": other}).json()["status"]["lastSubmission"] == {"receipt": "success"}
    insert_execution(app, primary, "TRANSACTION_FAILED", counterparty=other)
    assert client.post("/agent/monitor", json={"orderId": other}).json()["status"]["lastSubmission"] == {"receipt": "reverted"}
    insert_execution(app, primary, "PENDING_CONFIRMATION", counterparty=other)  # a pending one always wins
    assert client.post("/agent/monitor", json={"orderId": other}).json()["status"]["lastSubmission"] == {"receipt": None}


# ------------------------------------------------ 5. privacy by destination

@pytest.mark.parametrize("local_url", ["http://gpu-box.example:8080/v1", "http://192.168.0.7:8080/v1", "https://llm.example/v1"])
def test_item5_sensitive_call_never_leaves_the_machine(monkeypatch, local_url):
    monkeypatch.setenv("HSK_LLM_LOCAL_URL", local_url)
    fake = Fake(lambda h, b: chat("로컬 답변"))
    reply = ask_local(fake, sensitive=True)
    assert fake.requests == [] and (reply.source, reply.content, reply.calls) == ("rule", None, 0)


def test_item5_sensitive_call_skips_a_local_url_equal_to_the_primary_url(monkeypatch):
    monkeypatch.setenv("HSK_LLM_LOCAL_URL", "https://primary.example/v1")
    monkeypatch.setenv("HSK_LLM_PRIMARY_URL", "https://primary.example/v1/")  # same URL up to a trailing slash
    fake = Fake(lambda h, b: chat("x"))
    assert ask_local(fake, sensitive=True).source == "rule" and fake.requests == []
    monkeypatch.setenv("HSK_LLM_PRIMARY_URL", "http://127.0.0.1:8080/v1")  # primary pointed at the local server
    monkeypatch.setenv("HSK_LLM_LOCAL_URL", "http://127.0.0.1:8080/v1")
    assert ask_local(fake, sensitive=True).source == "rule" and fake.requests == []


@pytest.mark.parametrize("local_url,host", [("http://127.0.0.1:8080/v1", "127.0.0.1"), ("http://localhost:8080/v1", "localhost"), ("http://[::1]:8080/v1", "::1")])
def test_item5_sensitive_call_may_use_a_loopback_url(monkeypatch, local_url, host):
    monkeypatch.setenv("HSK_LLM_LOCAL_URL", local_url)
    fake = Fake(lambda h, b: chat("로컬 답변"))
    reply = ask_local(fake, sensitive=True)
    assert fake.hosts == [host] and (reply.source, reply.content) == ("local", "로컬 답변")


def test_item5_a_url_that_only_looks_local_is_not_local(monkeypatch):
    monkeypatch.setenv("HSK_LLM_LOCAL_URL", "http://127.0.0.1.evil.example/v1")
    fake = Fake(lambda h, b: chat("x"))
    assert ask_local(fake, sensitive=True).source == "rule" and fake.requests == []


def test_item5_non_sensitive_calls_keep_using_a_remote_local_url(monkeypatch):
    monkeypatch.setenv("HSK_LLM_LOCAL_URL", "http://gpu-box.example:8080/v1")
    fake = Fake(lambda h, b: chat("로컬 답변"))
    reply = ask_local(fake, providers=("local",))
    assert fake.hosts == ["gpu-box.example"] and reply.source == "local"


# ------------------------------------------------ 6. one wall-clock deadline per provider attempt

class Trickle(httpx.SyncByteStream):
    """A valid answer delivered a couple of bytes at a time: every socket read succeeds quickly."""

    def __init__(self, gap, body=b'{"choices":[{"message":{"content":"ok"}}]}'):
        self.gap, self.body = gap, body

    def __iter__(self):
        for i in range(0, len(self.body), 2):
            time.sleep(self.gap)
            yield self.body[i : i + 2]


def test_item6_a_slow_trickling_body_hits_the_deadline(monkeypatch):
    monkeypatch.setattr(llm_mod, "PRIMARY_TIMEOUT", 0.6)
    monkeypatch.setattr(llm_mod, "LOCAL_TIMEOUT", 0.8)
    seen = []

    def handler(request):
        seen.append(request.url.host)
        return httpx.Response(200, stream=Trickle(0.15))  # about 3 s in total, every chunk well inside the read timeout

    llm = LLM(transport=httpx.MockTransport(handler))
    started = time.monotonic()
    reply = llm.ask("explain", [{"role": "user", "content": "q"}], text="q")
    elapsed = time.monotonic() - started
    assert seen == [PRIMARY_HOST, "127.0.0.1"] and reply.calls == 2
    assert (reply.source, reply.content) == ("rule", None)
    assert elapsed < 2.0, elapsed  # 0.6 + 0.8 s plus slack, not the 3 s the body needs
    assert len(llm.cache) == 0  # a timed-out call caches nothing


def test_item6_a_fast_body_inside_the_deadline_is_still_accepted(monkeypatch):
    monkeypatch.setattr(llm_mod, "PRIMARY_TIMEOUT", 2.0)
    handler = lambda request: httpx.Response(200, stream=Trickle(0.01))
    reply = LLM(transport=httpx.MockTransport(handler)).ask("explain", [{"role": "user", "content": "q"}], text="q")
    assert (reply.source, reply.content) == ("gemini", "ok")


# ------------------------------------------------ 7. DRAFT_APPLIED is an event, not a decision

def test_item7_draft_applied_is_recorded_as_an_event_not_a_user_decision(app, tmp_path, monkeypatch):
    log = tmp_path / "agent.jsonl"
    monkeypatch.setenv("HSK_ORDER_LOG", str(log))
    app.state.llm = Fake(lambda h, b: pytest.fail("no call")).llm()
    client = TestClient(app)
    trace = client.post("/agent/intent", json={"text": "WHSK 400개 매도, 0.08 USDT 이상"}).json()["traceId"]
    applied = client.post("/agent/event", json={"traceId": trace, "event": "DRAFT_APPLIED"})
    assert applied.status_code == 200 and applied.json() == {"recorded": True}
    assert client.post("/agent/event", json={"traceId": trace, "event": "USER_DECISION"}).status_code == 422
    assert client.post("/agent/event", json={"traceId": "x", "event": "DRAFT_APPLIED"}).status_code == 422

    def events():
        rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        return [r["event"] for r in rows if r["trace_id"] == trace and r["environment"] == "LLM agent"]

    assert events() == ["AI_PROPOSAL", "RULE_CHECK", "DRAFT_APPLIED"]
    # a real decision still goes to /agent/decision
    assert client.post("/agent/decision", json={"traceId": trace, "decision": "dismissed"}).json() == {"recorded": True}
    assert events() == ["AI_PROPOSAL", "RULE_CHECK", "DRAFT_APPLIED", "USER_DECISION"]


# ------------------------------------------------ 8. Gemini: monitor and explain fell back on every call

def test_item8_monitor_enum_schema_carries_a_type():
    """Gemini's schema converter and OpenAI strict mode both need a `type` next to an `enum`."""
    status = {"orderState": "FAILED", "secondsToExpiry": 900, "lastSubmission": {"receipt": "reverted"},
              "approvals": {"partialFill": False, "dexFallback": False}, "quoteAgeSeconds": 3}
    fake = Fake(lambda h, b: chat(json.dumps({"action": "ASK_USER"})))
    out = monitor_mod.suggest(status, fake.llm())
    assert out["allowed"] == ["REQUOTE_WITH_APPROVAL", "ASK_USER"] and out["action"] == "ASK_USER"
    schema = fake.requests[0][1]["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["action"] == {"type": "string", "enum": ["REQUOTE_WITH_APPROVAL", "ASK_USER"]}


def test_item8_every_failed_call_is_recorded_with_provider_class_and_status_only():
    def route(host, body):
        if host == PRIMARY_HOST:
            return httpx.Response(400, json={"error": {"message": "BODY-TEXT-MUST-NOT-APPEAR " + KEY}})
        return chat("", "length")  # 200 with no text, for example a reasoning model out of tokens

    fake = Fake(route)
    reply = fake.llm().ask("monitor", [{"role": "user", "content": "q"}], text="q")
    assert getattr(reply, "failures", None) == [
        {"provider": "gemini", "error": "HTTPStatusError", "status": 400},
        {"provider": "local", "error": "EmptyContent", "status": 200, "finishReason": "length"},
    ]
    assert KEY not in repr(reply.failures) and "BODY-TEXT" not in repr(reply.failures)
    down = Fake(lambda h, b: (_ for _ in ()).throw(httpx.ConnectTimeout("slow")))
    failures = getattr(down.llm().ask("explain", [{"role": "user", "content": "q"}], text="q"), "failures", None)
    assert failures == [
        {"provider": "gemini", "error": "ConnectTimeout", "status": None},
        {"provider": "local", "error": "ConnectTimeout", "status": None},
    ]


def test_item8_failures_reach_the_task_results_and_the_comparison_tables(monkeypatch):
    # round 2: a 429 starts a 60 s cool-down (tested below); here every call must reach the provider
    monkeypatch.setattr(llm_mod, "COOLDOWN_SECONDS", 0, raising=False)
    rejecting = Fake(lambda h, b: httpx.Response(429, json={"error": "quota"}))
    status = {"orderState": "FAILED", "secondsToExpiry": 900, "lastSubmission": {"receipt": "reverted"},
              "approvals": {"partialFill": False, "dexFallback": False}, "quoteAgeSeconds": 3}
    out = monitor_mod.suggest(status, rejecting.llm(), providers=("primary",))
    assert out.get("failures") == [{"provider": "gemini", "error": "HTTPStatusError", "status": 429}]
    facts = {"userType": "retail", "status": "Filled", "order": "SELL 1000 WHSK"}
    assert explain_mod.explain(facts, [], "t", rejecting.llm(), providers=("primary",)).get("failures") == out["failures"]
    d = intent_llm.draft("WHSK 만 개 사고 싶어", rejecting.llm(), providers=("primary",))
    assert d.get("failures") == out["failures"]

    if not (ROOT / "scripts/llm/compare.py").exists():
        return  # the staged role suite copies only backend/; the full checkout runs this part
    from scripts.llm import compare

    items = [{"status": status, "expected": "ASK_USER"}] * 2
    result = compare.monitor_task(items, LLM(transport=httpx.MockTransport(rejecting)), ("primary",), True, 0)
    assert result.get("errors") == {"gemini": {"HTTPStatusError 429": 2}}  # failures are never cached: both items call
    assert "gemini: HTTPStatusError 429 x2" in compare.describe(result["errors"])


def test_item8_api_responses_do_not_carry_the_failure_list(app, actors):
    app.state.llm = Fake(lambda h, b: httpx.Response(400)).llm()
    client = TestClient(app)
    order_id = client.post("/orders", json=sign(actors[0], terms(actors[0])).model_dump()).json()["orderId"]
    body = client.post("/agent/explain", json={"orderId": order_id}).json()
    assert body["source"] == "rule" and body["llmCalls"] == 2 and "failures" not in body
    assert "failures" not in client.post("/agent/intent", json={"text": "WHSK 만 개 사고 싶어"}).json()


# ------------------------------------------------ 2 and 7 in the UI sources (the page itself needs a browser)

def frontend(name):
    """The UI source, or None in the staged role suite (it copies only backend/)."""
    path = ROOT / "frontend/src" / name
    return path.read_text(encoding="utf-8") if path.exists() else None


def test_item2_old_intent_caller_shows_the_source_and_what_to_check():
    source = frontend("LocalOrder.tsx")
    if source is None:
        return
    assert "규칙 파서" not in source
    assert "sourceLabel[intent.source" in source and "확인 필요:" in source


def test_item7_intent_assist_does_not_record_the_draft_as_a_user_decision():
    source = frontend("IntentAssist.tsx")
    if source is None:
        return
    assert "DRAFT_APPLIED" in source and "agentDecision" not in source and '"applied"' not in source


# ======================================================================================================
# Round 2 (specs/llm-fixes2.md). Same rules: no network, every model call goes through httpx.MockTransport
# (the proxy test uses two throw-away servers on 127.0.0.1 only).
# ======================================================================================================

def fields_of(**kw):
    return dict(NO_PRICE_FIELDS, **kw)


def rule_fields(text):
    return intent_llm.parse_user_intent(Intent(text=text))


def unreachable():
    return Fake(lambda h, b: (_ for _ in ()).throw(httpx.ConnectError("down")))


# ------------------------------------------------ design 1: the rule-first shortcut is a whitelist

SELL_2000 = fields_of(side="SELL", whskAmount="2000", price="0.08", priceRelation="이상")
BUY_300 = fields_of(side="BUY", whskAmount="300", price="0.075", priceRelation="이하")
REVIEW_INPUTS = [
    # (sentence, what a correct model answers, the draft fields it must produce, fields that must be flagged)
    ("WHSK 2 thousand 매도, 0.08 USDT 이상", SELL_2000, SELL_2000, ["whskAmount"]),
    ("WHSK 5k 매도, 0.08 USDT 이상", dict(SELL_2000, whskAmount="5000"), dict(SELL_2000, whskAmount="5000"), ["whskAmount"]),
    ("sell WHSK 2 million, 0.08 USDT 이상", dict(SELL_2000, whskAmount="2000000"), dict(SELL_2000, whskAmount="2000000"), ["whskAmount"]),
    ("WHSK 1000개 중 반 매도, 0.08 USDT 이상", dict(SELL_2000, whskAmount="500"), dict(SELL_2000, whskAmount="500"), ["whskAmount"]),
    # a fractional number of hours cannot be a whole-number field: it becomes null and is flagged
    ("WHSK 1000개 매도, 0.08 USDT 이상, 2시간 반", dict(SELL_2000, whskAmount="1000", hours="2.5"),
     dict(SELL_2000, whskAmount="1000", hours=None), ["hours"]),
    ("WHSK 1000개 매도, 0.08 USDT 이상, 1,5시간", dict(SELL_2000, whskAmount="1000", hours="1.5"),
     dict(SELL_2000, whskAmount="1000", hours=None), ["hours"]),
    ("WHSK 300개 매수, 0.079 USDT 이하. 아 아니 0.075 USDT 이하", BUY_300, BUY_300, ["price"]),
    ("WHSK 300개 매수, 0.079 USDT 이하, 0.075 USDT 이하로 수정", BUY_300, BUY_300, ["price"]),
    ("WHSK 300개 매수, 0.079 USDT 이하 -> 0.075 USDT 이하", BUY_300, BUY_300, ["price"]),
    ("WHSK 300개 매수 WHSK 500개 매수, 0.079 USDT 이하",
     dict(BUY_300, whskAmount="500", price="0.079"), dict(BUY_300, whskAmount="500", price="0.079"), ["whskAmount"]),
    # two price bounds: the model says it cannot tell, so the regex's first bound is flagged and dropped
    ("WHSK 100개 매도 0.08 USDT 이상 0.09 USDT 이하", fields_of(side="SELL", whskAmount="100"),
     fields_of(side="SELL", whskAmount="100"), ["price", "priceRelation"]),
    ("0.08 USDT 이상 0.09 USDT 이하", fields_of(), fields_of(), ["price", "priceRelation"]),
]


@pytest.mark.parametrize("text,answer_fields,expected,flagged", REVIEW_INPUTS)
def test_r2_review_inputs_with_a_model_end_correct_and_flagged(text, answer_fields, expected, flagged):
    fake = Fake(lambda h, b: chat(json.dumps(answer_fields, ensure_ascii=False)))
    d = intent_llm.draft(text, fake.llm())
    assert d["llmCalls"] == 1 and len(fake.requests) == 1, "the shortcut must not be taken"
    assert d["fields"] == expected
    assert d["flagged"] == flagged


@pytest.mark.parametrize("text", [row[0] for row in REVIEW_INPUTS])
def test_r2_review_inputs_without_a_model_flag_every_regex_filled_field(text):
    d = intent_llm.draft(text, unreachable().llm())
    filled = [f for f in intent_llm.FIELDS if rule_fields(text)[f] is not None]
    assert d["llmCalls"] >= 1, "the shortcut must not be taken"
    assert d["source"] == "rule" and d["llmError"] == "UNAVAILABLE"
    assert d["flagged"] == filled, (text, d["flagged"])


@pytest.mark.parametrize(
    "text,expected",
    [
        ("WHSK 400개 매도, 0.08 USDT 이상", dict(side="SELL", whskAmount="400", price="0.08", priceRelation="이상", hours=None, allowPartial=None)),
        ("WHSK 1,000개 매수 0.079 USDT 이하 2시간", dict(side="BUY", whskAmount="1000", price="0.079", priceRelation="이하", hours="2", allowPartial=None)),
        ("sell 250 WHSK, 0.08 USDT 이상", dict(side="SELL", whskAmount="250", price="0.08", priceRelation="이상", hours=None, allowPartial=None)),
        # sentences the round-1 suite and the e2e test already relied on
        ("WHSK 1,000개 매도, 0.081 USDT 이상, 2시간, 부분 체결은 안 돼", dict(side="SELL", whskAmount="1000", price="0.081", priceRelation="이상", hours="2", allowPartial=False)),
        ("WHSK 600개 매수, 0.082 USDT 이하, 3시간, 부분 체결도 허용", dict(side="BUY", whskAmount="600", price="0.082", priceRelation="이하", hours="3", allowPartial=True)),
    ],
)
def test_r2_clean_sentences_keep_the_shortcut_with_zero_llm_calls(text, expected):
    fake = Fake(lambda h, b: pytest.fail("the LLM must not be called"))
    d = intent_llm.draft(text, fake.llm())
    assert fake.requests == []
    assert (d["llmCalls"], d["source"], d["flagged"], d["inferred"], d["fields"]) == (0, "rule", [], [], expected)


@pytest.mark.parametrize(
    "text",
    [
        "WHSK 300개 매수, 0.079 USDT 이하, 2시간, 3시간",
        "WHSK 300개 매수, 0.079 USDT 이하, 0.07 USDT 이하",
        "WHSK 300개 매수, WHSK 400개",
    ],
)
def test_r2_a_field_matched_twice_disables_the_shortcut(text):
    fake = Fake(lambda h, b: chat("{}"))
    assert intent_llm.draft(text, fake.llm())["llmCalls"] == 1, text


# ------------------------------------------------ design 2: the explanation guard fails toward the template

R2_REJECT = ["수수료로 삼천을 냈습니다.", "오백은 남았습니다.", "이만에 가깝습니다.", "총삼천 USDT입니다.", "다섯 개 경로", "두 번",
             "about two thousand USDT"]


@pytest.mark.parametrize("text", R2_REJECT)
def test_r2_guard_rejects_number_words_in_any_form(text):
    ok, reasons = explain_mod.guard(text, FACTS, [])
    assert not ok and reasons, (text, reasons)


@pytest.mark.parametrize("text", ["수수료는 5k USDT입니다.", "경로는 열 곳입니다.", "대략 2M 정도입니다.", "하나의 경로입니다.",
                                  "세 건이 체결되었습니다.", "이십 개입니다.", "four routes 입니다."])
def test_r2_guard_rejects_the_other_forms_inside_a_korean_sentence(text):
    ok, reasons = explain_mod.guard("1000 WHSK 주문이 체결되었습니다. " + text, FACTS, [])
    assert not ok and reasons, (text, reasons)


def test_r2_guard_accepts_a_clean_sentence_with_safe_words():
    facts = {"userType": "retail", "status": "Pending", "limit": "minimum 0.08 USDT per WHSK", "expiresIn": "300 seconds"}
    text = "주문이 진행 중입니다. 가격은 0.08 USDT 이상이고 만료까지 300초 남았습니다."
    assert explain_mod.guard(text, facts, ["0.08", "300"]) == (True, [])
    safe = "만기 이후에는 일부가 바뀔 수 있고 일시적으로 천천히 처리되며 백업은 이내 끝납니다. 이전 가격은 0.08 USDT 이하였습니다."
    assert explain_mod.guard(safe, facts, []) == (True, [])
    assert not explain_mod.guard(safe.replace("일부가", "조건이"), facts, [])[0]  # 조 is on the list, 조건 is not safe


def test_r2_a_number_word_written_in_the_facts_is_allowed():
    facts = dict(FACTS, note="삼천")
    assert explain_mod.guard("삼천 기준으로 체결되었습니다.", facts, [])[0]
    assert not explain_mod.guard("이천 기준으로 체결되었습니다.", facts, [])[0]


def retail_view(status, saving=None):
    return {"status": status, "remaining": str(400 * 10**18), "netSavingMicroUSDT": saving,
            "order": {"kind": "EXACT_IN", "fixedAmount": str(1000 * 10**18), "limitAmount": str(79_000_000),
                      "expiry": int(time.time()) + 5400}}


@pytest.mark.parametrize("status,saving", [("OPEN", None), ("RESERVED", None), ("FILLED", "154997"), ("FILLED", None),
                                           ("EXPIRED", None), ("UNFILLED", None), ("CANCELLED", None)])
def test_r2_the_fixed_retail_template_always_passes_the_guard(status, saving):
    facts, required, template = explain_mod.retail_facts(retail_view(status, saving), int(time.time()))
    assert explain_mod.guard(template, facts, required) == (True, []), template


@pytest.mark.parametrize("view", [
    {"status": "FILLED", "result": {"legs": [1, 2, 3]}},
    {"status": "OPEN", "expiry": int(time.time()) + 900},
    {"status": "EXPIRED"},
])
def test_r2_the_fixed_institutional_template_always_passes_the_guard(view):
    facts, required, template = explain_mod.institutional_facts(view, int(time.time()))
    assert explain_mod.guard(template, facts, required) == (True, []), template


def test_r2_the_template_passes_the_guard_for_all_six_heldout_explain_items():
    """Item 8 regression: required values with units ('4,196,700 HKD', '3 hours 20 minutes') were looked up as
    one numeric token and never found, so 5 of 6 fixed texts failed their own guard."""
    path = ROOT / "scripts/llm/heldout.json"
    if not path.exists():
        return  # the staged role suite copies only backend/
    from scripts.llm import compare

    items = json.loads(path.read_text(encoding="utf-8"))["explain"]
    assert len(items) == 6
    failed = []
    for item in items:
        passed, reasons = explain_mod.guard(compare.generic_template(item["facts"]), item["facts"], item["mustMention"])
        if not passed:
            failed.append((item["mustMention"], reasons))
    assert failed == []
    # what the keyed run counted as "bad text shown to the user" with the model switched off
    result = compare.explain_task(items, LLM(transport=httpx.MockTransport(lambda r: pytest.fail("no call"))), (), False, 0)
    assert result["badTextShownToUser"] == 0


def test_r2_required_values_are_checked_by_their_numbers_not_as_one_string():
    facts = {"a": "4,196,700 HKD", "b": "3 hours 20 minutes", "c": "-0.053500 USDT"}
    text = "총 4196700 HKD, 3 hours 20 minutes, -0.053500 USDT 입니다."
    assert explain_mod.guard(text, facts, ["4,196,700 HKD", "3 hours 20 minutes", "-0.053500 USDT"]) == (True, [])
    ok, reasons = explain_mod.guard("총 4196700 HKD, 3 hours, 0.053500 USDT 입니다.", facts, ["3 hours 20 minutes"])
    assert not ok and reasons == ["MISSING_REQUIRED"]


# ------------------------------------------------ design 3: privacy (no proxy from the environment, same_url)

def test_r2_every_http_client_is_created_without_environment_proxies(monkeypatch):
    created = []
    real = httpx.Client

    class Spy(real):
        def __init__(self, *args, **kwargs):
            created.append(kwargs.get("trust_env", True))
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(llm_mod.httpx, "Client", Spy)
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid:3128")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    fake = Fake(lambda h, b: chat("로컬 답변"))
    reply = fake.llm().ask("explain", [{"role": "user", "content": "q"}], text="q", sensitive=True)
    assert fake.hosts == ["127.0.0.1"] and reply.source == "local"
    assert created == [False]


def test_r2_a_sensitive_call_to_loopback_does_not_go_through_the_proxy(monkeypatch):
    """Two throw-away servers on 127.0.0.1: the local model, and a 'proxy' that records whatever reaches it."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("content-length") or 0))
            self.server.hits.append(self.path)
            body = json.dumps({"choices": [{"message": {"content": "로컬 답변"}}]}).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    servers = []
    for _ in range(2):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.hits = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
    local, proxy = servers
    try:
        for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
            monkeypatch.setenv(name, f"http://127.0.0.1:{proxy.server_address[1]}")
        for name in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("HSK_LLM_LOCAL_URL", f"http://127.0.0.1:{local.server_address[1]}/v1")
        reply = LLM().ask("explain", [{"role": "user", "content": "q"}], text="q", sensitive=True)
        assert proxy.hits == [], "the request was sent through the environment proxy"
        assert (reply.source, reply.content) == ("local", "로컬 답변")
        assert local.hits == ["/v1/chat/completions"]
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()


@pytest.mark.parametrize(
    "primary,local",
    [
        ("http://localhost:8080/v1", "http://127.0.0.1:8080/v1"),  # alias of the same loopback server
        ("http://127.0.0.1:8080/v1", "http://[::1]:8080/v1"),
        ("http://[::1]:8080/v1/", "http://localhost:8080/v1"),
        ("http://LOCALHOST/v1", "http://127.0.0.1:80/v1"),  # default port
    ],
)
def test_r2_a_loopback_primary_is_never_used_for_a_sensitive_call_through_an_alias(monkeypatch, primary, local):
    monkeypatch.setenv("HSK_LLM_PRIMARY_URL", primary)
    monkeypatch.setenv("HSK_LLM_LOCAL_URL", local)
    fake = Fake(lambda h, b: chat("x"))
    reply = ask_local(fake, sensitive=True)
    assert fake.requests == [] and (reply.source, reply.calls) == ("rule", 0)


@pytest.mark.parametrize(
    "primary,local",
    [
        ("http://localhost:8081/v1", "http://127.0.0.1:8080/v1"),  # another port is another server
        ("http://localhost:8080/v1", "http://127.0.0.1:8080/v2"),  # another path
        ("https://localhost:8080/v1", "http://127.0.0.1:8080/v1"),  # another scheme
    ],
)
def test_r2_a_different_loopback_server_is_still_usable_for_a_sensitive_call(monkeypatch, primary, local):
    monkeypatch.setenv("HSK_LLM_PRIMARY_URL", primary)
    monkeypatch.setenv("HSK_LLM_LOCAL_URL", local)
    fake = Fake(lambda h, b: chat("로컬 답변"))
    reply = ask_local(fake, sensitive=True)
    assert fake.hosts == ["127.0.0.1"] and reply.source == "local"


# ------------------------------------------------ item 6: a 429 cools the primary down for 60 seconds

MSG = [{"role": "user", "content": "q"}]


def fake_clock(monkeypatch, start=1000.0):
    now = [start]
    monkeypatch.setattr(llm_mod, "time", SimpleNamespace(monotonic=lambda: now[0], sleep=time.sleep))
    return now


def test_r2_after_a_429_the_second_call_inside_60_seconds_never_reaches_the_primary(monkeypatch):
    now = fake_clock(monkeypatch)
    primary_calls = []

    def route(host, body):
        if host == PRIMARY_HOST:
            primary_calls.append(now[0])
            return httpx.Response(429, json={"error": "quota"}) if len(primary_calls) == 1 else chat("제미니 답변")
        return chat("로컬 답변")

    fake = Fake(route)
    first = fake.llm().ask("explain", MSG, text="one")
    assert (first.source, first.content, first.calls) == ("local", "로컬 답변", 2)
    assert first.failures == [{"provider": "gemini", "error": "HTTPStatusError", "status": 429}]

    now[0] += 30
    second = fake.llm().ask("explain", MSG, text="two")  # another LLM object: the cool-down is process-wide
    assert fake.hosts == [PRIMARY_HOST, "127.0.0.1", "127.0.0.1"], "the throttled primary was called again"
    assert (second.source, second.content, second.calls) == ("local", "로컬 답변", 1)
    assert second.failures == [{"provider": "gemini", "error": "cooldown", "status": None}]

    now[0] += 31  # 61 s after the 429
    third = fake.llm().ask("explain", MSG, text="three")
    assert fake.hosts[3] == PRIMARY_HOST and (third.source, third.content) == ("gemini", "제미니 답변")
    assert third.failures == []


def test_r2_cooldown_with_only_the_primary_goes_straight_to_the_rule_result(monkeypatch):
    fake_clock(monkeypatch)
    fake = Fake(lambda h, b: httpx.Response(429))
    first = fake.llm().ask("monitor", MSG, text="a", providers=("primary",))
    second = fake.llm().ask("monitor", MSG, text="b", providers=("primary",))
    assert len(fake.requests) == 1, "the throttled primary was called again"
    assert (second.source, second.content, second.calls) == ("rule", None, 0)
    assert second.failures == [{"provider": "gemini", "error": "cooldown", "status": None}]
    assert first.failures == [{"provider": "gemini", "error": "HTTPStatusError", "status": 429}]


def test_r2_only_a_429_starts_the_cooldown(monkeypatch):
    assert getattr(llm_mod, "COOLDOWN_SECONDS", None) == 60
    fake_clock(monkeypatch)
    fake = Fake(lambda h, b: httpx.Response(500) if h == PRIMARY_HOST else chat("로컬 답변"))
    fake.llm().ask("explain", MSG, text="a")
    fake.llm().ask("explain", MSG, text="b")
    assert fake.hosts.count(PRIMARY_HOST) == 2


# ------------------------------------------------ item 7: one provider-order constant

def test_r2_provider_order_is_one_constant_every_caller_follows(monkeypatch):
    both = ("primary", "local")
    assert getattr(llm_mod, "ORDER", None) == {"intent": both, "monitor": both, "explain": both}
    # switching tasks to local-first is a one-line change in llm.py: no caller carries its own literal
    monkeypatch.setitem(llm_mod.ORDER, "monitor", ("local", "primary"))
    monkeypatch.setitem(llm_mod.ORDER, "explain", ("local",))
    monkeypatch.setitem(llm_mod.ORDER, "intent", ("local",))
    status = {"orderState": "FAILED", "secondsToExpiry": 900, "lastSubmission": {"receipt": "reverted"},
              "approvals": {"partialFill": False, "dexFallback": False}, "quoteAgeSeconds": 3}
    fake = Fake(lambda h, b: chat(json.dumps({"action": "ASK_USER"})))
    out = monitor_mod.suggest(status, fake.llm())
    assert fake.hosts == ["127.0.0.1"] and (out["action"], out["source"]) == ("ASK_USER", "local")

    fake = Fake(lambda h, b: chat("로컬 답변"))
    explain_mod.explain({"userType": "retail"}, [], "t", fake.llm())
    assert fake.hosts == ["127.0.0.1"]

    fake = Fake(lambda h, b: answer())
    intent_llm.draft("WHSK 만 개 사고 싶어", fake.llm())
    assert fake.hosts == ["127.0.0.1"]


def test_r2_a_sensitive_call_still_drops_the_primary_whatever_the_order(monkeypatch):
    assert getattr(llm_mod, "ORDER", None) is not None
    monkeypatch.setitem(llm_mod.ORDER, "explain", ("primary", "local"))
    fake = Fake(lambda h, b: chat("로컬 답변"))
    explain_mod.explain({"userType": "institutional"}, [], "t", fake.llm(), sensitive=True)
    assert fake.hosts == ["127.0.0.1"]
