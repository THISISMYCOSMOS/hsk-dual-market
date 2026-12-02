"""Run the institutional goal flow against the real private API and a disposable encrypted ledger."""
import argparse
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient
from backend.app.institutional.book import Book, Mandate
from backend.app.institutional.service import create_app


def run(serve=False):
    actors = [Account.create() for _ in range(3)]
    seller, *buyers = [a.address for a in actors]
    tokens = [os.urandom(32).hex() for _ in actors]
    principals = {hashlib.sha256(t.encode()).hexdigest():{"owner":a.address,"role":"trader"}
                  for t,a in zip(tokens,actors)}
    usdt = 10**6  # Ledger cash amounts are micro-USDT.
    expiry = int(time.time()) + (3600 if serve else 120)
    with tempfile.TemporaryDirectory() as tmp:
        book = Book(Path(tmp)/"goal.db",os.urandom(32),"goal-demo-v1",
                    {seller:{"WHSK":110_000}, **{b:{"USDT":5_000 * usdt} for b in buyers}},
                    leg_cost=usdt,operator_cost=3 * usdt,profit=2 * usdt)
        app = create_app(book,principals)
        client = TestClient(app)
        def post(path, body, index=0):
            response = client.post(path,json=body,headers={"Authorization":"Bearer "+tokens[index]})
            response.raise_for_status()
            return response.json()
        for i,actor in enumerate(actors):
            order = Mandate(scope=book.scope,owner=actor.address,account=actor.address,
                    asset="WHSK",side="SELL" if i==0 else "BUY",lots=100_000 if i==0 else 50_000,
                    limitMicroUSDTPerLot=80_000 if i==0 else 82_000,maxCost=30 * usdt,maxFee=10 * usdt,
                    minimumImprovement=1,approvedPeers=buyers if i==0 else [seller],
                    minimumRemainingLots=10_000 if i==0 else 0,partial=False,expiry=expiry,
                    nonce="0x"+os.urandom(32).hex(),salt="0x"+os.urandom(32).hex(),
                    settlement="MOCK",benchmark="SIGNED_LIMIT")
            signature=actor.sign_message(encode_defunct(primitive=order.digest)).signature
            key=post("/orders",{"order":order.model_dump(),"signature":"0x"+signature.hex()},i)["orderId"]
            if i==0:
                primary=key
        if serve:
            import uvicorn
            login = Path(tmp)/"institution-session.json"
            with os.fdopen(os.open(login, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
                json.dump({"accessToken":tokens[0], "orderId":primary, "expires":expiry}, stream)
            port = int(os.getenv("HSK_PRIVATE_PORT","8770"))
            web_port = os.getenv("HSK_DEMO_WEB_PORT") or os.getenv("HSK_FORK_UI_PORT","5189")
            print(f"Institutional desk: http://127.0.0.1:{web_port}/ · Import session file: {login}",flush=True)
            uvicorn.run(app,host="127.0.0.1",port=port,access_log=False)
            return
        goals=[post("/goals/preview",dict(targetMicroUSDT=v,deadline=expiry)) for v in (8_000 * usdt,10_000 * usdt)]
        path="/orders/"+primary
        preview=post(path+"/preview",{})
        settled=post(path+"/settle",{k:preview[k] for k in ("planHash","expires")})
        assert settled["status"]=="MOCK_SETTLED" and [g["status"] for g in goals]==["FEASIBLE","SHORTFALL"]
        return dict(evidence="DEDICATED_MOCK_LEDGER",goals=[{k:g[k] for k in ("status","shortfallMicroUSDT")} for g in goals],
                    sellerLots=settled["own"]["lots"],sellerNetMicroUSDT=settled["own"]["cashDelta"],
                    sellerImprovementVsSignedLimit=settled["own"]["improvement"],settlement=settled["status"])


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--serve", action="store_true")
    result=run(parser.parse_args().serve)
    if result is not None:
        print(json.dumps(result,indent=2))
