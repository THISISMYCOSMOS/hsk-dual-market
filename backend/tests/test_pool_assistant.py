from decimal import Decimal
import json
import time

from backend.app.agent.order_chat import Request, respond
from backend.app.agent.pool_monitor import A, POOL, PoolMonitor, pool_view


class Provider:
    def __init__(self, *, chain_id=177, reversed_pair=False):
        self.calls = 0
        self.chain_id = chain_id
        self.reversed_pair = reversed_pair

    def get_pool_state(self, address):
        assert address == POOL
        self.calls += 1
        pair = (A["WHSK"], A["USDT"])
        mark = (2**96 // 10**6) if not self.reversed_pair else 2**96 * 10**6
        if self.reversed_pair:
            pair = tuple(reversed(pair))
        return {
            "error": None, "evidence": "OBSERVED_MAINNET", "chain_id": self.chain_id,
            "block_number": 30932681, "block_hash": "0x" + "a" * 64,
            "data": {
                "pool": POOL, "token0": pair[0], "token1": pair[1], "sqrt_price_x96": str(mark),
                "active_liquidity": "100000000000", "fee": 3000, "block_timestamp": int(time.time()),
            },
        }


def test_pool_metrics_are_from_a_verified_mainnet_block_and_cached():
    provider = Provider()
    monitor = PoolMonitor(lambda: provider)
    first = monitor.view()
    assert first.state == "AVAILABLE" and first.block == "30932681" and first.observedAt
    assert Decimal(first.facts["Spot ratio"].split()[0]) == 1
    assert first.facts["Pool fee"] == "0.3%" and first.facts["Active liquidity (L)"] == "100,000,000,000"
    assert monitor.view() == first and provider.calls == 1
    reversed_pair = pool_view(Provider(reversed_pair=True))
    assert reversed_pair.facts["Spot ratio"] == first.facts["Spot ratio"]
    assert PoolMonitor(lambda: Provider(chain_id=31337)).view().state == "UNAVAILABLE"


def test_local_model_selects_pool_explanations_and_facts_come_from_the_observation():
    view = pool_view(Provider())
    prompts = []

    def chat(messages, tools, timeout, **settings):
        assert tools == [] and settings["max_tokens"] == 30
        prompts.append(messages[1]["content"])
        focus = "fee" if prompts[-1] == "수수료는?" else "liquidity"
        return {"content": json.dumps({"focus": focus})}, {"total_tokens": 70}

    reply = respond(Request(
        context="retail", text="HashKey Chain 풀의 유동성은 뭐야?",
        walletAddress="0x" + "e" * 40, orderToken="A" * 32, current={"amount": "9902"},
    ), chat, pool=lambda: view)
    assert reply["llmCalls"] == 1 and reply["tokens"] == 70
    assert "풀 내부 단위 L" in reply["explanation"]
    assert reply["facts"]["Spot ratio"] == view.facts["Spot ratio"]
    assert reply["continuation"] == {"topic": "pool"}
    assert prompts == ["HashKey Chain 풀의 유동성은 뭐야?"]
    follow_up = Request(context="retail", text="수수료는?", continuation=reply["continuation"])
    fee = respond(follow_up, chat, pool=lambda: view)
    assert fee["llmCalls"] == 1 and "가스비는 별도" in fee["explanation"]
    assert prompts[-1] == "수수료는?"

    def bad_answer(*args, **kwargs):
        return {"content": '{"summary":"유동성은 $999가 있습니다."}'}, {}

    fallback = respond(follow_up, bad_answer, pool=lambda: view)
    assert "$999" not in fallback["explanation"]
    assert fallback["facts"] == reply["facts"] and fallback["proposals"] == {}
    unavailable = respond(follow_up, chat, pool=PoolMonitor(None).view)
    assert unavailable["llmCalls"] == 0 and "확인할 수 없습니다" in unavailable["explanation"]
