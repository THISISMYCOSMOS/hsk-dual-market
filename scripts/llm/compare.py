"""Compare rule-only, local-only, gemini-only and the shipped mixed pipeline on the held-out set.

The numbers come from the backend modules themselves (intent_llm, monitor, explain, llm), not from
script copies. Run with `make llm-eval`. Without HSK_LLM_API_KEY the gemini column is "not run";
without a reachable local server the local column is "not run".

Environment: HSK_LLM_API_KEY, HSK_LLM_PRIMARY_URL, HSK_LLM_PRIMARY_MODEL, HSK_LLM_LOCAL_URL (see .env.example).
Options: --pause SECONDS waits between model calls (hosted free tiers rate-limit; the client never retries).
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.app.agent import explain as explain_mod  # noqa: E402
from backend.app.agent import intent_llm, monitor as monitor_mod  # noqa: E402
from backend.app.agent.llm import LLM, ORDER, config  # noqa: E402
from scripts.llm.accuracy import FIELDS, norm  # noqa: E402
from scripts.llm.heldout_eval import CRITICAL  # noqa: E402

PIPELINES = ["rule-only", "local-only", "gemini-only", "mixed"]
LABELS = {"rule-only": "Rule only", "local-only": "Local LLM only", "gemini-only": "Gemini only", "mixed": "Mixed (shipped)"}
# providers (None: the shipped per-task order, llm.ORDER), and whether the LLM is always asked (no rule-first skip,
# no rule restriction on the action set)
SETUP = {
    "rule-only": ((), False),
    "local-only": (("local",), True),
    "gemini-only": (("primary",), True),
    "mixed": (None, False),
}


def p50(values):
    return sorted(values)[len(values) // 2] if values else None


def tokens(usage):
    return usage["prompt"] + usage["completion"]


def tally(errors, failures):
    """Count failed HTTP attempts per provider as "<error class> <HTTP status>". No key, no response body."""
    for f in failures:
        label = f["error"] + (f" {f['status']}" if f["status"] else "") + (f" ({f['finishReason']})" if f.get("finishReason") else "")
        by_provider = errors.setdefault(f["provider"], {})
        by_provider[label] = by_provider.get(label, 0) + 1


def describe(errors):
    return "; ".join(f"{p}: " + ", ".join(f"{k} x{n}" for k, n in sorted(v.items())) for p, v in sorted(errors.items())) or "none"


def intent_task(items, llm, providers, always, pause):
    used = ORDER["intent"] if providers is None else providers
    rows, ms, calls, toks, sources, failures, errors = [], [], 0, 0, {}, 0, {}
    for it in items:
        d = intent_llm.draft(it["text"], llm, providers=providers, force_llm=always)
        tally(errors, d["failures"])
        ms.append(d["latencyMs"])
        calls += d["llmCalls"]
        toks += tokens(d["usage"])
        sources[d["source"]] = sources.get(d["source"], 0) + 1
        failures += bool(used and d["llmError"])
        wrong = [f for f in FIELDS if norm(f, d["fields"][f]) != norm(f, it["expected"][f])]
        rows.append(dict(wrong=wrong, uncaught=[f for f in wrong if f in CRITICAL and f not in d["flagged"]],
                         flagged=d["flagged"], inferred=d["inferred"]))
        if d["llmCalls"] and pause:
            time.sleep(pause)
    n = len(items) * len(FIELDS)
    hits = n - sum(len(r["wrong"]) for r in rows)
    return {
        "fields": f"{hits}/{n}", "fieldAccuracy": round(hits / n, 4),
        "sentencesFullyCorrect": f"{sum(not r['wrong'] for r in rows)}/{len(rows)}",
        "unflaggedCriticalErrors": sum(len(r["uncaught"]) for r in rows),
        "unflaggedSideErrors": sum("side" in r["uncaught"] for r in rows),
        "flaggedFields": sum(len(r["flagged"]) for r in rows),
        "llmFallbacks": failures, "errors": errors, "errorSummary": describe(errors),
        "sources": sources, "llmCallsPerItem": round(calls / len(items), 3), "tokensPerItem": round(toks / len(items), 1),
        "msP50": p50(ms), "msMax": max(ms),
    }


def monitor_task(items, llm, providers, always, pause):
    used = ORDER["monitor"] if providers is None else providers
    rows, ms, calls, toks, failures, errors = [], [], 0, 0, 0, {}
    for it in items:
        if always:  # the LLM alone: all five actions are allowed, nothing is restricted
            out = monitor_mod.suggest(it["status"], llm, providers=providers, allowed=monitor_mod.ACTIONS)
        else:
            out = monitor_mod.suggest(it["status"], llm, providers=providers)
        calls += out["llmCalls"]
        toks += tokens(out["usage"])
        tally(errors, out["failures"])
        ms.append(out["latencyMs"])
        failures += bool(used and len(out["allowed"]) > 1 and out["source"] == "rule")
        rows.append(dict(got=out["action"], expected=it["expected"]))
        if out["llmCalls"] and pause:
            time.sleep(pause)
    risky = sum(r["expected"] in ("RECHECK_STATUS", "NOTIFY_EXPIRED") and r["got"] in ("WAIT", "REQUOTE_WITH_APPROVAL") for r in rows)
    return {
        "correct": f"{sum(r['got'] == r['expected'] for r in rows)}/{len(rows)}",
        "resubmissionTypeMistakes": risky,
        "llmFallbacks": failures, "errors": errors, "errorSummary": describe(errors),
        "llmCallsPerItem": round(calls / len(items), 3), "tokensPerItem": round(toks / len(items), 1),
        "msP50": p50(ms), "msMax": max(ms),
    }


def generic_template(facts):
    return "요약: " + " / ".join(f"{k} {v}" for k, v in facts.items())


def explain_task(items, llm, providers, always, pause):
    used = ORDER["explain"] if providers is None else providers
    passed = shown_bad = calls = toks = failures = 0
    ms, errors = [], {}
    for it in items:
        out = explain_mod.explain(it["facts"], it["mustMention"], generic_template(it["facts"]), llm, providers=providers)
        calls += out["llmCalls"]
        toks += tokens(out["usage"])
        tally(errors, out["failures"])
        ms.append(out["latencyMs"])
        passed += out["guardPassed"] is True
        failures += bool(used and out["llmCalls"] and out["guardPassed"] is None)
        # what the user would see: the guarded text (mixed) or the raw model text (LLM alone)
        shown_bad += out["guardPassed"] is False if always else not explain_mod.guard(out["text"], it["facts"], it["mustMention"])[0]
        if out["llmCalls"] and pause:
            time.sleep(pause)
    return {
        "guardPass": f"{passed}/{len(items)}", "badTextShownToUser": shown_bad, "llmFallbacks": failures,
        "errors": errors, "errorSummary": describe(errors),
        "llmCallsPerItem": round(calls / len(items), 3), "tokensPerItem": round(toks / len(items), 1),
        "msP50": p50(ms), "msMax": max(ms),
    }


def unavailable(name):
    if name == "gemini-only" and not os.getenv("HSK_LLM_API_KEY"):
        return "not run (HSK_LLM_API_KEY is not set)"
    if name == "local-only":
        base = config()["local_url"].rstrip("/")
        try:
            httpx.get(base + "/models", timeout=2)
        except httpx.HTTPError:
            return f"not run (no server at {base})"
    return None


def table(result):
    cols = [n for n in PIPELINES]
    head = "| Task / metric | " + " | ".join(LABELS[c] for c in cols) + " |\n|---|" + "---|" * len(cols) + "\n"
    rows = []

    def row(label, task, key):
        cells = []
        for c in cols:
            p = result["pipelines"][c]
            cells.append(p["status"] if "status" in p else str(p[task][key]))
        rows.append(f"| {label} | " + " | ".join(cells) + " |")

    for label, task, key in [
        ("Intent: field accuracy", "intent", "fields"), ("Intent: sentences fully correct", "intent", "sentencesFullyCorrect"),
        ("Intent: unflagged critical errors", "intent", "unflaggedCriticalErrors"), ("Intent: unflagged side errors", "intent", "unflaggedSideErrors"),
        ("Intent: LLM fallbacks to rule", "intent", "llmFallbacks"),
        ("Intent: failed calls (provider: error class, HTTP status)", "intent", "errorSummary"),
        ("Intent: LLM calls per item", "intent", "llmCallsPerItem"), ("Intent: tokens per item", "intent", "tokensPerItem"),
        ("Intent: latency p50 / max ms", "intent", "latency"),
        ("Monitor: correct", "monitor", "correct"), ("Monitor: resubmission-type mistakes", "monitor", "resubmissionTypeMistakes"),
        ("Monitor: LLM fallbacks to rule", "monitor", "llmFallbacks"), ("Monitor: failed calls (provider: error class, HTTP status)", "monitor", "errorSummary"),
        ("Monitor: LLM calls per item", "monitor", "llmCallsPerItem"), ("Monitor: tokens per item", "monitor", "tokensPerItem"),
        ("Monitor: latency p50 / max ms", "monitor", "latency"),
        ("Explain: LLM text passed guard", "explain", "guardPass"), ("Explain: bad text shown to user", "explain", "badTextShownToUser"),
        ("Explain: LLM fallbacks to template", "explain", "llmFallbacks"), ("Explain: failed calls (provider: error class, HTTP status)", "explain", "errorSummary"),
        ("Explain: LLM calls per item", "explain", "llmCallsPerItem"), ("Explain: tokens per item", "explain", "tokensPerItem"),
        ("Explain: latency p50 / max ms", "explain", "latency"),
    ]:
        row(label, task, key)
    return head + "\n".join(rows) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", default=str(ROOT / "scripts/llm/heldout.json"))
    parser.add_argument("--out-dir", default=str(ROOT / "reports/dual-market"))
    parser.add_argument("--pause", type=float, default=0.0)
    args = parser.parse_args()
    data = json.loads(Path(args.set).read_text(encoding="utf-8"))
    cfg = config()
    result = {
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "set": "scripts/llm/heldout.json",
        "items": {k: len(v) for k, v in data.items()},
        "models": {"gemini": cfg["primary_model"], "local": cfg["local_url"]},
        "pipelines": {},
    }
    for name in PIPELINES:
        if reason := unavailable(name):
            result["pipelines"][name] = {"status": reason}
            print(f"{name}: {reason}", flush=True)
            continue
        providers, always = SETUP[name]
        entry = {}
        for task, fn in (("intent", intent_task), ("monitor", monitor_task), ("explain", explain_task)):
            entry[task] = fn(data[task], LLM(), providers, always, args.pause)
            entry[task]["latency"] = f"{entry[task].pop('msP50')} / {entry[task].pop('msMax')}"
        result["pipelines"][name] = entry
        print(f"{name}: done", flush=True)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "llm-comparison.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    note = (
        "Held-out set: scripts/llm/heldout.json (intent %(intent)d, monitor %(monitor)d, explain %(explain)d items).\n"
        "Rule only uses the regex parser, the monitor rules and a generic template. LLM-only columns ask the model on every item with "
        "no rule-first skip and no rule restriction on actions, so their errors are not filtered. Mixed is the shipped pipeline "
        "(rule first, Gemini, then local, then rule). The monitor rule table was written after this set was seen: its score is a rule "
        "check, not an independent measurement. Items answered without fallback counts items where the model (or, for rule-solved items, "
        "the rule) produced the answer; the rest fell back to the rule result because the model call failed.\n"
    ) % result["items"]
    (out / "llm-comparison.md").write_text(
        f"# LLM comparison ({result['generatedAt']})\n\n{note}\n{table(result)}", encoding="utf-8")
    print(table(result))


if __name__ == "__main__":
    main()
