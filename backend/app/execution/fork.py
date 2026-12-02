"""Internal-only execution on a local Anvil IPC fork. Separate signed policy and settlement order."""

import copy
from sqlalchemy import select
from web3 import Web3, IPCProvider
from web3.exceptions import ContractLogicError, TimeExhausted, TransactionNotFound, Web3Exception, Web3RPCError
from ..models import tables as db
from ..orderbook.signatures import recover
from ..trace import emit, optional_trace
from .settlement import Prepared, abi_order, build, chain_message, preflight, project, reconcile, has_settlement_allowance


class ForkExecution:
    def __init__(
        self, w3, contract, signer, journal, *, gas_limit, fee_cap_wei, l1_upper_wei, budget_wei, cancel_timeout=30
    ):
        if (
            not isinstance(w3.provider, IPCProvider)
            or w3.eth.chain_id != 31337
            or "anvil" not in w3.client_version.lower()
            or contract.functions.operator().call() != signer.address
        ):
            raise ValueError("LOCAL_FORK_REQUIRED")
        self.w3, self.contract, self.signer, self.journal = w3, contract, signer, journal
        self.cancel_timeout = cancel_timeout
        self.budgets = dict(
            gas_limit=gas_limit, fee_cap_wei=fee_cap_wei, l1_upper_wei=l1_upper_wei, budget_wei=budget_wei
        )

    def existing_approvals(self, entries, block):
        reused = set()
        for entry in entries:
            try:
                approved = has_settlement_allowance(self.w3, self.contract, entry.order, entry.remaining, block)
            except (OSError, Web3Exception, ValueError):
                continue
            if approved:
                reused.add(entry.id)
        return reused

    def typed(self, order):
        # Full policy and this exact derived transaction authority are both shown to the signer.
        body = project(
            order,
            recipient=order.maker,
            operator=self.signer.address,
            valid_after=0,
            max_service_fee=min(int(order.maxCost),int(order.maxServiceFee)) if order.maxServiceFee is not None else int(order.maxCost),
        )
        return chain_message(self.contract, 31337, body)

    def authorization(self, order, signature):
        if not signature:
            raise ValueError("SETTLEMENT_SIGNATURE_REQUIRED")
        msg = self.typed(order)
        digest = recover(msg, signature, order.maker)
        return dict(digest=digest, body=msg["message"], signature=signature)

    def begin_cancel(self, row):
        """Chain reads only (the caller holds no SQLite lock): validate the settlement order, then
        sign the executor's cancel transaction (cancelAsExecutor renounces the stored settlement
        order; no settlement path can use the user's signature afterwards). Returns the record
        {txHash, nonce, raw} that the caller persists before anything is broadcast;
        `advance_cancel` sends and resolves it."""
        body = row["settlement"]["body"]
        if body["allowedExecutor"] != self.signer.address:
            raise ValueError("NOT_ORDER_EXECUTOR")
        digest = bytes.fromhex(row["settlement"]["digest"][2:])
        if self.contract.functions.orderHash(abi_order(self.contract, body)).call() != digest:
            raise ValueError("ORDER_DIGEST_MISMATCH")
        if self.contract.functions.isOrderCancelled(digest).call():
            return dict(txHash="ALREADY_CANCELLED")
        tx = self.contract.functions.cancelAsExecutor(abi_order(self.contract, body)).build_transaction(
            {
                "from": self.signer.address,
                "nonce": self.w3.eth.get_transaction_count(self.signer.address, "pending"),
                "gas": 150_000,
                "gasPrice": self.budgets["fee_cap_wei"],
                "chainId": self.w3.eth.chain_id,
            }
        )
        signed = self.signer.sign_transaction(tx)
        return dict(
            txHash=Web3.to_hex(signed.hash), nonce=tx["nonce"], raw=Web3.to_hex(signed.raw_transaction)
        )

    def advance_cancel(self, row, *, wait, send=True, on_sent=None):
        """Drive the recorded cancel of an order. Returns (outcome, txHash of the record the
        outcome is about) or None while unresolved or the chain is unreadable (retried next poll).
        Outcomes: CANCELLED (the order is cancelled on-chain, whatever the receipt status),
        FAILED (the cancel reverted, or its nonce was taken by another transaction: it can never
        land) and REJECTED (the node refused the raw transaction). `on_sent(txHash)` runs once the
        node holds the transaction; with send=False nothing is broadcast. With wait the receipt
        wait runs here, so the caller must hold no write transaction."""
        proof = row["settlement"]
        record, digest = proof["cancel"], bytes.fromhex(proof["digest"][2:])
        tx_hash = record["txHash"]
        try:
            if self.onchain_cancelled(digest):
                outcome = "CANCELLED"
            elif tx_hash == "ALREADY_CANCELLED":
                outcome = "FAILED"
            else:
                status = self.cancel_status(record, wait, send, on_sent)
                if status is None:
                    return None
                if status == "REJECTED":
                    return status, tx_hash
                outcome = "CANCELLED" if self.onchain_cancelled(digest) else "FAILED"
        except (OSError, TimeoutError, Web3Exception):
            return None
        if outcome == "CANCELLED":
            with optional_trace("FORK_SIMULATION", row["digest"]):
                emit("ORDER_CANCELLED_ONCHAIN", tx_hash=tx_hash, settlement_digest=proof["digest"])
        return outcome, tx_hash

    def onchain_cancelled(self, digest):
        try:
            return bool(self.contract.functions.isOrderCancelled(digest).call())
        except ContractLogicError:
            return False

    def cancel_status(self, record, wait, send, on_sent):
        """Receipt status of the recorded cancel; None while unresolved; REJECTED when the node
        refuses the raw bytes. A transaction no node knows yet (first broadcast, or dropped) is
        sent from the recorded raw bytes. A nonce spent by another transaction counts as status 0:
        the recorded cancel can never mine."""
        eth, tx_hash = self.w3.eth, record["txHash"]
        receipt = self.receipt(tx_hash)
        if receipt is None:
            try:
                eth.get_transaction(tx_hash)
            except TransactionNotFound:
                if eth.get_transaction_count(self.signer.address, "latest") > record["nonce"]:
                    return 0
                if not send:
                    return None
                try:
                    eth.send_raw_transaction(record["raw"])
                except (Web3RPCError, ValueError):
                    return "REJECTED"
            if on_sent:
                on_sent(tx_hash)
            try:
                receipt = (
                    eth.wait_for_transaction_receipt(tx_hash, timeout=self.cancel_timeout)
                    if wait
                    else self.receipt(tx_hash)
                )
            except TimeExhausted:
                return None
        return None if receipt is None else receipt.status

    def receipt(self, tx_hash):
        try:
            return self.w3.eth.get_transaction_receipt(tx_hash)
        except TransactionNotFound:
            return None

    def prepare(self, store, conn, entry, result, qid, now, *, preview=False):
        # A cancel the node holds (accepted, nonce unspent) owns the operator nonce: no settlement
        # is planned meanwhile. A rejected or unsent cancel does not.
        if store.holds_nonce(conn):
            raise ValueError("OPERATOR_NONCE_PENDING")
        selected = copy.deepcopy(result["selected"])
        ids = [entry.id] + [f["orderId"] for f in selected["fills"]]
        mapping, signed = {}, {}
        header = self.w3.eth.get_block("latest")
        deadlines = [header.timestamp + 60]
        for id_ in ids:
            row = store.one(conn, id_)
            proof = row["settlement"]
            if not proof:
                raise ValueError("SETTLEMENT_SIGNATURE_REQUIRED")
            chain_id = proof["digest"]
            body = proof["body"]
            if self.contract.functions.filledAmount(chain_id).call() != int(row["body"]["fixedAmount"]) - int(
                row["remaining"]
            ):
                raise ValueError("CUMULATIVE_FILL_MISMATCH")
            mapping[id_] = chain_id
            signed[chain_id] = body, proof["signature"]
            deadlines.append(int(body["deadline"]))
        for item in selected["fills"] + selected["savings"]:
            item["orderId"] = mapping[item["orderId"]]
        plan = build(
            self.contract,
            31337,
            self.signer.address,
            result | {"selected": selected},
            mapping[entry.id],
            signed,
            min(deadlines),
        )
        with optional_trace("FORK_SIMULATION", entry.id):
            tx, estimate = preflight(self.w3, self.contract, plan, **self.budgets)
            emit("RISK_VALIDATION_COMPLETED", passed=True, gas_estimate=estimate)
        if preview:
            return {"gasEstimate": str(estimate), "blockHash": plan.block_hash, "evidence": "FORK_SIMULATION"}
        plan_view = dict(orderId=entry.id, blockHash=plan.block_hash, candidate=result["selected"])
        pid = conn.execute(db.plans.insert().values(quote_id=qid, plan=plan_view)).inserted_primary_key[0]
        eid = conn.execute(
            db.executions.insert().values(plan_id=pid, status="PENDING_CONFIRMATION")
        ).inserted_primary_key[0]
        conn.execute(
            db.jobs.insert().values(
                execution_id=eid,
                plan_hash=Web3.to_hex(plan.plan_id),
                tx=tx,
                block_hash=plan.block_hash,
                mapping=mapping,
                quantities={k: str(v) for k, v in plan.quantities.items()},
                estimate=str(estimate),
                fallback=bool(plan.arguments[-1]),
            )
        )
        for id_ in ids:
            store.status(conn, id_, "PENDING_CONFIRMATION", reservation=str(pid), lease_until=None)
        store.emit(conn, "PENDING_CONFIRMATION", {"executionId": str(eid), "mode": "FORK"})
        return eid

    def process(self, store):
        with store.write() as conn:
            job = (
                conn.execute(
                    select(db.jobs)
                    .join(db.executions, db.executions.c.id == db.jobs.c.execution_id)
                    .where(db.executions.c.status == "PENDING_CONFIRMATION")
                    .order_by(db.jobs.c.execution_id)
                )
                .mappings()
                .first()
            )
            if not job:
                return False
            eid, tx = job["execution_id"], job["tx"]
            # Decode only persisted internally generated calldata. SQL API never returns the jobs table.
            _, decoded = self.contract.decode_function_input(tx["data"])
            args = next(iter(decoded.values()))
            legs = []
            for leg in args["legs"]:
                body = leg["signedOrder"]["order"]
                legs.append(
                    (
                        (abi_order(self.contract, body), leg["signedOrder"]["signature"]),
                        leg["directWHSK"],
                        leg["directUSDT"],
                        leg["feeUSDT"],
                    )
                )
            plan = Prepared(
                (
                    args["planId"],
                    args["executionDeadline"],
                    legs,
                    args["dexWHSK"],
                    args["dexCashLimit"],
                    args["tryFallback"],
                ),
                {k: tx[k] for k in ("from", "to", "data", "value")},
                bytes.fromhex(job["plan_hash"][2:]),
                {k: int(v) for k, v in job["quantities"].items()},
                job["block_hash"],
            )
            try:
                order_plan = conn.scalar(select(db.plans.c.plan).join(db.executions, db.executions.c.plan_id == db.plans.c.id).where(db.executions.c.id == eid))
                primary_id = order_plan["orderId"]
                with optional_trace("FORK_SIMULATION", primary_id):
                    digest = self.journal.submit_local(self.w3, plan, tx, self.signer)
            except ValueError as exc:
                if str(exc) not in {"STALE_SNAPSHOT", "RETIRED_FALLBACK"}:
                    raise
                self.release(store, conn, job, str(exc), None)
                return True
            receipt = self.journal.lookup(self.w3, digest)
            if receipt is None:
                return False
            common = dict(
                mode="FORK",
                evidence="FORK_SIMULATION",
                transactionHash=digest,
                blockHash=Web3.to_hex(receipt.blockHash),
                gasUnits=str(receipt.gasUsed),
                effectiveGasPriceWei=str(receipt.effectiveGasPrice),
                walletDeltas=[],
            )
            if receipt.status != 1:
                with optional_trace("FORK_SIMULATION", primary_id):
                    emit("TRANSACTION_FAILED", tx_hash=digest, receipt_status=receipt.status)
                self.release(store, conn, job, "TRANSACTION_FAILED", common | {"participants": []})
                self.journal.confirm(digest, "FAILED")
                return True
            actual = reconcile(self.w3, self.contract, plan, receipt)
            participants = []
            for local, chain in job["mapping"].items():
                row = store.one(conn, local)
                remaining = int(row["body"]["fixedAmount"]) - int(actual[chain]["cumulativeWHSK"])
                if not 0 <= remaining == int(row["remaining"]) - plan.quantities[chain]:
                    raise ValueError("RECONCILIATION_MISMATCH")
                store.status(
                    conn, local, "OPEN" if remaining else "FILLED", remaining=str(remaining), reservation=None
                )
                conn.execute(
                    db.fills.insert().values(
                        order_id=local, execution_id=eid, fixed=str(plan.quantities[chain])
                    )
                )
                participants.append(dict(orderId=local, settlementDigest=chain, **actual[chain]))
                conn.execute(
                    db.costs.insert().values(
                        execution_id=eid,
                        payer=local,
                        breakdown={"serviceUSDT": actual[chain]["feeUSDT"], "evidence": "FORK_SIMULATION"},
                    )
                )
            result = common | {"participants": participants}
            conn.execute(
                db.executions.update()
                .where(db.executions.c.id == eid)
                .values(status="FORK_CONFIRMED", receipt=result)
            )
            self.journal.confirm(digest, "CONFIRMED")
            with optional_trace("FORK_SIMULATION", primary_id):
                emit("TRANSACTION_CONFIRMED", tx_hash=digest, block=receipt.blockNumber, gas_used=receipt.gasUsed, net_micro_usdt=order_plan["candidate"]["totalConservativeSavingUSDT"])
            store.emit(
                conn, "TRANSACTION_CONFIRMED", {"executionId": str(eid), "evidence": "FORK_SIMULATION"}
            )
            store.emit(conn, "RECONCILIATION", {"executionId": str(eid)})
            store.emit(conn, "BALANCE_CHANGED", {"executionId": str(eid)}, work=True)
            return True

    def release(self, store, conn, job, reason, receipt):
        plan = conn.scalar(select(db.plans.c.plan).join(db.executions, db.executions.c.plan_id == db.plans.c.id)
                           .where(db.executions.c.id == job["execution_id"]))
        for id_ in job["mapping"]:
            row = store.one(conn, id_)
            status = "UNFILLED" if (row["body"]["timing"] == "IMMEDIATE" or (receipt and plan["orderId"] == id_)) else "OPEN"
            store.status(conn, id_, status, reservation=None)
        conn.execute(
            db.executions.update()
            .where(db.executions.c.id == job["execution_id"])
            .values(status=reason, receipt=receipt)
        )
        store.emit(conn, reason, {"executionId": str(job["execution_id"])})
