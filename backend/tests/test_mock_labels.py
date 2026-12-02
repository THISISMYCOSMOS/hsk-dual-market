"""R4 D1/D2: the retail result API reports the real mode, labels mock fills and never shows a
receipt that does not exist; a resting order with no run is Pending."""

from conftest import sign, terms
from fastapi.testclient import TestClient


def place(api, actor, sell):
    reply = api.post("/orders", json=sign(actor, terms(actor, sell)).model_dump())
    assert reply.status_code == 200, reply.text
    return reply.json()["orderId"]


def fill(app, actors):
    api = TestClient(app)
    ids = [place(api, actors[0], True), place(api, actors[1], False)]
    worker = app.state.worker
    for _ in range(5):
        worker.step()
    return api, ids


def test_mock_fill_is_labelled_mock_without_receipt_or_hash(app, actors):
    api, ids = fill(app, actors)
    for order_id in ids:
        assert api.get("/orders/" + order_id).json()["status"] == "FILLED"
        result = api.get("/retail/orders/" + order_id + "/result").json()
        assert result["mode"] == "Mock"  # was the hardcoded "HSK Fork"
        assert result["status"] == "Mock fill"  # was "Failed"
        assert result["legs"] and result["total"] is not None
        assert "txHash" not in result["details"] and "gasUsed" not in result["details"]
        assert result["details"]["execution"] == "Mock fill, no chain transaction"


def test_order_view_marks_a_mock_fill(app, actors):
    api, ids = fill(app, actors)
    assert api.get("/orders/" + ids[0]).json()["fillKind"] == "MOCK"
    listed = {row["orderId"]: row for row in api.get("/orders").json()}
    assert listed[ids[0]]["fillKind"] == "MOCK"


def test_open_order_without_a_run_is_pending_not_submitting(app, actors):
    api = TestClient(app)
    order_id = place(api, actors[0], True)
    assert api.get("/orders/" + order_id).json()["status"] == "OPEN"
    result = api.get("/retail/orders/" + order_id + "/result").json()
    assert result["status"] == "Pending"
    assert result["mode"] == "Mock"
