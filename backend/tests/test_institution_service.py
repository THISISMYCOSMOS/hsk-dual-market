import concurrent.futures
import hashlib
import os
import sqlite3
import time
from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient
import pytest
from backend.app.institutional.book import Book, Mandate
from backend.app.institutional.service import create_app


def test_isolated_book_end_to_end(tmp_path):
    actors = [Account.create() for _ in range(4)]
    seller, first, second, outsider = (a.address for a in actors)
    path = tmp_path / "private.db"
    key = os.urandom(32)
    scope = "isolated-book"
    balances = {seller: {"WHSK": 110}, first: {"USDT": 9000}, second: {"USDT": 9000}, outsider: {}}
    book = Book(path, key, scope, balances, operator_cost=3, profit=2, leg_cost=1)
    ids = [a.address for a in actors]
    tokens = [os.urandom(32).hex() for _ in range(5)]
    principals = {hashlib.sha256(t.encode()).hexdigest(): {"owner": ids[min(i, 3)], "role": "trader" if i<4 else "viewer"}
                  for i,t in enumerate(tokens)}
    c = TestClient(create_app(book, principals))
    def header(i):
        return {"Authorization": "Bearer " + tokens[i]}
    orders = []
    for i in range(3):
        o = Mandate(scope=scope, owner=ids[i], account=ids[i], asset="WHSK", side="BUY" if i else "SELL",
                    lots=50 if i else 100, limitMicroUSDTPerLot=120 if i else 100, maxCost=50, maxFee=25,
                    minimumImprovement=1, approvedPeers=[seller] if i else [first,second], minimumRemainingLots=10 if not i else 0,
                    partial=False, expiry=int(time.time())+90, nonce="0x"+os.urandom(32).hex(), salt="0x"+os.urandom(32).hex(),
                    settlement="MOCK", benchmark="SIGNED_LIMIT")
        body = {"order":o.model_dump(), "signature":"0x"+actors[i].sign_message(encode_defunct(primitive=o.digest)).signature.hex()}
        assert c.post("/orders", json=body, headers=header(4)).status_code == 403
        assert c.post("/orders", json=body, headers=header(3)).status_code == 409
        r = c.post("/orders", json=body, headers=header(i))
        assert r.status_code == 200, r.text
        orders.append(r.json()["orderId"])
        assert c.post("/orders", json=body, headers=header(i)).status_code == 409
    assert c.get("/orders").status_code == 401
    assert c.get("/orders", headers=header(4)).json() == []
    for i, order_id in enumerate(orders):
        response = c.get("/orders", headers=header(i))
        assert [row["orderId"] for row in response.json()] == [order_id]
        assert response.headers["cache-control"] == "no-store"
    url = "/orders/" + orders[0]
    assert c.get(url, headers=header(3)).status_code == 404
    assert c.get(url).status_code == 401
    preview = c.post(url+"/preview", headers=header(0)).json()
    assert preview["own"]["lots"] == 100
    approval = {k:preview[k] for k in ("planHash","expires")}
    assert c.post(url+"/settle",headers=header(0),json={**approval,"expires":1}).status_code == 409
    goal = c.post("/goals/preview", headers=header(0), json={"deadline":int(time.time())+60,"targetMicroUSDT":99999}).json()
    assert goal["status"] == "SHORTFALL" and len(goal["steps"]) == 1
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        values = list(pool.map(lambda _: c.post(url+"/settle",headers=header(0),json=approval).json()["status"], range(2)))
    assert sorted(values) == ["MOCK_SETTLED","NO_ELIGIBLE_PLAN"]
    for i in range(3):
        view = c.get("/orders/"+orders[i], headers=header(i)).json()
        assert view["remaining"] == 0 and len(view["fills"]) == 1
        assert view["fills"][0]["owner"] == ids[i]
    assert seller.encode() not in path.read_bytes() and b"WHSK" not in path.read_bytes()
    with pytest.raises(ValueError):
        Book(path, os.urandom(32), scope, balances)
    with sqlite3.connect(path) as db:
        packed = db.execute("select data from records where id=?", (orders[0],)).fetchone()[0]
        db.execute("update records set data=? where id=?", (packed[:-1]+bytes([packed[-1]^1]),orders[0]))
    assert c.get(url,headers=header(0)).status_code == 409
