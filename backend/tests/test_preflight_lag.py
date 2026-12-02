"""Snapshot freshness: same head by default; a bounded, canonical lag only when explicitly allowed (133)."""

from types import SimpleNamespace

import pytest

from backend.app.execution.settlement import Prepared, preflight

QUOTED = 100


def h(n, fork=""):
    return "0x" + (fork + format(n, "x")).rjust(64, "0")


def chain(head, *, reorged=False):
    blocks = {n: SimpleNamespace(number=n, hash=bytes.fromhex(h(n)[2:])) for n in range(QUOTED - 5, head + 1)}
    if reorged:  # the canonical block at QUOTED is no longer the one we quoted
        blocks[QUOTED] = SimpleNamespace(number=QUOTED, hash=bytes.fromhex(h(QUOTED, "f")[2:]))
    by_hash = {h(QUOTED): SimpleNamespace(number=QUOTED, hash=bytes.fromhex(h(QUOTED)[2:]))}

    def get_block(key):
        if key == "latest":
            return blocks[head]
        return by_hash[key] if isinstance(key, str) else blocks[key]

    eth = SimpleNamespace(get_block=get_block, call=lambda tx, n: (1).to_bytes(32, "big"),
                          estimate_gas=lambda tx: 1000)
    return SimpleNamespace(eth=eth)


def run(head, lag, **kw):
    plan = Prepared((), {"to": "0x" + "1" * 40, "data": "0x00"}, b"id", {}, h(QUOTED))
    return preflight(chain(head, **kw), None, plan, gas_limit=2000, fee_cap_wei=1, l1_upper_wei=0,
                     budget_wei=10**6, max_lag_blocks=lag)


def test_same_head_passes_without_lag():
    assert run(QUOTED, 0)[1] == 1000


def test_default_rejects_any_new_block():
    with pytest.raises(ValueError, match="STALE_SNAPSHOT"):
        run(QUOTED + 1, 0)


def test_bounded_lag_accepts_a_recent_canonical_quote():
    assert run(QUOTED + 6, 10)[1] == 1000


def test_bounded_lag_rejects_an_older_quote():
    with pytest.raises(ValueError, match="STALE_SNAPSHOT"):
        run(QUOTED + 11, 10)


def test_bounded_lag_rejects_a_reorged_quote_block():
    with pytest.raises(ValueError, match="STALE_SNAPSHOT"):
        run(QUOTED + 2, 10, reorged=True)
