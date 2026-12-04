# Fact-check: retail claims (HEAD 8cc1e7d, read-only)

Paths are relative to /home/user/hsk-optimal-market. RD = reports/dual-market/. MP = docs/demo-day/mainnet-settlement-preregistration.md. MR = docs/demo-day/mainnet-settlement-rehearsal.md. A2 = RD/mainnet-settlement-live-20261204-attempt2.json.

## 1. Execution modes

| claim | verdict | source 1 | source 2 | slide wording |
|---|---|---|---|---|
| There are three modes: DEX only, Direct, Hybrid | 부분 확인 | `backend/app/optimizer/search.py:103-120`. The engine has the candidate kinds DEX_ONLY, VALID_DEX_ROUTE, DIRECT_MATCH, MULTI_ORDER_MATCH, PARTIAL_AND_KEEP and HYBRID_MATCH | `backend/tests/test_optimizer.py:17-35` (DIRECT, MULTI, PARTIAL_AND_KEEP, HYBRID) | 반대 주문이 있으면 전량 맞교환, 일부만 있으면 겹친 만큼 맞교환하고 나머지는 HSKSwap으로 보냅니다. 맞는 주문이 없으면 HSKSwap 견적이 기준으로 남습니다. |
| DEX only means user → HSKSwap | 부분 확인 | DEX_ONLY is always `REFERENCE_ONLY` (search.py:91-92). `build()` refuses DEX_ONLY and VALID_DEX_ROUTE (`execution/settlement.py:82`). A one-leg plan always returns NoTrade (`Settlement.sol:134`) | `test_optimizer.py:70-76` (no opposite order, allowDex: nothing selected) | 맞는 주문이 없으면 서비스는 아무것도 실행하지 않습니다. DEX 견적은 비교용 기준입니다. |
| Hybrid is implemented | 확인 | `Settlement.sol:162-189` (`_trade` in the same tx). `QuotedRetailSettlement.sol:26-29` | `QuotedRetailSettlement.t.sol:166,199,218,228`, `Settlement.t.sol:143,150`, `Fork.t.sol:92,101` | — |
| Hybrid verified where | 포크만 | `RD/retail-authorized-fork.json:2,63,74-78` (MAINNET_FORK, block 30,592,078, HYBRID_MATCH, 600 direct + 400 DEX) | README.md:321: the one 133 hybrid attempt was refused as uneconomic. All 22 settlements on 133 and the mainnet tx are DIRECT_MATCH | 혼합 체결은 메인넷 포크에서만 확인했습니다. |

## 2. Intake-time comparison, no waiting

| claim | verdict | source 1 | source 2 | slide wording |
|---|---|---|---|---|
| Orders are compared at intake. There is no batching window | 확인 (단서 있음) | `agent/worker.py:130-170`. An ORDER_CREATED event is compared at once with the current book. `quote_engine/window.py:16-59` is a 1.5 s quote-collection deadline, not a batch auction | `optimizer/search.py:20-23` (at most 7 orders, 128 combinations, 2 s) | 주문이 들어오는 즉시 대기 중인 반대 주문과 비교합니다. 모아서 처리하는 시간 창은 없습니다. |
| No waiting for a counterparty | 부분 확인 | An IMMEDIATE order with no match becomes UNFILLED (worker.py:113-118). A LIMIT order rests until expiry and is re-checked when an opposite order arrives (worker.py:149-157) | `tests/e2e/workspace.spec.cjs:280,330` (a resting order fills when a later order arrives). README:321 says this ran only on the local mock, not on 133 | 즉시 주문은 기다리지 않습니다. 지정가 주문은 만료까지 대기하다 반대 주문이 오면 체결됩니다. |

## 3. User-permitted conditions

| claim | verdict | source 1 | source 2 | slide wording |
|---|---|---|---|---|
| Fields that permit partial fills or a DEX leg | 확인 (이름 정정) | Off-chain (`schemas/orders.py:41-59`): allowPartial, allowDex, allowFallback, timing (IMMEDIATE/LIMIT), maxCost, maxServiceFee, minSaving, limitAmount, expiry. On-chain (`OrderValidation.sol:6-25`): partiallyFillable, allowDex, allowDexFallback, immediate, maxFeeAmount, minImprovementAmount, deadline, allowedExecutor. There is no minFill field | Contract enforcement: `Settlement.sol:130` (DEX leg needs allowDex), `OrderValidation.sol:104` (partial fill needs partiallyFillable → FillLimit). Tests: `Settlement.t.sol:195,321` | 부분 체결과 DEX 사용은 사용자가 서명한 허용 항목이 있을 때만 일어납니다. |
| allowFallback / allowDexFallback has an effect | 틀림 | It is signed, but `tryFallback` is a reserved field that "never authorizes" a trade (`Settlement.sol:57`) | `Settlement.t.sol:158-175` (NoTrade with every fallback combination) | (do not mention fallback) |
| If no candidate qualifies, nothing executes | 확인 | `select_candidate` returns None (search.py:224-233). The contract returns NoTrade with no fund movement (Settlement.sol:167-168) | `test_optimizer.py:38-43`, `Settlement.t.sol:297-304,333-344` | 조건을 만족하는 후보가 없으면 아무것도 체결되지 않고 자금도 움직이지 않습니다. |

## 4. Choosing the price

| claim | verdict | source 1 | source 2 | slide wording |
|---|---|---|---|---|
| The price is not a fixed midpoint | 부분 확인 | `economics/bounds.py:114-144` `allocate()`. Each opposite leg starts at its own boundary: `boundary = max(limit + cost, benchmark + cost − dex_lower + max(1, minSaving))` for a seller, and the mirror image for a buyer (bounds.py:86-92). Then `target = (primary_gain + opposite_gain) // 2`, and cash moves so both sides' net gains come out equal, inside the signed limits | `test_optimizer.py:92-123`. An exhaustive check confirms the objective: maximize (total net saving after fees, then −\|gain gap\|). An unequal case: `test_optimizer.py:146-156` [105,984 vs 500,000] | 서명한 한도와 최소 이득 안에서, 비용을 뺀 양쪽 이득이 같아지도록 가격을 정합니다. |
| It searches with signed conditions, gas and fees | 부분 확인 | The price itself comes from a closed-form rule, not a search. What is searched is counterparty subsets and fill sizes, ranked by (total saving, −gap, fill size, −number of legs) (search.py:160-200, 227-233) | Mainnet: benchmarks 39,480 and 39,720 → 39,600, exactly the midpoint, because costs were symmetric and the fee was 0 (A2:267-281) | 상대 조합과 수량은 탐색하고, 가격은 양쪽 순이득을 같게 하는 규칙으로 정합니다. |
| Doc vs code | 문서 오래됨 | `docs/dual-market/EXECUTION.md:20-36` describes a fee of "3% rounded down", which is no longer in the code | `economics/fees.py:25-48` | — |

## 5. Service fee

| claim | verdict | source 1 | source 2 | slide wording |
|---|---|---|---|---|
| The fee is a cost-recovery rule, not an optimized value | 확인 | `fees.py:6-9,25-42`. required = operator gas (converted to USDT) + minimum profit (env var, default 0), split equally until a signed cap binds | `quote_engine/market.py:85-86`, `execution/authorized.py:248-255` | 수수료는 정산 가스비만큼만 받으며, 양쪽이 나눠 냅니다. |
| What caps it | 확인 | Signed maxServiceFee/maxFeeAmount pro rata to the fill (search.py:132-134), then the contract (`Settlement.sol:152-156`, FeeLimit). minImprovementAmount is the minimum net saving each side keeps after the fee (Settlement.sol:205-214) | `Settlement.t.sol:195`, `RD/retail-refusals-133/refusal-04-fee-over-cap.json` (FeeLimit, status 0) | — |
| There is a fee rate | 틀림 | No bps or percentage rate exists in backend/contracts | `fees.py` | — |
| Fee was 0 in the mainnet tx | 확인 | A2:272,279,290 (`feeTotalUSDT` "0"). The `--accept-operator-loss` flag set the operator cost to 0 (`scripts/demo/retail_mainnet.py:345-375`). Uncharged cost: 29,782 μUSDT | MP:155-157 | 메인넷 1건은 수수료 0, 가스는 운영자가 부담했습니다. |

## 6. Retail contract checks

| claim | verdict | source 1 | source 2 | slide wording |
|---|---|---|---|---|
| QuoterV2 is re-read at settlement | 확인 | `QuotedRetailSettlement.sol:25` (each leg, exact `!=`, so any change reverts, even a favorable one) and `:26-29` (hybrid DEX cash limit) → QuoteChanged | `QuotedRetailSettlement.t.sol:182-235`, mainnet tx 0x2d26…51e2 status 0 (`RD/mainnet-refusal-records-live-20261204.json`) | 정산 시점에 HSKSwap 견적을 다시 읽어, 하나라도 다르면 정산 전체를 되돌립니다. |
| Other guards | 확인 | Settlement.sol: 114 Forbidden; 115-118 InvalidPlan (replay, executionDeadline); 130 InvalidPlan (DEX without allowDex); 139-141 InvalidMarket; 152-156 FeeLimit; 167-168 NoTrade (limit price, benchmark, minImprovement: **returns, no revert**); 193 Uneconomic; 231 PriceLimit. OrderValidation.sol: 84-88 InvalidOrder (executor); 91-94 InactiveOrder (validAfter, deadline, cancel, nonce); 96-102 InvalidSignature (EIP-712 domain "HSK Smart Execution" v1, chainId, contract, low-s); 104-106 FillLimit | README.md:284-307 (guard ↔ test table). PriceLimit has no test asserting it (README:295) | — |
| The guarantee covers direct/hybrid only, not the plain DEX route | 확인 | The service never runs a DEX-only trade (settlement.py:82; Settlement.sol:134) | search.py:91-92 | 견적 보장은 맞교환·혼합 정산에만 적용되고, 사용자가 직접 하는 HSKSwap 스왑에는 적용되지 않습니다. |

## 7. Testnet 133 and tests

| claim | verdict | source 1 | source 2 | slide wording |
|---|---|---|---|---|
| 22 retail settlements | 확인 (counted) | 20 files in `RD/retail-trades-133/`, all status 1 and DIRECT_MATCH, + `retail-testnet-trade.json` + `-demo.json` = 22 | `summary.json` (trades 20, bothSidesBeatBenchmark 20), README:28,397 | — |
| 4/4 retail refusals | 확인 | 4 files: QuoteChanged, InvalidSignature, InactiveOrder, FeeLimit, each status 0 | README:186-198. "Worse than the DEX" is NoTrade, not a revert, so it is not among the 4 (PP:249) | — |
| Totals 34 = 22+12 settled, 9 = 4+5 refused | 확인 | Institutional: 10 fill files + `institution-book-133.json` + `institution-testnet-evidence.json` = 12. 5 refusal files, status 0 | evidence.md T8: one more setup settlement (the 13th) was sent to create refusal 5 | — |
| 516 tests (407/54/45/10), 0 failures | 개수 확인, 통과는 문서만 | Counted now: pytest `--collect-only` 407. Solidity 53 tests + 1 invariant = 54 (excl. Fork). Fork.t.sol 10. `playwright --list` 45 | Pass record: `docs/demo-day/test-run-20261204.md` only (commit 596b5cd, no raw log). Playwright passed in two runs (37 + 8). Test files unchanged from 596b5cd to HEAD | 자동 테스트 516개를 새 환경에서 돌려 모두 통과했습니다(12/4 기록). |

## 8. Mainnet

| claim | verdict | source 1 | source 2 | slide wording |
|---|---|---|---|---|
| tx 0x908c…a03f3, block 30,985,843, 0.5 WHSK, +120/+120 μUSDT | 확인 | A2:246-283 | MP:144-157 | — |
| About +0.30% each side | 확인 | 120/39,480 = 0.304%, 120/39,720 = 0.302% (A2:270,277) | MP:154-155 | — |
| Operator gas 0.3178 HSK ≈ 0.025 USDT | 확인 | 0.317454 + L1 0.000317 = 0.3178 HSK. At the reference price, 0.025194 USDT (A2:253-265) | MP:159. MP gives L1 as 0.000341; the JSON has 0.000317 | — |
| The 2nd attempt succeeded after changing the lag tolerance | 부분 확인 | The 1st attempt failed with **QUOTE_WINDOW_EXPIRED** ×20, not STALE_SNAPSHOT (`attempt1.json`: 21 occurrences, MP:57) | The 2nd attempt changed two settings: lag 0→**8** and quote window 1.5→**8 s** (A2: snapshotLagBlocks 8, quoteWindowSeconds 8.0; MP:116-138). The stop rule was also replaced, and the 1st attempt had broken its own stop rule (MP:98-114). The backend's 177 rule is lag 0 (settlement.py:123-127, authorized.py:303); the script overrides it | 1차는 견적 수집 시간 초과로 tx를 보내지 않았고, 견적 블록 지연 허용(0→8)과 수집 창(1.5→8초)을 늘린 2차에 체결됐습니다. |

## 9. Market data

| claim | verdict | source 1 | source 2 | slide wording |
|---|---|---|---|---|
| 1,000 WHSK: 0.64% (0.514 USDT); 10k: 0.98%; 100k: 4.44%; blocks 30,942,140 / 30,942,145 | 확인 | `RD/mainnet-177-price-impact-20261203.json` (80.137098 / 80.651032 → 0.513934; 799.992126 / 807.907536; 7,864.60 / 8,221.51). All three percentages are gap ÷ midpoint (0.639, 0.985, 4.437) | README:19,328-330, checked by `test_readme_numbers.py:123-125` | — |
| The whole gap is not a saving | 확인 | The gap minus the settlement gas (= the fee) is split between the two sides. Fork 1,000 WHSK: gap 0.506, users 2×0.237, fee 0.032. Fork 100 WHSK: gap 0.048, users 2×0.0083, fee 0.031 (about 65% eaten) | MR:122-128 | 견적 차에서 정산 가스비를 뺀 만큼을 양쪽이 나눕니다. |
| Pool fee 0.30% | 확인 | `Market.sol:32` POOL_FEE = 3000 | `quote_engine/live.py:57,64` | — |

## 10. Fork economics

| claim | verdict | source 1 | source 2 | slide wording |
|---|---|---|---|---|
| Break-even about 80 WHSK | 부분 확인 | 80 is the smallest size the **backend accepts** (50/75/78/79 rejected, 80/81/87 accepted: `RD/mainnet-settlement-rehearsal-20261203.json` minimumAcceptedSize). It comes from the first-pass gas fixture (953,245 gas) | MR:138-141 puts the economic break-even at about 65 WHSK (stated in the doc only; no file computes it) | 포크에서 운영자 손실 없이 받아 준 최소 크기는 80 WHSK입니다. |
| 100 WHSK | 확인 | Seller +8,259 (0.105%), buyer +8,260 (0.104%), fee 31,373 μUSDT, operator +0.0044 USDT | MR:126 | — |
| 1,000 WHSK | 확인 | +237,029 each side (0.300% / 0.298%), fee 31,813, operator +0.0035 USDT | MR:127 | — |

## 11. Demand

| claim | verdict | source 1 | source 2 | slide wording |
|---|---|---|---|---|
| 10 months: 386 "human" swaps, 666 WHSK in 5 min, 0.41 USDT, last 90 days ≤ 0 | 확인 (final, preregistered) | `RD/mainnet-matching-frequency-20261204.json` B fullPeriod: swaps 386, 150-block window 666.39 WHSK, net 0.414. last90: −0.11 (5 min), ≤0 for every window | MF:59-91. Preregistration commit 5629c69 (17:48Z) is earlier than the results commit 21edb17 (18:17Z). "Human" means **senders with fewer than 50 swaps**, a proxy. 591 of the 666 WHSK are one pair | 사람으로 추정한 거래만 보면 10개월간 5분 안에 맞출 수 있던 물량은 666 WHSK, 절감 상한은 0.41 USDT였습니다. |
| 7 days: 668 swaps, 14 senders, one address 643 (96.3%), 99.6% of WHSK | 확인 (not preregistered) | Recounted from `RD/matching-frequency-7d-local-not-preregistered-20261204.json`: 643/668 = 96.26%, volume 99.57% | Commit 58a2eca. faq-v2.md:497 says "not in the repo", which is wrong | — |
| 5 min ~38 WHSK, 1 min 0 | 확인 (method caveat) | Same file: `matchableWHSKDistinctSenders` = 38 for 150 blocks and 0 for 30 blocks. These use fixed buckets, a different method from the 10-month analysis | Only one source | — |
| 7 months: 72 wallets, ~$4,949 | 근거 없음 | Only `pitch-prep.md:25,136`, which cites an external `hsk-chain-map/04-trading-users-pain.md` that is not in this repo and was not re-counted | — | (drop it or label it "팀 외부 조사, 미검증") |

## 12. Copilot / LLM

| claim | verdict | source 1 | source 2 | slide wording |
|---|---|---|---|---|
| No signing key, no transfer tool | 확인 | `backend/app/agent/` has no key, sign or send code (grep). The 11 Copilot tools are read or draft only (`copilot.py:14-26`). `request_execution` is removed for the model (`tools.py:47`, internal=True is never used). The MCP server has 1 tool, no network or wallet (`mcp_server.py:1-15`) | `test_agent_review.py` (UNAUTHORIZED_TOOL), README:304-306 | — |
| 29 refusals / 18 phrasings / 10 allowed | 확인 (counted) | `test_copilot_guardrails.py`: OUTSIDE 10 × 2 paths + 1 institution + 8 paraphrases = 29. Phrasings 10 + 8 = 18. Allowed: INSIDE 9 + own address 1 = 10 | README:37 | — |
| Tool count | 정정 | 11 Copilot tools; the server picks a subset each turn. The demo pool question used 3 (PP:149). The order-chat path has 11 names, 10 callable by the model | — | 모델은 서버가 고른 조회 도구만 부를 수 있습니다. |
| The optimizer is deterministic code, separate from the LLM | 확인 | search.py, bounds.py and fees.py are integer arithmetic with no model call. `compare_execution_routes` only calls the optimizer | One caveat: a 2 s / 128-combination budget can truncate the search (`globalOptimum: False`, search.py:219) | 가격·수량 계산은 언어 모델이 아닌 정해진 코드가 합니다. |

## Most important corrections

1. "DEX only" is not an execution mode of the service. It is a reference quote: the service never sends a DEX-only trade, and a one-leg plan always returns NoTrade.
2. Hybrid was verified only on a mainnet fork. On 133 it was refused, and on mainnet it was never run.
3. The price rule equalizes the two sides' net gains inside their signed bounds. It is not a free search over price. The mainnet trade landed exactly on the midpoint (39,600). The fee is gas recovery with no rate, and EXECUTION.md's "3%" text is out of date.
4. "Worse than DEX" ends as NoTrade, with no revert. None of the 4 refusals on 133 is that case.
5. Mainnet attempt 1 failed with QUOTE_WINDOW_EXPIRED. Attempt 2 changed lag 0→8 and the quote window 1.5→8 s, and it overrode the backend's lag-0 rule for 177.
6. 80 WHSK is the backend's acceptance threshold. The economic break-even is about 65 WHSK, and that figure is stated in a doc only.
7. "386 human swaps" means senders with fewer than 50 swaps. 591 of the 666 WHSK is one pair.
8. "72 wallets / $4,949" has no source in this repo.
9. allowFallback is signed but has no effect.
10. The 516 pass count rests on one doc. The test counts themselves are verified.
