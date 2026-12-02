"""Audiobooks Calendar serializer (RFC 5545 `.ics` feed, `FR-012`, `SC-005`)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from media_harvester.media.audiobooks.schemas import AudiobookCalendarEvent


def _ics_escape(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def _format_duration_human(minutes: int | None) -> str:
    if not minutes or minutes <= 0:
        return "Unknown runtime"
    hrs, mins = divmod(minutes, 60)
    if hrs and mins:
        return f"{hrs}h {mins:02d}m"
    if hrs:
        return f"{hrs}h"
    return f"{mins}m"


def build_audiobooks_ical(events: Sequence[AudiobookCalendarEvent]) -> str:
    """Serialize Audiobook release calendar events into RFC 5545 text/calendar."""
    dtstamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Media Harvester//Audiobooks Calendar//EN",
        "CALSCALE:GREGORIAN",
        "X-WR-CALNAME:Media Harvester Audiobooks",
    ]

    for ev in events:
        dt_start = ev.release_date.strftime("%Y%m%d")
        dt_end = (ev.release_date + timedelta(days=1)).strftime("%Y%m%d")
        narrator_str = ", ".join(ev.narrators) if ev.narrators else "TBA"
        series_str = (
            f" ({ev.series_name} #{ev.series_position})"
            if ev.series_name and ev.series_position
            else (f" ({ev.series_name})" if ev.series_name else "")
        )
        summary = f"{ev.title} — {ev.author_name}{series_str}"
        description = (
            f"Author: {ev.author_name}\n"
            f"Narrator: {narrator_str}\n"
            f"Expected Runtime: {_format_duration_human(ev.duration_minutes)}\n"
            f"Status: {ev.status}"
        )
        uid = f"audiobook-{ev.audiobook_id}-{dt_start}@media-harvester"
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{uid}",
                f"DTSTAMP:{dtstamp}",
                f"DTSTART;VALUE=DATE:{dt_start}",
                f"DTEND;VALUE=DATE:{dt_end}",
                f"SUMMARY:{_ics_escape(summary)}",
                f"DESCRIPTION:{_ics_escape(description)}",
                f"STATUS:{'CONFIRMED' if ev.monitored else 'TENTATIVE'}",
                "END:VEVENT",
            ]
        )

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
