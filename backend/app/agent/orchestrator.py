"""Bounded read-only tool loop. Model-visible data is constructed from status enums."""
import asyncio
import hashlib
import json
import os
import re
from threading import BoundedSemaphore
from urllib.parse import urlsplit
import time
from typing import Literal
import httpx
from pydantic import Field
from ..schemas.orders import Hash, Model


class Review(Model):
    orderId: Hash
    intent: Literal["review", "fees", "settlement"] = "review"


class Summary(Model):
    decision: Literal["REVIEW_PLAN", "WAIT", "NEEDS_DATA"]


TRADE_MODEL = "qwen3:1.7b"
CHAT_MODEL = "qwen2.5:3b"
_model_slot = BoundedSemaphore(1)


def loopback_url():
    url = (os.getenv("HSK_OLLAMA_URL") or os.getenv("LLM_BASE_URL") or "http://127.0.0.1:11434").rstrip("/")
    return url if loopback_url_for(url) else None


def native_messages(messages):
    result, names = [], {}
    for message in messages:
        role = message["role"]
        row = {"role": role, "content": message.get("content") or ""}
        if role == "tool":
            row["tool_name"] = names[message["tool_call_id"]]
        if message.get("tool_calls"):
            row["tool_calls"] = []
            for call in message["tool_calls"]:
                function = call["function"]
                names[call["id"]] = function["name"]
                row["tool_calls"].append({"function": {"name": function["name"],
                                                        "arguments": json.loads(function["arguments"])}})
        result.append(row)
    return result


class Chat:
    def __init__(self, model, url, *, compatible=False):
        if not loopback_url_for(url):
            raise ValueError("LOCAL_MODEL_URL_REQUIRED")
        if not re.fullmatch(r"[a-zA-Z0-9._/-]+(?::[a-zA-Z0-9._-]+)?", model) or re.search(
            r"(?:^|[:/-])cloud(?:$|[:/-])", model, re.I
        ):
            raise ValueError("LOCAL_MODEL_REQUIRED")
        self.model, self.url = model, url
        self.compatible = compatible

    def __call__(self, messages, tools, timeout, *, schema=None, max_tokens=None):
        started = time.monotonic()
        if not _model_slot.acquire(timeout=max(0, min(timeout, 1.0))):
            raise TimeoutError("LOCAL_MODEL_BUSY")
        try:
            remaining = timeout - (time.monotonic() - started)
            if remaining <= 0:
                raise TimeoutError("LOCAL_MODEL_BUSY")
            with httpx.Client(trust_env=False) as client:
                if self.compatible:
                    payload = dict(model=self.model, messages=messages, max_tokens=max_tokens or 160)
                    if tools:
                        payload.update(tools=tools, parallel_tool_calls=False)
                    else:
                        payload["response_format"] = {"type": "json_schema", "json_schema": {
                            "name": "local_result", "strict": True, "schema": schema or Summary.model_json_schema()}}
                    response = client.post(self.url + "/v1/chat/completions", timeout=remaining, json=payload)
                    response.raise_for_status()
                    data = response.json()
                    return data["choices"][0]["message"], data.get("usage", {})
                payload = dict(model=self.model, messages=native_messages(messages), stream=False, think=False,
                               keep_alive="5m", options={"num_ctx": 2048, "num_predict": max_tokens or 160,
                                                         "temperature": 0})
                if tools:
                    payload["tools"] = tools
                if schema or not tools:
                    payload["format"] = schema or Summary.model_json_schema()
                response = client.post(self.url + "/api/chat", timeout=remaining, json=payload)
                response.raise_for_status()
                data = response.json()
        finally:
            _model_slot.release()
        message = data["message"]
        if not isinstance(message, dict):
            raise ValueError("INVALID_LOCAL_MODEL_RESPONSE")
        calls = message.get("tool_calls") or []
        if calls:
            message = {**message, "tool_calls": [
                {"id": f"local_{len(messages)}_{index}", "type": "function",
                 "function": {"name": call["function"]["name"],
                              "arguments": json.dumps(call["function"]["arguments"])}}
                for index, call in enumerate(calls)
            ]}
        return message, {"total_tokens": int(data.get("prompt_eval_count") or 0) + int(data.get("eval_count") or 0)}


    async def stream_native(self, messages, *, tools=(), timeout=30, schema=None, max_tokens=150):
        """Yield native Ollama chunks; the caller decides what is safe to publish."""
        if self.compatible:
            raise ValueError("NATIVE_OLLAMA_REQUIRED")
        deadline = time.monotonic() + min(1, timeout)
        while not _model_slot.acquire(blocking=False):
            if time.monotonic() >= deadline:
                raise TimeoutError("LOCAL_MODEL_BUSY")
            await asyncio.sleep(0.04)
        try:
            payload = dict(
                model=self.model, messages=native_messages(messages), stream=True, think=False,
                keep_alive="5m", options={"num_ctx": 2048, "num_predict": max_tokens, "temperature": 0},
            )
            if tools:
                payload["tools"] = tools
            if schema is not None:
                payload["format"] = schema
            async with asyncio.timeout(timeout), httpx.AsyncClient(trust_env=False) as client:
                async with client.stream("POST", self.url + "/api/chat", json=payload, timeout=timeout) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if not line:
                            continue
                        if len(line) > 65536:
                            raise ValueError("MODEL_CHUNK_LIMIT")
                        chunk = json.loads(line)
                        if not isinstance(chunk, dict) or chunk.get("error"):
                            raise ValueError("INVALID_LOCAL_MODEL_RESPONSE")
                        yield chunk
                        if chunk.get("done") is True:
                            return
                    raise ValueError("INCOMPLETE_MODEL_STREAM")
        finally:
            _model_slot.release()


def loopback_url_for(url):
    try:
        parts = urlsplit(url)
        return (parts.scheme == "http" and parts.hostname in {"localhost", "127.0.0.1", "::1"}
                and parts.username is None and not (parts.path or parts.query or parts.fragment)
                and parts.port is not None)
    except (TypeError, ValueError):
        return False


def configured(*, kind="trade", include_local=False):
    model = os.getenv("HSK_CHAT_MODEL" if kind == "chat" else "HSK_TRADE_MODEL") or os.getenv("LLM_MODEL")
    provider = os.getenv("LLM_PROVIDER") or ("ollama" if model else "")
    if provider != "ollama" and (not include_local or provider != "llamacpp"):
        return None
    url = loopback_url()
    if url is None:
        return None
    try:
        return Chat(model or (CHAT_MODEL if kind == "chat" else TRADE_MODEL), url, compatible=provider == "llamacpp")
    except ValueError:
        return None


def plan_hash(data):
    return "0x" + hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def review(scope, intent, handlers, chat):
    start = time.monotonic()
    tools = [{"type":"function", "function":{"name":name, "description":name.replace("_"," "),
              "strict":True, "parameters":{"type":"object","properties":{},"required":[],"additionalProperties":False}}}
             for name in handlers]
    optimization = next((name for name in handlers if name.startswith("optimize_")), None)
    instructions = (
        "Inspect the request using the available tools. A CHECKED optimization result means "
        "a candidate is available. Immediately call validate_plan with no arguments to check it. "
        "After validate_plan returns CHECKED, finish with {\"decision\":\"REVIEW_PLAN\"}. "
        "Replan if a check fails. Do not repeat successful tools. If you cannot validate a plan, "
        "finish with {\"decision\":\"WAIT\"} or {\"decision\":\"NEEDS_DATA\"}. "
        "Return only the JSON decision when finished. You have no execution authority."
    )
    request = scope + " " + intent
    if optimization:
        request += ". Start by calling the " + optimization + " function with no arguments."
    messages = [{"role": "system", "content": instructions}, {"role": "user", "content": request}]
    results, tokens, calls, error, decision = [], 0, 0, None, "NEEDS_DATA"
    allowed = {"CHECKED", "UNAVAILABLE", "BLOCKED", "PENDING", "COMPLETE"}
    def invoke(name):
        state, details = handlers[name]()
        if state not in allowed:
            raise ValueError("INVALID_TOOL_STATUS")
        results.append({"name":name, "status":state, "data":details})
        return state
    if chat is None:
        error = "MODEL_NOT_CONFIGURED"
    else:
        deadline = start + min(90, max(1,int(os.getenv("AGENT_MAX_RUNTIME","30"))))
        limit = min(8,max(1,int(os.getenv("AGENT_MAX_TOOL_CALLS","5"))))
        rounds = min(8,max(1,int(os.getenv("AGENT_MAX_EXECUTION_STEPS","4"))))
        try:
            for _ in range(rounds):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError
                calls += 1
                msg, usage = chat(messages, tools, min(remaining, max(1,int(os.getenv("LLM_TIMEOUT","15")))))
                if not isinstance(msg, dict) or not isinstance(usage, dict):
                    raise ValueError("INVALID_MODEL_RESPONSE")
                tokens += int(usage.get("total_tokens",0))
                proposals = msg.get("tool_calls")
                if proposals is not None and not isinstance(proposals, list):
                    raise ValueError("INVALID_MODEL_RESPONSE")
                if not proposals:
                    decision = Summary.model_validate_json(msg["content"]).decision
                    break
                if len(results)+len(proposals)>limit:
                    raise ValueError("TOOL_LIMIT")
                calls_to_run = []
                for proposal in proposals:
                    f = proposal["function"]
                    identity = proposal["id"]
                    if (f["name"] not in handlers or json.loads(f["arguments"]) != {}
                        or not isinstance(identity, str) or not identity or proposal.get("type", "function") != "function"):
                        raise ValueError("UNAUTHORIZED_TOOL")
                    calls_to_run.append({"id": identity, "type": "function",
                                         "function": {"name": f["name"], "arguments": "{}"}})
                messages.append({"role":"assistant","content":None,"tool_calls":calls_to_run})
                for proposal in calls_to_run:
                    if time.monotonic() >= deadline:
                        raise TimeoutError
                    state = invoke(proposal["function"]["name"])
                    # No original prompt, instrument, identity, quote, size, price, signature or tool payload.
                    messages.append({"role":"tool","tool_call_id":proposal["id"],"content":state})
                optimized = any(
                    item["name"] == optimization and item["status"] == "CHECKED"
                    for item in results[-len(proposals):]
                )
                if optimized and "validate_plan" in handlers and not any(
                    item["name"] == "validate_plan" and item["status"] == "CHECKED" for item in results
                ):
                    messages.append({"role": "user", "content": "Call the validate_plan function with no arguments now."})
            else:
                error = "STEP_LIMIT"
        except (httpx.HTTPError, TimeoutError, KeyError, TypeError, ValueError, OSError):
            error = "MODEL_OR_TOOL_UNAVAILABLE"
    validated = any(r["name"]=="validate_plan" and r["status"]=="CHECKED" for r in results)
    if decision == "REVIEW_PLAN" and (error or not validated):
        decision = "NEEDS_DATA"
    return dict(decision=decision, tools=results, llmCalls=calls, tokens=tokens, plannerError=error,
                latencyMs=round((time.monotonic()-start)*1000), executionAuthorized=False)
