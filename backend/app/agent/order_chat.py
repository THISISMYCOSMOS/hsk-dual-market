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
from ..schemas.orders import Hash
from .orchestrator import Chat, configured
from .order_compare import compare

NUMBER = r"(?:0|[1-9]\d{0,14})(?:\.\d{1,18})?"
FIELDS = frozenset(("amount", "price", "hours", "side", "allowPartial", "allowDex",
                    "fee", "serviceFee", "saving", "allowAutoExecution"))
INSTITUTION_FIELDS = frozenset(("amount", "price", "hours", "side"))
BOOL_FIELDS = frozenset(("allowPartial", "allowDex", "allowAutoExecution"))
COST_FIELDS = frozenset(("fee", "serviceFee", "saving"))
REASON = re.compile(r"왜|이유|\bwhy\b|\breason\b|미체결|why.{0,35}pending", re.I)
AMBIGUOUS_FEE = re.compile(r"(수수료|비용).*(비싸|저렴|적당)|\b(expensive|cheap|reasonable)\b", re.I)
UNSUPPORTED = re.compile(r"위험\s*성향|위험도|빈도|대상\s*자산|\b(?:risk tolerance|frequency|change asset)\b", re.I)
REMOVE = r"(?:안\s*돼|불가|금지|끄기|하지\s*마|\b(?:off|no)\b)"
ALLOW = r"(?:허용|켜기|가능|\b(?:on|yes)\b)"
FOLLOWUP = "조건을 구체적인 수량, 가격, 시간 또는 상한으로 알려 주세요."
NO_ORDER = "등록된 주문을 선택하거나 제출한 뒤 상태를 질문해 주세요."


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    context: Literal["retail", "institution"]
    text: str = Field(min_length=1, max_length=1000)
    current: dict[str, StrictStr | StrictBool] = Field(default_factory=dict, max_length=14)
    orderId: Hash | None = None
    orderToken: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{32,64}$")


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    amount: str | None
    price: str | None
    hours: str | None
    side: Literal["BUY", "SELL"] | None
    allowPartial: bool | None
    allowDex: bool | None
    fee: str | None
    serviceFee: str | None
    saving: str | None
    allowAutoExecution: bool | None
    priceRelation: Literal["MIN", "MAX"] | None
    question: str | None
    unsupported: str | None


def clause(text):
    match = re.fullmatch(rf"(?:수량\s*)?({NUMBER})\s*(만)?\s*(?:개|WHSK)(?:로|으로)?(?:\s*(?:변경|바꿔|해주세요))?", text, re.I)
    if match:
        return "amount", format(Decimal(match[1]) * (10000 if match[2] else 1), "f")
    match = re.fullmatch(rf"(?:만료\s*)?({NUMBER})\s*(?:시간|hours?)(?:으로|로)?(?:\s*(?:변경|바꿔|해주세요))?", text, re.I)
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
        match = re.fullmatch(rf"(?:{label})\s*({REMOVE}|{ALLOW})", text, re.I)
        if match:
            return field, bool(re.fullmatch(ALLOW, match[1], re.I))
    for field, label in (("serviceFee", r"(?:최대\s*)?(?:서비스\s*)?수수료|max(?:imum)? service fee"),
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


_cache = OrderedDict()
_pending = {}
_cache_lock = Lock()


def model_draft(chat, text, context, current):
    payload = json.dumps({"message": text, "current": current, "context": context},
                         ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    key = (chat.model if isinstance(chat, Chat) else chat, payload)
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
            {"role": "system", "content": "Extract explicit order changes only. Null for absent fields. Ask about ambiguity. Mark unsupported requests. Do not infer values."},
            {"role": "user", "content": payload},
        ]
        response, usage = chat(messages, [], timeout, schema=Draft.model_json_schema(), max_tokens=120)
        tokens = int(usage.get("total_tokens", 0))
        draft = Draft.model_validate_json(response["content"]).model_dump(exclude_none=True)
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


def validated(text, fields, current, parsed):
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
    numbers = {Decimal(item) for item in re.findall(r"(?<![\d.])\d+(?:\.\d+)?", text)}
    korean_amounts = {Decimal(item) * 10000 for item in re.findall(r"(\d+(?:\.\d+)?)\s*만\s*(?:개|WHSK)", text, re.I)}
    decimal_hours = {Decimal(item) for item in re.findall(r"(\d+\.\d+)\s*시간", text)}
    for field, value in draft.items():
        if field == "side":
            words = r"매도|\bsell\b" if value == "SELL" else r"매수|\bbuy\b"
            if not re.search(words, text, re.I):
                return {}, FOLLOWUP, None
            continue
        if field in BOOL_FIELDS:
            topic = {"allowPartial": r"부분\s*체결|partial fill", "allowDex": r"\bDEX\b",
                     "allowAutoExecution": r"자동\s*실행|automatic execution"}[field]
            phrase = REMOVE if not value else ALLOW
            if not re.search(rf"(?:{topic})[^,;]{{0,24}}(?:{phrase})", text, re.I):
                return {}, FOLLOWUP, None
            continue
        if not re.fullmatch(NUMBER, value):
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
        }
        detail = decisions.get(facts.get("reason"), "기록에 승인된 체결 경로가 없습니다.")
        return detail + (" 주문은 대기 중입니다." if status != "UNFILLED" else " 즉시 주문은 미체결로 종료됐습니다.")
    return {
        "FILLED": "주문이 체결됐습니다.",
        "EXPIRED": "주문 기한이 지나 잔량이 만료됐습니다.",
        "CANCELLED": "주문이 취소됐습니다.",
        "CANCEL_PENDING": "취소가 접수됐으며 결과 확인을 기다리고 있습니다.",
        "CANCEL_FAILED": "취소가 실패했습니다. 주문 상태를 다시 확인해 주세요.",
        "SUBMITTING": "전송 결과 확인을 기다리고 있습니다.",
    }.get(status, "주문 기록에서 확인할 수 있는 상태 정보가 부족합니다.")


def respond(request, chat=None, *, lookup=None, only_reasons=False, use_model=True):
    start = time.monotonic()
    fields = FIELDS if request.context == "retail" else INSTITUTION_FIELDS
    current = {key: value for key, value in request.current.items() if key in fields
               and (isinstance(value, bool) if key in BOOL_FIELDS else isinstance(value, str) and len(value) <= 48)}
    text = request.text.strip()
    proposals, question, unsupported, explanation = {}, None, None, None
    calls = tokens = 0
    if REASON.search(text):
        explanation = explain(lookup(request) if lookup is not None else None)
    elif only_reasons or ((request.orderId or request.orderToken) and
                          re.search(r"등록된 주문|기존 주문|submitted order|existing order", text, re.I)):
        explanation = "등록된 주문의 조건을 바꾸려면 주문을 취소한 뒤 새 주문을 검토해 주세요."
    elif UNSUPPORTED.search(text):
        unsupported = "이 화면에서 지원하지 않는 조건입니다."
    elif AMBIGUOUS_FEE.search(text):
        question = "허용할 최대 수수료 또는 비용의 금액을 알려 주세요."
    else:
        parsed = rule(text)
        if parsed is None:
            client = chat if chat is not None else configured() if use_model else None
            if client is not None:
                parsed, calls, tokens = model_draft(client, text, request.context, current)
        if parsed is None:
            question = FOLLOWUP
        else:
            proposals, question, unsupported = validated(text, fields, current, parsed)
    return dict(proposals=proposals, comparison=compare(current, proposals), question=question,
                unsupported=unsupported, explanation=explanation, llmCalls=calls, tokens=tokens,
                latencyMs=round((time.monotonic() - start) * 1000))
