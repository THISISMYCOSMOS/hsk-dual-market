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


def plain(n):
    n = Decimal(n).quantize(Decimal("1e-8")).normalize()
    return format(n, "f")


def guard(text, facts, required):
    """Return (passed, reasons). Rules: no number absent from the facts, required numbers present,
    no Chinese or Japanese characters, no unit 원, Korean text."""
    facts_text = facts if isinstance(facts, str) else json.dumps(facts, ensure_ascii=False)
    clean = lambda s: s.replace(",", "")
    allowed = {clean(n) for n in NUM.findall(facts_text)}
    invented = sorted(n for n in {clean(n) for n in NUM.findall(text)} if n not in allowed)
    missing = [m for m in required if re.search(r"\d", m) and clean(m) not in clean(text)]
    reasons = []
    if invented:
        reasons.append("INVENTED_NUMBER")
    if missing:
        reasons.append("MISSING_REQUIRED")
    if FOREIGN.search(text):
        reasons.append("FOREIGN_CHARACTER")
    if "원" in text and "원" not in facts_text:
        reasons.append("UNIT_WON")
    if not re.search(r"[가-힣]", text):
        reasons.append("NOT_KOREAN")
    return not reasons, reasons


def explain(facts, required, template, llm: LLM, *, sensitive=False, providers=("primary", "local")):
    out = dict(text=template, source="rule", guardPassed=None, guardReasons=[], llmCalls=0, latencyMs=0,
               busy=False, usage=dict(prompt=0, completion=0))
    text = json.dumps(facts, ensure_ascii=False, sort_keys=True)
    reply = llm.ask(
        "explain",
        [{"role": "system", "content": EXPLAIN_SYSTEM}, {"role": "user", "content": text}],
        text=text, sensitive=sensitive, providers=providers,
    )
    out.update(llmCalls=reply.calls, latencyMs=reply.latency_ms, busy=reply.busy, usage=reply.usage)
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
    price = f"가격 조건은 {plain(limit)} USDT/WHSK {relation}입니다."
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
        text = f"기관 조건 주문이 체결되었습니다. 체결 경로는 {legs}개입니다."
    elif status == "OPEN":
        seconds = max(0, int(view["expiry"]) - now)
        facts["expiresIn"] = f"{seconds} seconds"
        text = f"기관 조건 주문이 진행 중입니다. 만료까지 {seconds}초 남았습니다."
    else:
        text = "기관 조건 주문이 체결되지 않고 종료되었습니다."
    return facts, required, text
