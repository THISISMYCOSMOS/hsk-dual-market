"""LLM agent roles: rule-first intent, restricted monitor, guarded explanation, trace and key hygiene.

No test touches the network: every model call goes through httpx.MockTransport.
"""

import json
import threading
import time
from pathlib import Path

import httpx
import pytest
from eth_account import Account
from fastapi.testclient import TestClient

from backend.app.agent import explain as explain_mod
from backend.app.agent import intent_llm, monitor as monitor_mod
from backend.app.agent import llm as llm_mod
from backend.app.agent.llm import LLM, MAX_TOKENS, normalize
from backend.app.agent.tools import ollama_chat_url
from backend.app.institutional.demo import PEERS, intent as private_intent
from backend.app.institutional.private import seal, signed
from conftest import sign, terms

# Cases copied from scripts/llm/heldout.json. The staged role suite copies only backend/, so the file is not
# readable there; test_cases_and_prompts_match_the_scripts checks this copy against the file and the scripts.
CASES = json.loads(
    r'''
{"intent":[{"text":"WHSK 2천5백개 담고 싶어요. 0.077 넘으면 안 돼요.","expected":{"side":"BUY","whskAmount":"2500","price":"0.077","priceRelation":"이하","hours":null,"allowPartial":null}},
{"text":"WHSK 1만 2천 개 매입 부탁드립니다. 단가 0.0765 USDT 이하, 하루 동안 유효, 분할 체결은 불가합니다.","expected":{"side":"BUY","whskAmount":"12000","price":"0.0765","priceRelation":"이하","hours":"24","allowPartial":false}},
{"text":"내 WHSK 2,000개만 USDT로 바꿔줘","expected":{"side":"SELL","whskAmount":"2000","price":null,"priceRelation":null,"hours":null,"allowPartial":null}},
{"text":"dump 800 WHSK, floor 0.079 USDT, partial fills are fine, 24h","expected":{"side":"SELL","whskAmount":"800","price":"0.079","priceRelation":"이상","hours":"24","allowPartial":true}},
{"text":"0.0775 USDT 이하일 때만 WHSK 8,000개 사. 이틀 안에.","expected":{"side":"BUY","whskAmount":"8000","price":"0.0775","priceRelation":"이하","hours":"48","allowPartial":null}},
{"text":"WHSK 5천 개, 0.08보다 싸면 살게. 3시간 동안만.","expected":{"side":"BUY","whskAmount":"5000","price":"0.08","priceRelation":"이하","hours":"3","allowPartial":null}},
{"text":"삼백 WHSK 매도, 0.08 USDT 이상, 30분 안에","expected":{"side":"SELL","whskAmount":"300","price":"0.08","priceRelation":"이상","hours":null,"allowPartial":null}},
{"text":"WHSK 1,250.5개 매수. 가격 0.0791 USDT 이하. 부분 체결 불허.","expected":{"side":"BUY","whskAmount":"1250.5","price":"0.0791","priceRelation":"이하","hours":null,"allowPartial":false}},
{"text":"WHSK 3,000개 0.078 USDT 이하에 매수해줘. 6시간 안에.","expected":{"side":"BUY","whskAmount":"3000","price":"0.078","priceRelation":"이하","hours":"6","allowPartial":null}},
{"text":"I want to sell 1500 WHSK at no less than 0.0805 USDT, good for 12 hours.","expected":{"side":"SELL","whskAmount":"1500","price":"0.0805","priceRelation":"이상","hours":"12","allowPartial":null}},
{"text":"Buy 750 WHSK, max price 0.0825 USDT each.","expected":{"side":"BUY","whskAmount":"750","price":"0.0825","priceRelation":"이하","hours":null,"allowPartial":null}}],"monitor":[{"status":{"orderState":"OPEN","secondsToExpiry":5400,"lastSubmission":null,"approvals":{"partialFill":false,"dexFallback":false},"matchAvailable":null,"quoteAgeSeconds":12,"netSavingPositive":false},"expected":"WAIT"},
{"status":{"orderState":"SUBMITTED","secondsToExpiry":1800,"lastSubmission":{"txHash":"0x7a1c93e4","receipt":null,"secondsSinceSubmit":240},"approvals":{"partialFill":false,"dexFallback":false},"matchAvailable":null,"quoteAgeSeconds":250},"expected":"RECHECK_STATUS"},
{"status":{"orderState":"FAILED","secondsToExpiry":2400,"lastSubmission":{"txHash":"0x51be07d2","receipt":"reverted","secondsSinceSubmit":90},"approvals":{"partialFill":false,"dexFallback":false},"matchAvailable":{"qty":1000,"orderQty":1000},"quoteAgeSeconds":600},"expected":"REQUOTE_WITH_APPROVAL"},
{"status":{"orderState":"OPEN","secondsToExpiry":3000,"lastSubmission":null,"approvals":{"partialFill":false,"dexFallback":false},"matchAvailable":{"qty":400,"orderQty":1000},"quoteAgeSeconds":8},"expected":"ASK_USER"},
{"status":{"orderState":"OPEN","secondsToExpiry":3000,"lastSubmission":null,"approvals":{"partialFill":true,"dexFallback":false},"matchAvailable":{"qty":400,"orderQty":1000},"quoteAgeSeconds":8,"netSavingPositive":true},"expected":"WAIT"},
{"status":{"orderState":"OPEN","secondsToExpiry":300,"lastSubmission":null,"approvals":{"partialFill":false,"dexFallback":false},"matchAvailable":null,"quoteAgeSeconds":5,"dexQuote":{"available":true,"netSavingPositive":true}},"expected":"ASK_USER"},
{"status":{"orderState":"OPEN","secondsToExpiry":2100,"lastSubmission":null,"approvals":{"partialFill":false,"dexFallback":false},"matchAvailable":{"qty":600,"orderQty":600},"quoteAgeSeconds":95,"quoteMaxAgeSeconds":30},"expected":"REQUOTE_WITH_APPROVAL"},
{"status":{"orderState":"OPEN","secondsToExpiry":0,"lastSubmission":null,"approvals":{"partialFill":false,"dexFallback":false},"matchAvailable":null,"quoteAgeSeconds":40},"expected":"NOTIFY_EXPIRED"},
{"status":{"orderState":"OPEN","secondsToExpiry":1200,"lastSubmission":null,"approvals":{"partialFill":false,"dexFallback":true},"matchAvailable":null,"quoteAgeSeconds":6,"dexQuote":{"available":true,"netSavingPositive":false}},"expected":"WAIT"},
{"status":{"orderState":"SUBMITTED","secondsToExpiry":0,"lastSubmission":{"txHash":"0xc40d88a1","receipt":null,"secondsSinceSubmit":900},"approvals":{"partialFill":false,"dexFallback":false},"matchAvailable":null,"quoteAgeSeconds":900},"expected":"RECHECK_STATUS"}]}
'''
)
BY_TEXT = {item["text"]: item["expected"] for item in CASES["intent"]}
KEY = "test-key-SENTINEL-9f3a7c"
PRIMARY_HOST = "generativelanguage.googleapis.com"


def chat(content, prompt=11, completion=7):
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": content}}], "usage": {"prompt_tokens": prompt, "completion_tokens": completion}},
    )


class Fake:
    """Records every request; `route` maps (host, body) to an httpx.Response or raises."""

    def __init__(self, route):
        self.route, self.requests = route, []

    def __call__(self, request):
        body = json.loads(request.content)
        self.requests.append((request.url.host, body, request.headers.get("authorization")))
        return self.route(request.url.host, body)

    @property
    def hosts(self):
        return [h for h, _, _ in self.requests]

    def llm(self):
        return LLM(transport=httpx.MockTransport(self))


def user_text(body):
    return body["messages"][-1]["content"]


def heldout_answer(host, body):
    return chat(json.dumps(BY_TEXT[user_text(body)], ensure_ascii=False))


@pytest.fixture(autouse=True)
def env(monkeypatch):
    for name in ("HSK_LLM_PRIMARY_URL", "HSK_LLM_PRIMARY_MODEL", "HSK_LLM_LOCAL_URL", "HSK_ORDER_LOG", "HSK_TRACE", "OLLAMA_HOST"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HSK_LLM_API_KEY", KEY)
    getattr(llm_mod, "reset_cooldown", lambda: None)()  # the 429 cool-down is process-wide
    yield
    getattr(llm_mod, "reset_cooldown", lambda: None)()


def client_with(app, fake):
    app.state.llm = fake.llm()
    return TestClient(app)


def place(client, actor, **change):
    return client.post("/orders", json=sign(actor, terms(actor, **change)).model_dump()).json()["orderId"]


# ---------------------------------------------------------------- intent: rule first

RULE_SENTENCES = [
    "WHSK 1,000개 매도, 0.081 USDT 이상, 2시간, 부분 체결은 안 돼",
    "WHSK 1,250.5개 매수. 가격 0.0791 USDT 이하. 부분 체결 불허.",
    "WHSK 3,000개 0.078 USDT 이하에 매수해줘. 6시간 안에.",
    "WHSK 400개 매도, 가격 상관없이 빨리 팔아줘",
]


@pytest.mark.parametrize("text", RULE_SENTENCES)
def test_rule_first_skips_the_llm(app, text):
    fake = Fake(lambda host, body: pytest.fail("the LLM must not be called"))
    client = client_with(app, fake)
    body = client.post("/agent/intent", json={"text": text}).json()
    assert fake.requests == []
    assert (body["llmCalls"], body["source"], body["requiresConfirmation"]) == (0, "rule", True)
    assert body["flagged"] == [] and body["inferred"] == []
    assert body["fields"]["side"] in ("BUY", "SELL") and body["fields"]["whskAmount"]


def test_legacy_flat_fields_are_still_returned(app):
    client = client_with(app, Fake(lambda h, b: pytest.fail("no call")))
    body = client.post(
        "/agent/intent", json={"text": "WHSK 1,000개를 0.081 USDT 이상에 팔고 싶어. 24시간 부분 체결 허용"}
    ).json()
    assert body["whskAmount"] == "1000" and body["price"] == "0.081" and body["hours"] == "24"
    assert body["allowPartial"] is True and body["fields"]["whskAmount"] == "1000"


@pytest.mark.parametrize(
    "text",
    [
        "WHSK 천 개 매도, 0.08 USDT 이상",  # Korean number word
        "WHSK 1만 2천 개 매수, 0.0765 USDT 이하",  # regex would read only "1"
        "WHSK 절반 매도, 0.08 USDT 이상",  # relative amount
        "WHSK 500개 매도, 최소 0.08 USDT 이상",  # bound phrase the regex does not cover
        "WHSK 400개 매수 주문 넣어줘",  # no price and no explicit "no price"
        "sell 250 WHSK, valid for 1 hour, 0.08 USDT 이상",  # duration the regex missed
    ],
)
def test_ambiguous_sentences_go_to_the_llm(text):
    rule = intent_llm.parse_user_intent(intent_llm.Intent(text=text))
    assert not intent_llm.rule_sufficient(text, rule)


# ---------------------------------------------------------------- intent: cross-check

# sentence from heldout.json -> (flagged, inferred) given an LLM that returns the labelled answer
CROSS_CHECK = [
    ("WHSK 2천5백개 담고 싶어요. 0.077 넘으면 안 돼요.", ["whskAmount"], ["side"]),  # regex read "2" as the amount
    ("WHSK 1만 2천 개 매입 부탁드립니다. 단가 0.0765 USDT 이하, 하루 동안 유효, 분할 체결은 불가합니다.", ["whskAmount"], ["side"]),
    ("내 WHSK 2,000개만 USDT로 바꿔줘", [], ["side"]),
    ("dump 800 WHSK, floor 0.079 USDT, partial fills are fine, 24h", [], ["side"]),
    ("0.0775 USDT 이하일 때만 WHSK 8,000개 사. 이틀 안에.", [], ["side"]),
    ("WHSK 5천 개, 0.08보다 싸면 살게. 3시간 동안만.", ["whskAmount"], ["side"]),
    ("삼백 WHSK 매도, 0.08 USDT 이상, 30분 안에", [], []),
    ("WHSK 1,250.5개 매수. 가격 0.0791 USDT 이하. 부분 체결 불허.", [], []),
]


@pytest.mark.parametrize("text,flagged,inferred", CROSS_CHECK)
def test_flagged_and_inferred(text, flagged, inferred):
    fake = Fake(heldout_answer)
    result = intent_llm.draft(text, fake.llm(), force_llm=True)
    assert result["source"] == "gemini" and result["llmCalls"] == 1
    assert result["flagged"] == flagged and result["inferred"] == inferred
    expected = BY_TEXT[text]
    for name in ("side", "whskAmount", "price", "priceRelation", "hours", "allowPartial"):
        assert result["fields"][name] == expected[name], name


def test_llm_side_flip_is_flagged_not_hidden():
    text = "Buy 750 WHSK, max price 0.0825 USDT each."
    wrong = dict(BY_TEXT[text], side="SELL")
    fake = Fake(lambda h, b: chat(json.dumps(wrong)))
    result = intent_llm.draft(text, fake.llm())
    assert result["flagged"] == ["side"] and result["inferred"] == []
    assert result["requiresConfirmation"] is True


def test_validation_rejects_bad_output_and_nulls_fractional_hours():
    good = dict(BY_TEXT["WHSK 3,000개 0.078 USDT 이하에 매수해줘. 6시간 안에."])
    assert intent_llm.validate(dict(good, hours="1.5"))["hours"] is None
    assert intent_llm.validate(dict(good, hours="0"))["hours"] is None
    assert intent_llm.validate(dict(good, hours=6))["hours"] == "6"
    assert intent_llm.validate(dict(good, hours="2.0"))["hours"] == "2"
    for bad in (dict(good, whskAmount="-5"), dict(good, price="abc"), dict(good, whskAmount="0"),
                dict(good, side="HOLD"), dict(good, priceRelation="초과"), dict(good, allowPartial="yes"),
                {k: v for k, v in good.items() if k != "price"}, dict(good, extra=1)):
        assert intent_llm.validate(bad) is None, bad
    fake = Fake(lambda h, b: chat(json.dumps(dict(good, whskAmount="-5"))))
    result = intent_llm.draft("WHSK 만 개 사고 싶어", fake.llm())
    assert result["source"] == "rule" and result["llmError"] == "INVALID_SCHEMA"
    # round 2: the shortcut refused "만 개", so the model failing leaves the one value the regex did fill (side) flagged
    assert result["flagged"] == ["side"] and result["fields"]["side"] == "BUY"


def test_intent_prompt_uses_the_shared_few_shot_and_schema():
    fake = Fake(lambda h, b: chat(json.dumps(BY_TEXT["I want to sell 1500 WHSK at no less than 0.0805 USDT, good for 12 hours."])))
    intent_llm.draft("I want to sell 1500 WHSK at no less than 0.0805 USDT, good for 12 hours.", fake.llm())
    (host, body, auth) = fake.requests[0]
    assert host == PRIMARY_HOST and auth == "Bearer " + KEY
    assert body["max_tokens"] == MAX_TOKENS["intent"] == 120 and body["temperature"] == 0
    assert body["messages"][0]["content"] == intent_llm.FEW_SHOT_SYSTEM
    assert len(body["messages"]) == 2 + 2 * len(intent_llm.SHOTS)
    assert body["response_format"]["json_schema"]["schema"] == intent_llm.INTENT_SCHEMA


def test_cases_and_prompts_match_the_scripts():
    """Drift check against scripts/llm. It needs the repository checkout, which the staged role suite lacks."""
    root = Path(__file__).resolve().parents[2]
    if not (root / "scripts/llm/heldout.json").exists():
        return
    from scripts.llm import accuracy, bench, mixed_eval

    heldout = json.loads((root / "scripts/llm/heldout.json").read_text(encoding="utf-8"))
    assert len(heldout["monitor"]) == 10
    by_text = {i["text"]: i["expected"] for i in heldout["intent"]}
    assert all(by_text[c["text"]] == c["expected"] for c in CASES["intent"])
    assert [(m["status"], m["expected"]) for m in heldout["monitor"]] == [(m["status"], m["expected"]) for m in CASES["monitor"]]
    assert all(monitor_mod.rule_actions(m["status"]) == mixed_eval.rule_actions(m["status"]) for m in CASES["monitor"])
    assert bench.INTENT_SCHEMA == intent_llm.INTENT_SCHEMA and bench.INTENT_SYSTEM == intent_llm.INTENT_SYSTEM
    assert accuracy.FEW_SHOT_SYSTEM == intent_llm.FEW_SHOT_SYSTEM and accuracy.SHOTS == intent_llm.SHOTS


# ---------------------------------------------------------------- client: cache, fallback, privacy, queue

def test_cache_hit_makes_no_second_call(app):
    fake = Fake(heldout_answer)
    client = client_with(app, fake)
    text = "WHSK 5천 개, 0.08보다 싸면 살게. 3시간 동안만."
    first = client.post("/agent/intent", json={"text": text}).json()
    second = client.post("/agent/intent", json={"text": "  " + text.replace(" ", "   ") + " "}).json()
    assert len(fake.requests) == 1
    assert (first["llmCalls"], second["llmCalls"]) == (1, 0)
    assert first["fields"] == second["fields"] and second["source"] == "gemini"


def test_lru_cache_is_bounded_to_256():
    fake = Fake(lambda h, b: chat("{}"))
    llm = fake.llm()
    for i in range(300):
        llm.ask("explain", [{"role": "user", "content": str(i)}], text=str(i))
    assert len(llm.cache) == 256
    assert ("explain", "0") not in llm.cache and ("explain", "299") in llm.cache


def test_primary_timeout_then_local_then_rule():
    def route(host, body):
        if host == PRIMARY_HOST:
            raise httpx.ConnectTimeout("slow")
        return chat("로컬 답변")

    fake = Fake(route)
    reply = fake.llm().ask("explain", [{"role": "user", "content": "a"}], text="a")
    assert fake.hosts == [PRIMARY_HOST, "127.0.0.1"]
    assert (reply.source, reply.calls, reply.content) == ("local", 2, "로컬 답변")

    def down(host, body):
        raise httpx.ConnectError("refused")

    fake = Fake(down)
    reply = fake.llm().ask("explain", [{"role": "user", "content": "b"}], text="b")
    assert fake.hosts == [PRIMARY_HOST, "127.0.0.1"] and (reply.source, reply.content, reply.calls) == ("rule", None, 2)


def test_timeouts_and_token_caps_are_applied():
    seen = []

    def spy(request):
        seen.append((request.url.host, request.extensions["timeout"]["read"], json.loads(request.content)["max_tokens"]))
        raise httpx.ReadTimeout("slow")

    llm = LLM(transport=httpx.MockTransport(spy))
    llm.ask("monitor", [{"role": "user", "content": "x"}], text="x")
    assert seen == [(PRIMARY_HOST, 4.0, 20), ("127.0.0.1", 10.0, 20)]
    assert (MAX_TOKENS["intent"], MAX_TOKENS["monitor"], MAX_TOKENS["explain"]) == (120, 20, 160)


def test_sensitive_call_never_reaches_the_primary_url():
    fake = Fake(lambda host, body: chat("로컬 답변"))
    reply = fake.llm().ask("explain", [{"role": "user", "content": "a"}], text="a", sensitive=True)
    assert fake.hosts == ["127.0.0.1"] and reply.source == "local"
    down = Fake(lambda host, body: (_ for _ in ()).throw(httpx.ConnectError("x")))
    reply = down.llm().ask("explain", [{"role": "user", "content": "b"}], text="b", sensitive=True, providers=("primary", "local"))
    assert down.hosts == ["127.0.0.1"] and reply.source == "rule"


def test_no_key_means_no_primary_call(monkeypatch):
    monkeypatch.delenv("HSK_LLM_API_KEY")
    fake = Fake(lambda host, body: chat("x"))
    fake.llm().ask("explain", [{"role": "user", "content": "a"}], text="a")
    assert fake.hosts == ["127.0.0.1"]


def test_environment_overrides_urls_and_model(monkeypatch):
    monkeypatch.setenv("HSK_LLM_PRIMARY_URL", "https://primary.example/v1/")
    monkeypatch.setenv("HSK_LLM_PRIMARY_MODEL", "some-model")
    monkeypatch.setenv("HSK_LLM_LOCAL_URL", "http://local.example:9/v1")
    fake = Fake(lambda host, body: httpx.Response(500))
    fake.llm().ask("explain", [{"role": "user", "content": "a"}], text="a")
    assert fake.hosts == ["primary.example", "local.example"]
    assert fake.requests[0][1]["model"] == "some-model"


def test_queue_limit_answers_busy_after_four_waiters():
    started, release = threading.Event(), threading.Event()

    def slow(host, body):
        started.set()
        release.wait(10)
        return chat("ok")

    fake = Fake(slow)
    llm = fake.llm()
    results = []
    threads = [
        threading.Thread(target=lambda i=i: results.append(llm.ask("explain", [{"role": "user", "content": str(i)}], text=str(i))))
        for i in range(5)
    ]
    threads[0].start()
    assert started.wait(5)
    for t in threads[1:]:
        t.start()
    deadline = time.time() + 5
    while llm.waiting < 4 and time.time() < deadline:
        time.sleep(0.01)
    assert llm.waiting == 4
    busy = llm.ask("explain", [{"role": "user", "content": "late"}], text="late")
    assert busy.busy and busy.source == "rule" and busy.content is None and busy.calls == 0
    release.set()
    for t in threads:
        t.join(10)
    assert len(results) == 5 and all(r.content == "ok" for r in results)


# ---------------------------------------------------------------- monitor

STATUS_TABLE = [  # held-out item -> allowed actions from the execution rules
    ["WAIT"],
    ["RECHECK_STATUS"],
    ["REQUOTE_WITH_APPROVAL", "ASK_USER"],
    ["ASK_USER"],
    ["WAIT"],
    ["ASK_USER"],
    ["REQUOTE_WITH_APPROVAL"],
    ["NOTIFY_EXPIRED"],
    ["WAIT"],
    ["RECHECK_STATUS"],  # expired but the outcome is unknown: still no resubmission
]


def test_rule_actions_table_covers_all_monitor_items():
    items = CASES["monitor"]
    assert len(items) == 10
    allowed = [monitor_mod.rule_actions(i["status"]) for i in items]
    assert allowed == STATUS_TABLE
    for item, actions in zip(items, allowed):
        assert item["expected"] in actions
        if len(actions) == 1:
            assert actions == [item["expected"]]
    # an unknown outcome is never resubmitted, whatever else is true
    assert monitor_mod.rule_actions(dict(items[1]["status"], secondsToExpiry=0)) == ["RECHECK_STATUS"]


def test_single_allowed_action_makes_no_llm_call():
    fake = Fake(lambda h, b: pytest.fail("no call expected"))
    for item in CASES["monitor"]:
        if len(monitor_mod.rule_actions(item["status"])) == 1:
            out = monitor_mod.suggest(item["status"], fake.llm())
            assert (out["llmCalls"], out["source"], out["suggestionOnly"]) == (0, "rule", True)
            assert out["action"] == item["expected"] and out["reason"]
    assert fake.requests == []


def test_llm_chooses_only_among_allowed_actions():
    status = CASES["monitor"][2]["status"]  # reverted: REQUOTE_WITH_APPROVAL or ASK_USER
    fake = Fake(lambda h, b: chat('{"action": "ASK_USER"}', 30, 5))
    out = monitor_mod.suggest(status, fake.llm())
    assert (out["action"], out["source"], out["llmCalls"]) == ("ASK_USER", "gemini", 1)
    body = fake.requests[0][1]
    assert body["max_tokens"] == 20
    assert body["response_format"]["json_schema"]["schema"]["properties"]["action"]["enum"] == ["REQUOTE_WITH_APPROVAL", "ASK_USER"]
    forbidden = Fake(lambda h, b: chat('{"action": "WAIT"}'))
    out = monitor_mod.suggest(status, forbidden.llm())
    assert out["action"] == "REQUOTE_WITH_APPROVAL" and out["source"] == "rule"
    garbage = Fake(lambda h, b: chat("not json"))
    assert monitor_mod.suggest(status, garbage.llm())["action"] == "REQUOTE_WITH_APPROVAL"


def test_monitor_endpoint_builds_the_status_server_side(app, actors):
    fake = Fake(lambda h, b: pytest.fail("a single allowed action needs no LLM"))
    client = client_with(app, fake)
    order_id = place(client, actors[0])
    body = client.post("/agent/monitor", json={"orderId": order_id}).json()
    assert body["action"] == "WAIT" and body["allowed"] == ["WAIT"] and body["suggestionOnly"] is True
    assert body["source"] == "rule" and body["llmCalls"] == 0
    s = body["status"]
    assert set(s) == {"orderState", "secondsToExpiry", "lastSubmission", "approvals", "matchAvailable", "quoteAgeSeconds", "quoteMaxAgeSeconds"}
    assert s["orderState"] == "OPEN" and 3590 <= s["secondsToExpiry"] <= 3600 and s["lastSubmission"] is None
    assert s["approvals"] == {"partialFill": True, "dexFallback": False} and s["quoteMaxAgeSeconds"] == 30
    assert client.post("/agent/monitor", json={"orderId": "0x" + "ab" * 32}).status_code == 404
    assert client.post("/agent/monitor", json={"orderId": "not-a-known-token"}).status_code == 404
    assert client.post("/agent/monitor", json={"orderId": order_id, "status": {}}).status_code == 422
    assert fake.requests == []


def test_monitor_endpoint_ignores_finished_orders(app, actors):
    client = client_with(app, Fake(lambda h, b: pytest.fail("no call")))
    order_id = place(client, actors[0])
    from backend.app.models import tables as db
    from sqlalchemy import update

    with app.state.worker.store.write() as conn:
        conn.execute(update(db.orders).where(db.orders.c.digest == order_id).values(status="FILLED"))
    assert client.post("/agent/monitor", json={"orderId": order_id}).status_code == 409


# ---------------------------------------------------------------- explain

FACTS = {"userType": "retail", "status": "Filled", "order": "SELL 1000 WHSK", "sellerReceived": "80.713128 USDT", "saving": "0.154997 USDT"}
REQUIRED = ["80.713128", "0.154997"]


def test_guard_accepts_clean_text():
    ok, reasons = explain_mod.guard("1000 WHSK를 매도해 80.713128 USDT를 받았고 0.154997 USDT를 아꼈습니다.", FACTS, REQUIRED)
    assert ok and reasons == []


@pytest.mark.parametrize(
    "text,reason",
    [
        ("1000 WHSK를 매도해 80.713128 USDT를 받았고 0.154997 USDT를 아꼈습니다. 수수료는 3 USDT입니다.", "INVENTED_NUMBER"),
        ("1000 WHSK를 매도해 80.713128 USDT를 받았고 0.154998 USDT를 아꼈습니다.", "INVENTED_NUMBER"),
        ("1000 WHSK를 매도해 80.713128 USDT를 받았습니다.", "MISSING_REQUIRED"),
        ("1000 WHSK를 매도해 80.713128 USDT를 받았고 0.154997 USDT를 아꼈습니다. 成功", "FOREIGN_CHARACTER"),
        ("1000 WHSK를 매도해 80.713128 USDT를 받았고 0.154997 USDT를 아꼈습니다. ひらがな", "FOREIGN_CHARACTER"),
        ("1000 WHSK를 매도해 80.713128원을 받았고 0.154997을 아꼈습니다.", "UNIT_WON"),
        ("Sold 1000 WHSK for 80.713128 USDT and saved 0.154997 USDT.", "NOT_KOREAN"),
    ],
)
def test_guard_rejects(text, reason):
    ok, reasons = explain_mod.guard(text, FACTS, REQUIRED)
    assert not ok and reason in reasons


def test_explain_endpoint_returns_the_template_when_the_guard_rejects(app):
    answers = {  # different sizes keep the three requests from sharing one cache entry
        1000: "매도 1000 WHSK 주문이 대기 중이며 최소 0.079 USDT입니다. 예상 수수료는 12 USDT입니다.",  # invented number
        1100: "매도 1100 WHSK 주문이 대기 中이며 최소 0.079 USDT입니다.",  # Chinese character
        1200: "매도 1200 WHSK 주문이 대기 중이며 최소 0.079원입니다.",  # unit won
    }
    fake = Fake(lambda h, b: chat(answers[int(json.loads(user_text(b))["order"].split()[1])]))
    client = client_with(app, fake)
    seen = {}
    for size in answers:
        order_id = place(client, Account.create(), size=size)
        body = client.post("/agent/explain", json={"orderId": order_id}).json()
        assert body["source"] == "rule" and body["guardPassed"] is False and body["llmCalls"] == 1
        assert f"매도 {size} WHSK 주문이 진행 중입니다." in body["text"] and "0.079 USDT/WHSK" in body["text"]
        seen[size] = body["guardReasons"]
    assert seen == {1000: ["INVENTED_NUMBER"], 1100: ["FOREIGN_CHARACTER"], 1200: ["UNIT_WON"]}


def test_explain_endpoint_uses_a_clean_llm_sentence(app, actors):
    fake = Fake(lambda h, b: chat("매도 1000 WHSK 주문이 대기 중이고 가격 기준은 최소 0.079 USDT입니다.", 40, 25))
    client = client_with(app, fake)
    body = client.post("/agent/explain", json={"orderId": place(client, actors[0])}).json()
    assert (body["source"], body["guardPassed"], body["llmCalls"]) == ("gemini", True, 1)
    assert body["text"].startswith("매도 1000 WHSK 주문이 대기 중이고")
    assert fake.requests[0][1]["max_tokens"] == 160 and "response_format" not in fake.requests[0][1]


def test_explain_endpoint_falls_back_without_any_model(app, actors):
    fake = Fake(lambda h, b: (_ for _ in ()).throw(httpx.ConnectError("down")))
    client = client_with(app, fake)
    body = client.post("/agent/explain", json={"orderId": place(client, actors[0])}).json()
    assert body["source"] == "rule" and body["guardPassed"] is None and "1000 WHSK" in body["text"]


def test_template_text_passes_its_own_guard(app, actors):
    client = client_with(app, Fake(lambda h, b: httpx.Response(500)))
    view = client.get("/orders/" + place(client, actors[0])).json()
    facts, required, template = explain_mod.retail_facts(view, int(time.time()))
    assert explain_mod.guard(template, facts, required) == (True, [])
    filled = dict(view, status="FILLED", netSavingMicroUSDT="154997")
    facts, required, template = explain_mod.retail_facts(filled, int(time.time()))
    assert "0.154997" in required and explain_mod.guard(template, facts, required) == (True, [])


# ---------------------------------------------------------------- institutional: sensitive path

def place_institutional(client, price=7_000_000):
    owner = Account.create()
    session = client.post("/institutional/sessions", json={"signer": owner.address, "purpose": "preorder"}).json()
    order = private_intent(
        session["scope"], "A", "Buy", 10000, price, session["expires"], timing="LIMIT",
        peers=list(PEERS), routes=["Institution", "Market Maker"], rfq=[],
    )
    envelope = seal(signed(order, owner), session["publicKey"]).hex()
    headers = {"Authorization": "Bearer " + session["token"]}
    view = client.post("/institutional/preorders", json={"ciphertext": envelope}, headers=headers).json()
    return session["token"], view


def test_institutional_calls_stay_local_and_carry_no_order_values(app):
    fake = Fake(lambda host, body: chat("기관 조건 주문이 진행 중입니다."))
    client = client_with(app, fake)
    token, view = place_institutional(client)
    assert view["status"] == "OPEN"
    monitor = client.post("/agent/monitor", json={"orderId": token}).json()
    assert monitor["action"] == "WAIT" and monitor["llmCalls"] == 0
    body = client.post("/agent/explain", json={"orderId": token}).json()
    assert PRIMARY_HOST not in fake.hosts and fake.hosts == ["127.0.0.1"]
    sent = json.loads(user_text(fake.requests[0][1]))  # status codes and counts only
    assert sent == {"userType": "institutional", "status": "Pending", "expiresIn": sent["expiresIn"]}
    assert sent["expiresIn"].endswith(" seconds") and "limitPrice" not in sent and "result" not in sent
    assert fake.requests[0][2] is None  # no Authorization header was sent to the local server
    assert token not in json.dumps(body) and token not in json.dumps(monitor)
    facts, required, _ = explain_mod.institutional_facts(view, int(time.time()))
    assert set(facts) <= {"userType", "status", "routes", "expiresIn"}


# ---------------------------------------------------------------- trace and key hygiene

def test_one_trace_id_and_the_key_never_leaks(app, actors, tmp_path, monkeypatch):
    log = tmp_path / "agent.jsonl"
    monkeypatch.setenv("HSK_ORDER_LOG", str(log))

    def route(host, body):
        if body["max_tokens"] == 120:
            return chat(json.dumps(BY_TEXT["WHSK 5천 개, 0.08보다 싸면 살게. 3시간 동안만."]), 300, 40)
        return chat("매도 1000 WHSK 주문이 대기 중이고 가격 기준은 최소 0.079 USDT입니다.", 60, 30)

    fake = Fake(route)
    client = client_with(app, fake)
    order_id = place(client, actors[0])
    responses = [
        client.post("/agent/intent", json={"text": "WHSK 5천 개, 0.08보다 싸면 살게. 3시간 동안만."}),
        client.post("/agent/monitor", json={"orderId": order_id}),
        client.post("/agent/explain", json={"orderId": order_id}),
    ]
    traces = [r.json()["traceId"] for r in responses]
    assert len(set(traces)) == 3
    assert fake.requests[0][2] == "Bearer " + KEY  # the key was used for the primary call
    assert all(KEY not in r.text and KEY not in json.dumps(dict(r.headers)) for r in responses)
    assert KEY not in client.get("/metrics").text and KEY not in client.get("/agent/events").text
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert KEY not in log.read_text(encoding="utf-8")
    agent_rows = [r for r in rows if r["environment"] == "LLM agent"]
    for trace in traces:
        events = [r["event"] for r in agent_rows if r["trace_id"] == trace]
        assert events == ["AI_PROPOSAL", "RULE_CHECK"], events
    intent_rows = {r["event"]: r for r in agent_rows if r["trace_id"] == traces[0]}
    assert intent_rows["AI_PROPOSAL"]["source"] == "gemini" and intent_rows["AI_PROPOSAL"]["llmCalls"] == 1
    assert (intent_rows["AI_PROPOSAL"]["promptTokens"], intent_rows["AI_PROPOSAL"]["completionTokens"]) == (300, 40)
    assert intent_rows["RULE_CHECK"]["flagged"] == ["whskAmount"] and intent_rows["RULE_CHECK"]["inferred"] == ["side"]
    monitor_rows = {r["event"]: r for r in agent_rows if r["trace_id"] == traces[1]}
    assert monitor_rows["RULE_CHECK"]["allowed"] == ["WAIT"]
    explain_rows = {r["event"]: r for r in agent_rows if r["trace_id"] == traces[2]}
    assert explain_rows["RULE_CHECK"]["guardPassed"] is True
    decision = client.post("/agent/decision", json={"traceId": traces[0], "decision": "applied"})
    assert decision.json() == {"recorded": True}
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert [r["event"] for r in rows if r["trace_id"] == traces[0] and r["environment"] == "LLM agent"] == [
        "AI_PROPOSAL", "RULE_CHECK", "USER_DECISION",
    ]
    assert client.post("/agent/decision", json={"traceId": "x", "decision": "applied"}).status_code == 422
    assert KEY not in log.read_text(encoding="utf-8")


def test_key_is_not_kept_on_the_client_object():
    fake = Fake(lambda h, b: chat("ok"))
    llm = fake.llm()
    llm.ask("explain", [{"role": "user", "content": "a"}], text="a")
    assert KEY not in repr(vars(llm)) and KEY not in repr(llm.cache)


# ---------------------------------------------------------------- portability

def test_ollama_host_is_configurable(monkeypatch):
    assert ollama_chat_url() == "http://127.0.0.1:11434/api/chat"
    monkeypatch.setenv("OLLAMA_HOST", "172.30.0.1:11500")
    assert ollama_chat_url() == "http://172.30.0.1:11500/api/chat"
    monkeypatch.setenv("OLLAMA_HOST", "http://host.docker.internal")
    assert ollama_chat_url() == "http://host.docker.internal:11434/api/chat"


def test_normalize_collapses_whitespace():
    assert normalize("  a \n b\t") == "a b"
