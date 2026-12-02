"""Opt-in model smoke against a synthetic retail book. The run has no submission tool."""
import json
import secrets
from tempfile import TemporaryDirectory
from pathlib import Path
from eth_account import Account
from fastapi.testclient import TestClient
from unittest.mock import patch
from backend.app.agent.orchestrator import configured
from backend.app.api.main import create_app
from backend.tests.conftest import sign, terms
import hashlib
import os


def run():
    def model_client():
        return configured(include_local=True)

    if model_client() is None:
        return {"status":"BLOCKED","llmCalls":0,"reason":"MODEL_NOT_CONFIGURED"}
    token = secrets.token_urlsafe(32)
    env = {"HSK_NETWORK":"MOCK","HSK_ACTION_MODE":"SIMULATION",
           "HSK_RETAIL_AGENT_TOKEN_SHA256": hashlib.sha256(token.encode()).hexdigest()}
    with TemporaryDirectory() as tmp, patch.dict(os.environ,env):
        app = create_app("sqlite:///"+str(Path(tmp)/"model.db"),mode="MOCK",run_worker=False, model_client=model_client)
        client = TestClient(app)
        for sell in (False,True):
            actor = Account.create()
            order = terms(actor,sell,allowAutoExecution=False)
            registered = client.post("/orders",json=sign(actor,order).model_dump())
            registered.raise_for_status()
        response=client.post("/agent/review",json={"intent":"review","orderId":registered.json()["orderId"]},
                             headers={"Authorization":"Bearer "+token})
        response.raise_for_status()
        result=response.json()
        success = not result["plannerError"] and result["llmCalls"]>1 and bool(result["tools"])
        return dict(status="PASS" if success else "FAIL", tools=[t["name"] for t in result["tools"]],
                    **{k:result[k] for k in ("decision","plannerError","latencyMs","llmCalls","tokens")})


if __name__=="__main__":
    result=run()
    print(json.dumps(result))
    raise SystemExit(1 if result["status"]=="FAIL" else 0)
