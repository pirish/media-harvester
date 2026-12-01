# Data Model: Indexer Framework (Torznab, Newznab & Custom Sites)

**Feature**: `003-indexer-framework` | **Migration**: `0003_indexer_framework.py` (extends `0002_plugin_registry.py`)

---

## 1. Persistent Database Tables (SQLite WAL & PostgreSQL 16+)

All three tables belong to core operational state, support SQLite and PostgreSQL (respecting `InstanceConfig.effective_db_schema`), and cascade-delete when their parent `plugin_instances` row is deleted.

### 1.1 `indexer_capabilities_cache`

Stores the latest discovered `IndexerCapabilities` manifest per configured indexer instance (`1:1` optional relationship with `plugin_instances`).

| Column | Type | Nullable | Constraints / Default | Description |
|---|---|---|---|---|
| `instance_id` | `String(36)` | No | PK, FK → `plugin_instances.instance_id` (`ON DELETE CASCADE`) | Indexer plugin instance identifier |
| `capabilities_json` | `Text` | No | Default `"{}"` | Serialized `IndexerCapabilities` JSON |
| `cached_at` | `DateTime(timezone=True)` | No | Default `utcnow` | UTC timestamp when capabilities were discovered |
| `updated_at` | `DateTime(timezone=True)` | No | Default `utcnow`, `onupdate=utcnow` | Last row update timestamp |

### 1.2 `indexer_quota_states`

Tracks daily query and grab usage **per indexer instance** (shared across all media types bound to that indexer, per Clarification Q1) with a deterministic **UTC midnight (`00:00:00Z`)** daily reset.

| Column | Type | Nullable | Constraints / Default | Description |
|---|---|---|---|---|
| `instance_id` | `String(36)` | No | PK, FK → `plugin_instances.instance_id` (`ON DELETE CASCADE`) | Indexer plugin instance identifier |
| `queries_today` | `Integer` | No | Default `0`, `CHECK (queries_today >= 0)` | Number of search/RSS API queries executed in the current UTC day |
| `grabs_today` | `Integer` | No | Default `0`, `CHECK (grabs_today >= 0)` | Number of descriptor payload fetches/grabs in the current UTC day |
| `quota_reset_at` | `DateTime(timezone=True)` | No | Next UTC midnight (`00:00:00Z`) | Boundary when `queries_today` and `grabs_today` automatically reset to `0` |
| `paused_until` | `DateTime(timezone=True)` | Yes | Default `NULL` | Optional pause expiry set by local cap exhaustion or upstream quota error (`500`/`501`/`429`) |
| `pause_reason` | `Text` | Yes | Default `NULL` | Secret-redacted human-readable diagnostic explaining why quota is paused |
| `updated_at` | `DateTime(timezone=True)` | No | Default `utcnow`, `onupdate=utcnow` | Last row update timestamp |

**Indexes**:
- `ix_indexer_quota_states_paused_until` on `(paused_until)`

### 1.3 `indexer_sync_states`

Tracks passive RSS Sync cursor state **per `(instance_id, media_type)`** (per Clarification Q1) so enabling multiple media types on a shared indexer maintains isolated RSS cursors.

| Column | Type | Nullable | Constraints / Default | Description |
|---|---|---|---|---|
| `instance_id` | `String(36)` | No | Composite PK, FK → `plugin_instances.instance_id` (`ON DELETE CASCADE`) | Indexer plugin instance identifier |
| `media_type` | `String(32)` | No | Composite PK | Canonical media domain (`movies`, `audiobooks`, `tv`, `music`, `books`) |
| `last_seen_guid` | `String(512)` | Yes | Default `NULL` | Newest item GUID seen on the previous successful RSS Sync |
| `last_seen_published_at` | `DateTime(timezone=True)` | Yes | Default `NULL` | Publish timestamp of the `last_seen_guid` item |
| `last_synced_at` | `DateTime(timezone=True)` | Yes | Default `NULL` | UTC timestamp of the last completed RSS Sync |
| `last_item_count` | `Integer` | No | Default `0`, `CHECK (last_item_count >= 0)` | Number of newly emitted candidates in the last RSS Sync |
| `updated_at` | `DateTime(timezone=True)` | No | Default `utcnow`, `onupdate=utcnow` | Last row update timestamp |

**Indexes**:
- `ix_indexer_sync_states_media_type` on `(media_type)`

---

## 2. Pydantic v2 Domain Models

### 2.1 `BaseIndexerConfig(PluginConfigSchema)`

Declarative configuration base inherited by `TorznabConfig`, `NewznabConfig`, and custom site indexer plugins so `DynamicPluginForm.tsx` renders all settings without hardcoded UI forms.

- **Operational Toggles**:
  - `enable_rss: bool = True`
  - `enable_automatic_search: bool = True`
  - `enable_interactive_search: bool = True`
- **Per-Media Category Mappings** (defaults align with Newznab/Torznab standard categories):
  - `categories_movies: list[str] = ["2000"]`
  - `categories_audiobooks: list[str] = ["3030"]`
  - `categories_tv: list[str] = ["5000"]`
  - `categories_music: list[str] = ["3000"]`
  - `categories_books: list[str] = ["7000", "7020"]`
  - Helper `categories_for_media_type(media_type: MediaType) -> list[str]` returns the isolated list for `media_type`.
- **Seeding / Retention / Quota Settings**:
  - `minimum_seeders: int | None = Field(default=None, ge=0)`
  - `seed_ratio: float | None = Field(default=None, ge=0.0)`
  - `seed_time_minutes: int | None = Field(default=None, ge=0)`
  - `retention_days: int | None = Field(default=None, ge=1)` (when `None`, Usenet retention flagging falls back to Feature `001`'s isolated `ScopedSetting(scope=f"media:{media_type}", key="retention_days")` if configured)
  - `max_daily_queries: int | None = Field(default=None, ge=1)`
  - `max_daily_grabs: int | None = Field(default=None, ge=1)`

### 2.2 `IndexerCapabilities` & `IndexerCategory`

- `IndexerCategory`: `id: str`, `name: str`, `parent_id: str | None = None`, `subcategories: list[IndexerCategory] = []`
- `IndexerCapabilities`:
  - `supports_search: bool = True`
  - `supports_movie_search: bool = False`
  - `supports_tv_search: bool = False`
  - `supports_music_search: bool = False`
  - `supports_book_search: bool = False`
  - `supports_audio_search: bool = False`
  - `supported_params: dict[str, list[str]] = {}` (keyed by mode: `"search"`, `"movie"`, `"tvsearch"`, `"music"`, `"book"`, `"audio"`, values normalized lowercase e.g. `["q", "imdbid", "tmdbid"]`)
  - `categories: list[IndexerCategory] = []`
  - `default_limit: int = Field(default=100, ge=1)`
  - `max_limit: int = Field(default=100, ge=1)`
  - `cached_at: datetime | None = None`

### 2.3 `SearchQuery` & `RssQuery`

- `SearchMode = Literal["automatic", "interactive", "rss"]`
- `SearchQuery`:
  - `media_type: MediaType`
  - `mode: SearchMode = "interactive"`
  - `query_text: str = ""`
  - `external_ids: dict[str, str] = {}` (normalized keys: `imdb`, `tmdb`, `tvdb`, `isbn`, `musicbrainz`, `rid`)
  - `season: int | None = Field(default=None, ge=0)`
  - `episode: int | None = Field(default=None, ge=0)`
  - `author: str | None = None`
  - `artist: str | None = None`
  - `album: str | None = None`
  - `title: str | None = None`
  - `year: int | None = Field(default=None, ge=1850, le=2200)`
  - `categories: list[str] = []` (overrides indexer per-media mapping only when non-empty)
  - `bypass_cache: bool = False`
  - `limit: int = Field(default=100, ge=1, le=500)`
  - `offset: int = Field(default=0, ge=0)`
- `RssQuery`:
  - `media_type: MediaType`
  - `categories: list[str] = []`
  - `limit: int = Field(default=100, ge=1, le=500)`
  - `offset: int = Field(default=0, ge=0)`

### 2.4 `ReleaseCandidate`

Canonical normalized release record emitted by every Torrent, Usenet, and custom site indexer:

- `indexer_id: str` (plugin `instance_id`)
- `indexer_name: str` (human-readable `display_name`)
- `indexer_priority: int = 25` (`1..100` ascending, used for deterministic ordering)
- `guid: str` (non-empty; falls back to `download_url` or `magnet_uri` if upstream omits `<guid>`)
- `title: str`
- `protocol: Literal["torrent", "usenet"]`
- `size_bytes: int | None = Field(default=None, ge=0)`
- `published_at: datetime | None = None` (UTC-normalized)
- `age_hours: float | None = Field(default=None, ge=0.0)` (computed from `published_at` if omitted)
- `download_url: str | None = None`
- `magnet_uri: str | None = None`
- `info_hash: str | None = None` (lowercase hex when present)
- `info_url: str | None = None`
- `categories: list[str] = []`
- `seeders: int | None = Field(default=None, ge=0)`
- `leechers: int | None = Field(default=None, ge=0)`
- `grabs: int | None = Field(default=None, ge=0)`
- `download_volume_factor: float | None = Field(default=None, ge=0.0)` (`0.0` = freeleech)
- `upload_volume_factor: float | None = Field(default=None, ge=0.0)`
- `minimum_seeders: int | None = Field(default=None, ge=0)`
- `seed_ratio: float | None = Field(default=None, ge=0.0)`
- `seed_time_minutes: int | None = Field(default=None, ge=0)`
- `flags: list[str] = []` (canonical sorted unique set: `freeleech`, `internal`, `password_protected`, `below_minimum_seeders`, `exceeds_retention`)
- `raw_attributes: dict[str, Any] = {}`

### 2.5 `ReleasePayload`

Validated, size-capped descriptor artifact returned by `fetch_release_payload` (Constitution Principle I):

- `kind: Literal["torrent_bytes", "magnet_uri", "nzb_bytes", "remote_url"]`
- `filename: str | None = None`
- `content_bytes: bytes | None = None` (required for `torrent_bytes` and `nzb_bytes`, strictly `<= max_descriptor_bytes`)
- `magnet_uri: str | None = None` (required for `magnet_uri`, validated `magnet:?` syntax)
- `remote_url: str | None = None` (required for `remote_url`, validated `http://` or `https://`; explicit custom-plugin opt-in only)
- `info_hash: str | None = None` (required for `torrent_bytes`; extracted from `xt=urn:btih:` / `xt=urn:btmh:` when available for `magnet_uri`)
- `info_hash_v2: str | None = None` (populated for BitTorrent v2 or hybrid `.torrent` files)
- `size_bytes: int = Field(ge=0)`

---

## 3. State Transitions & Invariants

### 3.1 Daily Quota State Lifecycle (`indexer_quota_states`)

```text
[Active: queries_today < max_daily_queries]
   │
   ├── (on each query/grab when now >= quota_reset_at)
   │      → reset queries_today=0, grabs_today=0, paused_until=None,
   │        quota_reset_at = next_utc_midnight(now)
   │
   ├── (queries_today reaches max_daily_queries OR upstream returns code 500/501/429)
   │      → set paused_until = quota_reset_at (or now + retry_after),
   │        pause_reason = redacted diagnostic
   │      → subsequent searches skip indexer and emit non-fatal warning
   │
   └── (at UTC midnight: now >= quota_reset_at)
          → automatically unpauses and resets counters to 0
```

### 3.2 RSS Sync Cursor Lifecycle (`indexer_sync_states`)

```text
[Initial: no row or last_seen_guid is None]
   │
   ├── Fetch page 0 ONLY (offset=0, limit=min(default_limit, 100))
   ├── Emit all normalized candidates on page 0 (newest first)
   └── Persist last_seen_guid = page[0].guid, last_seen_published_at, last_synced_at = now

[Steady State: last_seen_guid is set]
   │
   ├── Loop page = 0 .. (max_pages - 1):
   │     ├── Fetch page (offset = page * page_limit)
   │     ├── Iterate items in feed order:
   │     │     ├── If item.guid == last_seen_guid: STOP pagination immediately
   │     │     └── Else collect unseen candidate (deduplicated by guid within cycle)
   │     └── If page returned fewer items than page_limit: STOP pagination
   ├── Emit collected unseen candidates via EventBus + RSS listeners
   └── If unseen candidates non-empty: update last_seen_guid = unseen[0].guid
       Always update last_synced_at = now, last_item_count = len(unseen)
```

### 3.3 Descriptor Validation State Machine (`fetch_release_payload`)

1. If `candidate.magnet_uri` is present (and no `.torrent` bytes preferred/required) → validate `magnet:` URI syntax & info hash → return `ReleasePayload(kind="magnet_uri")`.
2. Else stream `candidate.download_url` with `follow_redirects=False` (up to 5 redirects):
   - On `3xx` with `Location` starting with `magnet:` → validate & return `ReleasePayload(kind="magnet_uri")`.
   - On `3xx` with HTTP(S) `Location` → resolve relative URL & continue redirect loop.
   - Check `Content-Length` header (`> max_descriptor_bytes` → reject `DESCRIPTOR_TOO_LARGE`).
   - Stream chunks accumulating bytes (`len > max_descriptor_bytes` → close stream & reject `DESCRIPTOR_TOO_LARGE`).
   - Reject `text/html` or HTML prefix (`<!doctype html`, `<html`) → `DESCRIPTOR_HTML_RESPONSE`.
   - For `protocol == "torrent"` → strict bencode parse + `info` dict check + SHA-1/SHA-256 `info_hash` extraction → `ReleasePayload(kind="torrent_bytes")`.
   - For `protocol == "usenet"` → `defusedxml` parse + verify `<nzb>` root and `<file>` elements → `ReleasePayload(kind="nzb_bytes")`.
3. Host boundary re-validates any custom plugin's returned `ReleasePayload` against the exact same rules before returning to callers.
