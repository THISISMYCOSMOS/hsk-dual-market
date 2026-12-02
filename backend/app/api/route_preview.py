"""Read-only retail estimates against the active order book."""

from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, localcontext
import threading
import time
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import Field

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
    return result


def route_preview_api(store, worker):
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

    return router
