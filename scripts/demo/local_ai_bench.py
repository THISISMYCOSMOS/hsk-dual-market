"""Compare local draft models on six synthetic Korean order changes."""

import argparse
from decimal import Decimal
import json
from statistics import median
from time import monotonic

from backend.app.agent.orchestrator import Chat, loopback_url
from backend.app.agent.order_chat import FIELDS, Request, model_draft, respond, validated

CASES = (
    ("주문 수량을 23으로 둬 주세요", {"amount": "23"}),
    ("주문 지정가를 0.09 USDT로 조정해 주세요", {"price": "0.09"}),
    ("이 주문 만료 시간을 3시간으로 조정해 주세요", {"hours": "3"}),
    ("서비스 수수료 한도를 0.02 USDT까지만 낮춰 주세요", {"serviceFee": "0.02"}),
    ("이 주문은 부분 체결을 허용하는 것으로 설정해 주세요", {"allowPartial": True}),
    ("최소 절감액을 0.03으로 높여 주실래요", {"saving": "0.03"}),
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-only", action="store_true", help="Measure the fallback separately from matching rules.")
    parser.add_argument("models", nargs="+")
    args = parser.parse_args()
    url = loopback_url()
    if not url:
        raise SystemExit("HSK_OLLAMA_URL must be a loopback HTTP endpoint.")
    current = {"side": "SELL", "allowPartial": False}
    for model in args.models:
        client = Chat(model, url)
        client([{"role": "user", "content": "Reply with an empty JSON object."}], [], 30,
               schema={"type": "object", "additionalProperties": False}, max_tokens=8)
        results = []
        for text, expected in CASES:
            if args.model_only:
                started = monotonic()
                parsed, calls, tokens = model_draft(client, text, "retail", current)
                proposal, _, _ = validated(text, FIELDS, current, parsed or {})
                response = {"proposals": proposal, "llmCalls": calls, "tokens": tokens,
                            "latencyMs": round((monotonic() - started) * 1000)}
            else:
                response = respond(Request(context="retail", text=text, current=current), client)
            proposal = response["proposals"]
            correct = proposal.keys() == expected.keys() and all(
                proposal[key] == value if isinstance(value, bool) else Decimal(proposal[key]) == Decimal(value)
                for key, value in expected.items()
            )
            results.append(dict(correct=correct, expected=expected,
                                proposal=proposal, latencyMs=response["latencyMs"],
                                llmCalls=response["llmCalls"], tokens=response["tokens"]))
        actual = [row for row in results if row["llmCalls"]]
        print(json.dumps(dict(model=model, correct=sum(row["correct"] for row in results),
                              total=len(results), calls=len(actual),
                              medianMs=median(row["latencyMs"] for row in actual) if actual else None,
                              results=results), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
