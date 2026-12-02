"""Build both release services, exercise loopback HTTP, then remove this run's disposable stacks."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import urllib.error
import urllib.request
from contextlib import ExitStack

ROOT = Path(__file__).resolve().parents[2]


def run():
    with ExitStack() as cleanup:
        folder = Path(cleanup.enter_context(tempfile.TemporaryDirectory()))
        key, config = folder/"key", folder/"config.json"
        key.write_text(secrets.token_hex(32))
        token = secrets.token_urlsafe(32)
        owner = "0x" + "01" * 20
        config.write_text(json.dumps(dict(scope="release-smoke",balances={owner:{}},legCost=0,operatorCost=0,minimumProfit=0,
                          principals={hashlib.sha256(token.encode()).hexdigest():dict(owner=owner,role="viewer")})))
        env = dict(os.environ, HSK_INSTITUTION_CONFIG=str(config), HSK_INSTITUTION_KEY_FILE=str(key),
                   HSK_WEB_PORT="0")
        base = ["docker","compose","-p","hskcheck"+secrets.token_hex(5),"-f","compose.readonly.yml",
                "-f","compose.institution.yml"]
        def call(*args):
            return subprocess.check_output([*base,*args],cwd=ROOT,env=env,text=True)
        cleanup.callback(call,"down","-v","--remove-orphans")
        call("up","--build","--wait","--wait-timeout","90","-d")
        address = call("port","web","5173").strip()
        def request(path, headers=None, payload=None):
            req=urllib.request.Request(
                "http://"+address+path,
                headers=headers or {},
                data=None if payload is None else json.dumps(payload).encode(),
            )
            return urllib.request.urlopen(req, timeout=10)

        with request("/") as page:
            assert b"HSK Dual-Market" in page.read()
            assert page.headers["X-Content-Type-Options"] == "nosniff"
        with request("/institution-api/session", {"Authorization": "Bearer " + token}) as response:
            assert json.load(response)["role"] == "viewer"
            assert response.headers["Cache-Control"] == "no-store"
        try:
            request("/institution-api/session").close()
        except urllib.error.HTTPError as error:
            assert error.code == 401
            assert error.headers["Cache-Control"] == "no-store"
        else:
            raise AssertionError("Institutional session accepted an unauthenticated request")
        with request("/engine/health") as response:
            assert json.load(response)["network"] == "MAINNET"
        with request("/engine/agent/status") as response:
            state = json.load(response)
            assert state["mode"] == "READ_ONLY" and state["broadcastEnabled"] is False
            assert state["chainId"] == 177 and state["mainnetBroadcastEnabled"] is False
        order = {
            "maker": owner,
            "tokenIn": "0xb210d2120d57b758ee163cffb43e73728c471cf1",
            "tokenOut": "0xf1b50ed67a9e2cc94ad3c477779e2d4cbfff9029",
            "kind": "EXACT_IN", "fixedAmount": "1000000000000000000",
            "limitAmount": "80000", "nonce": "1", "expiry": "4102444800",
            "timing": "LIMIT", "allowPartial": False, "allowDex": False,
            "allowFallback": False, "priority": "SAVINGS", "maxCost": "1000",
            "allowAutoExecution": True, "maxServiceFee": "0", "minSaving": "1",
        }
        try:
            request("/engine/orders", {"Content-Type": "application/json"},
                {"order": order, "signature": "0x" + "00" * 65}).close()
        except urllib.error.HTTPError as error:
            assert error.code == 403 and json.load(error)["detail"] == "ORDER_REGISTRATION_DISABLED"
        else:
            raise AssertionError("Read-only release gateway accepted an order")
        with request("/engine/orders") as response:
            assert json.load(response) == []
        with request("/institution-api/health") as response:
            assert json.load(response)["status"] == "ok"
        try:
            request("/engine/institutional/execution").close()
        except urllib.error.HTTPError as error:
            assert error.code == 404
        else:
            raise AssertionError("Local settlement was exposed through the release gateway")
        print("PASS both trading services through one release gateway")



if __name__=="__main__":
    run()
