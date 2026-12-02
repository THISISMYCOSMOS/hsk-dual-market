"""Draft order conditions; never signs or changes an order."""
import json
import os
import re
import time
from decimal import Decimal, InvalidOperation
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from .orchestrator import configured
from .order_compare import compare

FIELDS = {"amount", "price", "hours", "side", "allowPartial", "allowDex", "fee", "serviceFee", "saving", "allowAutoExecution"}
INSTITUTION_FIELDS = {"amount", "price", "hours", "side"}

class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    context: Literal["retail", "institution"]
    text: str = Field(min_length=1, max_length=1000)
    current: dict = Field(default_factory=dict)

class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")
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
    question: str | None
    unsupported: str | None


def numeric(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,9})(?:\.[0-9]{1,18})?", value):
        return False
    try:
        return Decimal(value) > 0
    except InvalidOperation:
        return False


def rule(text):
    # Only completely matched single-field requests are accepted without a model.
    text = text.strip()
    m = re.fullmatch(r"(?:수량\s*)?([0-9]+(?:\.[0-9]+)?)(만)?\s*(?:개|WHSK)(?:로|으로)?(?:\s*(?:변경|바꿔|해주세요))?[.!]?", text, re.I)
    if m:
        return {"amount": format(Decimal(m[1]) * (10000 if m[2] else 1), "f")}
    m = re.fullmatch(r"(?:만료\s*)?([0-9]+(?:\.[0-9]+)?)\s*(?:시간|hours?)(?:으로|로)?(?:\s*(?:변경|바꿔|해주세요))?[.!]?", text, re.I)
    if m:
        return {"hours": m[1]}
    return None


def respond(request, chat=None):
    start = time.monotonic()
    allowed = FIELDS if request.context == "retail" else INSTITUTION_FIELDS
    if re.search(r"왜|이유|why|reason", request.text, re.I):
        return {"proposals":{}, "question":"주문 상태를 확인할 수 없어 이유를 설명할 수 없습니다.", "unsupported":None,
                "llmCalls":0, "tokens":0, "latencyMs":round((time.monotonic()-start)*1000)}
    parsed = rule(request.text)
    calls = tokens = 0
    question = unsupported = None
    if parsed is None:
        chat = chat if chat is not None else (configured() if os.getenv("LLM_PROVIDER") in {"openai", "ollama"} else None)
        if chat is None:
            question = "조건을 구체적인 수량, 가격 또는 시간으로 알려 주세요."
            parsed = {}
        else:
            try:
                messages = [{"role":"system", "content":"Extract only explicit order changes. Return JSON. Use null for unspecified values. Ask a question if ambiguous. Mark unsupported requests. Do not infer values."},
                            {"role":"user", "content":json.dumps({"message":request.text,"current":{k:v for k,v in request.current.items() if k in allowed},"context":request.context}, ensure_ascii=False)}]
                calls = 1
                msg, usage = chat(messages, [], min(30, max(1, int(os.getenv("LLM_TIMEOUT", "15")))), schema=Draft.model_json_schema(), max_tokens=120)
                tokens = int(usage.get("total_tokens", 0))
                data = Draft.model_validate_json(msg["content"]).model_dump()
                question, unsupported = data.pop("question"), data.pop("unsupported")
                parsed = {k:v for k,v in data.items() if v is not None}
                if set(parsed) - allowed:
                    unsupported = "이 화면에서 지원하지 않는 조건이 있습니다."
                if question or unsupported or set(parsed) - allowed:
                    parsed = {}
            except Exception:
                parsed = {}
                question = "해석할 수 없습니다. 조건을 구체적으로 다시 입력해 주세요."
    # Refuse a model interpretation that truncates Korean ten-thousands or decimal hours.
    korean_amount = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*만\s*(?:개|WHSK)", request.text, re.I)
    decimal_hours = re.search(r"([0-9]+\.[0-9]+)\s*시간", request.text)
    if korean_amount and ("amount" not in parsed or not numeric(parsed["amount"]) or Decimal(parsed["amount"]) != Decimal(korean_amount[1]) * 10000):
        parsed, question = {}, "만 단위 수량을 확인해 주세요."
    if decimal_hours and ("hours" not in parsed or not numeric(parsed["hours"]) or Decimal(parsed["hours"]) != Decimal(decimal_hours[1])):
        parsed, question = {}, "소수 시간 조건을 확인해 주세요."
    if any(k in {"amount", "price", "hours", "fee", "serviceFee", "saving"} and not numeric(v) for k,v in parsed.items()):
        parsed, question = {}, "숫자 조건을 다시 확인해 주세요."
    if "hours" in parsed and (Decimal(parsed["hours"]) % 1 or not 1 <= Decimal(parsed["hours"]) <= 8760):
        parsed, question = {}, "만료 시간은 1부터 8760까지의 정수로 입력해 주세요."
    if any(k in parsed and len(parsed[k].partition(".")[2]) > 6 for k in ("fee", "serviceFee", "saving")):
        parsed, question = {}, "비용 조건은 소수 여섯 자리까지 입력해 주세요."
    return {"proposals":parsed, "comparison":compare(request.current, parsed), "question":question, "unsupported":unsupported, "llmCalls":calls,
            "tokens":tokens, "latencyMs":round((time.monotonic()-start)*1000)}
