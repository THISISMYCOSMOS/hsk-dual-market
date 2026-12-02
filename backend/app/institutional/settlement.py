"""Final-fill adapter. Market discovery and unselected quotes stay off-chain."""

from .deployment import checkpoint
from .routing import venue
from eth_account.messages import encode_defunct
from web3 import Web3, IPCProvider
from web3.exceptions import TransactionNotFound


class HSKTestnetAdapter:
    def __init__(self, w3, contract, expected_code_hash, *, local_test=False):
        chain = w3.eth.chain_id
        local = (
            local_test
            and chain == 31337
            and isinstance(w3.provider, IPCProvider)
            and "anvil" in w3.client_version.lower()
        )
        if not (chain == 133 or local):
            raise ValueError("TESTNET_REQUIRED")
        code = w3.eth.get_code(contract.address)
        if not code or Web3.keccak(code) != expected_code_hash:
            raise ValueError("DEPLOYMENT_MISMATCH")
        self.w3, self.contract, self.chain = w3, contract, chain

    def accept(self, plan, taker, wallets):
        buy = taker.side == "Buy"
        limit = taker.qty * taker.price
        if (
            taker.side not in ("Buy", "Sell")
            or sum(l.qty for l in plan.legs) != taker.qty
            or (plan.net > limit if buy else plan.net < limit)
        ):
            raise ValueError("UNAPPROVED_PLAN")
        if (
            plan.gross != sum(l.cash for l in plan.legs)
            or plan.costs < 0
            or plan.net != (plan.gross + plan.costs if buy else plan.gross - plan.costs)
            or any(
                l.peer not in taker.peers or venue(l.peer) not in taker.routes
                for l in plan.legs
            )
        ):
            raise ValueError("UNAPPROVED_COUNTERPARTY")
        ordered = [wallets[taker.maker], *[wallets[l.peer] for l in plan.legs]]
        # Test tokens represent asset lots and micro-units of the selected currency. Bank balances are outside this adapter.
        # Scope-bound salted ID prevents a second settlement of the same accepted terms.
        nonce = Web3.keccak(text=taker.scope + taker.id)
        batch = (
            nonce,
            taker.expiry,
            ordered[0].address,
            buy,
            [
                (w.address, l.qty, l.cash)
                for w, l in zip(ordered[1:], plan.legs, strict=True)
            ],
        )
        digest = self.contract.functions.digest(batch).call()
        sigs = [
            w.sign_message(encode_defunct(primitive=digest)).signature for w in ordered
        ]
        return self.contract.functions.settle(batch, sigs), digest

    def submit(self, call, signer, max_gas, max_price, persist):
        if self.w3.eth.chain_id != self.chain or self.w3.eth.gas_price > max_price:
            raise ValueError("NETWORK_OR_GAS_LIMIT")
        tx = {"from": signer.address, "gasPrice": self.w3.eth.gas_price}
        call.call(tx)
        estimate = call.estimate_gas(tx)
        if estimate > max_gas or tx["gasPrice"] > max_price:
            raise ValueError("GAS_LIMIT")
        built = call.build_transaction(
            dict(
                tx,
                gas=max_gas,
                chainId=self.chain,
                nonce=self.w3.eth.get_transaction_count(signer.address, "pending"),
            )
        )
        raw = signer.sign_transaction(built)
        expected = Web3.to_hex(raw.hash)
        # Durable hash and signed bytes before submission; a timeout never triggers a second send,
        # and recovery may only resend these identical bytes (same nonce).
        persist(expected, raw=raw.raw_transaction.hex(), nonce=built["nonce"], sender=signer.address)
        checkpoint(self.w3, "settlement-journaled")
        self.w3.eth.send_raw_transaction(raw.raw_transaction)
        checkpoint(self.w3, "settlement-broadcast")
        return expected

    def status(self, tx_hash, expected_digest):
        try:
            receipt = self.w3.eth.get_transaction_receipt(tx_hash)
        except TransactionNotFound:
            return {"status": "Submitting", "txHash": tx_hash}
        if self.w3.eth.get_block(receipt.blockNumber).hash != receipt.blockHash:
            return {"status": "Submitting", "txHash": tx_hash}
        from web3.logs import DISCARD

        events = self.contract.events.Settled().process_receipt(receipt, errors=DISCARD)
        ok = (
            receipt.status == 1
            and receipt.to == self.contract.address
            and any(
                e.address == self.contract.address and e.args.digest == expected_digest
                for e in events
            )
        )
        l1 = receipt.get("l1Fee")
        l2 = receipt.gasUsed * receipt.effectiveGasPrice
        return dict(
            status="Confirmed" if ok else "Failed",
            txHash=tx_hash,
            block=receipt.blockNumber,
            gasUsed=receipt.gasUsed,
            l2FeeWei=str(l2),
            l1FeeWei=str(int(l1, 16) if isinstance(l1, str) else l1)
            if l1 is not None
            else None,
        )
