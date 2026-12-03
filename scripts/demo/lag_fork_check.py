"""Fork check of --snapshot-lag-blocks: mine N blocks between the quote and the preflight (the
mainnet RPC latency seen from the user's PC), then run the normal rehearsal at 0.5 WHSK.

Usage: MINE_BLOCKS=3 python scripts/demo/lag_fork_check.py --sizes 0.5 --fee-cap 100 --gas-limit 900000 \
       --budget-hsk 0.5 --accept-operator-loss --snapshot-lag-blocks 5 --out <file>
"""
import os, sys
ROOT = __import__("pathlib").Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts/demo"))
import retail_mainnet as rm
import backend.app.execution.authorized as authorized
MINE = int(os.environ["MINE_BLOCKS"])
real = authorized.preflight
def delayed(w3, *a, **k):
    for _ in range(MINE):
        w3.provider.make_request("evm_mine", [])
    return real(w3, *a, **k)
authorized.preflight = delayed
sys.argv = ["retail_mainnet.py"] + sys.argv[1:]
rm.main()
