# Feature Specification: Indexer Framework (Torznab, Newznab & Custom Sites)

**Feature Branch**: `003-indexer-framework-torznab-newznab`  
**Milestone**: M1 — Platform Foundation & MVP Vertical Slice  
**Status**: Ready for `/speckit.specify`  
**Dependencies**: `002-plugin-architecture-and-registry`

---

## Overview

Implement the search and release-discovery layer supporting **both Torrent and Usenet** indexers through the pluggable `IndexerPlugin` contract. Deliver production-ready built-in **Torznab** (Torrent, including Prowlarr/Jackett compatibility) and **Newznab** (Usenet) plugins alongside a clean SDK pattern for custom website indexer plugins. Normalize all discovered releases into a unified, protocol-aware candidate model and provide both scheduled RSS polling and on-demand (automatic & interactive) search—strictly without downloading any media payload directly.

---

## User Scenarios & Testing

### User Story 1 — Configure & Test Torznab (Torrent) and Newznab (Usenet) Indexers (Priority: P1)
As a Homelab Curator, I want to add Torznab and Newznab indexers with their URL, API key, and capabilities, and test connectivity so Media Harvester knows which search parameters and categories each indexer supports.

**Independent Test**: Add one Torznab indexer and one Newznab indexer backed by mocked XML responses (`?t=caps`), run connection tests, and verify discovered categories and supported search IDs (e.g., `imdbid`, `tvdbid`, `q`, `author`, `title`) are cached.

**Acceptance Scenarios**:
1. **Given** a Torznab indexer URL and API key, **When** the user clicks "Test", **Then** the plugin queries `?t=caps`, parses supported search modes and category IDs, validates the API key, and returns success with a capability summary.
2. **Given** a Newznab indexer returning an error code (e.g., `100` invalid API key or `500` API limit reached), **When** tested or queried, **Then** the plugin maps the error code to a clear human-readable status (and triggers rate-limit backoff on quota errors).
3. **Given** an indexer configured with per-media-type category mappings (e.g., Movies uses `2000,2040`, TV uses `5000`, Books uses `7020`, Audiobooks uses `3030`), **When** a Movies search runs, **Then** only the Movies categories are queried on that indexer.

---

### User Story 2 — Unified Search Across Torrent & Usenet Indexers (Priority: P1)
As a User searching for a movie, episode, album, book, or audiobook, I want Media Harvester to fan out queries concurrently across all eligible Torrent and Usenet indexers for that media type and return a single normalized list of release candidates.

**Independent Test**: Execute a search query with one Torznab and one Newznab mock indexer enabled; verify concurrent execution, normalized fields (title, protocol, size, age, seeders/leechers for torrent, grabs/password/age for usenet, download descriptor URL/magnet), and deduplication metadata.

**Acceptance Scenarios**:
1. **Given** both Torznab and Newznab indexers are enabled for `movies`, **When** a search is executed for `imdb_id=tt0133093`, **Then** both indexers are queried concurrently using their best supported query mode (ID search if supported, fallback to title/year text search).
2. **Given** a Torznab result includes `seeders`, `peers`, `downloadvolumefactor` (freelech), and `magneturl` or `.torrent` link, **When** normalized, **Then** the candidate has `protocol="torrent"`, populated swarm stats, and its download descriptor reference—without fetching any media content.
3. **Given** a Newznab result includes `size`, `pubDate`, `grabs`, and an `.nzb` download URL, **When** normalized, **Then** the candidate has `protocol="usenet"`, computed age in days/hours, and its NZB descriptor reference.
4. **Given** one indexer times out while another succeeds, **When** search completes, **Then** candidates from the healthy indexer are returned immediately along with a non-fatal warning indicating which indexer failed.

---

### User Story 3 — Scheduled RSS Sync for Passive Discovery (Priority: P1)
As a Homelab Curator, I want Media Harvester to periodically poll RSS feeds from enabled indexers per media type so newly posted releases are discovered automatically without hammering indexer search APIs.

**Independent Test**: Configure an indexer with RSS enabled and a mock RSS feed containing 20 items across 2 polling cycles; verify cursor/last-seen tracking prevents reprocessing old items and emits newly discovered candidates to the decision pipeline.

**Acceptance Scenarios**:
1. **Given** an indexer with RSS enabled for an active media type, **When** the scheduled RSS Sync job runs, **Then** it fetches the latest feed items for that media type's configured categories and tracks the last-seen item GUID/timestamp.
2. **Given** a subsequent RSS Sync runs, **When** the feed contains previously seen items, **Then** pagination stops once the last-seen marker is reached (respecting max page limit).
3. **Given** RSS Sync is disabled on a specific indexer (e.g., interactive-search-only tracker), **When** the scheduled RSS job runs, **Then** that indexer is skipped.

---

### User Story 4 — Custom Website Indexer Plugin Extensibility (Priority: P2)
As a Plugin Developer, I want to implement a custom torrent or usenet website indexer (e.g., a tracker with a custom JSON API or HTML search page) by subclassing `IndexerPlugin` without modifying core search orchestration.

**Independent Test**: Register a custom JSON-API torrent site plugin via `002`'s plugin registry, execute an interactive search alongside Torznab/Newznab, and confirm its results appear seamlessly in the unified candidate list and can be handed off for download grabbing.

**Acceptance Scenarios**:
1. **Given** a custom plugin implementing `IndexerPlugin` with `protocol="torrent"` and custom authentication headers/cookies, **When** a search runs for its declared media types, **Then** the orchestrator invokes it identically to built-in Torznab/Newznab plugins.
2. **Given** a custom plugin that must fetch a `.torrent` or `.nzb` payload using its own session/cookies (because the download client cannot log into the site directly), **When** a release is grabbed, **Then** the plugin's `fetch_release_payload(candidate)` method downloads **only** the small `.torrent` or `.nzb` descriptor file (size-capped, validated MIME/magic bytes) for upload to the download client.

---

## Edge Cases

- **Indexer API daily hit / grab limits**: Indexers expose configurable `max_daily_queries` and `max_daily_grabs` (plus automatic handling of Newznab/Torznab quota error codes); once hit, the indexer pauses gracefully until reset.
- **Oversized or invalid `.torrent` / `.nzb` descriptor**: If a site returns an HTML login page instead of valid bencoded `.torrent` or XML `.nzb` (or exceeds descriptor size cap, e.g., 10 MB), `fetch_release_payload` rejects it with a clear diagnostic error rather than passing garbage to the download client.
- **Tracker requires minimum seeders or ratio rules**: Indexer-level settings support `minimum_seeders`, `seed_ratio`, and `seed_time_minutes` metadata passed along to the download client on grab.
- **Usenet retention limit**: Indexer-level or media-type-level `retention_days` filters out Usenet releases older than the user's Usenet provider retention.
- **Multi-page search & query deduplication**: Identical queries within a short cache window (configurable TTL, e.g., 5 minutes for interactive search retries) can reuse cached raw results to conserve API hits.

---

## Requirements

### Functional Requirements
- **FR-001**: System MUST define a typed `IndexerPlugin` contract supporting `protocol` (`torrent` | `usenet`), capability declaration (`IndexerCapabilities`), `test_connection()`, `search(SearchQuery)`, `fetch_rss(RssQuery)`, and `fetch_release_payload(ReleaseCandidate)`.
- **FR-002**: System MUST ship a built-in **Torznab** plugin supporting Torznab XML specification (caps discovery, movie/tv/music/book/generic searches, `torznab:attr` parsing for seeders, peers, infohash, download/upload volume factors, magnet links, and `.torrent` URLs).
- **FR-003**: System MUST ship a built-in **Newznab** plugin supporting Newznab XML specification (caps discovery, standard search modes, `newznab:attr` parsing for grabs, password flags, group, size, age, and `.nzb` URLs).
- **FR-004**: System MUST enforce strict delegation in `fetch_release_payload`: ONLY valid `.torrent` files (bencode validated), magnet URIs, or `.nzb` XML files within a strict size limit (default 10 MB) may be retrieved by Media Harvester.
- **FR-005**: System MUST normalize results from all indexer plugins into a canonical `ReleaseCandidate` schema containing: `indexer_id`, `guid`, `title`, `protocol`, `size_bytes`, `published_at`, `download_url`, `magnet_uri`, `info_hash`, `info_url`, `categories`, `seeders`, `leechers`, `grabs`, `download_volume_factor`, `upload_volume_factor`, `flags` (e.g., freelech, internal, password_protected), and `raw_attributes`.
- **FR-006**: System MUST allow independent per-indexer toggles for `enable_rss`, `enable_automatic_search`, and `enable_interactive_search`, plus per-media-type category bindings and priority weights.
- **FR-007**: System MUST execute multi-indexer searches concurrently with bounded concurrency, per-indexer rate limiting, and partial-failure tolerance.
- **FR-008**: System MUST provide a scheduled per-media-type RSS Sync task with persisted per-indexer cursor state (`last_seen_guid`, `last_synced_at`) and configurable sync interval.
- **FR-009**: System MUST expose Indexer management APIs (`/api/v1/indexers`, test, caps refresh) and Search APIs (`/api/v1/{media_type}/search`) supporting interactive search inspection.
- **FR-010**: System MUST ship a documented reference custom site indexer template/example demonstrating how to wrap a non-Torznab/non-Newznab website.

### Key Entities
- **IndexerCapabilities**: Supported search types, supported ID params (`imdbid`, `tmdbid`, `tvdbid`, `rid`, `album`, `artist`, `author`, `title`, `isbn`), category tree, pagination limits.
- **SearchQuery**: Media-type-aware search request (`media_type`, `mode`, `query_text`, `external_ids`, `season`, `episode`, `author`, `artist`, `album`, `year`, `categories`, `is_interactive`).
- **ReleaseCandidate**: Canonical normalized release item returned by any Torrent or Usenet indexer.
- **ReleasePayload**: Validated descriptor (`kind`: `torrent_bytes` | `magnet_uri` | `nzb_bytes` | `remote_url`, `filename`, `content`, `info_hash`).
- **IndexerSyncState**: Persisted RSS cursor and daily query/grab quota counters per indexer instance.

---

## Success Criteria

- **SC-001**: Built-in Torznab and Newznab plugins pass contract tests against recorded real-world XML fixtures covering Movies, TV, Music, Books, and Audiobooks categories (including Prowlarr/Jackett Torznab output).
- **SC-002**: A fan-out search across 10 mock indexers (mix of Torrent and Usenet) completes within the slowest healthy indexer's latency + 150ms overhead.
- **SC-003**: Attempting to fetch a non-torrent/non-nzb or oversized payload via `fetch_release_payload` is rejected 100% of the time with structured error logging.

---

## Out of Scope
- Built-in FlareSolverr/CAPTCHA bypass engine (operators may configure an external HTTP proxy or custom plugin if needed; core never solves CAPTCHAs).
- Direct peer-to-peer or NNTP downloading (permanently forbidden by Constitution Principle I).

---

## Technical Plan Hints (For `/speckit.plan`)

- **XML Parsing**: Use `defusedxml` (prevent XXE vulnerabilities from untrusted indexer XML responses) for Torznab/Newznab XML parsing.
- **Torrent Metadata Validation**: Lightweight bencode parser to validate `.torrent` bytes and extract `info_hash` (v1 SHA-1 / v2 SHA-256) so grabbed jobs can be reliably correlated with qBittorrent even when submitted as `.torrent` files.
- **Fan-Out Execution**: `asyncio.TaskGroup` or `asyncio.gather(..., return_exceptions=True)` wrapped with `002`'s plugin execution guard (timeout + rate limiter + circuit breaker).
