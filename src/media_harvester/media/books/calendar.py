"""RFC 5545 iCalendar (`.ics`) feed generator for the Books Release Calendar (`FR-011`)."""

from __future__ import annotations

from datetime import timedelta

from media_harvester.media.books.schemas import BooksCalendarEntryDTO


def _ics_escape(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def render_books_ics(entries: list[BooksCalendarEntryDTO]) -> str:
    """Serialize Books Calendar entries to a valid read-only RFC 5545 `.ics` feed."""
    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Media Harvester//Books Calendar//EN",
        "CALSCALE:GREGORIAN",
        "X-WR-CALNAME:Media Harvester - Books",
    ]
    for entry in entries:
        dt_start = entry.release_date.strftime("%Y%m%d")
        dt_end = (entry.release_date + timedelta(days=1)).strftime("%Y%m%d")
        series_hint = (
            f" ({entry.series_title} #{entry.series_position})"
            if entry.series_title and entry.series_position
            else (f" ({entry.series_title})" if entry.series_title else "")
        )
        summary = f"{entry.author_name} - {entry.title}{series_hint}"
        desc = f"Author: {entry.author_name} | Status: {entry.status}"
        if entry.owned_formats:
            desc += f" | Formats: {', '.join(f.upper() for f in entry.owned_formats)}"
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:books-{entry.book_id}@media-harvester",
                f"DTSTART;VALUE=DATE:{dt_start}",
                f"DTEND;VALUE=DATE:{dt_end}",
                f"SUMMARY:{_ics_escape(summary)}",
                f"DESCRIPTION:{_ics_escape(desc)}",
                "END:VEVENT",
            ]
        )
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
