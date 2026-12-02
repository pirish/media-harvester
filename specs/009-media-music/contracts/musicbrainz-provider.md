# Plugin Contract: MusicBrainz Metadata Provider (`musicbrainz`)

**Branch**: `009-media-music` | **Date**: 2026-12-02  
**Plugin Location**: `src/media_harvester/media/music/metadata_providers.py`  
**Registration**: Returned exclusively by `MusicMediaModule.get_builtin_plugins()` (zero presence when `music` is disabled).

---

## 1. Plugin Identity & Capabilities

- **Class**: `MusicBrainzMetadataProviderPlugin(MetadataProviderPlugin[MusicBrainzConfig])`
- **Plugin ID**: `"musicbrainz"`
- **Category**: `"metadata_provider"`
- **Supported Media Types**: `("music",)`
- **API Key Required**: `False` (zero-key out of the box)
- **Canonical Various Artists MBID**: `"89ad4ac3-39f7-470e-963a-56509c546377"`

---

## 2. Declarative Configuration Schema (`MusicBrainzConfig`)

Rendered dynamically in UI via JSON Schema (`x-ui` metadata, Constitution Principle V):

| Field | Type | Default | Constraints |
|-------|------|---------|-------------|
| `base_url` | `HttpUrl` / `str` | `"https://musicbrainz.org/ws/2"` | Custom mirror URL supported (`http://` or `https://`, trailing slash stripped) |
| `cover_art_base_url` | `HttpUrl` / `str` | `"https://coverartarchive.org"` | Custom Cover Art Archive mirror supported |
| `rate_limit_per_second` | `float` | `1.0` | `> 0.0` and `<= 100.0`; strictly enforced by async interval limiter |
| `user_agent` | `str` | `"MediaHarvester/0.1.0 (+https://github.com/media-harvester/media-harvester)"` | Descriptive User-Agent required by MusicBrainz API etiquette |
| `timeout_seconds` | `float` | `15.0` | `1.0 .. 60.0` |
| `fetch_cover_art` | `bool` | `True` | When enabled, fetches cover art into `<data_dir>/cache/music/artwork/` |

---

## 3. Contract Methods

All HTTP calls execute through `ctx.http_client` (injectable `httpx.MockTransport` for contract tests) and `PluginExecutionGuard` (timeouts, circuit-breaking, structured errors).

### `test_connection(config, ctx) -> PluginTestResult`
- Issues `GET {base_url}/artist/89ad4ac3-39f7-470e-963a-56509c546377?fmt=json` respecting the rate limiter and `User-Agent` header.
- Returns `ok=True` with mirror host info on `200`, or structured error message on network/HTTP failure.

### `search(config, ctx, query: str, media_type: MediaType, **kwargs) -> list[MetadataSearchResult]`
- Supports `entity="artist"` (default) and `entity="album"`.
- If `query` matches UUID regex (`[0-9a-f]{8}-...`), performs direct lookup (`GET {base_url}/artist/{mbid}?fmt=json` or `/release-group/{mbid}?inc=artist-credits&fmt=json`).
- Otherwise issues `GET {base_url}/artist?query=...&fmt=json&limit=25` or `GET {base_url}/release-group?query=...&fmt=json&limit=25`.
- Returns `MetadataSearchResult` items with `media_type="music"`, `external_id=mbid`, `title`, `year`, `overview` (disambiguation/type), `poster_url` (Cover Art Archive URL), and rich metadata in `.extra` (`entity`, `sort_name`, `disambiguation`, `artist_type`, `primary_type`, `secondary_types`, `artist_name`, `artist_mbid`, `genres`, `score`).

### `get_details(config, ctx, external_id: str, media_type: MediaType, **kwargs) -> MetadataItemDetails`
- For `entity="artist"` (default): fetches `GET {base_url}/artist/{mbid}?inc=release-groups+tags+genres&fmt=json` (paginating `/release-group?artist={mbid}&limit=100&offset=...` if `release-group-count > 100`) and populates `.extra["release_groups"]` with primary type, secondary types, first release date, and disambiguation.
- For `entity="album"` (Release Group): fetches `GET {base_url}/release-group/{rg_mbid}?inc=artist-credits+tags+genres&fmt=json` AND `GET {base_url}/release?release-group={rg_mbid}&inc=media+recordings+artist-credits+labels&limit=100&fmt=json`, returning all candidate `AlbumRelease` editions with per-disc `Track` lists (medium number, medium format, track number, title, per-track artist credit, duration in ms, recording MBID).

### `fetch_cover_art(config, ctx, release_group_mbid: str) -> tuple[bytes, str] | None`
- Issues `GET {cover_art_base_url}/release-group/{release_group_mbid}/front-500` (following redirects).
- Returns `(image_bytes, content_type)` on `200`, or `None` on `404` / unavailable without failing metadata refresh.
- Caller persists bytes strictly inside `<data_dir>/cache/music/artwork/` — NEVER in user Music Root Folders.

---

## 4. Rate Limiting & Fault Isolation Guarantees

- Each configured MusicBrainz client enforces minimum spacing `1.0 / config.rate_limit_per_second` seconds between outgoing requests to `base_url` via an async monotonic gate (`asyncio.Lock` + `time.monotonic()`).
- HTTP `503` / `429` responses surface structured retryable errors to `PluginExecutionGuard`, honoring `Retry-After` if present and tripping the circuit breaker on sustained upstream outages without blocking other domains or crashing the server.
- Changing `base_url` or `rate_limit_per_second` in Music Settings takes effect immediately on the next request with zero restart or code change (`SC-003`).
