"""Read-only simulation of a fully signed institutional final-fill batch (v3 mandate contract)."""
import argparse
import json
import os
from pathlib import Path
from pydantic import Field
from web3 import Web3
from ..schemas.orders import Address, Hash, Model, Raw, Signature


class Delivery(Model):
    counterparty: Address
    assetRaw: Raw
    cashRaw: Raw


class Packet(Model):
    chainId: int
    contract: Address
    runtimeHash: Hash
    asset: Address
    cash: Address
    # The institution's own EIP-712 mandate: the operator that relays it cannot change these terms.
    intent: Hash
    institution: Address
    buysAsset: bool
    qty: Raw
    limitPrice: Raw
    expiry: int = Field(gt=0, lt=2**64)
    counterparties: list[Address] = Field(min_length=1, max_length=4)
    institutionSignature: Signature
    fills: list[Delivery] = Field(min_length=1, max_length=4)
    signatures: list[Signature] = Field(min_length=1, max_length=4)


def prepare(w3, packet, *, approved_contract, approved_hash, approved_asset, approved_cash, expected_chain, relayer=None):
    if (expected_chain not in (133,177,31337) or w3.eth.chain_id != expected_chain or packet.chainId != expected_chain
        or (packet.contract,packet.asset,packet.cash) != (approved_contract,approved_asset,approved_cash)
        or packet.runtimeHash.lower() != approved_hash.lower()):
        raise ValueError("SETTLEMENT_PROFILE_MISMATCH")
    head = w3.eth.get_block("latest")
    code = w3.eth.get_code(approved_contract,head.number)
    if not code or w3.to_hex(Web3.keccak(code)) != approved_hash.lower():
        raise ValueError("SETTLEMENT_CODE_MISMATCH")
    artifact = Path(__file__).resolve().parents[3]/"contracts/out/InstitutionalSettlement.sol/InstitutionalSettlement.json"
    contract = w3.eth.contract(address=approved_contract,abi=json.loads(artifact.read_text())["abi"])
    if (contract.functions.asset().call(block_identifier=head.number) != approved_asset or
        contract.functions.cashToken().call(block_identifier=head.number) != approved_cash):
        raise ValueError("SETTLEMENT_ASSET_MISMATCH")
    mandate = (bytes.fromhex(packet.intent[2:]),packet.institution,packet.asset,packet.cash,packet.buysAsset,
               int(packet.qty),int(packet.limitPrice),packet.expiry,list(packet.counterparties))
    fills = [(leg.counterparty,int(leg.assetRaw),int(leg.cashRaw)) for leg in packet.fills]
    fn = contract.functions.settle(mandate,fills,packet.institutionSignature,packet.signatures)
    # Mandate limits, expiry, the permitted counterparty set, intent replay, all signatures, allowances,
    # balances and final transfers are checked by the contract. Any relayer account may submit it.
    sender = {"from":relayer or packet.institution}
    fn.call(sender,block_identifier=head.number)
    gas = fn.estimate_gas(sender)
    if w3.eth.get_block("latest").hash != head.hash:
        raise ValueError("SETTLEMENT_STATE_CHANGED")
    return {"status":"SIMULATED","chainId":expected_chain,"blockHash":w3.to_hex(head.hash),
            "gasEstimate":gas,"digest":w3.to_hex(contract.functions.digest(mandate,fills).call(block_identifier=head.number))}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet",type=Path)
    args=parser.parse_args()
    approved=json.loads(Path(os.environ["HSK_INSTITUTION_EVM_PROFILE"]).read_text())
    result=prepare(Web3(Web3.HTTPProvider(approved["rpc"])),Packet.model_validate_json(args.packet.read_text()),
                   approved_contract=approved["contract"],approved_hash=approved["runtimeHash"],
                   approved_asset=approved["asset"],approved_cash=approved["cash"],expected_chain=approved["chainId"])
    print(json.dumps(result))
