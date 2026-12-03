from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import uuid4

from media_harvester.core.auth.contracts import AuthorizationService, Principal
from media_harvester.core.db.base import utcnow
from media_harvester.core.logging import redact_value

EventListener = Callable[["SystemEvent"], Awaitable[None]]


@dataclass(frozen=True)
class SystemEvent:
    event: str
    media_type: str
    payload: dict[str, Any]
    event_id: str = field(default_factory=lambda: str(uuid4()))
    timestamp: datetime = field(default_factory=utcnow)

    def to_sse(self) -> str:
        safe_payload = redact_value(self.payload)
        envelope = {
            "id": self.event_id,
            "event": self.event,
            "media_type": self.media_type,
            "timestamp": self.timestamp.isoformat(),
            "payload": safe_payload,
        }
        return f"id: {self.event_id}\nevent: {self.event}\ndata: {json.dumps(envelope)}\n\n"


class EventBus:
    """In-process async pub/sub bus driving RBAC-filtered SSE streams."""

    def __init__(self, *, max_queue_size: int = 256) -> None:
        self._max_queue_size = max_queue_size
        self._subscribers: set[asyncio.Queue[SystemEvent]] = set()
        self._listeners: list[EventListener] = []

    def add_listener(self, listener: EventListener) -> None:
        if listener not in self._listeners:
            self._listeners.append(listener)

    def remove_listener(self, listener: EventListener) -> None:
        with suppress(ValueError):
            self._listeners.remove(listener)

    async def publish(
        self,
        event: str,
        payload: dict[str, Any],
        *,
        media_type: str = "core",
    ) -> SystemEvent:
        evt = SystemEvent(event=event, media_type=media_type, payload=payload)
        for queue in list(self._subscribers):
            if queue.full():
                with suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            with suppress(asyncio.QueueFull):
                queue.put_nowait(evt)
        for listener in list(self._listeners):
            with suppress(Exception):
                await listener(evt)
        return evt

    async def subscribe(
        self,
        *,
        principal: Principal,
        authz: AuthorizationService,
        heartbeat_seconds: float = 15.0,
    ) -> AsyncIterator[str]:
        queue: asyncio.Queue[SystemEvent] = asyncio.Queue(maxsize=self._max_queue_size)
        self._subscribers.add(queue)
        try:
            yield ": connected\n\n"
            while True:
                try:
                    evt = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if authz.can_view_event(principal, evt.media_type):
                    yield evt.to_sse()
        finally:
            self._subscribers.discard(queue)
