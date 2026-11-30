"""One OpenAI-compatible chat client for the agent roles.

Order per call: primary (4 s) -> local (10 s) -> rule result. No retries.
The LLM only proposes text; nothing here executes anything. The API key is read
from the environment at call time and is never stored, logged or returned.
"""

import json
import os
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field

import httpx

DEFAULT_PRIMARY_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
DEFAULT_PRIMARY_MODEL = "gemini-flash-lite-latest"
DEFAULT_LOCAL_URL = "http://127.0.0.1:8080/v1"
PRIMARY_TIMEOUT = 4.0
LOCAL_TIMEOUT = 10.0
MAX_TOKENS = {"intent": 120, "monitor": 20, "explain": 160}
CACHE_SIZE = 256
MAX_WAITING = 4
LABEL = {"primary": "gemini", "local": "local"}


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


class LLM:
    def __init__(self, transport=None):
        self.transport = transport  # httpx transport, injected by tests
        self.cache = OrderedDict()
        self.lock = threading.Lock()
        self.gate = threading.Semaphore(1)
        self.waiting = 0

    def ask(self, task, messages, *, text, sensitive=False, schema=None, providers=("primary", "local")):
        started = time.monotonic()
        key = (task, normalize(text))
        with self.lock:
            hit = self.cache.get(key)
            if hit is not None:
                self.cache.move_to_end(key)
        if hit is not None:
            return Reply(hit.content, hit.source, cached=True, usage=dict(prompt=0, completion=0))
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
                headers["Authorization"] = "Bearer " + api_key
                url, model, timeout = cfg["primary_url"], cfg["primary_model"], PRIMARY_TIMEOUT
            else:
                url, model, timeout = cfg["local_url"], "local", LOCAL_TIMEOUT
            body = {"model": model, "messages": messages, "temperature": 0, "max_tokens": MAX_TOKENS[task]}
            if schema:
                body["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": task, "strict": True, "schema": schema},
                }
            reply.calls += 1
            try:
                with httpx.Client(transport=self.transport, timeout=timeout) as client:
                    response = client.post(url.rstrip("/") + "/chat/completions", json=body, headers=headers)
                response.raise_for_status()
                data = response.json()
                content = data["choices"][0]["message"]["content"]
                if not isinstance(content, str) or not content.strip():
                    raise ValueError("EMPTY")
            except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
                reply.errors.append(type(exc).__name__)
                continue
            usage = data.get("usage") or {}
            reply.usage = dict(
                prompt=int(usage.get("prompt_tokens") or 0), completion=int(usage.get("completion_tokens") or 0)
            )
            reply.content, reply.source = content, LABEL[name]
            return reply
        return reply


def parse_json(content):
    """Return the decoded JSON object or None."""
    try:
        value = json.loads(content)
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None
