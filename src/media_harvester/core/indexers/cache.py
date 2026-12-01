"""Bounded in-memory LRU+TTL search result cache to conserve indexer API hits."""

from __future__ import annotations

import hashlib
import json
import time
from collections import OrderedDict
from collections.abc import Callable

from media_harvester.core.config import MediaType
from media_harvester.core.plugins.contracts import ReleaseCandidate, SearchQuery


class IndexerSearchCache:
    """In-memory bounded LRU + TTL cache keyed per (instance_id, media_type, query fingerprint)."""

    def __init__(
        self,
        *,
        ttl_seconds: float = 300.0,
        max_entries: int = 256,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl_seconds = max(0.0, float(ttl_seconds))
        self._max_entries = max(1, int(max_entries))
        self._clock = clock
        self._store: OrderedDict[str, tuple[float, list[ReleaseCandidate]]] = OrderedDict()

    @staticmethod
    def build_key(
        *,
        instance_id: str,
        media_type: MediaType,
        query: SearchQuery,
        effective_categories: list[str],
    ) -> str:
        payload = {
            "instance_id": instance_id,
            "media_type": media_type,
            "query_text": query.query_text.strip().lower(),
            "external_ids": {
                k.strip().lower(): v.strip()
                for k, v in sorted(query.external_ids.items())
                if v and v.strip()
            },
            "season": query.season,
            "episode": query.episode,
            "author": (query.author or "").strip().lower(),
            "artist": (query.artist or "").strip().lower(),
            "album": (query.album or "").strip().lower(),
            "title": (query.title or "").strip().lower(),
            "year": query.year,
            "categories": sorted(c.strip() for c in effective_categories if c.strip()),
            "limit": query.limit,
            "offset": query.offset,
        }
        digest = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        return f"{instance_id}:{media_type}:{digest}"

    def get(self, key: str) -> list[ReleaseCandidate] | None:
        if self._ttl_seconds <= 0.0:
            return None
        entry = self._store.get(key)
        if entry is None:
            return None
        expires_at, candidates = entry
        if self._clock() >= expires_at:
            self._store.pop(key, None)
            return None
        self._store.move_to_end(key)
        return [c.model_copy(deep=True) for c in candidates]

    def set(self, key: str, candidates: list[ReleaseCandidate]) -> None:
        if self._ttl_seconds <= 0.0:
            return
        expires_at = self._clock() + self._ttl_seconds
        copied = [c.model_copy(deep=True) for c in candidates]
        self._store[key] = (expires_at, copied)
        self._store.move_to_end(key)
        while len(self._store) > self._max_entries:
            self._store.popitem(last=False)

    def invalidate_instance(self, instance_id: str) -> None:
        prefix = f"{instance_id}:"
        for key in [k for k in self._store if k.startswith(prefix)]:
            self._store.pop(key, None)

    def clear(self) -> None:
        self._store.clear()

    def __len__(self) -> int:
        return len(self._store)
