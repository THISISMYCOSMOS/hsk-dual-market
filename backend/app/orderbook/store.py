import logging
import time
from contextlib import contextmanager
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.pool import StaticPool
from ..models import tables as db
from ..schemas.orders import Order
from ..optimizer.search import Entry
from .signatures import recover, typed_data

log = logging.getLogger(__name__)
CANCEL_STATES = {"CANCEL_PENDING", "CANCEL_FAILED"}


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

    def register(self, signed, now, settlement=None, *, report_new=False):
        o = signed.order
        digest = recover(typed_data(o), signed.signature, o.maker)
        with self.write() as conn:
            existing = conn.execute(
                select(db.orders.c.digest).where(db.orders.c.maker == o.maker, db.orders.c.nonce == o.nonce)
            ).scalar()
            if existing == digest:
                return (digest, False) if report_new else digest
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
        return (digest, True) if report_new else digest

    def cancel(self, digest, signature, onchain=None):
        """Owner-signed cancel.

        With a settlement adapter `onchain` the signed settlement order must also become unusable
        on-chain. Every chain read (order hash, cancelled flag, pending nonce) runs before the
        write transaction, which only records: the adapter's cancel transaction (hash, nonce, raw
        bytes) is stored in the order row and the order moves to CANCEL_PENDING before anything is
        broadcast; only OPEN orders enter the book, so no settlement plan can use a pending order.
        The broadcast and receipt wait run after the write transaction ended. A timeout leaves
        CANCEL_PENDING visible and reconcile_cancels resolves it on a later poll. A reverted
        cancel reopens the order and raises ONCHAIN_CANCEL_FAILED. A raw transaction the node
        refuses leaves the order CANCEL_FAILED (out of the book, record kept, no nonce held) and
        raises ONCHAIN_CANCEL_REJECTED; asking again records a new cancel."""
        with self.engine.connect() as conn:
            row = self.one(conn, digest)
        recover(typed_data(cancel=digest), signature, row["maker"])
        status = row["status"]
        if status == "CANCELLED":
            return
        if status in CANCEL_STATES and not onchain:
            raise ValueError("ONCHAIN_CANCEL_PENDING")
        if status not in CANCEL_STATES | {"OPEN"}:
            raise ValueError("ORDER_NOT_OPEN")
        onchain_order = bool(onchain and row["settlement"])
        if status != "CANCEL_PENDING":
            record = onchain.begin_cancel(row) if onchain_order else None
            with self.write() as conn:
                current = self.one(conn, digest)
                if current["status"] == "CANCELLED":
                    return
                if current["status"] != status or current["settlement"] != row["settlement"]:
                    raise ValueError("ORDER_NOT_OPEN")
                if not onchain_order:
                    self.status(conn, digest, "CANCELLED")
                    self.emit(conn, "ORDER_CANCELLED", {"orderId": digest}, work=True)
                    return
                if self.holds_nonce(conn):
                    raise ValueError("OPERATOR_NONCE_PENDING")
                conn.execute(
                    db.orders.update()
                    .where(db.orders.c.digest == digest)
                    .values(settlement=dict(row["settlement"], cancel=record))
                )
                self.status(conn, digest, "CANCEL_PENDING")
                self.emit(conn, "ORDER_CANCEL_PENDING", {"orderId": digest, "onchainCancelTx": record["txHash"]})
                row = self.one(conn, digest)
        outcome = onchain.advance_cancel(row, wait=True, on_sent=lambda tx: self.cancel_sent(digest, tx))
        applied = self.settle_cancel(row, outcome)
        if applied == "FAILED":
            raise ValueError("ONCHAIN_CANCEL_FAILED")
        if applied == "REJECTED":
            raise ValueError("ONCHAIN_CANCEL_REJECTED")

    def cancel_sent(self, digest, tx_hash):
        """The node holds the recorded cancel: from now on it owns the operator nonce."""
        with self.write() as conn:
            row = self.one(conn, digest)
            record = (row["settlement"] or {}).get("cancel")
            if row["status"] == "CANCEL_PENDING" and record and record["txHash"] == tx_hash:
                conn.execute(
                    db.orders.update()
                    .where(db.orders.c.digest == digest)
                    .values(settlement=dict(row["settlement"], cancel=dict(record, sent=True)))
                )

    @staticmethod
    def holds_nonce(conn):
        """The operator nonce is taken: an unconfirmed execution, or a recorded cancel the node
        accepted and whose nonce is not spent yet. A rejected or never-sent cancel holds nothing."""
        if conn.scalar(
            select(db.executions.c.id).where(db.executions.c.status == "PENDING_CONFIRMATION").limit(1)
        ):
            return True
        rows = conn.execute(select(db.orders.c.settlement).where(db.orders.c.status == "CANCEL_PENDING"))
        return any(((r[0] or {}).get("cancel") or {}).get("sent") for r in rows)

    def settle_cancel(self, row, outcome):
        """Apply an adapter outcome (kind, txHash) to the order: CANCELLED, FAILED (reopen) or
        REJECTED (CANCEL_FAILED). It applies only while the order is CANCEL_PENDING and its
        recorded cancel is the transaction the outcome is about (a later cancel replaced the
        record otherwise); a CANCEL_FAILED order also accepts the resolving outcomes of its own
        record. Anything else is ignored and logged. Returns the applied kind, else None."""
        if outcome is None:
            return None
        kind, tx_hash = outcome
        digest = row["digest"]
        with self.write() as conn:
            current = self.one(conn, digest)
            record = (current["settlement"] or {}).get("cancel") or {}
            allowed = {"CANCEL_PENDING"} | ({"CANCEL_FAILED"} if kind != "REJECTED" else set())
            if current["status"] not in allowed or record.get("txHash") != tx_hash:
                log.info("stale cancel outcome %s of %s ignored (order %s, recorded %s)",
                         kind, tx_hash, current["status"], record.get("txHash"))
                return None
            if kind == "CANCELLED":
                self.status(conn, digest, "CANCELLED")
                self.emit(conn, "ORDER_CANCELLED", {"orderId": digest, "onchainCancelTx": tx_hash}, work=True)
            elif kind == "REJECTED":
                self.status(conn, digest, "CANCEL_FAILED")
                self.emit(conn, "ORDER_CANCEL_REJECTED", {"orderId": digest, "onchainCancelTx": tx_hash})
            else:
                proof = {k: v for k, v in current["settlement"].items() if k != "cancel"}
                conn.execute(db.orders.update().where(db.orders.c.digest == digest).values(settlement=proof))
                self.status(conn, digest, "OPEN")
                self.emit(conn, "ORDER_CANCEL_FAILED", {"orderId": digest, "onchainCancelTx": tx_hash}, work=True)
        return kind

    def reconcile_cancels(self, onchain):
        """One poll over the recorded cancels. CANCEL_PENDING: receipt success or cancelled
        on-chain -> CANCELLED, revert -> OPEN, node refusal -> CANCEL_FAILED. CANCEL_FAILED is
        never rebroadcast: cancelled on-chain -> CANCELLED, its nonce spent by another transaction
        -> OPEN. Chain reads happen outside any write transaction. True when an order changed."""
        with self.engine.connect() as conn:
            rows = list(
                conn.execute(select(db.orders).where(db.orders.c.status.in_(sorted(CANCEL_STATES)))).mappings()
            )
        return any([
            self.settle_cancel(
                row,
                onchain.advance_cancel(
                    row,
                    wait=False,
                    send=row["status"] == "CANCEL_PENDING",
                    on_sent=lambda tx, d=row["digest"]: self.cancel_sent(d, tx),
                ),
            )
            for row in rows
        ])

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
