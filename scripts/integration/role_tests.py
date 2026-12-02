"""Re-run role-owned suites in disposable build directories."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from paths import ROOT,role,backend_python

with tempfile.TemporaryDirectory(prefix="hsk-role-", dir="/tmp") as tmp:
    stage=Path(tmp)
    shutil.copytree(role("C")/"contracts",stage/"contracts",ignore=shutil.ignore_patterns("out","cache","broadcast"))
    forge=shutil.which("forge") or str(Path.home()/".foundry/bin/forge")
    if "--fork" in sys.argv:
        subprocess.run([forge,"test","--fork-url",os.getenv("HSK_FORK_RPC","https://mainnet.hsk.xyz"),
                        "--fork-block-number","30592078","--match-test","testFork(RequoteAndConditionalFallback|LiquidityUpdate)"],
                       env={**os.environ,"HSK_FORK_TEST":"true"},cwd=stage/"contracts",check=True)
    else:
        subprocess.run([forge,"test","--offline","--no-match-contract","ForkTest"],cwd=stage/"contracts",check=True)
        shutil.copytree(role("B")/"backend",stage/"backend",ignore=shutil.ignore_patterns("__pycache__",".pytest_cache"))
        archive=Path("docs/agents/agent-d/browser-fork.json")
        (stage/archive).parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(ROOT/archive,stage/archive)
        for fixture in map(Path, ("config/network/mainnet.json", "shared/abi/QuoterV2-177.json",
                                  "shared/networks/settlement.json",
                                  "reports/dual-market/retail-authorized-fork.json", "scripts/demo/institution.py",
                                  "scripts/demo/local_ai_bench.py")):
            (stage/fixture).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT/fixture, stage/fixture)
        subprocess.run([backend_python(),"-m","pytest","-q","--basetemp",str(stage/"pytest"),"backend/tests"],cwd=stage,env={**os.environ,"PYTHONPATH":str(stage)},check=True)
