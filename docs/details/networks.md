# Network details and the 133 settlement path

Back to the [README](../../README.md).

**Mainnet 177, read-only.** The Copilot tools read the HSKSwap pool and QuoterV2 and pin each reading to a block. Nothing is sent to chain 177.

| Item | Address (chain 177) |
|---|---|
| WHSK | `0xB210D2120d57b758EE163cFfb43e73728c471Cf1` |
| USDT | `0xF1B50eD67A9e2CC94Ad3c477779E2d4cBfFf9029` |
| WHSK/USDT pool (HSKSwap, 0.30%) | `0x4ff515761864e7838B0AdB8b5b2B8B7A068905dC` |
| QuoterV2 | `0x603f70466fDdbE3F238220B9a74FFF419a2BbFDD` |
| SwapRouter02 | `0x2c16f75b95Cf1390c328aB70e2CEE7f4b80bD8F3` |
| GasPriceOracle (predeploy) | `0x420000000000000000000000000000000000000F` |

Source: `config/network/mainnet.json`, `shared/networks/settlement.json`. The same code also has a mainnet execution path, off by default (`HSK_ENABLE_MAINNET_TRADING`) and never used. No settlement contract is deployed on 177.

**Testnet 133, settlement.** The retail trade on 133 does not use the mainnet pool. We found no verified liquid retail pool on 133, so we deployed a test market and settle there. The benchmark for a 133 trade is the 133 QuoterV2 quote on our own pool, read at a pinned block.

| Item | Address (chain 133) |
|---|---|
| `QuotedRetailSettlement` | [`0xC475AeFe40ce3555135B14F1ff8f2a72D281a695`](https://testnet-explorer.hskchain.net/address/0xC475AeFe40ce3555135B14F1ff8f2a72D281a695) |
| tUSDT (test-only token, minter-only) | [`0x23f4B4Fe3f83c4d9Bb835bEaAD949d35d8a87640`](https://testnet-explorer.hskchain.net/address/0x23f4B4Fe3f83c4d9Bb835bEaAD949d35d8a87640) |
| WHSK/tUSDT pool (0.30%, seeded by us) | [`0x7d20253128D0D64260371A38Ec6951eB38C042F1`](https://testnet-explorer.hskchain.net/address/0x7d20253128D0D64260371A38Ec6951eB38C042F1) |
| WHSK (testnet) | [`0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6`](https://testnet-explorer.hskchain.net/address/0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6) |
| SwapRouter / QuoterV2 on 133 | `0xa6914E66690c6794244B5f66a09eAEbf66254237` / `0x73820d9eE5Bf1BfcD429580320FC7A374E8fa1cC` (deployer not recorded in this repo; addresses from `scripts/integration/plan_retail_testnet.py`) |
| `InstitutionalSettlement` | [`0xa38805EF6a8B43123DE7b1F9DC6aD7A99FC9EF4b`](https://testnet-explorer.hskchain.net/address/0xa38805EF6a8B43123DE7b1F9DC6aD7A99FC9EF4b) |
| `InstitutionalDemo` (fixture, test-token seeding) | [`0x9C0fC8F145B7436e7525AD944BF64f79d15A0103`](https://testnet-explorer.hskchain.net/address/0x9C0fC8F145B7436e7525AD944BF64f79d15A0103) |
| Operator and deployer (retail) | `0x82E842F3e91C8d8A29A31fCdd452Dd52733f1Ea4` |

**How a 133 settlement uses the chain.**

1. The backend reads the 133 QuoterV2 at the head block and prices the operator's gas from `gas units x base fee` plus `getOperatorFee` and `getL1Fee` of the GasPriceOracle, read at the quote block.
2. `preflight` simulates the exact transaction with `eth_call` at the current head (on 177 that must be the quote block; on 133 the quote block may be up to 10 blocks older), estimates its gas with `eth_estimateGas`, and re-checks the head before returning.
3. The operator sends `settleQuoted(plan, benchmarks)`. The contract re-reads the quotes at inclusion and reverts with `QuoteChanged` if any benchmark moved.
4. The contract moves tokens, pays the service fee and emits `PlanResult`, `OrderFilled` and `DirectTrade` (or `DexTrade` for a DEX leg).
5. The backend reads the receipt, checks the events against the plan and records balances at block N-1 and block N.

On 133 the quote-to-preflight path allows up to 10 blocks of lag because the public RPC is slow (see [Limitations](../../README.md#limitations)). On 177 the quote block must still be the head.
