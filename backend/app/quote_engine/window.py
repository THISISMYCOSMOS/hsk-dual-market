"""Collect only block-pinned quote results that arrive within one shared deadline."""

from concurrent.futures import ThreadPoolExecutor, wait, TimeoutError
from dataclasses import replace
from time import monotonic
from ..optimizer.search import _compare
from ..trace import emit, optional_trace

_POOL = ThreadPoolExecutor(max_workers=12, thread_name_prefix="hsk-read")


class QuoteUnavailable(ValueError):
    pass


def collect(source, entry, others, now, search, seconds=1.5, *, trace=True):
    started = monotonic()
    end = started + seconds
    head = _POOL.submit(source)
    try:
        snapshot = head.result(timeout=max(0, end - monotonic()))
    except TimeoutError:
        head.cancel()
        raise QuoteUnavailable("QUOTE_WINDOW_EXPIRED") from None
    except Exception as exc:
        raise QuoteUnavailable("MARKET_UNAVAILABLE") from exc
    needed = set()

    def record(side, qty):
        needed.add((side, qty))
        return 1

    # Traverse exactly the existing bounded route search to enumerate the required quantities.
    probe = replace(snapshot, quote=record, routes=())
    _compare(entry, others, probe, now, search)
    jobs = {_POOL.submit(snapshot.quote, *key): key for key in needed}
    for index, (_, fn) in enumerate(snapshot.routes):
        jobs[_POOL.submit(fn, entry.order.selling, entry.remaining)] = index
    done, pending = wait(jobs, timeout=max(0, end - monotonic()))
    results = {}
    for job in pending:
        job.cancel()
    for job in done:
        try:
            results[jobs[job]] = job.result()
        except Exception:
            continue
    routes = tuple(
        (name, lambda *_args, value=results[i]: value)
        for i, (name, _) in enumerate(snapshot.routes)
        if i in results
    )
    if trace:
        with optional_trace(snapshot.evidence, entry.id, to_file=snapshot.evidence == "FORK_SIMULATION"):
            emit("QUOTES_RECEIVED", block=snapshot.block_number, quote_ms=round((monotonic()-started)*1000,3),
                 responses=len(done), available=len(results), requested=len(jobs))
    return replace(
        snapshot, quote=lambda side, qty: results.get((side, qty), 0), routes=routes
    )
