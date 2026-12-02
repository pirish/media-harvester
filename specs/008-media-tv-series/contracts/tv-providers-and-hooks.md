# Internal & Plugin Contracts: TV Series Media Module (`008-media-tv-series`)

**Branch**: `008-media-tv-series` | **Date**: 2026-12-02

---

## 1. Built-In TV Metadata Provider Plugins (`TvMediaModule.get_builtin_plugins()`)

Both plugins live in `src/media_harvester/media/tv/metadata_providers.py` and are exposed **strictly** when `tv` is enabled (zero footprint when `tv` is disabled — Principle III).

### 1.1 `TmdbTvMetadataProviderPlugin`
- **Plugin ID**: `builtin.metadata.tmdb_tv`
- **Category**: `"metadata"`
- **Config Schema (`TmdbTvConfig(PluginConfigSchema)`)**:
  - `api_key: SecretStr | None = None`
  - `read_access_token: SecretStr | None = None`
  - `base_url: str = "https://api.themoviedb.org/3"`
  - `language: str = "en-US"`
  - `cache_ttl_hours: int = Field(default=24, ge=1, le=720)`
- **Methods**: `test_connection`, `search`, `get_by_id` (returning canonical normalized series + seasons + episodes with UTC air dates, external IDs `tmdb_id`/`tvdb_id`/`imdb_id`, and synthesized sequential `absolute_episode_number` for regular seasons `>= 1`).

### 1.2 `TvdbV4MetadataProviderPlugin`
- **Plugin ID**: `builtin.metadata.tvdb_v4`
- **Category**: `"metadata"`
- **Config Schema (`TvdbV4Config(PluginConfigSchema)`)**:
  - `api_key: SecretStr`
  - `pin: SecretStr | None = None`
  - `base_url: str = "https://api4.thetvdb.com/v4"`
  - `language: str = "eng"`
  - `cache_ttl_hours: int = Field(default=24, ge=1, le=720)`
- **Methods**: `test_connection` (`POST /login`), `search` (`GET /search?type=series&query=...`), `get_by_id` (`GET /series/{id}/extended` + `/series/{id}/episodes/default` + `/series/{id}/episodes/absolute` merging native `absoluteNumber` and cross-IDs).

### 1.3 Priority Failover & Cross-ID Deduplication (Clarification Q1)
- `TvService` resolves all enabled `category="metadata"`, `media_type="tv"` instances ordered by ascending `priority`.
- Every call runs through `PluginExecutionGuard.execute(...)` with zero uncommitted SQLite write locks held across the call.
- On outage or open circuit, `TvService` falls back automatically to the next enabled TV provider.
- `add_series` deduplicates across any non-null `tvdb_id`, `tmdb_id`, or `imdb_id`.

---

## 2. TV Release Parser (`TvMediaParser`) & Custom Format Field Mapping

Located at `src/media_harvester/media/tv/parser.py`:
- Preserves all 7 existing Feature `005` TV quality IDs (`sdtv`, `webdl_720p`, `bluray_720p`, `webdl_1080p`, `bluray_1080p`, `webdl_2160p`, `bluray_2160p`) while expanding the ladder to 18 TV tiers (`sdtv`, `dvd`, `webrip_480p`, `webdl_480p`, `hdtv_720p`, `webrip_720p`, `webdl_720p`, `bluray_720p`, `hdtv_1080p`, `webrip_1080p`, `webdl_1080p`, `bluray_1080p`, `remux_1080p`, `hdtv_2160p`, `webrip_2160p`, `webdl_2160p`, `bluray_2160p`, `remux_2160p`).
- Structured `ParsedReleaseInfo.extra_tokens`:
  - `numbering_kind`: `"standard"` | `"daily"` | `"anime"` | `"season_pack"` | `"series_pack"` | `"unknown"`
  - `season_number`: `int | None`, `season_numbers`: `list[int]`
  - `episode_numbers`: `list[int]` (1 item for single ep, 2+ for multi-episode files)
  - `absolute_episode_numbers`: `list[int]` (for Anime)
  - `air_date`: `str | None` (`YYYY-MM-DD` for Daily)
  - `is_season_pack`: `bool`, `is_full_series_pack`: `bool`
  - `subgroup`: `str | None` (Anime `[SubGroup]`), `dual_audio`: `bool`, `dynamic_range`: `str | None`, `audio_codec`: `str | None`
- Custom Format field mapping:
  - `release_group`: fansub group or trailing `-Group`
  - `edition`: normalized traits (`"Dual Audio"`, `"HDR10"`, `"DV"`, `"Uncensored"`, `"10bit"`)
  - `codec`: video codec (`x264`, `x265`, `AV1`)
  - `source`: `WEBDL`, `WEBRip`, `HDTV`, `Bluray`, `Remux`, `DVD`, `SDTV`
  - `resolution`: `480p`, `720p`, `1080p`, `2160p`

---

## 3. Core Pipeline & Calendar Hooks Reused (Zero Core Breakage)

- `ImportPipelineService.register_domain_importer("tv", tv_service.import_completed_download)` (added in Feature `007`).
- `require_calendar_access("tv")` in `core/auth/dependencies.py` (added in Feature `007`) for `/api/v1/tv/calendar.ics`.
- `core/app.py` `_make_rss_handler` hooks `tv_service.process_rss_candidates(...)` into existing `tv.rss_sync`, plus conditional registration of `tv.metadata_refresh`, `tv.disk_sync`, and `TvHealthCheck`.

---

## 4. RBAC Access Matrix

| Endpoint Group | `readonly` | `curator` (`tv` scope) | `admin` |
|---|---|---|---|
| `GET` lookup, series, detail, scene-mappings, wanted, calendar, rename-preview, root-folders, preferences, artwork | Allowed | Allowed | Allowed |
| `GET /calendar.ics` (session, `X-Api-Key`, or redacted `?apikey=`) | Allowed | Allowed | Allowed |
| `POST/PUT/DELETE` series, refresh, season/episode monitor, episode-files, scene-mappings, search, interactive-search, grab, bulk-edit, bulk-delete, rename, import-scan, import-commit, manual-import | Denied (`403`) | Allowed | Allowed |
| `POST/DELETE /root-folders`, `PUT /preferences`, TVDB/TMDB TV Metadata Provider plugin config | Denied (`403`) | Denied (`403`) | Allowed |
