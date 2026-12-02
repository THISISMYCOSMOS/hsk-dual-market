import concurrent.futures
import hashlib
import json
import os
import sqlite3
import time
from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient
from nacl.public import PublicKey, SealedBox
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
    order_ref = {"context": "institution", "orderId": orders[0]}
    assert c.post("/agent/order-monitor", json=order_ref).status_code == 401
    assert c.post("/agent/order-monitor", json=order_ref, headers=header(3)).status_code == 404
    watched = c.post("/agent/order-monitor", json=order_ref, headers=header(0))
    assert watched.headers["cache-control"] == "no-store"
    assert watched.json()["state"] == "OPEN" and not watched.json()["terminal"]
    assert watched.json()["facts"]["Remaining quantity"] == "100 WHSK lots"
    chat = {**order_ref, "text": "왜 999개가 미체결이야?"}
    assert c.post("/agent/order-chat", json=chat).status_code == 401
    assert c.post("/agent/order-chat", json=chat, headers=header(3)).status_code == 404
    result = c.post("/agent/order-chat", json=chat, headers=header(0)).json()
    assert "대기 중" in result["explanation"] and "999" not in result["explanation"]
    assert result["facts"]["Suggested next step"] == "Review the order conditions"
    assert result["llmCalls"] == 0 and result["proposals"] == {}
    account_chat = {"context": "institution", "text": "지갑 잔액 알려줘"}
    wallet = c.post("/agent/order-chat", json=account_chat, headers=header(0)).json()
    assert wallet["facts"] == {"Source": "MOCK_LEDGER", "USDT balance": "0", "WHSK inventory (lots)": "110"}
    funding_chat = {**account_chat, "text": "목표 1,200 USDT까지 얼마 필요해?", "goalDeadline": int(time.time()) + 60}
    funding = c.post("/agent/order-chat", json=funding_chat, headers=header(0)).json()
    assert funding["facts"]["Target (USDT)"] == "1200"
    assert funding["facts"]["Available cash (USDT)"] == "0"
    assert funding["facts"]["Eligible projected fills"] == "1"
    assert funding["facts"]["Projected WHSK sales (lots)"] == "100"
    assert float(funding["facts"]["Shortfall (USDT)"]) < 1200
    assert c.post("/agent/order-chat", json=account_chat, headers=header(0)).json()["facts"] == wallet["facts"]
    with book.transaction() as db:
        assert db.execute("SELECT count(*) FROM proposals").fetchone()[0] == 0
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


def test_sealed_automatic_order_rechecks_pending_and_requires_both_signatures(tmp_path):
    seller, buyer = (Account.create() for _ in range(2))
    scope = "sealed-automatic"
    book = Book(
        tmp_path / "automatic.db", os.urandom(32), scope,
        {seller.address: {"WHSK": 200}, buyer.address: {"USDT": 40000}},
        leg_cost=1, operator_cost=1,
    )
    seller_token, buyer_token = "fixture-seller", "fixture-buyer"
    principals = {
        hashlib.sha256(token.encode()).hexdigest(): {"owner": owner.address, "role": "trader"}
        for token, owner in [(seller_token, seller), (buyer_token, buyer)]
    }
    client = TestClient(create_app(book, principals))
    seller_headers = {"Authorization": "Bearer " + seller_token}
    buyer_headers = {"Authorization": "Bearer " + buyer_token}

    def sign(owner, peer, side, auto, price=None, account=None):
        mandate = Mandate(
            scope=scope, owner=owner.address, account=account or owner.address, asset="WHSK",
            side=side, lots=100, limitMicroUSDTPerLot=price or (120 if side == "BUY" else 100),
            maxCost=10, maxFee=5, minimumImprovement=1, approvedPeers=[peer.address],
            minimumRemainingLots=0, partial=False, expiry=int(time.time()) + 120,
            nonce="0x" + os.urandom(32).hex(), salt="0x" + os.urandom(32).hex(),
            settlement="MOCK", benchmark="SIGNED_LIMIT", autoMatch=auto,
        )
        signature = owner.sign_message(encode_defunct(primitive=mandate.digest)).signature
        return {"order": mandate.model_dump(exclude_none=True), "signature": "0x" + signature.hex()}

    def pack(headers, signed):
        public = client.get("/session", headers=headers).json()["publicKey"]
        return {"ciphertext": SealedBox(PublicKey(bytes.fromhex(public))).encrypt(json.dumps(signed).encode()).hex()}

    signed_sale = sign(seller, buyer, "SELL", True)
    assert client.post("/orders", json=signed_sale, headers=seller_headers).status_code == 409
    sealed_sale = pack(seller_headers, signed_sale)
    ciphertext = bytes.fromhex(sealed_sale["ciphertext"])
    altered = {"ciphertext": (ciphertext[:-1] + bytes([ciphertext[-1] ^ 1])).hex()}
    assert client.post("/orders/encrypted", json=altered, headers=seller_headers).status_code == 422
    unsigned_sale = pack(seller_headers, {**signed_sale, "signature": "0x" + "00" * 65})
    assert client.post("/orders/encrypted", json=unsigned_sale, headers=seller_headers).status_code == 409
    unapproved_account = sign(seller, buyer, "SELL", True, account=buyer.address)
    assert client.post("/orders/encrypted", json=pack(seller_headers, unapproved_account), headers=seller_headers).status_code == 409
    assert client.post("/orders/encrypted", json=sealed_sale, headers=buyer_headers).status_code == 409
    sale = client.post("/orders/encrypted", json=sealed_sale, headers=seller_headers).json()["orderId"]
    sale_path = "/orders/" + sale
    manual = client.post("/orders", json=sign(buyer, seller, "BUY", None), headers=buyer_headers).json()["orderId"]
    assert client.get(sale_path, headers=seller_headers).json()["status"] == "PENDING"
    assert client.get(sale_path, headers=buyer_headers).status_code == 404

    # A mandate stored before the wallet-binding check cannot take part in a fill.
    with book.transaction() as conn:
        fields = sign(buyer, seller, "BUY", True, account=seller.address)["order"]
        legacy = "0x" + Mandate(**fields).digest.hex()
        book.put(conn, legacy, "order", {"order": fields, "remaining": 100, "fills": []})
    assert client.post(sale_path + "/preview", headers=seller_headers).json()["own"]["lots"] == 100
    assert client.post("/orders/" + legacy + "/preview", headers=buyer_headers).json()["status"] == "NO_ELIGIBLE_PLAN"

    sealed_purchase = pack(buyer_headers, sign(buyer, seller, "BUY", True))
    purchase = client.post("/orders/encrypted", json=sealed_purchase, headers=buyer_headers).json()["orderId"]
    assert client.post("/orders/encrypted", json=sealed_purchase, headers=buyer_headers).status_code == 409
    seller_view = client.get(sale_path, headers=seller_headers).json()
    buyer_view = client.get("/orders/" + purchase, headers=buyer_headers).json()
    assert seller_view["status"] == buyer_view["status"] == "FILLED"
    assert seller_view["fills"][0]["tradeId"] == buyer_view["fills"][0]["tradeId"]
    assert buyer_view["fills"][0]["owner"] == buyer.address
    assert client.get("/orders/" + legacy, headers=buyer_headers).json()["remaining"] == 100
    assert client.get("/orders/" + manual, headers=buyer_headers).json()["remaining"] == 100

    older_orders = []
    with book.transaction() as conn:
        # Represent compatible residual orders from an earlier intake.
        for owner, peer, side in [(seller, buyer, "SELL"), (buyer, seller, "BUY")]:
            fields = sign(owner, peer, side, True)["order"]
            identity = "0x" + Mandate(**fields).digest.hex()
            book.put(conn, identity, "order", {"order": fields, "remaining": 100, "fills": []})
            older_orders.append(identity)
    unrelated = pack(seller_headers, sign(seller, buyer, "SELL", True, price=200))
    assert client.post("/orders/encrypted", json=unrelated, headers=seller_headers).status_code == 200
    for identity, headers in zip(older_orders, [seller_headers, buyer_headers]):
        assert client.get("/orders/" + identity, headers=headers).json()["status"] == "PENDING"
