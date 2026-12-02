from types import SimpleNamespace
import pytest
from pydantic import ValidationError
from backend.app.execution import authorized
from backend.app.schemas.orders import PAIRS

WHSK, USDT, POOL, ROUTER, QUOTER, OPERATOR = ['0x' + c * 40 for c in '123456']
HASH = '0x' + 'ab' * 32


def auth(chain):
    return authorized.Authorization(
        chainId=chain, contract='0x' + '7' * 40, codeHash=HASH, operator=OPERATOR,
        approvedWallets=['0x' + '9' * 40], maxWHSKRaw=1, gasLimit=1, gasPriceCapWei=1, expires=1,
        participants=[authorized.Participant.model_construct(order=None, reusedAllowance=False)])


def market(monkeypatch, chain=133, usdt=USDT, pool=POOL):
    config = {'133': {'retailTokens': {'WHSK': WHSK, 'USDT': usdt}, 'pool': pool, 'router': ROUTER, 'quoter': QUOTER}}
    monkeypatch.setattr(authorized, 'networks', lambda: config)

    class Call:
        def __init__(self, v): self.v = v
        def call(self): return self.v
    values = dict(whsk=WHSK, usdt=USDT, pool=POOL, router=ROUTER, quoter=QUOTER, operator=OPERATOR)
    functions = SimpleNamespace(**{k: (lambda v=v: Call(v)) for k, v in values.items()})
    contract = SimpleNamespace(functions=functions, address='0x' + '7' * 40)
    w3 = SimpleNamespace(eth=SimpleNamespace(chain_id=chain, get_code=lambda _: b'code'),
                         keccak=lambda _: b'\xab' * 32, to_hex=lambda b: '0x' + b.hex())
    PAIRS.discard((WHSK, USDT))
    return w3, contract


def test_133_accepted_when_market_matches(monkeypatch):
    w3, contract = market(monkeypatch)
    authorized.require_chain(w3, contract, auth(133))
    assert (WHSK, USDT) in PAIRS
    PAIRS.discard((WHSK, USDT))


@pytest.mark.parametrize('missing', ['usdt', 'pool'])
def test_133_rejected_when_market_unconfigured(monkeypatch, missing):
    monkeypatch.delenv('HSK_TESTNET_USDT', raising=False)
    monkeypatch.delenv('HSK_TESTNET_POOL', raising=False)
    w3, contract = market(monkeypatch, **{missing: None})
    with pytest.raises(ValueError, match='MARKET_UNCONFIGURED'):
        authorized.require_chain(w3, contract, auth(133))
    assert (WHSK, USDT) not in PAIRS


def test_133_rejected_when_rpc_is_another_chain(monkeypatch):
    w3, contract = market(monkeypatch, chain=177)
    with pytest.raises(ValueError, match='CHAIN_ID_MISMATCH'):
        authorized.require_chain(w3, contract, auth(133))


def test_177_unchanged_and_skips_market_admission(monkeypatch):
    w3, contract = market(monkeypatch, chain=177)
    monkeypatch.setattr(authorized, 'admit_market', lambda *a: pytest.fail('admit_market on 177'))
    authorized.require_chain(w3, contract, auth(177))
    w3.eth.chain_id = 133
    with pytest.raises(ValueError, match='HSK_MAINNET_REQUIRED'):
        authorized.require_chain(w3, contract, auth(177))


def test_other_chain_rejected_by_model():
    with pytest.raises(ValidationError):
        auth(1)


@pytest.mark.parametrize('chain', [133, 177])
def test_messages_use_authorization_chain(chain, monkeypatch):
    seen = {}
    monkeypatch.setattr(authorized, 'typed_data', lambda order: {})
    monkeypatch.setattr(authorized, 'project', lambda *a, **k: None)
    monkeypatch.setattr(authorized, 'chain_message', lambda contract, cid, body: seen.setdefault('chain', cid))
    p = SimpleNamespace(order=SimpleNamespace(maker='0x' + '9' * 40, maxServiceFee=0))
    policy, _ = authorized.messages(auth(chain), SimpleNamespace(address='0x' + '7' * 40), p)
    assert policy['domain']['chainId'] == chain and seen['chain'] == chain
