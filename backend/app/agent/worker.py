import asyncio
import time
from decimal import Decimal
from ..trace import emit, optional_trace
from sqlalchemy import select
from web3.exceptions import ContractLogicError, Web3Exception
from sqlalchemy.exc import OperationalError
from ..quote_engine.window import collect, QuoteUnavailable
from ..quote_engine.market import reuse_settlement_approvals
from ..models import tables as db
from ..optimizer.search import Search, compare, select_candidate
from ..execution.mock import MockLimits, check, settle

MARKET_EVENTS = {
    "POOL_SWAP",
    "POOL_LIQUIDITY_CHANGED",
    "GAS_COST_CHANGED",
    "BALANCE_CHANGED",
    "ALLOWANCE_CHANGED",
}


class Worker:
    def __init__(self, store, market, mode="READ_ONLY", limits=None, fork_execution=None):
        if mode not in {"READ_ONLY", "MOCK", "FORK", "TESTNET", "MAINNET"}:
            raise ValueError("invalid mode")
        self.store, self.market, self.mode = store, market, mode
        self.limits = limits or MockLimits()
        self.fork = fork_execution if mode == "FORK" else None
        self.wakeup = asyncio.Event()
        self.last_error = None

    def evaluate(self, conn, entry, book, market, now, *, execute, approved=None):
        def state(name, **items):
            self.store.emit(conn, name, dict(orderId=entry.id, **items))

        state("FILTERING")
        state("QUOTE_GENERATION")
        others = [e for e in book if e.sequence <= entry.sequence or entry.order.timing != "IMMEDIATE"]
        if execute:
            others = [e for e in others if e.order.allowAutoExecution is not False]
            if entry.order.allowAutoExecution is False and approved is None:
                execute = False
        sizes = tuple(entry.remaining // 2**k for k in range(1, 9)) if entry.order.allowPartial else ()
        search = Search(sizes=sizes)
        source = market if callable(market) else lambda snapshot=market: snapshot
        snapshot_source = source
        if self.mode == "MOCK":
            reused = set(conn.scalars(select(db.fills.c.order_id).join(
                db.executions, db.executions.c.id == db.fills.c.execution_id
            ).where(db.executions.c.status == "MOCK_CONFIRMED",
                    db.fills.c.order_id.in_([entry.id, *(other.id for other in others)]))))
            snapshot_source = lambda: reuse_settlement_approvals(source(), reused)
        elif self.fork:
            def snapshot_source():
                snapshot = source()
                reused = self.fork.existing_approvals([entry, *others], snapshot.block_number)
                return reuse_settlement_approvals(snapshot, reused)
        quote_started = time.monotonic()
        market = collect(snapshot_source, entry, others, now, search)
        result = compare(entry, others, market, int(time.time()), search)
        matching_ms = round((time.monotonic() - quote_started) * 1000)
        state("OPTIMIZATION")
        qid = conn.execute(
            db.quotes.insert().values(order_id=entry.id, comparison=result)
        ).inserted_primary_key[0]
        state("ECONOMIC_VALIDATION", quoteId=str(qid), matchingMs=matching_ms)
        while (selected := result["selected"]) and (self.mode == "MOCK" or self.fork):
            if approved and (result["blockHash"] != approved["blockHash"] or selected != approved["candidate"] or int(time.time()) >= approved["expires"]):
                raise ValueError("APPROVED_PLAN_CHANGED")
            state("SIMULATION")
            receipt = None
            reason = None
            if self.fork:
                try:
                    self.fork.prepare(self.store, conn, entry, result, qid, now, preview=not execute)
                except (ValueError, ContractLogicError) as exc:
                    reason = str(exc)[:160] if isinstance(exc, ValueError) else "SIMULATION_FAILED"
            else:
                receipt, reason = check(
                    self.store, conn, entry.id, selected, market, int(time.time()), self.limits
                )
            if approved and (reason or int(time.time()) >= approved["expires"]):
                raise ValueError("FINAL_SIMULATION_REJECTED")
            if reason:
                selected.update(eligible=False, reason=reason)
                state(reason)
                result["selected"] = select_candidate(entry, result["candidates"])
                continue
            state("FINAL_STATE_CHECK")
            if execute and self.mode == "MOCK":
                plan = dict(orderId=entry.id, blockHash=market.block_hash, candidate=selected)
                pid = conn.execute(db.plans.insert().values(quote_id=qid, plan=plan)).inserted_primary_key[0]
                state("SUBMISSION", mode="MOCK")
                eid = settle(self.store, conn, pid, selected, receipt, now)
                state("CONFIRMATION", executionId=str(eid), evidence="SYNTHETIC")
                state("RECONCILIATION")
            break
        if approved and not result["selected"]:
            raise ValueError("APPROVED_PLAN_CHANGED")
        if not result["selected"]:
            reasons = {c["reason"] for c in result["candidates"]}
            state(
                next((r for r in ("COST_BOUND_UNKNOWN", "INSUFFICIENT_SAVING") if r in reasons), "NO_MATCH")
            )
        tested = [
            int(c["fixedFilled"]) - int(c["dexFixed"])
            for c in result["candidates"]
            if c["eligible"] and c["fills"]
        ]
        result["smallestEconomicFillTested"] = str(min(tested)) if tested else None
        conn.execute(db.quotes.update().where(db.quotes.c.id == qid).values(comparison=result))
        if (
            execute
            and entry.order.timing == "IMMEDIATE"
            and self.store.one(conn, entry.id)["status"] == "OPEN"
        ):
            self.store.status(conn, entry.id, "UNFILLED")
        return qid, result

    def step(self):
        if self.fork and self.store.reconcile_cancels(self.fork):
            return True
        if self.fork and self.fork.process(self.store):
            return True
        now = int(time.time())
        outcomes = []
        with self.store.write() as conn:
            self.store.expire(conn, now)
            rows = list(
                conn.execute(
                    select(db.outbox.c.id, db.events.c.kind, db.events.c.payload)
                    .join(db.events, db.events.c.id == db.outbox.c.event_id)
                    .where(db.outbox.c.done == 0)
                    .order_by(db.outbox.c.id)
                    .limit(64)
                ).mappings()
            )
            if not rows:
                return False
            if self.mode == "MOCK":
                outcomes.extend((r["payload"]["orderId"], r["kind"], {}) for r in rows
                                if r["kind"] in {"ORDER_EXPIRED", "ORDER_CANCELLED"})
            book = self.store.active(conn, now)
            by_id = {e.id: e for e in book}
            ids = dict.fromkeys(
                r["payload"]["orderId"] for r in rows if r["kind"] in ("ORDER_CREATED", "ORDER_RECHECK")
            )
            # New liquidity can complete an older multi-leg limit order even when
            # the incoming order cannot initiate that same route.
            new_sides = {
                by_id[r["payload"]["orderId"]].order.selling
                for r in rows if r["kind"] == "ORDER_CREATED" and r["payload"]["orderId"] in by_id
            }
            for resting in book:
                if resting.order.timing == "LIMIT" and (not resting.order.selling) in new_sides:
                    ids.setdefault(resting.id, None)
            if any(r["kind"] in MARKET_EVENTS for r in rows):
                ids.update(by_id)
            ids = [i for i in ids if i in by_id]
            if ids:
                self.store.emit(conn, "EVENT_DETECTED", {"orders": len(ids)})
                market = self.market
                for id_ in ids:
                    book = self.store.active(conn, int(time.time()))
                    entry = next((e for e in book if e.id == id_), None)
                    if entry and entry.order.allowAutoExecution is not False:
                        try:
                            if self.mode != "MOCK" or entry.order.timing != "LIMIT":
                                self.evaluate(conn, entry, book, market, now, execute=True)
                                continue
                            with optional_trace("Retail conditional order", entry.id):
                                emit("CONDITIONS_RECHECKED", side="Sell" if entry.order.selling else "Buy")
                                _, comparison = self.evaluate(conn, entry, book, market, now, execute=True)
                            selected = comparison["selected"]
                            if selected is None:
                                outcomes.append((entry.id, "ORDER_OPEN", {}))
                            else:
                                fills = [(entry.id, selected["fixedFilled"])] + [
                                    (f["orderId"], f["fixed"]) for f in selected["fills"]
                                ]
                                for (order_id, fixed), savings in zip(fills, selected["savings"], strict=True):
                                    status = self.store.one(conn, order_id)["status"]
                                    outcomes.append((order_id, "ORDER_FILLED" if status == "FILLED" else "PARTIAL_FILL", dict(
                                        quantity=str(Decimal(fixed) / 10**18),
                                        route=selected["kind"],
                                        counterparties=[other[:10] for other, _ in fills if other != order_id],
                                        saving=str(Decimal(savings["conservativeSaving"]) / 10**6),
                                        total=str(Decimal(selected["totalConservativeSavingUSDT"]) / 10**6),
                                        currency="USDT",
                                    )))
                        except QuoteUnavailable as exc:
                            if entry.order.timing == "LIMIT":
                                raise OSError(str(exc)) from exc
                            self.store.emit(conn, str(exc), {"orderId":entry.id})
                            self.store.status(conn, entry.id, "UNFILLED")
            conn.execute(db.outbox.update().where(db.outbox.c.id.in_([r["id"] for r in rows])).values(done=1))
            self.store.emit(conn, "IDLE", {})
        for order_id, event, details in outcomes:
            with optional_trace("Retail conditional order", order_id):
                emit(event, **details)
        return True

    async def run(self):
        delay = 1
        while True:
            self.wakeup.clear()
            try:
                more = await asyncio.to_thread(self.step)
                delay = 1
                self.last_error = None
                if more:
                    continue
            except (OSError, ValueError, RuntimeError, Web3Exception, OperationalError) as exc:
                if self.last_error is None:
                    with self.store.write() as conn:
                        self.store.emit(conn, "RPC_UNAVAILABLE", {"reason": type(exc).__name__})
                self.last_error = type(exc).__name__
                delay = min(30, 2 * delay)
            try:
                await asyncio.wait_for(self.wakeup.wait(), delay)
            except TimeoutError:
                pass
