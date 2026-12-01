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

    def __call__(self, messages, tools, timeout):
        endpoint = ("http://127.0.0.1:11434/v1/chat/completions" if self.local else
                    "https://api.openai.com/v1/chat/completions")
        headers = {"Authorization": "Bearer " + self.key} if self.key else {}
        schema = Summary.model_json_schema()
        result = httpx.post(endpoint, headers=headers, timeout=timeout, json=dict(
            model=self.model, messages=messages, tools=tools, parallel_tool_calls=False,
            response_format={"type":"json_schema","json_schema":{"name":"review","strict":True,"schema":schema}}))
        result.raise_for_status()
        data = result.json()
        return data["choices"][0]["message"], data.get("usage", {})


def configured():
    model = os.getenv("LLM_MODEL") or os.getenv("HSK_LOCAL_PLANNER_MODEL")
    if not model:
        return None
    provider = os.getenv("LLM_PROVIDER", "ollama" if os.getenv("HSK_LOCAL_PLANNER_MODEL") else "openai")
    if provider == "ollama":
        return Chat(model, local=True)
    if provider == "openai" and os.getenv("OPENAI_API_KEY"):
        return Chat(model, os.environ["OPENAI_API_KEY"])
    return None


def plan_hash(data):
    return "0x" + hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def review(scope, intent, handlers, chat):
    start = time.monotonic()
    tools = [{"type":"function", "function":{"name":name, "description":name.replace("_"," "),
              "strict":True, "parameters":{"type":"object","properties":{},"required":[],"additionalProperties":False}}}
             for name in handlers]
    messages = [{"role":"system","content":"Inspect the requested trade by calling available tools. Replan if a check fails. Return only a structured decision. REVIEW_PLAN requires a CHECKED plan. You have no execution authority."},
                {"role":"user","content":scope + " " + intent}]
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
                tokens += int(usage.get("total_tokens",0))
                proposals = msg.get("tool_calls") or []
                if not proposals:
                    decision = Summary.model_validate_json(msg["content"]).decision
                    break
                if len(results)+len(proposals)>limit:
                    raise ValueError("TOOL_LIMIT")
                messages.append({"role":"assistant","content":None,"tool_calls":proposals})
                for proposal in proposals:
                    f = proposal["function"]
                    if f["name"] not in handlers or json.loads(f["arguments"]) != {}:
                        raise ValueError("UNAUTHORIZED_TOOL")
                    if time.monotonic() >= deadline:
                        raise TimeoutError
                    state = invoke(f["name"])
                    # No original prompt, instrument, identity, quote, size, price, signature or tool payload.
                    messages.append({"role":"tool","tool_call_id":proposal["id"],"content":state})
            else:
                error = "STEP_LIMIT"
        except (httpx.HTTPError, TimeoutError, KeyError, TypeError, ValueError, OSError):
            error = "MODEL_OR_TOOL_UNAVAILABLE"
    validated = any(r["name"]=="validate_plan" and r["status"]=="CHECKED" for r in results)
    if decision == "REVIEW_PLAN" and (error or not validated):
        decision = "NEEDS_DATA"
    return dict(decision=decision, tools=results, llmCalls=calls, tokens=tokens, plannerError=error,
                latencyMs=round((time.monotonic()-start)*1000), executionAuthorized=False)
