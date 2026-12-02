import asyncio
import hashlib
import secrets
from contextlib import asynccontextmanager, suppress
import json
import os
import time
from typing import Literal
from fastapi import FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import func, or_, select
from ..network import configuration
from .route_preview import route_preview_api
from .retail import original_dex_result, retail_route_costs, router as retail_router, demo_router as retail_demo_router
from ..institutional.api import private_api
from ..institutional.hsk_market import spot_api
from ..institutional.preorders import Preorders
from ..institutional.shared_book import SharedBook
from ..agent.plans import proposal, approve
from ..agent.orchestrator import Review, configured, review
from ..agent.mcp_client import verify as mcp_verify
from ..agent.intent import Intent, parse_user_intent
from ..agent.order_chat import OrderRef, Request as OrderChatRequest, changes_registered_order, monitor_view, respond as order_chat_respond
from ..agent.copilot import MARKET_TOOLS, reply_base, run_turn
from ..agent.copilot_access import BrowserAccess, WalletChallenge, WalletProof
from ..agent.copilot_market import MarketTools
from ..agent.copilot_retail import compare_routes, explicit_draft, fulfilled_source, order_receipt_facts
from ..agent.copilot_sessions import ConversationRequest, ConversationStore, event as chat_event
from ..agent.pool_monitor import PoolMonitor, PoolView
from ..agent.worker import Worker
from ..agent.wallet_status import snapshot as wallet_snapshot, units
from ..agent.tools import Ask, handlers, route_tools
from ..execution.mock import check
from ..models import tables as db
from ..monitoring.usage import Usage
from ..economics.operator import operator_summary
from fastapi.exceptions import RequestValidationError
from ..orderbook.signatures import typed_data
from ..orderbook.store import Store
from ..quote_engine.market import synthetic_snapshot
from ..quote_engine.provider import read_market
from ..trace import prepare_order_log, optional_trace, emit
from ..schemas.orders import Cancel, Order, Registration
from ..schemas.results import (
    AgentEvent,
    ExecutionReceipt,
    OrderView,
    QuoteRequest,
    QuoteView,
    SimulationResult,
)


def create_app(url=None, mode=None, market=None, run_worker=True, fork_execution=None, planner=None, institutional_relay=None, institutional_url=None, *, model_client=None, copilot_model=None):
    prepare_order_log()
    profile = configuration(mode, adapter=bool(fork_execution), custom_market=market is not None)
    mode = profile.engine
    if profile.action != "SIMULATION":
        fork_execution = None
    store = Store(url or os.getenv("HSK_ENGINE_DB", "sqlite:///backend/hsk-engine.db"))
    use_default_reads = profile.name == "MAINNET" and market is None
    use_monitor = use_default_reads and run_worker
    usage = Usage()
    chat_access, conversations, live_tools = BrowserAccess(), ConversationStore(), MarketTools()
    pool = PoolMonitor(
        (lambda: usage.provider(timeout=2, attempts=1))
        if profile.name in {"MAINNET", "MAINNET_FORK"} else None
    )
    market = market or (synthetic_snapshot if profile.name == "MOCK" else lambda: read_market(usage.provider()))
    worker = Worker(store, market, mode, fork_execution=fork_execution)

    demo_enabled = profile.name in {"MOCK", "MAINNET_FORK"} and profile.action == "SIMULATION"
    institutional_store = Store(institutional_url) if demo_enabled and institutional_url else store
    preorders = Preorders(institutional_store)
    shared_book = SharedBook(institutional_store)

    @asynccontextmanager
    async def lifespan(app):
        if demo_enabled:
            await asyncio.to_thread(preorders.migrate_to, shared_book)
        task = asyncio.create_task(worker.run()) if run_worker else None
        monitor_task = None
        if use_monitor:
            from ..monitoring.chain import ChainMonitor

            monitor = ChainMonitor(worker, usage.provider, os.getenv("HSK_MONITOR_SPENDER"))
            monitor_task = asyncio.create_task(monitor.run())
        yield
        if monitor_task:
            monitor_task.cancel()
            with suppress(asyncio.CancelledError):
                await monitor_task
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        if institutional_store is not store:
            institutional_store.engine.dispose()
        store.engine.dispose()

    app = FastAPI(title="HSK Dual-Market", version="0.2.0", lifespan=lifespan)
    app.include_router(route_preview_api(store, worker))
    app.include_router(spot_api())
    if demo_enabled:
        app.include_router(private_api(preorders, shared_book, institutional_relay))
    if demo_enabled or profile.name == "MOCK":
        app.include_router(retail_demo_router)
    if profile.name in {"MAINNET","MAINNET_FORK","MOCK"}:
        app.include_router(retail_router)
    app.state.worker = worker

    @app.post("/agent/review")
    def agent_review(data: Review, authorization: str = Header("")):
        chat = (model_client or configured)()
        if chat is not None:
            digest = os.getenv("HSK_RETAIL_AGENT_TOKEN_SHA256", "")
            scheme, _, token = authorization.partition(" ")
            if scheme != "Bearer" or not token or not secrets.compare_digest(
                hashlib.sha256(token.encode()).hexdigest(), digest
            ):
                raise HTTPException(401, "AGENT_AUTHENTICATION_REQUIRED")
        current = {}
        def candidate():
            if not current:
                current.update(quote(QuoteRequest(orderId=data.orderId)))
            return current["comparison"]["selected"]
        def optimize():
            c = candidate()
            return ("CHECKED", {"candidate": c, "quoteId": current["quoteId"]}) if c else ("BLOCKED", {})
        def fees():
            c = candidate()
            if not c or c.get("operatorCostBound") is None:
                return "UNAVAILABLE", {}
            answer = asyncio.run(mcp_verify(int(c["operatorCostBound"]), int(c["operatorNetAtBound"]),
                                 [int(r["costs"]["service"]) for r in c["savings"]]))
            return ("CHECKED" if answer["covered"] else "BLOCKED"), answer
        def validate():
            c = candidate()
            if not c:
                return "BLOCKED", {}
            simulation = simulate(int(current["quoteId"]))
            if not simulation["success"]:
                return "BLOCKED", {"reason":simulation["reason"]}
            return "CHECKED", proposal(store, int(current["quoteId"]), profile,
                                       fork_execution.contract.address if fork_execution else None)
        result = review("retail", data.intent, {"optimize_order":optimize,"verify_fee_recovery":fees,
                                               "validate_plan":validate}, chat)
        if result["llmCalls"]:
            with store.write() as conn:
                store.emit(conn, "AI_CALL", {k:result[k] for k in ("llmCalls","tokens","latencyMs","plannerError")})
        return result

    @app.post("/agent/plans/{plan_id}/approve")
    def approve_proposal(plan_id: int, data: Cancel):
        return approve(worker, plan_id, data.signature, profile,
                       fork_execution.contract.address if fork_execution else None)

    def agent_handlers(ask):
        return handlers(
            worker,
            ask,
            simulation=simulate,
            quote=lambda id_: quote(QuoteRequest(orderId=id_)),
            state=state,
            provider=usage.provider,
        )
    @app.post("/agent/ask")
    def ask_tools(ask: Ask, http: Request, response: Response):
        if ask.orderId and not has_order_access(OrderRef(context="retail", orderId=ask.orderId), chat_access.session(http, response)):
            raise HTTPException(404, "NOT_FOUND")
        result = route_tools(ask, agent_handlers(ask), planner)
        if result["llmCalls"]:
            with store.write() as conn:
                store.emit(
                    conn,
                    "AI_CALL",
                    {"latencyMs": result["latencyMs"], "error": result["plannerError"], "costUSDT": None},
                )
        return result

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        return JSONResponse(
            {"detail": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]}, status_code=422
        )

    @app.exception_handler(ValueError)
    async def validation_error(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(KeyError)
    async def missing(request, exc):
        return JSONResponse({"detail": "NOT_FOUND"}, status_code=404)

    def snapshot():
        try:
            return market()
        except (RuntimeError, OSError, ValueError) as exc:
            raise HTTPException(503, "MARKET_UNAVAILABLE") from exc

    def row(conn, table, id_):
        result = conn.execute(select(table).where(table.c.id == id_)).mappings().first()
        if not result:
            raise KeyError(id_)
        return result

    @app.post("/orders/typed-data")
    def sign(order: Order):
        return typed_data(order)

    @app.post("/orders/settlement-typed-data")
    def settlement_typed(order: Order):
        if mode != "FORK" or fork_execution is None:
            raise HTTPException(409, "FORK_ADAPTER_REQUIRED")
        return fork_execution.typed(order)

    @app.post("/orders", response_model=OrderView)
    async def register(request: Registration, http: Request, response: Response):
        if mode == "READ_ONLY":
            raise HTTPException(403, "ORDER_REGISTRATION_DISABLED")
        proof = None
        if mode == "FORK":
            if not fork_execution:
                raise HTTPException(503, "FORK_ADAPTER_REQUIRED")
            proof = fork_execution.authorization(request.order, request.settlementSignature)
        elif request.settlementSignature:
            raise ValueError("UNEXPECTED_SETTLEMENT_SIGNATURE")
        digest, created = await asyncio.to_thread(store.register, request, int(time.time()), proof, report_new=True)
        if created:
            chat_access.registered(chat_access.session(http, response), digest)
        if mode == "FORK":
            with optional_trace("FORK_SIMULATION", digest):
                emit("ORDER_REGISTERED")
        if mode == "MOCK" and request.order.timing == "LIMIT":
            with optional_trace("Retail conditional order", digest):
                emit("ORDER_REGISTERED", side="Sell" if request.order.selling else "Buy",
                     fixed=request.order.fixedAmount)
        worker.wakeup.set()
        return order_by_id(digest)

    def marked(view):
        if mode == "MOCK" and view["status"] == "FILLED":
            view["fillKind"] = "MOCK"
        return view

    @app.get("/orders", response_model=list[OrderView])
    def orders(limit: int = Query(100, ge=1, le=500)):
        with store.engine.connect() as conn:
            return [
                marked(store.public(r))
                for r in conn.execute(
                    select(db.orders).order_by(db.orders.c.id.desc()).limit(limit)
                ).mappings()
            ]

    @app.get("/orderbook", response_model=list[OrderView])
    def book():
        with store.engine.connect() as conn:
            return [store.public(store.one(conn, e.id)) for e in store.active(conn, int(time.time()))]

    @app.get("/orders/{order_id}", response_model=OrderView)
    def order_by_id(order_id: str):
        with store.engine.connect() as conn:
            view = marked(store.public(store.one(conn, order_id)))
            if mode == "MOCK" and view["status"] == "FILLED":
                plans = conn.execute(select(db.plans.c.plan, db.executions.c.receipt)
                    .select_from(db.fills.join(db.executions, db.fills.c.execution_id == db.executions.c.id)
                                .join(db.plans, db.executions.c.plan_id == db.plans.c.id))
                    .where(db.fills.c.order_id == order_id, db.executions.c.status == "MOCK_CONFIRMED"))
                savings = [int(row["conservativeSaving"]) for plan, receipt in plans
                           for participant, row in zip(receipt["participants"], plan["candidate"]["savings"], strict=True)
                           if participant["orderId"] == order_id]
                if savings:
                    view["netSavingMicroUSDT"] = str(sum(savings))
            return view

    @app.get("/retail/orders/{order_id}/result")
    def retail_result(order_id: str):
        with store.engine.connect() as conn:
            order = store.one(conn, order_id)
            own_fills = select(db.fills.c.execution_id).where(db.fills.c.order_id == order_id)
            run = conn.execute(
                select(db.executions.c.status, db.executions.c.receipt, db.quotes.c.comparison,
                       db.quotes.c.order_id.label("primary_id"))
                .select_from(db.executions.join(db.plans, db.executions.c.plan_id == db.plans.c.id)
                             .join(db.quotes, db.plans.c.quote_id == db.quotes.c.id))
                .where(or_(db.quotes.c.order_id == order_id, db.executions.c.id.in_(own_fills)))
                .order_by(db.executions.c.id.desc()).limit(1)
            ).mappings().first()
            last_quote = None
            if not run and order["status"] == "UNFILLED":
                last_quote = conn.scalar(select(db.quotes.c.comparison).where(db.quotes.c.order_id == order_id).order_by(db.quotes.c.id.desc()).limit(1))
        side = "Sell" if order["body"]["kind"] == "EXACT_IN" else "Buy"
        amount = int(order["body"]["fixedAmount"])/10**18
        result = dict(status="Submitting", mode={"MOCK": "Mock", "FORK": "HSK Fork"}.get(mode, mode), side=side, amount=amount, asset="WHSK", unit="USDT",
                      total=None, seller=None, buyer=None, legs=[], details={"orderStatus":order["status"]})
        if not run:
            if order["status"] == "OPEN":
                result["status"] = "Pending"  # resting, no execution run yet
            if order["status"] in {"UNFILLED","EXPIRED","CANCELLED"}:
                result["status"]="No Better Route"
                if last_quote:
                    return original_dex_result(result, last_quote)
            if order["status"] == "FILLED":
                result["status"] = "Receipt unavailable"
            return result
        if run["status"]=="PENDING_CONFIRMATION":
            return result
        receipt=run["receipt"] or {}
        gas_units, gas_price = receipt.get("gasUnits"), receipt.get("effectiveGasPriceWei")
        l2_fee = str(int(gas_units) * int(gas_price)) if gas_units is not None and gas_price is not None else None
        mock = run["status"] == "MOCK_CONFIRMED"
        if not mock and (run["status"]!="FORK_CONFIRMED" or not receipt.get("transactionHash")):
            return result | dict(status="Failed",details={"execution":run["status"],"gasUsed":gas_units,"l2FeeWei":l2_fee})
        selected = run["comparison"]["selected"]
        participants = {p["orderId"]: p for p in receipt["participants"]}
        party = participants.get(order_id)
        primary_id = run["primary_id"]
        if party is None or primary_id not in participants:
            return result | {"status": "Receipt unavailable"}
        is_primary = order_id == primary_id
        primary_sells = (side == "Sell") == is_primary
        if mock:
            # A mock receipt records only each order's fixed WHSK; cash comes from the plan.
            filled = int(party["fixed"])
            cash = next(int(r["gross"]) for r in selected["savings"] if r["orderId"] == order_id)
            primary_fixed = int(participants[primary_id]["fixed"])
            total_direct = sum(int(p["fixed"]) for key, p in participants.items() if key != primary_id)
        else:
            filled = int(party["spent" if side == "Sell" else "received"])
            cash = int(party["received" if side == "Sell" else "spent"])
            primary_fixed = int(participants[primary_id]["spent" if primary_sells else "received"])
            total_direct = sum(
                int(p["received" if primary_sells else "spent"])
                for key, p in participants.items() if key != primary_id
            )
        direct = total_direct if is_primary else filled
        legs = [dict(label=name, qty=n / 10**18) for name, n in (("Direct", direct), ("DEX", filled - direct)) if n]
        # Older receipts can differ from their saved estimate.
        matches_estimate = (selected.get("fixedFilled") == str(primary_fixed)
                            and selected.get("dexFixed") == str(primary_fixed - total_direct))
        rows = selected["savings"] if matches_estimate else []
        owner_rows = [row for row in rows if row["orderId"] == order_id]
        owner = int(owner_rows[0]["conservativeSaving"]) / 10**6 if owner_rows else None
        others = (
            sum(int(row["conservativeSaving"]) for row in rows if row["orderId"] != order_id) / 10**6
            if is_primary and total_direct and rows else None
        )
        total = sum(int(row["conservativeSaving"]) for row in rows) / 10**6 if rows else None
        # A mock fill has no chain transaction: no hash, gas or fee is shown for it.
        proof = (dict(execution="Mock fill, no chain transaction", savingsBasis="Estimated cost bounds",
                      realizedSavings=None, net=cash / 10**6) if mock else
                 dict(txHash=receipt["transactionHash"], gasUsed=gas_units, l2FeeWei=l2_fee,
                      execution="Reconciled local fork", savingsBasis="Estimated cost bounds",
                      realizedSavings=None, net=cash / 10**6))
        return result | dict(
            status="Mock fill" if mock else "Confirmed", legs=legs,
            routeCosts=retail_route_costs(selected) if rows else None,
            traderCosts=retail_route_costs({"savings": owner_rows}) if owner_rows else None,
            seller=owner if side == "Sell" else others,
            buyer=others if side == "Sell" else owner,
            total=total,
            details=proof,
        )

    @app.get("/orders/{order_id}/cancel-typed-data")
    def cancel_data(order_id: str):
        order_by_id(order_id)
        return typed_data(cancel=order_id)

    @app.post("/orders/{order_id}/cancel", response_model=OrderView)
    async def cancel(order_id: str, request: Cancel):
        # FORK: the operator, the settlement order's only allowed executor, renounces it on-chain.
        # A receipt timeout leaves the order visibly CANCEL_PENDING; the worker poll resolves it.
        onchain = fork_execution if mode == "FORK" else None
        await asyncio.to_thread(store.cancel, order_id, request.signature, onchain)
        worker.wakeup.set()
        return order_by_id(order_id)

    @app.post("/quotes", response_model=QuoteView)
    def quote(request: QuoteRequest):
        now = int(time.time())
        with store.write() as conn:
            book = store.active(conn, now)
            entry = next((e for e in book if e.id == request.orderId), None)
            if entry is None:
                raise ValueError("ORDER_NOT_OPEN")
            try:
                id_, result = worker.evaluate(conn, entry, book, snapshot, now, execute=False)
            except OSError as exc:
                raise HTTPException(503, "RPC_UNAVAILABLE") from exc
            return dict(quoteId=str(id_), orderId=entry.id, comparison=result)

    @app.get("/quotes/{quote_id}", response_model=QuoteView)
    def get_quote(quote_id: int):
        with store.engine.connect() as conn:
            r = row(conn, db.quotes, quote_id)
            return dict(quoteId=str(quote_id), orderId=r["order_id"], comparison=r["comparison"])

    @app.post("/quotes/{quote_id}/simulate", response_model=SimulationResult)
    def simulate(quote_id: int):
        with store.write() as conn:
            q = row(conn, db.quotes, quote_id)
            receipt, reason = None, "SETTLEMENT_ADAPTER_REQUIRED"
            if mode == "MOCK":
                m = snapshot()
                if q["comparison"]["blockHash"] != m.block_hash:
                    reason = "STALE_SNAPSHOT"
                else:
                    receipt, reason = check(
                        store,
                        conn,
                        q["order_id"],
                        q["comparison"]["selected"],
                        m,
                        int(time.time()),
                        worker.limits,
                    )
            elif fork_execution and mode == "FORK":
                from web3.exceptions import ContractLogicError

                entry = next((e for e in store.active(conn, int(time.time())) if e.id == q["order_id"]), None)
                reason = "ORDER_NOT_OPEN" if not entry else "NO_MATCH"
                if entry and q["comparison"]["selected"]:
                    try:
                        fork_execution.prepare(
                            store, conn, entry, q["comparison"], quote_id, int(time.time()), preview=True
                        )
                        reason = None
                    except (ValueError, ContractLogicError) as exc:
                        reason = str(exc)[:160]
            return dict(
                mode=mode,
                evidence="SYNTHETIC"
                if mode == "MOCK"
                else "FORK_SIMULATION"
                if fork_execution
                else "UNVERIFIED",
                success=reason is None,
                reason=reason,
                receipt=receipt,
            )

    def order_chat_facts(data):
        if data.context == "institution":
            if not data.orderToken or not demo_enabled:
                return None
            view = shared_book.get(preorders.id(data.orderToken)) or preorders.get(data.orderToken)
            if not view:
                return None
            return dict(status=view["status"], partiallyFilled=bool(view.get("fills")),
                        remaining=view.get("remainingQuantity"), reason="NO_COUNTERPARTY",
                        expiresAt=view.get("expiry"))
        if not data.orderId:
            return None
        with store.engine.connect() as conn:
            try:
                order = store.public(store.one(conn, data.orderId))
            except KeyError:
                return None
            quote_row = conn.execute(
                select(db.quotes.c.id, db.quotes.c.comparison)
                .where(db.quotes.c.order_id == data.orderId)
                .order_by(db.quotes.c.id.desc()).limit(1)
            ).first()
            evaluation = conn.execute(
                select(db.events.c.at, db.events.c.payload).where(
                    db.events.c.kind == "ECONOMIC_VALIDATION",
                    db.events.c.payload["quoteId"].as_string() == str(quote_row.id),
                ).order_by(db.events.c.id.desc()).limit(1)
            ).first() if quote_row else None
        comparison = quote_row.comparison if quote_row else {}
        candidates = [row for row in comparison.get("candidates", []) if row["kind"] != "DEX_ONLY"]
        reasons = {row.get("reason") for row in candidates}
        reason = next((code for code in ("INSUFFICIENT_BALANCE", "INSUFFICIENT_ALLOWANCE",
                                        "FEE_CAP_OR_COST_LIMIT", "INSUFFICIENT_SAVING",
                                        "COST_BOUND_UNKNOWN", "SIMULATION_FAILED") if code in reasons), None)
        if order["status"] in {"OPEN", "UNFILLED"} and comparison and not candidates:
            reason = "NO_COUNTERPARTY"
        if order["status"] == "OPEN" and comparison.get("selected") and order["order"].get("allowAutoExecution") is False:
            reason = "APPROVAL_REQUIRED"
        return dict(status=order["status"], reason=reason, expiresAt=int(order["order"]["expiry"]),
                    lastChecked=evaluation.at if evaluation else None,
                    matchingMs=evaluation.payload.get("matchingMs") if evaluation else None,
                    remaining=f"{units(order['remaining'], 18)} WHSK",
                    partiallyFilled=int(order["remaining"]) < int(order["order"]["fixedAmount"]))

    def has_order_access(data, browser):
        if data.context == "institution" or not data.orderId:
            return True
        with store.engine.connect() as conn:
            try:
                maker = store.one(conn, data.orderId)["maker"]
            except KeyError:
                return False
        return chat_access.can_read(browser, data.orderId, maker)

    @app.post("/agent/order-monitor")
    def order_monitor(data: OrderRef, http: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        browser = chat_access.session(http, response)
        return monitor_view(order_chat_facts(data) if has_order_access(data, browser) else None)

    def retail_wallet(data, browser):
        if data.context != "retail" or profile.name not in {"MAINNET", "MAINNET_FORK", "MOCK"}:
            return None
        proven = chat_access.wallet(browser)
        if data.walletAddress and data.walletAddress.lower() != proven:
            return None
        wallet = proven
        if not wallet and data.orderId:
            with store.engine.connect() as conn:
                try:
                    wallet = store.one(conn, data.orderId)["maker"]
                except KeyError:
                    return None
        if not wallet:
            return None
        configured_spender = os.getenv("HSK_TEAM_SETTLEMENT")
        return wallet_snapshot(worker, wallet, usage.provider, configured_spender)

    def retail_wallet_facts(data, browser):
        state = retail_wallet(data, browser)
        return state[0] if state else None

    def retail_goal(data, target, browser):
        state = retail_wallet(data, browser)
        if state is None:
            return None
        details, cash = state
        return dict(explanation="현재 USDT 잔액을 기준으로 목표까지 남은 금액입니다.",
                    facts={"Source": details["Source"], "Available cash (USDT)": units(cash),
                           "Shortfall (USDT)": units(max(0, target - cash))})

    @app.get("/agent/pool-monitor", response_model=PoolView)
    def pool_monitor(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return pool.view()

    def scoped_order_chat(data, browser, *, use_model=True):
        access = has_order_access(data, browser)
        scoped = data if access else data.model_copy(update={"orderId": None})
        result = order_chat_respond(scoped, lookup=order_chat_facts,
                                  wallet=lambda request: retail_wallet_facts(request, browser),
                                  funding=(lambda request, target: retail_goal(request, target, browser))
                                  if data.context == "retail" else None,
                                  monitor=configured() if demo_enabled and use_model else None,
                                  pool=pool.view, use_model=demo_enabled and use_model)
        follow_up = result["continuation"] or {}
        reads_balance = follow_up.get("topic") == "wallet" or (
            follow_up.get("topic") == "goal" and follow_up.get("target") is not None
        )
        if (data.context == "retail" and result["question"] and reads_balance and data.walletAddress
                and data.walletAddress.lower() != chat_access.wallet(browser)):
            result["needsWalletProof"] = True
        return result

    def record_chat_usage(result):
        if result["llmCalls"]:
            with store.write() as conn:
                keys = ("llmCalls", "tokens", "latencyMs", "modelTools", "plannerError")
                store.emit(conn, "AI_CALL", {key: result[key] for key in keys if key in result})

    @app.post("/agent/order-chat")
    def order_chat(data: OrderChatRequest, http: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        browser = chat_access.session(http, response)
        result = scoped_order_chat(data, browser, use_model=data.context == "retail")
        record_chat_usage(result)
        return result

    @app.post("/agent/wallet/challenge")
    def wallet_challenge(data: WalletChallenge, http: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        browser = chat_access.session(http, response)
        return {"message": chat_access.challenge(browser, data.walletAddress)}

    @app.post("/agent/wallet/verify")
    def wallet_verify(data: WalletProof, http: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        browser = chat_access.session(http, response)
        if not chat_access.verify(browser, data.walletAddress, data.signature):
            raise HTTPException(401, "WALLET_PROOF_INVALID")
        return {"verified": True}

    @app.get("/agent/conversations")
    def chat_list(http: Request, response: Response, context: Literal["retail", "institution"] = "retail"):
        response.headers["Cache-Control"] = "no-store"
        return {"conversations": conversations.list(chat_access.session(http, response), context)}

    @app.get("/agent/conversations/{identity}")
    def chat_get(identity: str, http: Request, response: Response, context: Literal["retail", "institution"] = "retail"):
        response.headers["Cache-Control"] = "no-store"
        return conversations.get(chat_access.session(http, response), context, identity)

    @app.delete("/agent/conversations/{identity}", status_code=204)
    def chat_delete(identity: str, http: Request, context: Literal["retail", "institution"] = "retail"):
        response = Response(status_code=204, headers={"Cache-Control": "no-store"})
        conversations.delete(chat_access.session(http, response), context, identity)
        return response

    @app.post("/agent/chat/stream")
    async def chat_stream(data: ConversationRequest, http: Request):
        session_response = Response()
        browser = chat_access.session(http, session_response)
        context = data.context
        conversation = conversations.open(browser, context, data.conversationId)
        previous = next((turn["reply"] for turn in reversed(conversation["messages"])), {})
        if not data.continuation and previous.get("continuation"):
            data = data.model_copy(update={
                "continuation": OrderChatRequest.model_validate({"context": context, "text": data.text,
                     "continuation": previous["continuation"]}).continuation,
            })
        private = context == "institution"
        model = None if private else (copilot_model or (lambda: configured(kind="copilot")))()

        def execute(name, arguments, turn_data):
            if name in MARKET_TOOLS:
                return live_tools.call(name, arguments)
            if name == "compare_execution_routes":
                return compare_routes(arguments, profile, worker, chat_access.wallet(browser) or turn_data.walletAddress)
            if name == "read_order" and turn_data.orderId and not has_order_access(turn_data, browser):
                return {"state": "NOT_AVAILABLE", "facts": {}, "reply": {
                    **reply_base(), "question": "주문 소유 지갑을 확인한 뒤 체결 내역을 조회할 수 있습니다.",
                    "needsWalletProof": True,
                }}
            if name == "read_order":
                view = monitor_view(order_chat_facts(turn_data))
                facts = view["facts"]
                if turn_data.orderId and context == "retail" and view["state"] != "ORDER_UNAVAILABLE":
                    facts.update(order_receipt_facts(store, turn_data.orderId))
                reply = {**reply_base(), "explanation": view["explanation"], "facts": facts}
                return {"state": "NOT_AVAILABLE" if view["state"] == "ORDER_UNAVAILABLE" else "AVAILABLE",
                        "facts": {}, "source": fulfilled_source(profile), "reply": reply}
            scoped = turn_data if has_order_access(turn_data, browser) else turn_data.model_copy(update={"orderId": None})
            reply = (explicit_draft(turn_data) if name == "prepare_order" and not private
                     and not changes_registered_order(scoped) else None)
            reply = reply or scoped_order_chat(turn_data, browser, use_model=not private and name == "prepare_order")
            return {"state": "AVAILABLE", "facts": {}, "reply": reply}

        async def body():
            yield chat_event("request_started", conversationId=conversation["id"], model=getattr(model, "model", None))
            try:
                async for entry in run_turn(data, previous.get("simulation"), model, execute, private=private):
                    kind = entry.pop("type")
                    if kind == "completed":
                        reply = entry["reply"]
                        reply["conversationId"] = conversation["id"]
                        conversations.append(browser, context, conversation["id"], data.text, reply)
                        await asyncio.to_thread(record_chat_usage, reply)
                    yield chat_event(kind, **entry)
            except HTTPException as error:
                # Validation failures raised by tools after the stream started cannot become HTTP errors.
                yield chat_event("error", message=str(error.detail))
            except (KeyError, OSError, RuntimeError, ValueError, TypeError):
                yield chat_event("error", message="The conversation could not be completed.")

        response = StreamingResponse(body(), media_type="application/x-ndjson",
                                     headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
        response.raw_headers.extend((key, val) for key, val in session_response.raw_headers if key == b"set-cookie")
        return response

    @app.post("/agent/intent")
    def intent(request: Intent):
        return parse_user_intent(request)

    @app.get("/agent/status")
    def status():
        with store.engine.connect() as conn:
            last = conn.scalar(select(db.events.c.kind).order_by(db.events.c.id.desc()).limit(1))
            pending = conn.scalar(select(func.count()).select_from(db.outbox).where(db.outbox.c.done == 0))
        return dict(
            mode=mode,
            network=profile.name, actionMode=profile.action, chainId=profile.chain_id,
            state=last or "IDLE",
            pending=pending,
            lastError=worker.last_error,
            policyDomain="SandboxOrder",
            broadcastEnabled=bool(fork_execution and mode == "FORK"),
            mainnetBroadcastEnabled=False,
        )

    def read_events(after):
        with store.engine.connect() as conn:
            return [
                AgentEvent(**{k: r[k] for k in ("id", "at", "kind", "payload")}).model_dump()
                for r in conn.execute(
                    select(db.events).where(db.events.c.id > after).order_by(db.events.c.id).limit(200)
                ).mappings()
            ]

    @app.get("/agent/events", response_model=list[AgentEvent])
    def event_list(after: int = Query(0, ge=0)):
        return read_events(after)

    @app.get("/agent/events/stream", response_class=StreamingResponse)
    async def stream(request: Request, after: int = Query(0, ge=0), last_event_id: int = Header(0, ge=0)):
        async def generate():
            cursor = max(after, last_event_id)
            while not await request.is_disconnected():
                items = await asyncio.to_thread(read_events, cursor)
                for item in items:
                    cursor = item["id"]
                    yield f"id: {cursor}\ndata: {json.dumps(item)}\n\n"
                if not items:
                    yield ": heartbeat\n\n"
                    await asyncio.sleep(1)

        return StreamingResponse(
            generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
        )

    @app.get("/executions")
    def executions():
        with store.engine.connect() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    select(db.executions).order_by(db.executions.c.id.desc()).limit(100)
                ).mappings()
            ]

    @app.get("/executions/{execution_id}")
    def execution(execution_id: int):
        with store.engine.connect() as conn:
            return dict(row(conn, db.executions, execution_id))

    @app.get("/executions/{execution_id}/comparison", response_model=QuoteView)
    def comparison(execution_id: int):
        with store.engine.connect() as conn:
            plan = row(conn, db.plans, row(conn, db.executions, execution_id)["plan_id"])
            return get_quote(plan["quote_id"])

    @app.get("/executions/{execution_id}/receipt", response_model=ExecutionReceipt)
    def receipt(execution_id: int):
        result = execution(execution_id)["receipt"]
        if result is None:
            raise HTTPException(409, "RECEIPT_UNAVAILABLE")
        return result

    @app.get("/market/state")
    def state():
        m = snapshot()
        return dict(evidence=m.evidence, blockNumber=str(m.block_number), blockHash=m.block_hash)

    @app.get("/metrics")
    def metrics():
        with store.engine.connect() as conn:
            return {
                **{
                    t.name: conn.scalar(select(func.count()).select_from(t))
                    for t in (db.orders, db.events, db.quotes, db.executions)
                },
                "agentARpcMethodsSinceStart": usage.snapshot(),
                "llmCalls": conn.scalar(select(func.coalesce(func.sum(
                    func.coalesce(db.events.c.payload["llmCalls"].as_integer(), 1)), 0)
                    ).where(db.events.c.kind == "AI_CALL")),
            }

    @app.get("/health")
    def health():
        metrics()
        return dict(status="ok", mode=mode, network=profile.name, action=profile.action)

    @app.get("/costs")
    def costs():
        with store.engine.connect() as conn:
            return dict(
                userCosts=[dict(r) for r in conn.execute(select(db.costs)).mappings()],
                operator=operator_summary(
                    conn.execute(select(db.executions)).mappings(),
                    chain_mode=mode,
                    ai_calls=metrics()["llmCalls"],
                ),
                evidence="SYNTHETIC" if mode == "MOCK" else "UNVERIFIED",
            )

    return app
