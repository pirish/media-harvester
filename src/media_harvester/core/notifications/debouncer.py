"""Remote path prefix translation and keyed async burst coalescing debouncer."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from media_harvester.core.notifications.models import NotificationEvent, PathMappingDTO


def _norm_prefix(raw: str) -> str:
    cleaned = raw.strip().replace("\\", "/")
    if cleaned != "/" and cleaned.endswith("/"):
        cleaned = cleaned.rstrip("/")
    return cleaned


def translate_path(path: str, mappings: Sequence[PathMappingDTO]) -> str:
    """Translate a local Media Harvester path using longest matching `from_prefix`."""
    if not path or not mappings:
        return path
    norm_path = path.replace("\\", "/")
    best_match: tuple[int, str, str] | None = None
    for m in mappings:
        src = _norm_prefix(m.from_prefix)
        dst = _norm_prefix(m.to_prefix)
        if not src:
            continue
        if (norm_path == src or norm_path.startswith(f"{src}/")) and (
            best_match is None or len(src) > best_match[0]
        ):
            best_match = (len(src), src, dst)
    if best_match is None:
        return path
    _, src, dst = best_match
    suffix = norm_path[len(src) :]
    if dst == "/":
        return suffix if suffix.startswith("/") else f"/{suffix}"
    return f"{dst}{suffix}"


def translate_event_paths(
    event: NotificationEvent,
    mappings: Sequence[PathMappingDTO],
) -> NotificationEvent:
    """Return a copy of `event` with `file_paths` & `folder_paths` translated for a media server."""
    if not mappings:
        return event
    mapped_files = [translate_path(p, mappings) for p in event.file_paths]
    mapped_folders = [translate_path(p, mappings) for p in event.folder_paths]
    return event.model_copy(update={"file_paths": mapped_files, "folder_paths": mapped_folders})


def derive_coalesce_key(event: NotificationEvent) -> str:
    """Derive a stable burst-grouping key (parent album/series folder or media_type+trigger)."""
    if event.folder_paths:
        first = PurePosixPath(event.folder_paths[0].replace("\\", "/"))
        # Group sibling episodes/tracks inside the same album/season folder
        return f"{event.media_type}:{event.trigger}:{first}"
    if event.file_paths:
        parent = PurePosixPath(event.file_paths[0].replace("\\", "/")).parent
        return f"{event.media_type}:{event.trigger}:{parent}"
    if event.item_summary.parent_title:
        return f"{event.media_type}:{event.trigger}:{event.item_summary.parent_title.lower()}"
    return f"{event.media_type}:{event.trigger}"


def merge_notification_events(events: Sequence[NotificationEvent]) -> NotificationEvent:
    """Merge a burst of same-group events into a single consolidated NotificationEvent."""
    if not events:
        raise ValueError("Cannot merge empty event list.")
    if len(events) == 1:
        ev = events[0]
        if not ev.coalesced_titles and ev.item_summary.title:
            return ev.model_copy(update={"coalesced_titles": [ev.item_summary.title]})
        return ev

    first = events[0]
    seen_files: list[str] = []
    seen_folders: list[str] = []
    seen_tags: list[str] = []
    titles: list[str] = []
    for ev in events:
        for fp in ev.file_paths:
            if fp not in seen_files:
                seen_files.append(fp)
        for fd in ev.folder_paths:
            if fd not in seen_folders:
                seen_folders.append(fd)
        for t in ev.tags:
            if t not in seen_tags:
                seen_tags.append(t)
        title = ev.item_summary.title or ev.release_summary.release_title
        if title and title not in titles:
            titles.append(title)

    parent_hint = first.item_summary.parent_title or first.item_summary.title or first.media_type
    summary_title = f"{parent_hint} ({len(events)} items)"
    merged_summary = first.item_summary.model_copy(update={"title": summary_title})
    return first.model_copy(
        update={
            "item_summary": merged_summary,
            "file_paths": seen_files,
            "folder_paths": seen_folders,
            "tags": seen_tags,
            "coalesced_count": len(events),
            "coalesced_titles": titles[:25],
            "is_upgrade": any(ev.is_upgrade for ev in events),
        }
    )


FlushCallback = Callable[[str, str, NotificationEvent], Awaitable[None]]


@dataclass
class _PendingBucket:
    instance_id: str
    coalesce_key: str
    events: list[NotificationEvent] = field(default_factory=list)
    task: asyncio.Task[None] | None = None


class NotificationDebouncer:
    """Keyed async debouncer coalescing rapid bursts per (instance_id, coalesce_key)."""

    def __init__(self, on_flush: FlushCallback) -> None:
        self._on_flush = on_flush
        self._buckets: dict[tuple[str, str], _PendingBucket] = {}

    @property
    def pending_count(self) -> int:
        return len(self._buckets)

    async def submit(
        self,
        *,
        instance_id: str,
        event: NotificationEvent,
        debounce_seconds: float,
    ) -> None:
        """Enqueue an event immediately (when `debounce_seconds <= 0`) or debounce into a bucket."""
        key_str = derive_coalesce_key(event)
        if debounce_seconds <= 0.0:
            await self._on_flush(instance_id, key_str, event)
            return

        bucket_key = (instance_id, key_str)
        bucket = self._buckets.get(bucket_key)
        if bucket is not None:
            bucket.events.append(event)
            return

        bucket = _PendingBucket(instance_id=instance_id, coalesce_key=key_str, events=[event])
        self._buckets[bucket_key] = bucket

        async def _delayed_flush() -> None:
            await asyncio.sleep(debounce_seconds)
            await self._flush_bucket(bucket_key)

        bucket.task = asyncio.create_task(_delayed_flush())

    async def _flush_bucket(self, bucket_key: tuple[str, str]) -> None:
        bucket = self._buckets.pop(bucket_key, None)
        if bucket is None or not bucket.events:
            return
        merged = merge_notification_events(bucket.events)
        await self._on_flush(bucket.instance_id, bucket.coalesce_key, merged)

    async def flush_all(self) -> int:
        """Force-flush all buffered debounce buckets immediately."""
        keys = list(self._buckets.keys())
        flushed = 0
        for bk in keys:
            bucket = self._buckets.get(bk)
            if bucket and bucket.task and not bucket.task.done():
                bucket.task.cancel()
            await self._flush_bucket(bk)
            flushed += 1
        return flushed

    def cancel_all(self) -> None:
        """Cancel all pending debounce timers immediately without flushing."""
        for bucket in list(self._buckets.values()):
            if bucket.task and not bucket.task.done():
                bucket.task.cancel()
        self._buckets.clear()
