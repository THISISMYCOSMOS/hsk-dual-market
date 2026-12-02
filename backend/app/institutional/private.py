"""Single-process demo order book. Only sealed envelopes are retained in the book."""

import json
import secrets
from typing import Literal
from eth_account import Account
from eth_account.messages import encode_defunct
from eth_utils import keccak
from nacl.public import PrivateKey, PublicKey, SealedBox
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .markets import ASSETS, OFFICIAL_LIMIT_PAIRS

Peer = Literal["A", "B", "C", "D", "E"]
Route = Literal["Institution", "Market Maker"]
STANDARD_INTENT_MAX_LOTS = 10_000_000


class Intent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    delivery: Literal["Mock", "HSK Testnet", "Local EVM"] = "Mock"
    timing: Literal["LIMIT"] | None = None
    scope: str
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    asset: Literal["USD", "WHSK", "WETH", "WBTC", "BTC", "ETH", "HSK"]
    quoteCurrency: Literal["USD", "HKD"]
    side: Literal["Buy", "Sell"]
    maker: Peer
    qty: int = Field(gt=0, lt=2**53)
    price: int = Field(gt=0, lt=2**53)  # integer quote units per asset lot at the pair's price scale
    expiry: int = Field(gt=0, lt=2**53)
    peers: list[Peer] = Field(min_length=1, max_length=4)
    routes: list[Route] = Field(min_length=1, max_length=2)
    nonce: str = Field(pattern=r"^[a-f0-9]{32}$")
    salt: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def permissions(self):
        if (
            self.asset == self.quoteCurrency
            or len(set(self.peers)) != len(self.peers)
            or self.maker in self.peers
        ):
            raise ValueError("INVALID_PERMISSION")
        rules = OFFICIAL_LIMIT_PAIRS.get((self.asset, self.quoteCurrency))
        if rules:
            if self.timing != "LIMIT" or self.delivery != "Mock":
                raise ValueError("OFFICIAL_LIMIT_ORDER_REQUIRED")
        else:
            if self.asset not in ASSETS:
                raise ValueError("UNSUPPORTED_PAIR")
            if self.price > 10**10:
                raise ValueError("PRICE_OUT_OF_RANGE")
        if self.qty > max(STANDARD_INTENT_MAX_LOTS, rules.max_lots if rules else 0):
            raise ValueError("QUANTITY_OUT_OF_RANGE")
        return self


def commitment(order):
    # All schema strings are ASCII. Canonical compact JSON, sorted keys and set-valued lists.
    data = order.model_dump(exclude_none=True)
    for key in ("peers", "routes"):
        data[key] = sorted(set(data[key]))
    raw = json.dumps(data, separators=(",", ":"), sort_keys=True).encode()
    return keccak(b"HSK Private FX Intent v3\0" + raw)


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


class PrivateOrderBook:
    intent_model = Intent

    def __init__(self, signers):
        self.key = PrivateKey.generate()
        self.restore_v2 = False
        self.scope = secrets.token_hex(16)
        self.signers = dict(signers)
        self.sealed = {}
        self.nonces = set()
        self.remaining = {}
        # Optional EIP-712 settlement mandate signature, sealed together with the order.
        self.authorizations = {}

    def descriptor(self):
        return dict(
            mode="Private demo",
            attested=False,
            scope=self.scope,
            publicKey=bytes(self.key.public_key).hex(),
        )

    def open(self, envelope, now):
        try:
            payload = json.loads(SealedBox(self.key).decrypt(envelope))
            fields = dict(payload["order"])
            if self.restore_v2 and "rfq" in fields:
                # v2 writers canonicalized all three permission lists before signing.
                for key in ("peers", "routes", "rfq"):
                    fields[key] = sorted(set(fields[key]))
                raw = json.dumps({k: v for k, v in fields.items() if v is not None}, separators=(",", ":"), sort_keys=True).encode()
                digest = keccak(b"HSK Private FX Intent v2\0" + raw)
                del fields["rfq"]
                order = self.intent_model.model_validate(fields)
            else:
                order = self.intent_model.model_validate(fields)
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
