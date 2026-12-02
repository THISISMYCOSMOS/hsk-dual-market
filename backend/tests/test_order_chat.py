import json
from backend.app.agent.order_chat import Request, respond


def test_korean_quantity_and_decimal_duration():
    assert respond(Request(context="retail", text="2만개로"))["proposals"] == {"amount": "20000"}
    result = respond(Request(context="retail", text="1.5시간으로"))
    assert result["proposals"] == {}
    assert result["question"]


def test_bad_model_numbers_are_not_proposed():
    def chat(messages, tools, timeout, **kwargs):
        data = dict(amount="2", hours="5", price=None, side=None, allowPartial=None, allowDex=None,
                    fee=None, serviceFee=None, saving=None, allowAutoExecution=None, question=None, unsupported=None)
        return {"content": json.dumps(data)}, {"total_tokens": 10}
    result = respond(Request(context="retail", text="2만개 1.5시간"), chat)
    assert result["proposals"] == {}
    assert result["question"]


def test_model_cannot_apply_unsupported_fields():
    def chat(messages, tools, timeout, **kwargs):
        data = dict(amount=None, hours=None, price=None, side=None, allowPartial=True, allowDex=None,
                    fee=None, serviceFee=None, saving=None, allowAutoExecution=None, question=None, unsupported=None)
        return {"content": json.dumps(data)}, {}
    result = respond(Request(context="institution", text="부분 체결 허용"), chat)
    assert result["proposals"] == {}
    assert result["unsupported"]
