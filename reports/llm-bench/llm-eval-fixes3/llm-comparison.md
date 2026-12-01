# LLM comparison (2026-12-01T07:06:57+00:00)

Held-out set: scripts/llm/heldout.json (intent 30, monitor 10, explain 6 items).
Rule only uses the regex parser, the monitor rules and a generic template. LLM-only columns ask the model on every item with no rule-first skip and no rule restriction on actions, so their errors are not filtered. Mixed is the shipped pipeline (rule first, Gemini, then local, then rule). The monitor rule table was written after this set was seen: its score is a rule check, not an independent measurement. Items answered without fallback counts items where the model (or, for rule-solved items, the rule) produced the answer; the rest fell back to the rule result because the model call failed.

| Task / metric | Rule only | Local LLM only | Gemini only | Mixed (shipped) |
|---|---|---|---|---|
| Intent: field accuracy | 112/180 | 166/180 | 179/180 | 179/180 |
| Intent: sentences fully correct | 5/30 | 17/30 | 29/30 | 29/30 |
| Intent: unflagged critical errors | 49 | 10 | 1 | 1 |
| Intent: unflagged side errors | 15 | 2 | 1 | 1 |
| Intent: LLM fallbacks to rule | 0 | 1 | 0 | 0 |
| Intent: failed calls (provider: error class, HTTP status) | none | local: ReadTimeout x1 | none | none |
| Intent: LLM calls per item | 0.0 | 1.0 | 1.0 | 0.9 |
| Intent: tokens per item | 0.0 | 529.4 | 494.7 | 443.6 |
| Intent: latency p50 / max ms | 0 / 0 | 4367 / 10001 | 1955 / 3882 | 1292 / 4139 |
| Monitor: correct | 10/10 | 2/10 | 7/10 | 10/10 |
| Monitor: resubmission-type mistakes | 0 | 3 | 0 | 0 |
| Monitor: LLM fallbacks to rule | 0 | 0 | 0 | 0 |
| Monitor: failed calls (provider: error class, HTTP status) | none | none | none | none |
| Monitor: LLM calls per item | 0.0 | 1.0 | 1.0 | 0.1 |
| Monitor: tokens per item | 0.0 | 267.3 | 258.2 | 29.0 |
| Monitor: latency p50 / max ms | 0 / 0 | 2272 / 4910 | 2876 / 4229 | 0 / 972 |
| Explain: LLM text passed guard | 0/6 | 2/6 | 3/6 | 3/6 |
| Explain: bad text shown to user | 0 | 4 | 1 | 0 |
| Explain: LLM fallbacks to template | 0 | 0 | 2 | 0 |
| Explain: failed calls (provider: error class, HTTP status) | none | none | gemini: ReadTimeout x2 | none |
| Explain: LLM calls per item | 0.0 | 1.0 | 1.0 | 1.0 |
| Explain: tokens per item | 0.0 | 218.0 | 161.5 | 215.2 |
| Explain: latency p50 / max ms | 0 / 0 | 6517 / 6967 | 4867 / 8001 | 1639 / 2271 |
