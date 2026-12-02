"""Same-origin chat sessions and one-time retail wallet ownership challenges."""

from collections import OrderedDict
from hashlib import sha256
import hmac
import re
import secrets
from threading import Lock
import time

from eth_account import Account
from eth_account.messages import encode_defunct
from pydantic import Field

from ..schemas.orders import Address, Model


COOKIE = "hsk_copilot"
TTL = 24 * 3600


class WalletChallenge(Model):
    walletAddress: Address


class WalletProof(WalletChallenge):
    signature: str = Field(pattern=r"^0x[0-9a-fA-F]{130}$")


class BrowserAccess:
    def __init__(self):
        self._key = secrets.token_bytes(32)
        self._lock = Lock()
        self._proofs = OrderedDict()
        self._wallets = OrderedDict()
        self._orders = OrderedDict()

    def _sign(self, raw):
        return hmac.new(self._key, raw.encode(), sha256).hexdigest()

    def session(self, request, response):
        raw, dot, signature = request.cookies.get(COOKIE, "").partition(".")
        if dot and re.fullmatch(r"[A-Za-z0-9_-]{32}:\d{1,12}", raw) and hmac.compare_digest(self._sign(raw), signature):
            identity, expiry = raw.split(":")
            if int(expiry) > time.time():
                return identity
        identity = secrets.token_urlsafe(24)
        raw = f"{identity}:{int(time.time()) + TTL}"
        response.set_cookie(COOKIE, raw + "." + self._sign(raw), max_age=TTL, httponly=True,
                            secure=request.url.scheme == "https", samesite="strict")
        return identity

    def _remember(self, mapping, key, value, limit):
        mapping[key] = value
        mapping.move_to_end(key)
        if len(mapping) > limit:
            mapping.popitem(last=False)

    def registered(self, browser, digest):
        with self._lock:
            self._remember(self._orders, digest, browser, 4096)

    def can_read(self, browser, digest, maker):
        with self._lock:
            wallet, until = self._wallets.get(browser, ("", 0))
            return self._orders.get(digest) == browser or wallet == maker.lower() and until > time.time()

    def wallet(self, browser):
        with self._lock:
            wallet, until = self._wallets.get(browser, ("", 0))
            return wallet or None if until > time.time() else None

    def challenge(self, browser, wallet):
        expires = int(time.time()) + 180
        message = (
            "OptiMarket order history verification\n\n"
            "Sign to let this browser read your order history. This cannot authorize a transaction.\n\n"
            f"Wallet: {wallet}\nNonce: {secrets.token_urlsafe(24)}\nExpires: {expires}"
        )
        with self._lock:
            self._remember(self._proofs, browser, (wallet, message, expires), 512)
        return message

    def verify(self, browser, wallet, signature):
        with self._lock:
            record = self._proofs.pop(browser, None)
        if record is None or record[0] != wallet or record[2] <= time.time():
            return False
        try:
            signer = Account.recover_message(encode_defunct(text=record[1]), signature=signature)
        except (ValueError, TypeError):
            return False
        if signer.lower() != wallet.lower():
            return False
        with self._lock:
            self._remember(self._wallets, browser, (wallet.lower(), time.time() + TTL), 512)
        return True
