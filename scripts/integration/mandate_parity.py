"""Compare the TypeScript mandate helper's signature with the backend's for the same terms."""
import json, subprocess, sys, os, secrets, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from eth_account import Account
from backend.app.institutional.demo import intent, PEERS
from backend.app.institutional.private import commitment
from backend.app.institutional.settlement import build_mandate, sign_mandate
key = "0x" + "11" * 32
owner = Account.from_key(key)
cps = {p: Account.from_key("0x" + str(i + 2) * 64).address for i, p in enumerate("BCDE")}
order = intent("scope", "A", "Sell", 10000, 7790000, 2_000_000_000, peers=list(PEERS), routes=["Institution", "Market Maker"])
asset, cash, contract = (Account.from_key("0x" + c * 64).address for c in "abc")
mandate = build_mandate(order, owner.address, asset, cash, cps)
py = "0x" + sign_mandate(owner, 133, contract, mandate).hex().removeprefix("0x")
js = f"""
import {{ privateKeyToAccount }} from "viem/accounts";
import {{ signSettlementMandate }} from "{ROOT}/frontend/src/privateOrder.ts";
const signer = privateKeyToAccount("{key}");
const sig = await signSettlementMandate({{ signer, intent: "0x{commitment(order).hex()}",
  settlement: {{ chainId: 133, contract: "{contract}", asset: "{asset}", cashToken: "{cash}" }},
  counterparties: {json.dumps(cps)}, side: "Sell", qty: 10000, price: 7790000, expiry: 2000000000,
  peers: ["B","C","D","E"], routes: ["Institution","Market Maker"] }});
console.log(sig);
"""
d = tempfile.mkdtemp(dir=ROOT / "frontend")
entry = Path(d) / "entry.ts"; entry.write_text(js)
out = Path(d) / "dist" / "entry.js"
subprocess.run([str(ROOT / "frontend/node_modules/.bin/rolldown"), str(entry), "-f", "esm", "-p", "node", "-d", d + "/dist", "--define", "import.meta.env={}"], check=True, cwd=ROOT / "frontend")
out.write_text(out.read_text().replace("import.meta.env", "({})"))
res = subprocess.run(["node", str(out)], capture_output=True, text=True, cwd=ROOT / "frontend")
print(res.stderr[:900])
ts = res.stdout.strip()
print("py", py); print("ts", ts)
assert ts == py, "MISMATCH"
print("PARITY OK")
import shutil; shutil.rmtree(d)
