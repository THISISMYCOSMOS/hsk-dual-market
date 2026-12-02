# OptiMarket demo 133 — timeline

**v2 (2026-12-03):** subtitle cues at 0:10, 0:36, 0:44, 1:08, 1:22, 1:30, 1:44 and 1:52 reworded for accuracy; the explorer scene now ends on the Token transfers tab. Cuts, scene lengths and total length are unchanged. v1 is kept as `OptiMarket-Demo-133-v1.mp4`.

Rendered from `capture/timeline.json` by `scripts/demo/hackathon-133/render-video.cjs`. 120.0 s, 1920x1080, 30 fps.
Scenario: `outputs/데모_시나리오_v3.md` (120-second table). Source offsets are seconds into each raw capture.

Filled values: pool block {N} = 30941311 (mainnet 177, from the Copilot Sources panel); {hash8} = 0x45134008;
block = 36521165; {A} = 0.000928 tUSDT, {B} = 0.000906 tUSDT, {C} = 0.000999 tUSDT, {D} = 0.001021 tUSDT (from the 133 app's retail receipt card).

| Time | Scene | Label | Source @ offset | What is on screen / edit | Subtitle |
|---|---|---|---|---|---|
| 0:00-0:05 | Retail home | Local mock engine | `local/home.png` | still of the retail home (Market tab) | Two opposite orders trade with each other when that beats the DEX quote. |
| 0:05-0:09.1 | Copilot pool question | Local mock engine | `local/local.mp4` @ 3.43 s | typed question + Send | I ask about the WHSK pool. |
| 0:09.1-0:10 | Copilot pool question | Local mock engine | `local/local.mp4` @ 21.28 s | answer arrives; 13.769 s of the 14.769 s model/tool wait cut before it | I ask about the WHSK pool. |
| 0:10-0:18 | Copilot pool question | Local mock engine | `local/local.mp4` @ 22.15 s | answer, then Sources opened (chain 177, block) | Pool data from mainnet 177, block 30941311. Read-only. Model wait cut. |
| 0:18-0:27 | Copilot draft and confirm | Local mock engine | `local/local.mp4` @ 30.10 s | typed request, draft card (no cut, reply took 2.462 s) | I ask for a draft: sell 1,000 WHSK, minimum 0.08. |
| 0:27-0:36 | Copilot draft and confirm | Local mock engine | `local/local.mp4` @ 39.10 s | Final order form conditions opened, Confirm, form shows 0.08 | I confirm. Only the form changes. No order is registered. |
| 0:36-0:44 | Trade result without a better route | Local mock engine | `local/local.mp4` @ 49.31 s | quantity 10, Get quote -> 0 USDT savings, Original route estimate 100% DEX | I try a small order, 10 WHSK. No match beats the DEX after costs: quote only, nothing settles. |
| 0:44-0:52.4 | Operator script on testnet 133 | Testnet 133 | `terminal/terminal.mp4` @ 0.00 s | replayed command + recorded output | A separate 0.012 WHSK test order, settled earlier on testnet 133 by the operator script. Recorded output. |
| 0:52.4-1:02 | Operator script on testnet 133 | Testnet 133 | `terminal/terminal.mp4` @ 8.41 s | settlementTx / receiptStatus / block / route highlighted | Status 1. Tx 0x45134008, block 36521165. |
| 1:02-1:08 | Retail testnet receipt in the 133 app | Testnet 133 | `testnet/card.mp4` @ 0.00 s | card, pointer on the tx link | The app shows the same tx. |
| 1:08-1:22 | Retail testnet receipt in the 133 app | Testnet 133 | `testnet/card.mp4` @ 6.00 s | seller row, buyer row | Seller received 2.4% more than the DEX quote. Buyer paid 2.2% less. Both after fees. |
| 1:22-1:30 | Receipt note | Testnet 133 | `testnet/card.mp4` @ 20.00 s | card note paragraph | Quote comparison on a tiny pool we seeded. It shows the mechanism, not the size of a real saving. |
| 1:30-1:31.7 | HashKey testnet explorer | Testnet 133 | `testnet/card.mp4` @ 28.38 s | click on the card's tx link | Same tx on the HashKey testnet explorer: Success. WHSK and tUSDT move between the two wallets in one transaction. |
| 1:31.7-1:44 | HashKey testnet explorer | Testnet 133 | `testnet/explorer-v2.mp4` @ 0.00 s | explorer tab (page-load wait cut): about 5 s zoom on Status / Block, then the Token transfers tab | Same tx on the HashKey testnet explorer: Success. WHSK and tUSDT move between the two wallets in one transaction. |
| 1:44-1:52 | Institutional testnet receipt | Testnet 133 | `testnet/institution.mp4` @ 0.20 s | scroll to the institutional receipt card | An institutional order was also settled on 133 by script. Tx 0xb67ca269, Success. |
| 1:52-2:00 | Closing | Testnet 133 | `terminal/closing.png` | closing card (still) | One transaction on HashKey testnet 133: both sides beat the DEX quote. Settled by script, test token, pool seeded by us. |
