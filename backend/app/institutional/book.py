"""Single-writer private matching with atomic encrypted inventory and result updates."""
import hashlib
import json
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager, closing
from itertools import combinations
from typing import Literal
from Crypto.Cipher import AES
from eth_account import Account
from eth_account.messages import encode_defunct
from eth_keys.exceptions import BadSignature
from eth_utils import keccak
from pydantic import Field, model_validator
from ..economics.bounds import CostBreakdown, Terms
from ..economics.fees import price_with_fees
from ..schemas.orders import Address, Hash, Model, Signature


class Mandate(Model):
    scope: str = Field(min_length=8, max_length=96)
    owner: Address
    account: Address
    asset: Literal["WHSK", "WETH", "WBTC"]
    side: Literal["BUY", "SELL"]
    lots: int = Field(gt=0, le=10**12)
    limitMicroUSDTPerLot: int = Field(gt=0, le=10**16)
    maxCost: int = Field(ge=0, le=10**22)
    maxFee: int = Field(ge=0, le=10**22)
    minimumImprovement: int = Field(ge=1, le=10**22)
    approvedPeers: list[Address] = Field(min_length=1, max_length=32)
    minimumRemainingLots: int = Field(ge=0, le=10**12)
    partial: bool
    expiry: int = Field(gt=0, lt=2**53)
    nonce: Hash
    salt: Hash
    settlement: Literal["MOCK"]
    benchmark: Literal["SIGNED_LIMIT"]
    autoMatch: bool | None = None

    @model_validator(mode="after")
    def permissions(self):
        if self.owner in self.approvedPeers or len(set(self.approvedPeers)) != len(self.approvedPeers):
            raise ValueError("INVALID_PEERS")
        return self

    @property
    def digest(self):
        data = self.model_dump(exclude_none=True)
        data["approvedPeers"] = sorted(data["approvedPeers"])
        return keccak(b"HSK Private Mandate v1\0" + json.dumps(data, sort_keys=True, separators=(",", ":")).encode())


class Submission(Model):
    order: Mandate
    signature: Signature


def encode(key, identity, data):
    cipher = AES.new(key, AES.MODE_GCM, nonce=os.urandom(12))
    cipher.update(identity.encode())
    ciphertext, tag = cipher.encrypt_and_digest(json.dumps(data, separators=(",", ":")).encode())
    return cipher.nonce + tag + ciphertext


def decode(key, identity, packed):
    cipher = AES.new(key, AES.MODE_GCM, nonce=packed[:12])
    cipher.update(identity.encode())
    return json.loads(cipher.decrypt_and_verify(packed[28:], packed[12:28]))


def plan_rank(plan):
    others = sum(leg["improvement"] for leg in plan[1:])
    primary = plan[0]["improvement"]
    return -(primary + others), abs(primary - others), len(plan)


class Book:
    def __init__(self, path, key, scope, balances, *, leg_cost=0, operator_cost=0, profit=0):
        if len(key) != 32 or min(leg_cost, operator_cost, profit) < 0:
            raise ValueError("INVALID_BOOK_CONFIGURATION")
        self.path, self.key, self.scope = path, key, scope
        self.leg_cost, self.operator_cost, self.profit = leg_cost, operator_cost, profit
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS records (id TEXT PRIMARY KEY, kind TEXT NOT NULL, data BLOB NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS proposals (hash TEXT PRIMARY KEY, expires INTEGER NOT NULL, data BLOB NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS nonces (id TEXT PRIMARY KEY)")
            for owner, assets in balances.items():
                if any(type(v) is not int or v < 0 for v in assets.values()):
                    raise ValueError("INVALID_INITIAL_BALANCE")
                identity = self.wallet_id(owner)
                db.execute("INSERT OR IGNORE INTO records VALUES(?,?,?)",
                           (identity, "wallet", encode(key, identity, assets)))
                self.get(db, identity)  # verify configured key on restart

    @contextmanager
    def transaction(self, *, write=True):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def wallet_id(self, owner):
        return hashlib.sha256((self.scope + "/wallet/" + owner.lower()).encode()).hexdigest()

    def get(self, db, identity):
        row = db.execute("SELECT data FROM records WHERE id=?", (identity,)).fetchone()
        if row is None:
            raise KeyError("NOT_FOUND")
        return decode(self.key, identity, row[0])

    def put(self, db, identity, kind, data):
        db.execute("INSERT INTO records VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                   (identity, kind, encode(self.key, identity, data)))

    def register(self, owner, submission, *, sealed=False):
        o = submission.order
        if (o.owner != owner or o.account != owner or o.scope != self.scope
            or o.expiry <= time.time() or (o.autoMatch and not sealed)):
            raise ValueError("ORDER_REJECTED")
        try:
            signer = Account.recover_message(encode_defunct(primitive=o.digest), signature=submission.signature)
        except (BadSignature, ValueError):
            raise ValueError("ORDER_REJECTED") from None
        if signer != owner:
            raise ValueError("ORDER_REJECTED")
        identity = "0x" + o.digest.hex()
        nonce = hashlib.sha256((owner + o.nonce).encode()).hexdigest()
        with self.transaction() as db:
            self.get(db, self.wallet_id(owner))
            db.execute("INSERT INTO nonces VALUES(?)", (nonce,))
            self.put(db, identity, "order", dict(order=o.model_dump(exclude_none=True), remaining=o.lots, fills=[]))
            if o.autoMatch:
                rows = {
                    key: row for key, row in self.orders(db).items()
                    if row["order"].get("autoMatch") and row["order"]["asset"] == o.asset
                }
                contenders = []
                for key, row in rows.items():
                    plans = self.choices(db, key, row, rows, int(time.time()))
                    # An incoming mandate can unlock a pending order, but never
                    # triggers a trade between unrelated older orders.
                    qualifying = next(
                        (plan for plan in plans if any(leg["id"] == identity for leg in plan)), None,
                    )
                    if qualifying:
                        contenders.append(qualifying)
                now = time.time()
                active = (plan for plan in contenders if all(rows[leg["id"]]["order"]["expiry"] > now for leg in plan))
                best = min(active, key=plan_rank, default=None)
                if best:
                    # At most one atomic plan is selected per registration.
                    self.settle_plan(db, rows, best)
        return {"orderId": identity}

    def owned(self, db, owner, identity):
        row = self.get(db, identity)
        if row.get("order", {}).get("owner") != owner:
            raise KeyError("NOT_FOUND")
        return row

    def choices(self, db, identity, primary, rows, now):
        t = Mandate(**primary["order"])
        if t.account != t.owner or t.expiry <= now or not primary["remaining"]:
            return []
        wallets = {}
        def inventory(o):
            if o.owner not in wallets:
                wallets[o.owner] = self.get(db, self.wallet_id(o.owner))
            return wallets[o.owner]
        def available(o, row):
            if o.side == "SELL":
                return min(row["remaining"], max(0, inventory(o).get(o.asset, 0) - o.minimumRemainingLots))
            return row["remaining"]
        def term(key, o, qty, legs):
            limit = o.limitMicroUSDTPerLot * qty
            cost = CostBreakdown(0, 0, 0, self.leg_cost * legs, 0, 0, 0, 0, 0)
            return Terms(key, o.side == "SELL", limit, cost, limit, o.minimumImprovement,
                         o.maxCost * qty // o.lots)
        eligible = []
        for key, row in rows.items():
            o = Mandate(**row["order"])
            if (o.account == o.owner and o.owner in t.approvedPeers
                and t.owner in o.approvedPeers and o.asset == t.asset
                and o.side != t.side and o.expiry > now and available(o, row) > 0):
                eligible.append((key, o, available(o, row), row["remaining"]))
        eligible.sort(key=lambda e: (-1 if t.side == "SELL" else 1) * e[1].limitMicroUSDTPerLot)
        choices = []
        for n in range(1, min(4, len(eligible)) + 1):
            for group in combinations(eligible[:8], n):
                if len({o.owner for _, o, _, _ in group}) != n:
                    continue
                left = available(t, primary)
                legs = []
                for key, o, avail, remaining in group:
                    q = min(left, avail)
                    if not q or (q < remaining and not o.partial):
                        break
                    legs.append((key, o, q))
                    left -= q
                filled = sum(q for _, _, q in legs)
                if len(legs) != n or (filled != primary["remaining"] and not t.partial):
                    continue
                participants = [(identity, t, filled), *legs]
                terms = [term(k, o, q, n if i == 0 else 1) for i, (k, o, q) in enumerate(participants)]
                caps = [o.maxFee * q // o.lots for _, o, q in participants]
                allocation, _ = price_with_fees(terms[0], terms[1:], 0, caps, self.operator_cost, self.profit)
                if allocation is None:
                    continue
                charged, payments = allocation
                result = []
                for (k, o, q), bound, cash in zip(participants, charged, [sum(payments), *payments]):
                    delta = cash - bound.cost.upper if o.side == "SELL" else -cash - bound.cost.upper
                    if inventory(o).get("USDT", 0) + delta < 0:
                        break
                    result.append(dict(id=k, owner=o.owner, asset=o.asset, lots=q, gross=cash,
                                       cashDelta=delta, lotDelta=-q if o.side=="SELL" else q,
                                       fee=bound.cost.service, cost=bound.cost.upper,
                                       improvement=bound.net_saving(cash), account=o.account))
                if len(result) == n+1:
                    choices.append(result)
        return sorted(choices, key=plan_rank)

    def orders(self, db):
        return {key: decode(self.key, key, blob) for key, blob in
                db.execute("SELECT id,data FROM records WHERE kind='order' ORDER BY rowid")}

    def settle_plan(self, db, rows, chosen):
        trade = secrets.token_hex(16)
        for leg in chosen:
            wid = self.wallet_id(leg["owner"])
            wallet = self.get(db, wid)
            wallet["USDT"] = wallet.get("USDT", 0) + leg["cashDelta"]
            wallet[leg["asset"]] = wallet.get(leg["asset"], 0) + leg["lotDelta"]
            row = rows[leg["id"]]
            row["remaining"] -= leg["lots"]
            row["fills"].append(dict(tradeId=trade, evidence="MOCK", **leg))
            self.put(db, wid, "wallet", wallet)
            self.put(db, leg["id"], "order", row)
        return trade

    def match(self, owner, identity, approval=None):
        with self.transaction() as db:
            primary = self.owned(db, owner, identity)
            rows = self.orders(db)
            choices = self.choices(db, identity, primary, rows, int(time.time()))
            if not choices:
                return {"status": "NO_ELIGIBLE_PLAN"}
            chosen = choices[0]
            expires = approval.expires if approval else min(int(time.time()) + 30,
                         *(rows[leg["id"]]["order"]["expiry"] for leg in chosen))
            state = [(leg, rows[leg["id"]]["remaining"]) for leg in chosen]
            digest = "0x" + keccak(json.dumps([self.scope, owner, identity, expires, state],
                        separators=(",", ":"), sort_keys=True).encode()).hex()
            db.execute("DELETE FROM proposals WHERE expires<=?", (int(time.time()),))
            if approval is None:
                db.execute("INSERT OR IGNORE INTO proposals VALUES(?,?,?)",
                           (digest, expires, encode(self.key, digest, {"order":identity, "owner":owner,
                                                                       "state":state})))
                return {"status": "PREVIEW", "own": chosen[0], "planHash": digest, "expires": expires}
            if expires <= time.time() or expires > time.time() + 30 or not secrets.compare_digest(digest, approval.planHash):
                raise ValueError("PLAN_CHANGED_OR_EXPIRED")
            record = db.execute("SELECT data FROM proposals WHERE hash=?", (digest,)).fetchone()
            if (not record or decode(self.key, digest, record[0])["owner"] != owner
                or any(rows[leg["id"]]["order"]["expiry"] <= time.time() for leg in chosen)):
                raise ValueError("PLAN_UNAVAILABLE")
            db.execute("DELETE FROM proposals WHERE hash=?", (digest,))
            trade = self.settle_plan(db, rows, chosen)
            return {"status": "MOCK_SETTLED", "tradeId": trade, "own": chosen[0]}

    def goal(self, owner, target, deadline):
        # Apply successive registered fills to a transaction-local projection, then roll it back.
        with self.transaction() as db:
            db.execute("SAVEPOINT projection")
            wid = self.wallet_id(owner)
            starting_cash = self.get(db, wid).get("USDT", 0)
            steps = []
            while self.get(db, wid).get("USDT", 0) < target and time.time() < deadline and len(steps) < 16:
                rows = self.orders(db)
                options = [plan for k, row in rows.items() if row["order"]["owner"] == owner
                           and row["order"]["side"] == "SELL"
                           for plan in self.choices(db, k, row, rows, int(time.time()))]
                if not options:
                    break
                plan = max(options, key=lambda p: p[0]["cashDelta"])
                steps.append(plan[0])
                for leg in plan:
                    wallet_key = self.wallet_id(leg["owner"])
                    wallet = self.get(db, wallet_key)
                    wallet["USDT"] = wallet.get("USDT", 0) + leg["cashDelta"]
                    wallet[leg["asset"]] = wallet.get(leg["asset"], 0) + leg["lotDelta"]
                    self.put(db, wallet_key, "wallet", wallet)
                    row = rows[leg["id"]]
                    row["remaining"] -= leg["lots"]
                    self.put(db, leg["id"], "order", row)
            projected_cash = self.get(db, wid).get("USDT", 0)
            short = max(0, target - projected_cash)
            db.execute("ROLLBACK TO projection")
            return dict(status="SHORTFALL" if short else "FEASIBLE", shortfallMicroUSDT=short,
                        startingCashMicroUSDT=starting_cash, projectedCashMicroUSDT=projected_cash,
                        steps=steps, settlementTimeVerified=False)
