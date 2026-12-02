"""Run a disposable fork UI and a separately seeded institutional service on loopback."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]


def stop(child):
    if child.poll() is None:
        child.send_signal(signal.SIGINT)
        try:
            child.wait(timeout=15)
        except subprocess.TimeoutExpired:
            os.killpg(child.pid,signal.SIGTERM)
            child.wait(timeout=10)


def run(check):
    ui = int(os.getenv("HSK_FORK_UI_PORT","5189"))
    private = int(os.getenv("HSK_PRIVATE_PORT","8770"))
    ports = [ui, private, int(os.getenv("HSK_FORK_RPC_PORT", "8754")), int(os.getenv("HSK_FORK_API_PORT", "8767"))]
    with ExitStack() as sockets:
        for port in ports:
            listener=sockets.enter_context(socket.socket())
            listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            listener.bind(("127.0.0.1",port))
    with ExitStack() as children:
        commands = [["-m","scripts.demo.private_goal","--serve"],["scripts/integration/fork_app.py"]]
        processes = []
        for command in commands:
            child = subprocess.Popen([sys.executable,*command],cwd=ROOT,start_new_session=True)
            children.callback(stop,child)
            processes.append(child)
        deadline = time.monotonic()+120
        ready = False
        while True:
            if any(child.poll() is not None for child in processes):
                raise RuntimeError("WORKSPACE_SERVICE_EXITED")
            if not ready:
                try:
                    with urlopen(f"http://127.0.0.1:{ui}/institution-api/health", timeout=2) as res:
                        assert json.load(res)["settlement"]=="MOCK"
                    with urlopen(f"http://127.0.0.1:{ui}/engine/health", timeout=2) as res:
                        assert json.load(res)["network"]=="MAINNET_FORK"
                    with urlopen(f"http://127.0.0.1:{ui}/engine/institutional/execution", timeout=2) as res:
                        assert json.load(res)["network"] == "Local EVM"
                    ready = True
                    print(f"Retail and Institutional ready at http://127.0.0.1:{ui}/",flush=True)
                except (URLError,TimeoutError,ValueError):
                    if time.monotonic()>deadline:
                        raise RuntimeError("WORKSPACE_STARTUP_TIMEOUT") from None
            if ready and check:
                return
            time.sleep(1)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--check",action="store_true")
    try:
        run(parser.parse_args().check)
    except KeyboardInterrupt:
        pass
