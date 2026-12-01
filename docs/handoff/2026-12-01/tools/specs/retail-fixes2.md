# Task spec: fix independent-review findings on the retail path (base 65b1978)

Worktree /home/parks/hsk-wt/retail, branch claude/retail-fixes. Gate base is 65b1978, so every new test must FAIL on 65b1978 for the behavior reason (not an import error) and PASS after.
Confirmed proposal interpretations apply: settlement-transaction gas is paid by the operator and recovered only through the fee (capped at half the operator's direct cost); users bear their own first approval (once per wallet) and the fee; the post-fee split must satisfy |a−b| ≤ 3% of (a+b).

## Findings to fix and the required behavior
1. MOCK/synthetic cost model (`backend/app/quote_engine/market.py` cost()): stop charging fixed 20×legs settlement and fixed network amounts to each user. Users' costs = measured first approval from `economics/measured.py` (only when the allowance is not reused) + fee. Operator direct cost = `settlement_micro_usdt()`, used only for the fee cap. Keep evidence label SYNTHETIC. Screens keep layout and labels; only the numbers change. Update the existing e2e expectations that pin the old MOCK numbers, and list every changed expectation as old → new in the report.
2. On-chain cancel under failure: record the cancel transaction (hash, nonce) before broadcast in a pending state that blocks settlement planning for that order; do the receipt wait outside the SQLite write transaction; on timeout keep the order in a visible pending-cancel state and reconcile it on the next poll (receipt success → CANCELLED, revert → OPEN). Never leave the DB saying OPEN while a cancel is pending without that being visible.
3. Tests for cancel failure paths: not the executor, nonce pending, broadcast failure, receipt timeout, revert.
4. Replay evidence check (`backend/app/api/retail.py` near line 124): check direction per side (seller routed ≥ DEX, buyer routed ≤ DEX) instead of `abs(...)`; a reversed table must raise REPLAY_EVIDENCE_MISMATCH.
5. Chain 133 in the authorized executor: verify USDT and pool against the configured testnet market (shared/networks/settlement.json or env) like 177 does; call `register_pair` only after codeHash and operator checks pass.

## Allowed files
backend/app/quote_engine/*, backend/app/economics/*, backend/app/execution/*, backend/app/orderbook/*, backend/app/api/retail.py, backend/app/api/main.py, backend/app/agent/worker.py, backend/app/schemas/orders.py, backend/tests/*, tests/e2e/dual-market.spec.cjs, scripts/demo/record.cjs, shared/networks/settlement.json, docs/dual-market/*

## Acceptance (fails on 65b1978, passes after)
`.runtime/venv/bin/python -m pytest -q backend/tests/test_review_fixes_retail.py` — one test per item 1, 2, 4, 5 plus the item-3 failure paths.

## Process
Heavy commands via `hsk-heavy`. No commits, pushes or testnet broadcasts. Done = `hsk-heavy python3 ~/hsk-tools/gate.py ~/hsk-wt/retail ~/hsk-tools/specs/retail-fixes2.json` prints PASS; paste its JSON. Report (English, under 450 words): per item, the change and the before/after output, plus old → new MOCK numbers.
