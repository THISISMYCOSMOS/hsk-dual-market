"""Retail testnet rehearsal on a LOCAL fork of chain 133 with the real faucet-funded wallets.

Same forge scripts and executor functions as backend/tests/testnet_retail_fork.py, but:
- the four real keystore wallets with their real fork balances (no anvil_setBalance),
- the real testnet gas price (~1 gwei, not 10 gwei),
- reduced sizes that fit 0.1 HSK per wallet.
Private keys are decrypted in memory only and never printed. Only the local fork receives transactions.

Run from the deploy worktree root:
  cd ~/hsk-wt/retail-deploy && .runtime/venv/bin/python ~/hsk-tools/retail_rehearsal.py
"""

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.getcwd())
from eth_account import Account  # noqa: E402
from web3 import Web3  # noqa: E402
from backend.tests.authorized_fork import artifact, approve, send, settle  # noqa: E402
from backend.tests.fork_settlement import fork, rpc  # noqa: E402
from backend.tests.testnet_retail_fork import WHSK_ABI, forge_script  # noqa: E402
from backend.app.execution.authorized import checked_market  # noqa: E402
from backend.app.schemas.orders import Order  # noqa: E402

TESTNET = "https://testnet.hsk.xyz"
PORT = 8764
KS = Path.home() / ".foundry/keystores"
PW = Path.home() / "hsk-tools/wallets"
OUT = Path.home() / "hsk-tools/rehearsal/retail-rehearsal.json"

SIZES = dict(
    LIQUIDITY_WHSK=6 * 10**16,       # 0.06 WHSK in the pool
    SELL_WHSK=10**16,                # seller sells 0.01 WHSK (EXACT_IN)
    BUY_WHSK=6 * 10**15,             # buyer buys 0.006 WHSK (EXACT_OUT)
    SELL_MIN_USDT_MICRO=650,         # seller receives at least 0.000650 tUSDT
    BUY_MAX_USDT_MICRO=600,          # buyer pays at most 0.000600 tUSDT
    MINT_USDT_MICRO=1_000_000,       # 1 tUSDT minted to the buyer (test token, no value)
    DEPLOY_BUDGET_WEI=10**16,        # 0.01 HSK cap for the settlement contract deployment
    GAS_PRICE_CAP_WEI=3 * 10**9,
)


def wallet(name):
    acct = f"hsk-retail-{name}"
    return Account.from_key(Account.decrypt(json.loads((KS / acct).read_text()),
                                            (PW / f"{acct}.password").read_text().strip()))


def main():
    upstream = Web3(Web3.HTTPProvider(TESTNET, request_kwargs={"timeout": 15}))
    assert upstream.eth.chain_id == 133
    head = upstream.eth.get_block("latest")
    anchor, expected = head.number, Web3.to_hex(head.hash)
    deployer, operator, seller, buyer = (wallet(n) for n in ("deployer", "operator", "seller", "buyer"))
    url = f"http://127.0.0.1:{PORT}"
    with tempfile.TemporaryDirectory() as d, fork(Path(d), shutil.which("anvil"), TESTNET, anchor, expected, port=PORT) as w3:
        assert "forkConfig" in rpc(w3, "anvil_nodeInfo", []), "not a local anvil fork"
        rpc(w3, "anvil_setChainId", [133])
        start = {n: w3.eth.get_balance(a.address) for n, a in
                 (("deployer", deployer), ("operator", operator), ("seller", seller), ("buyer", buyer))}
        base = w3.eth.get_block(anchor).baseFeePerGas
        gas_price = max(int(base * 1.25) + 1, upstream.eth.gas_price)
        market = forge_script("DeployTestnetMarket", dict(
            DEPLOYER=deployer.address, USDT_MICRO_PER_WHSK="80713",
            LIQUIDITY_WHSK=str(SIZES["LIQUIDITY_WHSK"]), MINT_TO=buyer.address,
            MINT_USDT_MICRO=str(SIZES["MINT_USDT_MICRO"])), url, deployer.key.hex(), gas_price)
        usdt, pool = Web3.to_checksum_address(market["usdt"]), Web3.to_checksum_address(market["pool"])
        deployed = forge_script("DeployQuoted", dict(
            TESTNET_USDT=usdt, TESTNET_POOL=pool, DEPLOYER=deployer.address, PAUSE_ADMIN=deployer.address,
            SETTLEMENT_OPERATOR=operator.address, FEE_RECIPIENT=deployer.address,
            DEPLOY_BUDGET_WEI=str(SIZES["DEPLOY_BUDGET_WEI"]), GAS_PRICE_CAP_WEI=str(SIZES["GAS_PRICE_CAP_WEI"])),
            url, deployer.key.hex(), gas_price)
        quoted = artifact("QuotedRetailSettlement", "QuotedRetailSettlement")
        contract = w3.eth.contract(address=Web3.to_checksum_address(deployed["deployed"]), abi=quoted["abi"])
        whsk, _ = checked_market(contract, 133)
        erc20 = artifact("IHSKSwap", "IERC20")["abi"]
        tokens = [w3.eth.contract(address=a, abi=erc20) for a in (whsk, usdt)]
        wrap = w3.eth.contract(address=whsk, abi=WHSK_ABI).functions.deposit().build_transaction(
            {"from": seller.address, "value": SIZES["SELL_WHSK"], "gas": 100_000, "gasPrice": gas_price,
             "nonce": w3.eth.get_transaction_count(seller.address)})
        send(w3, seller, {k: wrap[k] for k in ("to", "data", "gas", "value")}, gas_price)
        expiry = max(int(time.time()), w3.eth.get_block("latest").timestamp) + 3600
        actors, orders, approvals = [seller, buyer], [], []
        legs = ((seller, SIZES["SELL_WHSK"], SIZES["SELL_MIN_USDT_MICRO"]),
                (buyer, SIZES["BUY_WHSK"], SIZES["BUY_MAX_USDT_MICRO"]))
        for i, (actor, size, limit) in enumerate(legs):
            approvals.append(approve(w3, actor, tokens[i], contract.address, size if i == 0 else limit, gas_price))
            orders.append(Order(
                maker=actor.address, tokenIn=tokens[i].address, tokenOut=tokens[1 - i].address,
                kind="EXACT_IN" if i == 0 else "EXACT_OUT", fixedAmount=str(size), limitAmount=str(limit),
                nonce="1", expiry=str(expiry), timing="IMMEDIATE" if i == 0 else "LIMIT", allowPartial=False,
                allowDex=i == 0, allowFallback=False, priority="SAVINGS", maxCost="50000", minSaving="1"))
        # Fork-only: anvil suggests 0.875 x latest base fee + 1 gwei. Mine one block with a near-zero base
        # fee so the suggestion is ~1 gwei like the public testnet (1.001 gwei), then settle just above it.
        rpc(w3, "anvil_setNextBlockBaseFeePerGas", [hex(1)])
        rpc(w3, "evm_mine", [])
        settle_price = w3.eth.gas_price + 10**8
        result = settle(w3, contract, operator, actors, orders, approvals, chain_id=133, gas_price=settle_price)
        result["realCostAtPublicPriceHSK"] = result.get("gasUsed", 0) * upstream.eth.gas_price / 1e18 if result.get("gasUsed") else None
        end = {n: w3.eth.get_balance(a.address) for n, a in
               (("deployer", deployer), ("operator", operator), ("seller", seller), ("buyer", buyer))}
        out = dict(
            evidence="TESTNET_FORK_REHEARSAL", upstreamBlock=anchor, gasPriceWei=gas_price, sizes=SIZES,
            deployment=dict(testUSDT=usdt, pool=pool, settlement=contract.address),
            hskSpent={n: (start[n] - end[n]) / 1e18 for n in start},
            hskLeft={n: end[n] / 1e18 for n in end},
            result=result,
        )
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(out, indent=2, default=str) + "\n")
        print(json.dumps({k: out[k] for k in ("deployment", "hskSpent", "hskLeft")}, indent=2))
        print("result keys:", sorted(out["result"]))
        print(json.dumps({k: v for k, v in out["result"].items() if k in ("status", "receiptStatus", "gasUsed", "realizedSavings", "realCostAtPublicPriceHSK", "selected", "netSavings", "savings")}, default=str)[:1500])


if __name__ == "__main__":
    main()
