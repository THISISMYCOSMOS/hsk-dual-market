"""Qwen3 selects authorized read tools and orders vetted market observations."""

import asyncio
from decimal import Decimal, InvalidOperation
import json
import re
import time

import httpx

from .copilot_intent import matches, number, plan


TOOL_DESCRIPTIONS = {
    "get_pool_state": "Read the verified HSKSwap pool price, fee and liquidity.",
    "get_pool_activity": "Aggregate observed HSKSwap buys and sells for the requested interval.",
    "get_price_impact": "Read indicative HSKSwap quotes for the requested side and sizes.",
    "get_pool_twap": "Read the pool's time-weighted price for the observation interval.",
    "get_market_price_gap": "Compare with an independently verified external pair if available.",
    "analyze_pool_risk": "Evaluate quantitative pool risk criteria using observed data.",
    "compare_execution_routes": "Evaluate the current order book with the existing optimizer.",
    "read_order": "Read the user's authorized order and settlement.",
    "read_wallet": "Read wallet balance or a funding shortfall.",
    "prepare_order": "Extract only requested draft conditions for user review.",
    "respond_to_order_question": "Explain the order form without making a trade.",
}
MARKET_TOOLS = frozenset(tuple(TOOL_DESCRIPTIONS)[:6])
EXPLAINABLE_TOOLS = MARKET_TOOLS | {"compare_execution_routes"}
MODEL_ERRORS = (httpx.HTTPError, OSError, ValueError, TypeError, KeyError, AttributeError)


class ToolChunks:
    """Retain fragments privately until the final chunk and authorization checks."""

    def __init__(self, allowed):
        self.allowed = allowed if isinstance(allowed, dict) else dict.fromkeys(allowed, {})
        self.calls = {}

    def add(self, chunk):
        calls = chunk.get("message", {}).get("tool_calls") or []
        if not isinstance(calls, list):
            raise ValueError("INVALID_TOOL_CHUNK")
        for offset, raw in enumerate(calls):
            operation = raw["function"]
            index = raw.get("index", operation.get("index", offset))
            if type(index) is not int or not 0 <= index < 8:
                raise ValueError("INVALID_TOOL_INDEX")
            previous = self.calls.setdefault(index, {"name": "", "arguments": ""})
            name = operation.get("name", "")
            content = operation.get("arguments", "")
            if not isinstance(name, str) or not isinstance(content, (str, dict)):
                raise ValueError("INVALID_TOOL_CHUNK")
            # Native Ollama may omit the index on complete calls in different frames.
            body = json.dumps(content) if isinstance(content, dict) else content
            if previous["name"] and previous["name"] != name and name in self.allowed and body == "{}":
                index = next(i for i in range(8) if i not in self.calls)
                previous = self.calls.setdefault(index, {"name": "", "arguments": ""})
            if previous["name"] != name:
                previous["name"] += name
            if not (isinstance(content, dict) and previous["arguments"] == body):
                previous["arguments"] += body
            if len(previous["name"]) > 90 or len(previous["arguments"]) > 2048:
                raise ValueError("TOOL_CHUNK_LIMIT")

    def checked(self):
        names = []
        for item in self.calls.values():
            name = item["name"]
            if name not in self.allowed or not arguments_match(json.loads(item["arguments"]), self.allowed[name], name):
                raise ValueError("TOOL_NOT_AUTHORIZED")
            if name not in names:
                names.append(name)
        return names


def arguments_match(received, bound, name):
    if not isinstance(received, dict):
        return False
    for key, value in received.items():
        if key == "side" and "side" in bound:
            if not isinstance(value, str) or value.upper() != bound["side"]:
                return False
        elif key in {"size", "amount", "quantity", "quantities"} and "quantities" in bound:
            values = value if isinstance(value, list) else [value]
            if not values or any(number(str(part)) not in bound["quantities"] for part in values):
                return False
        elif key in {"currency", "asset"} and name == "get_price_impact":
            if not isinstance(value, str) or value.upper() != "WHSK":
                return False
        elif key in bound:
            if type(value) is not type(bound[key]) or value != bound[key]:
                return False
        else:
            return False
    return True


def tool_definitions(tools):
    result = []
    for name in tools:
        bound = tools[name] if isinstance(tools, dict) else {}
        properties = {}
        for key in ("hours", "minutes"):
            if key in bound:
                properties[key] = {"type": "integer", "enum": [bound[key]]}
        if name == "get_price_impact" and bound:
            properties.update(
                side={"type": "string", "enum": [bound["side"]]},
                quantities={"type": "array", "items": {"type": "string", "enum": bound["quantities"]}},
            )
        result.append({"type": "function", "function": {"name": name, "description": TOOL_DESCRIPTIONS[name],
                        "parameters": {"type": "object", "properties": properties,
                                       "required": [], "additionalProperties": False}}})
    return result

def reply_base():
    return dict(proposals={}, comparison={}, question=None, unsupported=None, explanation=None, facts={})


def unavailable(name, message="The requested data could not be verified."):
    return {"tool": name, "state": "NOT_AVAILABLE", "facts": {}, "message": message}


def model_tokens(chunk):
    return int(chunk.get("prompt_eval_count") or 0) + int(chunk.get("eval_count") or 0)


def readable_insights(text, allowed):
    """Parse only complete allowlisted outputs, even when the array is still streaming."""
    prefix = re.match(r'\s*\{\s*"insights"\s*:\s*\[', text)
    if not prefix:
        return []
    offset, insights = prefix.end(), []
    decoder = json.JSONDecoder()
    while offset < len(text) and len(insights) < 3:
        while offset < len(text) and text[offset].isspace():
            offset += 1
        try:
            item, offset = decoder.raw_decode(text, offset)
        except ValueError:
            break
        if isinstance(item, str) and item in allowed and item not in insights:
            insights.append(item)
        while offset < len(text) and text[offset].isspace():
            offset += 1
        if text[offset:offset + 1] != ",":
            break
        offset += 1
    return insights


def reader_amount(value, precision):
    """Round a verified amount for prose while retaining small nonzero prices."""
    amount, _, unit = value.partition(" ")
    try:
        decimal = Decimal(amount)
    except InvalidOperation:
        return value
    if not decimal.is_finite():
        return value
    places = min(18, max(precision, 2 - decimal.adjusted())) if decimal else precision
    rounded = f"{decimal:,.{places}f}".rstrip("0").rstrip(".")
    return (rounded + " " + unit).strip() if Decimal(rounded.replace(",", "")) or not decimal else value


def reader_market_summary(name, facts):
    if name == "get_pool_state":
        price, fee = facts.get("Spot price"), facts.get("Pool fee")
        if price and fee:
            price_per_whsk = reader_amount(price, 4).removesuffix(" per WHSK")
            return f"1 WHSK is worth about **{price_per_whsk}** in this pool. The pool charges **{fee}** per trade."
    elif name == "get_pool_activity":
        window = facts.get("Analysis window")
        buys = facts.get("WHSK buys")
        sells = facts.get("WHSK sells")
        if window and buys is not None and sells is not None:
            return f"In the past **{window}**, this pool had **{buys} buys** and **{sells} sells** of WHSK."
    elif name == "get_price_impact":
        side = facts.get("Direction")
        if side not in {"SELL", "BUY"}:
            return None
        suffix = " · estimated receive" if side == "SELL" else " · estimated pay"
        action, outcome = ("selling", "get") if side == "SELL" else ("buying", "pay")
        lines = []
        for label, amount in facts.items():
            if not label.endswith(suffix):
                continue
            size = number(label.removesuffix(suffix).removesuffix(" WHSK"))
            if size:
                lines.append(f"You would {outcome} about **{reader_amount(amount, 2)}** for {action} **{Decimal(size):,f} WHSK**.")
        if lines:
            return " ".join(lines) + " The pool fee is included. Network fees are separate."
    return None


def observation_text(result, ko):
    """Financial amounts come from tool results. Model output can select the wording."""
    name, state = result["tool"], result["state"]
    if state in {"NOT_AVAILABLE", "UNAVAILABLE", "PARTIAL", "STALE"}:
        if ko:
            return f"{name} 조회 상태는 {state}입니다. 출처와 조회 범위를 확인해 주세요."
        if name == "get_pool_state":
            return "I couldn't verify a current price for this pool."
        if name == "get_pool_activity":
            return "I couldn't verify the full count of buys and sells for this period."
        if name == "get_price_impact":
            return "I couldn't verify a complete quote for the amount you asked about."
        return f"{TOOL_DESCRIPTIONS[name]} Status {state}. See the reported coverage and source."
    if not ko:
        summary = reader_market_summary(name, result.get("facts", {}))
        if summary:
            return summary
    messages = {
        "get_pool_state": ("현물 비율·수수료·활성 유동성을 같은 메인넷 블록에서 확인했습니다.",
                           "Spot ratio, swap fee and active liquidity were observed at the same mainnet block."),
        "get_pool_activity": ("매수·매도 비율은 이 풀에서 관측된 스왑의 USDT 거래대금 비율입니다.",
                              "Buy and sell shares measure observed USDT swap notional for this pool."),
        "get_price_impact": ("수량별 견적은 가격충격과 수수료를 포함한 가격 괴리를 구분합니다.",
                             "The quotes separate estimated price impact from fee-inclusive price difference."),
        "compare_execution_routes": ("실행 환경의 등록 주문과 기존 최적화 엔진으로 경로를 비교했습니다.",
                                     "The optimizer compared routes against the order book of the execution environment."),
        "get_pool_twap": ("풀 오라클의 관측 기간을 기준으로 시간가중 가격을 계산했습니다.",
                          "The pool oracle's observations determine the time-weighted price."),
        "analyze_pool_risk": ("확인된 관측값을 설정된 위험 기준과 대조했습니다.",
                              "Observed data were compared with the configured risk thresholds."),
    }
    return messages.get(name, (result.get("message", ""),) * 2)[0 if ko else 1]


async def run_turn(data, prior, client, execute, *, private=False):
    """The model's arguments are checked in full. Each tool gets the server-bound values."""
    start = time.monotonic()
    turn = plan(data, prior)
    if turn.refused:
        # Outside the Copilot's authority: no tool, no model call, and no follow-up question.
        yield {"type": "text_delta", "text": turn.refused}
        reply = reply_base()
        reply.update(unsupported=turn.refused, llmCalls=0, tokens=0, latencyMs=0)
        yield {"type": "completed", "reply": reply}
        return
    if turn.question:
        yield {"type": "text_delta", "text": turn.question}
        reply = reply_base()
        reply.update(question=turn.question, llmCalls=0, tokens=0, latencyMs=0)
        yield {"type": "completed", "reply": reply}
        return

    names = list(turn.tools)
    model_names, calls, tokens, model_error = [], 0, 0, None
    messages = [
        {"role": "system", "content": "Call the named read-only tools using the schema. The server provides verified arguments. "
            "If parameters are unspecified, use an empty JSON object. Never make up market values."},
        {"role": "user", "content": f"Tools to call: {', '.join(names)}.\nQuestion: {data.text[:450]}"},
    ]
    if client is not None and not private:
        calls += 1
        try:
            stream = ToolChunks(turn.tools)
            async for chunk in client.stream_native(messages, tools=tool_definitions(turn.tools), max_tokens=160):
                stream.add(chunk)
                if chunk.get("done"):
                    tokens += model_tokens(chunk)
            model_names = stream.checked()
            if not model_names:
                model_error = "MODEL_SELECTED_NO_TOOLS"
        except (*MODEL_ERRORS, StopIteration):
            model_error = "MODEL_TOOL_SELECTION_UNAVAILABLE"

    ordered_names = list(dict.fromkeys([*model_names, *names]))

    async def invoke(name):
        try:
            value = await asyncio.wait_for(asyncio.to_thread(execute, name, turn.tools[name], data), timeout=40)
            return name, {"tool": name, **value}
        except (*MODEL_ERRORS, RuntimeError):
            return name, unavailable(name)

    tasks, outputs = [], {}
    try:
        for name in ordered_names:
            yield {"type": "tool_started", "tool": name, "selectedBy": "model" if name in model_names else "server"}
            tasks.append(asyncio.create_task(invoke(name)))
        for task in asyncio.as_completed(tasks):
            name, output = await task
            outputs[name] = output
            yield {"type": "tool_completed", "tool": name, "state": output["state"]}
    finally:
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    reply, public_results, sources = reply_base(), [], []
    for name in ordered_names:
        result = outputs[name]
        outcome = result.pop("reply", None)
        if outcome:
            reply.update(outcome)
        if result.get("facts") or result.get("table") or result.get("source") or not outcome:
            public_results.append(result)
        if result.get("source") and result["source"] not in sources:
            sources.append(result["source"])
    if public_results:
        yield {"type": "structured_result", "result": public_results}
    for source in sources:
        yield {"type": "source_metadata", "source": source}

    ko = matches(r"[가-힣]", data.text)
    topic = (turn.terms or {}).get("topic")
    rendered = []
    safe = {result["tool"]: observation_text(result, ko)
            for result in public_results if result["tool"] in EXPLAINABLE_TOOLS}
    safe = {name: line for name, line in safe.items() if line}
    if not ko and topic == "pool":
        # Keep the example trade quote in the source facts and keep the overview focused.
        safe.pop("get_price_impact", None)
    first_tool = {"pool": "get_pool_state", "quote": "get_price_impact"}.get(topic) if not ko else None
    if first := safe.get(first_tool):
        rendered.append(first)
        yield {"type": "text_delta", "text": first}
    if client is not None and safe and not private:
        calls += 1
        bounded = {r["tool"]: {"state": r["state"], "facts": dict(list(r["facts"].items())[:7])}
                   for r in public_results if r["tool"] in safe}
        continuation = [
            *messages,
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": name, "type": "function", "function": {"name": name, "arguments": "{}"}}
                for name in bounded
            ]},
            *({"role": "tool", "tool_call_id": name, "content": json.dumps(bounded[name], ensure_ascii=False)}
              for name in bounded),
            {"role": "user", "content": "Select up to three verified observations in answer order. Return only their tool names as insights."},
        ]
        schema = {"type": "object", "properties": {"insights": {"type": "array", "maxItems": 3,
                  "items": {"type": "string", "enum": list(safe)}}}, "required": ["insights"], "additionalProperties": False}
        text = ""
        try:
            async for chunk in client.stream_native(continuation, schema=schema, max_tokens=85):
                text += chunk.get("message", {}).get("content", "")
                if len(text) > 4096:
                    raise ValueError("MODEL_EXPLANATION_LIMIT")
                if chunk.get("done"):
                    tokens += model_tokens(chunk)
                for name in readable_insights(text, safe):
                    line = safe[name]
                    if line not in rendered:
                        yield {"type": "text_delta", "text": ("\n\n" if rendered else "") + line}
                        rendered.append(line)
        except MODEL_ERRORS:
            model_error = model_error or "MODEL_EXPLANATION_UNAVAILABLE"
    for line in [*safe.values(), reply.get("explanation") or reply.get("question")]:
        if line and line not in rendered:
            yield {"type": "text_delta", "text": ("\n\n" if rendered else "") + line}
            rendered.append(line)
    if rendered and safe:
        reply["explanation"] = "\n\n".join(rendered)
    reply.update(
        results=public_results, sources=sources, simulation=turn.terms, modelTools=model_names,
        plannerError=model_error, llmCalls=calls + reply.get("llmCalls", 0),
        tokens=tokens + reply.get("tokens", 0), latencyMs=round((time.monotonic() - start) * 1000),
    )
    yield {"type": "completed", "reply": reply}
