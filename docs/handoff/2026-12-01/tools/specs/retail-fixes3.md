# Task spec: retail fixes round 2 (final rework round), base a515254

Worktree /home/parks/hsk-wt/retail, branch claude/retail-fixes at a515254. Gate base a515254 (spec retail-fixes3.json): every new test must FAIL on a515254 by assertion and PASS after. Contract retail-fixes2.md and the confirmed product rules still apply. Do not touch backend/app/execution/authorized.py (the testnet executor is being used for a live run).

## Design decisions (do not change)
1. Stale cancel outcomes: `settle_cancel` (store.py) applies an outcome only if the order is CANCEL_PENDING **and** the recorded cancel txHash equals the txHash the outcome is about; otherwise the outcome is ignored (logged). Test: R1 fails late after R2 was recorded; R2's record survives and the order stays CANCEL_PENDING.
2. A cancel that cannot land must not block other orders:
   - The global OPERATOR_NONCE_PENDING guard applies only while a recorded cancel is actually pending at the node (broadcast accepted, nonce not yet spent).
   - If the node rejects the raw transaction (broadcast error), set the order to CANCEL_FAILED (visible status, out of the book, not settleable), keep the record, release the global guard. The user may cancel again (new record) or the order returns to OPEN only after the recorded nonce has been spent by another transaction (then the old cancel can never land).
   - Tests: node rejects the cancel; another order can still be planned and settled; the rejected order is CANCEL_FAILED; after a settlement spends that nonce, reconcile moves it to OPEN.
3. Reconcile reads `isOrderCancelled` on-chain whatever the receipt status; if the order is cancelled on-chain the result is CANCELLED even when the operator's cancel reverted.
4. Move `orderHash`, `isOrderCancelled` and pending-nonce RPC reads in `begin_cancel` before the SQLite write transaction; the write transaction only records.
5. Replay evidence check: per side, require `gross >= 0`, seller `routed - dex == gross`, buyer `dex - routed == gross`, `net == gross - approval - fee`; a sign-consistent reversed table (routed worse than DEX, negative gross) must raise REPLAY_EVIDENCE_MISMATCH.
6. MOCK first approval: the MOCK app charges each wallet's measured first approval unless the order says the allowance is reused (MOCK tracks no allowances, so the conservative default is "first approval"). Update e2e expectations; list old -> new numbers in the report.

## Allowed files
backend/app/orderbook/*, backend/app/execution/fork.py, backend/app/agent/worker.py, backend/app/api/main.py, backend/app/api/retail.py, backend/app/quote_engine/*, backend/app/economics/*, backend/tests/*, tests/e2e/dual-market.spec.cjs, scripts/demo/record.cjs, docs/dual-market/*, frontend/src/Preorders.tsx (status label for CANCEL_FAILED only)

## Acceptance
`.runtime/venv/bin/python -m pytest -q backend/tests/test_review_fixes_retail2.py`

## Process
Heavy commands via `hsk-heavy` (prints the lock holder, exits 75 after 30 min: wait and retry, never bypass). No commits, pushes, broadcasts, test deletions or skips; do not edit ~/hsk-tools; never read keystores or passwords. Done = gate PASS with ~/hsk-tools/specs/retail-fixes3.json; paste the JSON. Report in English under 400 words: per decision, change + before/after test output + old -> new MOCK numbers.
