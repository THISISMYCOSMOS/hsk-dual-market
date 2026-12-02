"""Dedicated institutional API. Only this process receives the book key and tenancy configuration."""
from collections import Counter
import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from nacl.exceptions import CryptoError
from nacl.public import PrivateKey, SealedBox
from pydantic import Field
from web3 import Web3
from ..agent.orchestrator import Review, configured, review
from ..agent.order_chat import OrderRef, Request as OrderChatRequest, monitor_view, respond as order_chat_respond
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


def create_app(book=None, principals=None):
    if book is None:
        config = json.loads(Path(os.environ["HSK_INSTITUTION_CONFIG"]).read_text())
        principals = config["principals"]
        book = Book(os.environ["HSK_INSTITUTION_DB"], bytes.fromhex(Path(os.environ["HSK_INSTITUTION_KEY_FILE"]).read_text().strip()),
                    config["scope"], config["balances"], leg_cost=config["legCost"],
                    operator_cost=config["operatorCost"], profit=config["minimumProfit"])
    app = FastAPI(title="HSK Private Institutions", docs_url=None, redoc_url=None)
    key = PrivateKey.generate()
    def identity(authorization: str = Header("")):
        scheme, _, token = authorization.partition(" ")
        principal = principals.get(hashlib.sha256(token.encode()).hexdigest())
        if scheme != "Bearer" or not token or not principal:
            raise HTTPException(401, "AUTHENTICATION_REQUIRED")
        return principal
    def access(p, write=False):
        if p["role"] not in ({"trader"} if write else {"trader", "viewer"}):
            raise HTTPException(403, "ROLE_REQUIRED")
        return Web3.to_checksum_address(p["owner"])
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
            remaining = order["remaining"]
            status = "FILLED" if not remaining else "EXPIRED" if order["order"]["expiry"] <= now else "OPEN"
            reason = None
            if status == "OPEN" and evaluate:
                choices = book.choices(db, order_id, order, book.orders(db), now)
                if not choices:
                    reason = "NO_COUNTERPARTY"
                elif not order["order"].get("autoMatch"):
                    reason = "APPROVAL_REQUIRED"
        return dict(status=status, reason=reason, partiallyFilled=bool(order["fills"]),
                    expiresAt=order["order"]["expiry"], lastChecked=now if evaluate else None,
                    remaining=f"{remaining} {order['order']['asset']} lots")

    @app.post("/agent/order-monitor")
    def order_monitor(data: OrderRef, p=Depends(identity)):
        if data.context != "institution":
            raise HTTPException(422, "INSTITUTION_CONTEXT_REQUIRED")
        return monitor_view(order_facts(access(p), data.orderId, evaluate=False))

    @app.post("/agent/order-chat")
    def order_chat(data: OrderChatRequest, p=Depends(identity)):
        if data.context != "institution":
            raise HTTPException(422, "INSTITUTION_CONTEXT_REQUIRED")
        owner = access(p)

        def facts(request):
            return order_facts(owner, request.orderId, evaluate=True)

        def wallet(_request):
            with book.transaction() as db:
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
