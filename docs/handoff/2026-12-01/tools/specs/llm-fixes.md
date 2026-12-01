# Task spec: fix independent-review findings on the LLM roles (base 0c2d991)

Worktree /home/parks/hsk-wt/llm, branch claude/llm-agent. Gate base is 0c2d991, so every new test must FAIL on 0c2d991 for the behavior reason (not an import error) and PASS after.
The original contract `specs/llm.md` still applies (UI: only the two buttons and loading states; no API key anywhere; no network in tests).

## Findings to fix and the required behavior
1. Rule-first shortcut must not fire when the regex can misread the sentence. Do not take the shortcut (call the LLM path) if the text contains any of: a digit immediately followed by 십/백/천/만/억; a Korean numeral word for a quantity (e.g. 오백, 삼천, 이만 오천, 천 개) — careful: 이상/이하/이내 are bound words, not numerals; a decimal before 시간 (1.5시간); 분 or 일 durations; correction words (아니고, 말고, 대신, 정정, 아니라). Required test sentences, each must end with the correct value or a flagged field, never a silent wrong value:
   - "WHSK 2만개 매도, 0.08 USDT 이상" → no shortcut; with a stub LLM answering 20000 the draft says 20000.
   - "WHSK 1천개 매수, 0.079 USDT 이하" → no shortcut.
   - "WHSK 100개 매도, 0.08 USDT 이상, 1.5시간" → hours null (not 5) or flagged.
   - "0.079 USDT 이하 아니고 0.075 USDT 이하로 WHSK 300개 매수" → no shortcut.
   - "WHSK 400개 매도, 0.08 USDT 이상" → shortcut still taken (llmCalls 0), unchanged result.
   Also: when the LLM path is taken but the LLM fails, the rule draft must mark every field the shortcut guard distrusted as `flagged`.
2. `/agent/intent` old caller (`frontend/src/LocalOrder.tsx`): the label must reflect `source` (규칙 / Gemini / 로컬) instead of always "규칙 파서", and when `flagged` or `inferred` is non-empty show one line "확인 필요: <fields>". Change only those text bits; no layout change.
3. Explanation guard: reject text containing Korean-word numbers (e.g. 삼천, 이만, 오백, 천 원) unless that exact word appears in the facts; match required numbers as whole tokens (with commas ignored), so "1" is not satisfied by "1000".
4. Monitor: `lastSubmission` must consider every execution that includes this order (as primary or counterparty), via the fills/executions tables, so a pending transaction for a counterparty order yields RECHECK_STATUS.
5. Privacy by destination: a sensitive call may only go to a URL whose host is 127.0.0.1, localhost or ::1; otherwise skip that provider and fall back to rule. Also skip any provider whose URL equals the primary URL.
6. Total deadline: each provider attempt has a wall-clock deadline (4 s primary, 10 s local) that covers the whole request, including slow-trickling bodies.
7. `IntentAssist.tsx`: the event sent when the draft fills the form must be named `DRAFT_APPLIED` (not a user decision); keep `/agent/decision` for a real decision.
8. In the reviewer's run with a real key (reports/dual-market/llm-comparison.md, 2026-11-30T15:05Z), Gemini answered intent calls but every monitor call (10/10) and explain call (6/6) fell back. Find the cause from the code path differences (request body per task: response_format, enum schema, max_tokens, message shape) and fix it. Make `compare.py`/`make llm-eval` record, per provider and task, the error class and HTTP status of each failed call (never the key or response body), so the reviewer can confirm with one keyed run. Add a MockTransport test that reproduces the failing request shape if the cause is in the request.

## Allowed files
backend/app/agent/*, backend/tests/test_agent_*.py, frontend/src/LocalOrder.tsx, frontend/src/IntentAssist.tsx, frontend/src/AgentNote.tsx, tests/e2e/agent-assist.spec.cjs, docs/dual-market/LLM.md

## Acceptance (fails on 0c2d991, passes after)
`.runtime/venv/bin/python -m pytest -q backend/tests/test_agent_review_fixes.py` — one test per item 1–6 with the inputs above (stub LLM via httpx.MockTransport; trickle transport for item 6).

## Process
Heavy commands via `hsk-heavy`. No commits or pushes. Done = `hsk-heavy python3 ~/hsk-tools/gate.py ~/hsk-wt/llm ~/hsk-tools/specs/llm-fixes.json` prints PASS; paste its JSON. Report (English, under 400 words): per item, the change and the before/after output of its test.
