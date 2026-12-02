import json
import time
from decimal import Decimal
from fractions import Fraction
from math import ceil, floor
from typing import Annotated
from pydantic import AfterValidator
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, HTTPException, Response
from pydantic import Field
from ..schemas.orders import Model, Order, WHSK, USDT
from ..trace import emit, optional_trace
from ..optimizer.search import Entry, compare
from ..quote_engine.market import synthetic_snapshot
from ..economics.measured import first_approval_micro_usdt

ROOT = Path(__file__).resolve().parents[3]
WAD = 10**18
US = 10**6
router = APIRouter(prefix="/retail")
demo_router = APIRouter(prefix="/retail")


def positive_quantity(value: str) -> str:
    if Decimal(value) <= 0:
        raise ValueError("Quantity must be positive")
    return value


Quantity = Annotated[
    str,
    Field(pattern=r"^(0|[1-9][0-9]{0,6})(\.[0-9]{1,18})?$"),
    AfterValidator(positive_quantity),
]
UnitPrice = Annotated[
    str,
    Field(pattern=r"^\d{1,10}(\.\d{1,18})?$"),
    AfterValidator(positive_quantity),
]


class Preview(Model):
    mode: Literal["replay", "simulation"]
    side: Literal["Sell", "Buy"] = "Sell"
    amount: Quantity
    limitPrice: UnitPrice | None = None
    scenario: Literal["mixed", "direct", "costly", "empty", "showcase"] = "mixed"
    sample: int = Field(default=0, ge=0, le=4)
    allowDex: bool = True
    # MOCK tracks no allowances: False charges the wallet's first approval, True states a reused one.
    allowanceApproved: bool = False


def retail_route_costs(selected):
    # Older stored comparisons may predate the itemized cost record.
    rows = [row.get("costs") for row in selected.get("savings", [])]
    fields = (
        "service",
        "settlement",
        "verification",
        "l1",
        "l2",
        "approval",
        "margin",
        "other",
        "dex_lower",
    )
    if not rows or any(not row or not all(k in row for k in fields) for row in rows):
        return None
    amounts = {k: sum(int(row[k]) for row in rows) for k in fields}
    return dict(
        service=amounts["service"] / US,
        settlement=(amounts["settlement"] + amounts["verification"]) / US,
        network=(amounts["l1"] + amounts["l2"]) / US,
        approval=amounts["approval"] / US,
        buffer=amounts["margin"] / US,
        other=amounts["other"] / US,
        total=(sum(amounts.values()) - amounts["dex_lower"]) / US,
        benchmark=amounts["dex_lower"] / US,
    )


def retail_limit(quantity, price, selling):
    cash = Fraction(quantity) * Fraction(price) * US
    return ceil(cash) if selling else floor(cash)


def retail_quote_net(selling, gross, costs):
    cash = Decimal(gross) / US
    cost = Decimal(str(costs["total"]))
    return cash - cost if selling else cash + cost


@demo_router.post("/preview")
def preview(req: Preview):
    with optional_trace(
        "Retail Simulation" if req.mode == "simulation" else "Historical Replay", None
    ):
        emit(
            "ORDER_RECEIVED",
            side=req.side,
            amount=req.amount,
            limit_price=req.limitPrice,
        )
        try:
            result = price_order(req)
        except Exception:
            emit("ORDER_FAILED")
            raise
        emit(
            "RESULT_READY",
            status=result["status"],
            total_usdt=result["total"],
            route=result["legs"] or result.get("referenceLegs", []),
            execution=result["details"]["execution"],
            fill_type="+".join(l["label"] for l in result["legs"]) or "NO_FILL",
            side=req.side, quantity=req.amount, asset="WHSK",
        )
        return result


def replay_directions(evidence):
    """Per-side direction of the archived fill against its own DEX benchmark.

    The seller (first participant) must have received at least the benchmark USDT, the buyer
    (second) paid at most it. A table with a side reversed is no evidence of savings."""
    seller, buyer = evidence["participants"][:2]
    gains = (
        int(seller["received"]) - int(seller["benchmarkUSDT"]),
        int(buyer["benchmarkUSDT"]) - int(buyer["spent"]),
    )
    if min(gains) < 0:
        raise ValueError("REPLAY_EVIDENCE_MISMATCH")


def price_order(req: Preview):
    qty = Decimal(req.amount)
    selling = req.side == "Sell"
    base = dict(
        status="No Better Route",
        amount=qty,
        side=req.side,
        asset="WHSK",
        unit="USDT",
        total=None,
        seller=None,
        buyer=None,
        legs=[],
    )
    if req.mode == "replay":
        if not selling or qty != 1000 or not req.allowDex or req.scenario != "mixed":
            return dict(
                **base,
                mode="Historical Replay",
                details={"execution": "No matching archived order"},
            )
        evidence = json.loads(
            (ROOT / "docs/agents/agent-d/browser-fork.json").read_text()
        )
        record = json.loads((ROOT / "backend/fixtures/retail-replay.json").read_text())
        seller, buyer = map(
            Decimal, (record["sellerReported"], record["buyerReported"])
        )
        direct = int(evidence["participants"][1]["received"]) // WAD
        dex = int(evidence["dexWHSK"]) // WAD
        if evidence["anchor"] != record["blockHash"] or direct + dex != qty:
            raise ValueError("REPLAY_EVIDENCE_MISMATCH")
        replay_directions(evidence)
        return base | dict(
            status="Archived result",
            mode="Historical Replay",
            seller=seller,
            buyer=buyer,
            total=seller + buyer,
            legs=[dict(label="Direct", qty=direct), dict(label="DEX", qty=dex)],
            details=dict(
                block=record["block"],
                execution="Archived fork receipt",
                historicalTx=evidence["txHash"],
                gasUsed=evidence.get("gasUsed"),
                savingsBasis=record["source"],
            ),
        )
    market = synthetic_snapshot(first_approval=not req.allowanceApproved)
    now = int(time.time())

    def entry(sell, n, owner, primary, limit):
        fixed = int(Fraction(n) * WAD)
        order = Order(
            maker="0x" + owner * 40,
            tokenIn=WHSK if sell else USDT,
            tokenOut=USDT if sell else WHSK,
            kind="EXACT_IN" if sell else "EXACT_OUT",
            fixedAmount=str(fixed),
            limitAmount=str(limit),
            nonce="1",
            expiry=str(now + 60),
            timing="IMMEDIATE" if primary else "LIMIT",
            allowPartial=not primary,
            allowDex=req.allowDex,
            allowFallback=False,
            priority="SAVINGS",
            maxCost=str(US),
            # The simulated trader accepts a service fee up to the cost cap; a real order signs its own.
            maxServiceFee=str(US),
            minSaving="0",
        )
        return Entry(owner, order, fixed, int(primary))

    limit = retail_limit(
        qty, req.limitPrice or ("0.079" if selling else "0.084"), selling
    )
    if limit == 0:
        return dict(
            **base,
            mode="Retail Simulation",
            details={"execution": "Below settlement precision"},
        )
    initiator = entry(selling, qty, "a", True, limit)
    # Costly: a 1 WHSK counterorder saves less than the measured first approval costs.
    depth = (
        qty
        if req.scenario == "direct"
        else Decimal(1)
        if req.scenario == "costly"
        else Decimal(600)
    )
    if req.scenario == "showcase":
        # Size the synthetic counterorder only. The regular optimizer selects the route.
        share = (60, 45, 75, 55, 100)[req.sample]
        depth = Decimal(int(qty * WAD) * share // 100) / WAD
    opposite = []
    opposite_limit = retail_limit(depth, "0.084" if selling else "0.079", not selling)
    if req.scenario != "empty" and opposite_limit > 0:
        opposite.append(entry(not selling, depth, "b", False, opposite_limit))
    comparison = compare(initiator, opposite, market, now)
    result = comparison["selected"]
    details = dict(execution="Simulation", feeCharged=0, gasSponsorshipHSK=0,
                   costSource="Measured: HSK mainnet fork block 30592078")
    if req.scenario == "showcase":
        details.update(demoBook=req.sample + 1, counterorderWHSK=str(depth))
    if req.scenario == "costly":
        details.update(
            counterorderWHSK=str(depth),
            approvalUSDT=Decimal(first_approval_micro_usdt()) / US,
            costSource="Measured first approval, HSK mainnet fork block 30592078",
        )
    if not result:
        return original_dex_result(base | dict(mode="Retail Simulation",details=details), comparison)
    base["routeCosts"] = retail_route_costs(result)
    if base["routeCosts"] is not None:
        details["feeCharged"] = base["routeCosts"]["service"]
    base["traderCosts"] = retail_route_costs({"savings": result["savings"][:1]})
    if base["traderCosts"] is not None:
        details["referenceNet"] = retail_quote_net(
            selling, result["savings"][0]["gross"], base["traderCosts"]
        )
    dex = Decimal(result["dexFixed"]) / WAD
    legs = [
        dict(label=label, qty=n)
        for label, n in [("Direct", qty - dex), ("DEX", dex)]
        if n
    ]
    a, b = [Decimal(row["conservativeSaving"]) / US for row in result["savings"]]
    return base | dict(
        status="Route Found",
        mode="Retail Simulation",
        total=a + b,
        seller=a if selling else b,
        buyer=b if selling else a,
        legs=legs,
        details=details,
    )


def original_dex_result(base, comparison):
    dex = next((c for c in comparison["candidates"] if c["kind"] == "DEX_ONLY"), None)
    if not dex:
        return base
    costs = retail_route_costs(dex)
    if not costs or not int(dex.get("gross") or 0):
        return base
    gross = Decimal(dex["gross"]) / US
    net = retail_quote_net(base["side"] == "Sell", dex["gross"], costs)
    details = dict(base["details"])
    qty = Decimal(dex["fixedFilled"]) / WAD
    details.update(
        referenceOnly=True,
        referenceNet=net,
        execution="Original DEX quote only",
    )
    emit(
        "ORIGINAL_ROUTE_CALCULATED",
        route="DEX_ONLY",
        quantity=str(qty),
        side=base["side"],
        gross_usdt=gross,
        cost_usdt=costs["total"],
        net_usdt=net,
        reason=dex["reason"],
    )
    return base | dict(
        status="Original route priced",
        total=0,
        legs=[],
        referenceLegs=[dict(label="DEX", qty=qty)],
        routeCosts=costs,
        traderCosts=costs,
        details=details,
    )


class Live(Model):
    side: Literal["Sell", "Buy"]
    amount: Quantity


@router.post("/live")
async def live(request: Live, response: Response):
    response.headers["Cache-Control"] = "no-store"
    with optional_trace("Mainnet read-only quote", None):
        emit("ORDER_RECEIVED", side=request.side, amount=request.amount)
        try:
            result = await live_quote(request)
        except Exception:
            emit("QUOTE_FAILED")
            raise
        emit(
            "QUOTE_RECEIVED",
            block=result["details"]["block"],
            dex_quote_usdt=result["details"]["dexQuoteUSDT"],
        )
        return result


async def live_quote(request: Live):
    import httpx
    from eth_abi.exceptions import DecodingError
    from ..quote_engine.live import pinned_quote

    try:
        async with httpx.AsyncClient(timeout=1.5) as client:
            cash, head = await pinned_quote(
                client, request.side == "Sell", int(Fraction(request.amount) * WAD)
            )
            block = int(head["number"], 16)
    except (
        TimeoutError,
        httpx.HTTPError,
        DecodingError,
        ValueError,
        KeyError,
        TypeError,
    ) as exc:
        raise HTTPException(503, "LIVE_QUOTE_UNAVAILABLE") from exc
    return dict(
        status="No Better Route",
        mode="Mainnet Quote",
        side=request.side,
        amount=Decimal(request.amount),
        asset="WHSK",
        unit="USDT",
        legs=[], referenceLegs=[dict(label="DEX", qty=Decimal(request.amount))],
        total=0,
        seller=None,
        buyer=None,
        details=dict(
            referenceOnly=True, referenceNet=Decimal(cash)/US,
            block=block,
            blockHash=head["hash"],
            dexQuoteUSDT=str(Decimal(cash) / US),
            execution="Read only",
            savingsBasis="No authorized live counterorder in this demo",
        ),
    )
