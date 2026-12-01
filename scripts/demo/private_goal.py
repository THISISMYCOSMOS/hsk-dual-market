"""Run the institutional goal flow against the real private API and a disposable encrypted ledger."""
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


def run():
    actors = [Account.create() for _ in range(3)]
    seller, *buyers = [a.address for a in actors]
    tokens = [os.urandom(32).hex() for _ in actors]
    principals = {hashlib.sha256(t.encode()).hexdigest():{"owner":a.address,"role":"trader"}
                  for t,a in zip(tokens,actors)}
    expiry = int(time.time()) + 120
    with tempfile.TemporaryDirectory() as tmp:
        book = Book(Path(tmp)/"goal.db",os.urandom(32),"goal-demo-v1",
                    {seller:{"WHSK":110}, **{b:{"USDT":7000} for b in buyers}},
                    leg_cost=1,operator_cost=3,profit=2)
        client = TestClient(create_app(book,principals))
        def post(path, body, index=0):
            response = client.post(path,json=body,headers={"Authorization":"Bearer "+tokens[index]})
            response.raise_for_status()
            return response.json()
        for i,actor in enumerate(actors):
            order = Mandate(scope=book.scope,owner=actor.address,account=actor.address,
                    asset="WHSK",side="SELL" if i==0 else "BUY",lots=100 if i==0 else 50,
                    limitMicroUSDTPerLot=100 if i==0 else 120,maxCost=30,maxFee=10,
                    minimumImprovement=1,approvedPeers=buyers if i==0 else [seller],
                    minimumRemainingLots=10 if i==0 else 0,partial=False,expiry=expiry,
                    nonce="0x"+os.urandom(32).hex(),salt="0x"+os.urandom(32).hex(),
                    settlement="MOCK",benchmark="SIGNED_LIMIT")
            signature=actor.sign_message(encode_defunct(primitive=order.digest)).signature
            key=post("/orders",{"order":order.model_dump(),"signature":"0x"+signature.hex()},i)["orderId"]
            if i==0:
                primary=key
        goals=[post("/goals/preview",dict(targetMicroUSDT=v,deadline=expiry)) for v in (10000,20000)]
        path="/orders/"+primary
        preview=post(path+"/preview",{})
        settled=post(path+"/settle",{k:preview[k] for k in ("planHash","expires")})
        assert settled["status"]=="MOCK_SETTLED" and [g["status"] for g in goals]==["FEASIBLE","SHORTFALL"]
        return dict(evidence="DEDICATED_MOCK_LEDGER",goals=[{k:g[k] for k in ("status","shortfallMicroUSDT")} for g in goals],
                    sellerLots=settled["own"]["lots"],sellerNetMicroUSDT=settled["own"]["cashDelta"],
                    sellerImprovementVsSignedLimit=settled["own"]["improvement"],settlement=settled["status"])


if __name__=="__main__":
    print(json.dumps(run(),indent=2))
