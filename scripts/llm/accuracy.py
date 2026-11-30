"""Field-level accuracy of intent parsing: rule-based parser vs local LLM prompt variants.

Usage (repo venv, llama-server running): python scripts/llm/accuracy.py [--endpoint URL]
Test sentences are disjoint from the few-shot examples.
"""

import argparse
import json
import sys
import time
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.app.agent.intent_llm import FEW_SHOT_SYSTEM, SHOTS  # noqa: E402
from scripts.llm.bench import INTENT_SCHEMA, INTENT_SYSTEM, chat  # noqa: E402

FIELDS = ["side", "whskAmount", "price", "priceRelation", "hours", "allowPartial"]
CASES = [
    ("WHSK 1,000개를 0.081 USDT 이상에 팔아줘. 2시간 동안 유효하고 부분 체결은 안 돼.",
     ["SELL", "1000", "0.081", "이상", "2", False]),
    ("600 WHSK 사고 싶어. 개당 0.082 USDT 이하로, 부분 체결도 허용해.",
     ["BUY", "600", "0.082", "이하", None, True]),
    ("sell 250 WHSK, minimum 0.0795 USDT, valid for 1 hour",
     ["SELL", "250", "0.0795", "이상", "1", None]),
    ("WHSK 천 개 매도, 가격은 0.08 USDT보다 낮으면 안 됨",
     ["SELL", "1000", "0.08", "이상", None, None]),
    ("가진 WHSK 절반만 팔고 싶은데 3시간 안에 체결되면 좋겠어",
     ["SELL", None, None, None, "3", None]),
    ("WHSK 400개 매수 주문 넣어줘",
     ["BUY", "400", None, None, None, None]),
]


def norm(field, v):
    if v is None or v == "":
        return None
    if field in ("whskAmount", "price"):
        try:
            d = Decimal(str(v).replace(",", ""))
            return None if d == 0 and field == "whskAmount" else d.normalize()
        except Exception:
            return str(v)
    if field == "hours":
        try:
            return int(Decimal(str(v)))
        except Exception:
            return str(v)
    return v


def score(got, want):
    hits = [norm(f, got.get(f)) == norm(f, w) for f, w in zip(FIELDS, want)]
    return sum(hits), [f for f, h in zip(FIELDS, hits) if not h]


def rule_based(text):
    from backend.app.agent.intent import Intent, parse_user_intent
    return parse_user_intent(Intent(text=text))


def llm(endpoint, system, shots):
    def run(text):
        msgs = [{"role": "system", "content": system}]
        for q, a in shots:
            msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": json.dumps(a, ensure_ascii=False)}]
        msgs.append({"role": "user", "content": text})
        out = chat(endpoint, "local", msgs, INTENT_SCHEMA, 60)
        return json.loads(out["choices"][0]["message"]["content"])
    return run


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--endpoint", default="http://127.0.0.1:8080/v1")
    args = p.parse_args()
    variants = {
        "rule-based (regex)": rule_based,
        "LLM current prompt": llm(args.endpoint, INTENT_SYSTEM, []),
        "LLM rules + 3 examples": llm(args.endpoint, FEW_SHOT_SYSTEM, SHOTS),
    }
    total = len(CASES) * len(FIELDS)
    for name, fn in variants.items():
        hits, exact, misses, t0 = 0, 0, [], time.time()
        for i, (text, want) in enumerate(CASES, 1):
            h, wrong = score(fn(text), want)
            hits += h
            exact += h == len(FIELDS)
            if wrong:
                misses.append(f"#{i}:{','.join(wrong)}")
        print(f"{name:24s} fields {hits}/{total}  sentences fully correct {exact}/{len(CASES)}  "
              f"{(time.time()-t0)/len(CASES):.1f}s/sentence  misses {' '.join(misses)}")


if __name__ == "__main__":
    main()
