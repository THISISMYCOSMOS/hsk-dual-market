"""Interpret a message into a reviewable order draft or read-only explanation."""

from collections import OrderedDict
from decimal import Decimal
from concurrent.futures import Future
import json
import os
import re
from threading import Lock
import time
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr
from ..schemas.orders import Address, Hash
from .orchestrator import Chat, configured
from .order_compare import compare
from .guardrails import refusal
from .monitor import TERMINAL, next_actions, order_details, suggestion
from .wallet_status import units

NUMBER = r"(?:0|[1-9]\d{0,14})(?:\.\d{1,18})?"
FIELDS = frozenset(("amount", "price", "hours", "side", "allowPartial", "allowDex",
                    "fee", "serviceFee", "saving", "allowAutoExecution"))
INSTITUTION_FIELDS = frozenset(("amount", "price", "hours", "side"))
BOOL_FIELDS = frozenset(("allowPartial", "allowDex", "allowAutoExecution"))
COST_FIELDS = frozenset(("fee", "serviceFee", "saving"))
REASON = re.compile(r"왜|이유|\bwhy\b|\breason\b|미체결|언제.{0,8}체결|매칭.{0,8}(?:중|시간|상태)|사전\s*주문.{0,8}(?:상태|탐색|검색|찾|진행)|\b(?:matching|order status)\b", re.I)
WALLET = re.compile(r"지갑|잔액|승인\s*한도|\b(?:wallet|allowance|balance)\b", re.I)
GOAL = re.compile(r"목표|부족액|모자라|얼마나\s*더|\b(?:funding|target|shortfall)\b", re.I)
POOL_TOPIC = re.compile(r"\b(?:pool|liquidity|hsk\s*swap)\b|(?:유동성\s*)?풀(?:\b|[은는이가에의을를])|유동성|WHSK\s*/\s*USDT", re.I)
POOL_FOLLOW_UP = re.compile(r"(?:그럼\s*)?(?:수수료|가격|비율|거래량|슬리피지|변동|fee|price|volume|slippage)(?:은|는|이|가|도|이요)?[?.! ]*", re.I)
MONEY = r"\d{1,18}(?:\.\d{1,6})?"
FOLLOW_UP = re.compile(
    r"(?:(?:그럼\s*)?(?:지금(?:은)?|다시(?:\s*알려\s*줘)?|더\s*자세히)|(?:what|how)\s+about\s+now)[?.! ]*",
    re.I,
)
AMOUNT_REPLY = re.compile(
    r"(?:그럼\s*)?((?:\d{1,3}(?:,\d{3}){1,5}|0|[1-9]\d{0,17})(?:\.\d{1,18})?)"
    r"(?:\s*(USDT|테더|WHSK|개|시간))?(?:으로|로)?[?.! ]*",
    re.I,
)
NUMERIC_FIELDS = {
    "amount": ("수량 ", "개", {"", "WHSK", "개"}),
    "price": ("지정가 ", "", {"", "USDT"}),
    "hours": ("만료 ", "시간", {"", "시간"}),
}
AMBIGUOUS_CHANGE = re.compile(r"대략|근처|정도|만큼|\d\s*(?:에서|부터)\s*\d|\b(?:about|around|roughly|between)\b", re.I)
AMBIGUOUS_FEE = re.compile(r"(수수료|비용).*(비싸|저렴|적당)|\b(expensive|cheap|reasonable)\b", re.I)
UNSUPPORTED = re.compile(r"위험\s*성향|위험도|빈도|대상\s*자산|\b(?:risk tolerance|frequency|change asset)\b", re.I)
REMOVE = r"(?:안\s*돼|불가|금지|끄기|하지\s*마|\b(?:off|no)\b)"
ALLOW = r"(?:허용|켜기|가능|\b(?:on|yes)\b)"
FOLLOWUP = "조건을 구체적인 수량, 가격, 시간 또는 상한으로 알려 주세요."
REGISTERED_CHANGE = re.compile(r"등록된 주문|기존 주문|submitted order|existing order", re.I)
PRICE_UNIT = re.compile(r"\d\s*(USDT|USD|HKD)(?![A-Za-z])", re.I)
NO_ORDER = "등록된 주문을 선택하거나 제출한 뒤 상태를 질문해 주세요."


class OrderRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    context: Literal["retail", "institution"]
    orderId: Hash | None = None
    orderToken: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{32,64}$")


class Continuation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: Literal["order", "wallet", "goal", "draft", "pool"]
    target: str | None = Field(default=None, pattern=rf"^{MONEY}$")
    field: Literal["amount", "price", "hours"] | None = None


class Request(OrderRef):
    continuation: Continuation | None = None
    text: str = Field(min_length=1, max_length=1000)
    current: dict[str, StrictStr | StrictBool] = Field(default_factory=dict, max_length=14)
    walletAddress: Address | None = None
    pair: str | None = Field(default=None, min_length=1, max_length=48)
    goalTarget: str | None = Field(default=None, pattern=rf"^{MONEY}$")
    goalDeadline: int | None = Field(default=None, gt=0, lt=2**53)


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    field: Literal["amount", "price", "hours", "side", "allowPartial", "allowDex",
                   "fee", "serviceFee", "saving", "allowAutoExecution", "priceRelation"]
    value: StrictStr | StrictBool


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    changes: list[Change] = Field(max_length=10)
    unsupported: bool = Field(description="True only if the request is outside the supported fields.")

    def values(self):
        if self.unsupported:
            return {"unsupported": True}
        result = {item.field: item.value for item in self.changes}
        if len(result) != len(self.changes):
            return {"question": True}
        return result


def clause(text):
    text = re.sub(r"^(?:이\s+)?주문(?:은|의)?\s+", "", text)
    text = re.sub(r"((?:으로|로|까지만))\s*(?:조정해\s*주세요|낮춰\s*주세요|높여\s*주실래요|둬\s*주세요)$", r"\1", text)
    text = re.sub(r"((?:허용|금지))하는\s*것으로\s*설정해\s*주세요$", r"\1", text)
    match = re.fullmatch(rf"수량\s*(?:을|를)?\s*({NUMBER})(?:\s*(?:개|WHSK))?(?:으로|로)", text, re.I)
    if match:
        return "amount", match[1]
    match = re.fullmatch(rf"(?:수량\s*)?({NUMBER})\s*(만)?\s*(?:개|WHSK)(?:로|으로)?(?:\s*(?:변경|바꿔|해주세요))?", text, re.I)
    if match:
        return "amount", format(Decimal(match[1]) * (10000 if match[2] else 1), "f")
    match = re.fullmatch(rf"(?:만료(?:\s*시간)?\s*(?:을|를)?\s*)?({NUMBER})\s*(?:시간|hours?)(?:으로|로)?(?:\s*(?:변경|바꿔|해주세요))?", text, re.I)
    if match:
        return "hours", match[1]
    match = re.fullmatch(rf"(?:지정가|가격|limit price)\s*(?:를|을|to|=)?\s*({NUMBER})(?:\s*(?:USDT|USD|HKD))?(?:으로|로)?(?:\s*(?:변경|바꿔|해주세요))?", text, re.I)
    if match:
        return "price", match[1]
    match = re.fullmatch(rf"(?:지정가\s*)?({NUMBER})\s*(?:USDT|USD|HKD)?\s*(이상|이하)", text, re.I)
    if match:
        return "limit", (match[1], "MIN" if match[2] == "이상" else "MAX")
    match = re.fullmatch(r"(매수|매도|Buy|Sell)(?:로|으로)?(?:\s*(?:변경|바꿔))?", text, re.I)
    if match:
        return "side", "SELL" if match[1].lower() in {"매도", "sell"} else "BUY"
    for field, label in (("allowPartial", r"부분\s*체결|partial fills"),
                         ("allowDex", r"DEX\s*잔량|DEX remainder"),
                         ("allowAutoExecution", r"자동\s*실행|automatic execution")):
        match = re.fullmatch(rf"(?:{label})\s*(?:을|를)?\s*({REMOVE}|{ALLOW})", text, re.I)
        if match:
            return field, bool(re.fullmatch(ALLOW, match[1], re.I))
    for field, label in (("serviceFee", r"(?:최대\s*)?(?:서비스\s*)?수수료(?:\s*한도)?|max(?:imum)? service fee"),
                         ("fee", r"(?:최대\s*)?비용|max(?:imum)? cost"),
                         ("saving", r"최소\s*절감액|min(?:imum)? savings")):
        match = re.fullmatch(rf"(?:{label})\s*(?:를|을|to|=)?\s*({NUMBER})\s*(?:USDT)?\s*(까지만|이하|이상|으로|로)?", text, re.I)
        if match:
            if (field == "saving" and match[2] in {"이하", "까지만"}
                    or field != "saving" and match[2] == "이상"):
                return "unsupported", "이 화면에서 지원하지 않는 조건입니다."
            return field, match[1]
    return None


def rule(text):
    found = {}
    for part in re.split(r"[,;\n]+", text.rstrip(".!?")):
        result = clause(part.strip())
        if result is None:
            return None
        field, value = result
        if field == "unsupported":
            return {field: value}
        if field == "limit":
            if "price" in found:
                return {"question": "지정가 하나와 이상·이하 기준을 알려 주세요."}
            found["price"], found["priceRelation"] = value
        elif field in found and found[field] != value:
            return {"question": "서로 다른 조건 중 원하는 값을 하나만 선택해 주세요."}
        else:
            found[field] = value
    return found


FIELD_CUES = {
    "amount": r"수량|\bquantity\b|\d\s*(?:만\s*)?(?:개|WHSK)",
    "price": r"지정가|가격|\blimit price\b|\d\s*USDT\s*(?:이상|이하)",
    "hours": r"만료|유효\s*시간|\bexpiry\b|\d\s*(?:시간|hours?)",
    "side": r"매수|매도|\b(?:buy|sell)\b",
    "allowPartial": r"부분\s*체결|\bpartial fills?\b",
    "allowDex": r"\bDEX\b",
    "allowAutoExecution": r"자동\s*실행|\bautomatic execution\b",
    "fee": r"최대\s*비용|\bmax(?:imum)? cost\b",
    "serviceFee": r"수수료|\bservice fee\b",
    "saving": r"최소\s*절감액|\bmin(?:imum)? savings\b",
    "priceRelation": r"\d\s*(?:USDT\s*)?(?:이상|이하)",
}


def draft_schema(text):
    schema = Draft.model_json_schema()
    cues = [field for field, pattern in FIELD_CUES.items() if re.search(pattern, text, re.I)]
    properties = schema["$defs"]["Change"]["properties"]
    # A cue narrows the decoder vocabulary. The server still validates all returned values.
    if cues:
        properties["field"]["enum"] = cues
        if len(cues) == 1:
            properties["value"] = {"type": "boolean" if cues[0] in BOOL_FIELDS else "string"}
    return schema


_cache = OrderedDict()
_pending = {}
_cache_lock = Lock()


def model_draft(chat, text, context, current):
    payload = json.dumps({"message": text, "current": current, "context": context},
                         ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    key = ((chat.url, chat.model) if isinstance(chat, Chat) else chat, payload)
    timeout = min(15, max(1, int(os.getenv("LLM_TIMEOUT", "15"))))
    with _cache_lock:
        cached = _cache.get(key)
        if cached and time.monotonic() - cached[0] < (300 if cached[1] is not None else 10):
            _cache.move_to_end(key)
            return cached[1], 0, 0
        future = _pending.get(key)
        own_request = future is None
        if own_request:
            future = _pending[key] = Future()
    if not own_request:
        try:
            return future.result(timeout=timeout), 0, 0
        except TimeoutError:
            return None, 0, 0

    draft, tokens = None, 0
    try:
        messages = [
            {"role": "system", "content": (
                'Return compact JSON with changes (list of field and value) and unsupported (boolean). '
                "Use only values explicitly requested in message. Do not copy current values. "
                "Numeric values are strings; flags are booleans. "
                "수량 amount; 지정가 price; 만료 hours; 매수/매도 side BUY/SELL; 부분체결 allowPartial; "
                "DEX 잔량 allowDex; 최대 비용 fee; 서비스 수수료 serviceFee; 최소 절감액 saving; "
                "자동 실행 allowAutoExecution; 이상/이하 priceRelation MIN/MAX. "
                "When a requested value is missing or ambiguous, return an empty changes list."
            )},
            {"role": "user", "content": payload},
        ]
        response, usage = chat(messages, [], timeout, schema=draft_schema(text), max_tokens=120)
        tokens = int(usage.get("total_tokens", 0))
        draft = Draft.model_validate_json(response["content"]).values()
    except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    finally:
        with _cache_lock:
            _cache[key] = time.monotonic(), draft
            _cache.move_to_end(key)
            if len(_cache) > 256:
                _cache.popitem(last=False)
            future.set_result(draft)
            _pending.pop(key)
    return draft, 1, tokens


def quote_currency(context, pair):
    if pair and "/" in pair:
        return pair.rpartition("/")[2].strip().upper() or None
    return "USDT" if context == "retail" else None


def changes_registered_order(request):
    return bool((request.orderId or request.orderToken) and REGISTERED_CHANGE.search(request.text))


def validated(text, fields, current, parsed, quote=None):
    draft = dict(parsed)
    question = draft.pop("question", None)
    unsupported = draft.pop("unsupported", None)
    relation = draft.pop("priceRelation", None)
    if unsupported or not fields.issuperset(draft):
        return {}, None, "이 화면에서 지원하지 않는 조건입니다."
    if question:
        return {}, FOLLOWUP, None
    if re.search(r"(?<!\w)-\s*\d", text):
        return {}, FOLLOWUP, None
    if "price" in draft or relation:
        units_stated = {unit.upper() for unit in PRICE_UNIT.findall(text)}
        if quote is None and units_stated:
            return {}, "지정가의 통화를 확인할 수 없습니다. 통화 표기 없이 숫자만 알려 주세요.", None
        if units_stated - {quote}:
            return {}, f"이 화면의 지정가는 {quote} 기준입니다. {quote} 금액으로 다시 알려 주세요.", None
    numbers = {Decimal(item) for item in re.findall(r"(?<![\d.])\d+(?:\.\d+)?", text)}
    korean_amounts = {Decimal(item) * 10000 for item in re.findall(r"(\d+(?:\.\d+)?)\s*만\s*(?:개|WHSK)", text, re.I)}
    decimal_hours = {Decimal(item) for item in re.findall(r"(\d+\.\d+)\s*시간", text)}
    for field, value in draft.items():
        if field == "side":
            if value not in {"BUY", "SELL"}:
                return {}, FOLLOWUP, None
            words = r"매도|\bsell\b" if value == "SELL" else r"매수|\bbuy\b"
            if not re.search(words, text, re.I):
                return {}, FOLLOWUP, None
            continue
        if field in BOOL_FIELDS:
            if type(value) is not bool:
                return {}, FOLLOWUP, None
            topic = {"allowPartial": r"부분\s*체결|partial fill", "allowDex": r"\bDEX\b",
                     "allowAutoExecution": r"자동\s*실행|automatic execution"}[field]
            phrase = REMOVE if not value else ALLOW
            if not re.search(rf"(?:{topic})[^,;]{{0,24}}(?:{phrase})", text, re.I):
                return {}, FOLLOWUP, None
            continue
        if not isinstance(value, str) or not re.fullmatch(NUMBER, value):
            return {}, FOLLOWUP, None
        number = Decimal(value)
        allowed = korean_amounts if field == "amount" and korean_amounts else (
            decimal_hours if field == "hours" and decimal_hours else numbers
        )
        if number not in allowed:
            return {}, "문장에 있는 숫자 조건을 다시 확인해 주세요.", None
        if field in COST_FIELDS and len(value.partition(".")[2]) > 6:
            return {}, "비용 조건은 소수 여섯 자리까지 입력해 주세요.", None
        if field in {"amount", "price"} and number <= 0:
            return {}, FOLLOWUP, None
        if field == "hours" and (not value.isdecimal() or not 1 <= number <= 8760):
            return {}, "만료 시간은 1부터 8760까지의 정수로 입력해 주세요.", None
    side = draft.get("side", current.get("side"))
    if relation and relation != {"SELL": "MIN", "BUY": "MAX"}.get(side):
        return {}, "매도는 최저가, 매수는 최고가입니다. 방향과 지정가를 확인해 주세요.", None
    if "side" in draft and current.get("side") != side and current.get("price") and "price" not in draft:
        return {}, "매수·매도 방향을 바꾸려면 새 지정가도 함께 알려 주세요.", None
    return draft, None if draft else FOLLOWUP, None


def explain(facts):
    if not facts:
        return NO_ORDER
    status = facts.get("status")
    if status in {"OPEN", "PENDING"} and facts.get("partiallyFilled"):
        return "일부가 체결됐고 잔량은 조건에 맞는 상대 주문을 기다리고 있습니다."
    if status in {"OPEN", "PENDING", "UNFILLED"}:
        decisions = {
            "NO_COUNTERPARTY": "조건에 맞는 상대 주문을 찾지 못했습니다.",
            "FEE_CAP_OR_COST_LIMIT": "서명한 수수료 한도로는 운영 비용을 충당할 수 없습니다.",
            "INSUFFICIENT_SAVING": "기록된 견적이 서명한 최소 절감 조건을 충족하지 못했습니다.",
            "COST_BOUND_UNKNOWN": "실행 비용을 확인할 수 없어 경로가 선택되지 않았습니다.",
            "INSUFFICIENT_BALANCE": "기록된 지갑 잔액이 필요한 금액보다 적습니다.",
            "INSUFFICIENT_ALLOWANCE": "정산 계약에 승인된 한도가 부족합니다.",
            "SIMULATION_FAILED": "체결 시뮬레이션에서 실행 가능성을 확인하지 못했습니다.",
            "APPROVAL_REQUIRED": "조건에 맞는 경로가 있지만 사용자의 확인 또는 승인이 필요합니다.",
        }
        detail = decisions.get(facts.get("reason"), "기록에 승인된 체결 경로가 없습니다.")
        return detail + (" 주문은 대기 중입니다." if status != "UNFILLED" else " 즉시 주문은 미체결로 종료됐습니다.")
    return {
        "FILLED": "주문이 체결됐습니다.",
        "EXPIRED": "주문 기한이 지나 잔량이 만료됐습니다.",
        "CANCELLED": "주문이 취소됐습니다.",
        "CANCELLED_ONCHAIN": "정산 계약에서 주문 취소가 확인됐습니다.",
        "FAILED": "주문의 정산이 실패했습니다. 체결 결과를 확인해 주세요.",
        "CANCEL_PENDING": "취소가 접수됐으며 결과 확인을 기다리고 있습니다.",
        "CANCEL_FAILED": "취소가 실패했습니다. 주문 상태를 다시 확인해 주세요.",
        "SUBMITTING": "전송 결과 확인을 기다리고 있습니다.",
        "RESERVED": "체결 계획이 예약되었습니다. 정산 상태를 확인해 주세요.",
        "PENDING_CONFIRMATION": "정산 영수증 확인을 기다리고 있습니다.",
    }.get(status, "주문 기록에서 확인할 수 있는 상태 정보가 부족합니다.")


def monitor_view(facts):
    if not facts:
        return dict(state="ORDER_UNAVAILABLE", revision="unavailable", terminal=True,
                    explanation="이 실행에서 해당 주문 기록을 찾을 수 없습니다.", facts={})
    state, reason = facts["status"], facts.get("reason")
    detail = order_details(facts, next_actions(state, reason)[0])
    if facts.get("remaining") is not None:
        detail["Remaining quantity"] = facts["remaining"]
    return dict(state=state, revision=f"{state}:{reason}:{facts.get('remaining')}",
                terminal=state in TERMINAL,
                explanation=explain(facts), facts=detail)


def goal_target(request, text):
    grouped = r"(?:\d{1,3}(?:,\d{3}){1,5}|\d{1,18})(?:\.\d{1,6})?"
    if re.search(r"-\s*\d|\b(?:USD|HKD|KRW)\b", text, re.I):
        return None
    amounts = re.findall(rf"(?<![\d.,])({grouped})\s*(?:USDT|테더)(?:\b|(?=[가-힣]))", text, re.I)
    if not amounts:
        amounts = re.findall(rf"(?:목표(?:\s*금액)?|target)\s*(?:은|는|:)?\s*({grouped})(?![\d.,])", text, re.I)
    candidate = amounts[0].replace(",", "") if len(amounts) == 1 else request.goalTarget if not amounts else None
    if candidate and Decimal(candidate) > 0:
        return int(Decimal(candidate) * 10**6)
    return None


class PoolAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    focus: Literal["overview", "price", "fee", "liquidity", "unavailable"]


POOL_EXPLANATIONS = {
    "overview": (
        "최근 블록에서 관측한 현물 비율과 풀 수수료, 현재 가격 구간의 활성 유동성입니다.",
        "The latest observed block provides the spot ratio, pool fee and liquidity at the current price.",
    ),
    "price": (
        "현물 비율은 풀에서 WHSK 1개가 몇 USDT에 해당하는지 나타냅니다. 실제 견적은 주문 수량에 따라 달라집니다.",
        "The spot ratio is the pool's marginal price in USDT per WHSK. The quote for a trade depends on its size.",
    ),
    "fee": (
        "풀 수수료는 이 풀에서 스왑할 때 적용되는 요율입니다. 정산 수수료와 네트워크 가스비는 별도입니다.",
        "The pool fee is the swap fee tier for this pool. Settlement charges and network gas are separate.",
    ),
    "liquidity": (
        "활성 유동성은 현재 가격을 포함하는 구간에 배치된 유동성을 합한 값입니다. 풀 내부 단위 L로 표시됩니다.",
        "Active liquidity is the combined in-range liquidity at the current price. It is reported in the pool's internal L units.",
    ),
    "unavailable": (
        "이 화면은 WHSK/USDT 풀의 최신 상태를 읽습니다. 과거 추세, 거래량, TVL, 다른 풀과 주문별 견적은 조회 범위 밖입니다.",
        "This view tracks the latest WHSK/USDT pool state. History, volume, TVL, other pools and order-specific quotes are outside its coverage.",
    ),
}


def explain_pool(view, text, chat):
    facts = {"Source": view.source, **view.facts}
    if view.block is not None:
        facts["Block"] = view.block
    if view.observedAt is not None:
        facts["Observed at (UTC)"] = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(view.observedAt))
    korean = bool(re.search(r"[가-힣]", text))
    if view.state != "AVAILABLE":
        explanation = "HashKey Chain 풀 상태를 확인할 수 없습니다. 잠시 후 다시 물어봐 주세요." if korean else view.explanation
        return explanation, facts, 0, 0

    messages = [
        {"role": "system", "content": (
            "Choose the best focus for answering the user's question about the HSKSwap WHSK/USDT pool. "
            "price: spot price, exchange ratio, 현물가, 가격, 시세, 환율. fee: pool fee, 수수료. "
            "liquidity: meaning or amount of active liquidity, 활성 유동성. "
            "unavailable: historical trend, volume, TVL, other pools or a quote for a trade quantity. "
            "overview: current overall state. Return JSON with only focus."
        )},
        {"role": "user", "content": text[:500]},
    ]
    calls = tokens = 0
    focus = "overview"
    if chat is not None:
        calls = 1
        try:
            result, usage = chat(messages, [], 17, schema=PoolAnswer.model_json_schema(), max_tokens=30)
            tokens = int(usage.get("total_tokens", 0))
            focus = PoolAnswer.model_validate_json(result["content"]).focus
        except (httpx.HTTPError, OSError, ValueError, TypeError, KeyError, AttributeError):
            pass
    explanation = POOL_EXPLANATIONS[focus][0 if korean else 1]
    if view.observedAt is not None and view.checkedAt - view.observedAt > 300:
        stale = "이 풀의 마지막 관측 블록은 5분 이상 지났습니다." if korean else view.explanation
        explanation += " " + stale
    return explanation, facts, calls, tokens


def respond(request, chat=None, *, lookup=None, wallet=None, funding=None, monitor=None, pool=None,
            only_reasons=False, use_model=True):
    start = time.monotonic()
    fields = FIELDS if request.context == "retail" else INSTITUTION_FIELDS
    current = {key: value for key, value in request.current.items() if key in fields
               and (isinstance(value, bool) if key in BOOL_FIELDS else isinstance(value, str) and len(value) <= 48)}
    text = request.text.strip()
    previous = request.continuation
    topic = previous.topic if previous and FOLLOW_UP.fullmatch(text) else None
    amount_reply = AMOUNT_REPLY.fullmatch(text) if previous else None
    if amount_reply and previous:
        number = amount_reply[1].replace(",", "")
        unit = (amount_reply[2] or "").upper()
        if previous.topic == "goal" and unit in {"", "USDT", "테더"}:
            text = f"목표 {number} USDT"
        elif previous.topic == "draft" and previous.field:
            label, suffix, units_allowed = NUMERIC_FIELDS[previous.field]
            if unit in units_allowed:
                text = f"{label}{number}{suffix}로"
    proposals, question, unsupported, explanation = {}, None, None, None
    continuation = None
    calls = tokens = 0
    facts = {}
    if refused := refusal(text, request.walletAddress):
        unsupported = refused
    elif pool is not None and (
        POOL_TOPIC.search(text) or topic == "pool"
        or previous and previous.topic == "pool" and POOL_FOLLOW_UP.fullmatch(text)
    ):
        continuation = {"topic": "pool"}
        client = chat if chat is not None else configured(kind="chat") if use_model else None
        explanation, facts, calls, tokens = explain_pool(pool(), text, client)
    elif GOAL.search(text) or topic == "goal":
        target = goal_target(request, text)
        if (target is None and previous and previous.topic == "goal" and previous.target
                and not re.search(r"\d|\b(?:USD|HKD|KRW)\b", text, re.I)):
            target = int(Decimal(previous.target) * 10**6)
        continuation = {"topic": "goal", "target": units(target) if target else None}
        if not target:
            question = "목표 금액을 USDT로 알려 주세요."
        elif funding is None:
            question = "기관 Account의 Funding 탭에서 목표 금액과 기한을 확인해 주세요."
        elif request.context == "institution" and (not request.goalDeadline or request.goalDeadline <= time.time()):
            question = "Funding 탭에서 미래 기한을 정해 주세요."
        else:
            result = funding(request, target)
            if result is None:
                question = "현재 잔액을 확인할 수 없습니다. 지갑 또는 기관 계정을 연결해 주세요."
            else:
                explanation = result["explanation"]
                facts = {"Target (USDT)": units(target), **result["facts"]}
    elif WALLET.search(text) or topic == "wallet":
        continuation = {"topic": "wallet"}
        facts = wallet(request) if wallet is not None else None
        if facts:
            explanation = "거래에 사용되는 계정의 확인된 잔액입니다."
        else:
            question = "잔액을 확인할 수 있는 지갑 또는 기관 계정을 연결해 주세요."
    elif REASON.search(text) or topic == "order":
        continuation = {"topic": "order"}
        status = lookup(request) if lookup is not None else None
        explanation = explain(status)
        if status:
            action, calls, tokens = suggestion(status, monitor)
            facts = order_details(status, action)
    elif only_reasons or changes_registered_order(request.model_copy(update={"text": text})):
        explanation = "등록된 주문의 조건을 바꾸려면 주문을 취소한 뒤 새 주문을 검토해 주세요."
    elif UNSUPPORTED.search(text):
        unsupported = "이 화면에서 지원하지 않는 조건입니다."
    elif AMBIGUOUS_FEE.search(text):
        question = "허용할 최대 수수료 또는 비용의 금액을 알려 주세요."
    elif AMBIGUOUS_CHANGE.search(text):
        question = "변경할 정확한 최종 값을 알려 주세요."
    else:
        parsed = rule(text)
        if parsed is None:
            client = chat if chat is not None else configured(kind="chat") if use_model else None
            if client is not None:
                parsed, calls, tokens = model_draft(client, text, request.context, current)
        if parsed is None:
            question = FOLLOWUP
        else:
            proposals, question, unsupported = validated(text, fields, current, parsed, quote_currency(request.context, request.pair))
        if len(proposals) == 1:
            field = next(iter(proposals))
            if field in NUMERIC_FIELDS:
                continuation = {"topic": "draft", "field": field}
    return dict(proposals=proposals, comparison=compare(current, proposals), question=question,
                unsupported=unsupported, explanation=explanation, facts=facts or {}, continuation=continuation,
                llmCalls=calls, tokens=tokens,
                latencyMs=round((time.monotonic() - start) * 1000))
