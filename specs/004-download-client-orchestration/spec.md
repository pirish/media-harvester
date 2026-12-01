# Feature Specification: Download Client Orchestration (qBittorrent, SABnzbd & Pluggable Clients)

**Feature Branch**: `004-download-client-orchestration`

**Created**: 2026-12-01

**Status**: Draft

**Input**: User description: "004: Download Client Orchestration (from docs/speckit/specs/004-download-client-orchestration.md)"

## Clarifications

### Session 2026-12-01

- Q: What should the default completed- and failed-download cleanup behavior be for Torrent (qBittorrent) vs. Usenet (SABnzbd) jobs? → A: Default `remove_completed=false` and `remove_failed=false` so Media Harvester never removes jobs from external download clients unless an operator explicitly opts in per client; when opted in, Usenet removal occurs after `imported` or failure, while Torrent removal still waits for both `imported` status AND client-confirmed seeding completion.
- Q: How should a Remote Path Mapping match a download client's host and normalize remote paths from different operating systems? → A: Match `RemotePathMapping.host` case-insensitively against the download client's configured hostname, normalizing path separators (`\` → `/`) and trailing slashes before longest-prefix matching.
- Q: Should Delay Profiles apply to manual interactive grabs, and how should pending delayed items be cancelled when a preferred release arrives? → A: Interactive manual grabs always bypass Delay Profiles; automatic/RSS grabs evaluate the highest-priority enabled profile matching the item's tags (falling back to the untagged default profile), and any `pending_delay` items for the same `(media_type, media_item_id)` are cancelled automatically once a preferred-protocol or manual grab is submitted.
- Q: Which attributes should match an entry in a media type's Blocklist to prevent re-grabbing a failed or rejected release? → A: Match within the same `media_type` if any of these match: `(indexer_id, release_guid)`, normalized `info_hash`, or normalized `(release_title, protocol, size_bytes)` when size is known.
- Q: What web interface additions should Feature `004` ship alongside the download client orchestration backend? → A: Extend the plugin management view with download client status/category summaries and a Remote Path Mappings editor; inside each enabled media workspace (never rendered for disabled domains), add Queue (with manual Remove + Blocklist/Search options), Blocklist, and Delay Profiles panels plus a Grab button on interactive search candidates.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Configure & Test qBittorrent and SABnzbd Clients (Priority: P1)

As a Homelab Curator, I want to connect my qBittorrent (Torrent) and SABnzbd (Usenet) servers with independent per-media-type category mappings (such as `harvester-movies`, `harvester-audiobooks`, `harvester-tv`, `harvester-music`, and `harvester-books`) and test connectivity so Media Harvester validates credentials, minimum client version, and configured categories before queuing any downloads.

**Why this priority**: Built-in qBittorrent and SABnzbd support immediately unlocks the two most widely deployed Torrent and Usenet download clients using Feature `002`'s exact public plugin contract.

**Independent Test**: Configure one qBittorrent client and one SABnzbd client backed by simulated client responses, run connection tests, and verify authentication, minimum supported version validation, discovered categories, and isolated per-media category assignment.

**Acceptance Scenarios**:

1. **Given** a qBittorrent server address, username, and password, **When** the operator tests the connection, **Then** the plugin authenticates with the server, verifies the client meets the minimum supported version, discovers available categories, and returns a clear success summary.
2. **Given** a SABnzbd server address and credential key, **When** the operator tests the connection, **Then** the plugin verifies the server version, authenticates the key, validates configured categories against the server's category list, and returns an actionable result.
3. **Given** a shared qBittorrent or SABnzbd server configured with separate per-media categories (for example, `movies-hd` for Movies and `tv-hd` for TV), **When** a Movies release is queued or polled, **Then** only the Movies category is assigned and tracked without affecting downloads in any other media category.

---

### User Story 2 - Delegate Grabbed Releases to the Right Download Client (Priority: P1)

As a User, when Media Harvester approves a Torrent or Usenet release, I want it to queue the `.torrent`/magnet descriptor in qBittorrent or the `.nzb` descriptor in SABnzbd with the media type's category, priority, and (for torrents) indexer seeding limits, and immediately record a tracked download item without Media Harvester ever transferring media files directly.

**Why this priority**: Reliable, strictly delegated download submission with failover and deterministic tracking is the core handoff between release discovery (`003`) and library importing (`005`).

**Independent Test**: Submit one validated Torrent descriptor and one validated Usenet descriptor to the download orchestrator; verify protocol-based routing to the highest-priority healthy client, category/priority/seeding-limit attachment, automatic failover when the primary client is offline or circuit-open, and immediate persistence of tracked download records.

**Acceptance Scenarios**:

1. **Given** an approved Torrent release descriptor (validated `.torrent` file or `magnet:` URI) for `movies`, **When** queued, **Then** the orchestrator selects the highest-priority enabled Torrent client matching `movies`, submits the job with the Movies category, configured initial paused state, and optional ratio and seeding-time limits, and persists a `TrackedDownload` record keyed by client and torrent info hash.
2. **Given** an approved Usenet release descriptor (validated `.nzb` file or permitted descriptor link) for `tv`, **When** queued, **Then** the orchestrator selects the highest-priority enabled Usenet client matching `tv`, uploads the `.nzb` with the TV category and configured priority, and persists a `TrackedDownload` record keyed by client and external queue identifier.
3. **Given** multiple Torrent clients exist at different priorities and the primary client is offline or has an open circuit breaker, **When** a torrent grab is submitted, **Then** the orchestrator automatically fails over to the next healthy enabled Torrent client (or records a clear grab failure diagnostic if none are healthy).

---

### User Story 3 - Monitor Download Queue, Remote Path Mapping & Completion Handoff (Priority: P1)

As an Operator running qBittorrent or SABnzbd on a separate host, container, or NAS, I want Media Harvester to poll active queue and history status, translate remote client output paths to local host paths via Remote Path Mappings, emit a completion handoff event when files are ready for import, and optionally clean up completed jobs only after seeding goals are satisfied.

**Why this priority**: Real-time queue visibility, accurate cross-container path translation, and seeding-safe cleanup are essential for unattended automation and protecting active torrent ratios (Constitution Principle VI).

**Independent Test**: Simulate downloads transitioning `queued -> downloading -> completed` in simulated qBittorrent and SABnzbd clients with a Remote Path Mapping (`/downloads/` → `/mnt/nas/downloads/`); verify live queue progress, deterministic local path translation, completion handoff emission, and seeding-aware post-import removal.

**Acceptance Scenarios**:

1. **Given** active downloads in qBittorrent and SABnzbd under an enabled media type's category, **When** the per-media Queue Sync task polls clients, **Then** that media type's Queue view reflects up-to-date progress percentage, remaining size, estimated time remaining, status, client name, protocol, and any active warnings.
2. **Given** a Remote Path Mapping configured for `host=sabnzbd`, `remote_path=/data/usenet/complete/`, and `local_path=/mnt/media/usenet/complete/`, **When** SABnzbd reports completion at `/data/usenet/complete/Movie.Title`, **Then** Media Harvester deterministically resolves the local import path to `/mnt/media/usenet/complete/Movie.Title` and emits a completion handoff event for the import pipeline (`005`).
3. **Given** a torrent completes downloading in qBittorrent and has been marked imported by the import pipeline, **When** seeding goals are later satisfied and completed-download removal is enabled, **Then** Media Harvester instructs qBittorrent to remove the torrent (honoring its configured remove-data preference) strictly after the client confirms seeding completion.

---

### User Story 4 - Failed Download Handling, Blocklist & Protocol Delay Profiles (Priority: P2)

As a Homelab Curator, I want failed Usenet unpacks or stalled Torrent downloads to be automatically blocklisted and retried with the next best release, and I want per-media Delay Profiles so I can prefer Usenet over Torrent (or vice versa) with a configurable wait window before grabbing a non-preferred protocol.

**Why this priority**: Automated failure recovery eliminates stuck queues, while Delay Profiles let hybrid Usenet + Torrent users optimize bandwidth, privacy, and ratio without manual intervention.

**Independent Test**: Simulate a failed SABnzbd unpack (CRC error or missing articles) for a tracked download and verify it records a failure history event, adds the release to that media type's Blocklist, optionally removes the failed job from SABnzbd, and triggers a fallback search excluding the blocklisted release. Independently test a Delay Profile configured to prefer Usenet with a 60-minute torrent delay and verify a non-cutoff torrent waits in `pending_delay` and cancels if a preferred Usenet release arrives before the window expires.

**Acceptance Scenarios**:

1. **Given** SABnzbd marks a tracked download as failed (such as verification/unpack failure or encrypted archive), **When** Queue Sync detects the failure, **Then** Media Harvester records a `DownloadFailed` history audit event, adds the release (`guid`, title, indexer, info hash, protocol, reason) to that media type's Blocklist, removes the failed job from SABnzbd if configured, and triggers an automatic fallback search if enabled.
2. **Given** an operator manually removes a queued item with "Blocklist release" and "Search for replacement" selected, **When** confirmed, **Then** Media Harvester removes the item from the external download client (honoring remove-data choice), records a Blocklist entry, and queues a replacement search.
3. **Given** a media type has a Delay Profile with `prefer_protocol=usenet`, `torrent_delay_minutes=60`, and `bypass_if_highest_quality=true`, **When** a non-cutoff torrent release is discovered, **Then** Media Harvester holds it in `pending_delay` for 60 minutes, cancels it if a preferred Usenet release arrives first, or submits it to the Torrent client once the delay window elapses.

---

### User Story 5 - Pluggable Additional Download Clients (Priority: P2)

As a Plugin Developer, I want to add support for another external download client (such as Transmission, Deluge, rTorrent, or NZBGet) by implementing the `DownloadClientPlugin` contract without modifying any core queue tracking, path mapping, or delay-profile logic.

**Why this priority**: Fulfilling Constitution Principle V guarantees that adding new Torrent or Usenet clients requires zero core modifications and inherits dynamic settings forms, fault isolation, and queue tracking automatically.

**Independent Test**: Load a reference third-party `DownloadClientPlugin` (such as a simulated Transmission client) via Feature `002`'s plugin registry, configure an instance through the dynamic form schema, submit a release, poll queue status, verify Remote Path Mapping and completion handoff, and verify capability-aware adaptation when optional features (like seed limits) are unsupported.

**Acceptance Scenarios**:

1. **Given** a third-party `DownloadClientPlugin` declaring `protocol="torrent"` and explicit capability flags (`supports_categories`, `supports_seed_limits`, `supports_remove_with_data`), **When** registered and enabled for an active media type, **Then** the download orchestrator routes eligible releases to it, tracks queue progress identically to built-in clients, and gracefully skips optional client features it does not advertise.

---

### Edge Cases

- **Client session expiry recovery**: When an external client (such as qBittorrent) invalidates an active authenticated session, the plugin transparently re-authenticates and retries the operation once before surfacing an error.
- **Duplicate release already present in client**: If qBittorrent already holds a torrent with the exact same `info_hash`, the plugin detects the existing item and attaches tracking cleanly instead of raising an opaque error.
- **Orphaned / manually added downloads in a managed category**: Downloads found in an enabled media type's configured category that were not grabbed by Media Harvester still appear in that media type's Queue with a clear "Unknown / Manual Import Required" warning so the operator can inspect, map, or remove them safely without silent auto-deletion.
- **Unmapped or unreachable local path**: When a client reports completion at a path that does not exist locally even after Remote Path Mapping translation, the tracked download transitions to `import_blocked` with an actionable warning naming the unmapped path and raises a System Health Check warning rather than failing silently.
- **Encrypted Usenet archives & stalled or missing-file torrents**: Client-reported failure reasons (password-protected/encrypted archive, missing articles, CRC failure, missing torrent files, or prolonged stall) are surfaced clearly as structured queue warnings and are eligible for automated or one-click failed-download recovery.
- **Disabled media type isolation**: Disabled media types expose zero queue/blocklist/delay-profile operations, schedule zero Queue Sync polling jobs, render zero workspace queue UI, and never touch downloads belonging to other categories on a shared download client server.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST expand and enforce the typed `DownloadClientPlugin` contract from Feature `002` to support protocol declaration (`torrent` or `usenet`), capability flags (`supports_categories`, `supports_tags`, `supports_priority`, `supports_paused_start`, `supports_seed_limits`, `supports_remove_with_data`, `supports_history`), connection testing (`test_connection()`), category discovery (`get_categories()`), delegated job submission (`add_download(ReleasePayload, DownloadOptions)`), active queue polling (`get_queue(categories)`), completed/failed history polling (`get_history(categories)`), and job removal (`remove_download(external_id, delete_files)`).
- **FR-002**: System MUST ship a built-in **qBittorrent** `DownloadClientPlugin` registered through Feature `002`'s standard plugin contract supporting session authentication with transparent re-authentication on session expiry, minimum client version verification, `.torrent` file upload and `magnet:` URI submission, category and tag assignment, sequential and first/last-piece options, paused start, per-job ratio and seeding-time limits, duplicate info-hash detection, queue and completion status polling, and seeding-safe removal.
- **FR-003**: System MUST ship a built-in **SABnzbd** `DownloadClientPlugin` registered through Feature `002`'s standard plugin contract supporting credential-key authentication, version and category discovery, `.nzb` file upload and permitted descriptor link submission, category and priority mapping, combined queue and history polling (capturing rapid completions and failures), failure-reason extraction, and job removal.
- **FR-004**: System MUST enforce isolated per-media-type download client configuration (separate category/label, default job priority, opt-in completed-download removal policy defaulting to `remove_completed=false`, and opt-in failed-download removal policy defaulting to `remove_failed=false` per client/media type) and protocol-aware priority routing with automatic failover across healthy enabled clients (honoring Feature `002` priority `1..100` ascending and circuit-breaker health state).
- **FR-005**: System MUST support deterministic **Remote Path Mappings** (`host`, `remote_path`, `local_path`) matched case-insensitively against the download client's configured hostname and applied via longest-prefix matching after normalizing path separators (`\` → `/`) and trailing slashes when translating external client output paths into local host paths, transitioning items with unreachable local paths to `import_blocked` with clear diagnostics and a System Health Check warning.
- **FR-006**: System MUST persist and maintain a `TrackedDownload` lifecycle state machine (`pending_delay` → `queued` → `downloading` → `paused` → `completed_pending_import` → `importing` → `imported` | `failed` | `import_blocked` | `removed`), schedule per-enabled-media Queue Sync polling strictly for enabled media types (zero polling jobs for disabled domains), emit `download.completed` handoff events for Feature `005` (Import Pipeline), and execute automatic post-import removal strictly when opted in (`remove_completed=true`)—immediately after `imported` for Usenet and strictly after both `imported` and client-confirmed seeding completion for Torrents.
- **FR-007**: System MUST support per-media-type **Delay Profiles** (ordered priority rules with preferred protocol `usenet` or `torrent`, `usenet_delay_minutes`, `torrent_delay_minutes`, `bypass_if_highest_quality`, `bypass_if_above_custom_format_score`, and optional tag targeting) evaluated strictly on automatic/RSS grabs (interactive manual grabs MUST always bypass Delay Profiles), selecting the highest-priority enabled tag-matching profile (falling back to the untagged default profile), holding non-preferred releases in `pending_delay`, automatically cancelling superseded `pending_delay` items for the same `(media_type, media_item_id)` when a preferred-protocol or manual grab is submitted, and automatically promoting expired pending items to download submission.
- **FR-008**: System MUST maintain a per-media-type **Blocklist** recording failed or operator-rejected releases (`guid`, `info_hash`, `release_title`, `size_bytes`, `indexer_id`, `protocol`, `reason`, `blocked_at`) alongside immutable `DownloadGrabbed` / `DownloadFailed` / `DownloadRemoved` history audit records, automatically exclude blocklisted releases from future grabs within the same `media_type` when any of `(indexer_id, release_guid)`, normalized `info_hash`, or normalized `(release_title, protocol, size_bytes)` (when size is known) match, and support automated or manual failed-download recovery (blocklist + optional client removal + fallback search event trigger).
- **FR-009**: System MUST expose Download Client management, Remote Path Mapping management, and per-enabled-media Grab, Queue, Pending, Delay Profile, and Blocklist operations (honoring Feature `001`/`002` RBAC: `admin` full control, scoped `curator` management within permitted media types, `readonly` read-only inspection within permitted media types, and `Not Found` for disabled media types). In the web interface, System MUST extend the plugin management view with download client status/category summaries and a Remote Path Mappings editor (reusing Feature `002`'s dynamic configuration forms with zero hardcoded per-plugin forms), add a Grab button on interactive search candidates, and render per-media Queue (with manual Remove + Blocklist/Search options), Blocklist, and Delay Profiles panels strictly inside enabled media workspaces (never rendered for disabled domains).
- **FR-010**: System MUST ship a documented reference third-party `DownloadClientPlugin` example demonstrating capability-aware custom client integration (such as a simulated Transmission-style client) that passes Feature `002`'s shared Plugin Contract Compliance suite and operates seamlessly with queue polling, Remote Path Mappings, and completion handoff without core code changes.

### Key Entities *(include if feature involves data)*

- **Download Client Configuration**: Configured download client plugin instance (persisted via Feature `002` plugin instances with per-media category mappings, priority, paused-start preference, and completed/failed removal policies).
- **Remote Path Mapping**: Path translation rule (`mapping_id`, `host`, `remote_path`, `local_path`) translating remote container/NAS client paths into local host paths.
- **Tracked Download**: Persisted lifecycle record (`download_id`, `media_type`, `media_item_id`, `client_instance_id`, `external_download_id`, `protocol`, `indexer_id`, `release_guid`, `info_hash`, `release_title`, `status`, `progress_percent`, `size_bytes`, `remaining_bytes`, `eta_seconds`, `remote_output_path`, `mapped_local_path`, `seeding_complete`, `delay_until`, `warnings`, `created_at`, `updated_at`).
- **Delay Profile**: Per-media-type protocol preference and wait-window rule (`profile_id`, `media_type`, `name`, `order`, `preferred_protocol`, `usenet_delay_minutes`, `torrent_delay_minutes`, `bypass_if_highest_quality`, `bypass_if_above_custom_format_score`, `tags`, `enabled`).
- **Blocklist Entry**: Per-media-type blocked release record (`entry_id`, `media_type`, `indexer_id`, `release_guid`, `info_hash`, `release_title`, `size_bytes`, `protocol`, `reason`, `source`, `created_at`).
- **Download History Event**: Immutable audit trail entry (`event_id`, `media_type`, `download_id`, `client_instance_id`, `event_type` in `{grabbed, completed, failed, removed, blocklisted}`, `release_title`, `protocol`, `details`, `created_at`).

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Built-in qBittorrent and SABnzbd plugins pass 100% of contract compliance checks (authentication, version/category discovery, job submission, queue and history polling, failure detection, removal, and session-expiry recovery) against recorded client fixtures.
- **SC-002**: Multi-media category isolation ensures a `movies` instance polling a shared qBittorrent or SABnzbd server performs 0 modifications, imports, or removals on downloads belonging to any other media category (such as `tv` or `audiobooks`), and registers 0 Queue Sync jobs for disabled media types.
- **SC-003**: A simulated failed SABnzbd download automatically transitions to `failed`, records a `DownloadFailed` history event and Blocklist entry, optionally removes the failed job, and emits a fallback search trigger within a single queue-poll cycle (60 seconds or less).
- **SC-004**: 100% of completed downloads matching a configured Remote Path Mapping resolve deterministically to the expected local host path, while 100% of unmapped/unreachable paths transition cleanly to `import_blocked` with a surfaced Health Check warning.
- **SC-005**: A third-party `DownloadClientPlugin` loaded via Feature `002`'s registry routes jobs, populates queue state, translates remote paths, and emits completion handoff events identically to built-in clients with zero core orchestration code modifications.

## Assumptions

- **Default Per-Media Categories & Safe Opt-In Cleanup**: When an operator adds a qBittorrent or SABnzbd client without customizing category mappings, sensible defaults apply per media type (`harvester-movies`, `harvester-audiobooks`, `harvester-tv`, `harvester-music`, `harvester-books`), overridable per client instance and per media type; automatic client job removal defaults to opt-in (`remove_completed=false`, `remove_failed=false`).
- **Default Queue Polling Cadence**: Per-enabled-media Queue Sync defaults to adaptive polling (every 30 seconds while active or pending downloads exist; every 90 seconds when idle) and publishes live queue updates to connected UI clients without excessive polling load.
- **Default Delay Profile**: Each enabled media type starts with a single default Delay Profile configured with `preferred_protocol=usenet`, `usenet_delay_minutes=0`, and `torrent_delay_minutes=0` (immediate grabs until the operator configures a wait window).
- **Dependencies**: Builds directly on Feature `001` (composable media-type runtime, task scheduler, RBAC, Health Check engine, event stream, structured logging), Feature `002` (plugin registry, instance configuration service, execution guard, shared outbound client, dynamic forms, and compliance harness), and Feature `003` (`ReleaseCandidate` and validated `ReleasePayload` descriptor handoff).
- **Scope Boundaries (Out of Scope for This Feature)**:
  - Direct BitTorrent peer-to-peer or NNTP binary payload downloading (permanently forbidden by Constitution Principle I).
  - File inspection, quality/custom-format scoring, renaming, hardlinking/moving, and library folder organization (deferred to `005: Decision Engine & Import Pipeline`).
  - Downstream media server library scan notifications and alerting webhooks (deferred to `011: Notifications & Media Server Hooks`).
