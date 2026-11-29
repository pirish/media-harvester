# Feature Specification: Download Client Orchestration (qBittorrent, SABnzbd & Pluggable Clients)

**Feature Branch**: `004-download-client-orchestration`  
**Milestone**: M1 — Platform Foundation & MVP Vertical Slice  
**Status**: Ready for `/speckit.specify`  
**Dependencies**: `002-plugin-architecture-and-registry`

---

## Overview

Implement the download delegation and queue-tracking engine via the pluggable `DownloadClientPlugin` contract, with production-ready built-in **qBittorrent** (Torrent) and **SABnzbd** (Usenet) plugins. Media Harvester queues approved releases into external download clients with media-type-specific categories/tags, tracks download progress and completion, translates remote filesystem paths via Remote Path Mappings, applies protocol Delay Profiles (Usenet vs. Torrent preference), and automatically handles failed downloads via blocklisting and retry—never downloading media payloads directly.

---

## User Scenarios & Testing

### User Story 1 — Configure & Test qBittorrent and SABnzbd Clients (Priority: P1)
As a Homelab Curator, I want to connect my qBittorrent (Torrent) and SABnzbd (Usenet) servers with independent per-media-type category mappings (e.g., `harvester-movies`, `harvester-tv`, `harvester-music`, `harvester-books`, `harvester-audiobooks`) and test connectivity.

**Independent Test**: Configure mock qBittorrent WebUI API v2 and mock SABnzbd API instances, run connection tests, and verify version detection, authentication, and category validation.

**Acceptance Scenarios**:
1. **Given** qBittorrent host, port, username, and password, **When** the user clicks "Test", **Then** the plugin authenticates via WebUI API v2 (`/api/v2/auth/login`), verifies minimum supported API version, and returns success.
2. **Given** SABnzbd host, port, and API key, **When** the user clicks "Test", **Then** the plugin calls `mode=version` and `mode=get_config` (categories), verifies authentication and category existence, and returns success.
3. **Given** a media type (e.g., `movies`) has its own configured category (`movies-hd`) on qBittorrent and SABnzbd, **When** a Movies release is queued, **Then** it is tagged with `movies-hd` without affecting `tv`'s category (`tv-hd`).

---

### User Story 2 — Delegate Grabbed Releases to the Right Download Client (Priority: P1)
As a User, when Media Harvester selects a Torrent or Usenet release, I want it to queue the `.torrent`/magnet in qBittorrent or `.nzb` in SABnzbd with priority, category, and (for torrents) indexer seeding limits, and immediately record a tracked download item.

**Independent Test**: Submit a torrent release candidate and a usenet release candidate to the Download Orchestrator; verify the torrent routes to qBittorrent with category + seed ratio/time goals and the usenet release routes to SABnzbd with category + priority, returning tracked download IDs.

**Acceptance Scenarios**:
1. **Given** an approved Torrent candidate (`.torrent` bytes or magnet URI) for `movies`, **When** queued, **Then** the orchestrator selects the highest-priority enabled Torrent client matching `movies`, submits the job with `category`, `paused` state (if configured), and optional `ratio_limit`/`seeding_time_limit`, and persists a `TrackedDownload` record keyed by client ID and torrent `info_hash`.
2. **Given** an approved Usenet candidate (`.nzb` bytes or URL) for `tv`, **When** queued, **Then** the orchestrator selects the highest-priority enabled Usenet client matching `tv`, uploads the NZB with `category` and `priority`, and persists a `TrackedDownload` record keyed by client ID and SABnzbd `nzo_id`.
3. **Given** multiple Torrent clients exist with different priorities and the primary client is offline/circuit-open, **When** a torrent grab is attempted, **Then** the orchestrator fails over to the next healthy enabled Torrent client (or marks grab failed cleanly if none available).

---

### User Story 3 — Monitor Download Queue, Remote Path Mapping & Completion Handoff (Priority: P1)
As an Operator running qBittorrent/SABnzbd on a separate container or NAS, I want Media Harvester to poll download queue/history status, map remote download paths to local paths, and emit a `download_completed` event when files are ready for import.

**Independent Test**: Simulate a download transitioning `queued -> downloading -> completed` in mock qBittorrent and mock SABnzbd with a Remote Path Mapping (`/downloads/` -> `/mnt/nas/downloads/`), and verify live queue state, mapped local path, and completion handoff trigger.

**Acceptance Scenarios**:
1. **Given** active downloads in qBittorrent and SABnzbd under an enabled media type's category, **When** the Queue Sync job polls clients, **Then** `/api/v1/{media_type}/queue` reflects real-time progress (percent, size remaining, ETA, status, client name, protocol, warnings).
2. **Given** a configured Remote Path Mapping (`host=sabnzbd`, `remote_path=/data/usenet/complete/`, `local_path=/mnt/media/usenet/complete/`), **When** SABnzbd reports completion at `/data/usenet/complete/Movie.Title`, **Then** Media Harvester resolves the local import path to `/mnt/media/usenet/complete/Movie.Title`.
3. **Given** a torrent completes downloading in qBittorrent and is imported by Media Harvester, **When** seeding goals are later met and `remove_completed_downloads` is enabled, **Then** Media Harvester instructs qBittorrent to remove the torrent (respecting `remove_data` settings) only after seeding completion is confirmed by the client.

---

### User Story 4 — Failed Download Handling, Blocklist & Protocol Delay Profiles (Priority: P2)
As a Homelab Curator, I want failed/corrupt Usenet or stalled Torrent downloads to be automatically blocklisted and retried with the next best release, and I want Delay Profiles so I can prefer Usenet over Torrent (or vice versa) with a configurable wait window.

**Independent Test**: Simulate a failed SABnzbd unpack (CRC/missing articles) for a tracked download; verify it is added to the media type's Blocklist, optionally removed from SABnzbd, and triggers an automatic re-search excluding the blocklisted release. Also test a Delay Profile delaying a torrent grab for 60 minutes while waiting for a preferred Usenet release.

**Acceptance Scenarios**:
1. **Given** SABnzbd marks a tracked download as `Failed` (e.g., verification/unpack error or encrypted archive), **When** Queue Sync detects the failure, **Then** Media Harvester records a `DownloadFailed` history event, adds the release (`guid`/title/indexer/hash) to that media type's Blocklist, removes the failed job from SABnzbd (if configured), and triggers an automatic fallback search if enabled.
2. **Given** a user manually removes an item from the Queue UI with "Blocklist release" and "Search for replacement" checked, **When** confirmed, **Then** the item is removed from the external download client, added to the Blocklist, and a new search is queued.
3. **Given** a media type has a Delay Profile configured as `prefer_protocol=usenet`, `torrent_delay_minutes=60`, `bypass_if_highest_quality=true`, **When** a non-cutoff torrent release is found via RSS, **Then** Media Harvester places it in a `Pending` state for 60 minutes and cancels it if a preferred Usenet release arrives first (or grabs it once the delay expires).

---

### User Story 5 — Pluggable Additional Download Clients (Priority: P2)
As a Plugin Developer, I want to add support for another client (e.g., Transmission, Deluge, rTorrent, NZBGet) by implementing `DownloadClientPlugin` without modifying any core queue or import logic.

**Independent Test**: Register a mock `Transmission` plugin implementing `DownloadClientPlugin`, configure an instance via the dynamic UI schema, queue a torrent, poll its status, and verify full compatibility with queue UI, remote path mapping, and completion handoff.

**Acceptance Scenarios**:
1. **Given** a third-party `DownloadClientPlugin` declaring `protocol="torrent"` and its supported capability flags (`supports_categories`, `supports_seed_limits`, `supports_remove_with_data`), **When** registered and enabled, **Then** the orchestrator routes torrent jobs to it and adapts optional behavior gracefully based on its declared capabilities.

---

## Edge Cases

- **Client session cookie expiry (qBittorrent SID)**: qBittorrent plugin transparently re-authenticates on `403 Forbidden` and retries the API call once before surfacing an error.
- **Duplicate torrent already in client**: If qBittorrent already holds the exact `info_hash`, the plugin detects and attaches tracking cleanly instead of throwing an opaque error.
- **Orphaned / manually added downloads in the configured category**: Downloads found in the media type's category that weren't grabbed by Media Harvester still appear in Queue with an "Unknown / Manual Import Required" warning so the user can map or ignore them safely.
- **Unmapped remote path (client path does not exist locally)**: Queue item enters `import_blocked` state with a clear warning ("Path `/downloads/...` does not exist locally — check Remote Path Mappings or volume mounts") and triggers a Health Check warning instead of silently failing.
- **SABnzbd encrypted / passworded archive or qBittorrent stalled/missing files**: Surfaced clearly in Queue warnings and eligible for automated or one-click failed-download recovery.

---

## Requirements

### Functional Requirements
- **FR-001**: System MUST define a typed `DownloadClientPlugin` contract supporting `protocol` (`torrent` | `usenet`), capability flags, `test_connection()`, `add_download(ReleasePayload, DownloadOptions)`, `get_queue(categories)`, `get_history(categories)`, `remove_download(download_id, delete_files)`, and `get_categories()`.
- **FR-002**: System MUST ship a built-in **qBittorrent** plugin supporting WebUI API v2 (cookie auth + auto-reauth, add via `.torrent` file upload or magnet URI, category assignment, tags, sequential/first-last piece options, paused start, ratio & seeding time limits, queue/completed status polling, removal).
- **FR-003**: System MUST ship a built-in **SABnzbd** plugin supporting SABnzbd REST API (API key auth, add via `.nzb` file upload or URL, category assignment, priority mapping, queue + history polling, failure reason extraction, removal).
- **FR-004**: System MUST enforce per-media-type client settings (separate category/label, priority, and removal policy per enabled media type) so multiple media types can safely share one qBittorrent/SABnzbd server without colliding.
- **FR-005**: System MUST support Remote Path Mappings (`host`, `remote_path`, `local_path`) applied deterministically when resolving client-reported output paths.
- **FR-006**: System MUST maintain a `TrackedDownload` state machine (`pending_delay` -> `queued` -> `downloading` -> `paused` -> `completed_pending_import` -> `importing` -> `imported` | `failed` | `import_blocked` | `removed`).
- **FR-007**: System MUST support per-media-type **Delay Profiles** (preferred protocol: Usenet vs Torrent, usenet delay, torrent delay, bypass-if-highest-quality, bypass-if-above-custom-format-score, tag targeting).
- **FR-008**: System MUST maintain a per-media-type **Blocklist** recording failed or user-rejected releases (by `guid`, `info_hash`, `release_title`, `indexer_id`, `protocol`, `reason`) and exclude blocklisted releases from future automatic grabs.
- **FR-009**: System MUST expose Queue, Pending, Blocklist, and Download Client CRUD APIs scoped appropriately (`/api/v1/download-clients`, `/api/v1/remote-path-mappings`, `/api/v1/{media_type}/queue`, `/api/v1/{media_type}/blocklist`).

### Key Entities
- **DownloadClientConfig**: Configured client plugin instance (`id`, `plugin_id`, `name`, `protocol`, `enabled`, `priority`, `remove_completed`, `remove_failed`, `media_category_map`, `settings`).
- **RemotePathMapping**: Path translation rule (`id`, `host`, `remote_path`, `local_path`).
- **TrackedDownload**: Active or recently completed download tracked by Media Harvester (`id`, `media_type`, `media_item_id`, `client_id`, `external_download_id`, `protocol`, `release_title`, `status`, `progress_pct`, `size_bytes`, `remaining_bytes`, `eta_seconds`, `output_path`, `warnings`).
- **DelayProfile**: Protocol preference and wait-window configuration scoped per media type.
- **BlocklistEntry**: Blocked release record scoped per media type.

---

## Success Criteria

- **SC-001**: Built-in qBittorrent and SABnzbd plugins pass full contract tests (auth, add, poll queue/history, fail detection, remove, session expiry recovery) against mocked API servers.
- **SC-002**: Multi-media category isolation ensures a `movies` instance polling a shared qBittorrent server never modifies, imports, or removes downloads belonging to the `tv` category.
- **SC-003**: A simulated failed SABnzbd download automatically transitions to blocklisted + triggers fallback search within one queue-poll cycle (<= 60 seconds).

---

## Out of Scope
- Built-in BitTorrent or Usenet downloading (permanently forbidden by Constitution Principle I).
- Actual file inspection, renaming, and library movement (`005-decision-engine-and-import-pipeline`).

---

## Technical Plan Hints (For `/speckit.plan`)

- **qBittorrent API v2**: Use `httpx.AsyncClient` with per-instance cookie jar; support multipart upload for `.torrent` bytes (`torrents/add`) and deterministic hash matching (`info_hash` computed from bencoded `.torrent` or extracted from `xt=urn:btih:...` magnet URI).
- **SABnzbd API**: Use `mode=addfile` (multipart NZB upload) returning `nzo_ids`; poll both `mode=queue` and `mode=history` (filtered by category) to capture rapid completions and failures.
- **Polling Cadence**: Adaptive polling (e.g., 30s when active downloads exist, 60–120s when idle) with SSE push notifications to connected UI clients so the Queue view feels live without frontend polling storms.
