"""Capture sanitized agent review results from isolated synthetic ledgers."""

import argparse
import hashlib
import json
import os
import secrets
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient

from backend.app.agent.orchestrator import configured
from backend.app.api.main import create_app as retail_app
from backend.app.institutional.book import Book, Mandate
from backend.app.institutional.service import create_app as institution_app
from backend.tests.conftest import sign, terms


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def bearer(token):
    return {"Authorization": "Bearer " + token}


def request_json(client, path, body, headers=None):
    response = client.post(path, json=body, headers=headers)
    if not response.is_success:
        raise RuntimeError(f"Synthetic fixture request {path}: HTTP {response.status_code}")
    return response.json()


def summarize(view, *, scripted):
    tools = [{"name": tool["name"], "status": tool["status"]} for tool in view["tools"]]
    summary = {
        "decision": view["decision"],
        "plannerError": view["plannerError"],
        "llmCalls": 0 if scripted else view["llmCalls"],
        "tools": tools,
        "executionAuthorized": view["executionAuthorized"],
    }
    if scripted:
        summary["scriptedResponses"] = view["llmCalls"]
    else:
        summary.update(tokens=view["tokens"], latencyMs=view["latencyMs"])
    return summary


def scripted_responses(names):
    def respond(messages, _tools, _timeout):
        index = sum(message["role"] == "tool" for message in messages)
        if index == len(names):
            return {"content": '{"decision":"REVIEW_PLAN"}'}, {}
        return {"tool_calls": [{
            "id": str(index), "type": "function",
            "function": {"name": names[index], "arguments": "{}"},
        }]}, {}

    return respond


def review(client, order_id, token, patch_target, names):
    body = {"intent": "review", "orderId": order_id}
    headers = bearer(token)
    with patch(patch_target, lambda: configured(include_local=True)):
        observed = request_json(client, "/agent/review", body, headers)
    with patch(patch_target, lambda: scripted_responses(names)):
        replay = request_json(client, "/agent/review", body, headers)
    return {
        "provider": summarize(observed, scripted=False),
        "scriptedProtocol": summarize(replay, scripted=True),
    }


def retail_review(directory):
    token = secrets.token_urlsafe(32)
    with patch.dict(os.environ, {"HSK_RETAIL_AGENT_TOKEN_SHA256": digest(token)}):
        app = retail_app("sqlite:///" + str(directory / "retail.db"), mode="MOCK", run_worker=False)
        with TestClient(app) as client:
            for sell in (False, True):
                owner = Account.create()
                order = terms(owner, sell, allowAutoExecution=False)
                saved = request_json(client, "/orders", sign(owner, order).model_dump())
            return review(
                client, saved["orderId"], token, "backend.app.api.main.configured",
                ("optimize_order", "verify_fee_recovery", "validate_plan"),
            )


def institution_review(directory):
    seller, buyer = Account.create(), Account.create()
    scope = "synthetic-review"
    book = Book(
        directory / "institution.db", secrets.token_bytes(32), scope,
        {seller.address: {"WHSK": 100}, buyer.address: {"USDT": 20000}},
        leg_cost=1, operator_cost=2,
    )
    tokens = {owner.address: secrets.token_urlsafe(32) for owner in (seller, buyer)}
    principals = {digest(token): {"owner": owner, "role": "trader"} for owner, token in tokens.items()}
    with TestClient(institution_app(book, principals)) as client:
        for owner, peer, side, price in ((buyer, seller, "BUY", 120), (seller, buyer, "SELL", 100)):
            order = Mandate(
                scope=scope, owner=owner.address, account=owner.address, asset="WHSK",
                side=side, lots=100, limitMicroUSDTPerLot=price, maxCost=10, maxFee=5,
                minimumImprovement=1, approvedPeers=[peer.address], minimumRemainingLots=0,
                partial=False, expiry=int(time.time()) + 600, nonce="0x" + secrets.token_hex(32),
                salt="0x" + secrets.token_hex(32), settlement="MOCK", benchmark="SIGNED_LIMIT",
            )
            signature = owner.sign_message(encode_defunct(primitive=order.digest)).signature
            saved = request_json(
                client, "/orders", {"order": order.model_dump(), "signature": "0x" + signature.hex()},
                bearer(tokens[owner.address]),
            )
        return review(
            client, saved["orderId"], tokens[seller.address], "backend.app.institutional.service.configured",
            ("optimize_private_order", "validate_plan"),
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    chat = configured(include_local=True)
    provider = "NOT_CONFIGURED" if chat is None else "LOCAL_COMPATIBLE_API" if chat.compatible else "OLLAMA"
    env = {
        "HSK_NETWORK": "MOCK", "HSK_ACTION_MODE": "SIMULATION", "HSK_ORDER_LOG": "",
        "AGENT_MAX_RUNTIME": "45", "AGENT_MAX_EXECUTION_STEPS": "5",
        "AGENT_MAX_TOOL_CALLS": "5", "LLM_TIMEOUT": "20",
    }
    with TemporaryDirectory() as tmp, patch.dict(os.environ, env):
        directory = Path(tmp)
        evidence = {
            "fixture": "synthetic local orders", "provider": provider,
            "retail": retail_review(directory), "institutional": institution_review(directory),
        }
    serialized = json.dumps(evidence, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(serialized, encoding="utf-8")
    print(serialized, end="")


if __name__ == "__main__":
    main()
