"""Explicit local operator authorization for scoped USD/HKD test settlements.

The execution code only lets this browser session use the operator's relayer. The trade itself
settles only with the institution's own EIP-712 mandate signature, sealed inside the order.
"""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from ..trace import optional_trace
import secrets
from threading import Lock
from fastapi import HTTPException


class DemoRelay:
    def __init__(self, network, submit, recover, sides, settlement=None, validate=None):
        self.network, self.submit, self.recover = network, submit, recover
        self.settlement = settlement
        # Checks the institution's mandate signature before the one-shot slot is used.
        self.validate = validate
        self.code = secrets.token_urlsafe(24)
        self.lock = Lock()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.available_sides = set(sides)
        self.jobs = {}
        self.released = set()

    def authorize(self, code, token):
        if not secrets.compare_digest(code, self.code):
            raise ValueError("EXECUTION_AUTHORITY_REQUIRED")
        relay = self

        class Authorized:
            network = relay.network

            def check(self, taker, keys=None, approval=None):
                with relay.lock:
                    self._check(taker, keys, approval)

            def _check(self, taker, keys, approval):
                if (
                    token in relay.jobs
                    or taker.side not in relay.available_sides
                    or taker.qty != 10000
                    or not (approval or {}).get("signature")
                    or (
                        relay.network != "Local EVM"
                        and (taker.asset, taker.quoteCurrency) != ("USD", "HKD")
                    )
                ):
                    raise ValueError("ONE_SHOT_SCOPE")
                if relay.validate:
                    relay.validate(taker, keys, approval)

            def start(self, taker, plan, keys, summary, approval):
                with relay.lock:
                    self._check(taker, keys, approval)

                    def settle():
                        with optional_trace(
                            relay.network, sha256(token.encode()).hexdigest()
                        ):
                            return relay.submit(taker, plan, keys, summary, approval)

                    future = relay.pool.submit(settle)
                    relay.available_sides.remove(taker.side)
                    relay.jobs[token] = (summary, future)

        return Authorized()

    def result(self, authorization):
        with self.lock:
            job = (
                self.jobs.get(authorization[7:])
                if authorization.startswith("Bearer ")
                else None
            )
        if not job:
            raise HTTPException(404, "NO_SETTLEMENT")
        result, future = job
        if not future.done():
            receipt = {"status": "Submitting"}
        else:
            try:
                receipt = future.result()
            except Exception:
                try:
                    receipt = self.recover(result["side"]) or {"status": "Failed"}
                except Exception:
                    receipt = {"status": "Submitting"}
                if receipt["status"] == "Failed":
                    # Recovery found nothing on chain: the one-shot side was not spent.
                    with self.lock:
                        if authorization[7:] not in self.released:
                            self.released.add(authorization[7:])
                            self.available_sides.add(result["side"])
        status = receipt["status"]
        values = (
            {} if status == "Confirmed" else dict(total=None, seller=None, buyer=None)
        )
        return (
            result
            | values
            | dict(
                status=status,
                details=result["details"]
                | {"settlement": self.network, "execution": status, **receipt},
            )
        )
