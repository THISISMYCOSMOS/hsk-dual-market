"""Build and sign the retail Authorization (auth.json) from the run state. Keys stay in memory.

Usage (deploy worktree root): .runtime/venv/bin/python ~/hsk-tools/retail_auth.py <state.json> <auth.json>
Reads RPC from HSK_TESTNET_RPC (default public testnet); only read calls are made.
"""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.getcwd())
from eth_account import Account  # noqa: E402
from eth_account.messages import encode_typed_data  # noqa: E402
from web3 import Web3  # noqa: E402
from backend.app.execution.authorized import Authorization, Participant, messages  # noqa: E402
from backend.app.execution import authorized as executor  # noqa: E402
from backend.app.schemas.orders import Order  # noqa: E402

KS, PW = Path.home() / ".foundry/keystores", Path.home() / "hsk-tools/wallets"
WHSK = "0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6"


def key(name):
    acct = f"hsk-retail-{name}"
    return Account.from_key(Account.decrypt(json.loads((KS / acct).read_text()),
                                            (PW / f"{acct}.password").read_text().strip()))


state = json.loads(Path(sys.argv[1]).read_text())
s = state["sizes"]
w3 = Web3(Web3.HTTPProvider(os.getenv("HSK_TESTNET_RPC", "https://testnet.hsk.xyz"), request_kwargs={"timeout": 15}))
assert w3.eth.chain_id == 133
abi = json.loads(Path("contracts/out/QuotedRetailSettlement.sol/QuotedRetailSettlement.json").read_text())["abi"]
contract = w3.eth.contract(address=Web3.to_checksum_address(state["settlement"]), abi=abi)
# Verify the deployed market (and, on the fixed executor, operator + code hash) before the pair is registered.
if hasattr(executor, "admit_market"):
    executor.admit_market(w3, contract, 133, state["operator"], state["codeHash"])
else:  # executor at 65b1978: checked_market verifies and registers
    executor.checked_market(contract, 133)
seller, buyer = key("seller"), key("buyer")
usdt = Web3.to_checksum_address(state["usdt"])
expiry = int(time.time()) + 3600
orders = [
    Order(maker=seller.address, tokenIn=WHSK, tokenOut=usdt, kind="EXACT_IN", fixedAmount=str(s["SELL_WHSK"]),
          limitAmount=str(s["SELL_MIN_USDT_MICRO"]), nonce="1", expiry=str(expiry), timing="IMMEDIATE",
          allowPartial=False, allowDex=True, allowFallback=False, priority="SAVINGS", maxCost="50000", minSaving="1"),
    Order(maker=buyer.address, tokenIn=usdt, tokenOut=WHSK, kind="EXACT_OUT", fixedAmount=str(s["BUY_WHSK"]),
          limitAmount=str(s["BUY_MAX_USDT_MICRO"]), nonce="1", expiry=str(expiry), timing="LIMIT",
          allowPartial=False, allowDex=False, allowFallback=False, priority="SAVINGS", maxCost="50000", minSaving="1"),
]
people = [Participant(order=o, reusedAllowance=False, approvalReceipt=state[f"{n}ApproveTx"])
          for o, n in zip(orders, ("seller", "buyer"))]
auth = Authorization(
    chainId=133, contract=contract.address, codeHash=state["codeHash"], operator=state["operator"],
    approvedWallets=[seller.address, buyer.address], maxWHSKRaw=s["SELL_WHSK"], gasLimit=1_500_000,
    gasPriceCapWei=s["GAS_PRICE_CAP_WEI"], operatorBudgetWei=10**16, expires=expiry, participants=people)
for i, (p, who) in enumerate(zip(people, (seller, buyer))):
    policy, settlement = messages(auth, contract, p)
    sign = lambda data: w3.to_hex(who.sign_message(encode_typed_data(full_message=data)).signature)  # noqa: E731
    auth.participants[i] = p.model_copy(update={"policySignature": sign(policy), "settlementSignature": sign(settlement)})
Path(sys.argv[2]).write_text(auth.model_dump_json(indent=2))
print("auth written; expires", expiry)
