"""One-shot, explicitly authorized retail execution on HSK mainnet. No signing key in the API."""

import argparse
from dataclasses import replace
import fcntl
import getpass
import json
import os
import time
from tempfile import NamedTemporaryFile
from pathlib import Path
from typing import Literal
from eth_account import Account
from eth_utils import is_address
from pydantic import Field
from web3 import Web3
from web3.exceptions import TransactionNotFound
from ..trace import emit, optional_trace
from ..economics.bounds import CostBreakdown
from ..economics.measured import settlement_gas_units
from ..optimizer.search import Entry, Search, compare
from ..orderbook.signatures import recover, typed_data
from ..quote_engine.market import MarketSnapshot, reuse_settlement_approvals
from ..quote_engine.window import collect
from ..schemas.orders import Address, Hash, Model, Order, Signature, register_pair
from .settlement import abi_order, build, chain_message, preflight, project, reconcile, has_settlement_allowance

ROOT = Path(__file__).resolve().parents[3]
ORACLE = "0x420000000000000000000000000000000000000F"


def networks():
    return json.loads((ROOT / "shared/networks/settlement.json").read_text())


def admit_market(w3, contract, chain_id, operator, code_hash):
    """Admit a testnet pair only after the configured market and deployment match."""
    if chain_id != 133 or w3.eth.chain_id != chain_id:
        raise ValueError("CHAIN_ID_MISMATCH")
    config = networks()["133"]
    tokens = config.get("retailTokens") or {}
    expected = dict(whsk=tokens.get("WHSK"), usdt=tokens.get("USDT") or os.getenv("HSK_TESTNET_USDT"),
                    pool=config.get("pool") or os.getenv("HSK_TESTNET_POOL"),
                    router=config.get("router"), quoter=config.get("quoter"))
    if not all(isinstance(v, str) and is_address(v) and int(v, 16) for v in expected.values()):
        raise ValueError("MARKET_UNCONFIGURED")
    f = contract.functions
    actual = {name: getattr(f, name)().call() for name in expected}
    if any(actual[k].lower() != value.lower() for k, value in expected.items()):
        raise ValueError("MARKET_MISMATCH")
    code = w3.eth.get_code(contract.address)
    if (not is_address(operator) or f.operator().call().lower() != operator.lower()
            or not code or w3.to_hex(w3.keccak(code)).lower() != code_hash.lower()):
        raise ValueError("DEPLOYMENT_OR_OPERATOR_MISMATCH")
    register_pair(actual["whsk"], actual["usdt"])
    return actual["whsk"], actual["usdt"]


class Participant(Model):
    order: Order
    # Validated before submission. A reused allowance entails no new approval transaction.
    reusedAllowance: bool
    approvalReceipt: Hash | None = None
    policySignature: Signature | None = None
    settlementSignature: Signature | None = None


class Authorization(Model):
    chainId: Literal[133, 177]
    contract: Address
    codeHash: Hash
    operator: Address
    approvedWallets: list[Address] = Field(min_length=1, max_length=8)
    maxWHSKRaw: int = Field(gt=0)
    gasLimit: int = Field(gt=0)
    gasPriceCapWei: int = Field(gt=0)
    operatorBudgetWei: int = Field(ge=0, default=0)
    expires: int = Field(gt=0)
    participants: list[Participant] = Field(min_length=1, max_length=8)


def messages(auth, contract, p):
    policy = typed_data(p.order)
    policy["domain"] = dict(
        name="HSK Dual-Market Policy",
        version="1",
        chainId=auth.chainId,
        verifyingContract=contract.address,
    )
    body = project(
        p.order,
        recipient=p.order.maker,
        operator=auth.operator,
        valid_after=0,
        max_service_fee=int(p.order.maxServiceFee or 0),
    )
    return policy, chain_message(contract, auth.chainId, body)


def gas_oracle(w3):
    oracle_abi = [
        {
            "type": "function",
            "name": name,
            "stateMutability": "view",
            "inputs": [{"name": "n", "type": kind}],
            "outputs": [{"name": "", "type": "uint256"}],
        }
        for name, kind in (
            ("getL1FeeUpperBound", "uint256"),
            ("getOperatorFee", "uint256"),
            ("getL1Fee", "bytes"),
        )
    ]
    return w3.eth.contract(address=Web3.to_checksum_address(ORACLE), abi=oracle_abi)


def settlement_cost_wei(w3, gas_units, calldata, base_fee, budget_wei, block):
    """Quote-time estimate of the operator's settlement expense, in native wei.

    gas units x the block's base fee, plus the operator fee and the L1 data fee read from the
    GasPriceOracle at the quote block. The signed budget is a ceiling, never the price: an
    estimate above it is refused."""
    oracle = gas_oracle(w3)
    total = (
        gas_units * base_fee
        + oracle.functions.getOperatorFee(gas_units).call(block_identifier=block)
        + oracle.functions.getL1Fee(bytes(calldata)).call(block_identifier=block)
    )
    if total > budget_wei:
        raise ValueError("GAS_BUDGET_EXCEEDED")
    return total


def approval_cost(w3, contract, p):
    if p.reusedAllowance == bool(p.approvalReceipt):
        raise ValueError("SPECIFY_EXISTING_ALLOWANCE_OR_APPROVAL_RECEIPT")
    if p.reusedAllowance:
        return 0
    receipt = w3.eth.get_transaction_receipt(p.approvalReceipt)
    tx = w3.eth.get_transaction(receipt.transactionHash)
    data = bytes(tx["input"])
    if (
        receipt.status != 1
        or tx["from"] != p.order.maker
        or tx.to != p.order.tokenIn
        or len(data) != 68
        or data[:4].hex() != "095ea7b3"
        or data[4:36] != bytes.fromhex(contract.address[2:]).rjust(32, b"\0")
        or w3.eth.get_block(receipt.blockNumber).hash != receipt.blockHash
        or "l1Fee" not in receipt
    ):
        raise ValueError("APPROVAL_COST_UNVERIFIED")
    l1 = receipt["l1Fee"]
    return (
        gas_oracle(w3)
        .functions.getOperatorFee(receipt.gasUsed)
        .call(block_identifier=receipt.blockNumber)
        + receipt.gasUsed * receipt.effectiveGasPrice
        + (int(l1, 16) if isinstance(l1, str) else int(l1))
    )


def require_chain(w3, contract, auth):
    """177 is the original mainnet path. 133 is allowed only after admit_market succeeds."""
    if auth.chainId == 177:
        if w3.eth.chain_id != 177:
            raise ValueError("HSK_MAINNET_REQUIRED")
    elif auth.chainId == 133:
        admit_market(w3, contract, 133, auth.operator, auth.codeHash)
    else:
        raise ValueError("CHAIN_ID_MISMATCH")


def prepare(w3, contract, auth):
    require_chain(w3, contract, auth)
    now = int(time.time())
    if auth.expires <= now or auth.operatorBudgetWei <= 0:
        raise ValueError("EXECUTION_AUTHORITY_REQUIRED")
    if (
        contract.functions.operator().call() != auth.operator
        or w3.to_hex(w3.keccak(w3.eth.get_code(contract.address)))
        != auth.codeHash.lower()
    ):
        raise ValueError("DEPLOYMENT_OR_OPERATOR_MISMATCH")
    book, signed, approval, previously_filled = [], {}, {}, set()
    for i, p in enumerate(auth.participants):
        order = p.order
        if (
            order.allowAutoExecution is False
            or order.maker not in auth.approvedWallets
            or int(order.fixedAmount) > auth.maxWHSKRaw
            or int(order.expiry) <= now
            or not p.policySignature
            or not p.settlementSignature
        ):
            raise ValueError("ORDER_AUTHORITY_REQUIRED")
        policy, msg = messages(auth, contract, p)
        recover(policy, p.policySignature, order.maker)
        digest = recover(msg, p.settlementSignature, order.maker)
        if digest in signed:
            raise ValueError("DUPLICATE_ORDER")
        already = contract.functions.filledAmount(digest).call()
        if already >= int(order.fixedAmount):
            raise ValueError("ORDER_EXHAUSTED")
        signed[digest] = (msg["message"], p.settlementSignature)
        approval[digest] = approval_cost(w3, contract, p)
        if already or p.reusedAllowance:
            previously_filled.add(digest)
        book.append(Entry(digest, order, int(order.fixedAmount) - already, i))
    quoter = w3.eth.contract(
        address=contract.functions.quoter().call(),
        abi=json.loads((ROOT / "shared/abi/QuoterV2-177.json").read_text()),
    )
    # Quote the deployment's own pair: on 133 the mainnet WHSK/USDT constants have no pool.
    whsk, usdt = contract.functions.whsk().call(), contract.functions.usdt().call()

    def attempt(units, data):
        # Priced before the quote window: an estimate above the signed budget is refused as such.
        head = w3.eth.get_block("latest")
        priced = settlement_cost_wei(
            w3, units, data, head.baseFeePerGas, auth.operatorBudgetWei, head.number
        )

        def source():
            def quote(sell, qty):
                src, dst = (whsk, usdt) if sell else (usdt, whsk)
                fn = (
                    quoter.functions.quoteExactInputSingle
                    if sell
                    else quoter.functions.quoteExactOutputSingle
                )
                return fn(
                    (
                        Web3.to_checksum_address(src),
                        Web3.to_checksum_address(dst),
                        qty,
                        3000,
                        0,
                    )
                ).call(block_identifier=head.number)[0]

            # All settlement-network gas is borne by the expressly funded operator and recovered only
            # through the fee. The price is the quote-time estimate, not the authorized budget.
            converted = {
                id_: quote(False, cost) if cost else 0 for id_, cost in approval.items()
            }
            snapshot = MarketSnapshot(
                w3.to_hex(head.hash),
                head.number,
                "OBSERVED_MAINNET",
                quote,
                lambda id_, *_args: CostBreakdown(0, 0, 0, 0, 0, converted[id_], 0, 0, 0),
                paid_direct_cost=quote(False, priced),
                minimum_operator_profit=int(os.getenv("HSK_MIN_OPERATOR_PROFIT_MICRO_USDT", "0")),
            )
            reused = {entry.id for entry in book if entry.id in previously_filled
                      and has_settlement_allowance(w3, contract, entry.order, entry.remaining, head.number)}
            return reuse_settlement_approvals(snapshot, reused)

        primary = book[0]
        # Quotes are pinned to one block either way; a slower RPC (the public 133 endpoint is ~300 ms
        # per call from here) may widen the window explicitly. The default stays 1.5 s.
        window = float(os.getenv("HSK_QUOTE_WINDOW_SECONDS", "1.5"))
        market = collect(source, primary, book[1:], now, Search(), seconds=window)
        comparison = compare(primary, book[1:], market, now)
        if not comparison["selected"]:
            raise ValueError("NO_BETTER_ROUTE")
        chosen = comparison["selected"]
        # Each priced plan is valid for 30 s from when it is built, not from the start of prepare():
        # a slow RPC makes the gas re-pricing passes take longer than 30 s in total.
        expiry = min(
            auth.expires,
            int(time.time()) + 30,
            *(int(signed[s["orderId"]][0]["deadline"]) for s in chosen["savings"]),
        )
        plan = build(contract, auth.chainId, auth.operator, comparison, primary.id, signed, expiry)
        pinned = [int(row["dexGross"]) for row in chosen["savings"]]
        guarded = contract.encode_abi("settleQuoted", args=[plan.arguments, pinned])
        plan = replace(plan, transaction=plan.transaction | {"data": guarded})
        if (
            min(expiry, auth.expires) <= time.time()
            or w3.eth.gas_price > auth.gasPriceCapWei
        ):
            raise ValueError("EXPIRED_OR_GAS_CAP")
        oracle = gas_oracle(w3)
        size = len(bytes.fromhex(plan.transaction["data"][2:])) + 256
        overhead = oracle.functions.getL1FeeUpperBound(size).call(
            block_identifier=market.block_number
        ) + oracle.functions.getOperatorFee(auth.gasLimit).call(
            block_identifier=market.block_number
        )
        tx, estimate = preflight(
            w3,
            contract,
            plan,
            gas_limit=auth.gasLimit,
            fee_cap_wei=auth.gasPriceCapWei,
            l1_upper_wei=overhead,
            budget_wei=auth.operatorBudgetWei,
            # 177 always requires the quote block to be the head. On 133 only, an explicit env opt-in
            # tolerates a few 2 s blocks of RPC latency; settleQuoted still reverts on QuoteChanged.
            max_lag_blocks=int(os.getenv("HSK_TESTNET_SNAPSHOT_LAG_BLOCKS", "0")) if auth.chainId == 133 else 0,
        )
        return plan, tx, estimate, comparison, market, priced
    # The plan, and so its gas, exists only after the route is priced: start from the measured
    # settlement gas, then price again from eth_estimateGas of the real call until they agree.
    units, data = settlement_gas_units(), b""
    for _ in range(4):
        plan, tx, estimate, comparison, market, priced = attempt(units, data)
        calldata = bytes.fromhex(plan.transaction["data"][2:])
        base_fee = w3.eth.get_block(market.block_number).baseFeePerGas
        actual = settlement_cost_wei(
            w3, estimate, calldata, base_fee, auth.operatorBudgetWei, market.block_number
        )
        if actual <= priced <= actual + actual // 100:
            break
        units, data = estimate, calldata
    else:
        raise ValueError("GAS_BUDGET_EXCEEDED")
    comparison["operatorCost"] = dict(
        gasEstimate=estimate,
        estimateWei=str(actual),
        pricedWei=str(priced),
        budgetWei=str(auth.operatorBudgetWei),
        baseFeeWei=str(base_fee),
    )
    emit("RISK_VALIDATION_COMPLETED", passed=True, estimate=estimate)
    return plan, tx, estimate, comparison


def receipt_report(w3, contract, plan, receipt, participants):
    fills = reconcile(w3, contract, plan, receipt) if receipt.status == 1 else {}
    abi = json.loads((ROOT / "contracts/out/IHSKSwap.sol/IERC20.json").read_text())[
        "abi"
    ]
    tokens = [
        w3.eth.contract(address=Web3.to_checksum_address(address), abi=abi)
        for address in (contract.functions.whsk().call(), contract.functions.usdt().call())
    ]

    def balances(block):
        return [
            [
                token.functions.balanceOf(p.order.maker).call(block_identifier=block)
                for token in tokens
            ]
            for p in participants
        ]

    report = dict(
        status="Confirmed" if fills else "Failed",
        txHash=w3.to_hex(receipt.transactionHash),
        block=receipt.blockNumber,
        receiptStatus=receipt.status,
        gasUsed=receipt.gasUsed,
        l2GasWei=str(receipt.gasUsed * receipt.effectiveGasPrice),
        fills=fills,
        realizedSavings=None,
    )
    # A node without historical state can still attest the canonical receipt.
    try:
        report.update(
            tokenOrder=["WHSK", "USDT"],
            blockBalancesBefore=balances(receipt.blockNumber - 1),
            blockBalancesAfter=balances(receipt.blockNumber),
        )
    except Exception:
        report["balanceEvidence"] = "HISTORICAL_STATE_UNAVAILABLE"
    return report


def display_receipt(w3, contract, plan, receipt, participants):
    report = receipt_report(w3, contract, plan, receipt, participants)
    emit("TRANSACTION_CONFIRMED" if report["fills"] else "TRANSACTION_FAILED", **report)
    print(json.dumps(report))


def check_team_pilot(auth):
    if os.getenv("HSK_ENABLE_MAINNET_TRADING", "false").lower() != "true":
        raise ValueError("MAINNET_TRADING_DISABLED")
    if (
        auth.contract.lower() != os.getenv("HSK_TEAM_SETTLEMENT", "").lower()
        or auth.codeHash.lower() != os.getenv("HSK_TEAM_CODE_HASH", "").lower()
    ):
        raise ValueError("PILOT_DEPLOYMENT_MISMATCH")
    team = {
        a.strip().lower()
        for a in os.getenv("HSK_TEAM_WALLETS", "").split(",")
        if a.strip()
    }
    cap = int(os.getenv("HSK_TEAM_MAX_WHSK_RAW", "0"))
    if (
        not team
        or not 0 < auth.maxWHSKRaw <= cap
        or any(p.order.maker.lower() not in team for p in auth.participants)
    ):
        raise ValueError("TEAM_PILOT_LIMIT")


def persist_submission(record, signed, plan, to_hex):
    """Persist the exact signed transaction before the first send."""
    def encode(value):
        if isinstance(value, bytes):
            return to_hex(value)
        raise TypeError("unexpected plan type")

    with NamedTemporaryFile(mode="w", dir=record.parent) as pending:
        json.dump(
            dict(txHash=to_hex(signed.hash), rawTransaction=to_hex(signed.raw_transaction),
                 plan=dict(args=plan.arguments, tx=plan.transaction, id=plan.plan_id.hex(),
                           quantities=plan.quantities, block=plan.block_hash)),
            pending, default=encode,
        )
        pending.flush()
        os.fsync(pending.fileno())
        # Publish the complete record once. An existing signed transaction wins a retry.
        os.link(pending.name, record)
        directory = os.open(record.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def submission_status(w3, data):
    try:
        return "Receipt", w3.eth.get_transaction_receipt(data["txHash"])
    except TransactionNotFound:
        try:
            w3.eth.get_transaction(data["txHash"])
        except TransactionNotFound:
            return "UnsubmittedOrDropped", None
        return "Submitting", None


def submit_recorded(w3, record, signed, plan):
    persist_submission(record, signed, plan, w3.to_hex)
    return w3.eth.send_raw_transaction(signed.raw_transaction)


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("authorization", type=Path)
    parser.add_argument("--messages", action="store_true")
    parser.add_argument("--submit", action="store_true")
    parser.add_argument("--keystore", type=Path)
    args = parser.parse_args()
    auth = Authorization.model_validate_json(args.authorization.read_text())
    rpc = (
        os.getenv("HSK_TESTNET_RPC", "https://testnet.hsk.xyz")
        if auth.chainId == 133
        else os.getenv("HSK_MAINNET_RPC", "https://mainnet.hsk.xyz")
    )
    w3 = Web3(Web3.HTTPProvider(rpc, request_kwargs={"timeout": 3}))
    if w3.eth.chain_id != auth.chainId:
        raise ValueError("HSK_MAINNET_REQUIRED" if auth.chainId == 177 else "CHAIN_ID_MISMATCH")
    contract = w3.eth.contract(
        address=auth.contract,
        abi=json.loads(
            (
                ROOT
                / "contracts/out/QuotedRetailSettlement.sol/QuotedRetailSettlement.json"
            ).read_text()
        )["abi"],
    )
    if args.messages:
        print(
            json.dumps(
                [messages(auth, contract, p) for p in auth.participants], indent=2
            )
        )
        return
    # Stable per primary contract order, independent of quote block, retries or file name.
    order_hash = contract.functions.orderHash(
        abi_order(
            contract, messages(auth, contract, auth.participants[0])[1]["message"]
        )
    ).call()
    folder = ROOT / ".runtime" / "mainnet-submissions"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    # This account may have multiple simultaneous approved orders; reserve its nonce under one lock.
    lock = (folder / (auth.operator + ".lock")).open("a")
    fcntl.flock(lock, fcntl.LOCK_EX)
    record = folder / (order_hash.hex() + ".json")
    if record.exists():
        data = json.loads(record.read_text())
        status, rec = submission_status(w3, data)
        if rec is None:
            print(json.dumps({"status": status, "txHash": data["txHash"]}))
            return
        # Reconstruct the exact previously reviewed plan for receipt verification.
        from .settlement import Prepared

        raw = data["plan"]
        saved = Prepared(
            raw["args"],
            raw["tx"],
            bytes.fromhex(raw["id"]),
            raw["quantities"],
            raw["block"],
        )
        display_receipt(w3, contract, saved, rec, auth.participants)
        return
    signer = None
    if args.submit:
        check_team_pilot(auth)
        if not args.keystore:
            raise ValueError("ENCRYPTED_OPERATOR_KEYSTORE_REQUIRED")
        signer = Account.from_key(
            Account.decrypt(
                json.loads(args.keystore.read_text()),
                getpass.getpass("Operator keystore password: "),
            )
        )
        if signer.address != auth.operator:
            raise ValueError("OPERATOR_MISMATCH")
    plan, tx, estimate, result = prepare(w3, contract, auth)
    if not args.submit:
        print(
            json.dumps(
                dict(status="Route Found", gasEstimate=estimate, comparison=result)
            )
        )
        return
    # The final call observes signatures, expiry, spent amounts, balances and allowances together.
    if (
        w3.to_hex(w3.eth.get_block("latest").hash) != plan.block_hash
        or int(time.time()) >= plan.arguments[1]
    ):
        raise ValueError("STALE_SNAPSHOT")
    tx_nonce = w3.eth.get_transaction_count(signer.address, "pending")
    signed = signer.sign_transaction(dict(tx, nonce=tx_nonce, chainId=auth.chainId))

    if (
        w3.to_hex(w3.eth.get_block("latest").hash) != plan.block_hash
        or w3.eth.chain_id != auth.chainId
    ):
        raise ValueError("STALE_SNAPSHOT")
    tx_hash = submit_recorded(w3, record, signed, plan)
    emit("TRANSACTION_SUBMITTED", tx_hash=w3.to_hex(tx_hash))
    try:
        rec = w3.eth.wait_for_transaction_receipt(signed.hash, timeout=90)
    except Exception:
        print(json.dumps(dict(status="Submitting", txHash=w3.to_hex(signed.hash))))
        return
    display_receipt(w3, contract, plan, rec, auth.participants)


if __name__ == "__main__":
    os.umask(0o077)
    with optional_trace("HSK Mainnet", None):
        run()
