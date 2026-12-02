from types import SimpleNamespace
import pytest
from backend.app.execution import authorized
from backend.app.schemas.orders import PAIRS


def test_testnet_admission_rejects_missing_mismatch_and_wrong_deployment(monkeypatch):
    whsk, usdt, pool, router, quoter, operator = ['0x' + c * 40 for c in '123456']
    config = {'133': {'retailTokens': {'WHSK': whsk, 'USDT': usdt}, 'pool': pool, 'router': router, 'quoter': quoter}}
    monkeypatch.setattr(authorized, 'networks', lambda: config)
    class Call:
        def __init__(self, value): self.value = value
        def call(self): return self.value
    class Functions:
        def whsk(self): return Call(whsk)
        def usdt(self): return Call(usdt)
        def pool(self): return Call(pool)
        def router(self): return Call(router)
        def quoter(self): return Call(quoter)
        def operator(self): return Call(operator)
    contract = SimpleNamespace(functions=Functions(), address='0x' + '7' * 40)
    w3 = SimpleNamespace(eth=SimpleNamespace(chain_id=133, get_code=lambda _: b'code'),
                         keccak=lambda _: b'\xab'*32, to_hex=lambda b: '0x'+b.hex())
    PAIRS.discard((whsk, usdt))
    with pytest.raises(ValueError, match='DEPLOYMENT_OR_OPERATOR_MISMATCH'):
        authorized.admit_market(w3, contract, 133, operator, '0x'+'cd'*32)
    assert (whsk, usdt) not in PAIRS
    config['133']['pool'] = '0x' + '8'*40
    with pytest.raises(ValueError, match='MARKET_MISMATCH'):
        authorized.admit_market(w3, contract, 133, operator, '0x'+'ab'*32)
    config['133']['pool'] = pool
    assert authorized.admit_market(w3, contract, 133, operator, '0x'+'ab'*32) == (whsk, usdt)
    PAIRS.discard((whsk, usdt))
    config['133']['retailTokens'] = None
    with pytest.raises(ValueError, match='MARKET_UNCONFIGURED'):
        authorized.admit_market(w3, contract, 133, operator, '0x'+'ab'*32)
