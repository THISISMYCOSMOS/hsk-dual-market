"""One-shot, explicitly authorized retail execution on HSK mainnet (177) or testnet (133).

No signing key in the API. The chain comes from the reviewed authorization file."""

import argparse
from dataclasses import replace
import fcntl
import getpass
import json
import os
import time
from pathlib import Path
from typing import Literal
from eth_account import Account
from eth_utils import is_address
from pydantic import Field
from web3 import Web3
from web3.exceptions import TransactionNotFound
from ..trace import emit, optional_trace
from ..economics.bounds import CostBreakdown
from ..optimizer.search import Entry, Search, compare
from ..orderbook.signatures import recover, typed_data
from ..quote_engine.market import MarketSnapshot
from ..quote_engine.window import collect
from ..schemas.orders import Address, Hash, Model, Order, Signature, register_pair
from .settlement import abi_order, build, chain_message, preflight, project, reconcile

ROOT = Path(__file__).resolve().parents[3]
ORACLE = "0x420000000000000000000000000000000000000F"
def networks():
    return json.loads((ROOT / "shared/networks/settlement.json").read_text())


CHAINS = {
    177: dict(
        rpc_env="HSK_MAINNET_RPC",
        rpc="https://mainnet.hsk.xyz",
        enable="HSK_ENABLE_MAINNET_TRADING",
        disabled="MAINNET_TRADING_DISABLED",
        required="HSK_MAINNET_REQUIRED",
        evidence="OBSERVED_MAINNET",
        folder="mainnet-submissions",
        label="HSK Mainnet",
    ),
    133: dict(
        rpc_env="HSK_TESTNET_RPC",
        rpc="https://testnet.hsk.xyz",
        enable="HSK_ENABLE_TESTNET_TRADING",
        disabled="TESTNET_TRADING_DISABLED",
        required="HSK_TESTNET_REQUIRED",
        evidence="OBSERVED_TESTNET",
        folder="testnet-submissions",
        label="HSK Testnet",
    ),
}


class Participant(Model):
    order: Order
    # Validated before submission. A reused allowance entails no new approval transaction.
    reusedAllowance: bool
    approvalReceipt: Hash | None = None
    policySignature: Signature | None = None
    settlementSignature: Signature | None = None


class Authorization(Model):
    chainId: Literal[177, 133]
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
        max_service_fee=0,
    )
    return policy, chain_message(contract, auth.chainId, body)


def configured_market(chain_id):
    """The reviewed market addresses of a network.

    177 is fixed in settlement.json. On testnet the market is the team's own deployment
    (DeployTestnetMarket): its USDT and pool come from settlement.json once recorded there,
    otherwise from HSK_TESTNET_USDT and HSK_TESTNET_POOL. Missing configuration is an error."""
    config = networks()[str(chain_id)]["retail"]
    expected = dict(whsk=config["WHSK"], router=config["router"], quoter=config["quoter"])
    for key, field, env in (("usdt", "USDT", "HSK_TESTNET_USDT"), ("pool", "pool", "HSK_TESTNET_POOL")):
        value = config[field]
        if chain_id != 177 and not is_address(value):
            value = os.getenv(env, "")
        if not is_address(value):
            raise ValueError("MARKET_UNCONFIGURED")
        expected[key] = value
    return expected


def checked_market(contract, chain_id):
    """Read the deployment's pinned market and require the reviewed market and periphery.

    The contract constructor already pins 177 and checks factory.getPool(WHSK, USDT, 3000).
    Verification only: the pair is admitted by admit_market after the deployment checks."""
    f = contract.functions
    whsk, usdt = f.whsk().call(), f.usdt().call()
    expected = configured_market(chain_id)
    actual = dict(whsk=whsk, usdt=usdt, pool=f.pool().call(), router=f.router().call(), quoter=f.quoter().call())
    if any(actual[k].lower() != v.lower() for k, v in expected.items()):
        raise ValueError("MARKET_MISMATCH")
    return whsk, usdt


def verify_deployment(w3, contract, operator, code_hash):
    if (
        not (isinstance(operator, str) and is_address(operator) and isinstance(code_hash, str))
        or contract.functions.operator().call() != Web3.to_checksum_address(operator)
        or w3.to_hex(w3.keccak(w3.eth.get_code(contract.address))) != code_hash.lower()
    ):
        raise ValueError("DEPLOYMENT_OR_OPERATOR_MISMATCH")


def admit_market(w3, contract, chain_id, operator, code_hash):
    """Market, operator and runtime code hash all verified before the pair may name an order."""
    whsk, usdt = checked_market(contract, chain_id)
    verify_deployment(w3, contract, operator, code_hash)
    register_pair(whsk, usdt)
    return whsk, usdt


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


def l1_fee(w3, receipt):
    """OP-stack L1 data fee of a mined transaction, from the receipt when the node reports it.

    A local Anvil fork omits the field. There the canonical raw transaction is priced by the
    L2 GasPriceOracle at its block (getL1Fee pads 68 signature bytes: a small upper bound)."""
    if "l1Fee" in receipt:
        l1 = receipt["l1Fee"]
        return int(l1, 16) if isinstance(l1, str) else int(l1)
    if "anvil" not in w3.client_version.lower():
        raise ValueError("L1_FEE_UNVERIFIED")
    raw = w3.provider.make_request(
        "eth_getRawTransactionByHash", [w3.to_hex(receipt.transactionHash)]
    ).get("result")
    if not raw:
        raise ValueError("L1_FEE_UNVERIFIED")
    return (
        gas_oracle(w3)
        .functions.getL1Fee(bytes.fromhex(raw[2:]))
        .call(block_identifier=receipt.blockNumber)
    )


def receipt_cost_wei(w3, receipt):
    """Total native cost of a mined transaction: L2 execution + operator fee + L1 data."""
    return (
        gas_oracle(w3)
        .functions.getOperatorFee(receipt.gasUsed)
        .call(block_identifier=receipt.blockNumber)
        + receipt.gasUsed * receipt.effectiveGasPrice
        + l1_fee(w3, receipt)
    )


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
    ):
        raise ValueError("APPROVAL_COST_UNVERIFIED")
    try:
        return receipt_cost_wei(w3, receipt)
    except ValueError as exc:
        raise ValueError("APPROVAL_COST_UNVERIFIED") from exc


def prepare(w3, contract, auth):
    if w3.eth.chain_id != auth.chainId:
        raise ValueError(CHAINS[auth.chainId]["required"])
    now = int(time.time())
    if auth.expires <= now or auth.operatorBudgetWei <= 0:
        raise ValueError("EXECUTION_AUTHORITY_REQUIRED")
    whsk, usdt = admit_market(w3, contract, auth.chainId, auth.operator, auth.codeHash)
    book, signed, approval = [], {}, {}
    for i, p in enumerate(auth.participants):
        order = p.order
        if (
            order.maker not in auth.approvedWallets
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
        book.append(Entry(digest, order, int(order.fixedAmount) - already, i))
    quoter = w3.eth.contract(
        address=contract.functions.quoter().call(),
        abi=json.loads((ROOT / networks()[str(auth.chainId)]["quoterABI"]).read_text()),
    )

    def source():
        head = w3.eth.get_block("latest")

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

        # All settlement-network gas is borne by the expressly funded operator.
        # Charge no service fee before actual expense is known. Pool costs are in Quoter output.
        converted = {
            id_: quote(False, cost) if cost else 0 for id_, cost in approval.items()
        }
        return MarketSnapshot(
            w3.to_hex(head.hash),
            head.number,
            CHAINS[auth.chainId]["evidence"],
            quote,
            lambda id_, *_args: CostBreakdown(0, 0, 0, 0, 0, converted[id_], 0, 0, 0),
        )

    primary = book[0]
    market = collect(source, primary, book[1:], now, Search())
    comparison = compare(primary, book[1:], market, now)
    if not comparison["selected"]:
        refused = ValueError("NO_BETTER_ROUTE")
        refused.comparison = comparison
        raise refused
    chosen = comparison["selected"]
    expiry = min(
        auth.expires,
        now + 30,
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
    )
    if chosen["fills"]:
        # Operator expenditure must also fit inside the combined private benefit.
        max_native = auth.gasLimit * auth.gasPriceCapWei + overhead
        replenishment = quoter.functions.quoteExactOutputSingle(
            (
                Web3.to_checksum_address(usdt),
                Web3.to_checksum_address(whsk),
                max_native,
                3000,
                0,
            )
        ).call(block_identifier=market.block_number)[0]
        if replenishment >= int(chosen["totalConservativeSavingUSDT"]):
            raise ValueError("OPERATOR_COST_EXCEEDS_BENEFIT")
    emit("RISK_VALIDATION_COMPLETED", passed=True, estimate=estimate)
    return plan, tx, estimate, comparison


def receipt_report(w3, contract, plan, receipt, participants):
    fills = reconcile(w3, contract, plan, receipt) if receipt.status == 1 else {}
    abi = json.loads((ROOT / "contracts/out/IHSKSwap.sol/IERC20.json").read_text())[
        "abi"
    ]
    tokens = [
        w3.eth.contract(address=address, abi=abi)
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
    chain = CHAINS[getattr(auth, "chainId", 177)]
    if os.getenv(chain["enable"], "false").lower() != "true":
        raise ValueError(chain["disabled"])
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


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("authorization", type=Path)
    parser.add_argument("--messages", action="store_true")
    parser.add_argument("--submit", action="store_true")
    parser.add_argument("--keystore", type=Path)
    args = parser.parse_args()
    text = args.authorization.read_text()
    raw = json.loads(text)
    chain_id = raw.get("chainId")
    if chain_id not in CHAINS:
        raise ValueError("UNSUPPORTED_CHAIN")
    chain = CHAINS[chain_id]
    with optional_trace(chain["label"], None):
        execute(args, text, chain_id, chain)


def execute(args, text, chain_id, chain):
    w3 = Web3(
        Web3.HTTPProvider(
            os.getenv(chain["rpc_env"], chain["rpc"]),
            request_kwargs={"timeout": 3},
        )
    )
    if w3.eth.chain_id != chain_id:
        raise ValueError(chain["required"])
    contract = w3.eth.contract(
        address=Web3.to_checksum_address(json.loads(text)["contract"]),
        abi=json.loads(
            (
                ROOT
                / "contracts/out/QuotedRetailSettlement.sol/QuotedRetailSettlement.json"
            ).read_text()
        )["abi"],
    )
    # A non-mainnet pair is admitted only from the deployment checked against the network config,
    # its operator and its runtime code hash, all read from the file before it is parsed.
    claimed = json.loads(text)
    admit_market(w3, contract, chain_id, claimed["operator"], claimed["codeHash"])
    auth = Authorization.model_validate_json(text)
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
    folder = ROOT / ".runtime" / chain["folder"]
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    # This account may have multiple simultaneous approved orders; reserve its nonce under one lock.
    lock = (folder / (auth.operator + ".lock")).open("a")
    fcntl.flock(lock, fcntl.LOCK_EX)
    record = folder / (order_hash.hex() + ".json")
    if record.exists():
        data = json.loads(record.read_text())
        try:
            rec = w3.eth.get_transaction_receipt(data["txHash"])
        except TransactionNotFound:
            print(json.dumps({"status": "Submitting", "txHash": data["txHash"]}))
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
    signed = signer.sign_transaction(dict(tx, nonce=tx_nonce, chainId=chain_id))

    def encode(value):
        if isinstance(value, bytes):
            return w3.to_hex(value)
        raise TypeError("unexpected plan type")

    if (
        w3.to_hex(w3.eth.get_block("latest").hash) != plan.block_hash
        or w3.eth.chain_id != chain_id
    ):
        raise ValueError("STALE_SNAPSHOT")
    with record.open("x") as f:
        json.dump(
            dict(
                txHash=w3.to_hex(signed.hash),
                plan=dict(
                    args=plan.arguments,
                    tx=plan.transaction,
                    id=plan.plan_id.hex(),
                    quantities=plan.quantities,
                    block=plan.block_hash,
                ),
            ),
            f,
            default=encode,
        )
        f.flush()
        os.fsync(f.fileno())
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    emit("TRANSACTION_SUBMITTED", tx_hash=w3.to_hex(tx_hash))
    try:
        rec = w3.eth.wait_for_transaction_receipt(signed.hash, timeout=90)
    except Exception:
        print(json.dumps(dict(status="Submitting", txHash=w3.to_hex(signed.hash))))
        return
    display_receipt(w3, contract, plan, rec, auth.participants)


if __name__ == "__main__":
    os.umask(0o077)
    run()
