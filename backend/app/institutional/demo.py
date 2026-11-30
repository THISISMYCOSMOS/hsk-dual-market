"""Ephemeral synthetic RFQ venues. Real institutional data and HTP access are not used."""

import secrets
import time
from threading import Lock
from eth_account import Account
from ..trace import emit
from .private import commitment
from .markets import FX, lot_size, scale_price
from .private import Intent, SimulatedTEE, seal, signed
from .routing import MockInstitutionalAdapter, discover, venue

UNIT = 10**6
PEERS = ("B", "C", "D", "E")
# Synthetic HKD per USD, in millionths of one HKD. No live FX feed.
SELL_FLOOR = 7_790_000
BUY_CEILING = 7_810_000
BIDS = {"B": 7_799_000, "C": 7_798_000, "D": 7_796_000, "E": 7_795_000}
ASKS = {"B": 7_801_200, "C": 7_802_400, "D": 7_805_100, "E": 7_806_000}
CAPACITY = {"B": 6000, "C": 4000, "D": 10000, "E": 10000}
# Proposal 3-3: A sells 10,000 of asset X against virtual firm quotes, in micro-USD per unit.
# "proposal-residual" is image 06: 8,000 direct, the 2,000 residual by one RFQ to D and E.
PROPOSAL_SCENARIOS = ("proposal", "proposal-residual")
PROPOSAL_PAIR = ("X", "USD")
PROPOSAL_BIDS = {"B": 99_900_000, "C": 99_800_000, "D": 99_600_000, "E": 99_500_000}
PROPOSAL_ASKS = {"B": 100_100_000, "C": 100_200_000, "D": 100_400_000, "E": 100_500_000}
PROPOSAL_FLOOR = 99_500_000
PROPOSAL_CEILING = 100_500_000
PROPOSAL_NOTE = "Virtual quotes, before costs. Not real institutional results."


def limit_price(scenario, side):
    if scenario in PROPOSAL_SCENARIOS:
        return PROPOSAL_CEILING if side == "Buy" else PROPOSAL_FLOOR
    return BUY_CEILING if side == "Buy" else SELL_FLOOR


def scenario_pair(scenario):
    return PROPOSAL_PAIR if scenario in PROPOSAL_SCENARIOS else ("USD", "HKD")


def route_label(legs):
    return " + ".join(leg.peer for leg in legs)


def comparison(plan, choices, side):
    """Selected route against the best mixed route and each full-size market-maker quote."""
    mixed = next(
        (
            p
            for p in choices
            if p != plan and {venue(l.peer) for l in p.legs} == {"Institution", "Market Maker"}
        ),
        None,
    )
    singles = [
        p for p in choices if len(p.legs) == 1 and venue(p.legs[0].peer) == "Market Maker"
    ]
    rows = []
    for p in [plan, mixed, *singles]:
        if p is None or any(r["route"] == route_label(p.legs) for r in rows):
            continue
        rows.append(
            dict(
                route=route_label(p.legs),
                venues=[venue(l.peer) for l in p.legs],
                gross=p.gross / UNIT,
                costs=p.costs / UNIT,
                net=p.net / UNIT,
                selected=p is plan,
            )
        )
    best = rows[0]["net"]
    for row in rows:
        row["difference"] = round(best - row["net"] if side == "Sell" else row["net"] - best, 6)
    return rows


def intent(
    scope, maker, side, qty, price, expiry, asset="USD", quoteCurrency="HKD", **kwargs
):
    return Intent(
        scope=scope,
        id=secrets.token_hex(16),
        nonce=secrets.token_hex(16),
        salt=secrets.token_hex(32),
        maker=maker,
        asset=asset,
        quoteCurrency=quoteCurrency,
        side=side,
        qty=qty,
        price=price,
        expiry=expiry,
        **kwargs,
    )


class DemoMarket:
    def __init__(
        self, owner, scenario, now, sample=0, *, defer_book=False, price_bps=0
    ):
        self.keys = {p: Account.create() for p in PEERS}
        self.book = SimulatedTEE(
            {"A": owner, **{p: k.address for p, k in self.keys.items()}}
        )
        self.lock = Lock()
        self.expires = now + 600
        self.scenario = scenario
        self.rfq_capacity = {
            (p, side): CAPACITY[p]
            if scenario in ("rfq", "proposal-residual") and p in "DE"
            else 0
            for p in PEERS
            for side in ("Buy", "Sell")
        }
        proposal = scenario in PROPOSAL_SCENARIOS
        # The proposal compares routes before costs (image 05), so its synthetic costs are zero.
        self.costs = {
            p: {
                "settlement": 0 if proposal else 100_000 if p in "BC" else 50_000,
                "network": 0 if proposal else 30_000,
                "service": 0 if proposal else 20_000,
            }
            for p in PEERS
        }
        if scenario == "costly":
            for p in "BC":
                self.costs[p]["settlement"] += 30 * UNIT
        self.price_bps = price_bps
        self.sample = sample
        self.pair = None
        self.adapter = MockInstitutionalAdapter(self.respond)
        if not defer_book:
            self.seed_pair(*scenario_pair(scenario), now)

    def seed_pair(self, asset, currency, now):
        scenario, sample = self.scenario, self.sample
        if scenario in PROPOSAL_SCENARIOS and (asset, currency) != PROPOSAL_PAIR:
            raise ValueError("SCENARIO_PAIR_MISMATCH")
        self.pair = (asset, currency)
        for components in self.costs.values():
            for field, amount in components.items():
                components[field] = int(amount * FX[currency] / FX["HKD"])
        capacity = dict(CAPACITY)
        if scenario == "showcase":
            capacity["B"] = (6000, 4500, 7500, 5500, 10000)[sample]
        if scenario == "proposal-residual":
            capacity["C"] = 2000
        for p in PEERS:
            if scenario in ("showcase", "mixed", "rfq", "no-response") and p == "C":
                continue
            if scenario in ("rfq", "no-response", "proposal-residual") and p in "DE":
                continue
            for side in ("Buy", "Sell"):
                self.book.register(self.offer(p, capacity[p], side), now)

    def offer(self, peer, qty, side):
        if self.scenario in PROPOSAL_SCENARIOS:
            fixed = (PROPOSAL_BIDS if side == "Buy" else PROPOSAL_ASKS)[peer]
            price = fixed * (10000 + self.price_bps) // 10000
        else:
            tick = (BIDS if side == "Buy" else ASKS)[peer]
            price = scale_price(tick * (10000 + self.price_bps) // 10000, *self.pair)
        order = intent(
            self.book.scope,
            peer,
            side,
            qty,
            price,
            self.expires,
            asset=self.pair[0],
            quoteCurrency=self.pair[1],
            peers=["A"],
            routes=["Institution"],
            rfq=[],
        )
        return seal(signed(order, self.keys[peer]), self.book.descriptor()["publicKey"])

    def respond(self, peer, request):
        if self.scenario == "no-response" or peer not in "DE":
            return None
        side = "Buy" if request.side == "Sell" else "Sell"
        qty = min(request.quantity, self.rfq_capacity[peer, side])
        if not qty:
            return None
        self.rfq_capacity[peer, side] -= qty
        return self.offer(peer, qty, side)

    def route(
        self,
        envelope,
        now=None,
        delivery=None,
        *,
        preview=False,
        preorder=False,
        allow_rfq=True,
    ):
        clock = time.time if now is None else lambda: now
        now = int(clock())
        with self.lock:
            if len(self.book.sealed) >= 40:
                raise ValueError("SESSION_FULL")
            emit("ENVELOPE_RECEIVED", ciphertext_bytes=len(envelope), tee="Simulated", attested=False)
            taker = self.book.open(envelope, now)
            emit("INTENT_PARSED", commitment=commitment(taker).hex(), signature_verified=True)
            if (taker.timing == "LIMIT") != preorder:
                raise ValueError("WRONG_ORDER_TIMING")
            if taker.maker != "A" or (not preorder and taker.expiry > self.expires) or now >= self.expires:
                raise ValueError("PRIVATE_ORDER_REJECTED")
            if taker.delivery != ("Mock" if delivery is None else delivery.network):
                raise ValueError("EXECUTION_AUTHORITY_REQUIRED")
            if preview and delivery:
                raise ValueError("PREVIEW_ONLY")
            if self.pair is None:
                self.seed_pair(taker.asset, taker.quoteCurrency, now)
            if self.pair != (taker.asset, taker.quoteCurrency):
                raise ValueError("SESSION_PAIR_MISMATCH")
            size = lot_size(taker.asset)
            if not preview:
                self.book.register(envelope, now)
            start = time.perf_counter()
            choices = []
            plan, base = discover(
                self.book,
                taker,
                self.adapter,
                self.costs,
                now,
                allow_rfq=allow_rfq and not preview,
                record=choices,
            )
            elapsed = round((time.perf_counter() - start) * 1000, 2)
            if plan and not preview:
                self.adapter.accept(taker, plan, self.book, int(clock()))
            if not preview:
                self.last_plan = plan
            disclosed = self.adapter.disclosures.get(taker.id, [])
            selected = {l.peer for l in plan.legs} if plan else set()
            emit("OPTIMAL_ROUTE_SELECTED" if plan else "ROUTE_REJECTED",
                 counterparties=len(selected), venues=[venue(l.peer) for l in plan.legs] if plan else [],
                 rfq_requests=len(disclosed), disclosed_recipients=len({p for p,_ in disclosed}),
                 adapter=type(self.adapter).__name__, evidence="synthetic")
            saving = None
            if plan and base:
                saving = (
                    plan.net - base.net if taker.side == "Sell" else base.net - plan.net
                )
            summary = dict(
                status="Route Found" if plan else "No Better Route",
                mode="Simulated TEE",
                side=taker.side,
                asset=taker.asset,
                amount=float(taker.qty * size),
                unit=taker.quoteCurrency,
                seller=saving / UNIT
                if saving is not None and taker.side == "Sell"
                else None,
                buyer=saving / UNIT
                if saving is not None and taker.side == "Buy"
                else None,
                total=saving / UNIT if saving is not None else None,
                legs=[
                    dict(label=venue(l.peer), qty=float(l.qty * size))
                    for l in plan.legs
                ]
                if plan
                else [],
                details=dict(
                    attested=False,
                    execution="Indicative quote"
                    if preview
                    else "Mock quote accepted"
                    if plan
                    else "Unfilled",
                    settlement="No on-chain submission",
                    quoteCost=plan.costs / UNIT if plan else None,
                    net=plan.net / UNIT if plan else None,
                    baseline=base.net / UNIT if base else None,
                    rfqs=len(disclosed),
                    unfilledRecipients=sum(p not in selected for p, _ in disclosed),
                    rfqVolume=float(sum(q for _, q in disclosed) * size),
                    searchMs=elapsed,
                ),
            )
            if plan:
                summary["routeCosts"] = {
                    k: sum(self.costs[leg.peer][k] for leg in plan.legs) / UNIT
                    for k in ("service", "settlement", "network")
                } | {
                    "total": plan.costs / UNIT,
                    "benchmark": base.costs / UNIT if base else None,
                }
                rows = comparison(plan, choices, taker.side)
                direct = sum(l.qty for l in plan.legs if venue(l.peer) == "Institution")
                requested = sum(q for _, q in disclosed[:1])
                summary["routeComparison"] = dict(
                    rows=rows,
                    baseline=route_label(base.legs) if base else None,
                    extraVsBaseline=saving / UNIT if saving is not None else None,
                    directQty=float(direct * size),
                    marketMakerQty=float((taker.qty - direct) * size),
                    # One RFQ carries the same residual to each recipient; count the volume once.
                    externalRequestQty=float(requested * size),
                    externalRequestReductionPct=round(100 * (taker.qty - requested) / taker.qty)
                    if disclosed
                    else None,
                    note=PROPOSAL_NOTE
                    if self.scenario in PROPOSAL_SCENARIOS
                    else "Synthetic quotes after synthetic costs.",
                )
                emit(
                    "ROUTE_COMPARISON",
                    currency=taker.quoteCurrency,
                    routes=[{k: r[k] for k in ("route", "net", "selected")} for r in rows],
                    extra_vs_baseline=summary["routeComparison"]["extraVsBaseline"],
                    baseline=summary["routeComparison"]["baseline"],
                    direct_qty=summary["routeComparison"]["directQty"],
                    external_request_qty=summary["routeComparison"]["externalRequestQty"],
                    evidence="synthetic",
                )
            if not plan and base and not preorder and delivery is None:
                summary.update(
                    status="Original route priced",
                    total=0,
                    referenceLegs=[
                        dict(label="Market Maker", qty=float(taker.qty * size))
                    ],
                )
                summary["details"].update(
                    referenceOnly=True,
                    referenceNet=base.net / UNIT,
                    execution="Original market-maker quote only",
                )
                emit(
                    "ORIGINAL_ROUTE_CALCULATED",
                    route="Market Maker",
                    currency=taker.quoteCurrency,
                    net=base.net / UNIT,
                    cost=base.costs / UNIT,
                    executed=False,
                )
            if self.scenario == "showcase":
                summary["details"]["demoBook"] = self.sample + 1
            if plan and delivery:
                # The institution's own mandate signature travels inside the sealed order.
                approval = dict(
                    institution=self.book.signers["A"],
                    signature=self.book.authorizations.get(taker.id),
                )
                delivery.start(taker, plan, self.keys, summary, approval)
                return summary | dict(
                    status="Submitting", total=None, seller=None, buyer=None
                )
            return summary
