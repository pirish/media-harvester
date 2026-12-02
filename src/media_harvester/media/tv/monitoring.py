"""TV Series Add-time Monitoring Policies & `monitor_new_seasons` engine (`FR-005`, Q4).

Implements all 8 Sonarr-parity monitoring policies (`all`, `future`, `missing`, `existing`,
`first_season`, `latest_season`, `pilot_only`, `none`), per-series `monitor_new_seasons`
defaults, and the Season `0` (Specials) always-unmonitored-by-default invariant.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from media_harvester.media.tv.schemas import MonitoringPolicy, MonitorNewSeasonsPolicy

_MONITOR_NEW_ALL_POLICIES: frozenset[MonitoringPolicy] = frozenset(
    {"all", "future", "missing", "latest_season"}
)


@dataclass(frozen=True, slots=True)
class EpisodeMonitorCandidate:
    season_number: int
    episode_number: int
    air_date_utc: datetime | None
    has_file: bool


def default_monitor_new_seasons(policy: MonitoringPolicy) -> MonitorNewSeasonsPolicy:
    """Derive default `monitor_new_seasons` from Add-time Monitoring Policy (Clarification Q4)."""
    return "all" if policy in _MONITOR_NEW_ALL_POLICIES else "none"


def evaluate_episode_monitored(
    episode: EpisodeMonitorCandidate,
    *,
    policy: MonitoringPolicy,
    highest_regular_season: int | None,
    now_utc: datetime | None = None,
) -> bool:
    """Compute initial `monitored` state for an episode under an Add-time Monitoring Policy.

    Season `0` (Specials) always starts unmonitored unless explicitly enabled by the user.
    """
    if episode.season_number == 0:
        return False

    now = now_utc or datetime.now(UTC)
    if policy == "all":
        return True
    if policy == "none":
        return False
    if policy == "future":
        if episode.air_date_utc is None:
            return True
        air = (
            episode.air_date_utc
            if episode.air_date_utc.tzinfo is not None
            else episode.air_date_utc.replace(tzinfo=UTC)
        )
        return air > now
    if policy == "missing":
        return not episode.has_file
    if policy == "existing":
        return episode.has_file
    if policy == "first_season":
        return episode.season_number == 1
    if policy == "latest_season":
        if highest_regular_season is None:
            return False
        return episode.season_number == highest_regular_season
    if policy == "pilot_only":
        return episode.season_number == 1 and episode.episode_number == 1
    return False


def compute_initial_monitoring(
    episodes: list[EpisodeMonitorCandidate],
    *,
    policy: MonitoringPolicy,
    now_utc: datetime | None = None,
) -> tuple[dict[int, bool], dict[tuple[int, int], bool]]:
    """Compute `(season_monitored_map, episode_monitored_map)` for a Series on Add."""
    regular_seasons = [ep.season_number for ep in episodes if ep.season_number > 0]
    highest_regular = max(regular_seasons) if regular_seasons else None

    episode_map: dict[tuple[int, int], bool] = {}
    seasons_seen: set[int] = set()
    for ep in episodes:
        seasons_seen.add(ep.season_number)
        episode_map[(ep.season_number, ep.episode_number)] = evaluate_episode_monitored(
            ep,
            policy=policy,
            highest_regular_season=highest_regular,
            now_utc=now_utc,
        )

    season_map: dict[int, bool] = {}
    for sn in seasons_seen:
        if sn == 0:
            season_map[sn] = False
        else:
            season_map[sn] = any(
                monitored for (ep_s, _ep_n), monitored in episode_map.items() if ep_s == sn
            )
    return season_map, episode_map


def should_monitor_newly_discovered_season(
    season_number: int,
    *,
    series_monitored: bool,
    monitor_new_seasons: MonitorNewSeasonsPolicy,
) -> bool:
    """Determine if a newly announced season during Metadata Refresh starts monitored (Q4)."""
    if season_number == 0:
        return False
    if not series_monitored:
        return False
    return monitor_new_seasons == "all"
