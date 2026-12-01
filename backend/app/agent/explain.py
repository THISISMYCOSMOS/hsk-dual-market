"""Explanation: a fixed Korean template first; an LLM rephrase is used only if it passes the guard."""

import json
import re
from decimal import Decimal

from .llm import LLM

EXPLAIN_SYSTEM = (
    "Explain the order result to the user in 2-3 Korean sentences. Use only the given facts. "
    "Copy every number together with its unit exactly as written (for example '80.713128 USDT'). "
    "Do not calculate new numbers, do not convert currencies, and do not use the unit 원."
)
NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
FOREIGN = re.compile("[぀-ヿ一-鿿]")
STATUS_EN = {"OPEN": "Pending", "FILLED": "Filled", "EXPIRED": "Expired", "RESERVED": "Matching",
             "PENDING_CONFIRMATION": "Confirming", "CANCELLED": "Cancelled", "UNFILLED": "Unfilled"}

# The guard fails toward the template: any number word that is not in the facts rejects the model's text.
# These ordinary words contain a numeral character and are masked before the check.
SAFE_WORDS = ("만료", "만기", "이상", "이하", "이내", "이후", "이전", "일부", "일시", "천천히", "백업")
SINO, UNITS, COUNTERS = "일이삼사오육칠팔구", "십백천만억조", "개|번|건|곳|명|시간|분"
# a numeral word before one of these is a quantity the facts do not contain (오 초, 삼 일, 오 USDT, 십 %)
# A Hangul unit must end the word or be followed by a particle, so "이 주문" (this order) is not "2 weeks".
MEASURES = r"(?:초|일|주|달|개월|년|원)(?:(?![가-힣])|(?=[입이은는을를의에간도만씩째]))|USDT|WHSK|HSK|%"
KOREAN_NUMBER = re.compile(
    rf"[{SINO}{UNITS}]*[{UNITS}][{SINO}{UNITS}]*"  # 십 백 천 만 억 조, alone or in a run: 삼천, 이만 오천, 총삼천
    rf"|[{SINO}]+\s?(?:{COUNTERS})"  # 삼 개, 오분
    rf"|(?<![가-힣])[{SINO}{UNITS}]+\s?(?:{MEASURES})"  # a standalone numeral word: 오 초, 삼 일, 오 USDT
    r"|하나|둘|셋|넷|다섯|여섯|일곱|여덟|아홉|열"  # native numerals
    r"|하루|이틀|사흘|나흘|스무|서른|마흔|쉰"  # native day and tens words
    rf"|(?:한|두|세|네)\s?(?:{COUNTERS}|{MEASURES})"
)
ENGLISH_NUMBER = re.compile(
    r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
    r"seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million)\b"
    r"|(?<![0-9A-Za-z])\d[\d,]*(?:\.\d+)?\s?[kKmM](?![A-Za-z])",  # 1000k, 1000k를: only an ASCII letter ends the suffix
    re.I,
)


def plain(n):
    n = Decimal(n).quantize(Decimal("1e-8")).normalize()
    return format(n, "f")


def number_words(text, facts_text):
    """(Korean, English) number words in the text that the facts do not contain."""
    for word in SAFE_WORDS:
        text = text.replace(word, " ")
    lower = facts_text.lower()
    korean = [w for w in (m.group() for m in KOREAN_NUMBER.finditer(text)) if w not in facts_text]
    english = [w for w in (m.group() for m in ENGLISH_NUMBER.finditer(text)) if w.lower() not in lower]
    return korean, english


def guard(text, facts, required):
    """Return (passed, reasons). Rules: no number absent from the facts, required numbers present,
    no number word the facts do not contain, no Chinese or Japanese characters, no unit 원, Korean text."""
    facts_text = facts if isinstance(facts, str) else json.dumps(facts, ensure_ascii=False)
    clean = lambda s: s.replace(",", "")
    allowed = {clean(n) for n in NUM.findall(facts_text)}
    shown = {clean(n) for n in NUM.findall(text)}  # whole numeric tokens: "1" is not found in "1000"
    invented = sorted(n for n in shown if n not in allowed)
    # a required value may carry a unit or words ("4,196,700 HKD", "3 hours 20 minutes"): every number in it must be shown
    missing = [m for m in required if (tokens := [clean(n) for n in NUM.findall(m)]) and any(t not in shown for t in tokens)]
    korean, english = number_words(text, facts_text)
    reasons = []
    if invented:
        reasons.append("INVENTED_NUMBER")
    if korean:
        reasons.append("KOREAN_NUMBER")
    if english:
        reasons.append("ENGLISH_NUMBER")
    if missing:
        reasons.append("MISSING_REQUIRED")
    if FOREIGN.search(text):
        reasons.append("FOREIGN_CHARACTER")
    if "원" in text and "원" not in facts_text:
        reasons.append("UNIT_WON")
    if not re.search(r"[가-힣]", text):
        reasons.append("NOT_KOREAN")
    return not reasons, reasons


def explain(facts, required, template, llm: LLM, *, sensitive=False, providers=None):  # providers None: llm.ORDER
    out = dict(text=template, source="rule", guardPassed=None, guardReasons=[], llmCalls=0, latencyMs=0,
               busy=False, usage=dict(prompt=0, completion=0), failures=[])
    text = json.dumps(facts, ensure_ascii=False, sort_keys=True)
    reply = llm.ask(
        "explain",
        [{"role": "system", "content": EXPLAIN_SYSTEM}, {"role": "user", "content": text}],
        text=text, sensitive=sensitive, providers=providers,
    )
    out.update(llmCalls=reply.calls, latencyMs=reply.latency_ms, busy=reply.busy, usage=reply.usage,
               failures=reply.failures)
    if reply.content is None:
        return out
    passed, reasons = guard(reply.content.strip(), facts, required)
    out.update(guardPassed=passed, guardReasons=reasons)
    if passed:
        out.update(text=reply.content.strip(), source=reply.source)
    return out


def retail_facts(view, now):
    """Facts with units from the stored order. Returns (facts, required numbers, Korean template)."""
    body, status = view["order"], view["status"]
    sell = body["kind"] == "EXACT_IN"
    quantity = Decimal(body["fixedAmount"]) / 10**18
    limit = Decimal(body["limitAmount"]) / 10**6 / quantity
    left = Decimal(view["remaining"]) / 10**18
    side, relation = ("매도", "이상") if sell else ("매수", "이하")
    facts = {
        "userType": "retail",
        "status": STATUS_EN.get(status, status),
        "order": f"{'SELL' if sell else 'BUY'} {plain(quantity)} WHSK",
        "limit": f"{'minimum' if sell else 'maximum'} {plain(limit)} USDT per WHSK",
    }
    required = [plain(quantity), plain(limit)]
    subject = f"{side} {plain(quantity)} WHSK 주문"
    price = f"가격 기준은 {plain(limit)} USDT/WHSK {relation}입니다."
    if status == "FILLED":
        text = f"{subject}이 체결되었습니다. {price}"
        if view.get("netSavingMicroUSDT"):
            saving = plain(Decimal(view["netSavingMicroUSDT"]) / 10**6)
            facts["netSaving"] = f"{saving} USDT"
            required.append(saving)
            text += f" 순절감액은 {saving} USDT입니다."
    elif status in ("EXPIRED", "UNFILLED"):
        text = f"{subject}이 체결되지 않고 종료되었습니다. {price}"
    elif status == "CANCELLED":
        text = f"{subject}이 취소되었습니다. {price}"
    else:
        seconds = max(0, int(body["expiry"]) - now)
        facts["expiresIn"] = f"{seconds} seconds"
        facts["remaining"] = f"{plain(left)} WHSK"
        text = f"{subject}이 진행 중입니다. {price} 만료까지 {seconds}초 남았고 남은 수량은 {plain(left)} WHSK입니다."
    return facts, required, text


def institutional_facts(view, now):
    """Status codes and counts only. No price or quantity of the order."""
    status = view["status"]
    facts = {"userType": "institutional", "status": STATUS_EN.get(status, status)}
    required = []
    if status == "FILLED":
        legs = len(view["result"]["legs"])
        facts["routes"] = f"{legs} routes"
        required.append(str(legs))
        text = f"기관 주문이 체결되었습니다. 체결 경로는 {legs}개입니다."
    elif status == "OPEN":
        seconds = max(0, int(view["expiry"]) - now)
        facts["expiresIn"] = f"{seconds} seconds"
        text = f"기관 주문이 진행 중입니다. 만료까지 {seconds}초 남았습니다."
    else:
        text = "기관 주문이 체결되지 않고 종료되었습니다."
    return facts, required, text
