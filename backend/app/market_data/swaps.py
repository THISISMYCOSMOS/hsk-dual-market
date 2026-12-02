"""Bounded, incremental swap coverage for a canonical HSKSwap pool."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import re
from threading import Lock
import time
from urllib.error import HTTPError

from ..blockchain.rpc import A, SWAP, logs, signed, words


HASH = re.compile(r"0x[a-fA-F0-9]{64}\Z")
RPC_FAILURES = (OSError, RuntimeError, TypeError, ValueError, KeyError, IndexError)
WINDOWS = (1, 24, 168)
CHUNK_BLOCKS = 5000
CONCURRENT_CHUNKS = 4


def block_timestamp(rpc, block):
    row = rpc.block(block)
    if int(row["number"], 16) != block or not HASH.fullmatch(row["hash"]):
        raise ValueError("unexpected block header")
    return int(row["timestamp"], 16), row["hash"].lower()


def first_block_at(rpc, timestamp, head, head_timestamp):
    """Locate the exact lower boundary, verifying a fast initial estimate."""

    # OP normally advances at two seconds. Only observed timestamps establish bounds.
    guess = max(0, head - (head_timestamp - timestamp) // 2)
    observed, _ = block_timestamp(rpc, guess)
    if observed >= timestamp:
        if guess == 0 or block_timestamp(rpc, guess - 1)[0] < timestamp:
            return guess
        hi, step = guess - 1, 32
        lo = max(0, hi - step)
        while lo and block_timestamp(rpc, lo)[0] >= timestamp:
            hi, step = lo, step * 2
            lo = max(0, hi - step)
    else:
        lo, step = guess + 1, 32
        hi = min(head, lo + step)
        while hi < head and block_timestamp(rpc, hi)[0] < timestamp:
            lo, step = hi + 1, step * 2
            hi = min(head, lo + step)
    while lo < hi:
        mid = (lo + hi) // 2
        if block_timestamp(rpc, mid)[0] < timestamp:
            lo = mid + 1
        else:
            hi = mid
    return lo


@dataclass(frozen=True)
class Swap:
    block: int
    block_hash: str
    tx_hash: str
    log_index: int
    whsk: int
    cash: int

    @classmethod
    def parse(cls, row, lo, hi, token0):
        topics = row["topics"]
        block, index = int(row["blockNumber"], 16), int(row["logIndex"], 16)
        tx_hash, block_hash = row["transactionHash"], row["blockHash"]
        if (
            row.get("removed") or not lo <= block <= hi or index < 0
            or row["address"].lower() != A["pool"] or len(topics) != 3 or topics[0].lower() != SWAP
            or not HASH.fullmatch(tx_hash) or not HASH.fullmatch(block_hash)
        ):
            raise ValueError("unexpected pool swap log")
        amount0, amount1, _, _, _ = words(row["data"])
        amounts = (signed(amount0), signed(amount1))
        whsk, cash = amounts if token0 == A["WHSK"] else amounts[::-1]
        return cls(block, block_hash.lower(), tx_hash.lower(), index, whsk, cash)

    @property
    def identity(self):
        return self.tx_hash, self.log_index


def swap_logs(rpc, lo, hi, depth=0):
    args = logs(A["pool"], [SWAP], lo, hi)
    try:
        return rpc.one(*args)
    except HTTPError as exc:
        if exc.code in {408, 429, 502, 503, 504}:
            time.sleep(0.2)
            return rpc.one(*args)
        if exc.code != 400 or depth >= 2 or hi - lo < 100:
            raise
    except ValueError as exc:
        if "range" not in str(exc).lower() or depth >= 2 or hi - lo < 100:
            raise
    mid = (lo + hi) // 2
    return swap_logs(rpc, lo, mid, depth + 1) + swap_logs(rpc, mid + 1, hi, depth + 1)


def read_chunk(rpc, lo, hi, token0):
    result = {}
    for row in swap_logs(rpc, lo, hi):
        swap = Swap.parse(row, lo, hi, token0)
        if swap.identity in result and result[swap.identity] != swap:
            raise ValueError("conflicting swap logs")
        result[swap.identity] = swap
    return result


@dataclass(frozen=True)
class Coverage:
    start: int
    end: int
    covered_end: int | None
    requested_at: int
    last_swap_at: int | None
    swaps: tuple[Swap, ...]

    @property
    def complete(self):
        return self.covered_end == self.end


@dataclass(frozen=True)
class Cursor:
    start: int
    end: int
    block_hash: str
    swaps: dict


class SwapActivity:
    """Retain verified ranges per selected window and read only missing blocks."""

    def __init__(self, seconds=14, chunk_size=CHUNK_BLOCKS):
        self.seconds = seconds
        self.chunk_size = chunk_size
        self._locks = {hours: Lock() for hours in WINDOWS}
        self._cursors = {}

    def read(self, rpc, hours, *, head, head_timestamp, head_hash, token0):
        deadline = time.monotonic() + self.seconds
        requested_at = head_timestamp - hours * 3600
        start = first_block_at(rpc, requested_at, head, head_timestamp)
        lock = self._locks[hours]
        if not lock.acquire(timeout=1):
            return Coverage(start, head, None, requested_at, None, ())
        try:
            return self._read(rpc, hours, start, head, head_hash, token0, requested_at, deadline)
        finally:
            lock.release()

    def _read(self, rpc, hours, start, head, head_hash, token0, requested_at, deadline):
        swaps, covered = {}, start - 1
        saved = self._cursors.get(hours)
        if saved and saved.start <= start <= saved.end + 1 and saved.end <= head:
            _, current_hash = block_timestamp(rpc, saved.end)
            if current_hash == saved.block_hash:
                covered = saved.end
                swaps = {key: row for key, row in saved.swaps.items() if row.block >= start}

        with ThreadPoolExecutor(max_workers=CONCURRENT_CHUNKS) as workers:
            while covered < head and time.monotonic() < deadline:
                next_block = covered + 1
                bounds = [
                    (lo, min(lo + self.chunk_size - 1, head))
                    for lo in range(next_block, min(next_block + self.chunk_size * CONCURRENT_CHUNKS, head + 1), self.chunk_size)
                ]
                pending = [
                    (hi, workers.submit(read_chunk, rpc, lo, hi, token0))
                    for lo, hi in bounds
                ]
                for hi, job in pending:
                    try:
                        current = job.result()
                    except RPC_FAILURES:
                        break
                    if any(key in swaps and swaps[key] != swap for key, swap in current.items()):
                        raise ValueError("conflicting swap coverage")
                    swaps.update(current)
                    covered = hi
                if covered < bounds[-1][1]:
                    break

        if block_timestamp(rpc, head)[1] != head_hash.lower():
            raise ValueError("analysis block reorganized")
        last_swap_at = None
        if swaps:
            last = max(swaps.values(), key=lambda event: (event.block, event.log_index))
            last_swap_at, block_hash = block_timestamp(rpc, last.block)
            if block_hash != last.block_hash:
                raise ValueError("latest swap reorganized")
        if covered >= start:
            covered_hash = head_hash.lower() if covered == head else block_timestamp(rpc, covered)[1]
            self._cursors[hours] = Cursor(start, covered, covered_hash, swaps)
        return Coverage(
            start, head, covered if covered >= start else None, requested_at, last_swap_at, tuple(swaps.values())
        )
