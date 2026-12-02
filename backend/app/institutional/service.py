"""Dedicated institutional API. Only this process receives the book key and tenancy configuration."""
import asyncio
from collections import Counter
import hashlib
import json
import os
import re
import sqlite3
import time
from pathlib import Path
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from nacl.exceptions import CryptoError
from nacl.public import PrivateKey, SealedBox
from pydantic import Field
from web3 import Web3
from ..agent.copilot_sessions import ConversationRequest, ConversationStore, event
from ..agent.orchestrator import Review, configured, review
from ..agent.order_chat import (
    AMOUNT_REPLY, FOLLOW_UP, GOAL, NO_ORDER, WALLET, Continuation, OrderRef,
    Request as OrderChatRequest, monitor_view, respond as order_chat_respond,
)
from ..agent.wallet_status import units
from .book import Book, Mandate, Submission
from ..schemas.orders import Hash, Model


class Approval(Model):
    planHash: Hash
    expires: int = Field(gt=0)


class Goal(Model):
    targetMicroUSDT: int = Field(gt=0, le=10**24)
    deadline: int = Field(gt=0, lt=2**53)


class SealedSubmission(Model):
    ciphertext: str = Field(pattern=r"^[a-f0-9]+$", min_length=96, max_length=16384)


PRIVATE_CONTEXT = "institution"
PRIVATE_SOURCE = "Private institutional ledger"
ORDER_QUERY = "get_private_order_status"
PLAN_QUERY = "compare_private_matches"
FILL_QUERY = "inspect_private_settlement"
TERMS_QUERY = "check_private_constraints"
WALLET_QUERY = "get_private_wallet"
GOAL_QUERY = "project_private_funding"


def private_tool(request):
    text = request.text.strip()
    topic = request.continuation.topic if request.continuation else None
    follows = bool(FOLLOW_UP.fullmatch(text))
    if GOAL.search(text) or topic == "goal" and (follows or AMOUNT_REPLY.fullmatch(text)):
        return GOAL_QUERY
    if WALLET.search(text) or topic == "wallet" and follows:
        return WALLET_QUERY
    if re.search(
        r"제약|허용\s*조건|승인\s*조건|공개\s*범위|(?:수수료|비용).{0,8}(?:상한|한도)|(?:최대|허용)\s*(?:수수료|비용)|"
        r"\b(?:constraints?|disclosure|permissions?|fee cap|cost limit)\b", text, re.I,
    ):
        return TERMS_QUERY
    if re.search(r"조합|비교|경로|미리\s*보기|예상\s*(?:비용|수수료)|\b(?:combine|routes?|compare|preview)\b", text, re.I):
        return PLAN_QUERY
    if re.search(
        r"체결\s*(?:내역|결과|기록)|정산|영수증|절감액|수수료|비용|\b(?:settlement|receipt|fees?|costs?|fill history)\b",
        text, re.I,
    ):
        return FILL_QUERY
    return ORDER_QUERY


def private_status(order, now):
    if not order["remaining"]:
        return "FILLED"
    if order["order"]["expiry"] <= now:
        return "EXPIRED"
    return "PENDING" if order["order"].get("autoMatch") else "OPEN"


def private_order_view(order, now, *, status=None, reason=None, evaluated=False):
    return dict(status=status or private_status(order, now), reason=reason,
                partiallyFilled=bool(order["fills"]), expiresAt=order["order"]["expiry"],
                lastChecked=now if evaluated else None,
                remaining=f"{order['remaining']} {order['order']['asset']} lots")


def private_reply(explanation, facts=None, *, available=True):
    return dict(proposals={}, comparison={}, question=None, unsupported=None,
                explanation=explanation, facts=facts or {}, continuation={"topic": "order"},
                llmCalls=0, tokens=0, latencyMs=0,
                resultState="AVAILABLE" if available else "NOT_AVAILABLE")


def estimated_match(leg, side):
    return {
        "Estimated filled quantity": f"{leg['lots']} {leg['asset']} lots",
        "Estimated gross value (USDT)": units(leg["gross"]),
        "Estimated net proceeds (USDT)" if side == "SELL" else "Estimated net spend (USDT)":
            units(abs(leg["cashDelta"])),
        "Estimated service fee (USDT)": units(leg["fee"]),
        "Estimated total cost (USDT)": units(leg["cost"]),
        "Estimated improvement (USDT)": units(leg["improvement"]),
    }


def create_app(book=None, principals=None):
    if book is None:
        config = json.loads(Path(os.environ["HSK_INSTITUTION_CONFIG"]).read_text())
        principals = config["principals"]
        book = Book(os.environ["HSK_INSTITUTION_DB"], bytes.fromhex(Path(os.environ["HSK_INSTITUTION_KEY_FILE"]).read_text().strip()),
                    config["scope"], config["balances"], leg_cost=config["legCost"],
                    operator_cost=config["operatorCost"], profit=config["minimumProfit"])
    app = FastAPI(title="HSK Private Institutions", docs_url=None, redoc_url=None)
    key = PrivateKey.generate()
    conversations = ConversationStore()
    def identity(authorization: str = Header("")):
        scheme, _, token = authorization.partition(" ")
        identifier = hashlib.sha256(token.encode()).hexdigest()
        principal = principals.get(identifier)
        if scheme != "Bearer" or not token or not principal:
            raise HTTPException(401, "AUTHENTICATION_REQUIRED")
        return {**principal, "_principal_id": identifier}
    def access(p, write=False):
        if p["role"] not in ({"trader"} if write else {"trader", "viewer"}):
            raise HTTPException(403, "ROLE_REQUIRED")
        return Web3.to_checksum_address(p["owner"])

    def conversation_scope(p):
        return f"{access(p)}:{p['_principal_id']}"

    @app.exception_handler(RequestValidationError)
    async def invalid_input(req, exc):
        return JSONResponse({"detail": "INVALID_PRIVATE_REQUEST"}, 422)
    @app.exception_handler(KeyError)
    async def missing(req, exc):
        return JSONResponse({"detail": "NOT_FOUND"}, 404)
    @app.exception_handler(sqlite3.IntegrityError)
    @app.exception_handler(ValueError)
    async def rejected(req, exc):
        return JSONResponse({"detail": "PRIVATE_REQUEST_REJECTED"}, 409)
    @app.middleware("http")
    async def no_private_cache(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response
    @app.get("/health")
    def health():
        return {"status": "ok", "settlement": "MOCK"}
    @app.get("/session")
    def session(p=Depends(identity)):
        return {"owner": access(p), "scope": book.scope, "role": p["role"],
                "publicKey": bytes(key.public_key).hex()}
    @app.post("/commitment")
    def commitment(order: Mandate, p=Depends(identity)):
        if access(p, True) != order.owner or order.scope != book.scope:
            raise HTTPException(403)
        return {"digest": "0x" + order.digest.hex()}
    @app.post("/orders")
    def register(data: Submission, p=Depends(identity)):
        return book.register(access(p, True), data)
    @app.post("/orders/encrypted")
    def register_encrypted(data: SealedSubmission, p=Depends(identity)):
        owner = access(p, True)
        try:
            envelope = SealedBox(key).decrypt(bytes.fromhex(data.ciphertext))
            submission = Submission.model_validate_json(envelope)
        except (CryptoError, ValueError):
            raise HTTPException(422, "INVALID_PRIVATE_REQUEST") from None
        return book.register(owner, submission, sealed=True)
    @app.get("/orders")
    def own_orders(p=Depends(identity)):
        owner = access(p)
        with book.transaction() as db:
            return [{"orderId": key, "asset": row["order"]["asset"], "side": row["order"]["side"],
                     "remaining": row["remaining"]} for key, row in reversed(book.orders(db).items())
                    if row["order"]["owner"] == owner][:50]

    @app.get("/orders/{order_id}")
    def owned(order_id: Hash, p=Depends(identity)):
        with book.transaction() as db:
            order = book.owned(db, access(p), order_id)
            if order["order"].get("autoMatch"):
                status = "FILLED" if not order["remaining"] else (
                    "EXPIRED" if order["order"]["expiry"] <= time.time() else "PENDING"
                )
                return order | {"status": status}
            return order
    @app.post("/orders/{order_id}/preview")
    def preview(order_id: Hash, p=Depends(identity)):
        return book.match(access(p), order_id)
    @app.post("/orders/{order_id}/settle")
    def settle(order_id: Hash, data: Approval, p=Depends(identity)):
        return book.match(access(p, True), order_id, data)
    def review_owned_order(owner, order_id):
        return book.match(owner, order_id)

    def order_facts(owner, order_id, *, evaluate):
        if not order_id:
            return None
        now = int(time.time())
        with book.transaction(write=False) as db:
            order = book.owned(db, owner, order_id)
            status = private_status(order, now)
            # Keep the existing legacy monitor's OPEN display for live orders.
            if status == "PENDING":
                status = "OPEN"
            reason = None
            if status == "OPEN" and evaluate:
                choices = book.choices(db, order_id, order, book.orders(db), now)
                if not choices:
                    reason = "NO_COUNTERPARTY"
                elif not order["order"].get("autoMatch"):
                    reason = "APPROVAL_REQUIRED"
        return private_order_view(order, now, status=status, reason=reason, evaluated=evaluate)

    @app.post("/agent/order-monitor")
    def order_monitor(data: OrderRef, p=Depends(identity)):
        if data.context != "institution":
            raise HTTPException(422, "INSTITUTION_CONTEXT_REQUIRED")
        return monitor_view(order_facts(access(p), data.orderId, evaluate=False))

    def reply_for_account(data, owner):
        def facts(request):
            return order_facts(owner, request.orderId, evaluate=True)

        def wallet(_request):
            with book.transaction(write=False) as db:
                balances = book.get(db, book.wallet_id(owner))
            detail = {"Source": "MOCK_LEDGER", "USDT balance": units(balances.get("USDT", 0))}
            detail.update({f"{asset} inventory (lots)": str(value)
                           for asset, value in sorted(balances.items()) if asset != "USDT"})
            return detail

        def funding(request, target):
            result = book.goal(owner, target, request.goalDeadline)
            sales = Counter()
            for step in result["steps"]:
                sales[step["asset"]] += step["lots"]
            return dict(explanation="조건에 맞는 등록 주문을 기준으로 계산한 모의 자금 전망입니다. 체결 시각은 확정되지 않았습니다.",
                        facts={"Source": "MOCK_LEDGER", "Available cash (USDT)": units(result["startingCashMicroUSDT"]),
                               "Projected cash (USDT)": units(result["projectedCashMicroUSDT"]),
                               "Shortfall (USDT)": units(result["shortfallMicroUSDT"]),
                               "Eligible projected fills": str(len(result["steps"])),
                               **{f"Projected {asset} sales (lots)": str(lots)
                                  for asset, lots in sorted(sales.items())}})

        return order_chat_respond(data, lookup=facts, wallet=wallet, funding=funding,
                                  only_reasons=True, use_model=False)

    @app.post("/agent/order-chat")
    def order_chat(data: OrderChatRequest, p=Depends(identity)):
        if data.context != PRIVATE_CONTEXT:
            raise HTTPException(422, "INSTITUTION_CONTEXT_REQUIRED")
        return reply_for_account(data, access(p))

    def order_tool_reply(owner, data, tool):
        if not data.orderId:
            return private_reply(NO_ORDER, available=False)
        now = int(time.time())
        with book.transaction(write=False) as db:
            row = book.owned(db, owner, data.orderId)
            terms = row["order"]
            status = private_status(row, now)
            evaluation = status in {"OPEN", "PENDING"} and tool in {ORDER_QUERY, PLAN_QUERY}
            choice = None
            if evaluation:
                rows = book.orders(db)
                if status == "PENDING" and tool == ORDER_QUERY:
                    rows = {identity: record for identity, record in rows.items() if record["order"].get("autoMatch")}
                choices = book.choices(db, data.orderId, row, rows, now)
                if choices:
                    choice = choices[0][0]

        reason = None
        if evaluation:
            reason = "NO_COUNTERPARTY" if choice is None else "APPROVAL_REQUIRED" if status == "OPEN" else None
        result = monitor_view(private_order_view(row, now, status=status, reason=reason, evaluated=evaluation))
        facts = {**result["facts"], "Filled quantity": f"{terms['lots'] - row['remaining']} {terms['asset']} lots"}
        explanation = result["explanation"]
        if status == "PENDING" and choice is not None and tool == ORDER_QUERY:
            explanation = "현재 등록 조건으로 검토 가능한 조합이 있습니다. 주문은 대기 중이며 정산 결과는 아직 기록되지 않았습니다."
        if tool == TERMS_QUERY:
            facts.update({
                "Signed limit (USDT/lot)": units(terms["limitMicroUSDTPerLot"]),
                "Maximum total cost (USDT)": units(terms["maxCost"]),
                "Maximum service fee (USDT)": units(terms["maxFee"]),
                "Minimum improvement (USDT)": units(terms["minimumImprovement"]),
                "Minimum retained lots": str(terms["minimumRemainingLots"]),
                "Partial fills": "Allowed" if terms["partial"] else "All or none",
                "Automatic matching": "Allowed" if terms.get("autoMatch") else "Manual",
                "Disclosure": "Own order and aggregate match results",
            })
            explanation = "서명된 본인 주문의 조건입니다. 매칭은 승인된 상대와 제한된 조건에서만 검토됩니다."
        elif tool == PLAN_QUERY and choice is not None:
            facts.update(estimated_match(choice, terms["side"]))
            explanation = "서명된 조건으로 확인한 최적 후보의 본인 거래 요약입니다. 예상값은 모의 원장 기준입니다."
        elif tool == PLAN_QUERY:
            return private_reply(explanation, facts, available=False)
        elif tool == FILL_QUERY and row["fills"]:
            fills = row["fills"]
            def total(key):
                return sum(fill[key] for fill in fills)

            facts.update({
                "Recorded fills": str(len(fills)),
                "Recorded gross value (USDT)": units(total("gross")),
                "Recorded net proceeds (USDT)" if terms["side"] == "SELL" else "Recorded net spend (USDT)":
                    units(abs(total("cashDelta"))),
                "Recorded service fee (USDT)": units(total("fee")),
                "Recorded total cost (USDT)": units(total("cost")),
                "Recorded improvement (USDT)": units(total("improvement")),
                "Settlement evidence": "MOCK_LEDGER",
            })
            explanation = "본인 주문의 모의 원장 체결 기록으로 합산했습니다."
        elif tool == FILL_QUERY:
            facts.update({"Recorded fills": "0", "Settlement evidence": "MOCK_LEDGER"})
            explanation = "이 주문에 기록된 정산이 없습니다. 체결 수수료와 절감액은 기록이 생긴 뒤 확인할 수 있습니다."
        return private_reply(explanation, facts)

    @app.get("/agent/conversations")
    def list_conversations(p=Depends(identity)):
        return {"conversations": conversations.list(conversation_scope(p), PRIVATE_CONTEXT)}

    @app.get("/agent/conversations/{conversation_id}")
    def get_conversation(conversation_id: str, p=Depends(identity)):
        return conversations.get(conversation_scope(p), PRIVATE_CONTEXT, conversation_id)

    @app.delete("/agent/conversations/{conversation_id}", status_code=204)
    def delete_conversation(conversation_id: str, p=Depends(identity)):
        conversations.delete(conversation_scope(p), PRIVATE_CONTEXT, conversation_id)
        return Response(status_code=204)

    @app.post("/agent/chat/stream")
    def chat_stream(data: ConversationRequest, request: Request, p=Depends(identity)):
        if data.context != PRIVATE_CONTEXT:
            raise HTTPException(422, "INSTITUTION_CONTEXT_REQUIRED")
        owner = access(p)
        if data.orderId:
            with book.transaction(write=False) as db:
                book.owned(db, owner, data.orderId)
        scope = conversation_scope(p)
        session = conversations.open(scope, PRIVATE_CONTEXT, data.conversationId)
        identity = session["id"]
        previous = session["messages"][-1]["reply"] if session["messages"] else {}
        continuation = previous.get("continuation")
        data = data.model_copy(update={
            "continuation": Continuation.model_validate(continuation) if continuation else None,
        })
        tool = private_tool(data)
        if tool == GOAL_QUERY and data.goalDeadline is None and previous.get("goalDeadline"):
            data = data.model_copy(update={"goalDeadline": previous["goalDeadline"]})

        async def stream():
            start = time.monotonic()
            yield event("request_started", conversationId=identity)
            if await request.is_disconnected():
                return
            yield event("tool_started", tool=tool)
            try:
                if tool in {WALLET_QUERY, GOAL_QUERY}:
                    reply = await asyncio.to_thread(reply_for_account, data, owner)
                    state = "AVAILABLE" if reply["facts"] else "NOT_AVAILABLE"
                else:
                    reply = await asyncio.to_thread(order_tool_reply, owner, data, tool)
                    state = reply.pop("resultState")
                if await request.is_disconnected():
                    return
                source = {"network": PRIVATE_SOURCE, "status": "MOCK", "fetchedAt": int(time.time())}
                message = reply.get("explanation") or reply.get("question") or reply.get("unsupported")
                reply.update(conversationId=identity, sources=[source],
                             latencyMs=round((time.monotonic() - start) * 1000))
                if tool == GOAL_QUERY and data.goalDeadline is not None:
                    reply["goalDeadline"] = data.goalDeadline
                conversations.append(scope, PRIVATE_CONTEXT, identity, data.text, reply)
            except (KeyError, ValueError, sqlite3.Error):
                yield event("error", message="The private ledger data could not be read.")
                return
            yield event("tool_completed", tool=tool, state=state)
            yield event("source_metadata", source=source)
            yield event("structured_result", result=[
                {"tool": tool, "state": state, "facts": reply["facts"], "source": source, "message": message},
            ])
            if message:
                yield event("text_delta", text=message)
            yield event("completed", reply=reply)

        return StreamingResponse(stream(), media_type="application/x-ndjson")

    @app.post("/agent/review")
    def agent_review(data: Review, p=Depends(identity)):
        owner = access(p)
        with book.transaction() as db:
            book.owned(db, owner, data.orderId)
        def evaluate():
            view = review_owned_order(owner, data.orderId)
            return ("CHECKED" if view["status"]=="PREVIEW" else "BLOCKED"), view
        def settlement():
            with book.transaction() as db:
                fills = book.owned(db, owner, data.orderId)["fills"]
            return ("COMPLETE" if fills else "PENDING"), {"fills":fills}
        return review("institution", data.intent,
                      {"optimize_private_order":evaluate, "validate_plan":evaluate, "inspect_settlement":settlement},
                      configured())
    @app.post("/agent/goal")
    def agent_goal(data: Goal, p=Depends(identity)):
        owner = access(p)
        def calculate():
            projection = book.goal(owner, data.targetMicroUSDT, data.deadline)
            return ("CHECKED" if projection["status"]=="FEASIBLE" else "BLOCKED"), projection
        return review("institution", "funding goal", {"optimize_funding_goal":calculate,
                      "validate_plan":calculate}, configured())

    @app.post("/goals/preview")
    def goal(data: Goal, p=Depends(identity)):
        return book.goal(access(p), data.targetMicroUSDT, data.deadline)
    return app
