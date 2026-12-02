"""Final-fill adapter. Market discovery and unselected quotes stay off-chain.

The institution authorizes settlement with its own key: an EIP-712 mandate over the terms of its
original private order (asset, side, full quantity, limit price, expiry, permitted counterparties).
InstitutionalSettlement enforces those terms on-chain; the operator key only pays gas and relays.
"""

from .deployment import checkpoint
from .private import commitment
from .routing import venue
from eth_account import Account
from eth_account.messages import encode_defunct, encode_typed_data
from web3 import Web3, IPCProvider
from web3.exceptions import TransactionNotFound

MANDATE_FIELDS = [
    {"name": "intent", "type": "bytes32"},
    {"name": "institution", "type": "address"},
    {"name": "asset", "type": "address"},
    {"name": "cashToken", "type": "address"},
    {"name": "buysAsset", "type": "bool"},
    {"name": "qty", "type": "uint256"},
    {"name": "limitPrice", "type": "uint256"},
    {"name": "expiry", "type": "uint64"},
    {"name": "counterparties", "type": "address[]"},
]
MANDATE_TYPE = "Mandate(" + ",".join(f"{f['type']} {f['name']}" for f in MANDATE_FIELDS) + ")"
DOMAIN = {"name": "HSK Institutional Settlement", "version": "1"}


def permitted_peers(taker):
    """Counterparties the signed order permits, in a canonical order shared with the browser."""
    return [p for p in sorted(taker.peers) if venue(p) in taker.routes]


def build_mandate(taker, institution, asset, cash, addresses):
    return dict(
        intent=commitment(taker),
        institution=Web3.to_checksum_address(institution),
        asset=Web3.to_checksum_address(asset),
        cashToken=Web3.to_checksum_address(cash),
        buysAsset=taker.side == "Buy",
        qty=taker.qty,
        limitPrice=taker.price,
        expiry=taker.expiry,
        counterparties=[Web3.to_checksum_address(addresses[p]) for p in permitted_peers(taker)],
    )


def mandate_message(chain_id, contract, mandate):
    return encode_typed_data(
        full_message=dict(
            types=dict(
                EIP712Domain=[
                    {"name": "name", "type": "string"},
                    {"name": "version", "type": "string"},
                    {"name": "chainId", "type": "uint256"},
                    {"name": "verifyingContract", "type": "address"},
                ],
                Mandate=MANDATE_FIELDS,
            ),
            primaryType="Mandate",
            domain=DOMAIN | {"chainId": chain_id, "verifyingContract": contract},
            message=mandate,
        )
    )


def sign_mandate(account, chain_id, contract, mandate):
    return account.sign_message(mandate_message(chain_id, contract, mandate)).signature


def mandate_tuple(m):
    return tuple(m[f["name"]] for f in MANDATE_FIELDS)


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

    def accept(self, plan, taker, mandate, institution_signature, counterparties):
        """Bind the selected fills to the institution's signed mandate.

        `counterparties` holds the server-generated mock keys of B-E; the institution's key is
        never available here, only its signature.
        """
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
        expected = build_mandate(
            taker,
            mandate["institution"],
            self.contract.functions.asset().call(),
            self.contract.functions.cashToken().call(),
            {p: k.address for p, k in counterparties.items()},
        )
        if mandate != expected:
            raise ValueError("MANDATE_MISMATCH")
        try:
            signer = Account.recover_message(
                mandate_message(self.chain, self.contract.address, mandate),
                signature=institution_signature,
            )
        except Exception:
            raise ValueError("INSTITUTION_AUTHORIZATION_REQUIRED") from None
        if signer != mandate["institution"]:
            raise ValueError("INSTITUTION_AUTHORIZATION_REQUIRED")
        # Test tokens represent asset lots and micro-units of the selected currency.
        wallets = [counterparties[l.peer] for l in plan.legs]
        fills = [(w.address, l.qty, l.cash) for w, l in zip(wallets, plan.legs, strict=True)]
        terms = mandate_tuple(mandate)
        digest = self.contract.functions.digest(terms, fills).call()
        sigs = [w.sign_message(encode_defunct(primitive=digest)).signature for w in wallets]
        return (
            self.contract.functions.settle(terms, fills, bytes(institution_signature), sigs),
            digest,
        )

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
