"""Read and migrate receipts from the former synthetic limit-order venue."""

import asyncio
import base64
import hashlib
import json
import logging
import os
import tempfile
import time
from decimal import Decimal
from pathlib import Path

from .book import encode, decode
from nacl.exceptions import CryptoError
from nacl.public import PrivateKey
from nacl.secret import SecretBox
from sqlalchemy import select

from ..models.tables import private_preorders as orders
from ..trace import optional_trace, emit
from .demo import DemoMarket
from .markets import lot_size
from .private import PrivateOrderBook

# Firm demo quotes move independently of the user's limit, at five-second intervals.
TICK = 5
SHIFTS_BPS = (0, -5, 4, -12, 10, 0)


class LegacyRecordError(ValueError):
    pass


def key_directory():
    """Where local storage keys live: never the database folder, so a copy of it reveals nothing."""
    configured = os.getenv("HSK_PRIVATE_PREORDER_KEY_DIR")
    if configured:
        return Path(configured)
    state = os.getenv("XDG_STATE_HOME") or str(Path.home() / ".local/state")
    return Path(state) / "hsk-dual-market" / "preorder-keys"


def publish_key(path, key):
    """Publish a complete 0600 key atomically, including across local workers."""
    with tempfile.NamedTemporaryFile(dir=path.parent) as tmp:
        tmp.write(key)
        tmp.flush()
        os.fsync(tmp.fileno())
        try:
            os.link(tmp.name, path)
        except FileExistsError:
            pass


def storage_key(store):
    configured = os.getenv("HSK_PRIVATE_PREORDER_KEY")
    if configured:
        return bytes.fromhex(configured)
    url = store.engine.url
    if url.get_backend_name() != "sqlite":
        raise ValueError("PRIVATE_PREORDER_KEY_REQUIRED")
    if not url.database or url.database == ":memory:":
        return os.urandom(SecretBox.KEY_SIZE)
    database = Path(url.database).resolve()
    folder = key_directory().resolve()
    if folder == database.parent or database.parent in folder.parents:
        raise ValueError("PRIVATE_PREORDER_KEY_BESIDE_DATABASE")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(folder, 0o700)
    # One key per database file, named by its absolute path.
    path = folder / (hashlib.sha256(str(database).encode()).hexdigest() + ".key")
    legacy = Path(str(database) + ".preorder-key")
    if not path.exists():
        # Earlier builds kept the key next to the database. Move it out so open orders still decrypt.
        publish_key(path, legacy.read_bytes() if legacy.exists() else os.urandom(SecretBox.KEY_SIZE))
    key = path.read_bytes()
    if legacy.exists() and legacy.read_bytes() == key:
        legacy.unlink()
    return key


class Preorders:
    def __init__(self, store):
        self.store = store
        self.box = None

    def cipher(self):
        if self.box is None:
            self.box = SecretBox(storage_key(self.store))
        return self.box

    def pack(self, data):
        return "g1." + base64.b64encode(encode(bytes(self.cipher()), "private-demo-v1", data)).decode()

    def unpack(self, data):
        cipher = self.cipher()
        if not isinstance(data, str):
            raise LegacyRecordError("INVALID_LEGACY_RECORD")
        try:
            if data.startswith("g1."):
                payload = decode(bytes(cipher), "private-demo-v1", base64.b64decode(data[3:]))
            else:
                payload = json.loads(cipher.decrypt(base64.b64decode(data)))
        except (CryptoError, ValueError) as exc:
            raise LegacyRecordError("INVALID_LEGACY_RECORD") from exc
        if not isinstance(payload, dict):
            raise LegacyRecordError("INVALID_LEGACY_RECORD")
        return payload

    @staticmethod
    def id(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def get(self, token):
        # Active legacy orders are available only through the verified shared book.
        with self.store.engine.connect() as conn:
            view = conn.scalar(
                select(orders.c.view).where(
                    orders.c.id == self.id(token), orders.c.status.in_(("FILLED", "EXPIRED")),
                )
            )
        try:
            return self.unpack(view) if view else None
        except LegacyRecordError:
            logging.getLogger(__name__).warning("Could not read a legacy institutional receipt")
            return None

    def migrate_to(self, shared_book, now=None):
        unreadable = 0
        with self.store.write() as conn:
            now = int(time.time()) if now is None else now
            rows = conn.execute(
                select(orders)
                .where(orders.c.status == "OPEN")
                .order_by(orders.c.created, orders.c.id)
            ).mappings().all()
            if not rows:
                return
            self.cipher()
            active = []
            for row in rows:
                expired = row["expiry"] <= now
                try:
                    if expired:
                        view = self.unpack(row["view"])
                    else:
                        request = self.unpack(row["request"])
                        book = PrivateOrderBook({"A": request["signer"]})
                        book.key = PrivateKey(bytes.fromhex(request["key"]))
                        book.scope = request["scope"]
                        book.restore_v2 = "version" not in request
                        intent = book.open(bytes.fromhex(request["envelope"]), now)
                        if intent.timing != "LIMIT" or intent.delivery != "Mock":
                            raise LegacyRecordError("INVALID_LEGACY_ORDER")
                except (KeyError, TypeError, ValueError):
                    unreadable += 1
                    continue
                if expired:
                    view["status"] = "EXPIRED"
                    conn.execute(
                        orders.update().where(orders.c.id == row["id"]).values(
                            status="EXPIRED", request=None, view=self.pack(view),
                        )
                    )
                else:
                    active.append((row["id"], intent, row["created"]))
            if active:
                shared_book.import_legacy(active, now, conn=conn)
                conn.execute(
                    orders.update().where(orders.c.id.in_([key for key, _, _ in active])).values(
                        status="MIGRATED", request=None,
                    )
                )
        if unreadable:
            logging.getLogger(__name__).warning(
                "Could not restore %d legacy institutional orders", unreadable,
            )

    def evaluate(self, request, now, tick):
        # Build an isolated book for this quote. Retrying after a database rollback
        # cannot consume the original session's liquidity or nonce.
        quote_time = int(time.time()) if now is None else now
        market = DemoMarket(
            request["signer"],
            request["scenario"],
            quote_time,
            request["sample"],
            defer_book=True,
            price_bps=SHIFTS_BPS[tick % len(SHIFTS_BPS)],
        )
        market.book.key = PrivateKey(bytes.fromhex(request["key"]))
        market.book.scope = request["scope"]
        envelope = bytes.fromhex(request["envelope"])
        market.book.restore_v2 = "version" not in request
        if market.book.restore_v2 and request["scenario"] in ("rfq", "no-response"):
            # Only B had a standing quote in these retired demo books.
            order = market.book.open(envelope, quote_time)
            market.seed_pair(order.asset, order.quoteCurrency, quote_time)
            for offer in market.book.offers(quote_time):
                if offer.maker != "B":
                    market.book.remaining[offer.id] = 0
        return market.route(envelope, now, preorder=True)

    def submit(self, token, market, envelope, now=None):
        key = self.id(token)
        with self.store.write() as conn:
            previous = conn.scalar(select(orders.c.view).where(orders.c.id == key))
            if previous:
                return self.unpack(previous)
            fixed_time = now
            now = int(time.time()) if fixed_time is None else fixed_time
            taker = market.book.open(envelope, now)
            if (
                taker.timing != "LIMIT"
                or taker.delivery != "Mock"
                or now >= market.expires
                or taker.maker != "A"
            ):
                raise ValueError("PRIVATE_PREORDER_REQUIRED")
            request = dict(
                version=3,
                signer=market.book.signers["A"],
                scope=market.book.scope,
                key=bytes(market.book.key).hex(),
                envelope=envelope.hex(),
                scenario=market.scenario,
                sample=market.sample,
            )
            with optional_trace("Institutional conditional order", key):
                emit("ORDER_VALIDATED", signature_verified=True, expiry=taker.expiry)
                result = self.evaluate(request, fixed_time, 0)
            filled = bool(result["legs"])
            view = dict(
                status="FILLED" if filled else "OPEN",
                expiry=taker.expiry,
                limitPrice=format(
                    Decimal(taker.price) / 1000000 / lot_size(taker.asset), "f"
                ),
                result=result,
            )
            conn.execute(
                orders.insert().values(
                    id=key,
                    status=view["status"],
                    created=now,
                    next_check=min(taker.expiry, now + TICK),
                    expiry=taker.expiry,
                    request=None if filled else self.pack(request),
                    view=self.pack(view),
                )
            )
        self.log_status(key, view, "MATCH_CHECK")
        return view

    @staticmethod
    def log_status(key, view, trigger):
        result = view["result"]
        with optional_trace("Institutional conditional order", key):
            emit("ORDER_" + view["status"], trigger=trigger, route=result["legs"], total=result["total"], currency=result["unit"], evidence="Synthetic")

    def step(self, now=None):
        fixed_time = now
        now = int(time.time()) if fixed_time is None else fixed_time
        with self.store.engine.connect() as conn:
            due = list(
                conn.scalars(
                    select(orders.c.id)
                    .where(orders.c.status == "OPEN", orders.c.next_check <= now)
                    .order_by(orders.c.next_check)
                    .limit(16)
                )
            )
        for key in due:
            with self.store.write() as conn:
                now = int(time.time()) if fixed_time is None else fixed_time
                row = (
                    conn.execute(select(orders).where(orders.c.id == key))
                    .mappings()
                    .one()
                )
                if row["status"] != "OPEN" or row["next_check"] > now:
                    continue
                view = self.unpack(row["view"])
                if now >= row["expiry"]:
                    view["status"] = "EXPIRED"
                else:
                    data = self.unpack(row["request"])
                    tick = (now - row["created"]) // TICK
                    with optional_trace("Institutional conditional order", key):
                        emit("CONDITIONS_RECHECKED", quote_tick=tick)
                        result = self.evaluate(data, fixed_time, tick)
                    if result["legs"]:
                        view.update(status="FILLED", result=result)
                terminal = view["status"] != "OPEN"
                conn.execute(
                    orders.update()
                    .where(orders.c.id == key)
                    .values(
                        status=view["status"],
                        view=self.pack(view),
                        request=None if terminal else row["request"],
                        next_check=min(row["expiry"], now + TICK),
                    )
                )
            self.log_status(key, view, "SCHEDULED_CHECK")
        return len(due)

    async def run(self):
        while True:
            try:
                count = await asyncio.to_thread(self.step)
            except Exception:
                logging.getLogger(__name__).error(
                    "Private preorder evaluation unavailable"
                )
                count = 0
            await asyncio.sleep(0 if count == 16 else 1)
