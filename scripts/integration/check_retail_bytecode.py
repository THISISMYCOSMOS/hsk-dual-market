#!/usr/bin/env python3
"""Read-only check: HashKey testnet (133) QuotedRetailSettlement runtime vs source build.

Prereq: `forge build --root contracts --offline` (artifact in contracts/out).
Only JSON-RPC reads (eth_getTransactionByHash/Receipt, eth_getCode, eth_call). No transactions.
Usage: python3 check_retail_bytecode.py [--rpc URL] [--out FILE]
"""
import argparse, json, subprocess, sys, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RPC = "https://testnet.hsk.xyz"
M = (1 << 64) - 1
RC = [0x1,0x8082,0x800000000000808a,0x8000000080008000,0x808b,0x80000001,0x8000000080008081,0x8000000000008009,0x8a,0x88,0x80008009,0x8000000a,0x8000808b,0x800000000000008b,0x8000000000008089,0x8000000000008003,0x8000000000008002,0x8000000000000080,0x800a,0x800000008000000a,0x8000000080008081,0x8000000000008080,0x80000001,0x8000000080008008]
ROT = [[0,36,3,41,18],[1,44,10,45,2],[62,6,43,15,61],[28,55,25,21,56],[27,20,39,8,14]]

def keccak256(data: bytes) -> str:
    rol = lambda x, n: ((x << n) | (x >> (64 - n))) & M if n else x
    s = [[0]*5 for _ in range(5)]
    p = bytearray(data) + b"\x01"
    p += b"\x00" * ((-len(p)) % 136)
    p[-1] |= 0x80
    for off in range(0, len(p), 136):
        for i in range(17):
            s[i % 5][i // 5] ^= int.from_bytes(p[off+8*i:off+8*i+8], "little")
        for r in range(24):
            C = [s[x][0]^s[x][1]^s[x][2]^s[x][3]^s[x][4] for x in range(5)]
            D = [C[(x-1)%5] ^ rol(C[(x+1)%5], 1) for x in range(5)]
            for x in range(5):
                for y in range(5): s[x][y] ^= D[x]
            B = [[0]*5 for _ in range(5)]
            for x in range(5):
                for y in range(5): B[y][(2*x+3*y)%5] = rol(s[x][y], ROT[x][y])
            for x in range(5):
                for y in range(5): s[x][y] = B[x][y] ^ (~B[(x+1)%5][y] & B[(x+2)%5][y])
            s[0][0] ^= RC[r]
    out = b"".join(s[i % 5][i // 5].to_bytes(8, "little") for i in range(4))
    return "0x" + out.hex()

def rpc(url, method, params):
    req = urllib.request.Request(url, json.dumps({"jsonrpc":"2.0","id":1,"method":method,"params":params}).encode(),
                                 {"Content-Type":"application/json","User-Agent":"bytecode-check/1"})
    r = json.load(urllib.request.urlopen(req, timeout=60))
    if "error" in r: raise RuntimeError(f"{method}: {r['error']}")
    return r["result"]

def hb(h): return bytes.fromhex(h[2:] if h.startswith("0x") else h)

def sh(cmd):
    try: return subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout.strip()
    except Exception: return None

def first_diff(a, b):
    n = min(len(a), len(b))
    for i in range(n):
        if a[i] != b[i]: return i
    return None if len(a) == len(b) else n

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--rpc", default=RPC); ap.add_argument("--out")
    a = ap.parse_args()
    dep = json.load(open(ROOT/"reports/dual-market/retail-testnet-deployment.json"))
    addr = dep["contracts"]["settlement"]; deployer = dep["deployer"]
    tx = dep["transactions"][-1]
    t = rpc(a.rpc, "eth_getTransactionByHash", [tx["hash"]])
    rc = rpc(a.rpc, "eth_getTransactionReceipt", [tx["hash"]])
    blk = int(rc["blockNumber"], 16)
    assert rc["contractAddress"] and rc["contractAddress"].lower() == addr.lower(), "creation tx does not create settlement"
    assert t["from"].lower() == deployer.lower() and t["to"] is None
    inp = hb(t["input"])
    code_at = hb(rpc(a.rpc, "eth_getCode", [addr, hex(blk)]))
    latest = int(rpc(a.rpc, "eth_blockNumber", []), 16)
    code_latest = hb(rpc(a.rpc, "eth_getCode", [addr, hex(latest)]))
    sim = hb(rpc(a.rpc, "eth_call", [{"from": deployer, "data": t["input"], "gas": hex(30_000_000)}, hex(blk-1)]))

    art = json.load(open(ROOT/"contracts/out/QuotedRetailSettlement.sol/QuotedRetailSettlement.json"))
    init = hb(art["bytecode"]["object"]); dbc = hb(art["deployedBytecode"]["object"])
    refs = art["deployedBytecode"]["immutableReferences"]
    meta = art.get("metadata", {})
    if isinstance(meta, str): meta = json.loads(meta)
    solc = meta.get("compiler", {}).get("version"); st = meta.get("settings", {})

    # (b) creation input prefix == artifact initcode (constructor args follow)
    b_ok = inp[:len(init)] == init
    ctor_args = inp[len(init):]
    # (c) artifact deployedBytecode with immutables filled from chain code
    sub = bytearray(dbc); imm = {}
    for rid, lst in refs.items():
        for r in lst:
            s, l = r["start"], r["length"]
            sub[s:s+l] = code_at[s:s+l]; imm[rid] = "0x" + code_at[s:s+l].hex()
    c_ok = bytes(sub) == code_at
    a_ok = sim == code_at
    res = {
        "evidence": "HSK_TESTNET", "chainId": 133, "rpc": a.rpc, "contract": addr, "deployer": deployer,
        "creationTx": tx["hash"], "creationBlock": blk, "latestBlockChecked": latest,
        "sourceGitCommit": sh(["git","-C",str(ROOT),"rev-parse","HEAD"]),
        "sourceDirtyInContracts": bool(sh(["git","-C",str(ROOT),"status","--porcelain","--","contracts/src"])),
        "forgeVersion": (sh(["wsl.exe","-e","bash","-lc","~/.foundry/bin/forge --version"]) or sh(["forge","--version"]) or "").splitlines()[0:1],
        "solcVersion": solc,
        "compilerSettings": {"optimizer": st.get("optimizer"), "evmVersion": st.get("evmVersion"), "viaIR": st.get("viaIR"),
                             "metadata": st.get("metadata")},
        "chainRuntime": {"lengthBytes": len(code_at), "keccak256": keccak256(code_at)},
        "chainRuntimeLatest": {"lengthBytes": len(code_latest), "keccak256": keccak256(code_latest), "equalsCreationBlock": code_latest == code_at},
        "simulatedRuntimeFromCreationInput": {"block": blk-1, "lengthBytes": len(sim), "keccak256": keccak256(sim)},
        "creationInput": {"lengthBytes": len(inp), "keccak256": keccak256(inp), "constructorArgsHex": "0x"+ctor_args.hex()},
        "forgeInitcode": {"lengthBytes": len(init), "keccak256": keccak256(init)},
        "forgeDeployedBytecode": {"lengthBytes": len(dbc), "keccak256": keccak256(dbc),
                                  "withImmutablesFromChainKeccak256": keccak256(bytes(sub)), "immutableReferences": refs,
                                  "immutableValuesFromChain": imm},
        "a_chainRuntimeEqualsSimulatedFromCreationInput": a_ok,
        "b_creationInputPrefixEqualsForgeInitcode": b_ok,
        "c_chainRuntimeEqualsForgeDeployedWithImmutables": c_ok,
        "deploymentJsonSettlementRuntimeKeccak": dep.get("settlementRuntimeKeccak"),
        "deploymentJsonKeccakMatchesChain": dep.get("settlementRuntimeKeccak","").lower() == keccak256(code_at),
        "firstDiffOffsets": {"a": first_diff(sim, code_at), "b": first_diff(inp[:len(init)], init), "c": first_diff(bytes(sub), code_at)},
        "method": ("forge build --root contracts --offline (foundry.toml: solc 0.8.26, paris, optimizer 200 runs, via_ir). "
                   "Deployed code fetched with eth_getCode at creation block and latest. Creation reproduced by eth_call {from: deployer, data: creation tx input} "
                   "at creation block-1, which returns runtime code including immutables. (a) chain runtime == simulated runtime; (b) creation input prefix == artifact bytecode.object; "
                   "(c) chain runtime == artifact deployedBytecode.object with immutableReferences ranges substituted from chain code (metadata hash included in comparison)."),
    }
    res["allMatch"] = a_ok and b_ok and c_ok
    s = json.dumps(res, indent=2)
    if a.out: Path(a.out).write_text(s + "\n")
    print(s)
    return 0 if res["allMatch"] else 1

if __name__ == "__main__":
    sys.exit(main())
