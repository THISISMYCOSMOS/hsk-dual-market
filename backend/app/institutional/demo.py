"""Ephemeral pre-registered synthetic orders. Real institutional data and HTP access are not used."""

import secrets
import time
from typing import Literal
from threading import Lock
from eth_account import Account
from pydantic import model_validator
from ..trace import emit
from .markets import FX, lot_size, scale_price
from .private import Intent, PrivateOrderBook, seal, signed
from .routing import MockInstitutionalAdapter, discover, venue

UNIT = 10**6
PEERS = ("B", "C", "D", "E")
# Synthetic HKD per USD, in millionths of one HKD. No live FX feed.
SELL_FLOOR = 7_790_000
BUY_CEILING = 7_810_000
BIDS = {"B": 7_799_000, "C": 7_798_000, "D": 7_796_000, "E": 7_795_000}
ASKS = {"B": 7_801_200, "C": 7_802_400, "D": 7_805_100, "E": 7_806_000}
CAPACITY = {"B": 6000, "C": 4000, "D": 10000, "E": 10000}

PROPOSAL_PAIR = ("X", "USD")
PROPOSAL_BIDS = {"B": 99_900_000, "C": 99_800_000, "D": 99_600_000, "E": 99_500_000}
PROPOSAL_ASKS = {"B": 100_100_000, "C": 100_200_000, "D": 100_400_000, "E": 100_500_000}


class ProposalIntent(Intent):
    asset: Literal["X"]
    quoteCurrency: Literal["USD"]
    delivery: Literal["Mock"] = "Mock"
    timing: None = None

    @model_validator(mode="after")
    def permissions(self):
        if (len(set(self.peers)) != len(self.peers) or self.maker in self.peers
                or self.qty > 10_000_000 or self.price > 10**10):
            raise ValueError("INVALID_PROPOSAL_ORDER")
        return self


class ProposalBook(PrivateOrderBook):
    intent_model = ProposalIntent


def route_name(plan):
    return " + ".join(leg.peer for leg in plan.legs)


def proposal_comparison(plan, baseline, choices, side):
    rows = [plan]
    mixed = next((candidate for candidate in choices if candidate != plan and
                  {venue(leg.peer) for leg in candidate.legs} == {"Institution", "Market Maker"}), None)
    if mixed is not None:
        rows.append(mixed)
    rows.extend(candidate for candidate in choices if candidate != plan and len(candidate.legs) == 1
                and venue(candidate.legs[0].peer) == "Market Maker")
    sign = 1 if side == "Sell" else -1
    return dict(
        rows=[dict(route=route_name(row), gross=row.gross / UNIT, costs=row.costs / UNIT,
                   net=row.net / UNIT, selected=row == plan, difference=sign * (plan.net - row.net) / UNIT)
              for row in rows],
        baseline=route_name(baseline) if baseline else None,
        extraVsBaseline=sign * (plan.net - baseline.net) / UNIT if baseline else None,
        note="Virtual quotes, before costs. Not real institutional results.",
    )


def intent(
    scope, maker, side, qty, price, expiry, asset="USD", quoteCurrency="HKD", **kwargs
):
    model = ProposalIntent if asset == PROPOSAL_PAIR[0] else Intent
    return model(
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
        book = ProposalBook if scenario == "proposal" else PrivateOrderBook
        self.book = book(
            {"A": owner, **{p: k.address for p, k in self.keys.items()}}
        )
        self.lock = Lock()
        self.expires = now + 600
        self.scenario = scenario
        self.costs = {
            p: {
                "settlement": 100_000 if p in "BC" else 50_000,
                "network": 30_000,
                "service": 20_000,
            }
            for p in PEERS
        }
        if scenario == "proposal":
            self.costs = {peer: dict.fromkeys(cost, 0) for peer, cost in self.costs.items()}
        if scenario == "costly":
            for p in "BC":
                self.costs[p]["settlement"] += 30 * UNIT
        self.price_bps = price_bps
        self.sample = sample
        self.pair = None
        self.adapter = MockInstitutionalAdapter()
        if not defer_book:
            self.seed_pair(*(PROPOSAL_PAIR if scenario == "proposal" else ("USD", "HKD")), now)

    def seed_pair(self, asset, currency, now):
        if self.scenario == "proposal" and (asset, currency) != PROPOSAL_PAIR:
            raise ValueError("SCENARIO_PAIR_MISMATCH")
        self.pair = (asset, currency)
        for components in self.costs.values():
            for field, amount in components.items():
                components[field] = int(amount * FX[currency] / FX["HKD"])
        scenario, sample = self.scenario, self.sample
        capacity = dict(CAPACITY)
        if scenario == "showcase":
            capacity["B"] = (6000, 4500, 7500, 5500, 10000)[sample]
        for p in PEERS:
            if scenario in ("showcase", "mixed") and p == "C":
                continue
            for side in ("Buy", "Sell"):
                self.book.register(self.offer(p, capacity[p], side), now)

    def offer(self, peer, qty, side):
        if self.scenario == "proposal":
            price = (PROPOSAL_BIDS if side == "Buy" else PROPOSAL_ASKS)[peer]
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
        )
        return seal(signed(order, self.keys[peer]), self.book.descriptor()["publicKey"])

    def route(
        self,
        envelope,
        now=None,
        delivery=None,
        *,
        preview=False,
        preorder=False,
    ):
        clock = time.time if now is None else lambda: now
        now = int(clock())
        with self.lock:
            if len(self.book.sealed) >= 40:
                raise ValueError("SESSION_FULL")
            emit("ENVELOPE_RECEIVED", ciphertext_bytes=len(envelope), book_mode="Private demo")
            taker = self.book.open(envelope, now)
            if self.scenario == "proposal" and (preorder or delivery):
                raise ValueError("PROPOSAL_PREVIEW_ONLY")
            emit("INTENT_PARSED", signature_verified=True)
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
            size = 1 if self.scenario == "proposal" else lot_size(taker.asset)
            if not preview:
                self.book.register(envelope, now)
            start = time.perf_counter()
            choices = [] if self.scenario == "proposal" else None
            plan, base = discover(
                self.book,
                taker,
                self.costs,
                now, record=choices,
            )
            elapsed = round((time.perf_counter() - start) * 1000, 2)
            snapshot = (dict(self.book.remaining), set(self.adapter.accepted))
            # The institution's own mandate signature travels inside the sealed order.
            approval = dict(
                institution=self.book.signers["A"],
                signature=self.book.authorizations.get(taker.id),
            )
            if plan and not preview:
                if delivery:
                    # Reject out-of-scope delivery before any book quantity is consumed.
                    delivery.check(taker, keys=self.keys, approval=approval)
                self.adapter.accept(taker, plan, self.book, int(clock()))
            if not preview:
                self.last_plan = plan
            selected = {l.peer for l in plan.legs} if plan else set()
            emit("OPTIMAL_ROUTE_SELECTED" if plan else "ROUTE_REJECTED",
                 counterparties=len(selected), venues=[venue(l.peer) for l in plan.legs] if plan else [],
                 adapter=type(self.adapter).__name__, evidence="synthetic")
            saving = None
            if plan and base:
                saving = (
                    plan.net - base.net if taker.side == "Sell" else base.net - plan.net
                )
            summary = dict(
                status="Route Found" if plan else "No Better Route",
                mode="Private demo",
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
            if plan and choices is not None:
                summary["routeComparison"] = proposal_comparison(plan, base, choices, taker.side)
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
                try:
                    delivery.start(taker, plan, self.keys, summary, approval)
                except Exception:
                    # No settlement was queued: give the consumed quantities back.
                    self.book.remaining.clear()
                    self.book.remaining.update(snapshot[0])
                    self.adapter.accepted.clear()
                    self.adapter.accepted.update(snapshot[1])
                    raise
                return summary | dict(
                    status="Submitting", total=None, seller=None, buyer=None
                )
            return summary
