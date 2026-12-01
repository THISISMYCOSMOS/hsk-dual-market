"""Opt-in line-delimited execution events. Call sites supply only public metrics."""

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from time import perf_counter_ns
from uuid import uuid4
import fcntl
import json
import os
import sys

_current = ContextVar("execution_trace", default=None)


@contextmanager
def tracing(mode, trace_id=None, sink=None):
    state = [trace_id or uuid4().hex, mode, perf_counter_ns(), sink]
    token = _current.set(state)
    try:
        yield
    finally:
        _current.reset(token)


def emit(event, **fields):
    state = _current.get()
    if state is None:
        return
    now = perf_counter_ns()
    row = dict(
        time=datetime.now(timezone.utc).isoformat(),
        trace_id=state[0],
        environment=state[1],
        event=event,
        stage_ms=round((now - state[2]) / 1e6, 3),
        **fields,
    )
    state[2] = now
    if state[3] is not None:
        state[3](row)
        if os.getenv("HSK_TRACE") != "1":
            return
    if sys.stdout.isatty() and os.getenv("HSK_TRACE_JSON") != "1":
        from rich.console import Console

        console = Console(highlight=False, markup=False)
        console.print(
            f"{row['time']}  {event}  +{row['stage_ms']} ms", style="bold cyan"
        )
        console.print_json(json.dumps(row, default=str))
    else:
        print(json.dumps(row, ensure_ascii=False, default=str), flush=True)


def observed_compare(compare):
    from functools import wraps

    @wraps(compare)
    def wrapped(taker, others, market, now, *args, **kwargs):
        if _current.get() is None:
            if os.getenv("HSK_TRACE") == "1" or (
                os.getenv("HSK_ORDER_LOG") and market.evidence == "FORK_SIMULATION"
            ):
                with optional_trace(
                    market.evidence,
                    None if market.evidence == "SYNTHETIC" else taker.id,
                ):
                    return wrapped(taker, others, market, now, *args, **kwargs)
            return compare(taker, others, market, now, *args, **kwargs)
        others = list(others)
        emit(
            "INTENT_PARSED",
            side="Sell" if taker.order.selling else "Buy",
            fixed=taker.remaining,
        )
        emit(
            "MARKET_DATA_RECEIVED",
            block=market.block_number,
            block_hash=market.block_hash,
        )
        opposite = [
            e
            for e in others
            if e.order.selling != taker.order.selling
            and int(e.order.expiry) >= now
            and e.remaining > 0
        ]
        emit(
            "OPPOSITE_ORDER_FOUND",
            count=len(opposite),
            quantities=[e.remaining for e in opposite],
        )
        result = compare(taker, others, market, now, *args, **kwargs)
        routes = [c["kind"] for c in result["candidates"]]
        emit("ROUTE_CANDIDATES_GENERATED", routes=routes)
        if (
            "DIRECT_MATCH" not in routes
            and taker.order.timing == "IMMEDIATE"
            and sum(e.remaining for e in opposite) < taker.remaining
        ):
            emit(
                "ROUTE_REJECTED",
                route="DIRECT_MATCH",
                reason="INSUFFICIENT_OPPOSITE_QUANTITY",
            )
        for c in result["candidates"]:
            emit(
                "COST_ANALYSIS_COMPLETED",
                route=c["kind"],
                savings=c["savings"],
                total=c["totalConservativeSavingUSDT"],
            )
            if not c["eligible"]:
                emit("ROUTE_REJECTED", route=c["kind"], reason=c["reason"])
        best = result["selected"]
        if best:
            emit(
                "OPTIMAL_ROUTE_SELECTED",
                route=best["kind"],
                dex_fixed=best["dexFixed"],
                total=best["totalConservativeSavingUSDT"],
                criterion="combined net saving, then minimum gain difference",
            )
        return result

    return wrapped


def prepare_order_log():
    path = os.getenv("HSK_ORDER_LOG")
    if path:
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.touch(mode=0o600, exist_ok=True)
        destination.with_suffix(".readable.log").touch(mode=0o600, exist_ok=True)


def append_event(row):
    # Each process opens in append mode. The lock keeps concurrent orders on separate lines.
    source = sys._getframe(2)
    record = dict(
        row,
        code=f"{source.f_globals['__name__']}.{source.f_code.co_qualname}",
        line=source.f_lineno,
    )
    line = json.dumps(record, ensure_ascii=False, default=str) + "\n"
    write_lines(line)


def order_explanation(row):
    event = row["event"]
    if event == "ORDER_REGISTERED" and "fixed" in row:
        return f"Signed order received · {row['side']} {Decimal(row['fixed']) / 10**18} WHSK"
    if event == "OPPOSITE_ORDER_FOUND" and "count" in row:
        return f"Opposing orders found · {row['count']}"
    if event == "ROUTE_REJECTED" and "reason" in row:
        reasons = {
            "INSUFFICIENT_OPPOSITE_QUANTITY": "Insufficient opposing quantity.",
            "DEX_PERMISSION": "The signed order excludes this DEX route.",
            "ORDER_LIMIT": "Price or costs exceed the signed limits.",
            "INSUFFICIENT_SAVING": "Net savings fall below the signed minimum.",
            "COST_BOUND_UNKNOWN": "Cost ceiling unavailable.",
            "ZERO_QUOTE": "No executable quote.",
        }
        if row["reason"] in reasons:
            return f"Route rejected · {row['route']} · {reasons[row['reason']]}"
    if event == "OPTIMAL_ROUTE_SELECTED" and "criterion" in row:
        return "Route selected · highest combined net savings among eligible candidates."
    if event == "CONDITIONS_RECHECKED":
        return "Rechecking eligible orders and current quotes."
    if event == "ORDER_RECEIVED":
        return "Order received · checking execution terms."
    if event == "ORDER_VALIDATED":
        return "Validated · signature and expiry checked."
    if event == "ORDER_OPEN":
        return "Open · awaiting a route that meets the signed terms."
    if event == "ORDER_CANCELLED":
        return "Order cancelled · monitoring ended."
    if event == "ORDER_EXPIRED":
        return "Order expired · monitoring ended."
    if event not in {"ORDER_FILLED", "PARTIAL_FILL"}:
        return None
    route = row.get("route")
    if isinstance(route, list):
        legs = " + ".join(f"{leg['label']} {leg['qty']}" for leg in route)
        return f"Institutional simulated fill · {legs} · Trader net savings {row['total']} {row['currency']}"
    if "quantity" not in row:
        return None
    names = {"DIRECT_MATCH": "Direct match", "HYBRID_MATCH": "Direct match + DEX", "DEX_ONLY": "DEX",
             "PARTIAL_AND_KEEP": "Partial direct match", "MULTI_ORDER_MATCH": "Multi-party direct match"}
    peers = ", ".join(row["counterparties"]) or "DEX"
    status = "full fill" if event == "ORDER_FILLED" else "partial fill"
    return (f"Retail simulated {status} · {row['quantity']} WHSK · {names.get(route, route)} · Counterparties {peers}"
            f" · Trader net savings {row['saving']} USDT · Combined net savings {row['total']} USDT")


def write_lines(lines):
    try:
        fd = os.open(
            os.environ["HSK_ORDER_LOG"], os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600
        )
        with os.fdopen(fd, "a", encoding="utf-8") as output:
            fcntl.flock(output, fcntl.LOCK_EX)
            output.write(lines)
            output.flush()
            summaries = []
            for line in lines.splitlines():
                row = json.loads(line)
                explanation = order_explanation(row)
                if explanation:
                    summaries.append(f"{row['time'][11:19]} UTC  [{row['trace_id'][:10]}]  {explanation}\n")
            if summaries:
                path = Path(os.environ["HSK_ORDER_LOG"]).with_suffix(".readable.log")
                readable = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                with os.fdopen(readable, "a", encoding="utf-8") as stream:
                    stream.writelines(summaries)
    except OSError as exc:
        print(f"Order log write failed: {exc}", file=sys.stderr, flush=True)


@contextmanager
def optional_trace(mode, trace_id, *, to_file=True):
    sink = append_event if to_file and os.getenv("HSK_ORDER_LOG") else None
    if (sink or os.getenv("HSK_TRACE") == "1") and _current.get() is None:
        with tracing(mode, trace_id, sink=sink):
            yield
    else:
        yield
