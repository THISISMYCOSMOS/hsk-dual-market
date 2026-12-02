"""Bounded conversation history scoped by a server-verified owner and market."""

from collections import OrderedDict
from copy import deepcopy
from dataclasses import dataclass, field
import json
import secrets
from threading import Lock
import time

from pydantic import Field

from .order_chat import Request


CONVERSATION_ID = r"^[A-Za-z0-9_-]{24,64}$"


class ConversationRequest(Request):
    conversationId: str | None = Field(default=None, pattern=CONVERSATION_ID)
    forceRefresh: bool = False
    pair: str | None = Field(default=None, min_length=1, max_length=48)


@dataclass
class _Conversation:
    owner: str
    context: str
    created_at: int
    updated_at: int
    expires_at: float
    title: str = "New chat"
    messages: list = field(default_factory=list)

    def summary(self, identity):
        return {
            "id": identity,
            "context": self.context,
            "title": self.title,
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
        }

    def snapshot(self, identity):
        return {**self.summary(identity), "messages": deepcopy(self.messages)}


class ConversationStore:
    """Short-lived process memory. Active requests cannot restore deleted conversations."""

    def __init__(self, *, max_total=256, max_per_owner=12, max_messages=12, ttl=24 * 3600):
        if min(max_total, max_per_owner, max_messages, ttl) < 1:
            raise ValueError("INVALID_CONVERSATION_LIMIT")
        self._conversations = OrderedDict()
        self._lock = Lock()
        self._max_total = max_total
        self._max_per_owner = max_per_owner
        self._max_messages = max_messages
        self._ttl = ttl

    def _prune(self):
        now = time.monotonic()
        expired = [identity for identity, value in self._conversations.items() if value.expires_at <= now]
        for identity in expired:
            del self._conversations[identity]

    def _find(self, owner, context, identity):
        self._prune()
        value = self._conversations.get(identity)
        if value is None or (value.owner, value.context) != (owner, context):
            raise KeyError("CONVERSATION_NOT_FOUND")
        return value

    def open(self, owner, context, conversation_id=None):
        if conversation_id is not None:
            return self.get(owner, context, conversation_id)
        if not owner:
            raise ValueError("CONVERSATION_OWNER_REQUIRED")
        with self._lock:
            self._prune()
            owned = [
                identity for identity, value in self._conversations.items()
                if (value.owner, value.context) == (owner, context)
            ]
            if len(owned) >= self._max_per_owner:
                del self._conversations[owned[0]]
            if len(self._conversations) >= self._max_total:
                self._conversations.popitem(last=False)
            identity = secrets.token_urlsafe(18)
            now = int(time.time())
            value = _Conversation(owner, context, now, now, time.monotonic() + self._ttl)
            self._conversations[identity] = value
            return value.snapshot(identity)

    def append(self, owner, context, identity, text, reply):
        with self._lock:
            value = self._find(owner, context, identity)
            if not value.messages:
                value.title = " ".join(text.split())[:80] or value.title
            value.messages.append({"text": text, "reply": deepcopy(reply)})
            del value.messages[:-self._max_messages]
            value.updated_at = int(time.time())
            value.expires_at = time.monotonic() + self._ttl
            self._conversations.move_to_end(identity)

    def get(self, owner, context, identity):
        with self._lock:
            return self._find(owner, context, identity).snapshot(identity)

    def list(self, owner, context):
        with self._lock:
            self._prune()
            return [
                value.summary(identity) for identity, value in reversed(self._conversations.items())
                if (value.owner, value.context) == (owner, context)
            ]

    def delete(self, owner, context, identity):
        with self._lock:
            self._find(owner, context, identity)
            del self._conversations[identity]


def event(kind, **fields):
    return json.dumps({"type": kind, **fields}, ensure_ascii=False, separators=(",", ":")) + "\n"
