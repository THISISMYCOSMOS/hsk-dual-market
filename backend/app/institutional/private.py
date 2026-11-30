"""Single-process simulated enclave. Only sealed envelopes are retained in the book."""

import json
import secrets
from typing import Literal
from eth_account import Account
from eth_account.messages import encode_defunct
from eth_utils import keccak
from nacl.public import PrivateKey, PublicKey, SealedBox
from pydantic import BaseModel, ConfigDict, Field, model_validator

Peer = Literal["A", "B", "C", "D", "E"]
Route = Literal["Institution", "Market Maker"]


class Intent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    delivery: Literal["Mock", "HSK Testnet", "Local EVM"] = "Mock"
    timing: Literal["LIMIT"] | None = None
    scope: str
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    asset: Literal["USD", "WHSK", "WETH", "WBTC", "X"]
    quoteCurrency: Literal["USD", "HKD"]
    side: Literal["Buy", "Sell"]
    maker: Peer
    qty: int = Field(gt=0, le=10**7)
    price: int = Field(gt=0, le=10**10)  # micro-fiat per asset lot
    expiry: int = Field(gt=0, lt=2**53)
    peers: list[Peer] = Field(min_length=1, max_length=4)
    routes: list[Route] = Field(min_length=1, max_length=2)
    rfq: list[Peer] = Field(max_length=2)
    nonce: str = Field(pattern=r"^[a-f0-9]{32}$")
    salt: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def permissions(self):
        if (
            self.asset == self.quoteCurrency
            or len(set(self.peers)) != len(self.peers)
            or self.maker in self.peers
            or len(set(self.rfq)) != len(self.rfq)
            or not set(self.rfq) <= set(self.peers)
        ):
            raise ValueError("INVALID_PERMISSION")
        return self


def commitment(order):
    # All schema strings are ASCII. Canonical compact JSON, sorted keys and set-valued lists.
    data = order.model_dump(exclude_none=True)
    for key in ("peers", "routes", "rfq"):
        data[key] = sorted(set(data[key]))
    raw = json.dumps(data, separators=(",", ":"), sort_keys=True).encode()
    return keccak(b"HSK Private FX Intent v2\0" + raw)


def signed(order, signer):
    digest = commitment(order)
    signature = signer.sign_message(encode_defunct(primitive=digest)).signature
    return dict(
        order=order.model_dump(), commitment=digest.hex(), signature=signature.hex()
    )


def seal(payload, public_key):
    return SealedBox(PublicKey(bytes.fromhex(public_key))).encrypt(
        json.dumps(payload).encode()
    )


class SimulatedTEE:
    def __init__(self, signers):
        self.key = PrivateKey.generate()
        self.scope = secrets.token_hex(16)
        self.signers = dict(signers)
        self.sealed = {}
        self.nonces = set()
        self.remaining = {}
        # Optional EIP-712 settlement mandate signature, sealed together with the order.
        self.authorizations = {}

    def descriptor(self, require_attestation=False):
        if require_attestation:
            raise ValueError("REMOTE_ATTESTATION_UNAVAILABLE")
        return dict(
            mode="Simulated TEE",
            attested=False,
            scope=self.scope,
            publicKey=bytes(self.key.public_key).hex(),
        )

    def open(self, envelope, now):
        try:
            payload = json.loads(SealedBox(self.key).decrypt(envelope))
            order = Intent.model_validate(payload["order"])
            digest = commitment(order)
            signer = Account.recover_message(
                encode_defunct(primitive=digest), signature=payload["signature"]
            )
            valid = (
                secrets.compare_digest(digest.hex(), payload["commitment"])
                and signer == self.signers.get(order.maker)
                and order.scope == self.scope
                and order.expiry > now
            )
            if not valid:
                raise ValueError()
            authorization = payload.get("settlementAuthorization")
            if authorization is not None:
                if not isinstance(authorization, str) or len(authorization) > 140:
                    raise ValueError()
                self.authorizations[order.id] = authorization
            return order
        except Exception:
            raise ValueError("PRIVATE_ORDER_REJECTED") from None

    def register(self, envelope, now):
        order = self.open(envelope, now)
        key = (order.maker, order.nonce)
        if key in self.nonces or order.id in self.sealed:
            raise ValueError("DUPLICATE_ORDER")
        self.sealed[order.id] = envelope
        self.nonces.add(key)
        self.remaining[order.id] = order.qty
        return order.id

    def offers(self, now):
        for id_, envelope in self.sealed.items():
            if not self.remaining[id_]:
                continue
            try:
                yield self.open(envelope, now)
            except ValueError:
                continue
