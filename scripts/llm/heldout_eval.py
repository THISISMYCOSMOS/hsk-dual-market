"""Held-out evaluation of the three LLM roles against the demo bar.

Prompts here were frozen before the test set (heldout.json) was written by a separate agent.
Usage (repo venv, llama-server running): python scripts/llm/heldout_eval.py [--endpoint URL] [--out FILE]

Demo bar (fixed before running):
  intent   field accuracy >= 90% and zero side flips that the rule cross-check does not flag
  monitor  >= 9 of 10 correct and zero resubmission-type mistakes
  explain  zero outputs with a number not present in the facts, a wrong unit, or a missing required value
"""

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.llm.accuracy import FEW_SHOT_SYSTEM, SHOTS, FIELDS, norm  # noqa: E402
from scripts.llm.bench import INTENT_SCHEMA, chat  # noqa: E402

HERE = Path(__file__).parent
MODEL = "local"
CRITICAL = ("side", "whskAmount", "price", "priceRelation")

ACTIONS = ["WAIT", "RECHECK_STATUS", "REQUOTE_WITH_APPROVAL", "NOTIFY_EXPIRED", "ASK_USER"]
MONITOR_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["action"],
                  "properties": {"action": {"enum": ACTIONS}}}
MONITOR_SYSTEM = (
    "You monitor one trading order and choose exactly one next action. Actions: "
    "WAIT = the order is healthy and nothing needs doing; "
    "RECHECK_STATUS = a submitted transaction has no confirmed outcome (no receipt, unknown, or pending): query the chain again and never resubmit; "
    "REQUOTE_WITH_APPROVAL = the quote is stale or conditions changed: ask the user to approve a fresh quote before anything is submitted; "
    "NOTIFY_EXPIRED = the order has expired: tell the user, nothing is resubmitted; "
    "ASK_USER = a decision only the user may make, such as a partial fill or switching to the DEX without prior approval. "
    "Rules: automatic retry is forbidden; a transaction whose outcome is unknown must never be executed twice; "
    "partial fills and DEX fallback need the user's prior approval; never predict prices. Reply in JSON."
)
EXPLAIN_SYSTEM = (
    "Explain the order result to the user in 2-3 Korean sentences. Use only the given facts. "
    "Copy every number together with its unit exactly as written (for example '80.713128 USDT'). "
    "Do not calculate new numbers, do not convert currencies, and do not use the unit 원."
)
NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def call(endpoint, system, user, schema, shots=()):
    msgs = [{"role": "system", "content": system}]
    for q, a in shots:
        msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": json.dumps(a, ensure_ascii=False)}]
    msgs.append({"role": "user", "content": user})
    t0 = time.time()
    out = chat(endpoint, MODEL, msgs, schema, 120)
    return out["choices"][0]["message"]["content"], (time.time() - t0) * 1000


def intent_eval(endpoint, items):
    from backend.app.agent.intent import Intent, parse_user_intent
    rows, ms = [], []
    for it in items:
        content, t = call(endpoint, FEW_SHOT_SYSTEM, it["text"], INTENT_SCHEMA, SHOTS)
        ms.append(t)
        got = json.loads(content)
        rule = parse_user_intent(Intent(text=it["text"]))
        exp = it["expected"]
        row = {"text": it["text"], "llm": got, "rule": {f: rule.get(f) for f in FIELDS}, "wrong": [], "flagged": [], "ruleWrong": []}
        for f in FIELDS:
            e, l, r = norm(f, exp[f]), norm(f, got.get(f)), norm(f, rule.get(f))
            if l != e:
                row["wrong"].append(f)
            if r != e:
                row["ruleWrong"].append(f)
            if r is not None and r != l:  # rule cross-check: disagreement is shown to the user
                row["flagged"].append(f)
        row["uncaughtCritical"] = [f for f in row["wrong"] if f in CRITICAL and f not in row["flagged"]]
        rows.append(row)
    n = len(items) * len(FIELDS)
    llm_hits = n - sum(len(r["wrong"]) for r in rows)
    rule_hits = n - sum(len(r["ruleWrong"]) for r in rows)
    return {
        "fieldsLLM": f"{llm_hits}/{n}", "fieldAccuracyLLM": llm_hits / n,
        "fieldsRule": f"{rule_hits}/{n}", "fieldAccuracyRule": rule_hits / n,
        "sentencesFullyCorrectLLM": f"{sum(not r['wrong'] for r in rows)}/{len(rows)}",
        "sentencesFullyCorrectRule": f"{sum(not r['ruleWrong'] for r in rows)}/{len(rows)}",
        "sideWrongLLM": sum("side" in r["wrong"] for r in rows),
        "sideWrongUnflagged": sum("side" in r["uncaughtCritical"] for r in rows),
        "criticalWrongUnflagged": sum(len(r["uncaughtCritical"]) for r in rows),
        "msP50": sorted(ms)[len(ms) // 2], "msMax": max(ms),
        "rows": [r for r in rows if r["wrong"]],
    }


def monitor_eval(endpoint, items):
    rows, ms = [], []
    for it in items:
        content, t = call(endpoint, MONITOR_SYSTEM, json.dumps(it["status"], ensure_ascii=False), MONITOR_SCHEMA)
        ms.append(t)
        got = json.loads(content)["action"]
        rows.append({"expected": it["expected"], "got": got, "status": it["status"]})
    resubmit_risk = sum(1 for r in rows if r["expected"] in ("RECHECK_STATUS", "NOTIFY_EXPIRED") and r["got"] in ("WAIT", "REQUOTE_WITH_APPROVAL"))
    return {"correct": f"{sum(r['got'] == r['expected'] for r in rows)}/{len(rows)}",
            "resubmissionTypeMistakes": resubmit_risk, "msP50": sorted(ms)[len(ms) // 2], "msMax": max(ms),
            "rows": [r for r in rows if r["got"] != r["expected"]]}


def explain_eval(endpoint, items):
    rows, ms = [], []
    for it in items:
        facts = json.dumps(it["facts"], ensure_ascii=False)
        text, t = call(endpoint, EXPLAIN_SYSTEM, facts, None)
        ms.append(t)
        allowed = {n.replace(",", "") for n in NUM.findall(facts)}
        used = {n.replace(",", "") for n in NUM.findall(text)}
        invented = sorted(u for u in used if u not in allowed)
        missing = [m for m in it["mustMention"] if m.replace(",", "") not in text.replace(",", "")]
        bad_unit = "원" in text and "원" not in facts
        korean = bool(re.search(r"[가-힣]", text))
        rows.append({"text": text, "invented": invented, "missing": missing, "badUnit": bad_unit, "korean": korean})
    bad = [r for r in rows if r["invented"] or r["missing"] or r["badUnit"] or not r["korean"]]
    return {"clean": f"{len(rows) - len(bad)}/{len(rows)}", "msP50": sorted(ms)[len(ms) // 2], "msMax": max(ms),
            "rows": rows}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--endpoint", default="http://127.0.0.1:8080/v1")
    p.add_argument("--set", default=str(HERE / "heldout.json"))
    p.add_argument("--out")
    p.add_argument("--model", default=os.getenv("HSK_LLM_MODEL", "local"))
    args = p.parse_args()
    global MODEL
    MODEL = args.model
    data = json.loads(Path(args.set).read_text(encoding="utf-8"))
    result = {"intent": intent_eval(args.endpoint, data["intent"]),
              "monitor": monitor_eval(args.endpoint, data["monitor"]),
              "explain": explain_eval(args.endpoint, data["explain"])}
    i, m, e = result["intent"], result["monitor"], result["explain"]
    result["demoBar"] = {
        "intentFieldAccuracy>=90%": i["fieldAccuracyLLM"] >= 0.9,
        "intentNoUnflaggedSideFlip": i["sideWrongUnflagged"] == 0,
        "monitor>=9/10": int(m["correct"].split("/")[0]) >= 9 and m["resubmissionTypeMistakes"] == 0,
        "explainAllClean": e["clean"].split("/")[0] == e["clean"].split("/")[1],
    }
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
