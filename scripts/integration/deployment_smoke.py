"""Build both release services, exercise loopback HTTP, then remove this run's disposable stacks."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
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
                   HSK_PRIVATE_PORT="0",HSK_WEB_PORT="0")
        def stack(file, service, container_port, path, headers=None):
            base = ["docker","compose","-p","hskcheck"+secrets.token_hex(5),"-f",file]
            def call(*args):
                return subprocess.check_output([*base,*args],cwd=ROOT,env=env,text=True)
            cleanup.callback(call,"down","-v","--remove-orphans")
            call("up","--build","--wait","--wait-timeout","90","-d")
            address = call("port",service,container_port).strip()
            req = urllib.request.Request("http://"+address+path,headers=headers or {})
            with urllib.request.urlopen(req,timeout=10) as r:
                return json.load(r)
        assert stack("compose.institution.yml","private-api","8770","/session",
                     {"Authorization":"Bearer "+token})["role"]=="viewer"
        assert stack("compose.readonly.yml","web","5173","/engine/health")["network"]=="MAINNET"
        print("PASS institution authenticated session and mainnet read-only API through release nginx")


if __name__=="__main__":
    run()
