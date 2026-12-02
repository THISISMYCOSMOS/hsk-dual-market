import json
from types import SimpleNamespace

import pytest
from web3 import Web3
from web3.exceptions import TransactionNotFound

from backend.app.execution import authorized


def test_submit_interrupted_after_record_before_broadcast(tmp_path):
    raw = bytes.fromhex('f86c01')
    signed = SimpleNamespace(hash=Web3.keccak(raw), raw_transaction=raw)
    plan = SimpleNamespace(arguments=[], transaction={}, plan_id=b'id', quantities={}, block_hash='0xblock')
    path = tmp_path / 'record.json'
    class Eth:
        sends = 0
        def send_raw_transaction(self, value):
            self.sends += 1
            assert value == raw
            raise RuntimeError('interrupted before broadcast')
        def get_transaction_receipt(self, tx_hash):
            raise TransactionNotFound(tx_hash)
        def get_transaction(self, tx_hash):
            raise TransactionNotFound(tx_hash)
    eth = Eth()
    w3 = SimpleNamespace(eth=eth, to_hex=Web3.to_hex)
    with pytest.raises(RuntimeError, match='interrupted'):
        authorized.submit_recorded(w3, path, signed, plan)
    data = json.loads(path.read_text())
    assert bytes.fromhex(data['rawTransaction'][2:]) == raw
    assert data['txHash'] == Web3.to_hex(Web3.keccak(raw))
    assert authorized.submission_status(w3, data) == ('UnsubmittedOrDropped', None)
    assert eth.sends == 1  # restart is read-only and signs/sends nothing


def test_recovery_pending_and_mined_and_legacy_record():
    data = {'txHash': '0x' + 'ab' * 32}  # old records lack rawTransaction
    receipt = object()
    class Eth:
        mined = False
        def get_transaction_receipt(self, tx_hash):
            if self.mined:
                return receipt
            raise TransactionNotFound(tx_hash)
        def get_transaction(self, tx_hash):
            return {'hash': tx_hash}
    eth = Eth()
    w3 = SimpleNamespace(eth=eth)
    assert authorized.submission_status(w3, data) == ('Submitting', None)
    eth.mined = True
    assert authorized.submission_status(w3, data) == ('Receipt', receipt)
