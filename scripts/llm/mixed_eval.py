"""Compare local LLM, hosted API LLM, and the mixed design on the held-out set.

Mixed design:
  intent   API model first; local model only if the API call fails. Rule cross-check flags disagreements.
  monitor  deterministic rules compute the allowed actions; the LLM chooses only when more than one is allowed.
           NOTE: rule_actions() was written after the held-out set was seen, so its score is a rule check,
           not an independent measurement.
  explain  the LLM sentence is used only if it passes the guard (no invented numbers, required values present,
           Korean only, no 원); otherwise a fixed template sentence is shown. The guard pass rate is reported.

Usage (repo venv; llama-server on --local; API key in HSK_LLM_API_KEY):
  python scripts/llm/mixed_eval.py --api-endpoint URL --api-model NAME [--out FILE]
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import scripts.llm.heldout_eval as H  # noqa: E402

FOREIGN = re.compile(r"[぀-ヿ一-鿿]")


def rule_actions(s):
    """Allowed next actions from the proposal's execution rules."""
    sub = s.get("lastSubmission") or {}
    if sub and sub.get("receipt") in (None, "unknown", "pending"):
        return ["RECHECK_STATUS"]                       # unknown outcome: never resubmit
    if (s.get("secondsToExpiry") or 0) <= 0:
        return ["NOTIFY_EXPIRED"]
    if sub.get("receipt") == "reverted":
        return ["REQUOTE_WITH_APPROVAL", "ASK_USER"]    # no automatic retry
    if (s.get("quoteAgeSeconds") or 0) > s.get("quoteMaxAgeSeconds", 30):
        return ["REQUOTE_WITH_APPROVAL"]
    approvals = s.get("approvals") or {}
    match = s.get("matchAvailable") or {}
    if match and match.get("qty", 0) < match.get("orderQty", 0) and not approvals.get("partialFill"):
        return ["ASK_USER"]
    dex = s.get("dexQuote") or {}
    if dex.get("available") and dex.get("netSavingPositive") and not approvals.get("dexFallback"):
        return ["ASK_USER"]
    return ["WAIT"]


def monitor_mixed(endpoint, items):
    rows = []
    for it in items:
        allowed = rule_actions(it["status"])
        llm_used = len(allowed) > 1
        if llm_used:
            schema = {"type": "object", "additionalProperties": False, "required": ["action"],
                      "properties": {"action": {"enum": allowed}}}
            content, _ = H.call(endpoint, H.MONITOR_SYSTEM, json.dumps(it["status"], ensure_ascii=False), schema)
            got = json.loads(content)["action"]
        else:
            got = allowed[0]
        rows.append({"expected": it["expected"], "got": got, "allowed": allowed, "llmUsed": llm_used})
    return {"correct": f"{sum(r['got'] == r['expected'] for r in rows)}/{len(rows)}",
            "llmChoices": sum(r["llmUsed"] for r in rows),
            "rows": [r for r in rows if r["got"] != r["expected"]]}


def explain_guarded(endpoint, items):
    base = H.explain_eval(endpoint, items)
    passed = 0
    for r in base["rows"]:
        ok = not (r["invented"] or r["badUnit"] or FOREIGN.search(r["text"]) or not r["korean"])
        # required numeric values must survive; status labels may be translated
        ok = ok and not [m for m in r["missing"] if re.search(r"\d", m)]
        r["guardPass"] = ok
        passed += ok
    return {"guardPass": f"{passed}/{len(base['rows'])}", "msP50": base["msP50"], "msMax": base["msMax"],
            "rows": base["rows"]}


def run_provider(endpoint, model, items):
    H.MODEL = model
    t0 = time.time()
    out = {"intent": H.intent_eval(endpoint, items["intent"]),
           "monitorLLMOnly": H.monitor_eval(endpoint, items["monitor"]),
           "monitorRulesPlusLLM": monitor_mixed(endpoint, items["monitor"]),
           "explainGuarded": explain_guarded(endpoint, items["explain"])}
    out["seconds"] = round(time.time() - t0)
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--local", default="http://127.0.0.1:8080/v1")
    p.add_argument("--api-endpoint")
    p.add_argument("--api-model")
    p.add_argument("--set", default=str(H.HERE / "heldout.json"))
    p.add_argument("--skip-local", action="store_true")
    p.add_argument("--out")
    a = p.parse_args()
    items = json.loads(Path(a.set).read_text(encoding="utf-8"))
    result = {}
    if a.api_endpoint:
        try:
            result["api"] = dict(model=a.api_model, **run_provider(a.api_endpoint, a.api_model, items))
        except Exception as exc:  # report, keep going with local
            result["api"] = {"error": f"{type(exc).__name__}: {exc}"[:300]}
    if not a.skip_local:
        result["local"] = dict(model="qwen2.5-3b-instruct-q4_k_m", **run_provider(a.local, "local", items))
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
