"""Unit tests for Movies availability fallback (Q2), cutoff-unmet, ICS & log redaction (Q3)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from media_harvester.core.decisions.models import QualityProfileDTO
from media_harvester.core.logging import REDACTED, redact_string
from media_harvester.media.movies.availability import (
    compute_cutoff_unmet,
    compute_movie_availability,
    compute_movie_status,
)
from media_harvester.media.movies.calendar import build_calendar_events, render_icalendar
from media_harvester.media.movies.db_models import Movie


@pytest.mark.unit
def test_availability_released_dates_and_90_day_fallback() -> None:
    today = date(2026, 6, 15)

    # Announced is always available
    assert compute_movie_availability(
        minimum_availability="announced",
        in_cinemas_at=date(2026, 12, 1),
        digital_release_at=None,
        physical_release_at=None,
        tmdb_status="Planned",
        year=2026,
        today=today,
    )

    # Theatrical only (30 days ago) is NOT yet released under 90-day fallback
    assert not compute_movie_availability(
        minimum_availability="released",
        in_cinemas_at=date(2026, 5, 15),
        digital_release_at=None,
        physical_release_at=None,
        tmdb_status="Released",
        year=2026,
        today=today,
        release_delay_days=90,
    )
    # Same movie IS available under in_cinemas
    assert compute_movie_availability(
        minimum_availability="in_cinemas",
        in_cinemas_at=date(2026, 5, 15),
        digital_release_at=None,
        physical_release_at=None,
        tmdb_status="Released",
        year=2026,
        today=today,
    )

    # 95 days after cinema date with no explicit digital/physical -> available (Q2)
    assert compute_movie_availability(
        minimum_availability="released",
        in_cinemas_at=date(2026, 3, 1),
        digital_release_at=None,
        physical_release_at=None,
        tmdb_status="Released",
        year=2026,
        today=today,
        release_delay_days=90,
    )

    # Classic catalog movie with NO dates at all, status Released, past year -> available (Q2)
    assert compute_movie_availability(
        minimum_availability="released",
        in_cinemas_at=None,
        digital_release_at=None,
        physical_release_at=None,
        tmdb_status="Released",
        year=1999,
        today=today,
    )

    # Explicit future digital date blocks even if cinema was 100 days ago
    assert not compute_movie_availability(
        minimum_availability="released",
        in_cinemas_at=date(2026, 2, 1),
        digital_release_at=date(2026, 7, 1),
        physical_release_at=None,
        tmdb_status="Released",
        year=2026,
        today=today,
    )


@pytest.mark.unit
def test_compute_status_preserves_upgraded_and_cutoff_unmet() -> None:
    status = compute_movie_status(
        has_file=True,
        existing_status="upgraded",
        monitored=True,
        minimum_availability="released",
        in_cinemas_at=date(2020, 1, 1),
        digital_release_at=date(2020, 4, 1),
        physical_release_at=None,
        tmdb_status="Released",
        year=2020,
    )
    assert status == "upgraded"

    profile = QualityProfileDTO(
        profile_id="p1",
        media_type="movies",
        name="HD",
        cutoff_quality_id="bluray_1080p",
        upgrade_allowed=True,
        items=[],
    )
    ranks = {"webdl_720p": 35, "bluray_1080p": 60, "remux_2160p": 100}
    assert compute_cutoff_unmet(
        monitored=True,
        has_file=True,
        current_quality_id="webdl_720p",
        profile=profile,
        quality_ranks=ranks,
    )
    assert not compute_cutoff_unmet(
        monitored=True,
        has_file=True,
        current_quality_id="bluray_1080p",
        profile=profile,
        quality_ranks=ranks,
    )


@pytest.mark.unit
def test_calendar_ics_rfc5545_and_apikey_log_redaction() -> None:
    now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    movie = Movie(
        movie_id="m-1",
        tmdb_id=603,
        title="The Matrix, Reloaded; Special",
        sort_title="matrix, reloaded; special",
        year=2003,
        status="announced",
        minimum_availability="released",
        monitored=True,
        quality_profile_id="qp-1",
        in_cinemas_at=date(2026, 6, 10),
        digital_release_at=date(2026, 7, 1),
        physical_release_at=date(2026, 7, 15),
        added_at=now,
        updated_at=now,
    )
    events = build_calendar_events(
        [movie],
        movie_has_file=set(),
        start=date(2026, 6, 1),
        end=date(2026, 7, 31),
    )
    assert len(events) == 3
    ics = render_icalendar(events, generated_at=now)
    assert "BEGIN:VCALENDAR\r\n" in ics
    assert "END:VCALENDAR\r\n" in ics
    assert ics.count("BEGIN:VEVENT\r\n") == 3
    assert "The Matrix\\, Reloaded\\; Special" in ics
    assert "DTSTART;VALUE=DATE:20260610\r\n" in ics

    # Clarification Q3: apikey query parameter MUST be redacted from logs
    scrubbed = redact_string("GET /api/v1/movies/calendar.ics?apikey=supersecret12345&past_days=30")
    assert "supersecret12345" not in scrubbed
    assert f"apikey={REDACTED}" in scrubbed
