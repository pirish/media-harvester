# Phase 0 Research: Indexer Framework (Torznab, Newznab & Custom Sites)

**Feature**: `003-indexer-framework` | **Date**: 2026-11-30

All technical decisions below resolve implementation choices for Feature `003` while maintaining full compliance with the Media Harvester Constitution (Principles I–VII) and existing Feature `001`/`002` primitives.

---

## 1. Hardened XML Parsing for Torznab, Newznab & NZB Payloads

- **Decision**: Add `defusedxml>=0.7.1,<1` to `pyproject.toml` and use `defusedxml.ElementTree` with `forbid_dtd=True`, `forbid_entities=True`, and `forbid_external=True` for all Torznab/Newznab `?t=caps`, search/RSS XML responses, and `.nzb` structural validation, enforcing a strict maximum response byte ceiling before parsing.
- **Rationale**: External Torznab/Newznab indexers and custom feeds are untrusted network inputs. `defusedxml` blocks XXE, external entity fetching, and billion-laughs entity-expansion DoS attacks out of the box with pure-Python portability and zero native compiler requirements.
- **Alternatives considered**:
  - Standard library `xml.etree.ElementTree`: Vulnerable to entity-expansion memory exhaustion attacks.
  - `lxml`: Introduces compiled C library (`libxml2`) build complexity and requires manually disabling entity resolution on every parser instance.

---

## 2. Strict `.torrent` Metadata Validation & v1/v2 `info_hash` Extraction

- **Decision**: Implement a focused, strict, recursion-bounded pure-Python bencode parser (`src/media_harvester/core/indexers/bencode.py`) that validates `.torrent` files and computes `info_hash` directly from the exact raw byte slice of the `info` dictionary value in the input buffer:
  - Extracts SHA-1 (40-char lowercase hex) for BitTorrent v1 and hybrid torrents, and SHA-256 (64-char lowercase hex, plus truncated 40-char v2 representation when needed) for BitTorrent v2 (`meta version == 2`) torrents.
  - Rejects non-dict root values, missing `info` dictionaries, trailing unparsed garbage bytes, invalid integer/byte-string encodings, and excessive nesting depth (>64 levels).
  - Provides a `magnet:` URI validator/parser (`validate_magnet_uri`) that verifies `magnet:?` syntax and normalizes `xt=urn:btih:` (40-char hex or 32-char base32 → 40-char lowercase hex) and `xt=urn:btmh:1220...` (v2 SHA-256).
- **Rationale**: Computing the info hash from the exact raw byte offsets of the `info` dictionary avoids hash corruption when trackers emit non-canonically ordered keys, eliminates unmaintained third-party bencode dependencies, stays 100% `mypy --strict` clean, and guarantees reliable torrent correlation with external clients like qBittorrent in Feature `004`.
- **Alternatives considered**:
  - Third-party packages (`bencodepy`, `torrentool`): Lack active maintenance, strict typing, or v2 info-hash support.
  - Decode-and-reencode for hashing: Fails whenever an upstream tracker produces slightly non-canonical bencode ordering inside `info`.

---

## 3. Descriptor Payload Fetching, Streaming Size Caps & `magnet:` Redirect Handling

- **Decision**: Implement a shared descriptor retrieval and validation module (`src/media_harvester/core/indexers/payload.py`) used by built-in plugins and enforced again as a host-boundary validation guard around any custom `IndexerPlugin.fetch_release_payload()` return value:
  - Uses `httpx` streaming (`client.stream("GET", url, follow_redirects=False)`) with an explicit redirect loop (max 5 hops). If any `3xx` `Location` header begins with `magnet:`, immediately intercept, validate, and return `ReleasePayload(kind="magnet_uri", ...)`.
  - Enforces `config.indexer_max_descriptor_bytes` (default `10_485_760` bytes / 10 MB) on both the `Content-Length` header (rejecting immediately before downloading) and incrementally while reading chunks (aborting as soon as cumulative bytes exceed the cap).
  - Detects and rejects HTML login/error pages (`text/html` content-type or leading `<!doctype html` / `<html` / `<head` bytes) and corrupt/non-descriptor files with a structured, secret-redacted `DescriptorValidationError`.
  - Built-in Torznab/Newznab plugins ALWAYS fetch and validate `.torrent`/`.nzb` bytes locally (Clarification Q2) so private indexer API keys in download URLs are never leaked to external download clients; `kind="remote_url"` is allowed only when a custom plugin explicitly opts in and supplies an `http://` or `https://` URL.
- **Rationale**: Prowlarr and Jackett frequently return HTTP `302` redirects pointing to `magnet:` URIs from `.torrent` download endpoints—`httpx`'s built-in `follow_redirects=True` raises `UnsupportedProtocol` on non-HTTP schemes. Explicit redirect handling solves this seamlessly, streaming byte caps prevent OOM, and host-boundary re-validation guarantees `SC-003` (100% rejection of invalid/oversized payloads) per Constitution Principle I.
- **Alternatives considered**:
  - Relying on `httpx` `follow_redirects=True`: Breaks whenever Prowlarr/Jackett redirects a download link to a `magnet:` URI.
  - Reading `response.content` into memory before checking size: Vulnerable to memory exhaustion if a misconfigured server streams a multi-gigabyte media file.

---

## 4. `IndexerPlugin` Contract Evolution & Declarative Configuration Schema

- **Decision**: Expand `IndexerPlugin` in `src/media_harvester/core/plugins/contracts.py` (remaining within `PLUGIN_API_VERSION = 1`) and provide a reusable `BaseIndexerConfig(PluginConfigSchema)` in `src/media_harvester/core/indexers/models.py`:
  - `IndexerPlugin` defines:
    - `protocol: ClassVar[IndexerProtocol]` (`"torrent"` or `"usenet"`) with an overridable `get_protocol(config)` helper for dual-protocol custom plugins.
    - `get_capabilities(config, ctx) -> IndexerCapabilities` (default implementation returns basic search/RSS capabilities so minimal plugins work out of the box).
    - `search(config, ctx, query: SearchQuery) -> list[ReleaseCandidate]`
    - `fetch_rss(config, ctx, query: RssQuery) -> list[ReleaseCandidate]`
    - `fetch_release_payload(config, ctx, candidate: ReleaseCandidate) -> ReleasePayload` (default implementation calls `fetch_and_validate_descriptor`).
  - `BaseIndexerConfig` declares standard operational fields rendered automatically by Feature `002`'s `DynamicPluginForm.tsx` (zero hardcoded frontend forms):
    - Toggles: `enable_rss`, `enable_automatic_search`, `enable_interactive_search` (all `bool`, default `True`).
    - Per-media category mappings (`string_list` fields compatible with `DynamicPluginForm.tsx`): `categories_movies` (default `["2000"]`), `categories_audiobooks` (default `["3030"]`), `categories_tv` (default `["5000"]`), `categories_music` (default `["3000"]`), `categories_books` (default `["7000", "7020"]`).
    - Seeding / retention / quota fields: `minimum_seeders`, `seed_ratio`, `seed_time_minutes`, `retention_days`, `max_daily_queries`, `max_daily_grabs` (all optional positive numbers/integers, default `None`).
  - Update `examples/plugins/sample_indexer.py` (keeping it concise) and ship a dedicated reference custom website indexer example (`examples/plugins/custom_site_indexer.py`) demonstrating custom JSON/cookie auth and authenticated `.torrent` descriptor fetching (`FR-010`).
- **Rationale**: Reusing `PluginConfigSchema` + `DynamicPluginForm.tsx` satisfies Constitution Principle V (dogfooding the exact public plugin contract with zero custom plugin forms) while keeping all Feature `002` tests and compliance assertions passing.
- **Alternatives considered**:
  - Storing indexer toggles/categories in a separate side-table outside `PluginInstance.settings_json`: Fragments configuration management, duplicates CRUD APIs, and forces hardcoded frontend forms.
  - Bumping `PLUGIN_API_VERSION` to `2`: Unnecessary pre-1.0 churn when all plugins are developed in-repo during M1.

---

## 5. Shared Torznab & Newznab XML Protocol Engine

- **Decision**: Implement a shared Nab protocol module (`src/media_harvester/core/indexers/nab.py`) consumed by two distinct built-in `IndexerPlugin` classes registered automatically in `create_app`:
  - `TorznabIndexerPlugin` (`plugin_id="torznab"`, `protocol="torrent"`)
  - `NewznabIndexerPlugin` (`plugin_id="newznab"`, `protocol="usenet"`)
  - Capabilities parsing (`?t=caps`): parses `<limits default="" max=""/>`, `<searching>` modes (`search`, `tv-search`, `movie-search`, `music-search`, `book-search`, `audio-search`) + comma-separated `supportedParams`, and nested `<categories><category><subcat/></category></categories>`.
  - Best-mode query builder: selects the richest supported search mode (`movie` with `imdbid`/`tmdbid`; `tvsearch` with `tvdbid`/`imdbid`/`tmdbid` + `season`/`ep`; `music` with `artist`/`album`; `book`/`audio` with `author`/`title`/`isbn`) based on cached `IndexerCapabilities`, falling back cleanly to text search (`t=search&q=...`) whenever IDs or specialized modes are unsupported.
  - Standard `<error code="..." description="..."/>` handling: maps `100`–`102` (invalid credentials/suspended account), `200`–`203` (missing/invalid parameter), `300` (not found), and `429`/`500`/`501` (API request/download limit reached → raises `IndexerQuotaExceededError` / `PluginRateLimitError` so both quota pause state and `PluginExecutionGuard` backoff engage).
  - Attribute normalization: handles both `torznab:attr` and `newznab:attr` namespaces, Prowlarr/Jackett quirks (`peers` vs `leechers`, `downloadvolumefactor=0` → `freeleech`, `magneturl` in `<enclosure>`/`<link>`/attributes, `password=1` → `password_protected`, `grabs`, `group`, `infohash`, RFC 2822 & ISO-8601 `pubDate`).
- **Rationale**: Torznab extends Newznab XML; sharing the hardened XML/query/error layer prevents parser divergence while keeping `torznab` and `newznab` cleanly isolated plugins with protocol-specific config defaults and test suites.
- **Alternatives considered**:
  - Separate hand-written parsers for Torznab and Newznab: High duplication and inconsistent edge-case handling across Prowlarr/Jackett/Newznab feeds.

---

## 6. Persistent Operational State, Concurrent Fan-Out & RSS Sync Isolation

- **Decision**:
  - **Persistence (Alembic migration `0003_indexer_framework.py`)**: Add 3 tables with `ForeignKey("plugin_instances.instance_id", ondelete="CASCADE")`:
    1. `indexer_capabilities_cache` (PK `instance_id`): cached `IndexerCapabilities` JSON + `cached_at`.
    2. `indexer_quota_states` (PK `instance_id`): `queries_today`, `grabs_today`, `quota_reset_at` (next UTC midnight `00:00:00Z`), `paused_until`, `pause_reason` — scoped per indexer instance across all bound media types (Clarification Q1).
    3. `indexer_sync_states` (PK `(instance_id, media_type)`): `last_seen_guid`, `last_seen_published_at`, `last_synced_at`, `last_item_count` — scoped per `(instance_id, media_type)` (Clarification Q1).
  - **Concurrent Fan-Out (`IndexerOrchestrationService`)**:
    - Resolves active enabled indexers for `media_type` via `PluginInstanceService.resolve_instances`, filters by `enable_automatic_search` / `enable_interactive_search`, skips instances whose daily quota is exhausted (after auto-resetting if `now >= quota_reset_at`), checks bounded in-memory LRU+TTL search cache (`default TTL=300s`, `max_entries=256`, bypassed when `bypass_cache=True`), and fans out with `asyncio.Semaphore(config.indexer_max_concurrency)` + `asyncio.gather(..., return_exceptions=True)` inside `PluginExecutionGuard.execute(...)`.
    - Deduplicates only identical `(indexer_id, guid)` within the same indexer, preserves all cross-indexer copies, attaches non-destructive `below_minimum_seeders` / `exceeds_retention` flags, and sorts deterministically by `(indexer_priority ASC, published_at DESC NULLS LAST, title ASC)` (Clarification Q3).
  - **Per-Media RSS Sync (`IndexerRssSyncService`)**:
    - Registered in `create_app` strictly for each enabled media type (`task_key=f"{media_type}.rss_sync"`, `interval_seconds=config.indexer_rss_sync_interval_seconds` default `900`, `media_type=media_type`). Disabled media types register zero RSS Sync jobs (Constitution Principle III).
    - Initial sync (no `last_seen_guid`): fetches **1 page**, emits those candidates, and persists newest GUID as `last_seen_guid`; subsequent syncs paginate up to `max_pages` (default `5`), stop immediately at `last_seen_guid`, emit only unseen candidates via `EventBus.publish("indexer.rss.discovered", ..., media_type=media_type)` plus an extensible in-process async listener list (`register_rss_listener`) for Feature `005` (Clarification Q4).
- **Rationale**: Separates volatile operational state from encrypted plugin configuration, avoids write-lock contention on `plugin_instances`, hits `<150ms` fan-out overhead across 10 indexers (`SC-002`), and guarantees zero duplicate RSS emissions (`SC-004`).
- **Alternatives considered**:
  - Storing cursors/quotas in memory only: Lost on container restart, breaking daily API quota limits and causing duplicate RSS emissions.
  - Using a single global `core.rss_sync` task for all media types: Violates Principle III's per-media isolation and prevents independent per-domain scheduling/triggers.

---

## 7. Frontend Integration (Plugins Capability/Quota Panel + Per-Media Interactive Search)

- **Decision**:
  - Extend [PluginsPage.tsx](file:///home/pirish/projects/media_apps/media-harvester/frontend/src/pages/PluginsPage.tsx) to query `GET /api/v1/indexers` and render an inline operational summary card for `category === "indexers"` instances showing protocol badge, cached capability summary (search modes, category count, cached timestamp), daily quota counters (`queries_today`, `grabs_today`, UTC reset), RSS sync cursor timestamps, and a **"Refresh Capabilities"** button calling `POST /api/v1/indexers/{instance_id}/refresh-capabilities`. Configuration creation/editing continues using `DynamicPluginForm.tsx` exclusively.
  - Create a reusable [InteractiveSearchPanel.tsx](file:///home/pirish/projects/media_apps/media-harvester/frontend/src/components/InteractiveSearchPanel.tsx) embedded in [WorkspaceShell.tsx](file:///home/pirish/projects/media_apps/media-harvester/frontend/src/workspaces/WorkspaceShell.tsx) (which is only mounted inside lazy-loaded enabled media workspaces), calling `POST /api/v1/{media_type}/search` with domain-tailored identifier inputs (`imdb`/`tmdb` for movies, `tvdb`/`season`/`episode` for TV, `artist`/`album` for music, `author`/`isbn` for books/audiobooks), a `bypass_cache` toggle, structured warning banners for partial failures, and a candidate results table showing protocol, title, indexer, size, age, swarm/grab stats, and non-destructive flags (`freeleech`, `below_minimum_seeders`, `exceeds_retention`, `password_protected`).
- **Rationale**: Delivers Clarification Q5 end-to-end while adhering strictly to Constitution Principles III (zero UI loaded for disabled domains), IV (domain-tailored search inputs inside each enabled workspace), and V (zero hardcoded per-plugin configuration forms).
- **Alternatives considered**:
  - Global `/search` page outside media workspaces: Violates Principle IV's dedicated domain UX and mixes incompatible query parameters across Movies, TV, Music, Books, and Audiobooks.
