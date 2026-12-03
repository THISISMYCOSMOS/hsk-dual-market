"""One retail settlement on HSK mainnet 177 through QuotedRetailSettlement.

Default: rehearse on a disposable local Anvil fork of the latest 177 block. An Anvil account deploys
a fresh contract, disposable in-memory seller and buyer wallets are funded, both sign, the backend
prepares the plan and the operator settles. Nothing is sent to mainnet.

--check: read-only checks of a deployed 177 contract and of the given wallets. Sends nothing.
--live:  sends real mainnet transactions from the given keystore files. Run only with the user's
         explicit approval. It stops unless chain 177, the code hash, the build, the market, the
         roles, the operator key and the gas budget all match.

Runs on Linux, macOS and Windows (pathlib only; Anvil is used only for the rehearsal).
"""

import argparse
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import types
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:  # The backend imports fcntl for its own CLI lock and trace file; this script uses neither.
    import fcntl  # noqa: F401
except ImportError:  # Windows
    _shim = types.ModuleType("fcntl")
    _shim.LOCK_EX, _shim.LOCK_UN = 2, 8
    _shim.flock = lambda *_args: None
    sys.modules["fcntl"] = _shim

from eth_account import Account  # noqa: E402
from eth_account.messages import encode_typed_data  # noqa: E402
from web3 import Web3  # noqa: E402

import backend.app.execution.authorized as authorized  # noqa: E402
from backend.app.execution.authorized import (  # noqa: E402
    Authorization, Participant, gas_oracle, messages, networks, prepare, receipt_report,
)
from backend.app.schemas.orders import Order  # noqa: E402

CHAIN_ID = 177
DEFAULT_RPC = os.getenv("HSK_MAINNET_RPC", "https://mainnet.hsk.xyz")
TEAM_ADMIN = "0x38708a4c3C109E02aBcae61c95e77415235a9027"  # admin and fee recipient of the planned deployment
MARKET = networks()["177"]["retail"]
ARTIFACT = ROOT / "contracts/out/QuotedRetailSettlement.sol/QuotedRetailSettlement.json"
QUOTER_ABI = json.loads((ROOT / "shared/abi/QuoterV2-177.json").read_text(encoding="utf-8"))
ROUTER_ABI = json.loads((ROOT / "shared/abi/SwapRouter02-177.json").read_text(encoding="utf-8"))
TOKEN_ABI = [
    {"type": "function", "name": n, "stateMutability": m, "inputs": i, "outputs": o}
    for n, m, i, o in (
        ("balanceOf", "view", [{"name": "a", "type": "address"}], [{"name": "", "type": "uint256"}]),
        ("allowance", "view", [{"name": "o", "type": "address"}, {"name": "s", "type": "address"}],
         [{"name": "", "type": "uint256"}]),
        ("approve", "nonpayable", [{"name": "s", "type": "address"}, {"name": "v", "type": "uint256"}],
         [{"name": "", "type": "bool"}]),
        ("transfer", "nonpayable", [{"name": "t", "type": "address"}, {"name": "v", "type": "uint256"}],
         [{"name": "", "type": "bool"}]),
        ("deposit", "payable", [], []),
        ("withdraw", "nonpayable", [{"name": "v", "type": "uint256"}], []),
    )
]
WHSK_UNIT = 10**18
GWEI = 10**9
SLIPPAGE_BPS = 100            # signed limits: 1% worse than the DEX quote read before signing
DEFAULT_FEE_CAP = 50_000      # 0.05 USDT per order, for both maxServiceFee and maxCost
DEFAULT_GAS_LIMIT = 1_200_000
DEFAULT_BUDGET_HSK = "1"
# Gas units each wallet must be able to pay for, counted at the transaction gas limits this script
# sets (estimate x 1.25 + 10k): the node requires gas limit x price, not gas used.
SELLER_GAS = 260_000    # WHSK deposit, approve, then the sweep: USDT transfer and HSK transfer
BUYER_GAS = 400_000     # HSK->USDT swap, USDT approve, then the sweep: unwrap, USDT and HSK transfers
SWEEP_GAS = 30_000      # one HSK transfer back, with room for the L1 data fee
RETRYABLE = ("STALE_SNAPSHOT", "QUOTE_WINDOW_EXPIRED", "MARKET_UNAVAILABLE", "EXPIRED_OR_GAS_CAP")


def log(*parts):
    print("[retail-mainnet]", *parts, file=sys.stderr, flush=True)


def hsk(wei):
    return str(Decimal(int(wei)) / Decimal(WHSK_UNIT))


def usdt(micro):
    return str(Decimal(int(micro)) / Decimal(10**6))


def artifact():
    if not ARTIFACT.exists():
        raise SystemExit(f"missing {ARTIFACT}: run `forge build` in the contracts folder first")
    return json.loads(ARTIFACT.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- chain access


class Chain:
    """Sends from a local key (live and fork) or from an unlocked Anvil account (fork only)."""

    def __init__(self, w3, fork, pinned_base_fee=None, checkpoint=None):
        self.w3, self.fork, self.pinned_base_fee = w3, fork, pinned_base_fee
        self.records, self.checkpoint = [], checkpoint or (lambda: None)

    def rpc(self, method, params):
        if not self.fork:
            raise RuntimeError("ANVIL_ONLY " + method)
        out = self.w3.provider.make_request(method, params)
        if "error" in out:
            raise RuntimeError(f"{method}: {out['error']}")
        return out.get("result")

    def pin_base_fee(self):
        # Anvil lowers the base fee of empty blocks by 1/8 each; mainnet sits at its 500 gwei floor.
        if self.fork and self.pinned_base_fee:
            self.rpc("anvil_setNextBlockBaseFeePerGas", [hex(self.pinned_base_fee)])

    def gas_price(self):
        base = self.w3.eth.get_block("latest").baseFeePerGas
        floor = max(base, self.pinned_base_fee or 0) + 10**6
        return max(self.w3.eth.gas_price, floor)

    def address(self, who):
        return getattr(who, "address", who)

    def send(self, who, step, call=None, to=None, value=0, gas=None):
        """Build, (sign,) send and wait. Stops on a failed receipt."""
        w3, sender = self.w3, self.address(who)
        if call is not None:
            tx = call.build_transaction({"from": sender, "value": value, "gas": gas or 1, "gasPrice": 1,
                                         "nonce": 0, "chainId": CHAIN_ID})
            tx = {k: tx[k] for k in ("to", "data", "value") if k in tx}
        else:
            tx = {"to": to, "value": value, "data": "0x"}
        tx["from"] = sender
        if gas is None:
            gas = w3.eth.estimate_gas(tx) * 5 // 4 + 10_000
        tx.update(gas=gas, gasPrice=self.gas_price(), chainId=CHAIN_ID)
        self.pin_base_fee()
        row = dict(step=step, sender=sender, gasLimit=gas, valueWei=str(value), status=None)
        if hasattr(who, "sign_transaction"):
            tx["nonce"] = w3.eth.get_transaction_count(sender, "pending")
            raw = who.sign_transaction({k: v for k, v in tx.items() if k != "from"}).raw_transaction
            if self.fork:  # Anvil does not charge the OP-stack L1 data fee; price it from the oracle
                row["l1FeeEstimateWei"] = str(gas_oracle(w3).functions.getL1Fee(bytes(raw)).call())
            digest = w3.eth.send_raw_transaction(raw)
        else:
            digest = w3.eth.send_transaction(tx)
        row["tx"] = w3.to_hex(digest)
        self.records.append(row)
        self.checkpoint()
        receipt = w3.eth.wait_for_transaction_receipt(digest, timeout=180)
        row.update(status=receipt.status, block=receipt.blockNumber, gasUsed=receipt.gasUsed,
                   effectiveGasPriceWei=str(receipt.effectiveGasPrice),
                   l2FeeHSK=hsk(receipt.gasUsed * receipt.effectiveGasPrice))
        if "l1Fee" in receipt:
            row["l1FeeHSK"] = hsk(int(receipt["l1Fee"], 16) if isinstance(receipt["l1Fee"], str)
                                  else receipt["l1Fee"])
        self.checkpoint()
        log(f"{step}: status {receipt.status}, gas {receipt.gasUsed}, {row['tx']}")
        if receipt.status != 1:
            raise RuntimeError(f"TX_FAILED {step} {row['tx']}")
        return receipt


class Market:
    def __init__(self, w3):
        c = lambda a, abi: w3.eth.contract(address=Web3.to_checksum_address(a), abi=abi)  # noqa: E731
        self.w3 = w3
        self.whsk, self.usdt = c(MARKET["WHSK"], TOKEN_ABI), c(MARKET["USDT"], TOKEN_ABI)
        self.quoter, self.router = c(MARKET["quoter"], QUOTER_ABI), c(MARKET["router"], ROUTER_ABI)

    def quote(self, sell, qty, block="latest"):
        """sell=True: USDT out for qty WHSK in. sell=False: USDT in for qty WHSK out."""
        if qty == 0:
            return 0
        w, u = self.whsk.address, self.usdt.address
        if sell:
            return self.quoter.functions.quoteExactInputSingle((w, u, qty, 3000, 0)).call(block_identifier=block)[0]
        return self.quoter.functions.quoteExactOutputSingle((u, w, qty, 3000, 0)).call(block_identifier=block)[0]

    def usdt_for_whsk_out(self, usdt_out, block="latest"):
        """WHSK needed to receive usdt_out USDT (exact-output WHSK->USDT)."""
        w, u = self.whsk.address, self.usdt.address
        return self.quoter.functions.quoteExactOutputSingle((w, u, usdt_out, 3000, 0)).call(block_identifier=block)[0]

    def balances(self, address, block="latest"):
        return dict(HSK=self.w3.eth.get_balance(address, block),
                    WHSK=self.whsk.functions.balanceOf(address).call(block_identifier=block),
                    USDT=self.usdt.functions.balanceOf(address).call(block_identifier=block))


def settlement(w3, address):
    return w3.eth.contract(address=Web3.to_checksum_address(address), abi=artifact()["abi"])


def code_hash(w3, address):
    return w3.to_hex(w3.keccak(w3.eth.get_code(address))).lower()


def runtime_matches_build(code):
    """The deployed runtime equals this build except for the immutables and the metadata trailer."""
    ref = bytes.fromhex(artifact()["deployedBytecode"]["object"][2:])
    code = bytearray(code)
    if len(code) != len(ref):
        return False
    for spans in artifact()["deployedBytecode"]["immutableReferences"].values():
        for s in spans:
            code[s["start"]:s["start"] + s["length"]] = bytes(s["length"])
    trailer = int.from_bytes(ref[-2:], "big") + 2  # CBOR metadata (source hashes differ on CRLF checkouts)
    return bytes(code[:-trailer]) == ref[:-trailer]


def verify_deployment(w3, contract, *, expected_hash, admin, fee_recipient, operator, skip_build_compare=False):
    """Every check that must hold before any live transaction. Raises on the first mismatch."""
    if w3.eth.chain_id != CHAIN_ID:
        raise SystemExit("STOP CHAIN_ID_MISMATCH: RPC is not HSK mainnet 177")
    code = w3.eth.get_code(contract.address)
    actual_hash = w3.to_hex(w3.keccak(code)).lower()
    f = contract.functions
    facts = dict(chainId=w3.eth.chain_id, contract=contract.address, codeHash=actual_hash,
                 codeBytes=len(code), matchesBuild=bool(code) and runtime_matches_build(code))
    if not code:
        raise SystemExit("STOP NO_CODE: nothing deployed at " + contract.address)
    facts["codeHashPinned"] = expected_hash is not None  # only --check may run without a pinned hash
    if expected_hash is not None and actual_hash != expected_hash.lower():
        raise SystemExit(f"STOP CODE_HASH_MISMATCH: on chain {actual_hash}, expected {expected_hash}")
    if not facts["matchesBuild"] and not skip_build_compare:
        raise SystemExit("STOP BYTECODE_MISMATCH: runtime differs from contracts/out build (see --skip-build-compare)")
    for name, key in (("whsk", "WHSK"), ("usdt", "USDT"), ("pool", "pool"), ("router", "router"), ("quoter", "quoter")):
        if getattr(f, name)().call().lower() != MARKET[key].lower():
            raise SystemExit(f"STOP MARKET_MISMATCH: {name}")
    facts.update(admin=f.admin().call(), feeRecipient=f.feeRecipient().call(), operator=f.operator().call(),
                 paused=f.paused().call())
    if facts["admin"].lower() != admin.lower() or facts["feeRecipient"].lower() != fee_recipient.lower():
        raise SystemExit(f"STOP ROLE_MISMATCH: admin {facts['admin']}, feeRecipient {facts['feeRecipient']}")
    if facts["operator"].lower() != operator.lower():
        raise SystemExit(f"STOP OPERATOR_MISMATCH: contract operator {facts['operator']}, key {operator}")
    if facts["paused"]:
        raise SystemExit("STOP PAUSED")
    return facts


# ---------------------------------------------------------------- orders and plan


class Trade:
    """Equal-size sell and buy for `size` raw WHSK, limits 1% worse than the DEX quote."""

    def __init__(self, market, size, fee_cap):
        self.size, self.fee_cap = size, fee_cap
        self.sell_quote, self.buy_quote = market.quote(True, size), market.quote(False, size)
        self.sell_min = self.sell_quote * (10_000 - SLIPPAGE_BPS) // 10_000
        self.buy_max = -(-self.buy_quote * (10_000 + SLIPPAGE_BPS) // 10_000)
        self.buyer_usdt = self.buy_max + fee_cap  # what has_settlement_allowance requires of the buyer

    def describe(self):
        return dict(sizeWHSK=hsk(self.size), dexSellQuoteUSDT=usdt(self.sell_quote),
                    dexBuyQuoteUSDT=usdt(self.buy_quote), spreadUSDT=usdt(self.buy_quote - self.sell_quote),
                    spreadPct=f"{(self.buy_quote - self.sell_quote) * 100 / self.sell_quote:.4f}",
                    sellerMinUSDT=usdt(self.sell_min), buyerMaxUSDT=usdt(self.buy_max),
                    feeCapPerOrderUSDT=usdt(self.fee_cap), buyerUSDTNeeded=usdt(self.buyer_usdt))


def sign_authorization(w3, contract, trade, seller, buyer, operator, *, gas_limit, cap, budget, expected_hash):
    whsk, usdt_ = contract.functions.whsk().call(), contract.functions.usdt().call()
    expiry = max(int(time.time()), w3.eth.get_block("latest").timestamp) + 3600
    common = dict(nonce=str(time.time_ns() // 1000), expiry=str(expiry), allowPartial=False, allowFallback=False,
                  priority="SAVINGS", maxCost=str(trade.fee_cap), maxServiceFee=str(trade.fee_cap), minSaving="1")
    orders = [
        Order(maker=seller.address, tokenIn=whsk, tokenOut=usdt_, kind="EXACT_IN", fixedAmount=str(trade.size),
              limitAmount=str(trade.sell_min), timing="IMMEDIATE", allowDex=True, **common),
        Order(maker=buyer.address, tokenIn=usdt_, tokenOut=whsk, kind="EXACT_OUT", fixedAmount=str(trade.size),
              limitAmount=str(trade.buy_max), timing="LIMIT", allowDex=False, **common),
    ]
    auth = Authorization(
        chainId=CHAIN_ID, contract=contract.address, codeHash=expected_hash, operator=operator,
        approvedWallets=[seller.address, buyer.address], maxWHSKRaw=trade.size, gasLimit=gas_limit,
        gasPriceCapWei=cap, operatorBudgetWei=budget, expires=expiry,
        participants=[Participant(order=o, reusedAllowance=True) for o in orders],
    )
    for i, (p, who) in enumerate(zip(auth.participants, (seller, buyer))):
        policy, settle_msg = messages(auth, contract, p)
        sign = lambda data, who=who: w3.to_hex(who.sign_message(encode_typed_data(full_message=data)).signature)  # noqa: E731
        auth.participants[i] = p.model_copy(update={"policySignature": sign(policy),
                                                     "settlementSignature": sign(settle_msg)})
    return auth


def summarize(comparison):
    if not comparison:
        return None
    rows = []
    for c in comparison["candidates"]:
        rows.append({k: c.get(k) for k in ("kind", "eligible", "reason", "feeLower", "feeUpper",
                                           "totalConservativeSavingUSDT") if c.get(k) is not None}
                    | {"savings": [{k: s.get(k) for k in ("gross", "dexGross", "conservativeSaving", "preFeeSaving")}
                                   for s in c.get("savings", [])]})
    return dict(block=comparison.get("blockNumber"), candidates=rows,
                operatorCost=comparison.get("operatorCost"))


def error_names(contract):
    return {Web3.to_hex(Web3.keccak(text=f"{e['name']}({','.join(i['type'] for i in e['inputs'])})"))[:10]: e["name"]
            for e in contract.abi if e["type"] == "error"}


def name_error(contract, text):
    for selector, name in error_names(contract).items():
        if selector in text:
            return f"{text} = {name}()"
    return text


def rpc_latency(w3, samples=8):
    """Median eth_blockNumber round trip, and the time one prepare() attempt needs inside one block.

    On 177 the quote block must still be the head when preflight finishes. Between those two reads
    prepare() makes about 15 sequential RPC calls; HSK mainnet makes a block every 2 s."""
    times = []
    for _ in range(samples):
        t = time.monotonic()
        w3.eth.block_number
        times.append(time.monotonic() - t)
    rtt = sorted(times)[len(times) // 2]
    window = 15 * rtt
    return dict(medianRoundTripSeconds=round(rtt, 3), estimatedPrepareWindowSeconds=round(window, 2),
                blockTimeSeconds=2, staleSnapshotRisk="LOW" if window < 1.0 else "MEDIUM" if window < 1.7 else "HIGH")


SNAPSHOT_LAG_BLOCKS = 0  # set from --snapshot-lag-blocks; 0 keeps the backend's 177 rule unchanged


def prepare_path_probe(w3, market, qty, gas_limit, samples=5):
    """Replay, read-only, the RPC calls of one prepare() attempt on 177, in the same order, and time them.

    rpc_latency() times eth_blockNumber, but from a remote PC a QuoterV2 eth_call costs far more, and
    prepare() is gated by two limits that depend on those calls:
      1. the quote window (HSK_QUOTE_WINDOW_SECONDS): the backend's source() makes 3 sequential QuoterV2
         exact-output calls (each trader's approval cost, the operator's gas), then one parallel round of
         quotes; replayed as 4 sequential QuoterV2 calls (QUOTE_WINDOW_EXPIRED if too slow);
      2. the snapshot lag (--snapshot-lag-blocks): from reading the quote head to preflight's last head
         read there are 2 GasPriceOracle calls, the window, eth_gasPrice, 2 more oracle calls, then
         preflight's head reads, eth_call and eth_estimateGas (STALE_SNAPSHOT if too many blocks pass).
         eth_call and eth_estimateGas of settleQuoted are stood in for by two QuoterV2 calls.
    Each sample starts right after a new head, as prepare_with_retries does in --live. Pass only if every
    sample fits: window part <= 0.75 x the window, and lag <= the allowed lag - 1. The spare block covers
    prepare()'s gas re-pricing passes, which reuse the attempt without waiting for a fresh head."""
    window = float(os.environ.get("HSK_QUOTE_WINDOW_SECONDS", "1.5"))
    oracle = gas_oracle(w3)
    window_limit, lag_limit = round(0.75 * window, 3), SNAPSHOT_LAG_BLOCKS - 1
    rows = []
    for _ in range(samples):
        wait_next_head(w3)
        head = w3.eth.get_block("latest")
        oracle.functions.getOperatorFee(gas_limit).call(block_identifier=head.number)
        oracle.functions.getL1Fee(b"\x00" * 1024).call(block_identifier=head.number)
        started = time.monotonic()
        for _ in range(4):
            market.quote(False, qty, head.number)
        inside = time.monotonic() - started
        w3.eth.gas_price
        oracle.functions.getL1FeeUpperBound(4096).call(block_identifier=head.number)
        oracle.functions.getOperatorFee(gas_limit).call(block_identifier=head.number)
        w3.eth.get_block("latest")
        for _ in range(2):
            market.quote(False, qty, "latest")
        last = w3.eth.get_block("latest")
        rows.append(dict(windowSeconds=round(inside, 3), totalSeconds=round(time.monotonic() - started, 3),
                         lagBlocks=last.number - head.number))
    worst_window = max(r["windowSeconds"] for r in rows)
    worst_lag = max(r["lagBlocks"] for r in rows)
    return dict(samples=rows, quoteWindowSeconds=window, windowLimitSeconds=window_limit,
                snapshotLagBlocks=SNAPSHOT_LAG_BLOCKS, lagLimitBlocks=lag_limit,
                worstWindowSeconds=worst_window, worstLagBlocks=worst_lag,
                ok=worst_window <= window_limit and worst_lag <= lag_limit)


def prepare_captured(w3, contract, auth, accept_operator_loss=False):
    """authorized.prepare, keeping the last route comparison so a refusal can say why.

    accept_operator_loss (explicit opt-in): the operator's own settlement cost is not charged to the
    traders and no operator profit is required, so a trade too small to pay for its gas can still
    settle at the operator's expense. Only the MarketSnapshot's paid_direct_cost and
    minimum_operator_profit are set to 0. Everything else is unchanged: each side's signed limit,
    minImprovementAmount and fee caps, the gas budget and gas price cap, the preflight eth_call,
    and the contract's own QuoteChanged/PriceLimit/Uneconomic checks."""
    seen, original, original_snapshot = {}, authorized.compare, authorized.MarketSnapshot
    original_preflight = authorized.preflight

    def lagged_preflight(*args, **kwargs):
        # Explicit opt-in (--snapshot-lag-blocks): accept a canonical quote block at most N blocks behind
        # the head, as the backend already allows on 133. settleQuoted still re-quotes HSKSwap at
        # inclusion and reverts QuoteChanged unless every pinned benchmark holds, so the traders'
        # protection is unchanged; the operator only risks the gas of a reverted transaction.
        kwargs["max_lag_blocks"] = SNAPSHOT_LAG_BLOCKS
        return original_preflight(*args, **kwargs)

    if SNAPSHOT_LAG_BLOCKS > 0:
        authorized.preflight = lagged_preflight

    def capture(*args, **kwargs):
        seen["comparison"] = original(*args, **kwargs)
        return seen["comparison"]

    def loss_snapshot(*args, **kwargs):
        snapshot = original_snapshot(*args, **kwargs)
        seen["operatorCostNotChargedMicroUSDT"] = snapshot.paid_direct_cost
        snapshot.paid_direct_cost, snapshot.minimum_operator_profit = 0, 0
        return snapshot

    authorized.compare = capture
    if accept_operator_loss:
        authorized.MarketSnapshot = loss_snapshot
    try:
        plan, tx, estimate, comparison = prepare(w3, contract, auth)
        if accept_operator_loss:
            comparison["operatorLossAccepted"] = dict(
                operatorCostNotChargedMicroUSDT=str(seen.get("operatorCostNotChargedMicroUSDT")),
                note="--accept-operator-loss: the operator pays the settlement gas and charges no fee")
        return dict(ok=True, plan=plan, tx=tx, estimate=estimate, comparison=comparison)
    except Exception as exc:  # ValueError from the backend, or a revert from the preflight eth_call
        return dict(ok=False, error=name_error(contract, f"{type(exc).__name__}: {exc}"[:400]),
                    comparison=summarize(seen.get("comparison")))
    finally:
        authorized.compare, authorized.MarketSnapshot = original, original_snapshot
        authorized.preflight = original_preflight


def wait_next_head(w3, timeout=20):
    start, head = time.monotonic(), w3.eth.block_number
    while w3.eth.block_number == head and time.monotonic() - start < timeout:
        time.sleep(0.1)


def prepare_with_retries(w3, contract, auth, attempts, live, accept_operator_loss=False):
    """On 177 the quote block must still be the head at preflight: retry only transient refusals."""
    tries = []
    for n in range(1, attempts + 1):
        if live:
            wait_next_head(w3)  # start right after a new 2 s block to leave the most time inside it
        started = time.monotonic()
        out = prepare_captured(w3, contract, auth, accept_operator_loss)
        tries.append(dict(attempt=n, seconds=round(time.monotonic() - started, 2),
                          result="OK" if out["ok"] else out["error"]))
        if out["ok"] or not any(code in out["error"] for code in RETRYABLE):
            break
        log(f"prepare attempt {n}: {out['error']} (retrying)")
    out["attempts"] = tries
    return out


OPERATOR_ECONOMICS = {"INSUFFICIENT_SAVING", "FEE_CAP_OR_COST_LIMIT"}


def refused_for_operator_economics(out):
    """True only if every non-reference route was refused because the fee could not cover the operator."""
    if out["ok"] or "NO_BETTER_ROUTE" not in out["error"]:
        return False
    reasons = {c.get("reason") for c in (out["comparison"] or {}).get("candidates", []) if c["kind"] != "DEX_ONLY"}
    return bool(reasons) and reasons <= OPERATOR_ECONOMICS


def prepare_route(w3, contract, auth, attempts, live, accept_operator_loss):
    """Always ask the backend first exactly as it is. Only if it refuses for operator economics alone,
    and only with --accept-operator-loss, ask again with the operator's cost not charged."""
    first = prepare_with_retries(w3, contract, auth, attempts, live)
    if first["ok"] or not accept_operator_loss:
        return first
    if not refused_for_operator_economics(first):
        first["operatorLossFlag"] = "not applied: the refusal is not operator economics alone"
        return first
    log(f"backend refused for operator economics ({first['error']}); retrying with --accept-operator-loss")
    second = prepare_with_retries(w3, contract, auth, attempts, live, accept_operator_loss=True)
    second["refusedWithoutOperatorLossFlag"] = dict(error=first["error"], comparison=first["comparison"])
    return second


def decode_revert(w3, contract, tx, block):
    """Replay a failed settlement against the state before its block and name the custom error."""
    selectors = error_names(contract)
    try:
        w3.eth.call({k: tx[k] for k in ("from", "to", "data", "gas", "value")}, block - 1)
        return "NO_REVERT_ON_REPLAY"
    except Exception as exc:
        text = f"{getattr(exc, 'data', '')} {exc}"
        for sel, name in selectors.items():
            if sel[2:] in text:
                return name
        return text[:200]


# ---------------------------------------------------------------- wallet setup


def find_balance_slot(chain, token, holder):
    """Fork only: the storage key of `holder`'s balance in a mapping(address => uint256)."""
    w3, probe = chain.w3, 123_456_789_123
    for layout in ("solidity", "vyper"):
        for slot in range(0, 64):
            a, b = bytes.fromhex(holder[2:]).rjust(32, b"\0"), slot.to_bytes(32, "big")
            key = w3.keccak(a + b if layout == "solidity" else b + a)
            old = w3.eth.get_storage_at(token.address, key)
            chain.rpc("anvil_setStorageAt", [token.address, w3.to_hex(key), w3.to_hex(probe.to_bytes(32, "big"))])
            if token.functions.balanceOf(holder).call() == probe:
                return key
            chain.rpc("anvil_setStorageAt", [token.address, w3.to_hex(key), w3.to_hex(bytes(old).rjust(32, b"\0"))])
    raise RuntimeError("USDT_BALANCE_SLOT_NOT_FOUND")


def approve_exact(chain, token, owner, spender, amount, step):
    current = token.functions.allowance(owner.address, spender).call()
    if current >= amount:
        return
    if current:  # tokens that refuse a nonzero-to-nonzero change
        chain.send(owner, step + " (reset to 0)", token.functions.approve(spender, 0))
    chain.send(owner, step, token.functions.approve(spender, amount))


def setup_seller(chain, market, contract, seller, trade):
    have = market.whsk.functions.balanceOf(seller.address).call()
    if have < trade.size:
        chain.send(seller, f"seller wraps {hsk(trade.size - have)} HSK to WHSK (deposit)",
                   market.whsk.functions.deposit(), value=trade.size - have)
    approve_exact(chain, market.whsk, seller, contract.address, trade.size,
                  f"seller approves {hsk(trade.size)} WHSK to the settlement contract")


def buyer_swap_input(market, trade, have_usdt):
    missing = trade.buyer_usdt - have_usdt
    return missing, market.usdt_for_whsk_out(missing) * 101 // 100 + 1


def setup_buyer(chain, market, contract, buyer, trade, funding):
    """funding: 'swap' buys the missing USDT on the HSKSwap router; 'storage' writes it (fork only);
    'none' expects the buyer to hold it already."""
    have = market.usdt.functions.balanceOf(buyer.address).call()
    method = "already held"
    if have < trade.buyer_usdt:
        if funding == "storage":
            key = find_balance_slot(chain, market.usdt, buyer.address)
            chain.rpc("anvil_setStorageAt", [market.usdt.address, chain.w3.to_hex(key),
                                             chain.w3.to_hex(trade.buyer_usdt.to_bytes(32, "big"))])
            method = "anvil_setStorageAt (fork only)"
        elif funding == "swap":
            missing, max_in = buyer_swap_input(market, trade, have)
            wrapped = market.whsk.functions.balanceOf(buyer.address).call()
            # SwapRouter02 wraps native HSK itself when tokenIn is WHSK and value is sent: one transaction
            # instead of deposit + approve + swap. Fall back to the three-step path if that is refused.
            native = market.router.functions.exactInputSingle(
                (market.whsk.address, market.usdt.address, 3000, buyer.address, max_in, missing, 0))
            try:
                native.estimate_gas({"from": buyer.address, "value": max_in})
                usable = not wrapped
            except Exception:
                usable = False
            if usable:
                chain.send(buyer, f"buyer swaps {hsk(max_in)} HSK for at least {usdt(missing)} USDT on HSKSwap "
                                  "(exactInputSingle, native HSK)", native, value=max_in)
                method = "HSKSwap router exactInputSingle with native HSK"
            else:
                if wrapped < max_in:
                    chain.send(buyer, f"buyer wraps {hsk(max_in - wrapped)} HSK to WHSK for the USDT swap",
                               market.whsk.functions.deposit(), value=max_in - wrapped)
                approve_exact(chain, market.whsk, buyer, market.router.address, max_in,
                              "buyer approves WHSK to the HSKSwap router")
                chain.send(buyer, f"buyer buys {usdt(missing)} USDT on HSKSwap (exactOutputSingle WHSK->USDT)",
                           market.router.functions.exactOutputSingle(
                               (market.whsk.address, market.usdt.address, 3000, buyer.address, missing, max_in, 0)))
                method = "HSKSwap router: wrap, approve, exactOutputSingle"
        else:
            raise SystemExit(f"STOP INSUFFICIENT_USDT: buyer holds {usdt(have)}, needs {usdt(trade.buyer_usdt)}")
    approve_exact(chain, market.usdt, buyer, contract.address, trade.buyer_usdt,
                  f"buyer approves {usdt(trade.buyer_usdt)} USDT to the settlement contract")
    return method


def sweep(chain, market, wallets, to):
    """Return everything from the disposable wallets: unwrap WHSK, send USDT, then send HSK."""
    w3 = chain.w3
    for name, who in wallets:
        wrapped = market.whsk.functions.balanceOf(who.address).call()
        if wrapped:
            chain.send(who, f"{name} unwraps {hsk(wrapped)} WHSK", market.whsk.functions.withdraw(wrapped))
        cash = market.usdt.functions.balanceOf(who.address).call()
        if cash:
            chain.send(who, f"{name} sends {usdt(cash)} USDT to {to}", market.usdt.functions.transfer(to, cash))
        price = chain.gas_price()
        # OP-stack chains add an L1 data fee and an operator fee on top of gas x price.
        oracle = gas_oracle(w3)
        extra = oracle.functions.getL1FeeUpperBound(200).call() + oracle.functions.getOperatorFee(21_000).call()
        value = w3.eth.get_balance(who.address) - 21_000 * price - extra * 2
        if value > 0:
            chain.send(who, f"{name} sends {hsk(value)} HSK to {to}", to=to, value=value, gas=21_000)


# ---------------------------------------------------------------- settle and report


def operator_gas(w3, market, gas_used, calldata, block, effective_price, reference_price):
    oracle = gas_oracle(w3)
    l2_ref = gas_used * reference_price
    l1 = oracle.functions.getL1Fee(bytes(calldata)).call(block_identifier=block)
    op_fee = oracle.functions.getOperatorFee(gas_used).call(block_identifier=block)
    total_ref = l2_ref + l1 + op_fee
    return dict(
        gasUsed=gas_used,
        referenceGasPriceGwei=str(Decimal(reference_price) / GWEI),
        l2AtReferenceHSK=hsk(l2_ref),
        l2AtReferenceUSDT=usdt(market.quote(False, l2_ref, block)),
        l1DataFeeHSK=hsk(l1),
        operatorFeeHSK=hsk(op_fee),
        totalAtReferenceHSK=hsk(total_ref),
        totalAtReferenceUSDT=usdt(market.quote(False, total_ref, block)),
        effectiveGasPriceGwei=str(Decimal(effective_price) / GWEI),
        l2AtEffectivePriceHSK=hsk(gas_used * effective_price),
        usdtConversion="QuoterV2 exact-output USDT->WHSK for the same amount, at the settlement block",
    )


def settle(chain, market, contract, operator, prepared, auth, trade, people, reference_price, out_record):
    w3 = chain.w3
    plan, tx = prepared["plan"], prepared["tx"]
    before = {name: market.balances(addr) for name, addr in people.items()}
    chain.pin_base_fee()
    if hasattr(operator, "sign_transaction"):
        signed = operator.sign_transaction(dict({k: v for k, v in tx.items() if k != "from"}, chainId=CHAIN_ID,
                                                nonce=w3.eth.get_transaction_count(operator.address, "pending")))
        out_record["settlementTx"] = w3.to_hex(signed.hash)  # recorded before the send
        chain.checkpoint()
        digest = w3.eth.send_raw_transaction(signed.raw_transaction)
    else:
        digest = w3.eth.send_transaction(dict(tx, **{"from": operator}))
        out_record["settlementTx"] = w3.to_hex(digest)
    receipt = w3.eth.wait_for_transaction_receipt(digest, timeout=180)
    out_record.update(settlementBlock=receipt.blockNumber, receiptStatus=receipt.status, gasUsed=receipt.gasUsed,
                      gasEstimate=prepared["estimate"], quoteBlock=plan.block_hash,
                      blocksBetweenQuoteAndInclusion=receipt.blockNumber - w3.eth.get_block(plan.block_hash).number)
    gas = operator_gas(w3, market, receipt.gasUsed, bytes.fromhex(tx["data"][2:]), receipt.blockNumber,
                       receipt.effectiveGasPrice, reference_price)
    out_record["operatorGas"] = gas
    if receipt.status != 1:
        out_record["revert"] = decode_revert(w3, contract, dict(tx, **{"from": chain.address(operator)}),
                                             receipt.blockNumber)
        log(f"settlement reverted: {out_record['revert']} ({out_record['settlementTx']})")
        return out_record
    report = receipt_report(w3, contract, plan, receipt, auth.participants)
    after = {name: market.balances(addr) for name, addr in people.items()}
    savings = prepared["comparison"]["selected"]["savings"]
    seller_fill, buyer_fill = report["fills"][savings[0]["orderId"]], report["fills"][savings[1]["orderId"]]
    seller_gain = int(seller_fill["received"]) - int(seller_fill["benchmarkUSDT"])
    buyer_gain = int(buyer_fill["benchmarkUSDT"]) - int(buyer_fill["spent"])
    fee_total = int(seller_fill["feeUSDT"]) + int(buyer_fill["feeUSDT"])
    cost_usdt = int(Decimal(gas["totalAtReferenceUSDT"]) * 10**6)
    out_record.update(
        route=prepared["comparison"]["selected"]["kind"],
        seller=dict(receivedUSDT=usdt(seller_fill["received"]), dexBenchmarkUSDT=usdt(seller_fill["benchmarkUSDT"]),
                    improvementUSDT=usdt(seller_gain),
                    improvementPct=f"{seller_gain * 100 / int(seller_fill['benchmarkUSDT']):.4f}",
                    feeUSDT=usdt(seller_fill["feeUSDT"])),
        buyer=dict(spentUSDT=usdt(buyer_fill["spent"]), dexBenchmarkUSDT=usdt(buyer_fill["benchmarkUSDT"]),
                   improvementUSDT=usdt(buyer_gain),
                   improvementPct=f"{buyer_gain * 100 / int(buyer_fill['benchmarkUSDT']):.4f}",
                   feeUSDT=usdt(buyer_fill["feeUSDT"])),
        improvementMicroUSDT=dict(seller=seller_gain, buyer=buyer_gain),
        bothStrictlyBetterThanDex=seller_gain > 0 and buyer_gain > 0,
        operatorLossAccepted=prepared["comparison"].get("operatorLossAccepted"),
        feeTotalUSDT=usdt(fee_total),
        operatorNetUSDT=dict(feeMinusCostAtReference=usdt(fee_total - cost_usdt),
                             note="fee revenue minus (gas x reference price + L1 data fee + operator fee)"),
        balances={name: dict(before={k: str(v) for k, v in before[name].items()},
                             after={k: str(v) for k, v in after[name].items()},
                             delta={k: str(after[name][k] - before[name][k]) for k in before[name]})
                  for name in people},
        receiptReport=report,
    )
    log(f"settled {hsk(trade.size)} WHSK: seller +{usdt(seller_gain)}, buyer +{usdt(buyer_gain)} USDT vs DEX, "
        f"fee {usdt(fee_total)} USDT, gas {receipt.gasUsed}")
    return out_record


# ---------------------------------------------------------------- rehearsal on an Anvil fork


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def local_fork(rpc, block=None):
    anvil = shutil.which("anvil") or next(
        (str(p) for p in (Path.home() / ".foundry/bin/anvil", Path.home() / ".foundry/bin/anvil.exe") if p.exists()),
        None)
    if not anvil:
        raise SystemExit("anvil not found (install Foundry)")
    port = free_port()
    cmd = [anvil, "--port", str(port), "--host", "127.0.0.1", "--fork-url", rpc, "--silent"]
    if block:
        cmd += ["--fork-block-number", str(block)]
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=err)
        try:
            w3 = Web3(Web3.HTTPProvider(f"http://127.0.0.1:{port}", request_kwargs={"timeout": 180}))
            for _ in range(600):
                if proc.poll() is not None:
                    err.seek(0)
                    raise RuntimeError("anvil: " + err.read().decode(errors="replace")[-500:])
                try:
                    if w3.is_connected() and w3.eth.chain_id:
                        break
                except Exception:
                    pass
                time.sleep(0.1)
            if w3.eth.chain_id != CHAIN_ID:
                raise RuntimeError("FORK_NOT_177")
            yield w3
        finally:
            proc.terminate()
            proc.wait(timeout=20)


class Rehearsal:
    def __init__(self, w3, args):
        self.w3, self.args = w3, args
        head = w3.eth.get_block("latest")
        self.fork_block, self.fork_base_fee = head.number, head.baseFeePerGas
        self.chain = Chain(w3, fork=True, pinned_base_fee=head.baseFeePerGas)
        self.market = Market(w3)
        accounts = w3.eth.accounts
        self.deployer = accounts[0]
        # Funder mode: a fresh "Account 3" pays for everything, so the operator is a fresh signing wallet too.
        self.operator_account = Account.create() if args.funder_hsk else None
        self.operator = Web3.to_checksum_address(
            self.operator_account.address if self.operator_account else (args.operator or accounts[1]))
        if self.operator_account is None and self.operator not in accounts:
            self.chain.rpc("anvil_impersonateAccount", [self.operator])
            self.chain.rpc("anvil_setBalance", [self.operator, hex(10 * WHSK_UNIT)])
        receipt = self.chain.send(self.deployer, "deploy QuotedRetailSettlement (Anvil account 0)",
                                  w3.eth.contract(abi=artifact()["abi"], bytecode=artifact()["bytecode"]["object"])
                                  .constructor((MARKET["WHSK"], MARKET["USDT"], MARKET["pool"], MARKET["router"],
                                                MARKET["quoter"]), args.admin, self.operator, args.fee_recipient))
        self.contract = settlement(w3, receipt.contractAddress)
        self.code_hash = code_hash(w3, self.contract.address)
        self.deployment = verify_deployment(w3, self.contract, expected_hash=self.code_hash, admin=args.admin,
                                            fee_recipient=args.fee_recipient, operator=self.operator)
        self.deployment.update(
            deployer=self.deployer, deployTx=self.chain.records[-1]["tx"], deployGasUsed=receipt.gasUsed,
            deployCostAtForkBaseFeeHSK=hsk(receipt.gasUsed * self.fork_base_fee))
        self.snapshot = self.chain.rpc("evm_snapshot", [])

    def reset(self):
        self.chain.rpc("evm_revert", [self.snapshot])
        self.snapshot = self.chain.rpc("evm_snapshot", [])
        self.chain.records = []

    def gas_terms(self):
        price = self.chain.gas_price()
        cap = self.args.gas_price_cap_gwei and int(Decimal(self.args.gas_price_cap_gwei) * GWEI) or price * 1002 // 1000
        return dict(gas_limit=self.args.gas_limit, cap=cap, budget=int(Decimal(self.args.budget_hsk) * WHSK_UNIT))

    def wallets(self, trade, funding):
        seller, buyer = Account.create(), Account.create()  # in memory only, never written or printed
        price, terms = self.chain.gas_price(), self.gas_terms()
        amounts = dict(seller=trade.size + SELLER_GAS * price,
                       buyer=BUYER_GAS * price + (buyer_swap_input(self.market, trade, 0)[1] if funding == "swap" else 0))
        if self.operator_account is None:
            for role, who in (("seller", seller), ("buyer", buyer)):
                self.chain.rpc("anvil_setBalance", [who.address, hex(amounts[role])])
            return seller, buyer, None, dict({k + "HSKGiven": hsk(v) for k, v in amounts.items()},
                                             how="anvil_setBalance (fork only)")
        # Funder ("Account 3") mode: one fresh wallet holds --funder-hsk and pays for every transaction.
        oracle = gas_oracle(self.w3)
        amounts["operator"] = (terms["gas_limit"] * terms["cap"] + oracle.functions.getL1FeeUpperBound(4096).call()
                               + SWEEP_GAS * price)
        funder = Account.create()
        self.chain.rpc("anvil_setBalance", [funder.address, hex(int(Decimal(self.args.funder_hsk) * WHSK_UNIT))])
        for role, who in (("operator", self.operator_account), ("seller", seller), ("buyer", buyer)):
            self.chain.send(funder, f"Account 3 sends {hsk(amounts[role])} HSK to the {role}", to=who.address,
                            value=amounts[role], gas=21_000)
        return seller, buyer, funder, dict({k + "HSKSent": hsk(v) for k, v in amounts.items()},
                                           how="real HSK transfers from a fresh funder wallet (Account 3)",
                                           funderStartHSK=self.args.funder_hsk)

    def wallet_budget(self, funder, seller, buyer, record):
        """Every transaction of the fresh wallet set, priced at the fork's 500 gwei plus the L1 data fee."""
        rows = list(self.chain.records)
        l2 = sum(r["gasUsed"] * int(r["effectiveGasPriceWei"]) for r in rows if r.get("gasUsed"))
        l1 = sum(int(r.get("l1FeeEstimateWei", 0)) for r in rows)
        gas = record.get("operatorGas") or {}
        l2 += int(Decimal(gas.get("l2AtEffectivePriceHSK", "0")) * WHSK_UNIT)
        l1 += int(Decimal(gas.get("l1DataFeeHSK", "0")) * WHSK_UNIT)
        start = int(Decimal(self.args.funder_hsk) * WHSK_UNIT)
        end = self.market.balances(funder.address)
        sent = sum(int(r["valueWei"]) for r in rows if r["sender"] == funder.address)
        funder_gas = sum(r["gasUsed"] * int(r["effectiveGasPriceWei"]) + int(r.get("l1FeeEstimateWei", 0))
                         for r in rows if r["sender"] == funder.address)
        dust = sum(self.w3.eth.get_balance(a) for a in (seller.address, buyer.address, self.operator))
        decrease = start - end["HSK"] + l1  # Anvil does not charge the L1 fee: add it back for mainnet
        converted = decrease - l2 - l1 - dust
        return dict(
            transactions=[dict(step=r["step"], gasUsed=r.get("gasUsed"), gasLimit=r.get("gasLimit"),
                               l2FeeHSK=r.get("l2FeeHSK"), l1FeeEstimateHSK=hsk(int(r.get("l1FeeEstimateWei", 0))))
                          for r in rows] + [dict(step="operator settleQuoted", gasUsed=gas.get("gasUsed"),
                                                 l2FeeHSK=gas.get("l2AtEffectivePriceHSK"),
                                                 l1FeeEstimateHSK=gas.get("l1DataFeeHSK"))],
            transactionCount=len(rows) + 1,
            upFrontHSK=hsk(sent + funder_gas),
            upFrontNote="HSK Account 3 must hold: the three transfers plus their own gas",
            gasL2HSK=hsk(l2), l1DataFeeEstimateHSK=hsk(l1), gasTotalHSK=hsk(l2 + l1),
            funderHSKDecrease=hsk(decrease), usdtReturnedToFunder=usdt(end["USDT"]),
            hskConvertedToUSDT=hsk(converted), dustLeftInWalletsHSK=hsk(dust),
            consumedHSK=hsk(l2 + l1 + dust),
            consumedNote="gas (L2 at 500 gwei + L1 data fee) and dust; the HSK converted to USDT comes back as "
                         "usdtReturnedToFunder (the buyer's DEX purchase, about 0.3% pool fee included)",
        )

    def attempt(self, size, funding, settle_it=True, drill=None):
        self.reset()
        trade = Trade(self.market, size, self.args.fee_cap)
        seller, buyer, funder, given = self.wallets(trade, funding)
        record = dict(size=trade.describe(), fundingGiven=given)
        setup_seller(self.chain, self.market, self.contract, seller, trade)
        if drill == "insufficient_usdt":
            trade_short = Trade(self.market, size, self.args.fee_cap)
            trade_short.buyer_usdt //= 2
            record["buyerFunding"] = setup_buyer(self.chain, self.market, self.contract, buyer, trade_short, funding)
            approve_exact(self.chain, self.market.usdt, buyer, self.contract.address, trade.buyer_usdt,
                          "buyer approves the full amount (but holds only half)")
        elif drill == "missing_approval":
            key = find_balance_slot(self.chain, self.market.usdt, buyer.address)
            self.chain.rpc("anvil_setStorageAt", [self.market.usdt.address, self.w3.to_hex(key),
                                                  self.w3.to_hex(trade.buyer_usdt.to_bytes(32, "big"))])
            record["buyerFunding"] = "anvil_setStorageAt (drill: buyer never approves the settlement contract)"
        else:
            record["buyerFunding"] = setup_buyer(self.chain, self.market, self.contract, buyer, trade, funding)
        # Quotes may have moved by the buyer's own USDT purchase: read the benchmark again right before signing.
        trade.sell_quote, trade.buy_quote = self.market.quote(True, size), self.market.quote(False, size)
        record["quotesAtSigning"] = dict(sellUSDT=usdt(trade.sell_quote), buyUSDT=usdt(trade.buy_quote))
        auth = sign_authorization(self.w3, self.contract, trade, seller, buyer, self.operator,
                                  expected_hash=self.code_hash, **self.gas_terms())
        prepared = prepare_route(self.w3, self.contract, auth, attempts=3, live=False,
                                 accept_operator_loss=self.args.accept_operator_loss)
        record["prepare"] = dict(ok=prepared["ok"], attempts=prepared["attempts"])
        for key in ("refusedWithoutOperatorLossFlag", "operatorLossFlag"):
            if key in prepared:
                record["prepare"][key] = prepared[key]
        if not prepared["ok"]:
            record["prepare"].update(error=prepared["error"], comparison=prepared["comparison"])
            record["setupTxs"] = self.chain.records
            return record
        cmp_ = prepared["comparison"]
        record["prepare"].update(route=cmp_["selected"]["kind"], gasEstimate=prepared["estimate"],
                                 operatorCost=cmp_["operatorCost"], plannedSavings=[
                                     {k: s[k] for k in ("gross", "dexGross", "conservativeSaving", "preFeeSaving")}
                                     | {"serviceFee": s["costs"]["service"]} for s in cmp_["selected"]["savings"]])
        if drill == "quote_changed":
            mover = Account.create()
            self.chain.rpc("anvil_setBalance", [mover.address, hex(2 * WHSK_UNIT)])
            self.chain.send(mover, "drill: someone else wraps 1 HSK", self.market.whsk.functions.deposit(),
                            value=WHSK_UNIT)
            approve_exact(self.chain, self.market.whsk, mover, self.market.router.address, WHSK_UNIT,
                          "drill: approve router")
            self.chain.send(mover, "drill: someone else sells 1 WHSK on the pool after the plan was priced",
                            self.market.router.functions.exactInputSingle(
                                (self.market.whsk.address, self.market.usdt.address, 3000, mover.address,
                                 WHSK_UNIT, 0, 0)))
        if settle_it:
            people = {"seller": seller.address, "buyer": buyer.address, "feeRecipient": self.args.fee_recipient,
                      "operator": self.operator}
            if funder:
                people["funder"] = funder.address
            settle(self.chain, self.market, self.contract, self.operator_account or self.operator, prepared, auth,
                   trade, people, self.fork_base_fee, record)
            if funder and record.get("receiptStatus") == 1:
                sweep(self.chain, self.market, [("seller", seller), ("buyer", buyer),
                                                ("operator", self.operator_account)], funder.address)
                record["sweptTo"] = "funder (Account 3)"
                record["walletBudget"] = self.wallet_budget(funder, seller, buyer, record)
            elif self.args.sweep_to and record.get("receiptStatus") == 1:
                sweep(self.chain, self.market, [("seller", seller), ("buyer", buyer)], self.args.sweep_to)
                record["sweptTo"] = self.args.sweep_to
                record["afterSweep"] = {n: {k: str(v) for k, v in self.market.balances(a.address).items()}
                                        for n, a in (("seller", seller), ("buyer", buyer))}
        record["setupTxs"] = self.chain.records
        return record

    def find_min(self, lo, hi, funding, step):
        """Smallest accepted size between lo (refused) and hi (accepted), to `step` raw WHSK."""
        probes = []
        while hi - lo > step:
            mid = (lo + hi) // 2 // step * step
            if mid in (lo, hi):
                break
            r = self.attempt(mid, funding, settle_it=False)
            ok = r["prepare"]["ok"]
            probes.append(dict(sizeWHSK=hsk(mid), accepted=ok, error=r["prepare"].get("error")))
            log(f"min-size probe {hsk(mid)} WHSK: {'accepted' if ok else r['prepare']['error']}")
            lo, hi = (lo, mid) if ok else (mid, hi)
        return hi, probes


def run_rehearsal(args):
    os.environ.setdefault("HSK_QUOTE_WINDOW_SECONDS", "20")  # forked state is fetched from the remote RPC
    started = datetime.now(timezone.utc)
    with local_fork(args.rpc, args.fork_block) as w3:
        r = Rehearsal(w3, args)
        log(f"fork of 177 at block {r.fork_block}, base fee {Decimal(r.fork_base_fee) / GWEI} gwei, "
            f"contract {r.contract.address}")
        # Warm the fork cache so the first quote window is not spent fetching remote state.
        r.market.quote(True, WHSK_UNIT), r.market.quote(False, WHSK_UNIT)
        result = dict(
            evidence="MAINNET_177_FORK_REHEARSAL", note="Local Anvil fork; nothing was sent to mainnet.",
            chainId=CHAIN_ID, rpc=args.rpc, forkBlock=r.fork_block, forkBaseFeeGwei=str(Decimal(r.fork_base_fee) / GWEI),
            startedAt=started.isoformat(), market=MARKET, deployment=r.deployment, operator=r.operator,
            admin=args.admin, feeRecipient=args.fee_recipient, buyerFunding=args.buyer_funding,
            acceptOperatorLoss=args.accept_operator_loss, funderHSK=args.funder_hsk,
            orderTerms=dict(slippageBps=SLIPPAGE_BPS, feeCapPerOrderUSDT=usdt(args.fee_cap), minSaving="1 micro-USDT",
                            gasLimit=args.gas_limit, budgetHSK=args.budget_hsk), sizes=[],
        )
        sizes = [int(Decimal(s) * WHSK_UNIT) for s in args.sizes.split(",")]
        for size in sizes:
            log(f"--- size {hsk(size)} WHSK")
            result["sizes"].append(r.attempt(size, args.buyer_funding))
        accepted = [s for s, row in zip(sizes, result["sizes"]) if row["prepare"]["ok"]]
        refused = [s for s, row in zip(sizes, result["sizes"]) if not row["prepare"]["ok"]]
        if args.find_min and accepted:
            hi = min(accepted)
            lo = max([s for s in refused if s < hi], default=0)
            step = int(Decimal(args.min_step) * WHSK_UNIT)
            smallest, probes = r.find_min(lo, hi, args.buyer_funding, step)
            result["minimumAcceptedSize"] = dict(sizeWHSK=hsk(smallest), precisionWHSK=args.min_step,
                                                 searchedBetween=[hsk(lo), hsk(hi)], probes=probes)
        if args.failure_drills:
            drill_size = max(sizes)
            result["failureDrills"] = {}
            for drill in ("quote_changed", "missing_approval", "insufficient_usdt"):
                log(f"--- drill {drill} at {hsk(drill_size)} WHSK")
                result["failureDrills"][drill] = r.attempt(drill_size, args.buyer_funding, drill=drill)
        result["finishedAt"] = datetime.now(timezone.utc).isoformat()
    return result


# ---------------------------------------------------------------- live (mainnet) and read-only check


def load_keystore(path, password_file):
    path, password_file = Path(path).expanduser(), Path(password_file).expanduser()
    data = json.loads(path.read_text(encoding="utf-8"))
    return Account.from_key(Account.decrypt(data, password_file.read_text(encoding="utf-8").strip()))


def keystore_address(path):
    data = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    return Web3.to_checksum_address(data["address"]) if data.get("address") else None


def new_keystore(path, password_file):
    """Create one disposable encrypted wallet. Prints the address only."""
    path, password_file = Path(path).expanduser(), Path(password_file).expanduser()
    if path.exists():
        raise SystemExit(f"refusing to overwrite {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    if not password_file.exists():
        password_file.write_text(secrets.token_urlsafe(24), encoding="utf-8")
    account = Account.create()
    path.write_text(json.dumps(Account.encrypt(account.key, password_file.read_text(encoding="utf-8").strip())),
                    encoding="utf-8")
    print(account.address)


def run_live(args, check_only):
    rpc = args.rpc
    w3 = Web3(Web3.HTTPProvider(rpc, request_kwargs={"timeout": 30}))
    if w3.eth.chain_id != CHAIN_ID:
        raise SystemExit("STOP CHAIN_ID_MISMATCH")
    if not args.contract or not (args.code_hash or check_only):
        raise SystemExit("STOP --contract and --code-hash are required (--check prints the on-chain hash)")
    size = int(Decimal(args.size) * WHSK_UNIT)
    if not 0 < size <= int(Decimal(args.max_size) * WHSK_UNIT):
        raise SystemExit(f"STOP SIZE_LIMIT: {args.size} WHSK (max {args.max_size})")
    out_path = args.out or ROOT / "reports/dual-market" / (
        ("mainnet-settlement-check-" if check_only else "mainnet-settlement-live-")
        + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + ".json")
    result = dict(evidence="MAINNET_177_CHECK" if check_only else "MAINNET_177_LIVE", chainId=CHAIN_ID, rpc=rpc,
                  startedAt=datetime.now(timezone.utc).isoformat())

    def checkpoint():
        result["txs"] = chain.records
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")

    chain = Chain(w3, fork=False, checkpoint=checkpoint)
    market, contract = Market(w3), settlement(w3, args.contract)

    if check_only:  # addresses only: no password is read, no key is decrypted
        address = lambda ks: keystore_address(ks) if ks else None  # noqa: E731
        operator = types.SimpleNamespace(address=args.operator or address(args.operator_keystore))
        seller = buyer = None
        if args.seller_keystore and args.buyer_keystore:
            seller = types.SimpleNamespace(address=address(args.seller_keystore))
            buyer = types.SimpleNamespace(address=address(args.buyer_keystore))
    else:
        for flag in ("operator_keystore", "operator_password_file", "seller_keystore", "seller_password_file",
                     "buyer_keystore", "buyer_password_file"):
            if not getattr(args, flag):
                raise SystemExit(f"STOP --{flag.replace('_', '-')} is required for --live")
        operator = load_keystore(args.operator_keystore, args.operator_password_file)
        seller = load_keystore(args.seller_keystore, args.seller_password_file)
        buyer = load_keystore(args.buyer_keystore, args.buyer_password_file)
        if len({operator.address, seller.address, buyer.address}) != 3:
            raise SystemExit("STOP operator, seller and buyer must be three different wallets")
    if not operator.address:
        raise SystemExit("STOP operator address unknown (give --operator or --operator-keystore)")

    result["deployment"] = verify_deployment(w3, contract, expected_hash=args.code_hash, admin=args.admin,
                                             fee_recipient=args.fee_recipient, operator=operator.address,
                                             skip_build_compare=args.skip_build_compare)
    head = w3.eth.get_block("latest")
    price = chain.gas_price()
    cap = int(Decimal(args.gas_price_cap_gwei) * GWEI) if args.gas_price_cap_gwei else price * 1002 // 1000
    budget = int(Decimal(args.budget_hsk) * WHSK_UNIT)
    oracle = gas_oracle(w3)
    l1_upper = oracle.functions.getL1FeeUpperBound(4096).call() + oracle.functions.getOperatorFee(args.gas_limit).call()
    worst = args.gas_limit * cap + l1_upper
    trade = Trade(market, size, args.fee_cap)
    op_balance = w3.eth.get_balance(operator.address)
    result.update(block=head.number, baseFeeGwei=str(Decimal(head.baseFeePerGas) / GWEI),
                  gasPriceGwei=str(Decimal(price) / GWEI), gasPriceCapGwei=str(Decimal(cap) / GWEI),
                  operator=operator.address, operatorHSK=hsk(op_balance), trade=trade.describe(),
                  gasBudget=dict(gasLimit=args.gas_limit, worstCaseHSK=hsk(worst), budgetHSK=args.budget_hsk),
                  rpcLatency=rpc_latency(w3))
    if result["rpcLatency"]["staleSnapshotRisk"] != "LOW":
        log(f"WARNING rpc latency {result['rpcLatency']}: prepare() may keep failing with STALE_SNAPSHOT")
    # Run-2 stop rule (pre-registration amendment after run 1): staleSnapshotRisk above times eth_blockNumber
    # and is kept for comparison only; this probe replays the calls that actually gate prepare().
    result["preparePathProbe"] = prepare_path_probe(w3, market, worst, args.gas_limit)
    problems = []
    probe = result["preparePathProbe"]
    if not probe["ok"]:
        problems.append(f"PREPARE_PATH_TOO_SLOW window {probe['worstWindowSeconds']} s (limit "
                        f"{probe['windowLimitSeconds']}), lag {probe['worstLagBlocks']} blocks "
                        f"(limit {probe['lagLimitBlocks']})")
    if not args.code_hash:
        problems.append(f"CODE_HASH_NOT_PINNED: check the deployment, then pass --code-hash {result['deployment']['codeHash']}")
    if head.baseFeePerGas > int(Decimal(args.max_base_fee_gwei) * GWEI):
        problems.append(f"BASE_FEE_TOO_HIGH {Decimal(head.baseFeePerGas) / GWEI} gwei > {args.max_base_fee_gwei}")
    if price > cap:
        problems.append("GAS_PRICE_ABOVE_CAP")
    if worst > budget:
        problems.append(f"GAS_BUDGET_EXCEEDED worst case {hsk(worst)} HSK > budget {args.budget_hsk} HSK")
    if op_balance < worst:
        problems.append(f"OPERATOR_BALANCE operator holds {hsk(op_balance)} HSK, needs {hsk(worst)} HSK")

    # What each wallet must receive (e.g. from Account 3) before --live, at the current gas price.
    needs = dict(operator=dict(address=operator.address, holdsHSK=hsk(op_balance),
                               needsHSK=hsk(max(0, worst + SWEEP_GAS * price - op_balance))))
    if seller is not None:
        sb, bb = market.balances(seller.address), market.balances(buyer.address)
        short = bb["USDT"] < trade.buyer_usdt
        swap_in = buyer_swap_input(market, trade, bb["USDT"])[1] if short and args.buyer_funding == "swap" else 0
        needs.update(
            seller=dict(address=seller.address, holds={k: str(v) for k, v in sb.items()},
                        needsHSK=hsk(max(0, trade.size - sb["WHSK"] + SELLER_GAS * price - sb["HSK"]))),
            buyer=dict(address=buyer.address, holds={k: str(v) for k, v in bb.items()},
                       needsUSDT=usdt(max(0, trade.buyer_usdt - bb["USDT"])),
                       needsHSK=hsk(max(0, swap_in + BUYER_GAS * price - bb["HSK"]))),
        )
        if short and args.buyer_funding == "none":
            problems.append(f"BUYER_USDT buyer holds {usdt(bb['USDT'])} USDT, needs {usdt(trade.buyer_usdt)}")
    needs["totalToSendHSK"] = hsk(sum(int(Decimal(v["needsHSK"]) * WHSK_UNIT) for v in needs.values()))
    result["wallets"] = needs
    result["problems"] = problems
    if check_only:
        result["finishedAt"] = datetime.now(timezone.utc).isoformat()
        checkpoint()
        log("check only: nothing was sent")
        return result
    if problems:
        checkpoint()
        raise SystemExit("STOP " + "; ".join(problems))

    log(f"LIVE on 177: contract {contract.address}, operator {operator.address}, size {args.size} WHSK")
    if args.fund_from_operator:
        top_up = {role: int(Decimal(needs[role]["needsHSK"]) * WHSK_UNIT) for role in ("seller", "buyer")}
        if sum(top_up.values()) > int(Decimal(args.max_funding_hsk) * WHSK_UNIT):
            raise SystemExit(f"STOP FUNDING_LIMIT: {hsk(sum(top_up.values()))} HSK > --max-funding-hsk")
        if op_balance - sum(top_up.values()) < worst:
            raise SystemExit("STOP OPERATOR_BALANCE after funding the traders")
        for role, who in (("seller", seller), ("buyer", buyer)):
            if top_up[role] > 0:
                chain.send(operator, f"operator sends {hsk(top_up[role])} HSK to the {role}", to=who.address,
                           value=top_up[role], gas=21_000)
    setup_seller(chain, market, contract, seller, trade)
    result["buyerFunding"] = setup_buyer(chain, market, contract, buyer, trade, args.buyer_funding)
    trade.sell_quote, trade.buy_quote = market.quote(True, size), market.quote(False, size)
    auth = sign_authorization(w3, contract, trade, seller, buyer, operator.address, gas_limit=args.gas_limit,
                              cap=cap, budget=budget, expected_hash=args.code_hash.lower())
    prepared = prepare_route(w3, contract, auth, attempts=args.prepare_attempts, live=True,
                             accept_operator_loss=args.accept_operator_loss)
    result["prepare"] = dict(ok=prepared["ok"], attempts=prepared["attempts"],
                             snapshotLagBlocks=SNAPSHOT_LAG_BLOCKS,
                             quoteWindowSeconds=os.environ.get("HSK_QUOTE_WINDOW_SECONDS", "1.5 (default)"))
    for key in ("refusedWithoutOperatorLossFlag", "operatorLossFlag"):
        if key in prepared:
            result["prepare"][key] = prepared[key]
    if not prepared["ok"]:
        result["prepare"].update(error=prepared["error"], comparison=prepared["comparison"])
        checkpoint()
        raise SystemExit("STOP PREPARE_REFUSED " + prepared["error"])
    est = int(prepared["comparison"]["operatorCost"]["estimateWei"])
    if est > budget or w3.eth.get_balance(operator.address) < args.gas_limit * cap:
        checkpoint()
        raise SystemExit("STOP GAS_BUDGET_OR_BALANCE before the settlement")
    result["prepare"].update(route=prepared["comparison"]["selected"]["kind"], gasEstimate=prepared["estimate"],
                             operatorCost=prepared["comparison"]["operatorCost"])
    people = {"seller": seller.address, "buyer": buyer.address, "feeRecipient": args.fee_recipient,
              "operator": operator.address}
    settle(chain, market, contract, operator, prepared, auth, trade, people, head.baseFeePerGas, result)
    checkpoint()
    if args.sweep_to and result.get("receiptStatus") == 1:
        wallets = [("seller", seller), ("buyer", buyer)] + ([("operator", operator)] if args.sweep_operator else [])
        sweep(chain, market, wallets, Web3.to_checksum_address(args.sweep_to))
        result["sweptTo"] = args.sweep_to
    result["finishedAt"] = datetime.now(timezone.utc).isoformat()
    checkpoint()
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true", help="send real transactions on mainnet 177 (needs approval)")
    mode.add_argument("--check", action="store_true", help="read-only checks of a deployed contract and wallets")
    mode.add_argument("--new-keystore", type=Path, metavar="PATH", help="create one disposable encrypted wallet")
    p.add_argument("--password-file", type=Path, help="with --new-keystore: password file (created if missing)")
    p.add_argument("--rpc", default=DEFAULT_RPC)
    p.add_argument("--out", type=Path)
    p.add_argument("--admin", default=TEAM_ADMIN)
    p.add_argument("--fee-recipient", default=TEAM_ADMIN)
    p.add_argument("--operator", help="rehearsal: operator address (default Anvil account 1); check: address")
    p.add_argument("--fee-cap", type=int, default=DEFAULT_FEE_CAP, help="micro-USDT per order (maxServiceFee, maxCost)")
    p.add_argument("--gas-limit", type=int, default=DEFAULT_GAS_LIMIT)
    p.add_argument("--gas-price-cap-gwei", help="default: current gas price + 0.2%%")
    p.add_argument("--budget-hsk", default=DEFAULT_BUDGET_HSK, help="operator gas budget for the settlement")
    p.add_argument("--buyer-funding", choices=("swap", "storage", "none"), default="swap",
                   help="how the buyer gets USDT (storage: fork only)")
    p.add_argument("--sweep-to", help="after settling, send the traders' WHSK (unwrapped), USDT and HSK here")
    p.add_argument("--sweep-operator", action="store_true", help="live: also return the operator's leftover HSK")
    p.add_argument("--accept-operator-loss", action="store_true",
                   help="settle even if the fee cannot cover the operator's gas (the operator pays it, fee 0); "
                        "used only when the backend refuses for operator economics alone")
    p.add_argument("--funder-hsk", help="rehearsal: one fresh 'Account 3' with this much HSK funds the operator, "
                                        "seller and buyer by real transfers, and everything is swept back to it")
    # rehearsal
    p.add_argument("--sizes", default="100,1000", help="rehearsal: WHSK sizes")
    p.add_argument("--fork-block", type=int)
    p.add_argument("--find-min", action="store_true", help="rehearsal: binary-search the smallest accepted size")
    p.add_argument("--min-step", default="1", help="rehearsal: precision of --find-min in WHSK")
    p.add_argument("--failure-drills", action="store_true", help="rehearsal: QuoteChanged, missing approval, short USDT")
    # live / check
    p.add_argument("--contract")
    p.add_argument("--code-hash", help="keccak256 of the deployed runtime code (from the deployment record)")
    p.add_argument("--skip-build-compare", action="store_true")
    p.add_argument("--size", default="1000", help="live: WHSK size")
    p.add_argument("--max-size", default="2000")
    p.add_argument("--max-base-fee-gwei", default="600")
    p.add_argument("--prepare-attempts", type=int, default=20)
    p.add_argument("--snapshot-lag-blocks", type=int, default=0,
                   help="live: accept a quote block up to N blocks behind the head at preflight (default 0 = "
                        "backend rule). settleQuoted still reverts QuoteChanged if a benchmark moved.")
    p.add_argument("--quote-window-seconds", type=float,
                   help="live: sets HSK_QUOTE_WINDOW_SECONDS for a slow RPC (backend default 1.5)")
    p.add_argument("--operator-keystore", type=Path)
    p.add_argument("--operator-password-file", type=Path)
    p.add_argument("--seller-keystore", type=Path)
    p.add_argument("--seller-password-file", type=Path)
    p.add_argument("--buyer-keystore", type=Path)
    p.add_argument("--buyer-password-file", type=Path)
    p.add_argument("--fund-from-operator", action="store_true", help="live: operator tops up the traders' HSK")
    p.add_argument("--max-funding-hsk", default="2200", help="live: ceiling for --fund-from-operator")
    args = p.parse_args()
    global SNAPSHOT_LAG_BLOCKS
    if not 0 <= args.snapshot_lag_blocks <= 5:
        raise SystemExit("--snapshot-lag-blocks must be between 0 and 5")
    SNAPSHOT_LAG_BLOCKS = args.snapshot_lag_blocks
    if args.quote_window_seconds is not None:
        if not 0 < args.quote_window_seconds <= 10:
            raise SystemExit("--quote-window-seconds must be in (0, 10]")
        os.environ["HSK_QUOTE_WINDOW_SECONDS"] = str(args.quote_window_seconds)
    args.admin, args.fee_recipient = Web3.to_checksum_address(args.admin), Web3.to_checksum_address(args.fee_recipient)

    if args.new_keystore:
        if not args.password_file:
            raise SystemExit("--password-file is required")
        new_keystore(args.new_keystore, args.password_file)
        return
    if args.live or args.check:
        if args.buyer_funding == "storage":
            raise SystemExit("--buyer-funding storage is fork only")
        result = run_live(args, check_only=args.check)
    else:
        result = run_rehearsal(args)
        out = args.out or ROOT / "reports/dual-market" / (
            "mainnet-settlement-rehearsal-" + datetime.now(timezone.utc).strftime("%Y%m%d") + ".json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
        log(f"wrote {out}")
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
