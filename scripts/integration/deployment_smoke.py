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
        def get(path, headers=None):
            req=urllib.request.Request("http://"+address+path,headers=headers or {})
            return urllib.request.urlopen(req, timeout=10)

        with get("/") as page:
            assert b"HSK Dual-Market" in page.read()
            assert page.headers["X-Content-Type-Options"] == "nosniff"
        with get("/institution-api/session", {"Authorization": "Bearer " + token}) as response:
            assert json.load(response)["role"] == "viewer"
            assert response.headers["Cache-Control"] == "no-store"
        try:
            get("/institution-api/session").close()
        except urllib.error.HTTPError as error:
            assert error.code == 401
            assert error.headers["Cache-Control"] == "no-store"
        else:
            raise AssertionError("Institutional session accepted an unauthenticated request")
        with get("/engine/health") as response:
            assert json.load(response)["network"] == "MAINNET"
        print("PASS both trading services through one release gateway")



if __name__=="__main__":
    run()
