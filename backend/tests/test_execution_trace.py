import json
from types import SimpleNamespace

import pytest

from backend.app.execution.authorized import check_team_pilot
from backend.app.trace import tracing, emit


def test_pilot_requires_enabled_reviewed_deployment_team_and_cap(monkeypatch):
    auth = SimpleNamespace(
        contract="contract",
        codeHash="hash",
        approvedWallets=["team"],
        maxWHSKRaw=11,
        participants=[SimpleNamespace(order=SimpleNamespace(maker="team"))],
    )
    monkeypatch.setenv("HSK_ENABLE_MAINNET_TRADING", "false")
    with pytest.raises(ValueError, match="MAINNET_TRADING_DISABLED"):
        check_team_pilot(auth)
    monkeypatch.setenv("HSK_ENABLE_MAINNET_TRADING", "true")
    monkeypatch.setenv("HSK_TEAM_SETTLEMENT", "contract")
    monkeypatch.setenv("HSK_TEAM_CODE_HASH", "wrong")
    with pytest.raises(ValueError, match="PILOT_DEPLOYMENT_MISMATCH"):
        check_team_pilot(auth)
    monkeypatch.setenv("HSK_TEAM_CODE_HASH", "hash")
    monkeypatch.setenv("HSK_TEAM_WALLETS", "team")
    monkeypatch.setenv("HSK_TEAM_MAX_WHSK_RAW", "10")
    with pytest.raises(ValueError, match="TEAM_PILOT_LIMIT"):
        check_team_pilot(auth)
    auth.maxWHSKRaw = 10
    check_team_pilot(auth)
    monkeypatch.setenv("HSK_TEAM_WALLETS", "anotherwallet")
    with pytest.raises(ValueError, match="TEAM_PILOT_LIMIT"):
        check_team_pilot(auth)


def test_trace_is_scoped_and_monotonic(capsys):
    emit("unused")
    with tracing("Local Fork", "abc"):
        emit("first")
        emit("second")
    emit("unused")
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [r["event"] for r in rows] == ["first", "second"]
    assert all(r["trace_id"] == "abc" and r["stage_ms"] >= 0 for r in rows)


def test_web_orders_append_real_engine_events_to_file(tmp_path, monkeypatch):
    from backend.app.api.retail import Preview, preview
    from backend.app.trace import prepare_order_log

    path = tmp_path / "auto-trade.jsonl"
    monkeypatch.setenv("HSK_ORDER_LOG", str(path))
    prepare_order_log()
    assert path.read_bytes() == b""
    for price in ("0.079", "1"):
        result = preview(
            Preview(mode="simulation", side="Sell", amount="1000", limitPrice=price)
        )
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        current = [row for row in rows if row["trace_id"] == rows[-1]["trace_id"]]
        assert current[0]["event"] == "ORDER_RECEIVED"
        assert current[-1]["status"] == result["status"]
        assert all(row["code"] and row["line"] > 0 for row in current)
        selected = any(r["event"] == "OPTIMAL_ROUTE_SELECTED" for r in current)
        assert selected == (result["status"] == "Route Found")
    assert len({row["trace_id"] for row in rows}) == 2


def test_browser_trade_publishes_file_with_completed_result(app, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    log = tmp_path / "orders.jsonl"
    monkeypatch.setenv("HSK_ORDER_LOG", str(log))
    with TestClient(app) as client:
        result = client.post("/retail/preview", json={
            "mode": "simulation", "amount": "1000", "scenario": "empty"
        }).json()
    rows = [json.loads(line) for line in log.read_text().splitlines()]
    assert len({row["trace_id"] for row in rows}) == 1
    assert result["total"] == 0 and result["legs"] == []
    assert any(r["event"] == "ORIGINAL_ROUTE_CALCULATED" for r in rows)
    assert rows[-1]["event"] == "RESULT_READY" and rows[-1]["fill_type"] == "NO_FILL"


def test_pending_legacy_plan_can_only_recover_previous_hash(tmp_path):
    from web3 import IPCProvider, Web3
    from backend.app.execution.journal import Journal

    journal = Journal(tmp_path / "submissions.db")
    node = SimpleNamespace(provider=IPCProvider(), eth=SimpleNamespace(chain_id=31337), client_version="Anvil")
    signer = SimpleNamespace(address="local-operator")
    tx = {"from": signer.address}
    plan = SimpleNamespace(arguments=(True,), plan_id=bytes(32), transaction=tx)
    with pytest.raises(ValueError, match="RETIRED_FALLBACK"):
        journal.submit_local(node, plan, tx, signer)
    with journal.connect() as conn:
        conn.execute("INSERT INTO submissions VALUES(?,?,?,?,?,?)", (
            Web3.to_hex(plan.plan_id), "31337", signer.address, "1", "previous-hash", "PENDING_CONFIRMATION"
        ))
    assert journal.submit_local(node, plan, tx, signer) == "previous-hash"
