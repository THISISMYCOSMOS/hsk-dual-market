"""Read-only order advice adapted from claude/llm-agent's rule-first monitor."""

import json
import time

import httpx


TERMINAL = frozenset({"FILLED", "CANCELLED", "CANCELLED_ONCHAIN", "EXPIRED", "UNFILLED", "FAILED"})


def next_actions(status, reason=None):
    if status in {"RESERVED", "SUBMITTING", "PENDING_CONFIRMATION", "CANCEL_PENDING"}:
        return ("CHECK_RECEIPT",)
    if status in TERMINAL:
        return ("VIEW_RESULT",)
    if reason == "APPROVAL_REQUIRED":
        return ("ASK_USER",)
    if reason in {"INSUFFICIENT_BALANCE", "INSUFFICIENT_ALLOWANCE"}:
        return ("CHECK_WALLET",)
    if reason in {"COST_BOUND_UNKNOWN", "SIMULATION_FAILED"}:
        return ("CHECK_QUOTE", "ASK_USER")
    return ("WAIT",)


def suggestion(facts, client=None):
    allowed = next_actions(facts["status"], facts.get("reason"))
    action, attempts, tokens = allowed[0], 0, 0
    if len(allowed) > 1 and client is not None:
        status = {key: facts.get(key) for key in ("status", "reason")}
        schema = {"type": "object", "additionalProperties": False, "required": ["action"],
                  "properties": {"action": {"type": "string", "enum": list(allowed)}}}
        attempts = 1
        try:
            message, usage = client(
                [{"role": "system", "content": "Choose one allowed next action to display. Return JSON."},
                 {"role": "user", "content": json.dumps({"state": status, "allowed": allowed})}],
                [], 5, schema=schema, max_tokens=24)
            tokens = int(usage.get("total_tokens", 0))
            selected = json.loads(message["content"])["action"]
            if selected in allowed:
                action = selected
        except (httpx.HTTPError, OSError, ValueError, TypeError, KeyError, AttributeError):
            pass
    return action, attempts, tokens


def order_details(facts, action):
    details = {"Order status": facts["status"], "Suggested next step": {
        "CHECK_RECEIPT": "Check the existing receipt", "VIEW_RESULT": "View the order result",
        "CHECK_WALLET": "Check balance and allowance", "CHECK_QUOTE": "Review a fresh quote",
        "ASK_USER": "Review the order conditions", "WAIT": "Wait for eligible counterparties",
    }[action]}
    expiry = facts.get("expiresAt")
    if expiry and facts["status"] in {"OPEN", "PENDING"}:
        details["Order validity remaining"] = f"{max(0, int(expiry - time.time()))} s"
        details["Match time"] = "Awaiting a qualifying order or quote"
    if "matchingMs" in facts:
        duration = facts["matchingMs"]
        details["Last matching scan"] = f"{duration} ms" if duration is not None else "Waiting for first evaluation"
    if facts.get("lastChecked"):
        details["Last evaluation (UTC)"] = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(facts["lastChecked"]))
    return details
