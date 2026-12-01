# README policy measurement

Old = commit 287d12b (3% benefit-split rule). New = current worktree (split removed, minimum fee, equal fee for every participant of a multi-party match).

## Data labels
- Quotes: **SYNTHETIC_QUOTE**. The engine has no loader for recorded multi-size mainnet quotes; the fixture pool (81,000 USDT per WHSK, 0.3% fee) is used with the measured first-approval cost (backend/fixtures/retail-measured-costs.json, mainnet-fork block 30,592,078). Every row carries this label.
- Counter orders: **SYNTHETIC** in every row.
- Operator direct cost per settlement: 38648 micro-USDT (measured). Recovery = total fees / this cost.
- Input set: 960 cases, sha256 `7a27f8e383b122652897f11fb64aafc8aa122d9c86fcc232dc0f67450eaefb96` (identical for both runs; verified before writing).
- Units: micro-USDT unless stated. Net saving = saving vs the DEX route after all costs and fees.

## Reproduce
```
git -C ~/hsk-wt/retail archive 287d12b | tar -x -C /tmp/rev-287d12b   # once
PYTHONPATH=/tmp/rev-287d12b python scripts/measure/readme_policy.py --label old --out /tmp/readme-old.json
PYTHONPATH=. python scripts/measure/readme_policy.py --label new --baseline /tmp/readme-old.json --report reports/dual-market/readme-measurement
```

## Grid and denominators
Sides ['Sell', 'Buy'], sizes ['0.03', '1', '10', '100', '1000'] WHSK, counter shapes ['same_size', 'partial_60', 'two_orders', 'none'], signed minimum net saving ['0', '1', '25pct', '100pct'] (0 = taker 0 and counters 1, the only way the engine lets the DEX fallback win; 25pct/100pct of each side's expected even-split saving), signed fee cap ['absent', '0', '1000'] (absent = maxCost), taker modes ['IMMEDIATE_FALLBACK', 'LIMIT_SAVINGS']. Denominator of tables 1-2: cases that have at least one counter order (the `none` shape only has a DEX route).

## 1. Overall
| | old | new |
|---|---|---|
| cases total | 960 | 960 |
| cases with a counter order (denominator) | 720 | 720 |
| direct route selected (any kind) | 252 / 720 | 168 / 720 |
| DEX route selected | 78 / 960 | 92 / 960 |
| no route | 630 / 960 | 700 / 960 |
| dropped (invalid input) | 0 | 0 |

Blocked cases (counter order present, no direct route selected), by reason:

| reason | old | new |
|---|---|---|
| FEE_ROOM_UNAVAILABLE | 0 | 84 |
| INSUFFICIENT_SAVING | 468 | 468 |

New engine settles a direct match the old one did not: 0 cases. Old settles, new does not: 84 cases.

## 2. By size (cases with a counter order)
Net savings are for selected direct routes; counter side = sum over counter orders.

| size WHSK | engine | direct / cases | taker net median (min) | counter net median (min) | fee median | recovery median | selected with fee>=1 |
|---|---|---|---|---|---|---|---|
| 0.03 | old | 0 / 144 | None (None) | None (None) | None | - | 0 |
| 0.03 | new | 0 / 144 | None (None) | None (None) | None | - | 0 |
| 1 | old | 0 / 144 | None (None) | None (None) | None | - | 0 |
| 1 | new | 0 / 144 | None (None) | None (None) | None | - | 0 |
| 10 | old | 24 / 144 | 562 (534) | 563 (534) | 0 | 0.0% | 8 |
| 10 | new | 16 / 144 | 546 (546) | 547 (547) | 16 | 0.1% | 16 |
| 100 | old | 108 / 144 | 22131 (12804) | 22132 (12804) | 0 | 0.0% | 24 |
| 100 | new | 72 / 144 | 14354 (12811) | 22569 (12811) | 442 | 3.4% | 72 |
| 1000 | old | 120 / 144 | 301898 (186758) | 301899 (186984) | 0 | 0.0% | 28 |
| 1000 | new | 80 / 144 | 195421 (186775) | 300132 (186775) | 3388 | 18.8% | 80 |

Smallest size where a direct match is selected with fee >= 1: old 10.0, new 10.0 WHSK.

## 3. Worse cases
Cases where the taker or the counter side nets less in the new engine than in the old one (both selected a route): **182**. Full list in the JSON (`worseCases`).

| old route | new route | cases | worst taker delta | worst counter delta |
|---|---|---|---|---|
| DIRECT | DEX_ONLY | 6 | -322366 | -322366 |
| DIRECT | DIRECT | 64 | -10638 | -10638 |
| HYBRID | DEX_ONLY | 4 | -192784 | -192784 |
| HYBRID | HYBRID | 56 | -6766 | -6759 |
| MULTI | DEX_ONLY | 4 | -302131 | -302132 |
| MULTI | MULTI | 48 | -106710 | -2000 |

Largest 15 total losses:

| case | old -> new | taker delta | counter delta | new fees |
|---|---|---|---|---|
| 386 | DIRECT -> DEX_ONLY | -322366 | -322366 | [0] |
| 866 | DIRECT -> DEX_ONLY | -322366 | -322366 | [0] |
| 914 | MULTI -> DEX_ONLY | -302131 | -302132 | [0] |
| 434 | MULTI -> DEX_ONLY | -301898 | -301899 | [0] |
| 890 | HYBRID -> DEX_ONLY | -192784 | -192784 | [0] |
| 410 | HYBRID -> DEX_ONLY | -192551 | -192551 | [0] |
| 290 | DIRECT -> DEX_ONLY | -23266 | -23266 | [0] |
| 770 | DIRECT -> DEX_ONLY | -23266 | -23266 | [0] |
| 818 | MULTI -> DEX_ONLY | -22132 | -22133 | [0] |
| 338 | MULTI -> DEX_ONLY | -22131 | -22132 | [0] |
| 794 | HYBRID -> DEX_ONLY | -13208 | -13208 | [0] |
| 314 | HYBRID -> DEX_ONLY | -13207 | -13207 | [0] |
| 384 | DIRECT -> DIRECT | -9670 | -9670 | [9670, 9670] |
| 385 | DIRECT -> DIRECT | -9670 | -9670 | [9670, 9670] |
| 390 | DIRECT -> DIRECT | -9670 | -9670 | [9670, 9670] |

## 4. Limits found
- Smallest size with a selected direct match and fee >= 1: old 10.0, new 10.0 WHSK (this grid).
- Size 0.03 WHSK: the new engine selects no direct route in any of 144 cases with a counter order.
- Size 1 WHSK: the new engine selects no direct route in any of 144 cases with a counter order.
- Size 10 WHSK: median operator cost recovery is 0.1% (< 100%).
- Size 100 WHSK: median operator cost recovery is 3.4% (< 100%).
- Size 1000 WHSK: median operator cost recovery is 18.8% (< 100%).
- New engine direct selections with a zero fee: 0.
- Cases the new engine blocks that the old one settled: 84.
- Cases the new engine settles that the old one did not: 0.

Counter orders and quotes are synthetic; none of these numbers is an observed mainnet result.
