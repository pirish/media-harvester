"""Pure minimum-availability, lifecycle status, and cutoff-unmet rules for Movies (Q2)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta

from media_harvester.core.decisions.models import QualityProfileDTO
from media_harvester.media.movies.schemas import MinimumAvailability, MovieStatus


def _today_utc() -> date:
    return datetime.now(tz=UTC).date()


def compute_movie_availability(
    *,
    minimum_availability: MinimumAvailability,
    in_cinemas_at: date | None,
    digital_release_at: date | None,
    physical_release_at: date | None,
    tmdb_status: str,
    year: int | None,
    today: date | None = None,
    release_delay_days: int = 90,
) -> bool:
    """Return True iff the movie has reached its configured minimum_availability milestone."""
    ref_day = today or _today_utc()
    status_norm = tmdb_status.strip().lower()

    if minimum_availability == "announced":
        return True

    has_home_release = (
        (digital_release_at is not None and digital_release_at <= ref_day)
        or (physical_release_at is not None and physical_release_at <= ref_day)
    )

    if minimum_availability == "in_cinemas":
        if has_home_release:
            return True
        if in_cinemas_at is not None and in_cinemas_at <= ref_day:
            return True
        return status_norm == "released" and year is not None and year < ref_day.year

    # minimum_availability == "released" (Clarification Q2)
    if has_home_release:
        return True
    if digital_release_at is None and physical_release_at is None:
        if in_cinemas_at is not None:
            return in_cinemas_at + timedelta(days=max(0, release_delay_days)) <= ref_day
        return status_norm == "released" and year is not None and year < ref_day.year
    return False


def compute_movie_status(
    *,
    has_file: bool,
    existing_status: str | None,
    monitored: bool,
    minimum_availability: MinimumAvailability,
    in_cinemas_at: date | None,
    digital_release_at: date | None,
    physical_release_at: date | None,
    tmdb_status: str,
    year: int | None,
    today: date | None = None,
    release_delay_days: int = 90,
    upgraded: bool = False,
) -> MovieStatus:
    """Compute canonical Movie.status preserving 'upgraded' while file remains on disk."""
    if has_file:
        if upgraded or existing_status == "upgraded":
            return "upgraded"
        return "downloaded"

    ref_day = today or _today_utc()
    is_avail = compute_movie_availability(
        minimum_availability=minimum_availability,
        in_cinemas_at=in_cinemas_at,
        digital_release_at=digital_release_at,
        physical_release_at=physical_release_at,
        tmdb_status=tmdb_status,
        year=year,
        today=ref_day,
        release_delay_days=release_delay_days,
    )
    if is_avail:
        return "missing" if monitored else "released"
    if in_cinemas_at is not None and in_cinemas_at <= ref_day:
        return "in_cinemas"
    return "announced"


def compute_cutoff_unmet(
    *,
    monitored: bool,
    has_file: bool,
    current_quality_id: str | None,
    profile: QualityProfileDTO | None,
    quality_ranks: Mapping[str, int],
) -> bool:
    """Return True when a monitored movie with a file is eligible for a quality upgrade."""
    if not monitored or not has_file or profile is None or not profile.upgrade_allowed:
        return False
    if not current_quality_id:
        return True
    cur_rank = quality_ranks.get(current_quality_id, -1)
    cutoff_rank = quality_ranks.get(profile.cutoff_quality_id, 0)
    return cur_rank < cutoff_rank
