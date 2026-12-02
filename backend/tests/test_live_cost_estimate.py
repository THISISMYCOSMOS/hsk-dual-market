"""R1c: the live executor prices the operator's expense with a quote-time estimate, not the budget."""

import time
from types import SimpleNamespace

import pytest
from conftest import terms

from backend.app.execution import authorized
from backend.app.execution.settlement import Prepared
from backend.app.schemas.orders import WHSK, USDT

BASE_FEE = 500 * 10**9
L1_WEI = 3 * 10**15
OPERATOR_FEE = 0
WEI_PER_MICRO = 10**12  # fake quote: 1 WHSK (1e18 wei) costs 1 USDT (1e6 micro)
ESTIMATE = 1_084_298  # eth_estimateGas of the real settlement call
MEASURED_FIRST_GUESS = 953_245


class Call:
    def __init__(self, value):
        self.value = value

    def call(self, block_identifier=None):
        return self.value


def fake_chain(monkeypatch, actors, *, budget):
    maker = [actors[0].address, actors[1].address]
    orders = [terms(actors[0], True, 1000, allowAutoExecution=True),
              terms(actors[1], False, 1000, allowAutoExecution=True)]
    people = [authorized.Participant(order=o, reusedAllowance=True,
                                     policySignature="0x" + "11" * 65,
                                     settlementSignature="0x" + "22" * 65) for o in orders]
    contract_address = "0x" + "c" * 40
    auth = authorized.Authorization(
        chainId=177, contract=contract_address, codeHash="0x" + "ab" * 32,
        operator="0x" + "d" * 40, approvedWallets=maker, maxWHSKRaw=10**22,
        gasLimit=1_500_000, gasPriceCapWei=BASE_FEE * 2, operatorBudgetWei=budget,
        expires=int(time.time()) + 600, participants=people)

    head = SimpleNamespace(baseFeePerGas=BASE_FEE, number=100, hash=bytes.fromhex("ee" * 32))
    seen, quoted = [], []

    class Quoter:
        class functions:
            @staticmethod
            def quoteExactOutputSingle(args):
                quoted.append((args[0].lower(), args[1].lower()))
                return Call([args[2] // WEI_PER_MICRO])

            quoteExactInputSingle = quoteExactOutputSingle

    class Oracle:
        class functions:
            getOperatorFee = staticmethod(lambda n: Call(OPERATOR_FEE))
            getL1Fee = staticmethod(lambda data: Call(L1_WEI))
            getL1FeeUpperBound = staticmethod(lambda n: Call(L1_WEI))

    class Eth:
        chain_id = 177
        gas_price = BASE_FEE
        get_code = staticmethod(lambda a: b"code")
        get_block = staticmethod(lambda *_: head)

        @staticmethod
        def call(transaction, *, block_identifier):
            assert transaction['data'].startswith('0xdd62ed3e')
            assert block_identifier == head.number
            return (10**30).to_bytes(32, 'big')

        @staticmethod
        def contract(address=None, abi=None):
            return Quoter

    w3 = SimpleNamespace(
        eth=Eth, keccak=lambda b: bytes.fromhex("ab" * 32),
        to_hex=lambda v: v if isinstance(v, str) else "0x" + bytes(v).hex())

    class Contract:
        address = contract_address

        class functions:
            operator = staticmethod(lambda: Call(auth.operator))
            filledAmount = staticmethod(lambda d: Call(0))
            quoter = staticmethod(lambda: Call("0x" + "9" * 40))
            # prepare() quotes the deployment's own pair (QuotedRetailSettlement.whsk()/usdt()).
            whsk = staticmethod(lambda: Call(WHSK))
            usdt = staticmethod(lambda: Call(USDT))

        encode_abi = staticmethod(lambda name, args: "0xdead")

    Contract.quoted = quoted

    digests = iter(["0x" + str(i) * 64 for i in (1, 2, 3, 4, 5, 6, 7, 8)])

    def collect(source, *_args, **_kw):
        snapshot = source()
        seen.append(snapshot.paid_direct_cost)
        return snapshot

    def compare(primary, others, market, now):
        return dict(selected=dict(savings=[dict(orderId=e.id, dexGross="1") for e in (primary, *others)], fills=[]),
                    blockHash=market.block_hash, blockNumber=str(market.block_number))

    monkeypatch.setattr(authorized, "gas_oracle", lambda w3: Oracle)
    monkeypatch.setattr(authorized, "approval_cost", lambda *_: 0)
    monkeypatch.setattr(authorized, "messages", lambda *_: ({}, {"message": {"deadline": "9999999999"}}))
    monkeypatch.setattr(authorized, "recover", lambda *_: next(digests))
    monkeypatch.setattr(authorized, "collect", collect)
    monkeypatch.setattr(authorized, "compare", compare)
    monkeypatch.setattr(authorized, "build", lambda *a, **k: Prepared(
        (b"id", 9999999999, [], 0, 0, False), {"from": auth.operator, "data": "0x00"}, b"id", {}, "0x" + "ee" * 32))
    monkeypatch.setattr(authorized, "preflight", lambda *a, **k: ({"gas": 1}, ESTIMATE))
    return w3, Contract, auth, seen


def expected_micro(units):
    return (units * BASE_FEE + OPERATOR_FEE + L1_WEI) // WEI_PER_MICRO


def test_estimate_below_budget_is_what_the_fee_recovers(monkeypatch, actors):
    budget = 10**18  # the signed budget: 1 native token, about 1,000,000 micro-USDT here
    w3, contract, auth, seen = fake_chain(monkeypatch, actors, budget=budget)
    plan, tx, estimate, comparison = authorized.prepare(w3, contract, auth)
    assert estimate == ESTIMATE
    # First pass priced from the measured settlement gas, the final pass from the real estimate.
    assert seen[0] == expected_micro(MEASURED_FIRST_GUESS)
    assert seen[-1] == expected_micro(ESTIMATE)
    assert seen[-1] < budget // WEI_PER_MICRO  # not the budget
    detail = comparison["operatorCost"]
    assert detail["estimateWei"] == str(ESTIMATE * BASE_FEE + OPERATOR_FEE + L1_WEI)
    assert detail["budgetWei"] == str(budget)
    assert detail["gasEstimate"] == ESTIMATE


def test_estimate_above_budget_is_rejected_with_the_budget_code(monkeypatch, actors):
    budget = ESTIMATE * BASE_FEE  # below estimate + L1 fee
    w3, contract, auth, seen = fake_chain(monkeypatch, actors, budget=budget)
    with pytest.raises(ValueError, match="GAS_BUDGET_EXCEEDED"):
        authorized.prepare(w3, contract, auth)


def test_quotes_use_the_deployment_pair_not_mainnet_constants(monkeypatch, actors):
    # On testnet 133 the settlement holds its own WHSK/tUSDT; the mainnet constants have no pool there.
    whsk, usdt = "0x" + "a1" * 20, "0x" + "b2" * 20
    w3, contract, auth, _ = fake_chain(monkeypatch, actors, budget=10**18)
    contract.functions.whsk = staticmethod(lambda: Call(whsk))
    contract.functions.usdt = staticmethod(lambda: Call(usdt))
    authorized.prepare(w3, contract, auth)
    assert contract.quoted and set(contract.quoted) == {(usdt, whsk)}


def test_177_never_gets_a_snapshot_lag_even_if_the_env_is_set(monkeypatch, actors):
    monkeypatch.setenv("HSK_TESTNET_SNAPSHOT_LAG_BLOCKS", "10")
    w3, contract, auth, _ = fake_chain(monkeypatch, actors, budget=10**18)
    lags = []
    monkeypatch.setattr(authorized, "preflight", lambda *a, **k: (lags.append(k["max_lag_blocks"]), ({"gas": 1}, ESTIMATE))[1])
    authorized.prepare(w3, contract, auth)
    assert auth.chainId == 177 and lags and set(lags) == {0}


def test_each_repricing_pass_gets_its_own_plan_window(monkeypatch, actors):
    # Slow RPC: every clock read is 20 s later, so the second pass is checked >30 s after prepare() began.
    w3, contract, auth, seen = fake_chain(monkeypatch, actors, budget=10**18)
    clock = iter(range(int(time.time()), 10**10, 20))
    monkeypatch.setattr(authorized, "time", SimpleNamespace(time=lambda: next(clock)))
    plan, tx, estimate, comparison = authorized.prepare(w3, contract, auth)
    assert len(seen) >= 2 and estimate == ESTIMATE


def test_cost_helper_never_returns_more_than_the_budget(monkeypatch, actors):
    w3, *_ = fake_chain(monkeypatch, actors, budget=10**18)
    exact = 1_000_000 * BASE_FEE + L1_WEI
    assert authorized.settlement_cost_wei(w3, 1_000_000, b"", BASE_FEE, exact, 1) == exact
    with pytest.raises(ValueError, match="GAS_BUDGET_EXCEEDED"):
        authorized.settlement_cost_wei(w3, 1_000_000, b"", BASE_FEE, exact - 1, 1)
