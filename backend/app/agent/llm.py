"""One OpenAI-compatible chat client for the agent roles.

Order per call is ORDER[task] (default: primary 8 s -> local 10 s -> rule result). No retries.
After a 429 from the primary, the primary is skipped for COOLDOWN_SECONDS (process-wide).
The LLM only proposes text; nothing here executes anything. The API key is read
from the environment at call time and is never stored, logged or returned.
"""

import json
import os
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from urllib.parse import urlparse

import httpx

DEFAULT_PRIMARY_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
DEFAULT_PRIMARY_MODEL = "gemini-flash-lite-latest"
DEFAULT_LOCAL_URL = "http://127.0.0.1:8080/v1"
# Gemini flash-lite latency measured with a 20 s limit: p50 2.2 s, p90 5.1 s, max 12.7 s; 7 of 33 calls took over 4 s
PRIMARY_TIMEOUT = 8.0
LOCAL_TIMEOUT = 10.0
# Gemini counts its hidden reasoning tokens against max_tokens: monitor at 20 was cut off after 3 visible tokens
MAX_TOKENS = {"intent": 120, "monitor": 80, "explain": 160}
CACHE_SIZE = 256
MAX_WAITING = 4
LABEL = {"primary": "gemini", "local": "local"}
# The one place that decides which provider answers first, per task. Every caller uses it, so moving a task to
# local-first is a one-line change here (for example "monitor": ("local", "primary")). A sensitive call still
# drops the primary whatever this says.
ORDER = {"intent": ("primary", "local"), "monitor": ("primary", "local"), "explain": ("primary", "local")}
COOLDOWN_SECONDS = 60.0
LOOPBACK = ("127.0.0.1", "localhost", "::1")


def config():
    return dict(
        primary_url=os.getenv("HSK_LLM_PRIMARY_URL") or DEFAULT_PRIMARY_URL,
        primary_model=os.getenv("HSK_LLM_PRIMARY_MODEL") or DEFAULT_PRIMARY_MODEL,
        local_url=os.getenv("HSK_LLM_LOCAL_URL") or DEFAULT_LOCAL_URL,
    )


def normalize(text):
    return " ".join(str(text).split())


@dataclass
class Reply:
    content: str | None = None
    source: str = "rule"  # "gemini" | "local" | "rule"
    calls: int = 0  # HTTP requests actually made
    busy: bool = False
    cached: bool = False
    latency_ms: int = 0
    usage: dict = field(default_factory=lambda: dict(prompt=0, completion=0))
    errors: list = field(default_factory=list)  # exception class names only
    # One entry per failed HTTP attempt: provider, error class, HTTP status (None when no response
    # arrived) and, for an empty answer, the finish reason. Never the key and never a response body.
    failures: list = field(default_factory=list)
    finish_reason: str | None = None  # of the answer that was returned ("stop", "length", ...)


class EmptyContent(ValueError):
    """The endpoint answered 200 but the message had no text."""

    def __init__(self, finish_reason=None):
        super().__init__("EMPTY")
        self.finish_reason = finish_reason


FINISH_REASONS = {"stop", "length", "content_filter", "tool_calls", "function_call"}


def loopback(url):
    """True only for a URL whose host is 127.0.0.1, localhost or ::1."""
    try:
        return urlparse(url).hostname in LOOPBACK
    except ValueError:
        return False


def endpoint(url):
    """(scheme, host class, port, path): 127.0.0.1, localhost and ::1 are one host class."""
    try:
        parts = urlparse(url.strip())
        host, port = (parts.hostname or "").lower(), parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    return scheme, "loopback" if host in LOOPBACK else host, port or {"http": 80, "https": 443}.get(scheme), parts.path.rstrip("/")


def same_url(a, b):
    """The same server, however it is spelled (alias hosts, default ports, trailing slash)."""
    first, second = endpoint(a), endpoint(b)
    if first is None or second is None:
        return a.strip().rstrip("/").lower() == b.strip().rstrip("/").lower()
    return first == second


_cooldown = dict(until=0.0)
_cooldown_lock = threading.Lock()


def reset_cooldown():
    with _cooldown_lock:
        _cooldown["until"] = 0.0


def start_cooldown():
    with _cooldown_lock:
        _cooldown["until"] = time.monotonic() + COOLDOWN_SECONDS


def cooling_down():
    with _cooldown_lock:
        return time.monotonic() < _cooldown["until"]


class LLM:
    def __init__(self, transport=None):
        self.transport = transport  # httpx transport, injected by tests
        self.cache = OrderedDict()
        self.lock = threading.Lock()
        self.gate = threading.Semaphore(1)
        self.waiting = 0

    def ask(self, task, messages, *, text, sensitive=False, schema=None, providers=None):
        providers = ORDER[task] if providers is None else providers
        started = time.monotonic()
        key = (task, normalize(text))
        with self.lock:
            hit = self.cache.get(key)
            if hit is not None:
                self.cache.move_to_end(key)
        if hit is not None:
            return Reply(hit.content, hit.source, cached=True, finish_reason=hit.finish_reason, usage=dict(prompt=0, completion=0))
        with self.lock:
            if self.waiting >= MAX_WAITING:
                return Reply(busy=True)
            self.waiting += 1
        self.gate.acquire()
        with self.lock:
            self.waiting -= 1
        try:
            reply = self.attempt(task, messages, sensitive, schema, providers)
        finally:
            self.gate.release()
        reply.latency_ms = round((time.monotonic() - started) * 1000)
        if reply.content is not None:
            with self.lock:
                self.cache[key] = reply
                self.cache.move_to_end(key)
                while len(self.cache) > CACHE_SIZE:
                    self.cache.popitem(last=False)
        return reply

    def attempt(self, task, messages, sensitive, schema, providers):
        cfg = config()
        reply = Reply()
        for name in providers:
            if name == "primary" and sensitive:
                continue  # institutional data never leaves the machine
            headers = {}
            if name == "primary":
                api_key = os.getenv("HSK_LLM_API_KEY")
                if not api_key:
                    continue
                if cooling_down():  # a recent 429: spend neither quota nor latency on the primary
                    reply.errors.append("cooldown")
                    reply.failures.append(dict(provider=LABEL[name], error="cooldown", status=None))
                    continue
                headers["Authorization"] = "Bearer " + api_key
                url, model, timeout = cfg["primary_url"], cfg["primary_model"], PRIMARY_TIMEOUT
            else:
                url, model, timeout = cfg["local_url"], "local", LOCAL_TIMEOUT
            if sensitive and (not loopback(url) or same_url(url, cfg["primary_url"])):
                continue  # a sensitive call only reaches this machine, never the primary URL
            body = {"model": model, "messages": messages, "temperature": 0, "max_tokens": MAX_TOKENS[task]}
            if schema:
                body["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": task, "strict": True, "schema": schema},
                }
            reply.calls += 1
            status = [None]
            try:
                raw = self.post(url.rstrip("/") + "/chat/completions", body, headers, timeout, status)
                data = json.loads(raw)
                choice = data["choices"][0]
                content = choice["message"]["content"]
                if not isinstance(content, str) or not content.strip():
                    finish = choice.get("finish_reason")
                    raise EmptyContent(finish if finish in FINISH_REASONS else None)
                usage = data.get("usage") or {}
                counts = dict(
                    prompt=int(usage.get("prompt_tokens") or 0), completion=int(usage.get("completion_tokens") or 0)
                )
            except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
                if name == "primary" and status[0] == 429:
                    start_cooldown()
                reply.errors.append(type(exc).__name__)
                failure = dict(provider=LABEL[name], error=type(exc).__name__, status=status[0])
                if isinstance(exc, EmptyContent) and exc.finish_reason:
                    failure["finishReason"] = exc.finish_reason
                reply.failures.append(failure)
                continue
            reply.usage = counts
            reply.content, reply.source = content, LABEL[name]
            reply.finish_reason = choice.get("finish_reason") if choice.get("finish_reason") in FINISH_REASONS else None
            return reply
        return reply

    def post(self, url, body, headers, timeout, status):
        """One POST whose wall-clock deadline covers connect, headers and every body chunk.

        httpx timeouts apply to single socket operations, so a server that trickles bytes could
        keep one call alive far past its limit. The request runs in a worker; the caller stops
        waiting at the deadline, and the worker abandons the body at its next chunk.
        """
        deadline = time.monotonic() + timeout
        box = {}

        def run():
            try:
                with httpx.Client(transport=self.transport, timeout=timeout, trust_env=False) as client:
                    with client.stream("POST", url, json=body, headers=headers) as response:
                        status[0] = response.status_code
                        response.raise_for_status()
                        parts = []
                        for chunk in response.iter_bytes():
                            if time.monotonic() >= deadline:
                                raise httpx.ReadTimeout("DEADLINE")
                            parts.append(chunk)
                        box["body"] = b"".join(parts)
            except BaseException as exc:  # handed to the caller, which re-raises it
                box["error"] = exc

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        worker.join(max(0.0, deadline - time.monotonic()))
        if worker.is_alive():
            raise httpx.ReadTimeout("DEADLINE")
        if "error" in box:
            raise box["error"]
        return box["body"]


def parse_json(content):
    """Return the decoded JSON object or None."""
    try:
        value = json.loads(content)
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None
