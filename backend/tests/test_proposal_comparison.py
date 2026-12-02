import time
import pytest
from eth_account import Account
from backend.app.institutional.demo import DemoMarket, PEERS, intent
from backend.app.institutional.private import Intent, seal, signed


def test_proposal_route_comparison():
    now = int(time.time())
    owner = Account.create()
    market = DemoMarket(owner.address, 'proposal', now, defer_book=True)
    order = intent(market.book.scope, 'A', 'Sell', 10000, 99_500_000, now + 300,
                   asset='X', quoteCurrency='USD', peers=list(PEERS), routes=['Institution', 'Market Maker'])
    result = market.route(seal(signed(order, owner), market.book.descriptor()['publicKey']), now)
    comparison = result['routeComparison']
    assert [(r['route'], r['gross'], r['selected']) for r in comparison['rows']] == [
        ('B + C', 998600, True), ('B + D', 997800, False), ('D', 996000, False), ('E', 995000, False)]
    assert result['total'] == result['seller'] == comparison['extraVsBaseline'] == 2600
    assert comparison['baseline'] == 'D'
    assert comparison['note'] == 'Virtual quotes, before costs. Not real institutional results.'


def test_proposal_is_isolated():
    now = int(time.time())
    owner = Account.create()
    market = DemoMarket(owner.address, 'proposal', now, defer_book=True)
    other = intent(market.book.scope, 'A', 'Sell', 10000, 7_790_000, now + 300,
                   peers=list(PEERS), routes=['Institution', 'Market Maker'])
    with pytest.raises(ValueError):
        market.route(seal(signed(other, owner), market.book.descriptor()['publicKey']), now)
    fields = other.model_dump() | {'asset': 'X', 'quoteCurrency': 'USD'}
    with pytest.raises(ValueError):
        Intent.model_validate(fields)
    from backend.app.institutional.demo import ProposalIntent
    with pytest.raises(ValueError):
        ProposalIntent.model_validate(fields | {'delivery': 'HSK Testnet'})
