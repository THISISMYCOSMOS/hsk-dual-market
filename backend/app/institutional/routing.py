"""Exact full-fill search over the four approved demo venues; all money in micro-units of the quote currency."""

from dataclasses import dataclass
from itertools import combinations
from ..trace import emit


def venue(peer):
    return "Market Maker" if peer in ("D", "E") else "Institution"


@dataclass(frozen=True)
class Leg:
    order: str
    peer: str
    qty: int
    cash: int


@dataclass(frozen=True)
class Plan:
    legs: tuple[Leg, ...]
    gross: int
    costs: int
    net: int


def eligible(taker, offer, now, *, reference=False):
    return (
        offer.maker in taker.peers
        and taker.maker in offer.peers
        and venue(offer.maker) in taker.routes
        and venue(taker.maker) in offer.routes
        and offer.asset == taker.asset
        and offer.quoteCurrency == taker.quoteCurrency
        and offer.side != taker.side
        and min(offer.expiry, taker.expiry) > now
        and (
            reference
            or (
                offer.price >= taker.price
                if taker.side == "Sell"
                else offer.price <= taker.price
            )
        )
    )


def plans(taker, offers, remaining, costs, now):
    rows = [o for o in offers if eligible(taker, o, now) and remaining[o.id] > 0]
    sell = taker.side == "Sell"
    rows.sort(key=lambda o: (-o.price if sell else o.price, o.maker, o.id))
    candidates = []
    for n in range(1, len(rows) + 1):
        for subset in combinations(rows, n):
            need = taker.qty
            legs = []
            for o in subset:
                qty = min(need, remaining[o.id])
                if qty:
                    legs.append(Leg(o.id, o.maker, qty, qty * o.price))
                    need -= qty
            if need or len(legs) != n:
                continue
            gross = sum(l.cash for l in legs)
            cost = sum(sum(costs[l.peer].values()) for l in legs)
            net = gross - cost if sell else gross + cost
            if (
                net >= taker.qty * taker.price
                if sell
                else net <= taker.qty * taker.price
            ):
                candidates.append(Plan(tuple(legs), gross, cost, net))
    return sorted(
        candidates,
        key=lambda p: (
            -p.net if sell else p.net,
            len(p.legs),
            tuple(l.peer for l in p.legs),
        ),
    )


@dataclass(frozen=True)
class RFQ:
    asset: str
    side: str
    quantity: int


class MockInstitutionalAdapter:
    """Parallel, one-shot simulated RFQ. Both recipients receive the same residual."""

    def __init__(self, respond):
        self.respond = respond
        self.disclosures = {}
        self.accepted = set()

    def request(self, taker, residual, recipients):
        from concurrent.futures import ThreadPoolExecutor

        if (
            len(recipients) > 2
            or len(set(recipients)) != len(recipients)
            or not set(recipients) <= set(taker.rfq)
            or any(venue(p) not in taker.routes for p in recipients)
        ):
            raise ValueError("RFQ_PERMISSION")
        if taker.id in self.disclosures:
            raise ValueError("RFQ_ALREADY_SENT")
        if not 0 < residual <= taker.qty:
            raise ValueError("INVALID_RESIDUAL")
        self.disclosures[taker.id] = [(p, residual) for p in recipients]
        request = RFQ(f"{taker.asset}/{taker.quoteCurrency}", taker.side, residual)
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = [pool.submit(self.respond, p, request) for p in recipients]
            return [response for f in replies if (response := f.result()) is not None]

    def accept(self, taker, plan, book, now):
        if taker.id in self.accepted or not book.remaining[taker.id]:
            raise ValueError("ORDER_ALREADY_USED")
        current = book.open(book.sealed[taker.id], now)
        if current != taker or not plan or sum(l.qty for l in plan.legs) != taker.qty:
            raise ValueError("INVALID_PLAN")
        for leg in plan.legs:
            offer = book.open(book.sealed[leg.order], now)
            if (
                not eligible(taker, offer, now)
                or book.remaining[leg.order] < leg.qty
                or leg.qty <= 0
                or leg.cash != leg.qty * offer.price
                or leg.peer != offer.maker
            ):
                raise ValueError("QUOTE_CHANGED")
        if len({l.order for l in plan.legs}) != len(plan.legs):
            raise ValueError("DUPLICATE_LEG")
        for leg in plan.legs:
            book.remaining[leg.order] -= leg.qty
        book.remaining[taker.id] = 0
        self.accepted.add(taker.id)


def discover(book, taker, adapter, costs, now, *, allow_rfq=True, record=None):
    offers = [o for o in book.offers(now) if eligible(taker, o, now)]
    emit(
        "MARKET_DATA_RECEIVED",
        institutions=sum(venue(o.maker) == "Institution" for o in offers),
        market_makers=sum(venue(o.maker) == "Market Maker" for o in offers),
        source="Synthetic demo",
    )
    choices = plans(taker, offers, book.remaining, costs, now)
    if not choices and taker.rfq and allow_rfq:
        # Count only firm, permitted quotes that cover their own execution cost at the limit.
        secured = sum(
            book.remaining[o.id]
            for o in offers
            if abs(o.price - taker.price) * book.remaining[o.id]
            >= sum(costs[o.maker].values())
        )
        residual = max(0, taker.qty - secured)
        if residual:
            recipients = [p for p in taker.rfq if venue(p) in taker.routes]
            for envelope in adapter.request(taker, residual, recipients):
                book.register(envelope, now)
            choices = plans(taker, list(book.offers(now)), book.remaining, costs, now)
    if record is not None:
        record.extend(choices)
    emit("ROUTE_CANDIDATES_GENERATED", count=len(choices))
    emit(
        "COST_ANALYSIS_COMPLETED",
        candidates=[
            dict(venues=[venue(l.peer) for l in p.legs], cost=p.costs, net=p.net)
            for p in choices
        ],
    )
    baseline = next(
        (
            p
            for p in choices
            if len(p.legs) == 1 and venue(p.legs[0].peer) == "Market Maker"
        ),
        None,
    )
    if not choices:
        # Price an outstanding full-size market-maker quote for comparison only.
        quotes = []
        for offer in book.offers(now):
            if (
                venue(offer.maker) != "Market Maker"
                or book.remaining[offer.id] < taker.qty
                or not eligible(taker, offer, now, reference=True)
            ):
                continue
            gross = offer.price * taker.qty
            cost = sum(costs[offer.maker].values())
            quotes.append(
                Plan(
                    (Leg(offer.id, offer.maker, taker.qty, gross),),
                    gross,
                    cost,
                    gross - cost if taker.side == "Sell" else gross + cost,
                )
            )
        return None, (
            min(quotes, key=lambda p: -p.net if taker.side == "Sell" else p.net)
            if quotes
            else None
        )
    best = choices[0]
    return (baseline if baseline and baseline.net == best.net else best), baseline
