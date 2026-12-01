"""Monitoring agent: rules decide which actions are allowed, the LLM may only choose among them.

The result is a suggestion shown to the user. Nothing here submits, retries or cancels anything.
"""

import json
from decimal import Decimal

from sqlalchemy import select

from ..models import tables as db
from .llm import LLM, parse_json

ACTIONS = ["WAIT", "RECHECK_STATUS", "REQUOTE_WITH_APPROVAL", "NOTIFY_EXPIRED", "ASK_USER"]
OPEN_STATES = {"OPEN", "RESERVED", "PENDING_CONFIRMATION"}
QUOTE_MAX_AGE = 30
MONITOR_SYSTEM = (
    "You monitor one trading order and choose exactly one next action. Actions: "
    "WAIT = the order is healthy and nothing needs doing; "
    "RECHECK_STATUS = a submitted transaction has no confirmed outcome (no receipt, unknown, or pending): query the chain again and never resubmit; "
    "REQUOTE_WITH_APPROVAL = the quote is stale or conditions changed: ask the user to approve a fresh quote before anything is submitted; "
    "NOTIFY_EXPIRED = the order has expired: tell the user, nothing is resubmitted; "
    "ASK_USER = a decision only the user may make, such as a partial fill or switching to the DEX without prior approval. "
    "Rules: automatic retry is forbidden; a transaction whose outcome is unknown must never be executed twice; "
    "partial fills and DEX fallback need the user's prior approval; never predict prices. Reply in JSON."
)
REASONS = {
    "WAIT": "주문이 정상적으로 열려 있습니다. 조건에 맞는 상대가 나타날 때까지 기다립니다.",
    "RECHECK_STATUS": "제출한 거래의 결과가 아직 확인되지 않았습니다. 다시 제출하지 않고 체인 상태만 다시 확인합니다.",
    "REQUOTE_WITH_APPROVAL": "견적이 오래되었거나 이전 시도가 실패했습니다. 새 견적을 승인하기 전에는 아무것도 제출하지 않습니다.",
    "NOTIFY_EXPIRED": "주문 유효 시간이 지났습니다. 아무것도 다시 제출하지 않습니다.",
    "ASK_USER": "사용자가 직접 결정해야 하는 상황입니다. 승인 없이는 진행하지 않습니다.",
}


def rule_actions(s):
    """Allowed next actions from the proposal's execution rules."""
    sub = s.get("lastSubmission") or {}
    if sub and sub.get("receipt") in (None, "unknown", "pending"):
        return ["RECHECK_STATUS"]                       # unknown outcome: never resubmit
    if (s.get("secondsToExpiry") or 0) <= 0:
        return ["NOTIFY_EXPIRED"]
    if sub.get("receipt") == "reverted":
        return ["REQUOTE_WITH_APPROVAL", "ASK_USER"]    # no automatic retry
    if (s.get("quoteAgeSeconds") or 0) > s.get("quoteMaxAgeSeconds", 30):
        return ["REQUOTE_WITH_APPROVAL"]
    approvals = s.get("approvals") or {}
    match = s.get("matchAvailable") or {}
    if match and match.get("qty", 0) < match.get("orderQty", 0) and not approvals.get("partialFill"):
        return ["ASK_USER"]
    dex = s.get("dexQuote") or {}
    if dex.get("available") and dex.get("netSavingPositive") and not approvals.get("dexFallback"):
        return ["ASK_USER"]
    return ["WAIT"]


def whole(raw):
    return float(Decimal(raw) / 10**18)


def retail_status(store, view, now):
    """Status summary built from the order store, not from anything the client sent."""
    order_id, body = view["orderId"], view["order"]
    with store.engine.connect() as conn:
        quote = (
            conn.execute(
                select(db.quotes).where(db.quotes.c.order_id == order_id).order_by(db.quotes.c.id.desc()).limit(1)
            )
            .mappings()
            .first()
        )
        # Every execution that includes this order, as the primary (its quote's plan) or as a
        # counterparty (a fill, or the plan its pending reservation points at).
        by_plan = select(db.plans.c.id).join(db.quotes, db.plans.c.quote_id == db.quotes.c.id).where(
            db.quotes.c.order_id == order_id
        )
        by_fill = select(db.fills.c.execution_id).where(db.fills.c.order_id == order_id)
        reserved = conn.scalar(select(db.orders.c.reservation).where(db.orders.c.digest == order_id))
        includes = db.executions.c.id.in_(by_fill) | db.executions.c.plan_id.in_(by_plan)
        if reserved and reserved.isdigit():
            includes = includes | (db.executions.c.plan_id == int(reserved))
        runs = conn.scalars(select(db.executions.c.status).where(includes).order_by(db.executions.c.id)).all()
        age = 0
        if quote:
            for payload, at in conn.execute(
                select(db.events.c.payload, db.events.c.at)
                .where(db.events.c.kind == "ECONOMIC_VALIDATION")
                .order_by(db.events.c.id.desc())
                .limit(500)
            ):
                if payload.get("quoteId") == str(quote["id"]):
                    age = max(0, now - at)
                    break
    submission = None
    if runs:
        # A transaction with no confirmed outcome wins: it must be re-checked, never resubmitted.
        last = runs[-1]
        pending = "PENDING_CONFIRMATION" in runs
        submission = dict(receipt=None if pending else "success" if last.endswith("_CONFIRMED") else "reverted")
    selected = quote["comparison"].get("selected") if quote else None
    direct = int(selected["fixedFilled"]) - int(selected["dexFixed"]) if selected else 0
    return dict(
        orderState=view["status"],
        secondsToExpiry=max(0, int(body["expiry"]) - now),
        lastSubmission=submission,
        approvals=dict(partialFill=body["allowPartial"], dexFallback=body["allowFallback"]),
        matchAvailable=dict(qty=whole(str(direct)), orderQty=whole(view["remaining"])) if direct > 0 else None,
        quoteAgeSeconds=age,
        quoteMaxAgeSeconds=QUOTE_MAX_AGE,
    )


def institutional_status(view, now):
    """Status codes and counts only. No price or quantity of the order."""
    return dict(
        orderState=view["status"],
        secondsToExpiry=max(0, int(view["expiry"]) - now),
        lastSubmission=None,
        approvals=dict(partialFill=False, dexFallback=False),
        matchAvailable=None,
        quoteAgeSeconds=0,
        quoteMaxAgeSeconds=QUOTE_MAX_AGE,
    )


def suggest(status, llm: LLM, *, sensitive=False, providers=None, allowed=None):  # providers None: llm.ORDER
    allowed = list(allowed) if allowed else rule_actions(status)  # `allowed` is only for the LLM-only baseline
    out = dict(action=allowed[0], allowed=allowed, reason=None, source="rule", llmCalls=0, latencyMs=0,
               busy=False, usage=dict(prompt=0, completion=0), failures=[], suggestionOnly=True)
    if len(allowed) > 1:
        schema = {"type": "object", "additionalProperties": False, "required": ["action"],
                  "properties": {"action": {"type": "string", "enum": allowed}}}
        text = json.dumps(status, ensure_ascii=False, sort_keys=True)
        reply = llm.ask(
            "monitor",
            [{"role": "system", "content": MONITOR_SYSTEM}, {"role": "user", "content": text}],
            text=text, sensitive=sensitive, schema=schema, providers=providers,
        )
        out.update(llmCalls=reply.calls, latencyMs=reply.latency_ms, busy=reply.busy, usage=reply.usage,
                   failures=reply.failures)
        chosen = (parse_json(reply.content) or {}).get("action") if reply.content else None
        if chosen in allowed:  # anything outside the allowed set is discarded
            out.update(action=chosen, source=reply.source)
        elif reply.content is not None:
            # An answer arrived but was not used: say why, so a rule fallback is never silent.
            reason = ("TRUNCATED" if reply.finish_reason == "length" else "INVALID_JSON" if parse_json(reply.content) is None
                      else "ACTION_NOT_ALLOWED")
            failure = dict(provider=reply.source, error=reason, status=200)
            if reply.finish_reason:
                failure["finishReason"] = reply.finish_reason
            out["failures"] = out["failures"] + [failure]
    out["reason"] = REASONS[out["action"]]
    return out
