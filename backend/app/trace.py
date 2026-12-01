"""Opt-in line-delimited execution events. Call sites supply only public metrics."""

import asyncio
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

_result_lines = ContextVar("result_log_lines", default=None)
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
    batch = _result_lines.get()
    if batch is not None:
        batch.append(line)
    else:
        write_lines(line)


def order_explanation(row):
    event = row["event"]
    if event == "ORDER_REGISTERED" and "fixed" in row:
        return f"서명 주문 접수 · {row['side']} {Decimal(row['fixed']) / 10**18} WHSK"
    if event == "OPPOSITE_ORDER_FOUND" and "count" in row:
        return f"상대 확인 · 반대 방향 주문 {row['count']}건"
    if event == "ROUTE_REJECTED" and "reason" in row:
        reasons = {
            "INSUFFICIENT_OPPOSITE_QUANTITY": "상대 주문 수량이 부족합니다.",
            "DEX_PERMISSION": "이 주문에서 허용한 DEX 경로가 아닙니다.",
            "ORDER_LIMIT": "승인 가격 또는 최대 비용 조건을 벗어납니다.",
            "INSUFFICIENT_SAVING": "비용을 빼면 최소 순절감 조건을 충족하지 못합니다.",
            "FEE_ROOM_UNAVAILABLE": "수수료를 받을 여유가 없어 직접 매칭하지 않습니다.",
            "COST_BOUND_UNKNOWN": "비용 상한을 확인할 수 없습니다.",
            "ZERO_QUOTE": "사용할 수 있는 견적이 없습니다.",
        }
        if row["reason"] in reasons:
            return f"경로 제외 · {row['route']} · {reasons[row['reason']]}"
    if event == "OPTIMAL_ROUTE_SELECTED" and "criterion" in row:
        return "경로 선택 · 조건을 충족하는 후보 중 비용 차감 후 총순절감액이 가장 큰 경로입니다."
    if event == "CONDITIONS_RECHECKED":
        return "조건 확인 · 현재 상대 주문과 견적을 다시 비교합니다."
    if event == "ORDER_RECEIVED":
        return "주문 접수 · 체결 조건을 확인합니다."
    if event == "ORDER_VALIDATED":
        return "검증 완료 · 주문 서명과 유효 기한을 확인했습니다."
    if event == "ORDER_OPEN":
        return "대기 · 지금은 승인 조건을 모두 만족하는 상대와 경로가 없습니다."
    if event == "ORDER_CANCELLED":
        return "주문 취소 · 감시를 종료했습니다."
    if event == "ORDER_EXPIRED":
        return "만료 · 주문 기한이 지나 감시를 종료했습니다."
    if event not in {"ORDER_FILLED", "PARTIAL_FILL"}:
        return None
    route = row.get("route")
    if isinstance(route, list):
        legs = " + ".join(f"{leg['label']} {leg['qty']}" for leg in route)
        return f"기관 모의 체결 · {legs} · 주문자 순절감액 {row['total']} {row['currency']}"
    if "quantity" not in row:
        return None
    names = {"DIRECT_MATCH": "직접 매칭", "HYBRID_MATCH": "직접 매칭 + DEX", "DEX_ONLY": "DEX",
             "PARTIAL_AND_KEEP": "직접 부분 매칭", "MULTI_ORDER_MATCH": "복수 상대 직접 매칭"}
    peers = ", ".join(row["counterparties"]) or "DEX"
    status = "전량 체결" if event == "ORDER_FILLED" else "부분 체결"
    return (f"개인 모의 {status} · {row['quantity']} WHSK · {names.get(route, route)} · 상대 {peers}"
            f" · 내 순절감액 {row['saving']} USDT · 총순절감액 {row['total']} USDT")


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


async def publish_with_result(request, call_next):
    delay = request.headers.get("x-hsk-result-delay")
    if (
        not delay
        or not delay.isascii()
        or not delay.isdigit()
        or len(delay) > 4
        or request.url.path.rsplit("/", 1)[-1] not in ("preview", "route", "live", "preorders")
    ):
        return await call_next(request)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + min(1000, int(delay)) / 1000
    lines = []
    token = _result_lines.set(lines)
    try:
        response = await call_next(request)
        await asyncio.sleep(max(0, deadline - loop.time()))
        return response
    finally:
        _result_lines.reset(token)
        if lines:
            await asyncio.to_thread(write_lines, "".join(lines))
