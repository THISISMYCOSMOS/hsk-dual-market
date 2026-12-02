"""Exercise the 177 signing domain and one-shot adapter exclusively on a disposable IPC fork."""

import argparse
import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from eth_account import Account
from eth_account.messages import encode_typed_data
from .fork_settlement import fork, rpc, fund_token, MARKET, BLOCK, HASH
from ..app.execution.authorized import (
    Authorization,
    Participant,
    messages,
    prepare,
    receipt_report,
)
from ..app.trace import emit
from ..app.schemas.orders import Order

ROOT = Path(__file__).resolve().parents[2]


def run(*, unequal=False, latest=False):
    from web3 import Web3

    url = os.getenv("HSK_FORK_RPC", "https://mainnet.hsk.xyz")
    anchor, expected = BLOCK, HASH
    if latest:
        upstream = Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": 15}))
        if upstream.eth.chain_id != 177:
            raise ValueError("WRONG_CHAIN")
        head = upstream.eth.get_block("latest")
        anchor, expected = head.number, Web3.to_hex(head.hash)
    emit("FORK_ANCHOR", block=anchor, block_hash=expected)
    compiled = ROOT / "contracts/out"
    artifact = json.loads(
        (
            compiled / "QuotedRetailSettlement.sol/QuotedRetailSettlement.json"
        ).read_text()
    )
    with (
        tempfile.TemporaryDirectory() as d,
        fork(
            Path(d),
            shutil.which("anvil") or str(Path.home() / ".foundry/bin/anvil"),
            url,
            anchor,
            expected,
        ) as w3,
    ):
        rpc(w3, "anvil_setChainId", [177])
        operator = Account.create()
        rpc(w3, "anvil_setBalance", [operator.address, hex(10**20)])
        # anvil 1.5.x signs dev-account txs with the node's 31337 id even after anvil_setChainId(177);
        # an impersonated deployer is sent unsigned and so follows the switched chain id.
        deployer = Account.create().address
        rpc(w3, "anvil_setBalance", [deployer, hex(10**20)])
        rpc(w3, "anvil_impersonateAccount", [deployer])
        tx = (
            w3.eth.contract(
                abi=artifact["abi"], bytecode=artifact["bytecode"]["object"]
            )
            .constructor(MARKET, deployer, operator.address, deployer)
            .transact({"from": deployer, "gas": 8_000_000})
        )
        rec = w3.eth.wait_for_transaction_receipt(tx)
        assert rec.status == 1
        contract = w3.eth.contract(address=rec.contractAddress, abi=artifact["abi"])
        expiry = max(int(time.time()), w3.eth.get_block("latest").timestamp) + 3600
        actors = [Account.create(), Account.create()]
        people = []
        for i, (actor, size) in enumerate(zip(actors, (1000, 600))):
            token = w3.eth.contract(
                address=MARKET[i],
                abi=json.loads((compiled / "IHSKSwap.sol/IERC20.json").read_text())[
                    "abi"
                ],
            )
            amount = size * 10**18 if i == 0 else 49_000_000
            fund_token(w3, token, actor.address, amount)
            rpc(w3, "anvil_setBalance", [actor.address, hex(10**18)])
            rpc(w3, "anvil_impersonateAccount", [actor.address])
            w3.eth.wait_for_transaction_receipt(
                token.functions.approve(contract.address, amount).transact(
                    {"from": actor.address, "gas": 100000}
                )
            )
            rpc(w3, "anvil_stopImpersonatingAccount", [actor.address])
            order = Order(
                maker=actor.address,
                tokenIn=MARKET[i],
                tokenOut=MARKET[1 - i],
                kind="EXACT_IN" if i == 0 else "EXACT_OUT",
                fixedAmount=str(size * 10**18),
                limitAmount=str(80_000_000 if i == 0 else 49_000_000),
                nonce="1",
                expiry=str(expiry),
                timing="IMMEDIATE" if i == 0 else "LIMIT",
                allowPartial=False,
                allowDex=i == 0,
                allowFallback=False,
                priority="SAVINGS",
                maxCost="100000",
                maxServiceFee="100000",
                minSaving="220000" if unequal and i == 1 else "1",
            )
            people.append(Participant(order=order, reusedAllowance=True))
        auth = Authorization(
            chainId=177,
            contract=contract.address,
            codeHash=w3.to_hex(w3.keccak(w3.eth.get_code(contract.address))),
            operator=operator.address,
            approvedWallets=[a.address for a in actors],
            maxWHSKRaw=1000 * 10**18,
            gasLimit=1500000,
            gasPriceCapWei=w3.eth.gas_price * 2,
            operatorBudgetWei=10**18,
            expires=expiry,
            participants=people,
        )
        for i, (p, who) in enumerate(zip(people, actors)):
            policy, settlement = messages(auth, contract, p)

            def sign(data):
                return w3.to_hex(
                    who.sign_message(encode_typed_data(full_message=data)).signature
                )

            auth.participants[i] = p.model_copy(
                update={
                    "policySignature": sign(policy),
                    "settlementSignature": sign(settlement),
                }
            )
        plan, tx, estimate, comparison = prepare(w3, contract, auth)
        balance_before = w3.eth.get_balance(operator.address)

        def balances():
            return [
                [
                    w3.eth.contract(address=addr, abi=token.abi)
                    .functions.balanceOf(actor.address)
                    .call()
                    for addr in MARKET[:2]
                ]
                for actor in actors
            ]

        before = balances()
        raw = operator.sign_transaction(
            dict(tx, chainId=177, nonce=w3.eth.get_transaction_count(operator.address))
        )
        digest = w3.eth.send_raw_transaction(raw.raw_transaction)
        emit("TRANSACTION_SUBMITTED", tx_hash=w3.to_hex(digest))
        rec = w3.eth.wait_for_transaction_receipt(digest)
        if rec.status != 1:
            emit(
                "TRANSACTION_FAILED",
                tx_hash=w3.to_hex(digest),
                receipt_status=rec.status,
            )
        report = receipt_report(w3, contract, plan, rec, people)
        fills = report["fills"]
        assert report["receiptStatus"] == 1 and report["blockBalancesBefore"] == before
        assert report["blockBalancesAfter"] == balances()
        assert len(fills) == 2 and comparison["selected"]["kind"] == "HYBRID_MATCH"
        debit = balance_before - w3.eth.get_balance(operator.address)
        assert debit == rec.gasUsed * rec.effectiveGasPrice
        emit(
            "TRANSACTION_CONFIRMED",
            tx_hash=w3.to_hex(digest),
            block=rec.blockNumber,
            receipt_status=rec.status,
            gas_used=rec.gasUsed,
            operator_before=balance_before,
            operator_after=w3.eth.get_balance(operator.address),
            gas_wei=debit,
            token_order=["WHSK", "USDT"],
            balances_before=before,
            balances_after=balances(),
            net_micro_usdt=comparison["selected"]["totalConservativeSavingUSDT"],
        )
        return dict(
            orders=[p.order.model_dump() for p in people],
            snapshotBlock=comparison["blockNumber"],
            snapshotHash=comparison["blockHash"],
            snapshotTime=w3.eth.get_block(int(comparison["blockNumber"])).timestamp,
            eligibleRoutes=sum(c["eligible"] for c in comparison["candidates"]),
            operatorDebitWei=str(debit),
            effectiveGasPriceWei=str(rec.effectiveGasPrice),
            evidence="MAINNET_FORK",
            chainId=177,
            upstreamBlock=anchor,
            transport="local Anvil IPC",
            forkTx=w3.to_hex(raw.hash),
            gasUsed=rec.gasUsed,
            estimate=estimate,
            receiptStatus=rec.status,
            fills=fills,
            comparison=comparison["selected"],
            realizedSavings=None,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--unequal", action="store_true", help="Apply a binding buyer savings floor"
    )
    print(json.dumps(run(unequal=parser.parse_args().unequal), indent=2))
