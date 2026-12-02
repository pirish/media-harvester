"""Music Metadata Profile evaluation, Artist monitoring policies & Q3 retroactivity."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date

from media_harvester.media.music.db_models import MusicAlbum, MusicMetadataProfile
from media_harvester.media.music.schemas import ArtistMonitorPolicy


@dataclass(frozen=True, slots=True)
class MetadataProfileSeed:
    name: str
    primary_types: tuple[str, ...]
    allowed_secondary_types: tuple[str, ...]
    excluded_secondary_types: tuple[str, ...]
    is_default: bool = False


STARTER_METADATA_PROFILES: tuple[MetadataProfileSeed, ...] = (
    MetadataProfileSeed(
        name="Standard (Album + EP)",
        primary_types=("Album", "EP"),
        allowed_secondary_types=("Studio",),
        excluded_secondary_types=(
            "Live",
            "Compilation",
            "Soundtrack",
            "Remix",
            "Demo",
            "DJ-mix",
        ),
        is_default=True,
    ),
    MetadataProfileSeed(
        name="Studio Albums Only",
        primary_types=("Album",),
        allowed_secondary_types=("Studio",),
        excluded_secondary_types=(
            "Live",
            "Compilation",
            "Soundtrack",
            "Remix",
            "Demo",
            "DJ-mix",
        ),
        is_default=False,
    ),
    MetadataProfileSeed(
        name="All Releases",
        primary_types=("Album", "EP", "Single", "Broadcast", "Other"),
        allowed_secondary_types=(
            "Studio",
            "Live",
            "Compilation",
            "Soundtrack",
            "Remix",
            "Demo",
            "DJ-mix",
        ),
        excluded_secondary_types=(),
        is_default=False,
    ),
)


def parse_json_str_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        loaded = json.loads(raw)
        if isinstance(loaded, list):
            return [str(item) for item in loaded]
    except ValueError:
        pass
    return []


def album_matches_metadata_profile(
    *,
    primary_type: str,
    secondary_types: list[str],
    allowed_primary_types: list[str],
    allowed_secondary_types: list[str],
    excluded_secondary_types: list[str],
) -> bool:
    """Return True if a Release Group matches the Metadata Profile rules."""
    primary_norm = {p.strip().lower() for p in allowed_primary_types if p.strip()}
    if (primary_type or "Album").strip().lower() not in primary_norm:
        return False

    allowed_sec = {s.strip().lower() for s in allowed_secondary_types if s.strip()}
    excluded_sec = {s.strip().lower() for s in excluded_secondary_types if s.strip()}
    album_secs = [s.strip().lower() for s in secondary_types if s.strip()]

    if not album_secs:
        # Pure studio release (MusicBrainz omits secondary types for studio releases)
        if not allowed_sec and not excluded_sec:
            return True
        return "studio" in allowed_sec

    if any(sec in excluded_sec for sec in album_secs):
        return False
    if allowed_sec:
        return any(sec in allowed_sec for sec in album_secs)
    return True


def album_matches_profile_row(album: MusicAlbum, profile: MusicMetadataProfile) -> bool:
    return album_matches_metadata_profile(
        primary_type=album.primary_type,
        secondary_types=parse_json_str_list(album.secondary_types_json),
        allowed_primary_types=parse_json_str_list(profile.primary_types_json),
        allowed_secondary_types=parse_json_str_list(profile.allowed_secondary_types_json),
        excluded_secondary_types=parse_json_str_list(profile.excluded_secondary_types_json),
    )


def discography_group_label(primary_type: str, secondary_types: list[str]) -> str:
    """Group albums for Artist Detail (Albums, EPs, Singles, Compilations, Live, Soundtracks)."""
    sec_lower = {s.strip().lower() for s in secondary_types}
    if "soundtrack" in sec_lower:
        return "Soundtracks"
    if "live" in sec_lower:
        return "Live"
    if "compilation" in sec_lower or "dj-mix" in sec_lower:
        return "Compilations"
    p_lower = (primary_type or "Album").strip().lower()
    if p_lower == "album":
        return "Albums"
    if p_lower == "ep":
        return "EPs"
    if p_lower == "single":
        return "Singles"
    return "Other"


def apply_artist_monitor_policy(
    *,
    albums: list[MusicAlbum],
    profile: MusicMetadataProfile,
    policy: ArtistMonitorPolicy,
    owned_album_ids: set[str] | None = None,
    today: date | None = None,
    target_release_group_mbid: str | None = None,
) -> None:
    """Set initial `album.monitored` flags when adding an Artist with profile and policy."""
    ref_today = today or date.today()
    owned = owned_album_ids or set()

    matching = [a for a in albums if album_matches_profile_row(a, profile)]

    def _sort_key(a: MusicAlbum) -> tuple[int, date, str]:
        if a.release_date is not None:
            return (0, a.release_date, a.title.lower())
        if a.release_year is not None:
            return (0, date(a.release_year, 1, 1), a.title.lower())
        return (1, date.max, a.title.lower())

    matching_sorted = sorted(matching, key=_sort_key)
    first_id = matching_sorted[0].id if matching_sorted else None
    dated_matching = [a for a in matching_sorted if a.release_date or a.release_year]
    latest_id = (
        dated_matching[-1].id
        if dated_matching
        else (matching_sorted[-1].id if matching_sorted else None)
    )

    for album in albums:
        matches_profile = album_matches_profile_row(album, profile)
        if (
            target_release_group_mbid
            and album.musicbrainz_release_group_id == target_release_group_mbid
        ):
            album.monitored = True
            continue
        if not matches_profile:
            album.monitored = False
            continue
        if policy == "none":
            album.monitored = False
        elif policy == "all":
            album.monitored = True
        elif policy == "future":
            album.monitored = album.release_date is not None and album.release_date > ref_today
        elif policy == "missing":
            album.monitored = album.id not in owned
        elif policy == "existing":
            album.monitored = album.id in owned
        elif policy == "first":
            album.monitored = album.id == first_id
        elif policy == "latest":
            album.monitored = album.id == latest_id
        else:
            album.monitored = True


def reevaluate_unowned_albums(
    *,
    albums: list[MusicAlbum],
    profile: MusicMetadataProfile,
    owned_album_ids: set[str],
) -> int:
    """Re-evaluate existing unowned albums against an updated Metadata Profile (Clarification Q3).

    Owned albums (`album.id in owned_album_ids`) are ALWAYS left untouched.
    Returns count of albums whose `monitored` flag changed.
    """
    changed = 0
    for album in albums:
        if album.id in owned_album_ids:
            continue
        desired = album_matches_profile_row(album, profile)
        if album.monitored != desired:
            album.monitored = desired
            changed += 1
    return changed
