import time
from contextlib import contextmanager
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.pool import StaticPool
from ..models import tables as db
from ..schemas.orders import Order
from ..optimizer.search import Entry
from .signatures import recover, typed_data


class Store:
    def __init__(self, url):
        opts = {}
        if url.startswith("sqlite"):
            opts["connect_args"] = {"check_same_thread": False, "timeout": 15}
            if url.endswith(":memory:"):
                opts["poolclass"] = StaticPool
        self.engine = create_engine(url, **opts)
        if self.engine.dialect.name == "sqlite":

            @event.listens_for(self.engine, "connect")
            def foreign_keys(conn, _):
                conn.execute("PRAGMA foreign_keys=ON")

            db.meta.create_all(self.engine)

    @contextmanager
    def write(self):
        with self.engine.begin() as conn:
            if self.engine.dialect.name == "sqlite":
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            elif self.engine.dialect.name == "postgresql":
                # A single pair book. Serializes wallet reuse as well as order reuse.
                conn.execute(text("SELECT pg_advisory_xact_lock(177031337)"))
            yield conn

    @staticmethod
    def emit(conn, kind, payload, *, work=False, key=None):
        if key is not None and conn.scalar(select(db.events.c.id).where(db.events.c.source_key == key)):
            return None
        id_ = conn.execute(
            db.events.insert().values(kind=kind, payload=payload, source_key=key, at=int(time.time()))
        ).inserted_primary_key[0]
        if work:
            conn.execute(db.outbox.insert().values(event_id=id_, done=0))
        return id_

    @staticmethod
    def status(conn, digest, status, **kw):
        conn.execute(db.orders.update().where(db.orders.c.digest == digest).values(status=status, **kw))
        conn.execute(db.history.insert().values(order_id=digest, status=status, at=int(time.time())))

    def register(self, signed, now, settlement=None):
        o = signed.order
        digest = recover(typed_data(o), signed.signature, o.maker)
        with self.write() as conn:
            existing = conn.execute(
                select(db.orders.c.digest).where(db.orders.c.maker == o.maker, db.orders.c.nonce == o.nonce)
            ).scalar()
            if existing == digest:
                return digest
            if existing:
                raise ValueError("NONCE_ALREADY_USED")
            if int(o.expiry) < now:
                raise ValueError("ORDER_EXPIRED")
            conn.execute(
                db.orders.insert().values(
                    digest=digest,
                    maker=o.maker,
                    nonce=o.nonce,
                    body=o.model_dump(),
                    signature=signed.signature,
                    settlement=settlement,
                    remaining=o.fixedAmount,
                    status="OPEN",
                )
            )
            self.status(conn, digest, "OPEN")
            self.emit(conn, "ORDER_CREATED", {"orderId": digest}, work=True)
        return digest

    def cancel(self, digest, signature, onchain=None):
        """Owner-signed cancel.

        With a settlement adapter `onchain` the signed settlement order must also become unusable
        on-chain. The adapter's cancel transaction (hash, nonce, raw bytes) is recorded in the
        order row and the order moves to CANCEL_PENDING before anything is broadcast; only OPEN
        orders enter the book, so no settlement plan can use a pending order. The broadcast and
        receipt wait run after the write transaction ended. A timeout leaves CANCEL_PENDING
        visible and `reconcile_cancels` resolves it on a later poll. A reverted cancel reopens
        the order and raises ONCHAIN_CANCEL_FAILED."""
        with self.write() as conn:
            row = self.one(conn, digest)
            recover(typed_data(cancel=digest), signature, row["maker"])
            if row["status"] == "CANCELLED":
                return
            if row["status"] == "CANCEL_PENDING" and not onchain:
                raise ValueError("ONCHAIN_CANCEL_PENDING")
            if row["status"] != "CANCEL_PENDING":
                if row["status"] != "OPEN":
                    raise ValueError("ORDER_NOT_OPEN")
                if not (onchain and row["settlement"]):
                    self.status(conn, digest, "CANCELLED")
                    self.emit(conn, "ORDER_CANCELLED", {"orderId": digest}, work=True)
                    return
                record = onchain.begin_cancel(conn, row)
                conn.execute(
                    db.orders.update()
                    .where(db.orders.c.digest == digest)
                    .values(settlement=dict(row["settlement"], cancel=record))
                )
                self.status(conn, digest, "CANCEL_PENDING")
                self.emit(conn, "ORDER_CANCEL_PENDING", {"orderId": digest, "onchainCancelTx": record["txHash"]})
            row = self.one(conn, digest)
        if self.settle_cancel(row, onchain.advance_cancel(row, wait=True)) == "FAILED":
            raise ValueError("ONCHAIN_CANCEL_FAILED")

    def settle_cancel(self, row, outcome):
        """Apply an adapter outcome to a CANCEL_PENDING order: CANCELLED, FAILED (reopen) or
        None (still pending). Returns the outcome that was applied."""
        if outcome is None:
            return None
        digest, tx_hash = row["digest"], row["settlement"]["cancel"]["txHash"]
        with self.write() as conn:
            if self.one(conn, digest)["status"] != "CANCEL_PENDING":
                return None
            if outcome == "CANCELLED":
                self.status(conn, digest, "CANCELLED")
                self.emit(conn, "ORDER_CANCELLED", {"orderId": digest, "onchainCancelTx": tx_hash}, work=True)
            else:
                proof = {k: v for k, v in row["settlement"].items() if k != "cancel"}
                conn.execute(db.orders.update().where(db.orders.c.digest == digest).values(settlement=proof))
                self.status(conn, digest, "OPEN")
                self.emit(conn, "ORDER_CANCEL_FAILED", {"orderId": digest, "onchainCancelTx": tx_hash}, work=True)
        return outcome

    def reconcile_cancels(self, onchain):
        """One poll over the CANCEL_PENDING orders: receipt success -> CANCELLED, revert -> OPEN.
        Chain reads happen outside any write transaction. True when an order changed state."""
        with self.engine.connect() as conn:
            pending = list(
                conn.execute(select(db.orders).where(db.orders.c.status == "CANCEL_PENDING")).mappings()
            )
        return any([self.settle_cancel(row, onchain.advance_cancel(row, wait=False)) for row in pending])

    def expire(self, conn, now):
        rows = conn.execute(select(db.orders).where(db.orders.c.status.in_(["OPEN", "RESERVED"]))).mappings()
        for row in list(rows):
            if row["status"] == "RESERVED" and row["lease_until"] and row["lease_until"] <= now:
                self.status(conn, row["digest"], "OPEN", lease_until=None, reservation=None)
            if int(row["body"]["expiry"]) < now:
                self.status(conn, row["digest"], "EXPIRED", lease_until=None, reservation=None)
                self.emit(conn, "ORDER_EXPIRED", {"orderId": row["digest"]}, work=True)

    @staticmethod
    def one(conn, digest):
        row = conn.execute(select(db.orders).where(db.orders.c.digest == digest)).mappings().first()
        if not row:
            raise KeyError(digest)
        return row

    @staticmethod
    def active(conn, now):
        rows = conn.execute(
            select(db.orders).where(db.orders.c.status == "OPEN").order_by(db.orders.c.id)
        ).mappings()
        return [
            Entry(r["digest"], Order(**r["body"]), int(r["remaining"]), r["id"])
            for r in rows
            if int(r["body"]["expiry"]) >= now
        ]

    @staticmethod
    def public(row):
        return dict(
            orderId=row["digest"], order=row["body"], remaining=row["remaining"], status=row["status"]
        )
