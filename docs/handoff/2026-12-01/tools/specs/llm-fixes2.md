# Task spec: LLM fixes round 2 (final rework round). Base = current uncommitted worktree state after round 1.

Worktree /home/parks/hsk-wt/llm. Gate base stays 0c2d991 (spec llm-fixes2.json). Contracts llm.md and llm-fixes.md still apply.
Round-1 work stays; this round replaces two blacklist designs that an independent review broke with more inputs.

## Design decisions (do not change)
1. Rule-first shortcut = WHITELIST, not blacklist. Take the shortcut only if, after removing every token the regex parser recognized, the remaining text is empty except whitespace and punctuation (.,!?·). Recognized tokens: WHSK/USDT, ASCII integers or decimals (commas allowed only as thousands separators `1,000`), 개, 이상/이하, `<int>시간` (integer only), the side words the regex parser accepts (사/사줘/사고/매수/buy, 팔/팔아줘/팔고/매도/sell and their listed forms), 부분 체결 허용/불가 phrases the parser accepts, 주문/넣어줘/해줘/좀/부탁. Each field may be matched at most once (a second amount, price, bound or hours disables the shortcut). Anything else, including English number words, k/m suffixes, 반, 정정 표현, arrows, ranges, decimal-comma hours, disables the shortcut. When the LLM path then fails, every regex-filled field is flagged.
2. Explanation guard = fail toward the template. Reject LLM text if it contains, outside an allowlist of safe words (만료, 만기, 이상, 이하, 이내, 이후, 이전, 일부, 일시, 천천히, 백업), any of: 십 백 천 만 억 조, a Sino-Korean numeral run (일이삼사오육칠팔구 adjacent to 십백천만억 or a counter), native numerals 하나 둘 셋 넷 다섯 여섯 일곱 여덟 아홉 열 or 한/두/세/네 followed by a counter (개 번 건 곳 명 시간 분), English number words (one … twenty, hundred, thousand, million) or k/m suffixed numbers, unless the exact word appears in the facts. Required numbers keep whole-token matching.
3. Privacy: every httpx.Client is created with `trust_env=False`. `same_url` compares scheme + resolved host class (127.0.0.1, localhost and ::1 are the same loopback) + port + path, so a loopback primary is never used for sensitive calls through an alias.
4. UI checks become rendered checks: extend tests/e2e/agent-assist.spec.cjs so the LocalOrder source label and the "확인 필요" line are asserted in the rendered page (stub the /agent/intent response with Playwright route interception).
5. Item 8 (Gemini monitor/explain fallbacks): apply the cause the reviewer reports from the keyed run (added to this spec below when known); keep the failure recording.

## Required tests (fail on 0c2d991, pass after) — add to backend/tests/test_agent_review_fixes.py
- Every input from the round-2 review must end either correct or flagged, never silently wrong: "WHSK 2 thousand 매도, 0.08 USDT 이상", "WHSK 5k 매도 …", "sell WHSK 2 million, …", "WHSK 1000개 중 반 매도, 0.08 USDT 이상", "… 0.08 USDT 이상, 2시간 반", "… 1,5시간", "WHSK 300개 매수, 0.079 USDT 이하. 아 아니 0.075 USDT 이하", "…, 0.075 USDT 이하로 수정", "… 0.079 USDT 이하 -> 0.075 USDT 이하", "WHSK 300개 매수 WHSK 500개 매수, …", "0.08 USDT 이상 0.09 USDT 이하".
- These must still take the shortcut with 0 LLM calls: "WHSK 400개 매도, 0.08 USDT 이상", "WHSK 1,000개 매수 0.079 USDT 이하 2시간", "sell 250 WHSK".
- Guard rejects: "수수료로 삼천을 냈습니다.", "오백은 남았습니다.", "이만에 가깝습니다.", "총삼천 USDT입니다.", "다섯 개 경로", "두 번", "about two thousand USDT"; guard accepts a clean sentence containing 만료 and 이상.
- trust_env: with HTTP_PROXY set, a sensitive call to 127.0.0.1 does not go through the proxy (MockTransport records the target).

## Allowed files
same as llm-fixes.json.

## Process
Heavy commands via `hsk-heavy` (it now prints who holds the lock and gives up after 30 min with exit 75; if that happens, wait and retry, do not bypass the lock). No commits, pushes, test deletions or skips. Done = gate PASS with ~/hsk-tools/specs/llm-fixes2.json; paste the JSON. Report (English, under 400 words).

## Item 8 cause (filled in by the reviewer, keyed run 2026-12-01T00:12Z)
Every failed Gemini call was HTTP 429 (free-tier rate limit): intent 12, monitor 8, explain 6 (Gemini-only columns). Not a request-shape problem. Required:
6. After any 429 from the primary, skip the primary for 60 s (cool-down, process-wide) and go straight to local/rule, so throttled calls cost neither quota nor latency. Record `cooldown` in the failure record. Test with MockTransport returning 429 then 200: the second call inside 60 s must not reach the primary.
7. Per-task provider order is one constant in llm.py, `ORDER = {"intent": ("primary","local"), "monitor": ("primary","local"), "explain": ("primary","local")}`, used by every caller instead of literals. Sensitive calls still drop the primary. (The user may switch monitor/explain to local-first; that must be a one-line change.)
8. Regression from round 1: in the keyed run the explanation shown to the user failed the guard in 5/6 cases even with rule only (it was 0/6 before round 1). The fixed template must always pass the guard (it is built from the facts); find why the stricter guard rejects it (likely required-value tokenization or Korean numerals inside fact strings) and fix the guard or template so rule-only shows 0 bad texts. Add a test over all 6 heldout explain items: template passes the guard.
