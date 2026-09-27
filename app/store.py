from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import RLock
from typing import Any


@dataclass
class VersionedContext:
    version: int
    payload: dict[str, Any]
    delivered_at: str | None = None
    stored_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class ContextStore:
    def __init__(self) -> None:
        self._lock = RLock()
        self._data: dict[str, dict[str, VersionedContext]] = {
            "category": {},
            "merchant": {},
            "customer": {},
            "trigger": {},
        }
        self.conversations: dict[str, dict[str, Any]] = {}
        self.used_suppression: set[tuple[str, str]] = set()

    def put(self, scope: str, context_id: str, version: int, payload: dict[str, Any], delivered_at: str | None = None):
        if scope not in self._data:
            return False, "invalid_scope", None
        with self._lock:
            current = self._data[scope].get(context_id)
            if current and version < current.version:
                return False, "stale_version", current.version
            if current and version == current.version:
                return True, "duplicate", current.version
            self._data[scope][context_id] = VersionedContext(
                version=version,
                payload=payload,
                delivered_at=delivered_at,
            )
            return True, "stored", version

    def get(self, scope: str, context_id: str | None) -> dict[str, Any] | None:
        if not context_id or scope not in self._data:
            return None
        with self._lock:
            item = self._data[scope].get(context_id)
            return item.payload if item else None

    def version(self, scope: str, context_id: str) -> int | None:
        with self._lock:
            item = self._data.get(scope, {}).get(context_id)
            return item.version if item else None

    def counts(self) -> dict[str, int]:
        with self._lock:
            return {scope: len(items) for scope, items in self._data.items()}

    def mark_suppressed(self, merchant_id: str, suppression_key: str) -> None:
        with self._lock:
            self.used_suppression.add((merchant_id, suppression_key))

    def is_suppressed(self, merchant_id: str, suppression_key: str) -> bool:
        with self._lock:
            return (merchant_id, suppression_key) in self.used_suppression

    def save_conversation(self, conversation_id: str, state: dict[str, Any]) -> None:
        with self._lock:
            self.conversations[conversation_id] = state

    def get_conversation(self, conversation_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self.conversations.get(conversation_id)
