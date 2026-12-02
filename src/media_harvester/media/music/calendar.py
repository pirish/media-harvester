"""Music Release Calendar serializer (RFC 5545 `.ics`) (`FR-010`)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from media_harvester.media.music.schemas import MusicCalendarEventDTO


def _ics_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")


def _format_ics_utc(dt: datetime) -> str:
    aware = dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    return aware.strftime("%Y%m%dT%H%M%SZ")


def serialize_music_calendar_ics(events: list[MusicCalendarEventDTO]) -> str:
    """Render Music album release dates as a valid RFC 5545 all-day iCalendar (`.ics`) feed."""
    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Media Harvester//Music Release Calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:Media Harvester Music Releases",
    ]
    now_stamp = _format_ics_utc(datetime.now(UTC))
    for ev in events:
        start_str = ev.release_date.strftime("%Y%m%d")
        end_str = (ev.release_date + timedelta(days=1)).strftime("%Y%m%d")
        type_str = ev.primary_type
        if ev.secondary_types:
            type_str = f"{type_str} / {', '.join(ev.secondary_types)}"
        summary = f"{ev.artist_name} - {ev.album_title} ({ev.primary_type})"
        desc = f"Release Type: {type_str} | Status: {ev.status.title()}"
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:music-album-{ev.album_id}@media-harvester",
                f"DTSTAMP:{now_stamp}",
                f"DTSTART;VALUE=DATE:{start_str}",
                f"DTEND;VALUE=DATE:{end_str}",
                f"SUMMARY:{_ics_escape(summary)}",
                f"DESCRIPTION:{_ics_escape(desc)}",
                "END:VEVENT",
            ]
        )
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
