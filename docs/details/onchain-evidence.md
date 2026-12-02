# On-chain evidence on chain 133, in full

Back to the [README](../../README.md).

Every row comes from the JSON files under `reports/dual-market/`. Explorer: https://testnet-explorer.hskchain.net.

## Transactions

| What | Tx | Block | Result |
|---|---|---|---|
| Retail settlement, `DIRECT_MATCH`, demo wallets | [0x45134008...b999](https://testnet-explorer.hskchain.net/tx/0x4513400863a53b7d8d5a72d2479dfa47c33a6ab9c6f0cc26bd9836d36d21b999) | 36521165 | status 1, gas used 750,980 |
| Demo trade setup (4 txs, steps unlabeled in the file) | `setupTxs` in `retail-testnet-trade-demo.json` | 36521124 to 36521133 | all status 1 |
| Retail settlement, `DIRECT_MATCH`, first wallets | [0x2c784ec8...f2e0](https://testnet-explorer.hskchain.net/tx/0x2c784ec8d1b18df4538adf70458a911f617dd51ea154d6456fed520c327cf2e0) | 36520077 | status 1, gas used 733,933 |
| First trade setup (4 txs: operator gas top-up of 0.002 HSK, seller wrap of 0.012 HSK, seller approval, buyer approval of 2,800 micro-tUSDT) | `setupTxs[]` in `retail-testnet-trade.json`, e.g. [0xd92dcd63...1324](https://testnet-explorer.hskchain.net/tx/0xd92dcd635eb384b117d209aa491295a6ec705d1cda50c2d1b217678d7a741324) | 36519623 to 36519632 | all status 1 |
| Retail market deployment (13 txs: tUSDT, pool, settlement, seeding) | `transactions[]` in `retail-testnet-deployment.json` | 36518234 to 36518257 | all status 1. In order: create TestUSDT, create SeedLiquidity, mint tUSDT, wrap HSK, create pool, initialize pool, approve WHSK, approve tUSDT, provide liquidity, three tUSDT transfers, create `QuotedRetailSettlement`. The 13 transactions are listed in `transactions[]` of `reports/dual-market/retail-testnet-deployment.json` |
| Institutional settlement deployment | [0xe892ca7d...606e](https://testnet-explorer.hskchain.net/tx/0xe892ca7dcec3caa86f8abc05144cbbc1d9b5782831c72c00e3d048a7f969606e) | 36430972 | status 1 |
| Institutional settlement, event `Settled(bytes32,bytes32)` | [0xb67ca269...1ac](https://testnet-explorer.hskchain.net/tx/0xb67ca2699f27cdd75376c04f10427541e5b715f94a9b83074e25531121dca1ac) | 36431008 | status 1 |

The first trade's setup txs came from a first `--live` attempt that stopped before settlement (`NO_BETTER_ROUTE` at other sizes). The rerun reused them (`note` in `retail-testnet-trade.json`).

## Institutional result

The receipt in `reports/dual-market/institution-testnet-evidence.json` was re-read with read-only RPC calls (`transactionsSent: 0`). The deployed runtime code (4,126 bytes) matches a local build of the contract source (`runtimeMatches: true`). The build used `forge build --offline` with Solidity 0.8.26, Paris EVM, optimizer 200 runs, via IR. The file records the method: simulate contract creation with `eth_call` at the settlement block and compare the full result with `eth_getCode`.

## Explorer source verification

On 2026-12-03 the three settlement contracts on 133 were verified on the Blockscout explorer with `forge verify-contract --verifier blockscout` (forge 1.5.1, solc 0.8.26, optimizer 200 runs, via-IR, EVM paris). The explorer API `/api/v2/smart-contracts/<address>` returns `is_verified: true` for each. Result: `reports/dual-market/explorer-verification-133.json`.

| Contract | Address | Explorer |
|---|---|---|
| `QuotedRetailSettlement` | `0xC475AeFe40ce3555135B14F1ff8f2a72D281a695` | [source](https://testnet-explorer.hskchain.net/address/0xC475AeFe40ce3555135B14F1ff8f2a72D281a695?tab=contract) |
| `InstitutionalSettlement` (current) | `0x52bE78f52492d6Ce4f0A0E39d32f0BA2396e211D` | [source](https://testnet-explorer.hskchain.net/address/0x52bE78f52492d6Ce4f0A0E39d32f0BA2396e211D?tab=contract) |
| `InstitutionalSettlement` (earlier) | `0xa38805EF6a8B43123DE7b1F9DC6aD7A99FC9EF4b` | [source](https://testnet-explorer.hskchain.net/address/0xa38805EF6a8B43123DE7b1F9DC6aD7A99FC9EF4b?tab=contract) |

The WHSK/tUSDT test pool and tUSDT are not verified. Independent of the explorer, the deployed code was also compared with the source build by read-only RPC:

- Institutional: the byte-for-byte bytecode comparison above.
- Retail: the runtime code of `QuotedRetailSettlement` at `0xC475AeFe40ce3555135B14F1ff8f2a72D281a695` matches the source build byte for byte (keccak `0x31dd2b4c047051b24f134cd6d89abe42b3f8674ba967b9945ee34e0d093e6a31`, 11,249 bytes; forge 1.5.1, solc 0.8.26, 200 runs, via-IR). Three read-only checks pass: the chain code equals an `eth_call` replay of the creation input at block 36518256, the creation input's initcode equals the forge artifact, and the forge runtime with immutables filled in equals the chain code, metadata hash included. Reproduce: `python3 scripts/integration/check_retail_bytecode.py`; result: `reports/dual-market/retail-bytecode-check.json`.


Read-only check of the deployment itself (market addresses, operator, code hash), from the repository root after `forge build --offline --root contracts --quiet`:

```sh
.runtime/venv/bin/python -m scripts.integration.check_retail_testnet 0xC475AeFe40ce3555135B14F1ff8f2a72D281a695 0x82E842F3e91C8d8A29A31fCdd452Dd52733f1Ea4 0x31dd2b4c047051b24f134cd6d89abe42b3f8674ba967b9945ee34e0d093e6a31
```

It calls `admit_market` against `https://testnet.hsk.xyz` and prints the chain, contract, WHSK and tUSDT addresses (run 2026-12-03, about 14 s).
