"""Deploy the release bytecode exclusively to a disposable IPC fork of the live HSK head."""

import json
import os
import shutil
import subprocess
from contracts.script.record_deployment import record
import tempfile
from pathlib import Path
from web3 import Web3
from backend.tests.fork_settlement import fork
from backend.app.execution.authorized import ROOT, gas_oracle


def run():
    url = os.getenv("HSK_FORK_RPC", "https://mainnet.hsk.xyz")
    upstream = Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": 15}))
    if upstream.eth.chain_id != 177:
        raise ValueError("WRONG_CHAIN")
    head = upstream.eth.get_block("latest")
    profile = json.loads((ROOT / "shared/networks/settlement.json").read_text())["177"]
    market = [
        profile["retail"][key] for key in ("WHSK", "USDT", "pool", "router", "quoter")
    ]
    artifact = json.loads((ROOT / profile["settlementABI"]).read_text())
    with (
        tempfile.TemporaryDirectory() as tmp,
        fork(
            Path(tmp),
            shutil.which("anvil") or str(Path.home() / ".foundry/bin/anvil"),
            url,
            head.number,
            Web3.to_hex(head.hash),
        ) as node,
    ):
        node.provider.make_request("anvil_setChainId", [177])
        admin, operator = node.eth.accounts[:2]
        forge = shutil.which("forge") or str(Path.home()/".foundry/bin/forge")
        env = {**os.environ, "DEPLOYER":admin, "PAUSE_ADMIN":admin, "SETTLEMENT_OPERATOR":operator,
               "FEE_RECIPIENT":admin, "DEPLOY_BUDGET_WEI":str(10**20), "GAS_PRICE_CAP_WEI":str(node.eth.gas_price*2)}
        subprocess.run([forge,"script","script/DeployQuoted.s.sol:DeployQuoted","--offline",
                        "--rpc-url",str(Path(tmp)/"node.ipc"),"--sender",admin,"--quiet"],
                       cwd=ROOT/"contracts",env=env,check=True)
        constructor = node.eth.contract(
            abi=artifact["abi"], bytecode=artifact["bytecode"]["object"]
        ).constructor(market, admin, operator, admin)
        estimate = constructor.estimate_gas({"from": admin})
        price = upstream.eth.gas_price
        oracle = gas_oracle(upstream)
        payload_bytes = (
            len(bytes.fromhex(constructor.data_in_transaction.removeprefix("0x"))) + 256
        )
        data_fee = oracle.functions.getL1FeeUpperBound(payload_bytes).call(
            block_identifier=head.number
        )
        operator_fee = oracle.functions.getOperatorFee(estimate).call(
            block_identifier=head.number
        )
        receipt = node.eth.wait_for_transaction_receipt(
            constructor.transact({"from": admin})
        )
        deployed = node.eth.contract(
            address=receipt.contractAddress, abi=artifact["abi"]
        )
        if receipt.status != 1 or deployed.functions.operator().call() != operator:
            raise ValueError("DEPLOYMENT_FAILED")
        manifest = record(node, receipt.transactionHash, market=market, deployer=admin,
                          admin=admin, operator=operator, collector=admin)
        node.eth.wait_for_transaction_receipt(
            deployed.functions.setPaused(True).transact({"from": admin})
        )
        assert deployed.functions.paused().call()
        return dict(
            environment="Local Fork",
            chainId=node.eth.chain_id,
            upstreamBlock=head.number,
            blockHash=Web3.to_hex(head.hash),
            deploymentTx=Web3.to_hex(receipt.transactionHash),
            gasEstimate=estimate,
            gasUsed=receipt.gasUsed,
            sampledGasPriceWei=price,
            estimatedExecutionFeeWei=estimate * price,
            l1UpperWei=data_fee,
            operatorFeeWei=operator_fee,
            estimatedTotalWei=estimate * price + data_fee + operator_fee,
            pauseVerified=True,
            releaseScriptDryRun=True,
            verifiedRuntimeHash=manifest["runtimeHash"],
            manifest=manifest,
            market=market,
        )


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
