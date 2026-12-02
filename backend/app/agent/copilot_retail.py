"""Read-only views of the existing retail route engine and the user's own receipts."""

from decimal import Decimal
import re
import time

from sqlalchemy import or_, select

from ..api.route_preview import RoutePreview, compare_preview
from ..api.retail import retail_quote_net, retail_route_costs
from ..models import tables as db
from .copilot import reply_base
from .copilot_intent import FORM_TERMS, cash_terms, quantities, request_side
from .order_chat import FIELDS, compare, quote_currency, validated
from .wallet_status import units


def fulfilled_source(profile, block=None):
    return {"network": profile.name, "chainId": profile.chain_id, "block": block, "fetchedAt": int(time.time()),
            "status": "FORK" if profile.name == "MAINNET_FORK" else profile.name}


def compare_routes(arguments, profile, worker, maker=None):
    source = fulfilled_source(profile)
    if worker.mode not in {"MOCK", "FORK"}:
        return {"state": "NOT_AVAILABLE", "source": source, "facts": {},
                "message": "Execution route comparisons are available in simulation mode."}
    missing = {"limitPrice": "limit price", "maxCost": "maximum cost",
               "minSaving": "minimum savings", "maxServiceFee": "maximum service fee"}
    unavailable = [label for key, label in missing.items() if arguments.get(key) in {"", None}]
    if unavailable:
        return {"state": "NOT_AVAILABLE", "source": source, "facts": {"Required conditions": ", ".join(unavailable)},
                "message": "Enter the missing conditions in the existing order form to compare routes."}
    terms = RoutePreview.model_validate({**arguments, "side": arguments["side"].title()})
    result = compare_preview(worker.store, worker, terms, maker)
    source["block"] = str(result["blockNumber"])
    selected = result["selected"]
    names = {
        "DEX": {"DEX_ONLY", "VALID_DEX_ROUTE"},
        "Direct": {"DIRECT_MATCH", "MULTI_ORDER_MATCH", "PARTIAL_AND_KEEP"},
        "Hybrid": {"HYBRID_MATCH"},
    }
    rows = []
    for label, kinds in names.items():
        pool = [candidate for candidate in result["candidates"] if candidate["kind"] in kinds]
        eligible = [candidate for candidate in pool if candidate["eligible"] and candidate["savings"]]
        best = selected if selected in eligible else max(
            eligible, key=lambda candidate: int(candidate["savings"][0]["conservativeSaving"]), default=None,
        )
        if best is None and label == "DEX":
            best = next((candidate for candidate in pool if candidate["kind"] == "DEX_ONLY" and candidate["savings"]), None)
        if best is None:
            status = next((candidate["reason"] for candidate in pool if candidate["reason"]), None)
            status = status or ("DEX disabled" if label == "Hybrid" and not terms.allowDex else "No eligible route")
            rows.append([label, "—", "—", status])
            continue
        owner = best["savings"][0]
        costs = retail_route_costs({"savings": [owner]})
        net = format(retail_quote_net(terms.side == "Sell", owner["gross"], costs), "f") if costs else "—"
        baseline = best["kind"] == "DEX_ONLY"
        rows.append([label, net, "Benchmark" if baseline else units(owner["conservativeSaving"]),
                     "Selected" if best is selected else "Reference only" if baseline else "Eligible"])
    facts = {
        "Side": terms.side,
        "Requested WHSK": terms.amount,
        "Limit price (USDT/WHSK)": terms.limitPrice,
        "Maximum service fee (USDT)": terms.maxServiceFee,
        "DEX enabled": "Yes" if terms.allowDex else "No",
        "Selected route": selected["kind"] if selected else "No eligible alternative",
        "Search coverage": "Bounded" if result["truncated"] else "Complete within current search policy",
    }
    if selected and selected.get("feeUpper") is not None:
        facts["Maximum feasible total service fee (USDT)"] = units(selected["feeUpper"])
    return {"state": "AVAILABLE", "source": source, "facts": facts,
            "table": {"columns": ["Route", "Net receive/pay (USDT)", "Your savings (USDT)", "Status"], "rows": rows}}


def explicit_draft(data):
    """Handle combined, explicit asset/quantity/limit commands with the existing guardrails."""
    side = request_side(data.text)
    amounts = quantities(data.text)
    given = cash_terms(data.text)
    if not side or len(amounts) != 1 or "limitPrice" not in given:
        return None
    draft = {"side": side, "amount": amounts[0], "price": given.pop("limitPrice")}
    draft.update({FORM_TERMS[key]: value for key, value in given.items()})
    relation = re.search(r"(?:USDT\s*)?(이상|이하)", data.text)
    if relation:
        draft["priceRelation"] = "MIN" if relation[1] == "이상" else "MAX"
    for key, cue in (("allowPartial", r"부분\s*체결|partial fills"), ("allowDex", r"DEX(?![A-Za-z0-9])")):
        denied = re.search(rf"(?:{cue}).{{0,12}}(?:금지|불가|안\s*돼|off|no)", data.text, re.I)
        allowed = re.search(rf"(?:{cue}).{{0,12}}(?:허용|가능|on\b|yes)", data.text, re.I)
        if bool(denied) != bool(allowed):
            draft[key] = bool(allowed)
    expiration = re.search(r"(?:만료(?:\s*시간)?\s*(?:는|을|를)?\s*)?(\d{1,4})\s*시간", data.text)
    if expiration:
        draft["hours"] = expiration[1]
    normalized = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", data.text)
    normalized = re.sub(r"(?i)(DEX)(?=[가-힣])", r"\1 ", normalized)
    normalized += " 매도" if side == "SELL" else " 매수"
    proposals, question, unsupported = validated(normalized, FIELDS, data.current, draft, quote_currency("retail", data.pair))
    explanation = (
        "요청하신 조건을 주문 초안으로 정리했습니다. 주문창에 반영하기 전에 확인해 주세요."
        if re.search(r"[가-힣]", data.text)
        else "I prepared the requested order draft. Review the conditions before applying them to the order form."
    )
    return {**reply_base(), "proposals": proposals, "comparison": compare(data.current, proposals),
            "question": question, "unsupported": unsupported,
            "explanation": explanation if proposals else None}


def order_receipt_facts(store, order_id):
    with store.engine.connect() as conn:
        order = store.one(conn, order_id)
        own = select(db.fills.c.execution_id).where(db.fills.c.order_id == order_id)
        row = conn.execute(
            select(db.executions.c.status, db.executions.c.receipt, db.quotes.c.comparison)
            .select_from(db.executions.join(db.plans, db.executions.c.plan_id == db.plans.c.id)
                         .join(db.quotes, db.plans.c.quote_id == db.quotes.c.id))
            .where(or_(db.quotes.c.order_id == order_id, db.executions.c.id.in_(own)))
            .order_by(db.executions.c.id.desc()).limit(1)
        ).mappings().first()
    order_data = order["body"]
    selling = order_data["kind"] == "EXACT_IN"
    fixed, limit = int(order_data["fixedAmount"]), int(order_data["limitAmount"])
    facts = {
        "Filled quantity (WHSK)": units(fixed - int(order["remaining"]), 18),
        "Remaining quantity (WHSK)": units(order["remaining"], 18),
        "Signed limit (USDT/WHSK)": f"{Decimal(limit) * 10**12 / fixed:.12f}",
        "Signed maximum service fee (USDT)": units(order_data.get("maxServiceFee") or 0),
    }
    if not row or not row["receipt"]:
        return facts
    receipt = row["receipt"]
    selected = row["comparison"].get("selected") or {}
    entry = next((item for item in selected.get("savings", []) if item["orderId"] == order_id), None)
    participant = next((item for item in receipt.get("participants", []) if item["orderId"] == order_id), None)
    if entry:
        facts["DEX benchmark (USDT)"] = units(entry["dexGross"])
        facts["Estimated service fee (USDT)"] = units(entry["costs"]["service"])
        facts["Estimated savings (USDT)"] = units(entry["conservativeSaving"])
    if row["status"] == "FORK_CONFIRMED" and participant:
        cash, base = (participant["received"], participant["spent"]) if selling else (participant["spent"], participant["received"])
        facts["Reconciled cash (USDT)"] = units(cash)
        if int(base):
            facts["Reconciled average price (USDT/WHSK)"] = f"{Decimal(cash) * 10**12 / int(base):.12f}"
        if receipt.get("transactionHash"):
            facts["Local transaction"] = receipt["transactionHash"]
        facts["Realized savings"] = "No measured counterfactual"
    elif row["status"] == "MOCK_CONFIRMED":
        facts["Settlement evidence"] = "MOCK"
    return facts
