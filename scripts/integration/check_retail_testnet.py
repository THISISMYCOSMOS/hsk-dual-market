"""Read-only verification of a configured chain-133 retail settlement market."""

import argparse
import json
import os
from web3 import Web3

from backend.app.execution.authorized import ROOT, admit_market


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('contract', type=Web3.to_checksum_address)
    parser.add_argument('operator', type=Web3.to_checksum_address)
    parser.add_argument('runtime_hash')
    args = parser.parse_args()
    rpc = os.environ.get('HSK_TESTNET_RPC', 'https://testnet.hsk.xyz')
    web3 = Web3(Web3.HTTPProvider(rpc, request_kwargs={'timeout': 5}))
    artifact = ROOT / 'contracts/out/QuotedRetailSettlement.sol/QuotedRetailSettlement.json'
    contract = web3.eth.contract(address=args.contract, abi=json.loads(artifact.read_text())['abi'])
    whsk, usdt = admit_market(web3, contract, 133, args.operator, args.runtime_hash)
    print(json.dumps({'chainId': 133, 'contract': args.contract, 'whsk': whsk, 'usdt': usdt}))


if __name__ == '__main__':
    main()
