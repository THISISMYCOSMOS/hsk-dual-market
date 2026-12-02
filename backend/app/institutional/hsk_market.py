"""Read-only estimates from selected HashKey Exchange Hong Kong spot books."""

import asyncio
import re
import time
from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, HTTPException, Response
from pydantic import Field

from ..schemas.orders import Model

BASE_URL = "https://api-pro.hashkey.com"
SYMBOL = "HSKUSD"
OTHER_SPOT_SYMBOLS = ("BTCUSD", "BTCHKD", "ETHUSD", "ETHHKD")
VENUE = "HashKey Exchange Hong Kong"
BOOK_DEPTH = 50
MAX_BOOK_AGE_MS = 120_000
CACHE_SECONDS = 2
DECIMAL_PATTERN = r"^[0-9]{1,18}(\.[0-9]{1,18})?$"
DecimalText = Annotated[str, Field(pattern=DECIMAL_PATTERN)]


class QuoteInput(Model):
    side: Literal["Buy", "Sell"]
    quantity: DecimalText
    limitPrice: DecimalText | None = None


class MarketUnavailable(ValueError):
    pass


@dataclass(frozen=True)
class OrderBounds:
    min_quantity: Decimal
    max_quantity: Decimal
    min_notional: Decimal
    max_notional: Decimal


@dataclass(frozen=True)
class Rules:
    quantity_step: Decimal
    price_tick: Decimal
    limit: OrderBounds
    market: OrderBounds
    professional_only: bool


@dataclass(frozen=True)
class Level:
    price: Decimal
    quantity: Decimal


@dataclass(frozen=True)
class Snapshot:
    rules: Rules
    timestamp: int
    bids: tuple[Level, ...]
    asks: tuple[Level, ...]


def _decimal(value):
    if not isinstance(value, str) or not re.fullmatch(DECIMAL_PATTERN, value):
        raise MarketUnavailable("Invalid HashKey Exchange market data.")
    result = Decimal(value)
    if result <= 0:
        raise MarketUnavailable("Invalid HashKey Exchange market data.")
    return result


def _rules(data, symbol):
    asset, currency = symbol[:-3], symbol[-3:]
    if (
        data["symbol"] != symbol
        or data["site"] != "HK"
        or data["baseAsset"] != asset
        or data["quoteAsset"] != currency
        or type(data["retailAllowed"]) is not bool
        or (symbol == SYMBOL and data["retailAllowed"])
        or data["piAllowed"] is not True
        or data["corporateAllowed"] is not True
        or data["isAggregate"] is not False
    ):
        raise MarketUnavailable(f"HashKey Exchange {asset}/{currency} market data could not be verified.")
    if data["status"] != "TRADING":
        raise MarketUnavailable(f"HashKey Exchange {asset}/{currency} is not currently trading.")
    filters = {item["filterType"]: item for item in data["filters"]}
    lots = filters["LOT_SIZE"]
    amounts = filters["TRADE_AMOUNT"]
    minimum = _decimal(filters["MIN_NOTIONAL"]["minNotional"])
    rules = Rules(
        _decimal(lots["stepSize"]),
        _decimal(filters["PRICE_FILTER"]["tickSize"]),
        OrderBounds(
            _decimal(lots["minQty"]),
            _decimal(lots["maxQty"]),
            max(minimum, _decimal(amounts["minAmount"])),
            _decimal(amounts["maxAmount"]),
        ),
        OrderBounds(
            _decimal(lots["marketOrderMinQty"]),
            _decimal(lots["marketOrderMaxQty"]),
            max(minimum, _decimal(amounts["marketOrderMinAmount"])),
            _decimal(amounts["marketOrderMaxAmount"]),
        ),
        not data["retailAllowed"],
    )
    if any(
        bounds.min_quantity > bounds.max_quantity or bounds.min_notional > bounds.max_notional
        for bounds in (rules.limit, rules.market)
    ):
        raise MarketUnavailable("HashKey Exchange returned inconsistent spot trading limits.")
    return rules


def _timestamp(value):
    now = int(time.time() * 1000)
    if type(value) is not int or not now - MAX_BOOK_AGE_MS <= value <= now + 5000:
        raise MarketUnavailable("The HashKey Exchange order book is not current.")
    return value


def _levels(rows, *, reverse, rules):
    if (
        not isinstance(rows, list)
        or len(rows) > BOOK_DEPTH
        or any(not isinstance(row, list) or len(row) != 2 for row in rows)
    ):
        raise MarketUnavailable("Invalid HashKey Exchange market depth.")
    levels = [
        Level(_decimal(price), _decimal(quantity)) for price, quantity in rows
    ]
    with localcontext(prec=80):
        if any(
            level.price % rules.price_tick or level.quantity % rules.quantity_step
            for level in levels
        ):
            raise MarketUnavailable("HashKey Exchange depth does not match the trading units.")
    return tuple(sorted(levels, key=lambda level: level.price, reverse=reverse))


async def fetch_snapshot(symbol):
    params = {"symbol": symbol, "site": "HK"}
    try:
        async with httpx.AsyncClient(base_url=BASE_URL, timeout=5) as client:
            info, depth = await asyncio.gather(
                client.get("/api/v1/exchangeInfo", params=params),
                client.get("/quote/v1/depth/merged", params={**params, "limit": BOOK_DEPTH}),
            )
            info.raise_for_status()
            depth.raise_for_status()
        rules = _rules(info.json(), symbol)
        book = depth.json()
        snapshot = Snapshot(
            rules,
            _timestamp(book["t"]),
            _levels(book["b"], reverse=True, rules=rules),
            _levels(book["a"], reverse=False, rules=rules),
        )
        if snapshot.bids and snapshot.asks and snapshot.bids[0].price >= snapshot.asks[0].price:
            raise MarketUnavailable("HashKey Exchange returned a crossed order book.")
        return snapshot
    except MarketUnavailable:
        raise
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
        raise MarketUnavailable("HashKey Exchange market data is unavailable.") from exc


def _text(value):
    return format(value, "f")


def _level_view(level):
    return {"price": _text(level.price), "quantity": _text(level.quantity)}


def _book_view(snapshot, symbol):
    rules = snapshot.rules
    return {
        "symbol": symbol,
        "asset": symbol[:-3],
        "currency": symbol[-3:],
        "venue": VENUE,
        "professionalOnly": rules.professional_only,
        "status": "TRADING",
        "timestamp": snapshot.timestamp,
        "quantityStep": _text(rules.quantity_step),
        "priceTick": _text(rules.price_tick),
        "minQuantity": _text(rules.limit.min_quantity),
        "minMarketQuantity": _text(rules.market.min_quantity),
        "minNotional": _text(rules.limit.min_notional),
        "minMarketNotional": _text(rules.market.min_notional),
        "bids": [_level_view(level) for level in snapshot.bids],
        "asks": [_level_view(level) for level in snapshot.asks],
    }


def _validate_notional(amount, bounds, currency):
    if not bounds.min_notional <= amount <= bounds.max_notional:
        raise HTTPException(
            422,
            f"Order value must be between {_text(bounds.min_notional)} and "
            f"{_text(bounds.max_notional)} {currency}.",
        )


def _estimate(request, snapshot, symbol):
    asset, currency = symbol[:-3], symbol[-3:]
    rules = snapshot.rules
    quantity = Decimal(request.quantity)
    limit = None if request.limitPrice is None else Decimal(request.limitPrice)
    bounds = rules.market if limit is None else rules.limit
    if not bounds.min_quantity <= quantity <= bounds.max_quantity or quantity % rules.quantity_step:
        raise HTTPException(
            422,
            f"Quantity must be between {_text(bounds.min_quantity)} and "
            f"{_text(bounds.max_quantity)} {asset} in increments of {_text(rules.quantity_step)} {asset}.",
        )
    if limit is not None:
        if limit <= 0 or limit % rules.price_tick:
            raise HTTPException(422, f"Enter a positive price in increments of {_text(rules.price_tick)} {currency}.")
        _validate_notional(quantity * limit, bounds, currency)

    buy = request.side == "Buy"
    remaining = quantity
    gross = Decimal(0)
    fills = []
    for level in snapshot.asks if buy else snapshot.bids:
        if limit is not None and (level.price > limit if buy else level.price < limit):
            break
        size = min(remaining, level.quantity)
        notional = level.price * size
        fills.append({**_level_view(Level(level.price, size)), "notional": _text(notional)})
        gross += notional
        remaining -= size
        if not remaining:
            break
    # An incomplete estimate cannot establish the order's minimum value, but
    # exceeding the maximum with the available portion already makes it invalid.
    if limit is None and (not remaining or gross > bounds.max_notional):
        _validate_notional(gross, bounds, currency)
    filled = quantity - remaining
    return {
        "side": request.side,
        "quantity": _text(quantity),
        "filledQuantity": _text(filled),
        "remainingQuantity": _text(remaining),
        "grossAmount": _text(gross),
        "averagePrice": _text((gross / filled).quantize(Decimal("0.00000001"))) if filled else None,
        "status": "FULL" if not remaining else "PARTIAL" if filled else "NO_FILL",
        "levels": fills,
        "timestamp": snapshot.timestamp,
        "limitPrice": _text(limit) if limit is not None else None,
    }


def _spot_api(symbol, path):
    router = APIRouter(prefix=path)
    lock = asyncio.Lock()
    cached = None
    cached_at = 0.0

    async def current_snapshot():
        nonlocal cached, cached_at
        async with lock:
            try:
                if cached is None or time.monotonic() - cached_at >= CACHE_SECONDS:
                    cached = await fetch_snapshot(symbol)
                    cached_at = time.monotonic()
                _timestamp(cached.timestamp)
                return cached
            except MarketUnavailable as exc:
                cached = None
                raise HTTPException(503, str(exc)) from exc

    @router.get("")
    async def book(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return _book_view(await current_snapshot(), symbol)

    @router.post("/quote")
    async def quote(request: QuoteInput, response: Response):
        response.headers["Cache-Control"] = "no-store"
        snapshot = await current_snapshot()
        with localcontext(prec=80):
            return _estimate(request, snapshot, symbol)

    return router


def spot_api():
    router = APIRouter(prefix="/institutional")
    router.include_router(_spot_api(SYMBOL, "/hsk-usd"))
    for symbol in OTHER_SPOT_SYMBOLS:
        router.include_router(_spot_api(symbol, f"/spot/{symbol}"))
    return router
