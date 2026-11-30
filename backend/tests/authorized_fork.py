"""Exercise the 177 signing domain and one-shot adapter exclusively on a disposable IPC fork.

Each wallet's first approval and the operator's settlement are real signed transactions on the
fork, priced at the evidence block's base fee. The L1 data fee comes from the L2 GasPriceOracle.
Costs are converted to micro-USDT at the quote snapshot and counted once per payer."""

import argparse
import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from eth_account import Account
from eth_account.messages import encode_typed_data
from web3 import Web3
from .fork_settlement import fork, rpc, fund_token, MARKET, BLOCK, HASH
from ..app.execution.authorized import (
    networks,
    Authorization,
    Participant,
    l1_fee,
    messages,
    prepare,
    receipt_cost_wei,
    receipt_report,
)
from ..app.trace import emit
from ..app.schemas.orders import Order

ROOT = Path(__file__).resolve().parents[2]
COMPILED = ROOT / "contracts/out"
EVIDENCE = ROOT / "reports/dual-market/retail-authorized-fork.json"
MEASURED = ROOT / "backend/fixtures/retail-measured-costs.json"


def artifact(folder, name):
    return json.loads((COMPILED / (folder + ".sol") / (name + ".json")).read_text())


def send(w3, account, tx, gas_price):
    """Mine one signed legacy transaction at exactly the evidence gas price."""
    rpc(w3, "anvil_setNextBlockBaseFeePerGas", [hex(gas_price)])
    signed = account.sign_transaction(
        dict(
            tx,
            gasPrice=gas_price,
            nonce=w3.eth.get_transaction_count(account.address),
            chainId=w3.eth.chain_id,
        )
    )
    receipt = w3.eth.wait_for_transaction_receipt(
        w3.eth.send_raw_transaction(signed.raw_transaction)
    )
    assert receipt.status == 1 and receipt.effectiveGasPrice == gas_price
    return receipt


def approve(w3, actor, token, spender, amount, gas_price):
    tx = token.functions.approve(spender, amount).build_transaction(
        {"from": actor.address, "gas": 100_000, "gasPrice": gas_price, "nonce": 0}
    )
    return send(w3, actor, {k: tx[k] for k in ("to", "data", "gas", "value")}, gas_price)


def cost_row(w3, receipt, to_usdt):
    l1 = l1_fee(w3, receipt)
    total = receipt_cost_wei(w3, receipt)
    return dict(
        tx=w3.to_hex(receipt.transactionHash),
        gasUsed=receipt.gasUsed,
        gasPriceWei=str(receipt.effectiveGasPrice),
        l2Wei=str(receipt.gasUsed * receipt.effectiveGasPrice),
        l1Wei=str(l1),
        totalWei=str(total),
        microUSDT=str(to_usdt(total)),
    )


def warm(w3, contract, orders, chain_id):
    """Pull the pool state into the fork cache once. The executor's 1.5 s quote window is for a
    live node; a cold fork fetches every storage slot from the remote RPC on first touch."""
    quoter = w3.eth.contract(
        address=contract.functions.quoter().call(),
        abi=json.loads((ROOT / networks()[str(chain_id)]["quoterABI"]).read_text()),
    )
    whsk, usdt = contract.functions.whsk().call(), contract.functions.usdt().call()
    primary = int(orders[0].fixedAmount)
    sizes = {(o.selling, int(o.fixedAmount)) for o in orders}
    sizes |= {(orders[0].selling, primary - int(o.fixedAmount)) for o in orders[1:]}
    sizes.add((False, 10**15))
    for sell, qty in sizes:
        if qty > 0:
            fn = quoter.functions.quoteExactInputSingle if sell else quoter.functions.quoteExactOutputSingle
            fn(((whsk, usdt) if sell else (usdt, whsk)) + (qty, 3000, 0)).call()


def settle(w3, contract, operator, actors, orders, approvals, *, chain_id, gas_price, unequal=False,
           on_authorized=None):
    """Sign both messages, run the reviewed executor's prepare(), submit and reconcile."""
    people = [
        Participant(order=o, reusedAllowance=False, approvalReceipt=w3.to_hex(r.transactionHash))
        for o, r in zip(orders, approvals)
    ]
    expiry = int(orders[0].expiry)
    auth = Authorization(
        chainId=chain_id,
        contract=contract.address,
        codeHash=w3.to_hex(w3.keccak(w3.eth.get_code(contract.address))),
        operator=operator.address,
        approvedWallets=[a.address for a in actors],
        maxWHSKRaw=max(int(o.fixedAmount) for o in orders),
        gasLimit=1_500_000,
        gasPriceCapWei=gas_price,
        operatorBudgetWei=10**18,
        expires=expiry,
        participants=people,
    )
    for i, (p, who) in enumerate(zip(people, actors)):
        policy, settlement = messages(auth, contract, p)

        def sign(data):
            return w3.to_hex(who.sign_message(encode_typed_data(full_message=data)).signature)

        auth.participants[i] = p.model_copy(
            update={"policySignature": sign(policy), "settlementSignature": sign(settlement)}
        )
    if on_authorized:
        on_authorized(auth)
    warm(w3, contract, orders, chain_id)
    try:
        plan, tx, estimate, comparison = prepare(w3, contract, auth)
    except ValueError as exc:
        if not unequal or str(exc) != "NO_BETTER_ROUTE":
            raise
        rows = exc.comparison["candidates"]
        emit("RISK_VALIDATION_COMPLETED", passed=False, reason=str(exc), settlement_submitted=False)
        return dict(
            status="NO_BETTER_ROUTE",
            settlementSubmitted=False,
            orders=[o.model_dump() for o in orders],
            reasons=[dict(kind=c["kind"], reason=c["reason"]) for c in rows],
        )
    if unequal:
        raise AssertionError("A signed floor forcing a split beyond 3% must not settle")
    abi = artifact("IHSKSwap", "IERC20")["abi"]
    tokens = [
        w3.eth.contract(address=a, abi=abi)
        for a in (contract.functions.whsk().call(), contract.functions.usdt().call())
    ]

    def balances():
        return [[t.functions.balanceOf(a.address).call() for t in tokens] for a in actors]

    balance_before = w3.eth.get_balance(operator.address)
    before = balances()
    rpc(w3, "anvil_setNextBlockBaseFeePerGas", [hex(gas_price)])
    raw = operator.sign_transaction(
        dict(tx, chainId=chain_id, nonce=w3.eth.get_transaction_count(operator.address))
    )
    digest = w3.eth.send_raw_transaction(raw.raw_transaction)
    emit("TRANSACTION_SUBMITTED", tx_hash=w3.to_hex(digest))
    rec = w3.eth.wait_for_transaction_receipt(digest)
    if rec.status != 1:
        emit("TRANSACTION_FAILED", tx_hash=w3.to_hex(digest), receipt_status=rec.status)
    report = receipt_report(w3, contract, plan, rec, people)
    fills = report["fills"]
    assert report["receiptStatus"] == 1 and report["blockBalancesBefore"] == before
    assert report["blockBalancesAfter"] == balances()
    assert len(fills) == 2 and comparison["selected"]["kind"] == "HYBRID_MATCH"
    debit = balance_before - w3.eth.get_balance(operator.address)
    assert debit == rec.gasUsed * rec.effectiveGasPrice and rec.effectiveGasPrice == gas_price

    # Convert at the quote snapshot, exactly as prepare() priced the approval costs.
    quoter = w3.eth.contract(
        address=contract.functions.quoter().call(),
        abi=json.loads((ROOT / networks()[str(chain_id)]["quoterABI"]).read_text()),
    )
    snapshot = int(comparison["blockNumber"])
    whsk, usdt = (t.address for t in tokens)

    def to_usdt(wei):
        if not wei:
            return 0
        return quoter.functions.quoteExactOutputSingle((usdt, whsk, wei, 3000, 0)).call(
            block_identifier=snapshot
        )[0]

    chosen = comparison["selected"]
    ledger, table, realized = [], {}, []
    for order, approval, saving in zip(orders, approvals, chosen["savings"], strict=True):
        fill = fills[saving["orderId"]]
        row = cost_row(w3, approval, to_usdt)
        approval_micro = int(row["microUSDT"])
        assert approval_micro == int(saving["costs"]["approval"])  # one source, counted once
        sell = order.selling
        routed = int(fill["received" if sell else "spent"])
        dex = int(fill["benchmarkUSDT"])
        gross = routed - dex if sell else dex - routed
        fee = int(fill["feeUSDT"])
        net = gross - approval_micro - fee
        assert net == int(saving["conservativeSaving"])  # engine estimate == reconciled fill
        realized.append(net)
        side = "seller" if sell else "buyer"
        ledger.append(
            dict(payer=side, wallet=order.maker, orderId=saving["orderId"], kind="FIRST_APPROVAL",
                 token="WHSK" if sell else "USDT", **row)
        )
        table[side] = dict(
            dexUSDT=str(dex),
            routedUSDT=str(routed),
            grossImprovementUSDT=str(gross),
            approvalUSDT=str(approval_micro),
            serviceFeeUSDT=str(fee),
            netSavingUSDT=str(net),
        )
    operator_row = cost_row(w3, rec, to_usdt)
    ledger.append(dict(payer="operator", wallet=operator.address, kind="SETTLEMENT", **operator_row))
    table["operatorSettlementUSDT"] = operator_row["microUSDT"]
    table["usersNetUSDT"] = str(sum(realized))
    table["combinedNetAfterOperatorUSDT"] = str(sum(realized) - int(operator_row["microUSDT"]))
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
        net_micro_usdt=chosen["totalConservativeSavingUSDT"],
    )
    return dict(
        orders=[o.model_dump() for o in orders],
        snapshotBlock=comparison["blockNumber"],
        snapshotHash=comparison["blockHash"],
        snapshotTime=w3.eth.get_block(snapshot).timestamp,
        eligibleRoutes=sum(c["eligible"] for c in comparison["candidates"]),
        operatorDebitWei=str(debit),
        effectiveGasPriceWei=str(rec.effectiveGasPrice),
        chainId=chain_id,
        transport="local Anvil IPC",
        forkTx=w3.to_hex(raw.hash),
        gasUsed=rec.gasUsed,
        estimate=estimate,
        receiptStatus=rec.status,
        fills=fills,
        comparison=chosen,
        costLedger=ledger,
        costBasis=dict(
            gasPrice="baseFeePerGas of the evidence block; every fork transaction mined at it",
            l1="L2 GasPriceOracle.getL1Fee(raw signed tx) at the receipt block (upper bound)",
            conversion="QuoterV2 quoteExactOutputSingle USDT->WHSK at the quote snapshot",
            payers="approval: each wallet once; settlement: operator once; DEX gas avoided: 0",
        ),
        table=table,
        realizedSavings=dict(zip(("seller", "buyer"), map(str, realized))),
    )


def run(*, unequal=False, latest=False):
    url = os.getenv("HSK_FORK_RPC", "https://mainnet.hsk.xyz")
    anchor, expected = BLOCK, HASH
    if latest:
        upstream = Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": 15}))
        if upstream.eth.chain_id != 177:
            raise ValueError("WRONG_CHAIN")
        head = upstream.eth.get_block("latest")
        anchor, expected = head.number, Web3.to_hex(head.hash)
    emit("FORK_ANCHOR", block=anchor, block_hash=expected)
    quoted = artifact("QuotedRetailSettlement", "QuotedRetailSettlement")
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
        # Gas price at the evidence block: its base fee (HSK priority fees are ~0.001 gwei).
        gas_price = w3.eth.get_block(anchor).baseFeePerGas
        operator = Account.create()
        rpc(w3, "anvil_setBalance", [operator.address, hex(10**20)])
        # Anvil v1.5 keeps signing unlocked accounts for 31337 after anvil_setChainId.
        deployer = Account.create()
        rpc(w3, "anvil_setBalance", [deployer.address, hex(10**20)])
        data = (
            w3.eth.contract(abi=quoted["abi"], bytecode=quoted["bytecode"]["object"])
            .constructor(MARKET, deployer.address, operator.address, deployer.address)
            .data_in_transaction
        )
        rec = send(w3, deployer, dict(data=data, gas=8_000_000, value=0), gas_price)
        contract = w3.eth.contract(address=rec.contractAddress, abi=quoted["abi"])
        expiry = max(int(time.time()), w3.eth.get_block("latest").timestamp) + 3600
        actors = [Account.create(), Account.create()]
        orders, approvals = [], []
        for i, (actor, size) in enumerate(zip(actors, (1000, 600))):
            token = w3.eth.contract(address=MARKET[i], abi=artifact("IHSKSwap", "IERC20")["abi"])
            amount = size * 10**18 if i == 0 else 49_000_000
            fund_token(w3, token, actor.address, amount)
            rpc(w3, "anvil_setBalance", [actor.address, hex(10**18)])
            # First approval: a real signed transaction whose receipt prices the user's cost.
            approvals.append(approve(w3, actor, token, contract.address, amount, gas_price))
            orders.append(
                Order(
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
                    maxCost="50000",
                    minSaving="220000" if unequal and i == 1 else "1",
                )
            )
        result = settle(
            w3, contract, operator, actors, orders, approvals,
            chain_id=177, gas_price=gas_price, unequal=unequal,
        )
        return dict(
            evidence="MAINNET_FORK",
            upstreamBlock=anchor,
            upstreamBlockHash=expected,
            evidenceGasPriceWei=str(gas_price),
            **result,
        )


def measured(evidence):
    """The single cost source for demos and synthetic scenarios (backend.app.economics.measured)."""
    rows = {r["payer"]: r for r in evidence["costLedger"]}
    return dict(
        source="reports/dual-market/retail-authorized-fork.json",
        command=".runtime/venv/bin/python -m backend.tests.authorized_fork --write-evidence",
        chainId=evidence["chainId"],
        block=evidence["upstreamBlock"],
        blockHash=evidence["upstreamBlockHash"],
        gasPriceWei=evidence["evidenceGasPriceWei"],
        firstApproval={rows[k]["token"]: {f: rows[k][f] for f in ("tx", "gasUsed", "totalWei", "microUSDT")}
                       for k in ("seller", "buyer")},
        settlement={f: rows["operator"][f] for f in ("tx", "gasUsed", "totalWei", "microUSDT")},
        settlementParticipants=2,
        basis=evidence["costBasis"],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--unequal", action="store_true", help="Apply a binding buyer savings floor"
    )
    parser.add_argument(
        "--write-evidence", action="store_true",
        help="Write the fork evidence report and the derived measured-cost fixture",
    )
    args = parser.parse_args()
    out = run(unequal=args.unequal)
    text = json.dumps(out, indent=2)
    if args.write_evidence and not args.unequal:
        EVIDENCE.write_text(text + "\n")
        MEASURED.write_text(json.dumps(measured(out), indent=2) + "\n")
    print(text)
