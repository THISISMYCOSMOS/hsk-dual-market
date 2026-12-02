from fastapi.testclient import TestClient
import pytest
from backend.app.api.main import create_app
from backend.app.network import configuration


def test_mainnet_readonly_hides_demo_and_rejects_local_registration(tmp_path,actors):
    from conftest import sign, terms
    app=create_app("sqlite:///"+str(tmp_path/"readonly.db"),"READ_ONLY",run_worker=False)
    api=TestClient(app)
    assert api.get("/health").json()["network"]=="MAINNET"
    assert api.post("/retail/preview",json={}).status_code==404
    assert api.post("/institutional/session",json={}).status_code==404
    assert api.post("/orders",json=sign(actors[0],terms(actors[0])).model_dump()).status_code==403


@pytest.mark.parametrize("network,action",[("MAINNET","SIMULATION"),("MAINNET","APPROVED_EXECUTION"),
                                           ("MAINNET_FORK","PREVIEW"),("TESTNET","PREVIEW"),("LOCAL","PREVIEW")])
def test_missing_adapter_cannot_fall_back_to_another_chain(monkeypatch,network,action):
    monkeypatch.setenv("HSK_NETWORK",network)
    monkeypatch.setenv("HSK_ACTION_MODE",action)
    with pytest.raises(ValueError):
        configuration()
