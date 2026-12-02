"""Persistent local institutional limit book driven by submitted orders."""

import time
from contextlib import nullcontext
from decimal import Decimal

from sqlalchemy import func, or_, select

from ..models.tables import institutional_limit_fills as fills
from ..models.tables import institutional_limit_orders as orders
from .markets import ASSETS, FX, LEGACY_PRICE_DECIMALS, OFFICIAL_LIMIT_PAIRS, lot_size
from .private import Intent


def _now(now):
    return int(time.time()) if now is None else now


def _exact(value):
    return format(value.normalize(), "f")


def _units(asset, currency):
    rules = OFFICIAL_LIMIT_PAIRS.get((asset, currency))
    if rules:
        return rules.quantity_step, rules.price_decimals
    return lot_size(asset), LEGACY_PRICE_DECIMALS


def _price(price_per_lot, lot, decimals):
    return _exact(Decimal(price_per_lot).scaleb(-decimals) / lot)


def _active(asset, currency, now):
    return (
        orders.c.asset == asset,
        orders.c.currency == currency,
        orders.c.remaining > 0,
        orders.c.expiry > now,
        orders.c.cancelled_at.is_(None),
    )


def _validate(taker):
    if taker.timing != "LIMIT" or taker.delivery != "Mock" or taker.maker != "A":
        raise ValueError("PRIVATE_PREORDER_REQUIRED")
    rules = OFFICIAL_LIMIT_PAIRS.get((taker.asset, taker.quoteCurrency))
    if not rules:
        return
    if not rules.min_lots <= taker.qty <= rules.max_lots:
        raise ValueError("ORDER_QUANTITY_OUT_OF_RANGE")
    tick_per_lot = int(Decimal(rules.price_tick).scaleb(rules.price_decimals - rules.lot_decimals))
    if taker.price % tick_per_lot:
        raise ValueError("ORDER_PRICE_OFF_TICK")
    cash_scale = 10**rules.price_decimals
    notional = taker.price * taker.qty
    if not rules.min_notional * cash_scale <= notional <= rules.max_notional * cash_scale:
        raise ValueError("ORDER_NOTIONAL_OUT_OF_RANGE")


class SharedBook:
    def __init__(self, store):
        self.store = store

    @staticmethod
    def _get(conn, key, now):
        # Read the order and its fills in one snapshot, even while another client trades.
        matches = orders.outerjoin(
            fills, or_(fills.c.maker_id == orders.c.id, fills.c.taker_id == orders.c.id)
        )
        rows = conn.execute(
            select(
                orders,
                fills.c.qty.label("fill_qty"),
                fills.c.price.label("fill_price"),
                fills.c.timestamp,
            )
            .select_from(matches)
            .where(orders.c.token_digest == key)
            .order_by(fills.c.id)
        ).mappings().all()
        if not rows:
            return None
        order = rows[0]
        lot, decimals = _units(order["asset"], order["currency"])
        remaining = order["remaining"]
        if order["cancelled_at"] is not None:
            status = "CANCELLED"
        elif remaining == 0:
            status = "FILLED"
        elif order["expiry"] <= now:
            status = "EXPIRED"
        else:
            status = "OPEN"
        return dict(
            status=status,
            expiry=order["expiry"],
            limitPrice=_price(order["price"], lot, decimals),
            remainingQuantity=_exact(remaining * lot),
            filledQuantity=_exact((order["qty"] - remaining) * lot),
            result=dict(
                side=order["side"],
                asset=order["asset"],
                unit=order["currency"],
                amount=float(order["qty"] * lot),
            ),
            fills=[
                dict(
                    price=_price(row["fill_price"], lot, decimals),
                    quantity=_exact(row["fill_qty"] * lot),
                    notional=_exact(Decimal(row["fill_price"] * row["fill_qty"]).scaleb(-decimals)),
                    timestamp=row["timestamp"],
                )
                for row in rows
                if row["fill_qty"] is not None
            ],
        )

    def get(self, key, now=None):
        with self.store.engine.connect() as conn:
            return self._get(conn, key, _now(now))

    @staticmethod
    def _match(conn, key, taker, now, created):
        order_id = conn.execute(
            orders.insert().values(
                token_digest=key,
                asset=taker.asset,
                currency=taker.quoteCurrency,
                side=taker.side,
                qty=taker.qty,
                remaining=taker.qty,
                price=taker.price,
                created=created,
                expiry=taker.expiry,
            )
        ).inserted_primary_key[0]
        if taker.side == "Buy":
            side, crossed, price_order = "Sell", orders.c.price <= taker.price, orders.c.price.asc()
        else:
            side, crossed, price_order = "Buy", orders.c.price >= taker.price, orders.c.price.desc()
        makers = conn.execute(
            select(orders.c.id, orders.c.price, orders.c.remaining)
            .where(*_active(taker.asset, taker.quoteCurrency, now), orders.c.side == side, crossed)
            .order_by(price_order, orders.c.created, orders.c.id)
        ).mappings().all()
        remaining = taker.qty
        for maker in makers:
            matched = min(maker["remaining"], remaining)
            conn.execute(
                fills.insert().values(
                    maker_id=maker["id"], taker_id=order_id,
                    qty=matched, price=maker["price"], timestamp=now,
                )
            )
            conn.execute(
                orders.update().where(orders.c.id == maker["id"])
                .values(remaining=maker["remaining"] - matched)
            )
            remaining -= matched
            if remaining == 0:
                break
        if remaining != taker.qty:
            conn.execute(orders.update().where(orders.c.id == order_id).values(remaining=remaining))

    def place(self, key, taker: Intent, now=None):
        with self.store.write() as conn:
            now = _now(now)
            previous = self._get(conn, key, now)
            if previous:
                return previous
            _validate(taker)
            if taker.expiry <= now:
                raise ValueError("ORDER_EXPIRED")
            self._match(conn, key, taker, now, now)
            return self._get(conn, key, now)

    def cancel(self, key, now=None):
        with self.store.write() as conn:
            now = _now(now)
            view = self._get(conn, key, now)
            if view is None or view["status"] == "CANCELLED":
                return view
            if view["status"] != "OPEN":
                raise ValueError("ORDER_NOT_OPEN")
            conn.execute(orders.update().where(orders.c.token_digest == key).values(cancelled_at=now))
            view["status"] = "CANCELLED"
            return view

    def import_legacy(self, records, now=None, *, conn=None):
        manager = self.store.write() if conn is None else nullcontext(conn)
        with manager as conn:
            now = _now(now)
            for key, taker, created in sorted(records, key=lambda record: (record[2], record[0])):
                if taker.expiry <= now or conn.scalar(select(orders.c.id).where(orders.c.token_digest == key)):
                    continue
                _validate(taker)
                self._match(conn, key, taker, now, created)

    def depth(self, asset, quoteCurrency, now=None):
        legacy_pair = asset in ASSETS and quoteCurrency in FX and asset != quoteCurrency
        if (asset, quoteCurrency) not in OFFICIAL_LIMIT_PAIRS and not legacy_pair:
            raise ValueError("UNSUPPORTED_PAIR")
        lot, decimals = _units(asset, quoteCurrency)
        depth = dict(asset=asset, quoteCurrency=quoteCurrency, bids=[], asks=[])
        with self.store.engine.connect() as conn:
            levels = conn.execute(
                select(orders.c.side, orders.c.price, func.sum(orders.c.remaining))
                .where(*_active(asset, quoteCurrency, _now(now)))
                .group_by(orders.c.side, orders.c.price)
                .order_by(orders.c.price.asc())
            )
            for side, price, qty in levels:
                depth["bids" if side == "Buy" else "asks"].append(
                    dict(price=_price(price, lot, decimals), quantity=_exact(qty * lot))
                )
        depth["bids"].reverse()
        return depth
