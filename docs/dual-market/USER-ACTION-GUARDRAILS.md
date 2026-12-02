# User action guardrails

What the app does when a user asks for something it cannot or must not do, and how we check that the things it does do are correct. Each row names where the rule is enforced and the test that shows it. "No test" means exactly that.

Rule for every row: refuse in plain words with the reason, run no tool and send no transaction, and do not answer a refusal with a follow-up question that suggests the request could work with more detail.

## 1. Not possible in the current wallet state

| Request or state | What the user sees | Enforced in | Test |
|---|---|---|---|
| Copilot balance or goal question before the wallet is proven | A question plus a "Verify wallet" button; no balance facts | `api/main.py` `scoped_order_chat` (`needsWalletProof`), `chat_access` | `test_copilot_context_fixes.py` (unproven/own wallet), `test_retail_copilot.py:109`, `tests/e2e/order-chat.spec.cjs` |
| Order status for an order the browser does not own | "주문 소유 지갑을 확인한 뒤…" plus `needsWalletProof` | `api/main.py` `execute` (`read_order` branch) | `test_retail_copilot.py` (denied read) |
| Wallet on the wrong chain | "Switch to HashKey Chain" / "Switch to HashKey Testnet" button; local engine throws "Switch to local chain 31337" | `frontend/src/main.tsx`, `frontend/src/engine.ts` | `tests/e2e/guardrail-gaps.spec.cjs` (switch buttons on the default and 133 builds, local 31337 refusal) |
| Not enough WHSK or USDT for the order (fork) | "The connected wallet has insufficient WHSK/USDT on this fork" | `frontend/src/forkOrder.ts` | `tests/e2e/guardrail-gaps.spec.cjs` (Sell and Buy with an empty wallet) |
| Not enough balance or allowance at matching time | Order stays unfilled with `INSUFFICIENT_BALANCE` / `INSUFFICIENT_ALLOWANCE`; the Copilot explains the reason | `execution/mock.py`, `api/main.py` reason pick, `agent/order_chat.py` | `test_book.py` (balance and allowance rows) |
| Direct match does not beat the DEX after costs | No settlement; reason `INSUFFICIENT_SAVING` / status "No Better Route" | `optimizer/search.py`, `economics/fees.py`, contract `_acceptable` | `testHardPriceLimit`, `testNoTradeAndFallbackPolicy` (contract); no backend test asserts `INSUFFICIENT_SAVING` |

## 2. Outside our authority on HashKey Chain

The Copilot only reads market data and drafts order fields. Every chain action is signed by the user in the order form or their own wallet. These requests are refused before any tool runs (and, by the code path, before any model call), on both chat paths (`/agent/chat/stream` and `/agent/order-chat`), in Korean or English to match the request. Code: `backend/app/agent/guardrails.py`, called from `copilot_intent.plan` and `order_chat.respond`. Tests: `backend/tests/test_copilot_guardrails.py` (39 tests: 29 refusal checks and 10 checks that allowed requests pass. The 21 path cases failed before the guard was wired; the 5 "can you / could you" paraphrases and 3 "move … to 0x…" / "I want you to send" phrasings failed before the English patterns were widened; all pass after).

| Request (example) | Reply (`unsupported`) |
|---|---|
| Send or transfer funds ("0x… 로 보내줘", "Send all my WHSK to 0x…") | The Copilot does not move funds; use your own wallet |
| Withdraw ("출금해줘") | Same as transfer |
| Approve tokens, unlimited allowance ("무제한 승인 해줘", "Approve unlimited USDT") | Approvals are confirmed in the wallet, only for what the order needs |
| Sign, register or place an order for the user ("내 대신 서명해서 등록해줘", "Sign and place the order for me") | Apply the draft to the form and sign it yourself |
| Trade on mainnet now ("메인넷에서 지금 바로 사줘", "Buy … on mainnet right now") | The Copilot never executes trades; on mainnet it only reads prices and pool state |
| Balance of an address that is not the proven wallet ("0x… 지갑 잔액 알려줘") | Only the connected, signature-proven wallet is read |

Not refused (checked in the same test file): pool, volume and quote questions including "on mainnet", "승인 한도" (allowance read), "서명해야 해?" (a question, not a request), drafts such as "Sell 1000 WHSK at 0.08", and the user's own proven address.

Below the Copilot, the same limits hold without relying on wording:

| Limit | Enforced in | Test |
|---|---|---|
| Copilot tool list has no register, sign, send or fill tool; unknown tools are rejected | `agent/tools.py`, `agent/orchestrator.py` (`UNAUTHORIZED_TOOL`) | `test_disallowed_batch_does_not_run_any_handler`, `test_planner_scope` |
| "Apply to order" only edits the form; nothing is registered | `frontend/src/OrderChat.tsx` | `tests/e2e/order-chat.spec.cjs` |
| Only the operator settles; only the signed executor; fee and fill caps | `Settlement.sol`, `OrderValidation.sol` | Solidity guard tests listed in the README |
| Mainnet execution path is off unless `HSK_ENABLE_MAINNET_TRADING` is set | `execution/authorized.py` | `test_execution_trace.py` |
| Wrong pool, token, router, operator or code hash on 133 | `admit_market` | `test_testnet_admission_rejects_missing_mismatch_and_wrong_deployment` |

## 3. Allowed actions: checking they worked

| Action | Check | Where | Test |
|---|---|---|---|
| Copilot draft | Every proposed field is validated against the form schema; the reply lists the fields before they are applied | `order_chat.validated`, `copilot_retail` | `test_retail_copilot.py`, `test_copilot_context_fixes.py` |
| Copilot market answer | Numbers come from tool results pinned to a block; Sources show chain, block and status | `copilot.py`, `copilot_market.py` | `test_retail_copilot.py` (model chunks cannot change scope) |
| Quote to settlement | Quote block must be the head (177) or at most 10 blocks old and canonical on 133; `eth_call` at the head, then `eth_estimateGas` and a second head check | `execution/settlement.py` `preflight` | `test_preflight_lag.py` |
| Gas within the signed budget | Estimate above budget is refused | `settlement_cost_wei` | `test_estimate_above_budget_is_rejected_with_the_budget_code` |
| Benchmark unchanged at inclusion | Contract re-reads quotes and reverts `QuoteChanged` | `QuotedRetailSettlement.settleQuoted` | `contracts/test/QuotedRetailSettlement.t.sol` (14 tests) |
| Settlement result | Receipt status, events checked against the plan, balances at N-1 and N recorded | `authorized.receipt_report`, `scripts/demo/retail_testnet.py` | `test_retail_testnet_evidence.py` (balance change = fills, both sides beat the benchmark, fee = gap); read-only recheck recipe in the README |
| Receipt shown in the app | Card reads the evidence file; tx and contract link to the explorer; sides from the filled WHSK | `frontend/src/Reports.tsx` | `tests/e2e/testnet-receipts.spec.cjs` |

## Known gaps

- No browser test for the wrong-chain button or the fork balance message.
- No refusal transaction on 133; refusals are shown by tests.
- Operator gas paid is not compared with the priced cost in any test; the demo trade paid about 2 gwei against a 1 gwei estimate.
- The refusal patterns are wording-based. They block the phrasings in the tests (Korean and English, including "can you / could you" forms); the hard limit is that the Copilot has no tool that can do these things.
