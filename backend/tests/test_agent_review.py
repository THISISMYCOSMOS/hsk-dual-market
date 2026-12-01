import asyncio
import json
from backend.app.agent.mcp_client import verify
from backend.app.agent.orchestrator import review


def test_multiturn_only_sends_status_and_enforces_decision():
    seen = []
    def model(messages, tools, timeout):
        seen.append(json.loads(json.dumps(messages)))
        if len(seen) <= 2:
            name = "optimize_order" if len(seen)==1 else "validate_plan"
            return {"tool_calls":[{"id":str(len(seen)), "type":"function","function":{"name":name, "arguments":"{}"}}]}, {"total_tokens":10}
        return {"content":'{"decision":"REVIEW_PLAN"}'}, {"total_tokens":5}
    private = lambda: ("CHECKED", {"neverSend":"test-private-raw-value", "lots":123456})
    result = review("institution","review", {"optimize_order":private,"validate_plan":private},model)
    assert result["llmCalls"] == 3 and result["tokens"] == 25 and result["decision"] == "REVIEW_PLAN"
    assert seen[-1][-1]["content"] == "CHECKED"
    assert "test-private" not in json.dumps(seen) and "123456" not in json.dumps(seen)
    assert not result["executionAuthorized"]
    forbidden = lambda *args: ({"tool_calls":[{"id":"1","function":{"name":"settle","arguments":"{}"}}]}, {})
    assert review("retail","review",{},forbidden)["plannerError"]
    assert review("retail","review",{},None)["llmCalls"] == 0
    invented = lambda *args: ({"content":'{"decision":"REVIEW_PLAN"}'}, {})
    assert review("institution","fees",{},invented)["decision"] == "NEEDS_DATA"


def test_real_stdio_mcp():
    assert asyncio.run(verify(5, 2, [3, 4])) == {"covered":True, "revenue":"7", "required":"7"}
    assert not asyncio.run(verify(5, 2, [3, 3]))["covered"]


def test_signed_plan_consumed_once(app,actors,monkeypatch):
    from eth_account.messages import encode_defunct
    from fastapi.testclient import TestClient
    from conftest import sign, terms
    import hashlib
    c = TestClient(app)
    token = "local-test"
    monkeypatch.setenv("HSK_RETAIL_AGENT_TOKEN_SHA256",hashlib.sha256(token.encode()).hexdigest())
    def model(messages,tools,timeout):
        if messages[-1]["role"]=="tool":
            return {"content":'{"decision":"REVIEW_PLAN"}'}, {}
        return {"tool_calls":[{"id":"1","type":"function","function":{"name":"validate_plan","arguments":"{}"}}]}, {}
    monkeypatch.setattr("backend.app.api.main.configured",lambda:model)
    for i in (1,0):
        o=terms(actors[i],i==0,allowAutoExecution=bool(i))
        primary=c.post("/orders",json=sign(actors[i],o).model_dump()).json()["orderId"]
    request={"orderId":primary,"intent":"review"}
    assert c.post("/agent/review",json=request).status_code==401
    view=c.post("/agent/review",json=request,headers={"Authorization":"Bearer "+token}).json()
    assert view["decision"]=="REVIEW_PLAN", view
    p=view["tools"][0]["data"]
    path="/agent/plans/"+str(p["planId"])+"/approve"
    msg=encode_defunct(primitive=bytes.fromhex(p["planHash"][2:]))
    def approve_as(actor):
        return c.post(path,json={"signature":"0x"+actor.sign_message(msg).signature.hex()})
    assert approve_as(actors[1]).status_code==409
    response=approve_as(actors[0])
    assert response.json()["status"]=="MOCK_SETTLED", response.text
    assert approve_as(actors[0]).status_code==409
