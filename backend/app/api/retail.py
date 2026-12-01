import json
import time
from decimal import Decimal
from math import ceil, floor
from typing import Annotated
from pydantic import AfterValidator
from pathlib import Path
from typing import Literal
from fastapi import APIRouter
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


def positive_quantity(value: str) -> str:
    if Decimal(value) <= 0:
        raise ValueError("Quantity must be positive")
    return value


Quantity = Annotated[
    str,
    Field(pattern=r"^(0|[1-9][0-9]{0,6})(\.[0-9]{1,18})?$"),
    AfterValidator(positive_quantity),
]


class Preview(Model):
    mode: Literal["replay", "simulation"]
    side: Literal["Sell", "Buy"] = "Sell"
    amount: Quantity
    limitPrice: Annotated[str, Field(pattern=r"^\d{1,10}(\.\d{1,6})?$"), AfterValidator(positive_quantity)] | None = None
    scenario: Literal["mixed", "direct", "costly", "empty", "showcase"] = "mixed"
    sample: int = Field(default=0, ge=0, le=4)
    allowDex: bool = True
    allowFallback: bool = False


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


@router.post("/preview")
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


def replay_evidence(record):
    """Per-side USDT figures from the one measured evidence run (costs included)."""
    run = json.loads((ROOT / record["evidence"]).read_text())
    if int(run["upstreamBlock"]) != record["block"]:
        raise ValueError("REPLAY_EVIDENCE_MISMATCH")
    sides = {}
    for side in ("seller", "buyer"):
        row = run[record["field"]][side]
        dex, routed, gross, approval, fee, net = (
            int(row[k])
            for k in (
                "dexUSDT",
                "routedUSDT",
                "grossImprovementUSDT",
                "approvalUSDT",
                "serviceFeeUSDT",
                "netSavingUSDT",
            )
        )
        # Direction per side: a seller must receive at least the DEX quote, a buyer pay at most it.
        # A reversed table (routed worse than the DEX, negative gross) is no evidence of savings.
        improvement = routed - dex if side == "seller" else dex - routed
        if gross < 0 or improvement != gross or gross - approval - fee != net:
            raise ValueError("REPLAY_EVIDENCE_MISMATCH")
        sides[side] = {
            k: Decimal(v) / US
            for k, v in dict(
                dex=dex, routed=routed, gross=gross, approval=approval, net=net
            ).items()
        }
    return sides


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
        sides = replay_evidence(record)
        seller, buyer = sides["seller"]["net"], sides["buyer"]["net"]
        direct = int(evidence["participants"][1]["received"]) // WAD
        dex = int(evidence["dexWHSK"]) // WAD
        if evidence["anchor"] != record["blockHash"] or direct + dex != qty:
            raise ValueError("REPLAY_EVIDENCE_MISMATCH")
        return base | dict(
            status="Route Found",
            mode="Historical Replay",
            seller=seller,
            buyer=buyer,
            total=seller + buyer,
            evidence=dict(path=record["evidence"], field=record["field"], **sides),
            legs=[dict(label="Direct", qty=direct), dict(label="DEX", qty=dex)],
            details=dict(
                block=record["block"],
                execution="Archived fork receipt",
                historicalTx=evidence["txHash"],
                gasUsed=evidence.get("gasUsed"),
                savingsBasis=record["source"],
            ),
        )
    # MOCK tracks no allowances, so every wallet is charged its measured first approval
    # (mainnet fork, block 30,592,078). Costly: against a 1 WHSK counterorder that fixed
    # per-wallet cost exceeds the direct-match benefit.
    market = synthetic_snapshot()
    now = int(time.time())

    def entry(sell, n, owner, primary):
        rate = Decimal(79000 if sell else 84000)
        if primary and req.limitPrice is not None:
            rate = Decimal(req.limitPrice) * US
        order = Order(
            maker="0x" + owner * 40,
            tokenIn=WHSK if sell else USDT,
            tokenOut=USDT if sell else WHSK,
            kind="EXACT_IN" if sell else "EXACT_OUT",
            fixedAmount=str(int(n * WAD)),
            limitAmount=str(ceil(rate * n) if sell else floor(rate * n)),
            nonce="1",
            expiry=str(now + 60),
            timing="IMMEDIATE" if primary else "LIMIT",
            allowPartial=not primary,
            allowDex=req.allowDex,
            allowFallback=req.allowFallback,
            priority="SPEED" if req.allowFallback else "SAVINGS",
            maxCost=str(US),
            minSaving="0",
        )
        return Entry(owner, order, int(n * WAD), int(primary))

    if floor(qty * 79000) == 0 or (
        req.limitPrice is not None
        and not selling
        and floor(qty * Decimal(req.limitPrice) * US) == 0
    ):
        return dict(
            **base,
            mode="Retail Simulation",
            details={"execution": "Below settlement precision"},
        )
    initiator = entry(selling, qty, "a", True)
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
    if req.scenario != "empty" and floor(depth * 79000) > 0:
        opposite.append(entry(not selling, depth, "b", False))
    comparison = compare(initiator, opposite, market, now)
    result = comparison["selected"]
    details = dict(execution="Simulation", feeCharged=0, gasSponsorshipHSK=0)
    if req.scenario == "showcase":
        details.update(demoBook=req.sample + 1, counterorderWHSK=str(depth))
    if req.scenario == "costly":
        details.update(
            counterorderWHSK=str(depth),
            approvalUSDT=Decimal(first_approval_micro_usdt()) / US,
            costSource="Measured first approval, HSK mainnet fork block 30592078",
        )
    if not result or result["kind"] == "DEX_ONLY":
        return original_dex_result(base | dict(mode="Retail Simulation",details=details), comparison, reference_only=result is None)
    base["routeCosts"] = retail_route_costs(result)
    base["traderCosts"] = retail_route_costs({"savings": result["savings"][:1]})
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


def original_dex_result(base, comparison, *, reference_only):
    dex = next((c for c in comparison["candidates"] if c["kind"] == "DEX_ONLY"), None)
    if not dex:
        return base
    costs = retail_route_costs(dex)
    if not costs or not int(dex.get("gross") or 0):
        return base
    gross = Decimal(dex["gross"]) / US
    net = gross + Decimal(str(costs["total"])) * (-1 if base["side"] == "Sell" else 1)
    details = dict(base["details"])
    qty = Decimal(dex["fixedFilled"]) / WAD
    details.update(
        referenceOnly=reference_only,
        referenceNet=net,
        execution="Original DEX quote only"
        if reference_only
        else "Simulated DEX fallback",
    )
    emit(
        "ORIGINAL_ROUTE_CALCULATED",
        route="DEX_ONLY",
        quantity=str(qty),
        side=base["side"],
        gross_usdt=gross,
        cost_usdt=costs["total"],
        net_usdt=net,
        fallback_eligible=dex["eligible"],
        reason=dex["reason"],
    )
    return base | dict(
        status="Original route priced" if reference_only else "Route Found",
        total=0,
        legs=[] if reference_only else [dict(label="DEX", qty=qty)],
        referenceLegs=[dict(label="DEX", qty=qty)] if reference_only else [],
        routeCosts=costs,
        traderCosts=costs,
        details=details,
    )


class Live(Model):
    side: Literal["Sell", "Buy"]
    amount: Quantity


@router.post("/live")
async def live(request: Live):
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
    from fastapi import HTTPException
    from eth_abi.exceptions import DecodingError
    from ..quote_engine.live import pinned_quote

    try:
        async with httpx.AsyncClient(timeout=1.5) as client:
            cash, head = await pinned_quote(
                client, request.side == "Sell", int(Decimal(request.amount) * WAD)
            )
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
            block=int(head["number"], 16),
            blockHash=head["hash"],
            dexQuoteUSDT=str(Decimal(cash) / US),
            execution="Read only",
            savingsBasis="No authorized live counterorder in this demo",
        ),
    )
