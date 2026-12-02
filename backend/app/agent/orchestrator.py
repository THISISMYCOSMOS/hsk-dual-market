"""Bounded read-only tool loop. Model-visible data is constructed from status enums."""
import hashlib
import json
import os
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


class Chat:
    def __init__(self, model, key=None, local=False):
        self.model, self.key, self.local = model, key, local

    def __call__(self, messages, tools, timeout, *, schema=None, max_tokens=None):
        endpoint = ("http://127.0.0.1:11434/v1/chat/completions" if self.local else
                    "https://api.openai.com/v1/chat/completions")
        headers = {"Authorization": "Bearer " + self.key} if self.key else {}
        payload = dict(model=self.model, messages=messages)
        if tools:
            payload.update(tools=tools, parallel_tool_calls=False)
        if max_tokens is not None:
            payload["max_tokens" if self.local else "max_completion_tokens"] = max_tokens
        # Local servers can apply the JSON grammar before emitting a function call.
        # The final decision is always validated by Summary after any tool turns.
        if not self.local or not tools:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "order_draft" if schema else "review", "strict": True, "schema": schema or Summary.model_json_schema()},
            }
        result = httpx.post(endpoint, headers=headers, timeout=timeout, json=payload)
        result.raise_for_status()
        data = result.json()
        if not isinstance(data, dict) or not isinstance(data.get("choices"), list) or not data["choices"]:
            raise ValueError("INVALID_MODEL_RESPONSE")
        return data["choices"][0]["message"], data.get("usage", {})


def configured(*, include_local=False):
    model = os.getenv("LLM_MODEL")
    provider = os.getenv("LLM_PROVIDER", "openai")
    if include_local and provider == "ollama" and model:
        return Chat(model, local=True)
    if provider == "openai" and model and os.getenv("OPENAI_API_KEY"):
        return Chat(model, os.environ["OPENAI_API_KEY"])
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
