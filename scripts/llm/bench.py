"""Does a local LLM slow the HSK app down on this machine?

Three subcommands, run at the same time against one shared start time:

  probe   (WSL, repo venv)  sends institutional preview orders to the running app
                            and records each request's latency and WSL memory.
  load    (any OS, stdlib)  sends realistic LLM requests (intent JSON, explanation)
                            to an OpenAI-compatible server during the middle phase.
  report  (any OS, stdlib)  merges both logs and applies the pass rule.

Schedule (seconds from --start): A [0, idle) app only, B [idle, idle+load) app + LLM,
C [idle+load, idle+load+idle) app only again.

Pass rule (fixed before measuring):
  - zero probe errors and zero LLM errors
  - app latency p50 and p95 in phase B <= 1.2 x phase A
  - LLM intent latency p95 <= 8 s (the planned agent timeout)
"""

import argparse
import json
import os
import platform
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

INTENT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["side", "whskAmount", "price", "priceRelation", "hours", "allowPartial"],
    "properties": {
        "side": {"enum": ["BUY", "SELL", None]},
        "whskAmount": {"type": ["string", "null"]},
        "price": {"type": ["string", "null"]},
        "priceRelation": {"enum": ["이상", "이하", None]},
        "hours": {"type": ["string", "null"]},
        "allowPartial": {"type": ["boolean", "null"]},
    },
}

INTENT_SYSTEM = (
    "Convert the user's trading request into JSON. Fields: side (BUY or SELL), "
    "whskAmount (WHSK quantity as a decimal string), price (USDT per WHSK as a decimal string), "
    "priceRelation (이상 for a minimum, 이하 for a maximum), hours (order lifetime in hours), "
    "allowPartial (true or false). Use null for anything the user did not state. Never guess."
)

INTENTS = [
    "WHSK 1,000개를 0.081 USDT 이상에 팔아줘. 2시간 동안 유효하고 부분 체결은 안 돼.",
    "600 WHSK 사고 싶어. 개당 0.082 USDT 이하로, 부분 체결도 허용해.",
    "sell 250 WHSK, minimum 0.0795 USDT, valid for 1 hour",
    "WHSK 천 개 매도, 가격은 0.08 USDT보다 낮으면 안 됨",
    "가진 WHSK 절반만 팔고 싶은데 3시간 안에 체결되면 좋겠어",
    "WHSK 400개 매수 주문 넣어줘",
]

EXPLAIN_SYSTEM = (
    "Explain the trade result to the user in 2-4 Korean sentences. "
    "Use only numbers that appear in the data. Do not add numbers."
)

EXPLAIN_DATA = [
    {"side": "Sell", "qty": 10000, "route": [{"peer": "B", "qty": 6000, "price": 99.9}, {"peer": "C", "qty": 4000, "price": 99.8}],
     "proceeds": 998600, "bestSingleCounterparty": {"peer": "D", "proceeds": 996000}, "notDisclosedTo": ["D", "E"]},
    {"side": "Sell", "qty": 1000, "direct": 600, "dex": 400, "sellerSaving": 0.154997, "buyerSaving": 0.154997, "gasPaidBy": "each user"},
    {"status": "NO_FILL", "reason": "NET_SAVING_BELOW_MINIMUM", "fallback": "wait", "retries": 0},
]


def pct(values, q):
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def write(fh, record):
    fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    fh.flush()


def wait_until(t):
    while (d := t - time.time()) > 0:
        time.sleep(min(d, 0.5))


def phase_of(t, start, idle, load):
    x = t - start
    if x < idle:
        return "A"
    if x < idle + load:
        return "B"
    if x < idle + load + idle:
        return "C"
    return None


# ---------------------------------------------------------------- probe (WSL)

def wsl_mem_mb():
    info = {}
    with open("/proc/meminfo") as f:
        for line in f:
            k, v = line.split(":")
            info[k] = int(v.split()[0]) // 1024
    return {"availMB": info["MemAvailable"], "swapUsedMB": info["SwapTotal"] - info["SwapFree"]}


def probe(args):
    sys.path.insert(0, str(ROOT))
    import httpx
    from eth_account import Account
    from backend.app.institutional.demo import PEERS, SELL_FLOOR, intent
    from backend.app.institutional.private import seal, signed

    base = args.app.rstrip("/") + "/engine/institutional"
    end = args.start + args.idle * 2 + args.load
    client = httpx.Client(timeout=30)
    with open(args.out, "w", encoding="utf-8") as fh:
        write(fh, {"kind": "meta", "role": "probe", "app": args.app, "start": args.start,
                   "idle": args.idle, "load": args.load, "network": client.get(base + "/execution").json()["network"]})
        wait_until(args.start)
        while time.time() < end:
            t0 = time.time()
            rec = {"kind": "probe", "t": t0}
            try:
                who = Account.create()
                s = client.post(base + "/sessions", json={"signer": who.address, "purpose": "preview"})
                s.raise_for_status()
                d = s.json()
                order = intent(d["scope"], "A", "Sell", 10000, SELL_FLOOR, d["expires"],
                               peers=list(PEERS), routes=["Institution", "Market Maker"], rfq=["D", "E"])
                env = seal(signed(order, who), d["publicKey"]).hex()
                t1 = time.time()
                r = client.post(base + "/route", json={"ciphertext": env},
                                headers={"Authorization": "Bearer " + d["token"]})
                r.raise_for_status()
                t2 = time.time()
                rec.update(ok=True, totalMs=(t2 - t0) * 1000, routeMs=(t2 - t1) * 1000,
                           status=r.json().get("status"))
            except Exception as exc:  # recorded, counted as failure
                rec.update(ok=False, error=f"{type(exc).__name__}: {exc}"[:200])
            rec.update(wsl_mem_mb())
            write(fh, rec)
            time.sleep(args.gap)


# ---------------------------------------------------------------- load (LLM)

def chat(base, model, messages, schema, timeout):
    body = {"model": model, "messages": messages, "temperature": 0, "max_tokens": 200}
    if schema:
        body["response_format"] = {"type": "json_schema",
                                   "json_schema": {"name": "intent", "strict": True, "schema": schema}}
    headers = {"Content-Type": "application/json"}
    if key := os.getenv("HSK_LLM_API_KEY"):  # only for hosted APIs; never stored in the repo
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(base.rstrip("/") + "/chat/completions", json.dumps(body).encode(), headers)
    for attempt in range(4):  # hosted free tiers rate-limit: back off on 429 only
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 503) or attempt == 3:
                raise RuntimeError(f"HTTP {exc.code}: {exc.read()[:300]!r}") from None
            time.sleep(15 * (attempt + 1))


def load(args):
    jobs = [("intent", INTENT_SYSTEM, text, INTENT_SCHEMA) for text in INTENTS]
    jobs += [("explain", EXPLAIN_SYSTEM, json.dumps(d, ensure_ascii=False), None) for d in EXPLAIN_DATA]
    begin, end = args.start + args.idle, args.start + args.idle + args.load
    with open(args.out, "w", encoding="utf-8") as fh:
        write(fh, {"kind": "meta", "role": "load", "endpoint": args.endpoint, "model": args.model,
                   "runtime": args.runtime, "os": platform.platform(), "cpu": platform.processor()})
        # warm-up before the window so model loading is not counted as app interference
        chat(args.endpoint, args.model, [{"role": "user", "content": "ok"}], None, 120)
        wait_until(begin)
        i = 0
        while time.time() < end:
            task, system, user, schema = jobs[i % len(jobs)]
            i += 1
            t0 = time.time()
            rec = {"kind": "llm", "task": task, "t": t0}
            try:
                out = chat(args.endpoint, args.model,
                           [{"role": "system", "content": system}, {"role": "user", "content": user}],
                           schema, args.timeout)
                t1 = time.time()
                content = out["choices"][0]["message"]["content"]
                usage = out.get("usage", {})
                valid = None
                if schema:
                    try:
                        valid = set(json.loads(content)) == set(schema["required"])
                    except ValueError:
                        valid = False
                rec.update(ok=True, end=t1, ms=(t1 - t0) * 1000, completionTokens=usage.get("completion_tokens"),
                           tokPerS=(out.get("timings") or {}).get("predicted_per_second"), schemaValid=valid,
                           output=content[:300])
            except Exception as exc:
                rec.update(ok=False, end=time.time(), error=f"{type(exc).__name__}: {exc}"[:200])
            write(fh, rec)


# ---------------------------------------------------------------- report

def read(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def report(args):
    probe_rows, llm_rows = read(args.probe), read(args.llm)
    pm = next(r for r in probe_rows if r["kind"] == "meta")
    lm = next(r for r in llm_rows if r["kind"] == "meta")
    start, idle, ld = pm["start"], pm["idle"], pm["load"]
    probes = [r for r in probe_rows if r["kind"] == "probe"]
    llms = [r for r in llm_rows if r["kind"] == "llm"]
    phases = {}
    for p in probes:
        ph = phase_of(p["t"], start, idle, ld)
        if ph:
            phases.setdefault(ph, []).append(p)

    def stat(rows, key):
        v = [r[key] for r in rows if r.get("ok")]
        return {"n": len(rows), "errors": sum(not r.get("ok") for r in rows),
                "p50": pct(v, 0.5), "p95": pct(v, 0.95), "max": max(v) if v else None}

    summary = {
        "app": pm["app"], "network": pm["network"], "llmRuntime": lm["runtime"], "model": lm["model"],
        "phases": {ph: {"totalMs": stat(rows, "totalMs"), "routeMs": stat(rows, "routeMs"),
                        "wslAvailMBmin": min(r["availMB"] for r in rows),
                        "wslSwapMBmax": max(r["swapUsedMB"] for r in rows)}
                   for ph, rows in sorted(phases.items())},
        "llm": {task: dict(stat([r for r in llms if r["task"] == task], "ms"),
                           tokPerS=statistics.median([r["tokPerS"] for r in llms if r["task"] == task and r.get("tokPerS")] or [0]),
                           schemaValid=sum(1 for r in llms if r["task"] == task and r.get("schemaValid")))
                for task in ("intent", "explain")},
    }
    a, b = summary["phases"].get("A"), summary["phases"].get("B")
    # Outliers: probe requests slower than 2 x phase-A p95, split by whether an LLM call overlapped them.
    spans = [(r["t"], r["end"]) for r in llms]
    limit = 2 * a["totalMs"]["p95"]
    outliers = {"thresholdMs": limit, "withLlmInFlight": 0, "withoutLlm": 0, "samples": []}
    for p in probes:
        if not p.get("ok") or p["totalMs"] <= limit:
            continue
        p_end = p["t"] + p["totalMs"] / 1000
        overlap = any(s < p_end and e > p["t"] for s, e in spans)
        outliers["withLlmInFlight" if overlap else "withoutLlm"] += 1
        outliers["samples"].append({"phase": phase_of(p["t"], start, idle, ld), "ms": round(p["totalMs"]),
                                    "secondsFromStart": round(p["t"] - start, 1), "llmInFlight": overlap})
    summary["outliers"] = outliers
    checks = {
        "noProbeErrors": all(v["totalMs"]["errors"] == 0 for v in summary["phases"].values()),
        "noLlmErrors": all(v["errors"] == 0 for v in summary["llm"].values()),
        "p50WithinX1.2": b["totalMs"]["p50"] <= 1.2 * a["totalMs"]["p50"],
        "p95WithinX1.2": b["totalMs"]["p95"] <= 1.2 * a["totalMs"]["p95"],
        "intentP95Under8s": (summary["llm"]["intent"]["p95"] or 1e9) <= 8000,
    }
    summary["checks"] = checks
    summary["verdict"] = "PASS" if all(checks.values()) else "FAIL"
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("probe", "load"):
        s = sub.add_parser(name)
        s.add_argument("--start", type=float, required=True, help="shared epoch seconds")
        s.add_argument("--idle", type=float, default=60)
        s.add_argument("--load", type=float, default=120)
        s.add_argument("--out", required=True)
    sub.choices["probe"].add_argument("--app", default="http://127.0.0.1:5193")
    sub.choices["probe"].add_argument("--gap", type=float, default=0.2)
    sub.choices["load"].add_argument("--endpoint", default=os.getenv("HSK_LLM_BASE_URL", "http://127.0.0.1:8080/v1"))
    sub.choices["load"].add_argument("--model", default=os.getenv("HSK_LLM_MODEL", "local"))
    sub.choices["load"].add_argument("--runtime", default="llama.cpp")
    sub.choices["load"].add_argument("--timeout", type=float, default=60)
    r = sub.add_parser("report")
    r.add_argument("--probe", required=True)
    r.add_argument("--llm", required=True)
    r.add_argument("--out")
    args = p.parse_args()
    {"probe": probe, "load": load, "report": report}[args.cmd](args)


if __name__ == "__main__":
    main()
