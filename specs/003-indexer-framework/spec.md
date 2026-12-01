# Feature Specification: Indexer Framework (Torznab, Newznab & Custom Sites)

**Feature Branch**: `003-indexer-framework`

**Created**: 2026-11-30

**Status**: Draft

**Input**: User description: "003: Indexer Framework (Torznab/Newznab) (from docs/speckit/specs/003-indexer-framework-torznab-newznab.md)"

## Clarifications

### Session 2026-11-30

- Q: How should daily indexer query and grab quotas be scoped and reset? → A: Track `queries_today` and `grabs_today` per indexer instance (shared across all bound media types) with a UTC midnight daily reset, while keeping RSS cursors separate per `(instance_id, media_type)`.
- Q: When retrieving a release descriptor from an indexer URL (not already a magnet link), should built-in plugins always fetch and validate the `.torrent` or `.nzb` file locally before handing it to a download client? → A: Built-in plugins always fetch and validate `.torrent`/`.nzb` descriptor bytes locally (seamlessly converting redirect-to-`magnet:` responses into `magnet_uri` payloads); pass-through `remote_url` is reserved for custom plugins that explicitly opt in.
- Q: How should the search orchestrator handle duplicate releases across indexers, threshold violations (`minimum_seeders` and `retention_days`), and default result ordering? → A: Deduplicate only identical `(indexer_id, guid)` within the same indexer; preserve all cross-indexer copies, attach non-destructive flags (`below_minimum_seeders`, `exceeds_retention`) instead of hiding candidates, and sort deterministically by indexer priority ascending then newest publish date first.
- Q: On an indexer's very first RSS Sync for a media type (when no `last_seen_guid` cursor exists yet), how many pages should it fetch and should it emit those items? → A: Fetch 1 page on initial sync, emit those latest candidates, and save the newest item as `last_seen_guid`; paginate up to `max_pages` (default 5) on subsequent syncs to catch up to the cursor.
- Q: What web interface additions should Feature `003` ship alongside the backend indexer framework and APIs? → A: Extend the plugin management view with indexer capability, daily quota, and RSS sync status inspection plus a Refresh Capabilities action, and add a media-scoped Interactive Search view inside each enabled media workspace (never rendered for disabled media types).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Configure & Test Torznab (Torrent) and Newznab (Usenet) Indexers (Priority: P1)

As a Homelab Curator, I want to add Torznab (Torrent, including Prowlarr and Jackett feeds) and Newznab (Usenet) indexers with their URL, credentials, per-media category mappings, and search toggles, and test connectivity so Media Harvester automatically discovers and caches each indexer's supported search modes, identifier filters, and category trees.

**Why this priority**: Built-in Torznab and Newznab support immediately unlocks the overwhelming majority of Torrent and Usenet ecosystems using the exact public plugin contract from Feature `002`.

**Independent Test**: Configure one Torznab indexer and one Newznab indexer backed by recorded protocol responses, run connection tests and capability refreshes, and verify discovered categories, supported search modes/identifiers (`imdbid`, `tmdbid`, `tvdbid`, `author`, `title`, text search), and error-code diagnostics (such as invalid credentials or API quota exceeded) are surfaced clearly.

**Acceptance Scenarios**:

1. **Given** a Torznab indexer URL and API key, **When** the user tests the connection or refreshes capabilities, **Then** the plugin queries indexer capabilities, parses supported search modes, supported identifier parameters, pagination limits, and category trees, validates the API key, caches capabilities, and returns a clear success summary.
2. **Given** a Newznab or Torznab indexer returning a standard protocol error code (such as invalid API key or daily API limit reached), **When** tested or queried, **Then** the plugin maps the error code into an actionable human-readable message and triggers per-indexer rate-limit backoff on quota errors.
3. **Given** an indexer configured with isolated per-media-type category mappings (for example, Movies mapped to `2000,2040`, TV to `5000`, Books to `7020`, Audiobooks to `3030`), **When** a search runs for Movies, **Then** only the Movies categories are sent to that indexer.
4. **Given** an indexer has independent toggles for RSS sync, automatic search, and interactive search, **When** an operator disables automatic search while keeping interactive search enabled, **Then** background automatic searches skip that indexer while manual interactive searches include it.

---

### User Story 2 - Unified Concurrent Search Across Torrent & Usenet Indexers (Priority: P1)

As a User searching for a movie, audiobook, TV episode, album, or eBook, I want Media Harvester to query all eligible Torrent and Usenet indexers for that media type concurrently and return a single normalized, protocol-aware list of release candidates even if one indexer is slow or failing.

**Why this priority**: Fast, fault-tolerant fan-out search producing a uniform candidate schema is the core input for interactive browsing and downstream release evaluation (`005`).

**Independent Test**: Run a search with both Torznab and Newznab indexers enabled plus one intentionally timing-out indexer; verify concurrent execution, best-mode query selection (identifier search with fallback to title/year text search), unified candidate fields (including swarm stats for Torrent and grabs/age/password flags for Usenet), and partial-failure warning reporting.

**Acceptance Scenarios**:

1. **Given** both Torznab and Newznab indexers are enabled for `movies`, **When** a search is executed with an external identifier (such as an IMDb or TMDB ID) alongside title and year, **Then** both indexers are queried concurrently using their strongest supported query mode (identifier search when supported by cached capabilities, automatically falling back to text search otherwise).
2. **Given** a Torznab result includes swarm metadata (seeders, peers/leechers, download/upload volume factors such as freeleech, info hash, and a magnet URI or `.torrent` link), **When** normalized, **Then** the candidate has `protocol="torrent"`, populated swarm and ratio flags, and its descriptor reference—without fetching any media content.
3. **Given** a Newznab result includes size, publish date, grabs, password flags, newsgroup, and an `.nzb` download link, **When** normalized, **Then** the candidate has `protocol="usenet"`, computed age, retention eligibility metadata, and its `.nzb` descriptor reference.
4. **Given** one configured indexer times out or errors while another succeeds, **When** the fan-out search completes, **Then** candidates from all healthy indexers are returned immediately together with a structured non-fatal warning naming the failed indexer.
5. **Given** an identical search query is repeated within a short configurable cache window (default 5 minutes), **When** queried again, **Then** cached raw results may be reused to conserve indexer API hits unless the caller explicitly requests a fresh bypass.

---

### User Story 3 - Scheduled RSS Sync for Passive Discovery (Priority: P1)

As a Homelab Curator, I want Media Harvester to periodically poll RSS feeds from RSS-enabled indexers per active media type so newly posted releases are discovered automatically without exhausting interactive search API quotas.

**Why this priority**: Passive RSS polling is the primary automation loop of `*arr` systems, minimizing indexer load while continuously surfacing new releases for enabled media domains.

**Independent Test**: Enable RSS on a test indexer backed by a multi-page feed across two polling cycles; verify per-indexer cursor state (`last_seen_guid`, `last_synced_at`) stops pagination cleanly once previously seen items are reached, skips indexers where RSS is disabled, and emits newly discovered candidates for downstream consumption.

**Acceptance Scenarios**:

1. **Given** an indexer with RSS enabled for an active media type and no existing cursor, **When** that media type's initial scheduled RSS Sync background task runs, **Then** it fetches 1 page of the latest feed items scoped to that media type's configured categories, emits those candidates, and persists the newest item identifier as `last_seen_guid` along with the sync timestamp.
2. **Given** a subsequent RSS Sync runs with an existing persisted cursor, **When** the feed contains new items ahead of previously seen items, **Then** it paginates up to the configured maximum page limit (default 5 pages), stops cleanly once the persisted cursor marker is reached, updates `last_seen_guid`, and emits only newly discovered items (never re-emitting previously seen items).
3. **Given** an indexer has `enable_rss` disabled (for example, an interactive-search-only tracker), **When** the scheduled RSS Sync task runs, **Then** that indexer is skipped cleanly.
4. **Given** a media type is disabled on the current instance (per Feature `001`), **When** RSS Sync tasks are registered and executed, **Then** zero RSS Sync jobs exist or execute for disabled media types.

---

### User Story 4 - Custom Website Indexer Extensibility & Strict Descriptor Payload Validation (Priority: P2)

As a Plugin Developer, I want to wrap a custom Torrent or Usenet website (such as a private tracker with a custom API or authenticated web endpoint) by implementing the `IndexerPlugin` contract without modifying core search orchestration, while guaranteeing that grabbing a release fetches only validated, size-capped descriptor metadata.

**Why this priority**: Custom site plugins fulfill Constitution Principle V while strict descriptor validation enforces Constitution Principle I (Zero Direct Transfers) at the runtime boundary.

**Independent Test**: Load a reference custom site indexer plugin via Feature `002`'s plugin registry alongside built-in Torznab/Newznab indexers, execute a unified search, and invoke descriptor payload retrieval against valid `.torrent`, magnet URI, valid `.nzb`, web login-page error, and oversized (>10 MB) responses to verify 100% validation enforcement.

**Acceptance Scenarios**:

1. **Given** a custom site plugin implementing `IndexerPlugin` registered through Feature `002`, **When** a search runs for its bound media types, **Then** the search orchestrator invokes it concurrently alongside built-in Torznab and Newznab indexers and merges its normalized `ReleaseCandidate` items identically.
2. **Given** a custom plugin that must retrieve a `.torrent` or `.nzb` file using its own authenticated session (because an external download client cannot sign in to the tracker), **When** descriptor retrieval runs, **Then** it fetches **only** the small `.torrent` or `.nzb` descriptor file (strictly size-capped, default 10 MB), validates its structure (valid `.torrent` metadata with extracted info hash, or valid `.nzb` document), and returns a `ReleasePayload` ready for handoff to a download client (`004`).
3. **Given** an indexer returns a web login page, corrupt bytes, or a response exceeding the descriptor size cap when fetching a release payload, **When** `fetch_release_payload` runs, **Then** the runtime rejects it with a structured diagnostic error and logs a redacted warning without forwarding invalid data downstream.

---

### Edge Cases

- **Daily query and grab quota enforcement**: Indexers support configurable `max_daily_queries` and `max_daily_grabs` counters (persisted per indexer instance across all bound media types and reset at UTC midnight), plus automatic detection of Newznab/Torznab quota error codes; once reached, the indexer pauses gracefully with a clear diagnostic rather than wasting failed requests.
- **Oversized or invalid descriptor payload & magnet redirects**: Any `.torrent` or `.nzb` download exceeding the configured byte cap (default 10 MB), or failing structural validation (invalid `.torrent` metadata, missing torrent info section, or invalid/non-NZB document), is rejected 100% of the time with structured logging. If a Torznab `.torrent` download URL responds with a redirect pointing to a `magnet:` URI (common with Prowlarr and Jackett), the plugin validates and converts it seamlessly into a `magnet_uri` payload.
- **Untrusted external feed security**: Malformed or hostile indexer responses (such as entity-expansion attacks or deeply nested documents) are safely rejected without crashing workers or exposing host files.
- **Tracker seeding & minimum seeder metadata**: Indexer instances support configurable `minimum_seeders`, `seed_ratio`, and `seed_time_minutes` preferences attached to normalized candidates; candidates whose seeder count is below `minimum_seeders` are non-destructively flagged with `below_minimum_seeders` (rather than hidden) for interactive visibility and downstream Decision Engine (`005`) evaluation.
- **Usenet retention flagging**: Indexer instances (and media-type defaults) support configurable `retention_days` so Usenet candidates older than the operator's Usenet provider retention are non-destructively flagged with `exceeds_retention` (rather than hidden) for interactive visibility and downstream Decision Engine (`005`) evaluation.
- **Query deduplication & result caching**: Identical search queries issued within a short configurable TTL window (default 5 minutes) reuse cached normalized results per indexer to conserve API hits, with an explicit cache-bypass option for forced refreshes.
- **Media-type disabled or zero eligible indexers**: Searching an enabled media type with zero active/eligible indexers returns an empty candidate list with a clear informational notice rather than an unhandled error; searching a disabled media type returns Not Found (honoring Feature `001` isolation).

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST expand and enforce the typed `IndexerPlugin` contract from Feature `002` to support protocol declaration (`torrent` or `usenet`), capability discovery (`get_capabilities()` returning `IndexerCapabilities`), connection testing (`test_connection()`), structured searching (`search(SearchQuery)`), passive feed polling (`fetch_rss(RssQuery)`), and strict descriptor retrieval (`fetch_release_payload(ReleaseCandidate)`).
- **FR-002**: System MUST ship a built-in **Torznab** `IndexerPlugin` registered through Feature `002`'s standard plugin contract supporting capability discovery, movie/tv/music/book/audiobook/generic search modes, Prowlarr and Jackett Torznab output compatibility, extended attribute parsing (seeders, peers/leechers, info hash, download/upload volume factors, freeleech/internal flags, magnet URIs, and `.torrent` descriptor links), and standard error-code mapping.
- **FR-003**: System MUST ship a built-in **Newznab** `IndexerPlugin` registered through Feature `002`'s standard plugin contract supporting capability discovery, standard search modes, extended attribute parsing (grabs, password flags, newsgroup, size, publish date/age, and `.nzb` descriptor links), and standard error-code/quota mapping.
- **FR-004**: System MUST enforce strict download delegation in `fetch_release_payload`: built-in Torznab and Newznab plugins MUST always fetch and validate `.torrent` and `.nzb` descriptor bytes locally (extracting v1/v2 info hash for torrents, verifying valid `.nzb` structure, and seamlessly converting redirect-to-`magnet:` responses into `magnet_uri` payloads) within a strict configurable size limit (default 10 MB) so indexer credentials never leak downstream; pass-through `remote_url` payloads are permitted ONLY when a custom plugin explicitly opts in. Any oversized, corrupt, web login-page, or non-descriptor payload MUST be rejected with structured redacted error logging.
- **FR-005**: System MUST normalize results from all Torrent, Usenet, and custom site indexer plugins into a canonical `ReleaseCandidate` schema containing: `indexer_id`, `indexer_name`, `indexer_priority`, `guid`, `title`, `protocol`, `size_bytes`, `published_at`, `age_hours`, `download_url`, `magnet_uri`, `info_hash`, `info_url`, `categories`, `seeders`, `leechers`, `grabs`, `download_volume_factor`, `upload_volume_factor`, `minimum_seeders`, `seed_ratio`, `seed_time_minutes`, `flags` (such as `freeleech`, `internal`, `password_protected`, `below_minimum_seeders`, `exceeds_retention`), and `raw_attributes`.
- **FR-006**: System MUST support per-indexer operational configuration including independent toggles for `enable_rss`, `enable_automatic_search`, and `enable_interactive_search`, per-media-type category mappings, priority ordering (`1..100` ascending from Feature `002`), tracker seeding rules (`minimum_seeders`, `seed_ratio`, `seed_time_minutes`), Usenet `retention_days`, and daily API quota caps (`max_daily_queries`, `max_daily_grabs`).
- **FR-007**: System MUST execute multi-indexer searches concurrently with bounded concurrency, per-indexer fault isolation (reusing Feature `002`'s timeout, rate-limiter, and circuit-breaker guard), automatic best-query-mode selection (identifier search falling back to text search based on cached `IndexerCapabilities`), short-TTL query result caching with bypass support, intra-indexer `(indexer_id, guid)` deduplication while preserving cross-indexer copies and non-destructively flagging `below_minimum_seeders`/`exceeds_retention`, deterministic default ordering (indexer priority ascending, then newest `published_at` first), and partial-failure tolerance returning healthy candidates alongside structured per-indexer warnings.
- **FR-008**: System MUST register scheduled per-media-type RSS Sync background tasks strictly for enabled media types (integrating with Feature `001`'s task runner), persist per-`(instance_id, media_type)` RSS cursor state (`last_seen_guid`, `last_synced_at`) separately from per-indexer-instance daily query/grab quota counters (shared across bound media types and reset at UTC midnight), fetch 1 page on initial sync (emitting those latest items and establishing `last_seen_guid`), paginate up to the configured maximum page limit on subsequent syncs stopping once the cursor is reached, and publish newly discovered candidates to an extensible event/hook seam for Feature `005` (Decision Engine).
- **FR-009**: System MUST expose Indexer management operations (list configured indexers with cached capabilities and quota/sync state, test connectivity, refresh capabilities) and media-scoped Search operations (supporting interactive search inspection and manual query execution strictly for enabled media types), honoring Feature `001`/`002` RBAC rules (`admin` full control, scoped `curator` search & own-media indexer management, `readonly` interactive read-only search within permitted media types). In the web interface, System MUST extend the plugin management view with indexer capability, daily quota, and RSS sync status inspection plus a Refresh Capabilities action (reusing Feature `002`'s dynamic configuration forms with zero hardcoded per-plugin forms), and provide a media-scoped Interactive Search view inside each enabled media workspace (never rendered for disabled media types).
- **FR-010**: System MUST ship a documented reference custom website indexer plugin demonstrating how to wrap a non-Torznab/non-Newznab site with custom authentication and authenticated `.torrent`/`.nzb` descriptor fetching while passing Feature `002`'s shared Plugin Contract Compliance suite.

### Key Entities *(include if feature involves data)*

- **Indexer Capabilities**: Cached discovery manifest per indexer instance (`instance_id`, `supports_search`, `supports_movie_search`, `supports_tv_search`, `supports_music_search`, `supports_book_search`, `supported_params`, `categories` tree with IDs/names/parent IDs, `default_limit`, `max_limit`, `cached_at`).
- **Search Query**: Media-type-aware discovery request (`media_type`, `mode` in `{automatic, interactive, rss}`, `query_text`, `external_ids` such as `imdb`, `tmdb`, `tvdb`, `isbn`, `musicbrainz`, `season`, `episode`, `author`, `artist`, `album`, `year`, `categories`, `bypass_cache`, `limit`).
- **Release Candidate**: Canonical normalized release record produced by any Torrent, Usenet, or custom indexer (carrying protocol, size, age, swarm/grab stats, ratio/seeding metadata, descriptor links, flags, and raw attributes).
- **Release Payload**: Validated, size-capped descriptor artifact returned by `fetch_release_payload` (`kind` in `{torrent_bytes, magnet_uri, nzb_bytes, remote_url}` where `remote_url` is reserved for explicit custom-plugin opt-in, `filename`, `content_bytes`, `magnet_uri`, `remote_url`, `info_hash`, `size_bytes`).
- **Indexer Quota State**: Persisted daily usage state per `instance_id` (shared across all media types bound to that indexer) tracking `queries_today`, `grabs_today`, `quota_reset_at` (next UTC midnight boundary), and any active quota-exhausted pause window.
- **Indexer Sync State**: Persisted RSS cursor state per `(instance_id, media_type)` tracking `last_seen_guid`, `last_seen_published_at`, and `last_synced_at`.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Built-in Torznab and Newznab plugins pass 100% of contract compliance checks against recorded real-world protocol fixtures spanning all five media domains (Movies, Audiobooks, TV Series, Music, and Books), including Prowlarr and Jackett Torznab output.
- **SC-002**: A concurrent fan-out search across 10 configured indexers (mixing Torrent and Usenet) completes within the slowest healthy indexer's latency plus 150 milliseconds of orchestration overhead while tolerating slow or failing indexers without losing healthy results.
- **SC-003**: 100% of attempts to retrieve a non-torrent, non-NZB, malformed, web login-page, or oversized (>10 MB) payload through `fetch_release_payload` are rejected with structured, secret-redacted diagnostic errors.
- **SC-004**: Repeated RSS Sync polling across multi-page feeds stops cleanly at the persisted cursor with 0 duplicate candidate emissions across cycles and 0 RSS Sync jobs registered for disabled media types.
- **SC-005**: A custom website indexer plugin loaded via Feature `002`'s registry participates alongside built-in Torznab and Newznab indexers in interactive searches and descriptor retrieval with zero core orchestration code modifications.

## Assumptions

- **Default Category Mappings**: When an operator adds a Torznab or Newznab indexer without customizing category mappings, sensible Newznab/Torznab standard defaults apply per media type (Movies `2000`, Audiobooks `3030`, TV `5000`, Music `3000`, Books `7000,7020`), overridable per indexer instance and per media type.
- **Default RSS Sync Interval & Page Cap**: Unless overridden, per-media RSS Sync defaults to every 15 minutes (`900` seconds); initial sync (when no cursor exists) fetches 1 page to establish `last_seen_guid`, and subsequent catch-up syncs cap at 5 pages (e.g., up to 500 items per sync cycle) to prevent runaway polling.
- **Default Quota Reset Window**: Daily query and grab counters (`max_daily_queries`, `max_daily_grabs`) are tracked per indexer instance (shared across all bound media types) across restarts and reset at UTC midnight (`00:00:00Z`).
- **Default Search Cache TTL**: Interactive and automatic search result caching defaults to 5 minutes (`300` seconds) in memory with bounded entry count and an explicit `bypass_cache` flag for fresh searches.
- **Dependencies**: Builds directly on Feature `001` (composable media-type runtime, task scheduler, RBAC, health checks, logging) and Feature `002` (plugin registry, instance configuration service, execution guard, shared outbound client, dynamic forms, and compliance harness).
- **Scope Boundaries (Out of Scope for This Feature)**:
  - Built-in CAPTCHA solving or anti-bot bypass engines such as FlareSolverr (permanently out of scope; operators may configure external network proxies or custom plugins if needed, and core never solves CAPTCHAs).
  - Direct BitTorrent peer-to-peer or NNTP binary payload downloading (permanently forbidden by Constitution Principle I).
  - External download client submission and queue polling (deferred to `004: Download Client Orchestration`).
  - Release quality ranking, custom formats, upgrade evaluation, and library file importing (deferred to `005: Decision Engine & Import Pipeline`).
