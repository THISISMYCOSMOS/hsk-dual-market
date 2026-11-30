"""Intent agent: rule parser first, LLM only when the rules cannot be trusted alone.

The result is a draft. The user still reviews the order and signs it.
"""

import json
import re
from decimal import Decimal, InvalidOperation

from .intent import Intent, parse_user_intent
from .llm import LLM, parse_json

FIELDS = ["side", "whskAmount", "price", "priceRelation", "hours", "allowPartial"]
INTENT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["side", "whskAmount", "price", "priceRelation", "hours", "allowPartial"],
    "properties": {
        "side": {"enum": ["BUY", "SELL", None]},
        "whskAmount": {"type": ["string", "null"]},
        "price": {"type": ["string", "null"]},
        "priceRelation": {"enum": ["이상", "이하", None]},
        "hours": {"type": ["string", "null"]},
        "allowPartial": {"type": ["boolean", "null"]},
    },
}
INTENT_SYSTEM = (
    "Convert the user's trading request into JSON. Fields: side (BUY or SELL), "
    "whskAmount (WHSK quantity as a decimal string), price (USDT per WHSK as a decimal string), "
    "priceRelation (이상 for a minimum, 이하 for a maximum), hours (order lifetime in hours), "
    "allowPartial (true or false). Use null for anything the user did not state. Never guess."
)
FEW_SHOT_SYSTEM = INTENT_SYSTEM + (
    " Rules: 사다/사고/매수/buy means BUY; 팔다/팔고/매도/sell means SELL. "
    "Convert Korean number words to digits (천=1000, 만=10000). "
    "A lower bound on price (이상, 최소, minimum, '보다 낮으면 안 됨') is 이상; an upper bound (이하, 최대, maximum, '보다 비싸면 안 됨') is 이하. "
    "If the quantity is relative (절반, 전부, 일부) it is unknown: use null. "
    "allowPartial is null unless the user explicitly allows or forbids partial fills."
)
SHOTS = [
    ("WHSK 2,500개 매수, 0.079 USDT 이하, 4시간", {"side": "BUY", "whskAmount": "2500", "price": "0.079", "priceRelation": "이하", "hours": "4", "allowPartial": None}),
    ("WHSK 만 개 팔래. 0.083보다 싸게는 안 팔아. 부분 체결 괜찮아", {"side": "SELL", "whskAmount": "10000", "price": "0.083", "priceRelation": "이상", "hours": None, "allowPartial": True}),
    ("buy some WHSK, whatever I can get within a day", {"side": "BUY", "whskAmount": None, "price": None, "priceRelation": None, "hours": "24", "allowPartial": None}),
]

# Anything below means the regex may have read only part of the sentence.
KOREAN_NUMBER = re.compile(r"(?:(?<![가-힣])|(?<=\d))[일이삼사오육칠팔구십백천만억]+(?![가-힣])")
RELATIVE_AMOUNT = re.compile(r"절반|반만|전부|전량|모두|(?<![가-힣])다\s*(?:팔|사|매도|매수)|일부|\ball\b|\bhalf\b|\bsome\b", re.I)
UNCOVERED_BOUND = re.compile(
    r"최소|최대|넘|밑|보다|까지|미만|초과|floor|ceiling|min(?:imum)?|max(?:imum)?|at least|at most|no less|no more|"
    r"under|over|above|below|higher|lower|\bor\b",
    re.I,
)
UNCOVERED_TIME = re.compile(r"\d\s*분|하루|이틀|사흘|일간|\d\s*(?:h|hr|hrs|hour|hours|d|day|days)\b|within|valid|expire", re.I)
UNCOVERED_PARTIAL = re.compile(r"partial|분할|일부", re.I)
NO_PRICE = re.compile(r"가격\s*(?:은\s*)?(?:상관\s*없|무관)|시장가|시세\s*(?:로|대로)|at\s+market|market\s+price|no\s+(?:limit|price)", re.I)


def has_price(rule):
    return rule["price"] is not None and rule["priceRelation"] is not None


def rule_sufficient(text, rule):
    """True when the regex result can be returned without asking an LLM."""
    if rule["side"] is None or rule["whskAmount"] is None:
        return False
    if not (has_price(rule) or (rule["price"] is None and NO_PRICE.search(text))):
        return False
    if KOREAN_NUMBER.search(text) or RELATIVE_AMOUNT.search(text) or UNCOVERED_BOUND.search(text):
        return False
    if rule["hours"] is None and UNCOVERED_TIME.search(text):
        return False
    if rule["allowPartial"] is None and UNCOVERED_PARTIAL.search(text):
        return False
    return True


def positive_decimal(value):
    try:
        number = Decimal(str(value).replace(",", ""))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() and number > 0 else None


def validate(data):
    """Return the six validated fields, or None when the model output violates the schema."""
    if not isinstance(data, dict) or set(data) != set(FIELDS):
        return None
    out = {}
    if data["side"] not in ("BUY", "SELL", None):
        return None
    out["side"] = data["side"]
    for name in ("whskAmount", "price"):
        value = data[name]
        if value is None:
            out[name] = None
            continue
        if isinstance(value, bool) or not isinstance(value, (str, int, float)) or positive_decimal(value) is None:
            return None
        out[name] = str(value).replace(",", "")
    if data["priceRelation"] not in ("이상", "이하", None):
        return None
    out["priceRelation"] = data["priceRelation"]
    hours = data["hours"]
    out["hours"] = None
    if hours is not None:
        if isinstance(hours, bool) or not isinstance(hours, (str, int, float)):
            return None
        number = positive_decimal(hours)
        if number is not None and number == number.to_integral_value():
            out["hours"] = str(int(number))
    if data["allowPartial"] not in (True, False, None):
        return None
    out["allowPartial"] = data["allowPartial"]
    return out


def same(field, a, b):
    if field in ("whskAmount", "price"):
        x, y = positive_decimal(a), positive_decimal(b)
        return x == y if x is not None and y is not None else a == b
    if field == "hours":
        return str(a) == str(b)
    return a == b


def messages(text):
    out = [{"role": "system", "content": FEW_SHOT_SYSTEM}]
    for question, answer in SHOTS:
        out += [{"role": "user", "content": question}, {"role": "assistant", "content": json.dumps(answer, ensure_ascii=False)}]
    return out + [{"role": "user", "content": text}]


def draft(text, llm: LLM, *, providers=("primary", "local"), force_llm=False):
    rule = parse_user_intent(Intent(text=text))
    base = {f: rule[f] for f in FIELDS}
    result = dict(fields=base, flagged=[], inferred=[], source="rule", llmCalls=0, latencyMs=0,
                  requiresConfirmation=True, busy=False, usage=dict(prompt=0, completion=0), llmError=None)
    if not force_llm and rule_sufficient(text, rule):
        return result
    reply = llm.ask("intent", messages(text), text=text, schema=INTENT_SCHEMA, providers=providers)
    result.update(llmCalls=reply.calls, latencyMs=reply.latency_ms, busy=reply.busy, usage=reply.usage)
    if reply.content is None:
        result["llmError"] = "BUSY" if reply.busy else "UNAVAILABLE"
        return result
    fields = validate(parse_json(reply.content))
    if fields is None:
        result["llmError"] = "INVALID_SCHEMA"
        return result
    result.update(
        fields=fields,
        source=reply.source,
        flagged=[f for f in FIELDS if base[f] is not None and not same(f, base[f], fields[f])],
        inferred=["side"] if base["side"] is None and fields["side"] is not None else [],
    )
    return result


def response(result, trace_id):
    """Flat legacy keys stay at the top level so existing callers keep working."""
    return dict(result["fields"], **{k: v for k, v in result.items() if k != "usage"},
                traceId=trace_id)
