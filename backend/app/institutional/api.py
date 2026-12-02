from hashlib import sha256
from ..trace import emit, optional_trace
import secrets
import time
from threading import Lock
from typing import Literal
from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import Field
from ..schemas.orders import Address, Model
from .markets import market_catalog
from .demo import DemoMarket


class Session(Model):
    signer: Address
    scenario: Literal["direct", "mixed", "costly", "showcase", "proposal"] = (
        "direct"
    )
    sample: int = Field(default=0, ge=0, le=4)
    purpose: Literal["trading", "single-order", "preview", "preorder"] = "trading"
    requireAttestation: bool = False


class Envelope(Model):
    ciphertext: str = Field(pattern=r"^[a-f0-9]+$", min_length=96, max_length=8192)


def private_api(preorders, shared_book, relay=None):
    router = APIRouter(prefix="/institutional")
    sessions = {}
    lock = Lock()

    @router.get("/execution")
    def execution_mode():
        return {
            "network": relay.network if relay else "Mock",
            "markets": market_catalog(),
        }

    @router.get("/settlement")
    def settlement(authorization: str = Header("")):
        if not relay:
            raise HTTPException(404, "NO_SETTLEMENT")
        return relay.result(authorization)

    @router.post("/sessions")
    def session(body: Session):
        if body.scenario == "proposal" and body.purpose != "preview":
            raise HTTPException(409, "PROPOSAL_PREVIEW_ONLY")
        if body.requireAttestation:
            raise HTTPException(409, "REMOTE_ATTESTATION_UNAVAILABLE")
        now = int(time.time())
        with lock:
            for key in [key for key, (m, _) in sessions.items() if m.expires <= now]:
                del sessions[key]
            if len(sessions) >= 128:
                raise HTTPException(429, "DEMO_CAPACITY")
            token = secrets.token_urlsafe(32)
            market = DemoMarket(
                body.signer, body.scenario, now, body.sample, defer_book=True
            )
            sessions[token] = (market, body.purpose)
        extra = {}
        if relay and relay.settlement and body.purpose == "trading":
            # Terms the browser-held institution key signs as its on-chain settlement mandate.
            # Counterparty keys are server-generated mocks.
            extra = dict(
                settlement=relay.settlement,
                counterparties={p: k.address for p, k in market.keys.items()},
            )
        return dict(
            **market.book.descriptor(), token=token, expires=market.expires, **extra
        )

    @router.get("/preorders")
    def standing_order(response: Response, authorization: str = Header("")):
        if not authorization.startswith("Bearer "):
            raise HTTPException(404, "ORDER_NOT_FOUND")
        token = authorization[7:]
        view = shared_book.get(preorders.id(token)) or preorders.get(token)
        if not view:
            raise HTTPException(404, "ORDER_NOT_FOUND")
        response.headers["Cache-Control"] = "no-store"
        return view

    @router.get("/orderbook")
    def orderbook(response: Response, asset: str, quoteCurrency: str):
        try:
            depth = shared_book.depth(asset, quoteCurrency)
        except ValueError:
            raise HTTPException(404, "MARKET_NOT_FOUND") from None
        response.headers["Cache-Control"] = "no-store"
        return depth

    @router.post("/preorders")
    def register_preorder(body: Envelope, authorization: str = Header("")):
        if not authorization.startswith("Bearer "):
            raise HTTPException(401, "SESSION_REQUIRED")
        token = authorization[7:]
        key = preorders.id(token)
        if existing := shared_book.get(key) or preorders.get(token):
            with optional_trace("Institutional conditional order", key):
                emit("EXISTING_ORDER_RETURNED", status=existing["status"])
            return existing
        with lock:
            session = sessions.get(token)
        if not session or session[1] != "preorder" or session[0].expires <= time.time():
            if existing := shared_book.get(key):
                return existing
            raise HTTPException(401, "PREORDER_SESSION_REQUIRED")
        with optional_trace("Institutional conditional order", key):
            emit("ORDER_RECEIVED", ciphertext_bytes=len(body.ciphertext)//2)
            try:
                intent = session[0].book.open(bytes.fromhex(body.ciphertext), int(time.time()))
            except ValueError:
                emit("ORDER_REJECTED")
                raise HTTPException(409, "PRIVATE_PREORDER_REJECTED") from None
            try:
                result = shared_book.place(key, intent)
            except ValueError as error:
                emit("ORDER_REJECTED")
                if str(error) in {"ORDER_QUANTITY_OUT_OF_RANGE", "ORDER_PRICE_OFF_TICK", "ORDER_NOTIONAL_OUT_OF_RANGE"}:
                    raise HTTPException(422, str(error)) from None
                raise HTTPException(409, "PRIVATE_PREORDER_REJECTED") from None
            with lock:
                sessions.pop(token, None)
            emit("ORDER_ACCEPTED", status=result["status"], filled=result["filledQuantity"])
            return result

    @router.post("/preorders/cancel")
    def cancel_preorder(authorization: str = Header("")):
        if not authorization.startswith("Bearer "):
            raise HTTPException(401, "SESSION_REQUIRED")
        try:
            view = shared_book.cancel(preorders.id(authorization[7:]))
        except ValueError:
            raise HTTPException(409, "ORDER_NOT_OPEN") from None
        if view is None:
            raise HTTPException(404, "ORDER_NOT_FOUND")
        return view

    @router.post("/route")
    def route(
        body: Envelope,
        authorization: str = Header(""),
        x_execution_code: str = Header(""),
    ):
        token = authorization.removeprefix("Bearer ")
        with lock:
            session = (
                sessions.get(token) if authorization.startswith("Bearer ") else None
            )
            if not session or session[0].expires <= time.time():
                raise HTTPException(401, "SESSION_EXPIRED")
            market, purpose = session
            if purpose == "preorder":
                raise HTTPException(409, "PREORDER_ENDPOINT_REQUIRED")
            if purpose != "trading":
                del sessions[token]
        with optional_trace("Institutional demo", sha256(token.encode()).hexdigest()):
            emit("ORDER_RECEIVED", evidence="Synthetic", book_mode="Private demo")
            try:
                delivery = None
                if x_execution_code:
                    if purpose != "trading" or not relay:
                        raise ValueError("EXECUTION_UNAVAILABLE")
                    delivery = relay.authorize(x_execution_code, token)
                result = market.route(
                    bytes.fromhex(body.ciphertext),
                    delivery=delivery,
                    preview=purpose == "preview",
                )
                emit(
                    "RESULT_READY",
                    status=result["status"],
                    route=result["legs"] or result.get("referenceLegs", []),
                    fill_type="+".join(leg["label"] for leg in result["legs"])
                    or "NO_FILL",
                    side=result["side"],
                    asset=result["asset"],
                    quantity=result["amount"],
                    total=result["total"],
                    currency=result["unit"],
                    evidence="Synthetic",
                    execution=result["details"]["execution"],
                )
                return result
            except ValueError:
                emit("ORDER_REJECTED")
                raise HTTPException(409, "PRIVATE_ORDER_REJECTED") from None

    return router
