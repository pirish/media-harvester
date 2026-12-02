"""TV Air-Date Calendar serializer (RFC 5545 `.ics`) and premiere/finale helpers (`FR-011`)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from media_harvester.media.tv.schemas import TvCalendarEvent


def _ics_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")


def _format_ics_utc(dt: datetime) -> str:
    aware = dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    return aware.strftime("%Y%m%dT%H%M%SZ")


def serialize_tv_calendar_ics(events: list[TvCalendarEvent]) -> str:
    """Render TV Calendar episode air dates as a valid RFC 5545 iCalendar (`.ics`) feed."""
    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Media Harvester//TV Series Calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:Media Harvester TV Series",
    ]
    now_stamp = _format_ics_utc(datetime.now(UTC))
    for ev in events:
        duration_mins = ev.runtime_minutes or 45
        start_dt = (
            ev.air_date_utc.astimezone(UTC)
            if ev.air_date_utc.tzinfo is not None
            else ev.air_date_utc.replace(tzinfo=UTC)
        )
        end_dt = start_dt + timedelta(minutes=duration_mins)
        badges: list[str] = []
        if ev.is_premiere:
            badges.append("Premiere")
        if ev.is_finale:
            badges.append("Finale")
        badge_str = f" [{' / '.join(badges)}]" if badges else ""
        summary = f"{ev.series_title} - {ev.episode_code} - {ev.episode_title}{badge_str}"
        desc_parts = [f"Status: {ev.status.title()}"]
        if ev.network:
            desc_parts.append(f"Network: {ev.network}")
        if ev.absolute_episode_number is not None:
            desc_parts.append(f"Absolute Episode: {ev.absolute_episode_number:03d}")
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:tv-episode-{ev.episode_id}@media-harvester",
                f"DTSTAMP:{now_stamp}",
                f"DTSTART:{_format_ics_utc(start_dt)}",
                f"DTEND:{_format_ics_utc(end_dt)}",
                f"SUMMARY:{_ics_escape(summary)}",
                f"DESCRIPTION:{_ics_escape(' | '.join(desc_parts))}",
                "END:VEVENT",
            ]
        )
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
