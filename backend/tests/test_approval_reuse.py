from backend.app.quote_engine.market import synthetic_snapshot, reuse_settlement_approvals


def test_mock_partial_fill_reuses_only_that_order_settlement_approval():
    market = synthetic_snapshot()
    initial = market.costs('one', 'DIRECT', 1).approval
    assert initial > 0
    reused = reuse_settlement_approvals(market, {'one'})
    assert reused.costs('one', 'DIRECT', 1).approval == 0
    assert reused.costs('two', 'DIRECT', 1).approval == initial
    for route in ('DEX_ONLY', 'VALID_DEX_ROUTE'):
        assert reused.costs('one', route, 1) == market.costs('one', route, 1)
    assert reused.reused_settlement == {'one'}
