# Task spec: LLM agent roles (handoff B-1) with token-saving design

- Worktree / branch: /home/parks/hsk-wt/llm / claude/llm-agent, base dff0680. Measurement scripts are already copied into scripts/llm/ (untracked; keep them).
- Goal: the proposal's LLM roles exist on the real entry points, with every LLM output passing deterministic rules before it can reach a signature, and with the fewest tokens per user action. The LLM never executes anything.

## Design decisions already made (do not change)
1. `backend/app/agent/llm.py` — one OpenAI-compatible chat client (httpx).
   - Config from env only: `HSK_LLM_PRIMARY_URL` (default https://generativelanguage.googleapis.com/v1beta/openai), `HSK_LLM_PRIMARY_MODEL` (default gemini-flash-lite-latest), `HSK_LLM_API_KEY` (read from env; never logged, never written to any file, never returned by any API), `HSK_LLM_LOCAL_URL` (default http://127.0.0.1:8080/v1).
   - Order of attempts per call: primary (timeout 4 s) then local (timeout 10 s) then the rule result. No retries. Each response says which one answered: `source` in {"gemini","local","rule"}.
   - Concurrency 1 (semaphore); if 4 requests are already waiting, answer immediately with the rule result and `busy: true`.
   - LRU cache (256 entries) keyed by (task, normalized input). A cache hit makes no call.
   - Privacy: a call marked `sensitive=True` (anything institutional) must never go to the primary URL; it may only use local or rule. Institutional calls carry status codes and counts only, never prices or quantities of a specific order.
   - `max_tokens`: intent 120, monitor 20, explain 160. Structured JSON schema output (`response_format` json_schema) for intent and monitor.
   - The existing `LocalPlanner` and `/agent/ask` keep working; only make its hard-coded 127.0.0.1:11434 come from `OLLAMA_HOST` (default unchanged).
2. Intent agent `backend/app/agent/intent_llm.py`, endpoint `POST /agent/intent {text}` returns a draft only.
   - Rule first: run the existing `parse_user_intent`. If side, whskAmount and (price with priceRelation, or explicitly no price) are all found and the text has no Korean number words (천, 만, 백, 오, 이, 삼 …), no relative amounts (절반, 전부, 다, all, half, some) and no bound phrases the regex does not cover, return the rule draft with `llmCalls: 0`.
   - Otherwise call the LLM with the prompt and 3 examples from `scripts/llm/accuracy.py` (`FEW_SHOT_SYSTEM`, `SHOTS`) moved into the backend module (the script may import it back).
   - Validate: schema; hours must be a whole number else null; amounts and prices positive decimals.
   - Cross-check: for every field where the regex has a value that differs from the LLM value, add the field to `flagged`. For `side`, if the regex found no side but the LLM returned one, add `side` to `inferred`. The draft carries `fields`, `flagged`, `inferred`, `source`, `llmCalls`, `latencyMs`, `requiresConfirmation: true`.
3. Monitoring agent `backend/app/agent/monitor.py`, endpoint `POST /agent/monitor {orderId}`.
   - Build the status summary server-side from the order store: orderState, secondsToExpiry, lastSubmission {receipt: null|success|reverted}, approvals {partialFill, dexFallback}, matchAvailable, quoteAgeSeconds, quoteMaxAgeSeconds.
   - `rule_actions(status)` exactly as in `scripts/llm/mixed_eval.py` decides the allowed actions. If one action is allowed, return it with no LLM call. If more than one, the LLM chooses among only those (enum restricted).
   - The LLM writes one Korean sentence of reason. The response never triggers an action; it is a suggestion shown to the user.
4. Explanation `backend/app/agent/explain.py`, endpoint `POST /agent/explain {orderId}`.
   - Build facts with units from stored data, render a fixed Korean template first. Then optionally ask the LLM to rephrase.
   - Use the LLM text only if it passes the guard from `scripts/llm/mixed_eval.py` (no number absent from the facts, required numbers present, no Chinese/Japanese characters, no unit 원). Otherwise return the template. Response carries `text`, `source`, `guardPassed`.
5. Trace: each endpoint emits through `backend/app/trace.py` (do not edit that file) with one trace id: `AI_PROPOSAL` (source, llmCalls, latencyMs, token usage), `RULE_CHECK` (flagged, inferred, allowed actions or guard result), and the user's later decision when it is known.
6. Frontend: the screens in the reference demo stay exactly as they are. Allowed additions only:
   - Retail conditional-order form (`Preorders.tsx`, `RetailPreorder`): one button "문장으로 입력". Clicking it shows one single-line text input with a "초안 만들기" button in the same row. The draft fills the existing fields; flagged and inferred fields get a one-line note under the form ("확인 필요: …"). The user still presses the existing Review order and signs.
   - Each order card in "Your conditional orders" (retail and institutional): one small "AI 설명" button. Clicking it shows one line under the card: the monitor suggestion for open orders, the explanation for finished ones, plus the source label (Gemini / 로컬 / 규칙).
   - Loading indicators while a request is in flight.
   - Put new UI code in new files (`frontend/src/IntentAssist.tsx`, `frontend/src/AgentNote.tsx`); `Preorders.tsx` gets only the mount lines. Do not touch `DualMarket.tsx`. Do not change existing text, layout, colors or element order.
7. Comparison evidence (build criterion 6): `make llm-eval` runs the held-out set (`scripts/llm/heldout.json`) through the backend modules themselves (not script copies) for rule-only, local-only, gemini-only and the shipped mixed pipeline, and writes `reports/dual-market/llm-comparison.json` and `.md` with accuracy, unflagged critical errors, latency, LLM calls and tokens per task. It runs without a key (gemini columns marked "not run").

## Allowed files
backend/app/agent/*, backend/app/api/main.py (endpoint registration only), backend/tests/test_agent_*.py, frontend/src/IntentAssist.tsx, frontend/src/AgentNote.tsx, frontend/src/Preorders.tsx (mount lines only), frontend/src/engine.ts (request helpers only), frontend/src/dual.css (append only), tests/e2e/agent-assist.spec.cjs, scripts/llm/*, Makefile (llm-eval target), docs/dual-market/LLM.md, reports/dual-market/llm-comparison.*, .env.example (variable names only, no values).

## Forbidden
Deleting or skipping tests; editing ~/hsk-tools; new dependencies; commits or pushes; any network call in tests (use httpx.MockTransport); any API key in files or logs; changing existing UI text or layout; touching institutional or retail execution code.

## Acceptance tests (must fail on base, pass after)
- `backend/tests/test_agent_llm.py`, run with `.runtime/venv/bin/python -m pytest -q backend/tests/test_agent_llm.py`. Must cover: rule-first skip (0 calls); cache hit (no second call); primary timeout then local then rule; sensitive call never reaches the primary URL; flagged and inferred logic on at least 6 sentences from heldout.json; rule_actions table for all 10 monitor items; explain guard rejecting an invented number, a Chinese character and the unit 원; the API key never appears in any response body or trace event.
- `tests/e2e/agent-assist.spec.cjs`, run with `cd frontend && npx playwright test agent-assist`. Must cover: "문장으로 입력" fills the form through the rule path with no LLM server running and shows the 규칙 label; "AI 설명" shows one line on a card; all existing e2e tests unchanged.

## Process
- Heavy commands only through `hsk-heavy <cmd>`.
- Done means `hsk-heavy python3 ~/hsk-tools/gate.py ~/hsk-wt/llm ~/hsk-tools/specs/llm.json` prints PASS; paste its JSON. If an interface change forces a test rename, list `old -> new`.
- Report (English, under 600 words): files changed, design deviations (should be none; if forced, explain), before/after outputs of the acceptance tests, full-suite counts, the llm-eval table, open questions.
