"""Movies Calendar milestone builder & RFC 5545 iCalendar (.ics) generator (`FR-011`, `Q3`)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Literal, cast

from media_harvester.media.movies.db_models import Movie
from media_harvester.media.movies.schemas import MovieCalendarEvent, MovieStatus


def _escape_ics_text(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def build_calendar_events(
    movies: Sequence[Movie],
    *,
    movie_has_file: set[str],
    start: date | None = None,
    end: date | None = None,
    include_unmonitored: bool = False,
) -> list[MovieCalendarEvent]:
    """Extract cinema, digital, and physical release milestones within [start, end]."""
    events: list[MovieCalendarEvent] = []
    milestones: tuple[tuple[Literal["in_cinemas", "digital", "physical"], str], ...] = (
        ("in_cinemas", "in_cinemas_at"),
        ("digital", "digital_release_at"),
        ("physical", "physical_release_at"),
    )

    for movie in movies:
        if not include_unmonitored and not movie.monitored:
            continue
        has_file = movie.movie_id in movie_has_file
        poster = (
            f"/api/v1/movies/media-cover/movies/{movie.tmdb_id}/poster"
            if movie.poster_cached
            else movie.poster_url
        )
        for milestone_key, attr_name in milestones:
            milestone_date: date | None = getattr(movie, attr_name, None)
            if milestone_date is None:
                continue
            if start is not None and milestone_date < start:
                continue
            if end is not None and milestone_date > end:
                continue
            events.append(
                MovieCalendarEvent(
                    movie_id=movie.movie_id,
                    tmdb_id=movie.tmdb_id,
                    title=movie.title,
                    year=movie.year,
                    milestone=milestone_key,
                    date=milestone_date,
                    status=cast(MovieStatus, movie.status),
                    monitored=movie.monitored,
                    has_file=has_file,
                    poster_url=poster,
                )
            )

    events.sort(key=lambda e: (e.date, e.title.lower(), e.milestone))
    return events


def render_icalendar(
    events: Sequence[MovieCalendarEvent],
    *,
    calendar_name: str = "Media Harvester — Movies",
    prod_id: str = "-//Media Harvester//Movies Calendar//EN",
    generated_at: datetime | None = None,
) -> str:
    """Render RFC 5545 iCalendar (.ics) document with CRLF line endings."""
    dtstamp = (generated_at or datetime.now(tz=UTC)).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    milestone_labels = {
        "in_cinemas": "In Cinemas",
        "digital": "Digital Release",
        "physical": "Physical Release",
    }

    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{prod_id}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_escape_ics_text(calendar_name)}",
    ]

    for ev in events:
        label = milestone_labels[ev.milestone]
        dtstart = ev.date.strftime("%Y%m%d")
        dtend = (ev.date + timedelta(days=1)).strftime("%Y%m%d")
        year_suffix = f" ({ev.year})" if ev.year else ""
        summary = f"{ev.title}{year_suffix} — {label}"
        desc = (
            f"Movie: {ev.title}{year_suffix} | Milestone: {label} | "
            f"Status: {ev.status} | Monitored: {'Yes' if ev.monitored else 'No'}"
        )
        uid = f"mh-movie-{ev.tmdb_id}-{ev.milestone}@media-harvester"
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{uid}",
                f"DTSTAMP:{dtstamp}",
                f"DTSTART;VALUE=DATE:{dtstart}",
                f"DTEND;VALUE=DATE:{dtend}",
                f"SUMMARY:{_escape_ics_text(summary)}",
                f"DESCRIPTION:{_escape_ics_text(desc)}",
                f"CATEGORIES:Movies,{_escape_ics_text(label)}",
                "STATUS:CONFIRMED",
                "END:VEVENT",
            ]
        )

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
