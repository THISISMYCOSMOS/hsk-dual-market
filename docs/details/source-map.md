# Where each README claim comes from

Back to the [README](../../README.md).

Claim to source file. Paths are relative to the repository root unless noted. Not checked against a clean checkout. Items marked TODO in the README have no source. Moved here from the hidden review notes of the earlier draft.

### CHANGES vs previous draft
- Hero and step GIFs replaced by PNG placeholders mapped to scenes of ../outputs/데모_시나리오_v3.md (scene times from that file). Step 3 (No Better Route) is conditional on the scenario checklist item 5.
- Lead trade is now the demo-wallet trade 0x4513...b999 (block 36521165). The first trade stays as a second row.
- "Quotes come from mainnet, settlement from testnet" was too coarse. On 133 the benchmark is the 133 QuoterV2 on our seeded pool: backend/app/execution/authorized.py prepare() (quoter = contract.functions.quoter(); whsk/usdt = contract.functions.whsk()/usdt()).
- Removed "on CPU" from the Copilot limitation. reports/dual-market/testnet-retail-validation-20261203.md says 4 CPU threads and Apple Metal were observed. No CPU-only run is recorded.
- "1 of 5 turns" kept as requested (outputs/페이블_검토_갱신_2026-12-03.md line 33). The validation report table has 6 turns, 1 with a model-chosen tool. Both are stated. Decide which to keep.

### Numbers and hashes
- Demo trade (tx, block, gas 750980, operatorDebitWei, estimate 868249, l2GasWei, fills 928/906 fee 36, 999/1021 fee 35, balances before/after, wallets, 4 setup txs 36521124-36521133, realizedSavings null)
-   -> reports/dual-market/retail-testnet-trade-demo.json (identical to frontend/public/evidence/retail-testnet.json: python == check returned True)
- First trade (0x2c78..., block 36520077, gas 733933, 928/906, 998/1021, fee 35/35, setup txs and note) -> reports/dual-market/retail-testnet-trade.json
- "about 2 gwei": l2GasWei 1503461960000000 / gasUsed 750980 = 2.002e9 wei (my arithmetic). operatorDebitWei / 750980 = 2.0021e9.
- "about 120 micro-tUSDT": 1503512932881415 wei x 0.08 tUSDT per WHSK = 120.28 micro-tUSDT (my arithmetic, assumes 1 HSK = 1 WHSK at the test price). First trade 117.55 (draft said 118).
- "1 gwei base fee estimate", "not fixed" -> scripts/demo/retail_testnet.py comment ("~60-80 micro-tUSDT at 1 gwei"), outputs/페이블_검토_갱신_2026-12-03.md
- Deployment: addresses, settlementRuntimeKeccak 0x31dd..., testPrice 0.08, seedWhskWei 4e16, 13 txs blocks 36518234-36518257 -> reports/dual-market/retail-testnet-deployment.json; shared/networks/settlement.json (133)
- Pool contents "about 0.039 WHSK / 0.0031 tUSDT" -> scripts/demo/retail_testnet.py comment
- Institutional: deployment/settlement tx and blocks, event, runtimeBytes 4126, runtimeMatches, transactionsSent 0, build string -> reports/dual-market/institution-testnet-evidence.json (identical to frontend/public/evidence/institution-testnet.json)
- Mainnet addresses, rpc, explorer, reference block 30592078 -> config/network/mainnet.json; shared/networks/settlement.json (177). GasPriceOracle 0x4200...000F -> backend/app/execution/authorized.py (ORACLE)
- RPC/explorer URLs for 133 -> docs/dual-market/NETWORK_CONFIGURATION.md
- Explorer is_verified false (QuotedRetailSettlement, InstitutionalSettlement, pool; tUSDT name only) -> ../outputs/readme-research/final-gap-check.md (explorer API read, 2026-12-03). I did not re-query it.
- Read-only recipe: I ran it on 2026-12-03 against https://testnet.hsk.xyz (eth_call balanceOf at 0x22d44cc / 0x22d44cd, and eth_getTransactionReceipt). Output matched blockBalancesBefore/After, status 1, block 36521165, gasUsed 750980, to = settlement contract. No transaction was sent.

### Data structures
- Order fields, units, validators -> backend/app/schemas/orders.py
- Policy and settlement message domains, field mapping (project()), allowedExecutor = operator, recipient = maker, validAfter 0 -> backend/app/execution/authorized.py messages(); backend/app/execution/settlement.py project(), chain_message()
- Policy fields (SandboxOrder + maxServiceFee, allowAutoExecution) -> backend/app/orderbook/signatures.py
- On-chain Order, ORDER_TYPEHASH, domain "HSK Smart Execution" -> contracts/src/OrderValidation.sol
- ExecutionPlan, Leg, settleQuoted, QuoteChanged, planId derivation, 30 s validity, max 8 legs -> contracts/src/Settlement.sol, contracts/src/QuotedRetailSettlement.sol, backend/app/execution/settlement.py build(), authorized.py prepare()
- Candidate kinds and fields, reasons, eligibility -> backend/app/optimizer/search.py, backend/app/schemas/results.py, backend/app/economics/bounds.py (UserSavings.result)
- Orders used in the demo (720, 1200, 200, 1) -> scripts/demo/retail_testnet.py constants. The script in the worktree differs from the one that produced the first trade (seller_name/buyer_name args); the evidence JSON does not store the orders.
- Mandate fields, domain "HSK Institutional Settlement" -> contracts/src/InstitutionalSettlement.sol

- Guards: test names -> contracts/test/Settlement.t.sol, InstitutionalSettlement.t.sol, MandateEnforcement.t.sol, backend/tests/test_preflight_lag.py, test_live_cost_estimate.py, test_testnet_market_admission.py, test_agent_review.py, test_monitor_tools.py. The Solidity command mirrors scripts/integration/role_tests.py. I did not run these tests for this README.
- The mapping of a failure to a test is by reading the test body (expectRevert selector), except testNoTradeAndFallbackPolicy and testRetainsPreExistingBalancesAndHonorsImprovementFloor, which I matched by name only.

- Local LLM: model names and defaults -> backend/app/agent/orchestrator.py (TRADE_MODEL, CHAT_MODEL, configured(), loopback_url(), LLM_TIMEOUT, AGENT_MAX_*), backend/app/agent/order_chat.py (LLM_TIMEOUT cap 15), docs/dual-market/AI_AGENT_SPEC.md (ollama serve flags, pull, 2,048 context, 120-token draft cap, one inference), docs/dual-market/OPTIMARKET-AI-COPILOT.md (env table, 15 s pool refresh, tool list), scripts/demo/llm_check.py
- Rule planner and fallback labels (selectedBy, MODEL_SELECTED_NO_TOOLS, MODEL_TOOL_SELECTION_UNAVAILABLE) -> backend/app/agent/copilot.py run_turn(); backend/app/agent/copilot_intent.py
- Timings 1.3-4.9 s, 11-12 s, 4 CPU threads, Apple Metal -> reports/dual-market/testnet-retail-validation-20261203.md
- "The stream then reports ..." wording and "chat asks for the exact conditions again" (observed once for one Korean phrase in the validation report) are not tested for the Ollama-down case. Unverified.
- "curl /api/tags" is the standard Ollama API, not read from this repo.

- UI labels, screen structure -> frontend/src/DualMarket.tsx, InstitutionalTrading.tsx, OrderChat.tsx, main.tsx, Trade.tsx, Reports.tsx (RetailTestnetSettlement). 133 build flag -> frontend/src/network.ts. Vite command and port 4318 -> .claude/launch.json (untracked, testnet-dev entry).
- Unchecked wording: step 1 "read-only/mainnet label" and step 3 "No Better Route" are plans, not verified UI behavior.
- Makefile targets -> Makefile. Local URL http://127.0.0.1:5189/ -> README.md (section 7). retail_testnet module path scripts.demo.retail_testnet unverified. check_retail_testnet.py invocation unverified (reads scripts/integration/check_retail_testnet.py only).
- Tests line -> given by the user (2026-12-03). Not re-run by me.
- Solidity SPDX MIT -> contracts/src/*.sol headers. No LICENSE file (final-gap-check.md).
- Pitch/exemplar rubric -> ../outputs/readme-research/exemplar-readmes.md, similar-repos.md. Gap fixes -> final-gap-check.md gaps 1, 3, 5.

- Open TODOs: hosted video URL (the MP4 is in the repo), deck URL, team, license, event/track, who deployed 133 router/quoter, explorer source verification, frontend build count on the submission commit, fresh-clone quickstart check, CPU-only timing, commit hash for the PNGs.
- Images: docs/media/*.png are stills of reports/optimarket-demo-133/OptiMarket-Demo-133.mp4 (08 is the frame at 1:48, subtitle bar cropped). Each was opened and its values checked against the evidence JSON.
- README TODO check (commands run on a copy of the worktree): ../outputs/readme-todo-check.md.
