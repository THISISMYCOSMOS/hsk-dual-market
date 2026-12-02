"""The institution's EIP-712 settlement mandate: built from its signed order, never from the operator."""

import time
from types import SimpleNamespace

import pytest
from eth_account import Account

from backend.app.institutional.demo import DemoMarket, PEERS, SELL_FLOOR, intent
from backend.app.institutional.private import commitment, seal, signed
from backend.app.institutional.relay import DemoRelay
from backend.app.institutional.settlement import (
    HSKTestnetAdapter,
    build_mandate,
    mandate_message,
    sign_mandate,
)

ASSET = "0x" + "a1" * 20
CASH = "0x" + "c2" * 20
CONTRACT = "0x" + "d3" * 20


def routed():
    now = int(time.time())
    owner = Account.create()
    market = DemoMarket(owner.address, "direct", now)
    order = intent(
        market.book.scope, "A", "Sell", 10000, SELL_FLOOR, now + 300,
        peers=list(PEERS), routes=["Institution", "Market Maker"],
    )
    market.route(seal(signed(order, owner), market.book.descriptor()["publicKey"]), now)
    return market, owner, order


def adapter():
    stub = SimpleNamespace(
        address=CONTRACT,
        functions=SimpleNamespace(
            asset=lambda: SimpleNamespace(call=lambda: ASSET),
            cashToken=lambda: SimpleNamespace(call=lambda: CASH),
        ),
    )
    built = object.__new__(HSKTestnetAdapter)
    built.contract, built.chain, built.w3 = stub, 133, None
    return built


def test_mandate_carries_only_the_signed_order_terms():
    market, owner, order = routed()
    addresses = {p: k.address for p, k in market.keys.items()}
    mandate = build_mandate(order, owner.address, ASSET, CASH, addresses)
    assert mandate["intent"] == commitment(order) and mandate["institution"] == owner.address
    assert (mandate["qty"], mandate["limitPrice"], mandate["expiry"]) == (order.qty, order.price, order.expiry)
    assert mandate["buysAsset"] is False and mandate["counterparties"] == [addresses[p] for p in sorted(PEERS)]
    signature = sign_mandate(owner, 133, CONTRACT, mandate)
    assert Account.recover_message(mandate_message(133, CONTRACT, mandate), signature=signature) == owner.address
    # The signature is bound to the chain and contract.
    assert Account.recover_message(mandate_message(134, CONTRACT, mandate), signature=signature) != owner.address


def test_adapter_rejects_an_operator_changed_mandate_or_signer():
    market, owner, order = routed()
    addresses = {p: k.address for p, k in market.keys.items()}
    mandate = build_mandate(order, owner.address, ASSET, CASH, addresses)
    good = sign_mandate(owner, 133, CONTRACT, mandate)
    call = adapter().__class__.accept
    lowered = mandate | {"limitPrice": mandate["limitPrice"] - 1}
    with pytest.raises(ValueError, match="MANDATE_MISMATCH"):
        call(adapter(), market.last_plan, order, lowered, good, market.keys)
    operator = Account.create()
    forged = sign_mandate(operator, 133, CONTRACT, mandate)
    with pytest.raises(ValueError, match="INSTITUTION_AUTHORIZATION_REQUIRED"):
        call(adapter(), market.last_plan, order, mandate, forged, market.keys)
    with pytest.raises(ValueError, match="INSTITUTION_AUTHORIZATION_REQUIRED"):
        call(adapter(), market.last_plan, order, mandate, b"\0" * 65, market.keys)


def test_relay_start_needs_the_institution_signature():
    relay = DemoRelay("Local EVM", lambda *a: {"status": "Confirmed"}, lambda side: None, ["Sell"])
    delivery = relay.authorize(relay.code, "t")
    taker = SimpleNamespace(side="Sell", qty=10000, asset="USD", quoteCurrency="HKD")
    with pytest.raises(ValueError, match="ONE_SHOT_SCOPE"):
        delivery.start(taker, None, {}, {}, {"institution": "0x0", "signature": None})
    assert "Sell" in relay.available_sides and not relay.jobs
