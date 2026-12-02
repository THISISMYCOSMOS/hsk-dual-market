"""One retail settlement on HashKey testnet 133 through the deployed QuotedRetailSettlement.

Default: rehearse on a disposable local Anvil fork of 133 with fresh wallets (nothing is broadcast).
--live: send for real from the test wallets (seller wraps HSK, both approve, operator settles).
Only run --live with the user's explicit approval.
"""

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from eth_account import Account
from eth_account.messages import encode_typed_data
from web3 import IPCProvider, Web3

from backend.app.execution.authorized import (
    ROOT, Authorization, Participant, admit_market, messages, networks, prepare, receipt_report,
)
from backend.app.schemas.orders import Order

RPC = os.getenv("HSK_TESTNET_RPC", "https://testnet.hsk.xyz")
os.environ.setdefault("HSK_QUOTE_WINDOW_SECONDS", "15")  # public 133 RPC is ~300 ms per call
# Quote to preflight took ~9 s (6 blocks of 2 s) from here; allow 10 blocks on 133 only.
os.environ.setdefault("HSK_TESTNET_SNAPSHOT_LAG_BLOCKS", "10")
WALLETS = Path(os.getenv("HSK_TESTNET_WALLETS", ROOT / ".runtime/testnet-wallets/test"))
RUNTIME_HASH = "0x31dd2b4c047051b24f134cd6d89abe42b3f8674ba967b9945ee34e0d093e6a31"
# The seed pool is shallow (about 0.039 WHSK / 0.0031 tUSDT), so the operator cost (~60-80 micro-tUSDT
# at 1 gwei) is the same order as the saving. A 0.012/0.008 hybrid saved 73 and was refused live at a
# cost of 78; equal sizes settle fully direct (no swap gas) and the buyer avoids most of the pool impact.
SELL, SELL_MIN = 12 * 10**15, 720    # 0.012 WHSK for at least 0.00072 tUSDT
BUY, BUY_MAX = 12 * 10**15, 1200     # 0.012 WHSK for at most 0.0012 tUSDT
FEE_CAP = 200                        # 0.0002 tUSDT for maxCost and maxServiceFee
BUDGET_WEI = 10**16                  # operator gas budget, 0.01 HSK
ERC20 = json.loads((ROOT / "contracts/out/IHSKSwap.sol/IERC20.json").read_text())["abi"]
EXTRA = Web3().eth.contract(abi=[
    {"type": "function", "name": "deposit", "stateMutability": "payable", "inputs": [], "outputs": []},
    {"type": "function", "name": "mint", "stateMutability": "nonpayable",
     "inputs": [{"name": "to", "type": "address"}, {"name": "value", "type": "uint256"}], "outputs": []},
]).abi


@contextmanager
def local_fork(tmp):
    ipc = str(Path(tmp) / "node.ipc")
    anvil = shutil.which("anvil") or str(Path.home() / ".foundry/bin/anvil")
    proc = subprocess.Popen([anvil, "--quiet", "--port", "0", "--ipc", ipc, "--fork-url", RPC],
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for _ in range(300):
            if proc.poll() is not None:
                raise RuntimeError("anvil: " + proc.stderr.read().decode()[-500:])
            if Path(ipc).exists():
                break
            time.sleep(0.1)
        w3 = Web3(IPCProvider(ipc, timeout=90))
        if w3.eth.chain_id != 133:
            raise RuntimeError("FORK_NOT_133")
        yield w3
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def keystore(name):
    # "trader" reads the test group; "demo/trader" reads a sibling group next to it.
    folder = WALLETS.parent if "/" in name else WALLETS
    data = json.loads((folder / f"{name}.json").read_text())
    return Account.from_key(Account.decrypt(data, (folder / f"{name}.password").read_text().strip()))


def run(w3, live, seller_name="trader", buyer_name="trader-2", intercept=None):
    cfg = networks()["133"]
    contract = w3.eth.contract(
        address=Web3.to_checksum_address(cfg["retailSettlement"]),
        abi=json.loads((ROOT / "contracts/out/QuotedRetailSettlement.sol/QuotedRetailSettlement.json").read_text())["abi"],
    )
    operator = contract.functions.operator().call()
    whsk, usdt = admit_market(w3, contract, 133, operator, RUNTIME_HASH)
    tokens = [w3.eth.contract(address=a, abi=ERC20 + EXTRA) for a in (whsk, usdt)]
    sent = []

    if live:
        seller, buyer, signer = keystore(seller_name), keystore(buyer_name), keystore("deployer")
        if signer.address != operator:
            raise ValueError("OPERATOR_KEY_MISMATCH")

        def send(account, call, value=0):
            tx = call.build_transaction({"from": account.address, "value": value,
                                         "nonce": w3.eth.get_transaction_count(account.address), "chainId": 133})
            digest = w3.eth.send_raw_transaction(account.sign_transaction(tx).raw_transaction)
            receipt = w3.eth.wait_for_transaction_receipt(digest, timeout=120)
            sent.append(dict(tx=w3.to_hex(digest), status=receipt.status, block=receipt.blockNumber))
            if receipt.status != 1:
                raise RuntimeError("TX_FAILED " + w3.to_hex(digest))

        # The buyer holds tUSDT but no HSK for its approval gas: the operator tops it up once.
        if w3.eth.get_balance(buyer.address) < 10**15:
            tx = {"to": buyer.address, "value": 2 * 10**15, "gas": 21000, "gasPrice": w3.eth.gas_price,
                  "nonce": w3.eth.get_transaction_count(signer.address), "chainId": 133}
            digest = w3.eth.send_raw_transaction(signer.sign_transaction(tx).raw_transaction)
            receipt = w3.eth.wait_for_transaction_receipt(digest, timeout=120)
            sent.append(dict(tx=w3.to_hex(digest), status=receipt.status, block=receipt.blockNumber))
            if receipt.status != 1:
                raise RuntimeError("TX_FAILED " + w3.to_hex(digest))
        # tUSDT is test-only and minter-only; the operator (its minter) gives a new buyer 1 tUSDT.
        if tokens[1].functions.balanceOf(buyer.address).call() < BUY_MAX + 2 * FEE_CAP:
            send(signer, tokens[1].functions.mint(buyer.address, 10**6))
    else:
        seller, buyer = Account.create(), Account.create()
        for who in (seller, buyer, operator):
            w3.provider.make_request("anvil_setBalance", [getattr(who, "address", who), hex(10**18)])
            w3.provider.make_request("anvil_impersonateAccount", [getattr(who, "address", who)])
        # tUSDT is minter-only; the deployer is both its minter and the settlement operator (impersonated above).
        minter = operator

        def send(account, call, value=0):
            address = getattr(account, "address", account)
            digest = call.transact({"from": address, "value": value})
            receipt = w3.eth.wait_for_transaction_receipt(digest)
            sent.append(dict(tx=w3.to_hex(digest), status=receipt.status, block=receipt.blockNumber))
            if receipt.status != 1:
                raise RuntimeError("FORK_TX_FAILED")

        send(minter, tokens[1].functions.mint(buyer.address, 10**6))

    # Idempotent setup: a rerun after a refused route reuses the wrapped WHSK and approvals already on chain.
    def allowance(token, owner):
        return int.from_bytes(w3.eth.call({"to": token.address, "data": "0xdd62ed3e"
                              + owner[2:].lower().rjust(64, "0") + contract.address[2:].lower().rjust(64, "0")}), "big")

    if tokens[0].functions.balanceOf(seller.address).call() < SELL:
        send(seller, tokens[0].functions.deposit(), value=SELL)
    if allowance(tokens[0], seller.address) < SELL:
        send(seller, tokens[0].functions.approve(contract.address, SELL))
    if allowance(tokens[1], buyer.address) < BUY_MAX + 2 * FEE_CAP:
        send(buyer, tokens[1].functions.approve(contract.address, BUY_MAX + 2 * FEE_CAP))

    expiry = max(int(time.time()), w3.eth.get_block("latest").timestamp) + 3600
    common = dict(nonce=str(int(time.time())), expiry=str(expiry), allowPartial=False, allowFallback=False,
                  priority="SAVINGS", maxCost=str(FEE_CAP), maxServiceFee=str(FEE_CAP), minSaving="1")
    orders = [
        Order(maker=seller.address, tokenIn=whsk, tokenOut=usdt, kind="EXACT_IN", fixedAmount=str(SELL),
              limitAmount=str(SELL_MIN), timing="IMMEDIATE", allowDex=True, **common),
        Order(maker=buyer.address, tokenIn=usdt, tokenOut=whsk, kind="EXACT_OUT", fixedAmount=str(BUY),
              limitAmount=str(BUY_MAX), timing="LIMIT", allowDex=False, **common),
    ]
    auth = Authorization(
        chainId=133, contract=contract.address, codeHash=RUNTIME_HASH, operator=operator,
        approvedWallets=[seller.address, buyer.address], maxWHSKRaw=SELL, gasLimit=1_500_000,
        gasPriceCapWei=max(w3.eth.gas_price * 2, 10**9), operatorBudgetWei=BUDGET_WEI, expires=expiry,
        participants=[Participant(order=o, reusedAllowance=True) for o in orders],
    )
    for i, (p, who) in enumerate(zip(auth.participants, (seller, buyer))):
        policy, settlement = messages(auth, contract, p)
        sign = lambda data: w3.to_hex(who.sign_message(encode_typed_data(full_message=data)).signature)
        auth.participants[i] = p.model_copy(update={"policySignature": sign(policy),
                                                     "settlementSignature": sign(settlement)})
    plan, tx, estimate, comparison = prepare(w3, contract, auth)
    if intercept:  # a caller that sends its own settlement (retail_refusal_133.py); default flow is unchanged
        return intercept(dict(w3=w3, live=live, contract=contract, auth=auth, plan=plan, tx=tx, estimate=estimate,
                              comparison=comparison, seller=seller, buyer=buyer, operator=operator,
                              signer=signer if live else operator, whsk=whsk, usdt=usdt, tokens=tokens, send=send,
                              sent=sent))
    operator_before = w3.eth.get_balance(operator)
    if live:
        raw = signer.sign_transaction(dict(tx, chainId=133, nonce=w3.eth.get_transaction_count(operator)))
        digest = w3.eth.send_raw_transaction(raw.raw_transaction)
    else:
        digest = w3.eth.send_transaction(dict(tx, **{"from": operator}))
    receipt = w3.eth.wait_for_transaction_receipt(digest, timeout=120)
    report = receipt_report(w3, contract, plan, receipt, auth.participants)
    return dict(
        evidence="TESTNET_133" if live else "TESTNET_133_FORK_REHEARSAL",
        chainId=133, contract=contract.address, operator=operator,
        seller=seller.address, buyer=buyer.address, setupTxs=sent,
        settlementTx=w3.to_hex(digest), receiptStatus=receipt.status, block=receipt.blockNumber,
        gasUsed=receipt.gasUsed, operatorDebitWei=str(operator_before - w3.eth.get_balance(operator)),
        route=comparison["selected"]["kind"], estimate=estimate, report=report,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="broadcast on testnet 133 (needs approval)")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--seller", default="trader", help='keystore name, e.g. "demo/trader" (live only)')
    parser.add_argument("--buyer", default="trader-2", help='keystore name, e.g. "demo/trader-2" (live only)')
    args = parser.parse_args()
    if args.live:
        result = run(Web3(Web3.HTTPProvider(RPC, request_kwargs={"timeout": 30})), live=True,
                     seller_name=args.seller, buyer_name=args.buyer)
    else:
        with tempfile.TemporaryDirectory() as tmp, local_fork(tmp) as w3:
            result = run(w3, live=False)
    text = json.dumps(result, indent=2, default=str)
    if args.out:
        args.out.write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
