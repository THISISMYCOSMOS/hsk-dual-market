# LLM comparison (2026-12-01T00:38:56+00:00)

Held-out set: scripts/llm/heldout.json (intent 30, monitor 10, explain 6 items).
Rule only uses the regex parser, the monitor rules and a generic template. LLM-only columns ask the model on every item with no rule-first skip and no rule restriction on actions, so their errors are not filtered. Mixed is the shipped pipeline (rule first, Gemini, then local, then rule). The monitor rule table was written after this set was seen: its score is a rule check, not an independent measurement. Items answered without fallback counts items where the model (or, for rule-solved items, the rule) produced the answer; the rest fell back to the rule result because the model call failed.

| Task / metric | Rule only | Local LLM only | Gemini only | Mixed (shipped) |
|---|---|---|---|---|
| Intent: field accuracy | 112/180 | 166/180 | 179/180 | 179/180 |
| Intent: sentences fully correct | 5/30 | 17/30 | 29/30 | 29/30 |
| Intent: unflagged critical errors | 49 | 10 | 1 | 1 |
| Intent: unflagged side errors | 15 | 2 | 1 | 1 |
| Intent: LLM fallbacks to rule | 0 | 0 | 0 | 0 |
| Intent: failed calls (provider: error class, HTTP status) | none | none | none | none |
| Intent: LLM calls per item | 0.0 | 1.0 | 1.0 | 0.9 |
| Intent: tokens per item | 0.0 | 547.7 | 494.7 | 445.0 |
| Intent: latency p50 / max ms | 0 / 0 | 2822 / 7955 | 975 / 2015 | 961 / 3235 |
| Monitor: correct | 10/10 | 2/10 | 3/10 | 10/10 |
| Monitor: resubmission-type mistakes | 0 | 3 | 3 | 0 |
| Monitor: LLM fallbacks to rule | 0 | 0 | 10 | 1 |
| Monitor: failed calls (provider: error class, HTTP status) | none | none | none | none |
| Monitor: LLM calls per item | 0.0 | 1.0 | 1.0 | 0.1 |
| Monitor: tokens per item | 0.0 | 267.3 | 250.0 | 27.5 |
| Monitor: latency p50 / max ms | 0 / 0 | 1270 / 3106 | 843 / 1054 | 0 / 1758 |
| Explain: LLM text passed guard | 0/6 | 2/6 | 5/6 | 2/6 |
| Explain: bad text shown to user | 0 | 4 | 1 | 0 |
| Explain: LLM fallbacks to template | 0 | 0 | 0 | 0 |
| Explain: failed calls (provider: error class, HTTP status) | none | none | none | gemini: ReadTimeout x5 |
| Explain: LLM calls per item | 0.0 | 1.0 | 1.0 | 1.833 |
| Explain: tokens per item | 0.0 | 218.0 | 216.3 | 217.2 |
| Explain: latency p50 / max ms | 0 / 0 | 3797 / 4083 | 885 / 1041 | 6706 / 7312 |
