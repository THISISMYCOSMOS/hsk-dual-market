"""Review fixes R1-R3 (llm-fixes3): the intent shortcut and the explanation guard. No network: MockTransport only."""

import time

import httpx
import pytest

from backend.app.agent import explain as explain_mod
from backend.app.agent import intent_llm
from backend.app.agent.llm import LLM, reset_cooldown

FACTS = {"userType": "retail", "status": "Filled", "order": "SELL 1000 WHSK", "routes": "1 routes",
         "sellerReceived": "80.713128 USDT", "limit": "minimum 0.08 USDT per WHSK"}
REQUIRED = ["1000", "80.713128", "0.08"]
TEMPLATE = "1000 WHSK 주문이 체결되었습니다. 80.713128 USDT를 받았습니다. 가격 기준은 0.08 USDT/WHSK 이상입니다."


@pytest.fixture(autouse=True)
def env(monkeypatch):
    for name in ("HSK_LLM_PRIMARY_URL", "HSK_LLM_PRIMARY_MODEL", "HSK_LLM_LOCAL_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HSK_LLM_API_KEY", "test-key-fixes3")
    reset_cooldown()
    yield
    reset_cooldown()


def dead():
    calls = []

    def handler(request):
        calls.append(request.url.host)
        return httpx.Response(500)

    return LLM(transport=httpx.MockTransport(handler)), calls


# ---------------------------------------------------------------- R1: USDT is not filler

@pytest.mark.parametrize("text", [
    "WHSK 400 USDT 매수, 0.08 USDT 이하",
    "sell WHSK 400 USDT, 0.08 USDT 이상",
    "WHSK 400 USDT에 매도, 0.08 USDT 이상",
])
def test_r1_a_free_standing_usdt_disables_the_shortcut(text):
    llm, calls = dead()
    d = intent_llm.draft(text, llm)
    assert calls, "the sentence must reach the model"
    assert d["llmError"] == "UNAVAILABLE" and "whskAmount" in d["flagged"], d


@pytest.mark.parametrize("text", [
    "WHSK 400개 매도, 0.08 USDT 이상",
    "WHSK 1,000개 매수 0.079 USDT 이하 2시간",
])
def test_r1_the_price_phrase_still_takes_the_shortcut(text):
    llm, calls = dead()
    d = intent_llm.draft(text, llm)
    assert calls == [] and d["llmCalls"] == 0 and d["source"] == "rule" and d["flagged"] == []


# ---------------------------------------------------------------- R2: numeral words before units

def test_r2_the_clean_template_still_passes():
    assert explain_mod.guard(TEMPLATE, FACTS, REQUIRED) == (True, [])


@pytest.mark.parametrize("tail", [
    "만료까지 오 초 남았습니다.",
    "수수료는 오 USDT입니다.",
    "만료까지 일 초",
    "삼 일 남음",
    "만료까지 이틀 남았습니다.",
    "스무 개 경로로 나뉩니다.",
    "수수료는 thirty USDT입니다.",
])
def test_r2_numeral_words_before_units_are_rejected(tail):
    ok, reasons = explain_mod.guard(TEMPLATE + " " + tail, FACTS, REQUIRED)
    assert not ok and ("KOREAN_NUMBER" in reasons or "ENGLISH_NUMBER" in reasons), (tail, reasons)


def test_r2_a_numeral_word_in_the_facts_is_allowed():
    facts = dict(FACTS, note="이틀")
    assert explain_mod.guard(TEMPLATE + " 이틀 기준입니다.", facts, REQUIRED) == (True, [])


# ---------------------------------------------------------------- R3: k/m suffix followed by a particle

@pytest.mark.parametrize("text", [
    "1000 WHSK 중 1000k를 매도했습니다. 0.08 USDT 이상.",
    "1000K개를 매도, 0.08 USDT 이상",
])
def test_r3_a_k_suffix_before_a_korean_particle_is_rejected(text):
    ok, reasons = explain_mod.guard(text, FACTS, ["1000", "0.08"])
    assert not ok and "ENGLISH_NUMBER" in reasons, reasons
