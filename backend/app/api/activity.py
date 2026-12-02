"""Read models for retail execution monitoring."""

from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, localcontext
import threading
import time
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import Field
from sqlalchemy import Integer, cast, select

from ..models import tables as db
from ..optimizer.search import Entry, Search, _compare
from ..quote_engine.window import QuoteUnavailable, collect
from ..schemas.orders import Model, USDT, WHSK, Order
from .retail import Quantity, original_dex_result, retail_route_costs


Cash = Annotated[str, Field(pattern=r"^\d{1,10}(\.\d{1,6})?$")]


class RoutePreview(Model):
    side: Literal["Buy", "Sell"]
    amount: Quantity
    limitPrice: Cash
    maxCost: Cash
    minSaving: Cash
    allowDex: bool


_EVENT_FIELDS = {
    "ORDER_CREATED": (),
    "ORDER_CANCELLED": (),
    "ORDER_EXPIRED": (),
    "EVENT_DETECTED": ("orders",),
    "FILTERING": (),
    "QUOTE_GENERATION": (),
    "OPTIMIZATION": (),
    "ECONOMIC_VALIDATION": ("quoteId",),
    "SIMULATION": (),
    "FINAL_STATE_CHECK": (),
    "PENDING_CONFIRMATION": ("executionId",),
    "SUBMISSION": (),
    "CONFIRMATION": ("executionId",),
    "TRANSACTION_CONFIRMED": ("executionId",),
    "TRANSACTION_FAILED": ("executionId",),
    "RECONCILIATION": ("executionId",),
    "NO_MATCH": (),
    "COST_BOUND_UNKNOWN": (),
    "INSUFFICIENT_SAVING": (),
    "STALE_SNAPSHOT": ("executionId",),
    "RPC_UNAVAILABLE": (),
    "AI_CALL": ("llmCalls", "tokens", "latencyMs", "plannerError"),
}


def _route(candidate):
    keys = ("kind", "fixedFilled", "dexFixed", "eligible", "reason")
    return {key: candidate[key] for key in keys} | {
        "netSavingsMicroUSDT": candidate.get("totalConservativeSavingUSDT"),
    }


def _quote(row):
    data = row["comparison"]
    candidates = data["candidates"]
    selected = data["selected"]
    # Keep the decision visible when a bounded search generates many candidates.
    routes = [candidate for candidate in candidates if candidate != selected][:11]
    if selected is not None:
        routes.insert(0, selected)
    return {
        "id": row["id"],
        "blockNumber": data["blockNumber"],
        "evidence": data["evidence"],
        "combinationsChecked": data["combinationsChecked"],
        "truncated": data["truncated"],
        "candidateCount": len(candidates),
        "selected": _route(selected) if selected is not None else None,
        "candidates": [_route(c) for c in routes],
    }


def _settlement(row):
    receipt = row["receipt"] or {}
    route = row["plan"]["candidate"]
    return {
        "id": row["id"],
        "quoteId": row["quote_id"],
        "status": row["status"],
        "route": _route(route),
        "evidence": receipt.get("evidence"),
        "transactionHash": receipt.get("transactionHash"),
        "gasUnits": receipt.get("gasUnits"),
    }


def _preview_order(terms: RoutePreview, now: int) -> Order:
    selling = terms.side == "Sell"
    quantity = Decimal(terms.amount)
    with localcontext() as context:
        context.prec = 80
        fixed = int(quantity * 10**18)
        cash = quantity * Decimal(terms.limitPrice) * 10**6
        limit = int(cash.to_integral_value(rounding=ROUND_CEILING if selling else ROUND_FLOOR))
    if Decimal(terms.limitPrice) <= 0 or limit <= 0:
        raise HTTPException(422, "INVALID_LIMIT_PRICE")
    return Order(
        maker="0x" + "0" * 39 + "1",  # Quote-only placeholder. It is never registered or signed.
        tokenIn=WHSK if selling else USDT,
        tokenOut=USDT if selling else WHSK,
        kind="EXACT_IN" if selling else "EXACT_OUT",
        fixedAmount=str(fixed),
        limitAmount=str(limit),
        nonce="0",
        expiry=str(now + 60),
        timing="IMMEDIATE",
        allowPartial=False,
        allowDex=terms.allowDex,
        allowFallback=False,
        priority="SAVINGS",
        maxCost=str(int(Decimal(terms.maxCost) * 10**6)),
        minSaving=str(int(Decimal(terms.minSaving) * 10**6)),
    )


def _preview_result(terms: RoutePreview, comparison, mode: str):
    mode_name = "HSK Fork" if mode == "FORK" else "Retail Simulation"
    result = dict(
        status="No Better Route",
        mode=mode_name,
        side=terms.side,
        amount=Decimal(terms.amount),
        asset="WHSK",
        unit="USDT",
        total=None,
        seller=None,
        buyer=None,
        legs=[],
        details={"execution": "Indicative quote", "block": comparison["blockNumber"]},
    )
    selected = comparison["selected"]
    if not selected:
        result = original_dex_result(result, comparison)
    else:
        filled = int(selected["fixedFilled"])
        dex = int(selected["dexFixed"])
        trader, *peers = selected["savings"]
        trader_costs = retail_route_costs({"savings": [trader]})
        primary = Decimal(trader["conservativeSaving"]) / 10**6
        opposing = Decimal(sum(int(peer["conservativeSaving"]) for peer in peers)) / 10**6
        gross = Decimal(trader["gross"]) / 10**6
        selling = terms.side == "Sell"
        cost = Decimal(str(trader_costs["total"]))
        result["details"]["referenceNet"] = gross - cost if selling else gross + cost
        result.update(
            status="Route Found",
            total=primary + opposing,
            seller=primary if selling else opposing,
            buyer=opposing if selling else primary,
            legs=[
                dict(label=label, qty=Decimal(qty) / 10**18)
                for label, qty in (("Direct", filled - dex), ("DEX", dex)) if qty
            ],
            routeCosts=retail_route_costs(selected),
            traderCosts=trader_costs,
        )
    return result | {"activityPreview": _quote({"id": 0, "comparison": comparison})}


def activity_api(store, profile, worker):
    router = APIRouter()
    preview_slots = threading.BoundedSemaphore(4)

    @router.post("/retail/route-preview")
    def preview(terms: RoutePreview, response: Response):
        if worker.mode not in {"MOCK", "FORK"}:
            raise HTTPException(403, "ROUTE_PREVIEW_UNAVAILABLE")
        if not preview_slots.acquire(blocking=False):
            raise HTTPException(429, "QUOTE_CAPACITY_REACHED")
        response.headers["Cache-Control"] = "no-store"
        try:
            now = int(time.time())
            draft = _preview_order(terms, now)
            with store.engine.connect() as conn:
                others = [
                    entry for entry in store.active(conn, now)
                    if entry.order.allowAutoExecution is not False
                ]
            entry = Entry("indicative", draft, int(draft.fixedAmount), 0)
            search = Search()
            market = collect(worker.market, entry, others, now, search, trace=False)
            comparison = _compare(entry, others, market, int(time.time()), search)
            return _preview_result(terms, comparison, worker.mode)
        except QuoteUnavailable as exc:
            raise HTTPException(503, str(exc)) from exc
        finally:
            preview_slots.release()

    @router.get("/agent/activity")
    def activity(
        response: Response,
        order_id: str | None = Query(None, alias="orderId", pattern=r"^0x[0-9a-fA-F]{64}$"),
    ):
        response.headers["Cache-Control"] = "no-store"
        quotes = select(db.quotes.c.id, db.quotes.c.comparison)
        events = select(db.events).where(db.events.c.kind.in_(_EVENT_FIELDS))
        executions = (
            select(db.executions.c.id, db.executions.c.status, db.executions.c.receipt,
                   db.plans.c.quote_id, db.plans.c.plan)
            .select_from(db.executions.join(db.plans))
        )
        if order_id:
            order_id = order_id.lower()
            # A passive fill can originate from another order's quote.
            filled = select(db.fills.c.execution_id).where(db.fills.c.order_id == order_id)
            executions = executions.join(db.quotes, db.quotes.c.id == db.plans.c.quote_id).where(
                (db.quotes.c.order_id == order_id) | db.executions.c.id.in_(filled)
            )
            quotes = quotes.where(
                (db.quotes.c.order_id == order_id)
                | db.quotes.c.id.in_(executions.with_only_columns(db.plans.c.quote_id).correlate(None))
            )
            events = events.where(
                (db.events.c.payload["orderId"].as_string() == order_id)
                | cast(db.events.c.payload["executionId"].as_string(), Integer).in_(
                    executions.with_only_columns(db.executions.c.id)
                )
            )

        with store.engine.connect() as conn:
            recent_events = []
            for row in conn.execute(events.order_by(db.events.c.id.desc()).limit(20)).mappings():
                payload = row["payload"]
                recent_events.append({
                    "id": row["id"], "at": row["at"], "kind": row["kind"],
                    "data": {key: payload[key] for key in _EVENT_FIELDS[row["kind"]] if key in payload},
                })
            quote_rows = conn.execute(quotes.order_by(db.quotes.c.id.desc()).limit(12)).mappings()
            execution_rows = conn.execute(executions.order_by(db.executions.c.id.desc()).limit(5)).mappings()
            recent_quotes = [_quote(row) for row in quote_rows]
            recent_settlements = [_settlement(row) for row in execution_rows]
        return {
            "network": profile.name,
            "chainId": profile.chain_id,
            "action": profile.action,
            "healthy": worker.last_error is None,
            "quotes": recent_quotes,
            "settlements": recent_settlements,
            "events": recent_events,
        }

    return router
