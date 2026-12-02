"""Crash recovery of the institutional demo on a local anvil: no second deployment, identical resend."""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from web3 import IPCProvider, Web3

ROOT = Path(__file__).resolve().parents[2]
ANVIL = shutil.which("anvil") or str(Path.home() / ".foundry/bin/anvil")
ARTIFACT = ROOT / "contracts/out/InstitutionalDemo.sol/InstitutionalDemo.json"

pytestmark = pytest.mark.skipif(
    not (Path(ANVIL).exists() and ARTIFACT.exists()), reason="needs anvil and built contracts"
)


@pytest.fixture
def chain(tmp_path):
    ipc = tmp_path / "anvil.ipc"
    node = subprocess.Popen(
        [ANVIL, "--silent", "--port", "0", "--chain-id", "31337", "--ipc", str(ipc), "--mnemonic-random", "12"],
        stdout=subprocess.DEVNULL,
    )
    for _ in range(100):
        if ipc.exists():
            break
        time.sleep(0.05)
    yield Web3(IPCProvider(str(ipc))), ipc
    node.terminate()
    node.wait(timeout=10)


def run(ipc, state, crash=None):
    env = {k: v for k, v in os.environ.items() if k != "HSK_DEMO_CRASH_AT"}
    if crash:
        env["HSK_DEMO_CRASH_AT"] = crash
    return subprocess.run(
        [sys.executable, "scripts/demo/institution.py", "--local-ipc", str(ipc), "--state-dir", str(state), "--side", "Sell"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=120,
    )


def operator_nonce(w3, state):
    wallet = json.loads((state / "deployment.json").read_text())["operator"]
    return w3.eth.get_transaction_count(wallet)


@pytest.mark.parametrize("crash", ["deploy-journaled", "deploy-broadcast", "deployed"])
def test_deployment_crash_recovers_without_a_second_deployment(chain, tmp_path, crash):
    w3, ipc = chain
    state = tmp_path / "state"
    first = run(ipc, state, crash)
    assert first.returncode != 0 and f"SIMULATED_CRASH:{crash}" in first.stderr + first.stdout
    second = run(ipc, state)
    assert second.returncode == 0, second.stderr[-800:]
    assert json.loads(second.stdout)["status"] == "Confirmed"
    journal = json.loads((state / "deployment.json").read_text())
    assert journal["status"] == "deployed"
    # Exactly one deployment, one funding and one settlement transaction from the operator.
    assert operator_nonce(w3, state) == 3


@pytest.mark.parametrize("crash", ["settlement-journaled", "settlement-broadcast", "funded"])
def test_settlement_crash_resends_identical_bytes_or_reconciles(chain, tmp_path, crash):
    w3, ipc = chain
    state = tmp_path / "state"
    first = run(ipc, state, crash)
    assert first.returncode != 0 and f"SIMULATED_CRASH:{crash}" in first.stderr + first.stdout
    journaled = state / "submission.json"
    before = json.loads(journaled.read_text()) if journaled.exists() else None
    second = run(ipc, state)
    assert second.returncode == 0, second.stderr[-800:]
    result = json.loads(second.stdout)
    assert result["status"] == "Confirmed" and result["balancesReconciled"]
    if before:
        assert result["txHash"] == before["txHash"] and before["raw"]
    # A crash after funding but before journaling starts a new order with new mock keys, funded
    # again; still one deployment and one settlement.
    assert operator_nonce(w3, state) == (4 if crash == "funded" else 3)
