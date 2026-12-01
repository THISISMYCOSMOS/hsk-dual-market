"""HTTP surface of the agent roles. Every endpoint returns a proposal; none executes anything."""

import re
import time
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Request
from pydantic import Field

from ..schemas.orders import Model
from ..trace import emit, optional_trace
from . import explain as explain_mod
from . import intent_llm, monitor as monitor_mod
from .intent import Intent
from .llm import LLM

TRACE_MODE = "LLM agent"
STORED_ORDER = re.compile(r"0x[0-9a-fA-F]{64}")


class OrderRef(Model):
    orderId: str = Field(min_length=1, max_length=200)


class Decision(Model):
    traceId: str = Field(pattern=r"^[0-9a-f]{32}$")
    decision: Literal["applied", "dismissed"]


class DraftEvent(Model):
    traceId: str = Field(pattern=r"^[0-9a-f]{32}$")
    event: Literal["DRAFT_APPLIED"]


def record(proposal, check):
    """One trace id per request: AI_PROPOSAL then RULE_CHECK."""
    trace_id = uuid4().hex
    with optional_trace(TRACE_MODE, trace_id):
        emit(
            "AI_PROPOSAL",
            source=proposal["source"],
            llmCalls=proposal["llmCalls"],
            latencyMs=proposal["latencyMs"],
            promptTokens=proposal["usage"]["prompt"],
            completionTokens=proposal["usage"]["completion"],
            failures=proposal.get("failures", []),  # provider, error class, HTTP status: no key, no body
        )
        emit("RULE_CHECK", **check)
    return trace_id


def agent_router(store, preorders, order_view):
    router = APIRouter()

    def llm_of(request: Request) -> LLM:
        return request.app.state.llm

    def order(order_id):
        """('retail', view) for a stored order id, ('institutional', view) for a private bearer id."""
        if STORED_ORDER.fullmatch(order_id):
            return "retail", order_view(order_id)
        view = preorders.get(order_id)
        if view is None:
            raise KeyError(order_id)
        return "institutional", view

    @router.post("/agent/intent")
    def intent(body: Intent, request: Request):
        result = intent_llm.draft(body.text, llm_of(request))
        trace_id = record(result, dict(flagged=result["flagged"], inferred=result["inferred"], llmError=result["llmError"]))
        return intent_llm.response(result, trace_id)

    @router.post("/agent/monitor")
    def monitor(body: OrderRef, request: Request):
        kind, view = order(body.orderId)
        if view["status"] not in monitor_mod.OPEN_STATES:
            raise ValueError("ORDER_NOT_OPEN")
        now = int(time.time())
        status = (
            monitor_mod.retail_status(store, view, now)
            if kind == "retail"
            else monitor_mod.institutional_status(view, now)
        )
        result = monitor_mod.suggest(status, llm_of(request), sensitive=kind == "institutional")
        result["traceId"] = record(result, dict(allowed=result["allowed"], action=result["action"]))
        return dict({k: v for k, v in result.items() if k not in ("usage", "failures")}, status=status)

    @router.post("/agent/explain")
    def explain(body: OrderRef, request: Request):
        kind, view = order(body.orderId)
        now = int(time.time())
        facts, required, template = (
            explain_mod.retail_facts(view, now) if kind == "retail" else explain_mod.institutional_facts(view, now)
        )
        result = explain_mod.explain(facts, required, template, llm_of(request), sensitive=kind == "institutional")
        result["traceId"] = record(result, dict(guardPassed=result["guardPassed"], guardReasons=result["guardReasons"]))
        return {k: v for k, v in result.items() if k not in ("usage", "failures")}

    @router.post("/agent/decision")
    def decision(body: Decision):
        with optional_trace(TRACE_MODE, body.traceId):
            emit("USER_DECISION", decision=body.decision)
        return dict(recorded=True)

    @router.post("/agent/event")
    def event(body: DraftEvent):
        """A UI step that is not a user decision, such as the draft filling the form."""
        with optional_trace(TRACE_MODE, body.traceId):
            emit(body.event)
        return dict(recorded=True)

    return router
