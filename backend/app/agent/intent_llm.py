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

# Rule-first shortcut = whitelist. The regex parser is used without an LLM only when every token of the
# sentence is one the parser reads correctly: after removing them, nothing is left but whitespace and
# punctuation. Each field may be matched once; anything else (number words, k/m suffixes, corrections,
# arrows, ranges, "반", decimal-comma hours, ...) leaves text behind and sends the sentence to the model.
NUM = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"  # a comma is only a thousands separator
START = r"(?<![0-9])(?<![0-9][.,])"  # not the tail of a longer number such as 1.5 or 1,5
END = r"(?![0-9]|[.,][0-9])"  # not the head of a longer number
PRICE_TOKEN = re.compile(rf"{START}(?P<n>{NUM}){END}\s*USDT(?![A-Za-z])\s*(?P<rel>이상|이하)", re.I)
AMOUNT_TOKEN = re.compile(
    rf"(?<![A-Za-z])WHSK(?![A-Za-z])\s*(?P<before>{NUM}){END}(?:개|(?![A-Za-z가-힣]))|{START}(?P<after>{NUM}){END}\s*WHSK(?![A-Za-z])",
    re.I,
)
HOURS_TOKEN = re.compile(rf"{START}(?P<n>[0-9]+){END}\s*시간")
PARTIAL_ENDING = r"(?:\s*(?:돼요?|됩니다|된다|합니다|해요?|함|음|아요|습니다|입니다|이에요|다))?"
PARTIAL_TOKEN = re.compile(
    r"부분\s*체결(?:(?P<allow>도|을)?\s*허용|(?:은|는|도|을)?\s*(?:불가|불허|금지|안|않))" + PARTIAL_ENDING
)
PARTIAL_ALLOW = re.compile(r"부분\s*체결(?:도|을)?\s*허용")
NO_PRICE_TOKEN = re.compile(r"가격\s*(?:은\s*)?(?:상관\s*없(?:이|어요?|음)?|무관(?:하게|해요?)?)")
BUY_TOKEN = re.compile(r"사고|매수|(?<![A-Za-z])buy(?![A-Za-z])|(?<![가-힣])(?:사줘|사)(?![가-힣])", re.I)
SELL_TOKEN = re.compile(r"팔고|매도|(?<![A-Za-z])sell(?![A-Za-z])|(?<![가-힣])(?:팔아줘|팔)(?![가-힣])", re.I)
# words and particles that carry no value. 가격, 빨리, 싶어 and the particles are here because the sentences the
# round-1 suite and the e2e test already take through the shortcut use them.
FILLER_TOKEN = re.compile(r"주문|넣어줘|해줘|좀|부탁|가격|빨리|싶어요|싶어|안에|이내|동안|으로|를|을|은|는|에|로|WHSK|USDT", re.I)
LEFTOVER_OK = re.compile(r"[\s.,!?·]*")


def covered(text, rule):
    """True when every token of the sentence is one the regex parser reads, once, with the value it returned."""
    seen = {"price": [], "amount": [], "hours": [], "partial": [], "noprice": [], "buy": 0, "sell": 0}
    work = text

    def take(pattern, key, value=None):
        def replace(match):
            seen[key].append(value(match) if value else True)
            return " "

        nonlocal work
        work = pattern.sub(replace, work)

    take(PRICE_TOKEN, "price", lambda m: (m["n"].replace(",", ""), m["rel"]))
    take(PARTIAL_TOKEN, "partial", lambda m: bool(PARTIAL_ALLOW.match(m.group())))
    take(NO_PRICE_TOKEN, "noprice")
    take(AMOUNT_TOKEN, "amount", lambda m: (m["before"] or m["after"]).replace(",", ""))
    take(HOURS_TOKEN, "hours", lambda m: m["n"])
    seen["buy"], seen["sell"] = len(BUY_TOKEN.findall(work)), len(SELL_TOKEN.findall(work))
    work = SELL_TOKEN.sub(" ", BUY_TOKEN.sub(" ", work))
    work = FILLER_TOKEN.sub(" ", work)
    if not LEFTOVER_OK.fullmatch(work):
        return False
    if any(len(seen[k]) > 1 for k in ("price", "amount", "hours", "partial", "noprice")) or bool(seen["buy"]) == bool(seen["sell"]):
        return False
    price = seen["price"][0] if seen["price"] else (None, None)
    return (
        rule["side"] == ("BUY" if seen["buy"] else "SELL")
        and [rule["whskAmount"]] == (seen["amount"] or [None])
        and (rule["price"], rule["priceRelation"]) == price
        and [rule["hours"]] == (seen["hours"] or [None])
        and [rule["allowPartial"]] == (seen["partial"] or [None])
        and bool(seen["price"]) != bool(seen["noprice"])  # a price bound, or an explicit "no price", not neither
    )


def rule_sufficient(text, rule):
    """True when the regex result can be returned without asking an LLM."""
    return covered(text, rule)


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


def draft(text, llm: LLM, *, providers=None, force_llm=False):  # providers None: llm.ORDER
    rule = parse_user_intent(Intent(text=text))
    base = {f: rule[f] for f in FIELDS}
    result = dict(fields=base, flagged=[], inferred=[], source="rule", llmCalls=0, latencyMs=0,
                  requiresConfirmation=True, busy=False, usage=dict(prompt=0, completion=0), llmError=None,
                  failures=[])
    if not force_llm and rule_sufficient(text, rule):
        return result
    # If the model cannot answer, the rule draft is kept, but every value the regex filled is flagged: the
    # shortcut refused this sentence, so none of them can be trusted unchecked.
    suspect = [f for f in FIELDS if base[f] is not None]
    reply = llm.ask("intent", messages(text), text=text, schema=INTENT_SCHEMA, providers=providers)
    result.update(llmCalls=reply.calls, latencyMs=reply.latency_ms, busy=reply.busy, usage=reply.usage,
                  failures=reply.failures)
    if reply.content is None:
        result.update(llmError="BUSY" if reply.busy else "UNAVAILABLE", flagged=suspect)
        return result
    fields = validate(parse_json(reply.content))
    if fields is None:
        result.update(llmError="INVALID_SCHEMA", flagged=suspect)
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
    return dict(result["fields"], **{k: v for k, v in result.items() if k not in ("usage", "failures")},
                traceId=trace_id)
