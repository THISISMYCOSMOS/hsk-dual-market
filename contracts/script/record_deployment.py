"""Export a verified deployment receipt. Reads only; never signs or sends."""
import argparse
import json
import os
from pathlib import Path
from web3 import Web3
from contracts.script.verify_deployment import verify


def record(w3, tx_hash, *, market, deployer, admin, operator, collector):
    receipt = w3.eth.get_transaction_receipt(tx_hash)
    tx = w3.eth.get_transaction(tx_hash)
    if (w3.eth.chain_id != 177 or receipt.status != 1 or not receipt.contractAddress
        or tx.to is not None or tx["from"] != deployer):
        raise ValueError("EXPECTED_HSK_DEPLOYMENT_RECEIPT")
    manifest = dict(chainId=177,contractName="QuotedRetailSettlement",blockNumber=receipt.blockNumber,
                    blockHash=w3.to_hex(receipt.blockHash),transactionHash=w3.to_hex(receipt.transactionHash),
                    deployer=deployer,addresses={**dict(zip(("whsk","usdt","pool","router","quoter"),market,strict=True)),
                    "settlement":receipt.contractAddress,"admin":admin,"operator":operator,"feeRecipient":collector})
    def transport(_, method, params):
        response=w3.provider.make_request(method,params)
        if "error" in response:
            raise ValueError(response["error"]["message"])
        return response["result"]
    manifest["runtimeHash"]=verify(None,manifest,transport=transport)
    return manifest


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tx_hash")
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    profile=json.loads((Path(__file__).resolve().parents[2]/"shared/networks/settlement.json").read_text())["177"]["retail"]
    result=record(Web3(Web3.HTTPProvider(os.environ["HSK_MAINNET_RPC"])),args.tx_hash,
                  market=[profile[k] for k in ("WHSK","USDT","pool","router","quoter")],
                  **{k:Web3.to_checksum_address(os.environ[name]) for k,name in (
                      ("deployer","DEPLOYER"),("admin","PAUSE_ADMIN"),("operator","SETTLEMENT_OPERATOR"),("collector","FEE_RECIPIENT"))})
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open("x") as stream:
        json.dump(result,stream,indent=2)
        stream.write("\n")
