"""Server-monitored limit orders for isolated synthetic institutional books."""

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

from nacl.public import PrivateKey
from nacl.secret import SecretBox
from sqlalchemy import select

from ..models.tables import private_preorders as orders
from ..trace import optional_trace, emit
from .demo import DemoMarket
from .markets import lot_size

# Firm demo quotes move independently of the user's limit, at five-second intervals.
TICK = 5
SHIFTS_BPS = (0, -5, 4, -12, 10, 0)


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
        return base64.b64encode(
            self.cipher().encrypt(json.dumps(data).encode())
        ).decode()

    def unpack(self, data):
        return json.loads(self.cipher().decrypt(base64.b64decode(data)))

    @staticmethod
    def id(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def get(self, token):
        with self.store.engine.connect() as conn:
            view = conn.scalar(
                select(orders.c.view).where(orders.c.id == self.id(token))
            )
        return self.unpack(view) if view else None

    def evaluate(self, request, now, tick):
        # Build an isolated book for this quote. Retrying after a database rollback
        # cannot consume the original session's liquidity or nonce.
        market = DemoMarket(
            request["signer"],
            request["scenario"],
            int(time.time()) if now is None else now,
            request["sample"],
            defer_book=True,
            price_bps=SHIFTS_BPS[tick % len(SHIFTS_BPS)],
        )
        market.book.key = PrivateKey(bytes.fromhex(request["key"]))
        market.book.scope = request["scope"]
        return market.route(
            bytes.fromhex(request["envelope"]), now, preorder=True, allow_rfq=tick == 0
        )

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
