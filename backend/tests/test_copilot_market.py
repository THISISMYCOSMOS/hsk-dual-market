from decimal import Decimal
import time

from eth_abi import encode
from eth_utils import keccak

from backend.app.agent import copilot_market as market
from backend.app.blockchain.rpc import SWAP
from backend.app.market_data.provider import MarketData
from backend.app.market_data.swaps import SwapActivity, first_block_at


def hash_at(block):
    return f"0x{block:064x}"


def envelope(block, data, *, block_hash=None):
    return {
        "data": data, "chain_id": 177, "evidence": "OBSERVED_MAINNET", "error": None,
        "block_number": block, "block_hash": block_hash or hash_at(block),
    }


class RPC:
    def __init__(self, token0=market.BASE):
        self.url = "http://example.invalid"
        self.head = 50000
        self.started = int(time.time()) - self.head * 2 - 20
        self.token0 = token0
        self.events = []
        self.ranges = []
        self.invalid_ranges_from = None

    def block(self, ref):
        number = self.head if ref == "latest" else ref
        return {"number": hex(number), "hash": hash_at(number), "timestamp": hex(self.started + number * 2)}

    def swap(self, block, tx, index, whsk, cash):
        amounts = (whsk, cash) if self.token0 == market.BASE else (cash, whsk)
        row = {
            "address": market.POOL, "topics": [SWAP, hash_at(1), hash_at(2)],
            "blockNumber": hex(block), "logIndex": hex(index), "transactionHash": hash_at(tx),
            "blockHash": hash_at(block), "removed": False,
            "data": "0x" + "".join(f"{value % 2**256:064x}" for value in (*amounts, 1, 2, 3)),
        }
        self.events.append(row)
        return row

    def one(self, method, params):
        if method == "eth_gasPrice":
            return hex(10**9)
        if method == "eth_getCode":
            return "0x6012"
        if method == "eth_call":
            return "0x" + encode(("int56[]", "uint160[]"), ([100, 98], [100, 900])).hex()
        assert method == "eth_getLogs"
        filters = params[0]
        assert filters["address"] == market.POOL and filters["topics"] == [[SWAP]]
        lo, hi = int(filters["fromBlock"], 16), int(filters["toBlock"], 16)
        self.ranges.append((lo, hi))
        if self.invalid_ranges_from is not None and lo >= self.invalid_ranges_from:
            raise ValueError("logs unavailable")
        return [row for row in self.events if lo <= int(row["blockNumber"], 16) <= hi]


class Provider:
    def __init__(self, rpc=None):
        self.rpc = rpc or RPC()
        self.reads = 0
        self.broken = False
        self.mismatched = False

    def get_pool_state(self, address, *, include_tokens=False):
        assert address == market.POOL and include_tokens is True
        if self.broken:
            raise OSError("RPC unavailable")
        self.reads += 1
        token0 = self.rpc.token0
        token1 = market.CASH if token0 == market.BASE else market.BASE
        balances = {market.BASE: 10**18 * 1000, market.CASH: 10**6 * 2000}
        sqrt = (2**96 // 10**6) if token0 == market.BASE else 2**96 * 10**6
        return envelope(self.rpc.head, {
            "pool": market.POOL, "token0": token0, "token1": token1,
            "block_timestamp": self.rpc.started + self.rpc.head * 2, "fee": 3000,
            "sqrt_price_x96": str(sqrt), "active_liquidity": "123456789",
            "token_decimals": {market.BASE: 18, market.CASH: 6},
            "token0_balance": str(balances[token0]), "token1_balance": str(balances[token1]),
        })

    def get_dex_quote_exact_in(self, token_in, token_out, quantity, block):
        assert token_in == market.BASE and token_out == market.CASH and block <= self.rpc.head
        return envelope(block, {
            "pool": market.POOL, "token_in": token_in, "token_out": token_out,
            "amount_in": str(quantity), "amount_out": str(quantity * 990000 // 10**18), "fee": 3000, "quoter_gas": "45000",
        }, block_hash=hash_at(block - 1) if self.mismatched else None)

    def get_dex_quote_exact_out(self, token_in, token_out, quantity, block):
        assert token_out == market.BASE and token_in == market.CASH and block <= self.rpc.head
        return envelope(block, {
            "pool": market.POOL, "token_in": token_in, "token_out": token_out,
            "amount_in": str(quantity * 1020000 // 10**18), "amount_out": str(quantity), "fee": 3000, "quoter_gas": "47000",
        })

    def get_pool_twap(self, seconds, block):
        return MarketData(self.rpc).get_pool_twap(seconds, block)


def buy_and_sell_activity(rpc, start):
    rpc.swap(start - 1, 1, 0, -10**18, 999000000)
    purchase = rpc.swap(start, 2, 0, -10**18, 1500000)
    rpc.events.append(purchase.copy())
    rpc.swap(start + 1, 2, 1, 10**18, -2500000)
    rpc.swap(start + 2, 3, 0, -10**18, 3000000)


def test_spot_and_full_reserves_support_reversed_tokens_and_explicit_stale():
    for order in [market.BASE, market.CASH]:
        provider = Provider(RPC(order))
        tools = market.MarketTools(lambda: provider)
        value = tools.call("get_pool_state")
        assert value["state"] == "AVAILABLE" and value["source"]["status"] == "LIVE"
        assert value["data"]["pool"] == market.POOL
        assert Decimal(value["facts"]["Spot price"].split()[0]) == Decimal(1)
        assert value["facts"]["Pool WHSK balance"] == "1000 WHSK"
        assert value["facts"]["Pool USDT balance"] == "2000 USDT"
        assert value["facts"]["Active liquidity (L)"] == "123456789"
        value["facts"]["Spot price"] = "tampered"
        cached = tools.call("get_pool_state")
        assert cached["facts"]["Spot price"] != "tampered" and provider.reads == 1
        assert cached["source"]["status"] == "CACHED"
        provider.broken = True
        stale = tools.call("get_pool_state", {"refresh": True})
        assert stale["state"] == stale["source"]["status"] == "STALE"
        assert stale["source"]["observedAt"] == value["source"]["observedAt"]
        disconnected = market.MarketTools(lambda: provider).call("get_pool_state")
        assert disconnected["state"] == "NOT_AVAILABLE" and disconnected["facts"] == {}


def test_swap_range_boundaries_buys_sells_deduplication_and_incremental_cache():
    rpc = RPC(market.CASH)
    start = rpc.head - 1800
    buy_and_sell_activity(rpc, start)
    tools = market.MarketTools(lambda: Provider(rpc))
    initial = tools.call("get_pool_activity", {"hours": 1})
    assert initial["state"] == "AVAILABLE" and initial["data"]["complete"] is True
    assert initial["data"]["start_block"] == start
    assert initial["data"]["swaps"] == 3
    assert initial["data"]["buys"] == 2 and initial["data"]["sells"] == 1
    assert initial["data"]["buy_turnover_usdt"] == "4.5"
    assert initial["data"]["sell_turnover_usdt"] == "2.5"
    assert initial["data"]["total_turnover_usdt"] == "7"
    assert initial["facts"]["Buy share of classified turnover"] == "64.2857%"
    assert initial["data"]["last_swap_age"] == (rpc.head - start - 2) * 2
    assert rpc.ranges == [(start, rpc.head)]
    assert tools.call("get_pool_activity", {"hours": 1})["source"]["status"] == "CACHED"

    old_head = rpc.head
    rpc.head += 2
    rpc.swap(rpc.head, 4, 1, 10**18, -1500000)
    updated = tools.call("get_pool_activity", {"hours": 1, "refresh": True})
    assert updated["data"]["swaps"] == 2
    assert updated["data"]["total_turnover_usdt"] == "4.5"
    assert rpc.ranges[-1] == (old_head + 1, rpc.head)
    assert updated["data"]["last_swap_age"] == 0


def test_missing_swap_chunks_are_never_presented_as_complete():
    rpc = RPC()
    start = rpc.head - 1800
    buy_and_sell_activity(rpc, start)
    rpc.invalid_ranges_from = start + 500
    tools = market.MarketTools(lambda: Provider(rpc), activity=SwapActivity(chunk_size=500))
    partial = tools.call("get_pool_activity", {"hours": 1})
    assert partial["state"] == "PARTIAL"
    assert partial["facts"]["Coverage"] == "Partial"
    assert "Total turnover" not in partial["facts"]
    assert partial["facts"]["Observed Total turnover"] == "7 USDT"
    rpc.invalid_ranges_from = None
    rpc.ranges.clear()
    complete = tools.call("get_pool_activity", {"hours": 1})
    assert complete["state"] == "AVAILABLE"
    assert min(lo for lo, _ in rpc.ranges) == start + 500


def test_first_block_search_works_when_block_time_is_irregular():
    class SlowerRPC(RPC):
        def block(self, ref):
            row = super().block(ref)
            row["timestamp"] = hex(self.started + int(row["number"], 16) * 3)
            return row

    rpc = SlowerRPC()
    head_at = rpc.started + rpc.head * 3
    assert first_block_at(rpc, head_at - 3600, rpc.head, head_at) == rpc.head - 1200
    assert first_block_at(rpc, head_at - 3602, rpc.head, head_at) == rpc.head - 1200


def test_pinned_buy_sell_impact_gas_and_oracle_flooring():
    provider = Provider()
    tools = market.MarketTools(lambda: provider)
    sold = tools.call("get_price_impact", {"side": "SELL", "quantities": ["1000", "10000"]})
    bought = tools.call("get_price_impact", {"side": "BUY", "quantities": ["1000"]})
    assert sold["source"]["block"] == bought["source"]["block"] == "50000"
    for result in (sold, bought):
        assert result["state"] == "AVAILABLE"
        row = result["data"]["quotes"][0]
        assert Decimal(row["estimated_price_impact_pct"]) < Decimal(row["fee_included_deviation_pct"])
    assert sold["data"]["quotes"][0]["estimated_l2_gas_hsk"] == "0.000045"
    assert sold["data"]["quotes"][0]["cash_usdt"] == "990"
    assert bought["data"]["quotes"][0]["cash_usdt"] == "1020"
    assert tools.call("get_pool_twap", {"minutes": 5})["data"]["mean_tick"] == -1
    provider.mismatched = True
    invalid = market.MarketTools(lambda: provider).call("get_price_impact", {"side": "SELL", "quantities": ["1000"]})
    assert invalid["state"] == "NOT_AVAILABLE"


def test_external_gap_requires_verified_wrapper_and_recent_same_unit_quote(monkeypatch):
    provider = Provider()
    now = provider.rpc.started + provider.rpc.head * 2

    def exchange():
        return Decimal("0.98"), Decimal("1.02"), now * 1000

    tools = market.MarketTools(lambda: provider, exchange_price=exchange)
    assert tools.call("get_market_price_gap")["state"] == "NOT_AVAILABLE"
    monkeypatch.setattr(market, "WRAPPER_CODE_HASH", keccak(bytes.fromhex("6012")).hex())
    result = tools.call("get_market_price_gap", {"refresh": True})
    assert result["state"] == "AVAILABLE"
    assert result["source"]["external"]["symbol"] == "HSK/USDT"
    assert Decimal(result["data"]["gap_pct"]) == 0
    assert result["data"]["external_observed_at"] == now * 1000
    too_old = market.MarketTools(
        lambda: provider, exchange_price=lambda: (Decimal("0.98"), Decimal("1.02"), (now - 61) * 1000)
    ).call("get_market_price_gap")
    assert too_old["state"] == "NOT_AVAILABLE"


def test_risk_uses_measured_thresholds_and_marks_missing_sources(monkeypatch):
    provider = Provider()
    head = provider.rpc.head
    provider.rpc.swap(head - 1850, 1, 0, 10**18, -990000)
    monkeypatch.setenv("HSK_RISK_MIN_SWAPS_24H", "2")
    monkeypatch.setenv("HSK_RISK_MAX_PRICE_IMPACT_PCT", "0.5")

    def unavailable():
        raise OSError("external quote unavailable")

    result = market.MarketTools(lambda: provider, exchange_price=unavailable).call(
        "analyze_pool_risk", {"side": "SELL", "quantities": ["1000"]},
    )
    assert result["state"] == "PARTIAL"
    assert result["data"]["flags"] == {
        "Low swap activity": True, "Infrequent trading": True,
        "High estimated impact · 1000 WHSK": True, "No active liquidity": False,
    }
    assert result["facts"]["Activity basis"] == result["facts"]["Quote basis"] == "Mainnet block 50000"
    assert "without comparable" in result["facts"]["External price gap"]


def test_parallel_overview_tools_share_an_inflight_pool_refresh():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    class SlowProvider(Provider):
        def get_pool_state(self, address, *, include_tokens=False):
            time.sleep(1.05)
            return super().get_pool_state(address, include_tokens=include_tokens)

    provider = SlowProvider()
    tools = market.MarketTools(lambda: provider)
    begin = Barrier(3)

    def execute(name, args):
        begin.wait()
        return tools.call(name, {**args, "refresh": True})

    with ThreadPoolExecutor(max_workers=3) as workers:
        pool = workers.submit(execute, "get_pool_state", {})
        activity = workers.submit(execute, "get_pool_activity", {"hours": 1})
        quote = workers.submit(execute, "get_price_impact", {"side": "SELL", "quantities": ["1000"]})
        assert all(job.result()["state"] == "AVAILABLE" for job in (pool, activity, quote))
    assert provider.reads == 1
