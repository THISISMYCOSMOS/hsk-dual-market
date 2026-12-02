"""Bind read-only simulation inputs to the question, current form, or prior turn."""

from dataclasses import dataclass, field
from decimal import Decimal
import re

from .guardrails import refusal

POOL = r"풀|유동성|WHSK\s*/\s*USDT|\bpool\b|\bliquidity\b|\bhsk\s*swap\b|\bhash\s*key\s*chain\b"
SIDE = {"SELL": r"매도|판매|팔(?:면|고|아|기|도록)|\bsell(?:ing)?\b",
        "BUY": r"매수|구매|사(?:면|고|기|도록)|\bbuy(?:ing)?\b"}
AMOUNT = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]{1,18})?"
QUANTITIES = re.compile(rf"(?<![-\d.,])({AMOUNT})\s*(WHSK(?![A-Za-z0-9])|개)", re.I)
UPDATES = r"다시|갱신|새로고침|\brefresh\b"
ROUTES = r"직접\s*체결|최적|효율|경로\s*비교|서비스\s*수수료.*(?:까지|가능)|\b(?:routes?\b|optimi[sz])"
TRADE = r"얼마나\s*받|얼마\s*받|얼마.*(?:나와|들어|받아)|예상|시뮬레이션|\bwhat happens if\b|\b(?:simulate|quote|receive|pay)\b"
IMPACT = r"가격\s*충격|슬리피지|\b(?:price impact|slippage)\b"
ACTIVITY = r"거래량|거래대금|스왑\s*건수|마지막\s*(?:거래|스왑)|\b(?:volume|activity|swaps?)\b"
RISK = r"위험|유동성.*충분|유동성.*부족|\brisk\b|\benough liquidity\b"
ORDER = r"미체결|체결됐|체결된|체결\s*(?:가격|수량|결과|내역)|왜.*안\s*됐|정산|내\s*주문|\b(?:order status|settlement|fill history|filled)\b"
BODY_CHANGE = r"설정|바꿔|바꾸|변경|주문\s*초안|하고\s*싶|팔고\s*싶|사고\s*싶|\b(?:draft|set|place an order)\b"
DEX_OFF = r"(?:(?<![A-Za-z0-9])DEX(?![A-Za-z0-9])|덱스).{0,14}(?:제외|없이|빼(?:고|서|면|줘|주)|사용하지\s*않|사용\s*안|금지)|\b(?:without|exclude|no)\s+DEX\b"
DEX_ON = r"(?:(?<![A-Za-z0-9])DEX(?![A-Za-z0-9])|덱스).{0,14}(?:포함|허용)|\b(?:include|allow)\s+DEX\b"
FORM_TERMS = {"limitPrice": "price", "maxCost": "fee", "maxServiceFee": "serviceFee",
              "minSaving": "saving", "allowPartial": "allowPartial"}
CASH_PATTERNS = {
    # English "minimum/maximum" needs the word "price": "a minimum of 80 USDT" is a total, not a per-WHSK limit.
    "limitPrice": r"(?:지정가|최소|최대|\blimit(?: price)?|\b(?:minimum|maximum) price)\s*(?:를|을|to|of)?\s*({amount})\s*USDT",
    "maxServiceFee": r"(?:최대\s*)?서비스\s*수수료(?:\s*한도)?\s*(?:를|을|to)?\s*({amount})",
    "maxCost": r"(?:최대\s*비용|max(?:imum)? cost)\s*(?:를|을|to)?\s*({amount})",
    "minSaving": r"(?:최소\s*(?:순)?절감액|min(?:imum)? savings)\s*(?:를|을|to)?\s*({amount})",
}


def matches(pattern, text):
    return bool(re.search(pattern, text, re.I))


def number(value, *, max_value=10_000_000, allow_zero=False):
    if not isinstance(value, str) or not re.fullmatch(AMOUNT, value):
        return None
    amount = Decimal(value.replace(",", ""))
    return format(amount.normalize(), "f") if (0 < amount <= max_value or allow_zero and amount == 0) else None


def request_side(text):
    positive = [side for side, pattern in SIDE.items() if matches(pattern, text)]
    return positive[0] if len(positive) == 1 else None


def quantities(text):
    values = [value for raw, _ in QUANTITIES.findall(text) if (value := number(raw))]
    if values:
        return values[:3]
    match = re.search(rf"수량\s*(?:을|를)?\s*({AMOUNT})|\b(?:amount|quantity)\s*(?:to\s*)?({AMOUNT})", text, re.I)
    value = number(match[1] or match[2]) if match else None
    return [value] if value else []


def cash_terms(text):
    terms = {}
    for label, pattern in CASH_PATTERNS.items():
        found = re.search(pattern.format(amount=AMOUNT), text, re.I)
        value = number(found[1], allow_zero=label != "limitPrice") if found else None
        if value is not None:
            terms[label] = value
    return terms


@dataclass
class Turn:
    tools: dict = field(default_factory=dict)
    terms: dict | None = None
    question: str | None = None
    refused: str | None = None


def plan(data, previous=None):
    text, form = data.text.strip(), data.current
    if reason := refusal(text, data.walletAddress):
        return Turn(refused=reason)
    refresh = data.forceRefresh or matches(UPDATES, text)
    prior = previous or {}
    if data.context != "retail":
        return Turn({"read_order": {}} if matches(ORDER, text) else {"respond_to_order_question": {}})

    requested = quantities(text)
    amount = requested or prior.get("quantities") or []
    explicit_side = request_side(text)
    side = explicit_side or prior.get("side") or form.get("side")
    side = side if side in {"BUY", "SELL"} else None
    dex_change = False if matches(DEX_OFF, text) else True if matches(DEX_ON, text) else None

    if matches(r"\bTWAP\b|시간\s*가중", text):
        minutes = 1440 if matches(r"24\s*(?:h|시간)|하루", text) else 60 if matches(r"1\s*(?:h|시간)", text) else 30 if matches(r"30\s*(?:m|분)", text) else 5
        return Turn({"get_pool_twap": {"minutes": minutes, "refresh": refresh}})
    if matches(r"외부.*(?:가격|시장)|거래소.*(?:괴리|비교)|\b(?:price gap|external market)\b", text):
        return Turn({"get_market_price_gap": {"refresh": refresh}})
    if matches(RISK, text) and not matches(r"위험\s*(?:성향|도)|risk tolerance", text):
        return Turn({"analyze_pool_risk": {"side": side or "SELL", "quantities": amount or ["1000"], "refresh": refresh}})
    if matches(ORDER, text) and not matches(ROUTES, text) and not matches(BODY_CHANGE, text):
        return Turn({"read_order": {}})
    if matches(r"지갑|잔액|목표|부족액|\b(?:wallet|balance|funding|goal)\b", text) and not matches(POOL, text):
        return Turn({"read_wallet": {}})
    if matches(ACTIVITY, text):
        hours = 168 if matches(r"7\s*(?:d|일)|168\s*(?:h|시간)|일주일", text) else 1 if matches(r"(?<!\d)1\s*(?:h(?![a-z])|시간)|한\s*시간", text) else 24
        return Turn({"get_pool_activity": {"hours": hours, "refresh": refresh}}, {"topic": "activity", "hours": hours})

    route_request = matches(ROUTES, text) or dex_change is not None and bool(amount)
    follow_up = prior.get("topic") in {"routes", "quote"} and (bool(requested) or refresh or dex_change is not None)
    draft_request = matches(BODY_CHANGE, text) and (explicit_side or matches(r"지정가|부분\s*체결|수량|만료", text))
    new_draft = bool(cash_terms(text).get("limitPrice") and matches(r"설정|주문\s*초안|등록|\b(?:draft|set up|prepare)\b", text))
    if draft_request and not (matches(TRADE, text) or route_request or follow_up and not new_draft):
        return Turn({"prepare_order": {}})
    if route_request or (matches(TRADE, text) and (requested or explicit_side)) or matches(IMPACT, text) or follow_up:
        topic = "routes" if route_request or (follow_up and prior.get("topic") == "routes") else "quote"
        if not amount and topic == "routes" and (chosen := number(form.get("amount"))):
            amount = [chosen]
        if not side or not amount:
            return Turn(question="견적에 사용할 WHSK 수량과 매수·매도 방향을 알려 주세요.")
        allowed = dex_change if dex_change is not None else prior.get("allowDex", form.get("allowDex", False))
        previous_terms = {key: prior[key] for key in FORM_TERMS if key in prior}
        form_terms = {key: form[field] for key, field in FORM_TERMS.items() if field in form}
        comparison = {**form_terms, **previous_terms, **cash_terms(text), "side": side,
                      "amount": amount[0], "allowDex": allowed}
        terms = {"topic": topic, "quantities": amount, **comparison}
        tools = {"get_price_impact": {"side": side, "quantities": amount, "refresh": refresh}} if topic == "quote" else {
            "compare_execution_routes": comparison}
        return Turn(tools, terms)

    pool_follow_up = prior.get("topic") in {"pool", "activity"} and matches(r"수수료|가격|그럼|지금은|다시|\brefresh\b", text)
    if matches(POOL, text) or matches(r"현재\s*(?:가격|시세)|\bspot price\b", text) or pool_follow_up:
        if pool_follow_up and prior.get("topic") == "activity" and refresh:
            return Turn({"get_pool_activity": {"hours": prior["hours"], "refresh": refresh}}, prior)
        tools = {"get_pool_state": {"refresh": refresh}}
        if matches(r"상황|풀\s*상태|요약|\bdoing right now\b|\boverview\b|\bconditions\b", text):
            tools["get_pool_activity"] = {"hours": 24, "refresh": refresh}
            tools["get_price_impact"] = {"side": side or "SELL", "quantities": ["1000"], "refresh": refresh}
        return Turn(tools, {"topic": "pool"})
    return Turn({"respond_to_order_question": {}})
