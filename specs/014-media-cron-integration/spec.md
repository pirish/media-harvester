# Feature Specification: Media-Cron Delegated Processing & Ad-Hoc Integration

**Feature Branch**: `014-media-cron-integration`

**Created**: 2026-12-18

**Status**: Draft

**Input**: User description: "Media-cron and media-harvester have some overlap with functionality. Create specs for each application to integrate them together — with media-harvester as brain & catalog, media-cron as optional delegated execution engine & ad-hoc feeder, hybrid durable job queue + optional push trigger, unified notifications/deconfliction/metadata/triage, and full standalone independence."

---

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Delegate Post-Download Processing & File Transfers to Media-Cron (Priority: P1) 🎯 MVP

As a homelab operator running both Media Harvester and Media-Cron, I want to opt in per media domain to delegate post-download file processing (container integrity verification, junk/sample cleanup, optional e-book conversion and metadata tagging, high-speed native or custom file transfers, failure resumption, and torrent seeding relocation) to Media-Cron while Media Harvester remains the authoritative brain for searching, grabbing, quality/upgrade decisions, catalog metadata, naming templates, and notifications.

**Why this priority**: Eliminating duplicate post-download processing while combining Media Harvester's authoritative library catalog with Media-Cron's specialized file-transfer and post-processing capabilities is the core value of integrating the two applications.

**Independent Test**: Enable Media-Cron delegation for one media domain (such as Movies or Books) while leaving another domain on the built-in importer. Complete a managed download in the delegated domain, have a Media-Cron worker claim the delegated job, verify the job carries authoritative metadata, target paths, upgrade recycle-bin instructions, and media-server notification suppression, submit a completion callback, and confirm Media Harvester updates the library file record, marks the download imported, records history, and dispatches downstream media server and chat notifications without re-running local file transfers.

**Acceptance Scenarios**:

1. **Given** a media domain configured with Media-Cron delegation enabled and a completed managed download that passes decision and naming checks, **When** Media Harvester prepares the download for import, **Then** it enqueues a durable delegated import job containing authoritative catalog metadata, external identifiers, resolved target paths, transfer mode, upgrade recycle-bin instructions, and media-server notification suppression rather than executing local file transfers.
2. **Given** one or more pending delegated jobs for enabled media domains, **When** an authenticated Media-Cron worker claims work, **Then** Media Harvester atomically leases eligible jobs with a bounded lease duration and unique lease token so no two workers can process the same job concurrently.
3. **Given** an active leased job performing a long transfer over network storage, **When** the worker sends periodic heartbeats with its lease token and progress status, **Then** Media Harvester extends the lease expiration and surfaces live processing progress in the download queue and event stream.
4. **Given** a worker reports successful completion with the resulting destination file paths, recycled file records, and transfer telemetry, **When** Media Harvester validates the callback and verifies destination files read-only, **Then** it updates the domain library file records, writes immutable history entries, marks the tracked download imported, and triggers Media Harvester's centralized media server and messaging notifications.
5. **Given** Media-Cron integration is disabled (the default) or enabled only for Books while Movies uses the built-in importer, **When** a Movie download completes, **Then** Media Harvester imports the Movie independently using its built-in file transfer engine with zero dependency on Media-Cron.

---

### User Story 2 - Hybrid Low-Latency Push Triggers & Multi-Instance Fleet Compatibility (Priority: P1)

As an operator who wants near-instant post-download imports without sacrificing container-native resilience, I want Media Harvester to support both pull-based job claiming (for scheduled batch workers) and optional low-latency push wake-up triggers (via an authenticated webhook or co-located local trigger plugin), working seamlessly across single-domain, combined, multi-instance fleet, and split web/worker deployments.

**Why this priority**: Operators running scheduled batch workers need durable pull semantics, while operators running continuous workers want immediate processing when a download finishes; supporting both via the same durable job queue ensures zero missed jobs regardless of topology.

**Independent Test**: Configure the optional Media-Cron push trigger target with a shared signing secret, enqueue a delegated job, verify a signed wake-up trigger is emitted asynchronously, simulate a dropped/unreachable push delivery, and verify the job remains durable in the queue and is successfully claimed on the next scheduled poll.

**Acceptance Scenarios**:

1. **Given** an administrator configures the optional Media-Cron push trigger plugin with a valid webhook endpoint and signing secret, **When** they run a connectivity test, **Then** Media Harvester verifies reachability and signature acceptance and reports a passing connection check with all secrets masked.
2. **Given** a delegated job is enqueued and a push trigger target is enabled for that media domain, **When** the job becomes ready, **Then** Media Harvester asynchronously dispatches a lightweight, signed wake-up signal referencing the job without blocking the import pipeline, while requiring the worker to authenticate and claim the full payload from the job queue.
3. **Given** the push trigger endpoint is unreachable or disabled (pure scheduled-poll mode), **When** a delegated job is enqueued, **Then** the job remains durably queued and is picked up cleanly by the next scheduled Media-Cron poll without data loss.
4. **Given** a multi-instance fleet where separate Media Harvester instances manage different enabled domains (e.g., Movies on Instance A, Books on Instance B), **When** Media-Cron connects to each instance via capability discovery, **Then** each instance exposes strictly its own enabled domains, enforces domain isolation, and reconciles shared push-trigger configuration cleanly via shared declarative configuration sync.

---

### User Story 3 - Torrent Client Deconfliction & Seeding Relocation Coordination (Priority: P2)

As an operator running both Media Harvester and Media-Cron against the same download client (such as qBittorrent), I want Media Harvester to expose an authoritative snapshot of its managed download categories, client profiles, and active download identifiers, and to optionally instruct Media-Cron to relocate seeding payloads after import, so the two applications never fight over the same torrents or break seeding ratios.

**Why this priority**: Shared torrent clients are the highest-risk overlap conflict between the two apps; without explicit ownership coordination, Media-Cron could prematurely move, tag, or duplicate downloads that Media Harvester is actively managing.

**Independent Test**: Configure download clients with per-media Harvester categories and active tracked downloads, query the managed-downloads endpoint as an authenticated Media-Cron worker, verify all active categories and download hashes are returned scoped to enabled domains, and verify that delegated torrent jobs include seeding preservation and optional relocation directives.

**Acceptance Scenarios**:

1. **Given** Media Harvester has configured download clients and active tracked downloads across enabled domains, **When** Media-Cron requests the managed-downloads deconfliction snapshot, **Then** Media Harvester returns all active Harvester-managed categories, client identifiers, active download hashes, and managed source root paths for its enabled domains.
2. **Given** a delegated torrent import job where torrent seeding must be preserved, **When** Media Harvester generates the job payload, **Then** it explicitly marks seeding preservation as required and optionally includes configured post-import seeding relocation directives (target location, completion tag/category, pause policy).
3. **Given** Media-Cron reports that a delegated torrent was successfully relocated and tagged after import, **When** Media Harvester processes the completion callback, **Then** it records the relocation details in download history and honors its own post-import removal safeguards without prematurely deleting actively seeding torrents.

---

### User Story 4 - Accept Ad-Hoc / Unmanaged Media Intake from Media-Cron (Priority: P2)

As a homelab user who occasionally downloads media manually outside Media Harvester (e.g., dropped into an ad-hoc folder or grabbed manually in a torrent client), I want Media-Cron to clean, validate, optionally convert, and submit those unmanaged items to Media Harvester so they are matched against my library catalog, imported or registered cleanly, and trigger centralized media server notifications.

**Why this priority**: Enables a unified library workflow where Media Harvester manages automated grabs and remains the single source of truth for the library even when files originate from outside Media Harvester.

**Independent Test**: Submit an ad-hoc intake payload from an authenticated Media-Cron worker for an enabled domain in both `staged_for_import` and `already_organized` dispositions, verify matching items are imported/registered with centralized notifications fired, duplicate submissions are handled idempotently, and unmatched items are surfaced cleanly for manual import.

**Acceptance Scenarios**:

1. **Given** Media-Cron submits a cleaned, verified ad-hoc item with `staged_for_import` disposition for an enabled domain, **When** Media Harvester evaluates the submission against its library catalog and metadata hints, **Then** high-confidence matches for tracked library items are imported into the library with history recorded and centralized media server notifications triggered.
2. **Given** Media-Cron submits an ad-hoc item that does not match an existing tracked library entry and the domain's opt-in auto-add setting is disabled (default), **When** Media Harvester processes the submission, **Then** it queues the item for interactive manual import, preserves Media-Cron's detected metadata hints, and dispatches a manual-interaction notification so the operator can approve or assign it from the web UI.
3. **Given** Media-Cron submits an ad-hoc item with `already_organized` disposition pointing to files already placed in a configured root folder (matching an existing library entry, or matching a high-confidence metadata result when the domain's opt-in auto-add setting is enabled), **When** Media Harvester processes the submission, **Then** it validates the files read-only, registers them in the domain library (creating any newly auto-added entry as unmonitored by default), records history, and emits centralized media server notifications without re-copying the files.
4. **Given** Media-Cron submits an ad-hoc item for a media domain disabled on this Media Harvester instance, **When** the request is validated, **Then** Media Harvester rejects it cleanly with a clear disabled-domain error without invoking any disabled-domain capability.

---

### User Story 5 - Unified Failure, Quarantine & Unrecognized Triage with Resilient Fallback (Priority: P2)

As an operator, I want corrupt containers, unrecoverable transfer errors, and unrecognized ad-hoc items discovered by Media-Cron to surface directly inside Media Harvester's queue, manual-import/review interface, and unified notification alerts—and I want safe recovery if Media-Cron becomes unavailable—so I have a single pane of glass for troubleshooting without stalled imports.

**Why this priority**: Consolidating operational alerts and manual triage into Media Harvester eliminates checking two separate systems while protecting automation against worker outages.

**Independent Test**: Report both a retryable transfer failure and a terminal corrupt-container failure for delegated jobs, report an unrecognized ad-hoc review escalation, simulate a stale/offline Media-Cron worker, and verify backoff retries, health warnings, unified manual-interaction notifications, and optional fallback to Media Harvester's built-in importer.

**Acceptance Scenarios**:

1. **Given** a leased delegated job fails with a retryable error (such as temporary network mount unavailability) before reaching the retry limit, **When** Media-Cron reports the failure, **Then** Media Harvester schedules the job for retry with backoff while keeping the tracked download visible with diagnostic details.
2. **Given** a delegated job fails terminally (such as a corrupt media container quarantined by Media-Cron or exhausted retries), **When** Media-Cron reports the failure, **Then** Media Harvester transitions the tracked download to `import_blocked` or `manual_import_required`, persists the diagnostic reason and quarantine path, and triggers a unified `on_manual_interaction_required` notification.
3. **Given** Media-Cron quarantines or stages an unrecognized ad-hoc item not associated with a Harvester download, **When** Media-Cron submits a review escalation event, **Then** Media Harvester records the external review item for operator triage and dispatches a unified manual-interaction notification.
4. **Given** a delegated job's lease expires without heartbeats (worker crash) or no Media-Cron worker has checked in within the staleness threshold, **When** Media Harvester's background lease reaper and health check execute, **Then** expired leases are safely reclaimed for retry, a degraded health warning is surfaced, and—if the domain has automatic built-in fallback enabled or an operator triggers manual fallback—Media Harvester seamlessly imports the download using its standard built-in file transfer engine (strictly without conversion, tag/sidecar writes, or torrent relocation) while recording an explicit History note listing any skipped Media-Cron-only directives.

---

### User Story 6 - Operator Visibility, Health Monitoring & Zero-Coupling Administration (Priority: P3)

As a homelab administrator, I want to view connected Media-Cron workers, inspect delegated job queues, monitor worker health and transfer telemetry, retry failed jobs, or switch a job or domain back to built-in execution from Media Harvester's management API and UI, so operating the integrated stack is transparent and reversible at any time.

**Why this priority**: Clear observability and instant reversibility give operators confidence to adopt delegated processing incrementally per domain.

**Independent Test**: Query integration status and job lists with admin credentials, trigger a manual job retry and a one-click built-in fallback on a pending job, and verify non-admin users cannot modify integration configuration or force fallback actions.

**Acceptance Scenarios**:

1. **Given** one or more Media-Cron workers have registered heartbeats, **When** an administrator inspects integration status, **Then** Media Harvester displays each worker's identity, last-seen timestamp, operating mode, declared capabilities, active leases, and per-domain queue counts.
2. **Given** a pending or failed delegated job, **When** an administrator triggers a manual retry or built-in fallback, **Then** Media Harvester either re-queues the job immediately or cancels delegation and executes the built-in import pipeline cleanly without duplicate library entries.
3. **Given** an unauthenticated caller, a `readonly` user, or a `curator` lacking permission for the target domain attempts to claim jobs or submit callbacks—or a non-`admin` user attempts to alter delegation settings, push triggers, manual fallback, or review resolution, **When** the request is evaluated, **Then** Media Harvester enforces role-based access control and rejects unauthorized access with zero leaked credentials or internal state.

---

### Edge Cases

- **Standalone independence when Media-Cron is absent**: When no domain enables Media-Cron delegation and no Media-Cron push plugin is configured, Media Harvester MUST operate 100% identically to standalone mode with zero background errors, zero worker health warnings, and zero extra dependencies.
- **Duplicate / replayed completion callbacks**: When Media-Cron retries a completion or failure callback after a network hiccup or Media Harvester restart using the same idempotency key, Media Harvester MUST return an idempotent success response without duplicating library file records, history entries, or media server notifications.
- **Stale lease fencing (split-brain prevention)**: If Worker A's lease expires and Worker B claims the job with a new lease token, any subsequent heartbeat, completion, or failure callback from Worker A carrying the superseded lease token MUST be rejected with a conflict status so stale workers cannot overwrite newer state.
- **Format conversion changing destination filename/extension**: When Media-Cron converts an e-book (e.g., `.mobi`/`.azw3` to `.epub`) as requested by job directives, the final destination filename extension may differ from the original source extension. Media Harvester MUST accept the converted file path reported in the completion callback (within the authorized destination root folder) and record the resulting format accurately without breaking strict file-organization boundaries inside Media Harvester itself.
- **Path containment & traversal protection**: Completion callbacks, ad-hoc intake submissions, and review events containing relative traversal segments (`..`) or paths outside authorized root/staging/mapped directories MUST be rejected.
- **Container path namespace differences**: Media Harvester always emits and expects filesystem paths in its own canonical local path namespace across delegated job payloads, deconfliction snapshots, completion callbacks, ad-hoc intake submissions, and review escalations. When Media-Cron mounts shared storage at different container prefixes (e.g., `/data/library` vs `/media`), Media-Cron owns translating between Media Harvester's canonical paths and Media-Cron's local container mounts before calling Media Harvester.
- **Split web/worker replica safety**: In multi-replica split `web`/`worker` deployments, lease reaping, worker staleness health checks, and push-trigger dispatch MUST execute safely without emitting duplicate wake-up calls or corrupting job state across concurrent requests.
- **Disabled domain isolation**: Requesting capability discovery, managed downloads, job claims, ad-hoc intake, or push triggers for any media domain not enabled at boot MUST never load, query, or mutate disabled-domain state.
- **Download removed or upgraded before completion**: If a user manually deletes a tracked download or upgrades a library item while a delegated job is leased, Media Harvester MUST handle the late callback safely without corrupting the newer library file or resurrecting a removed download.

---

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST remain 100% functional as a standalone application when Media-Cron is not installed or when integration is disabled; every media domain MUST default to built-in import execution (`builtin`) with zero mandatory runtime dependency on Media-Cron.
- **FR-002**: System MUST allow administrators to configure import execution mode (`builtin` or `media_cron`) independently per enabled media domain within that domain's isolated import settings, along with per-domain delegation options (such as integrity validation, junk/sample cleanup, optional e-book conversion/tagging directives for the Books domain, seeding relocation policy, opt-in auto-add for high-confidence untracked ad-hoc items, and optional automatic fallback-to-builtin timeout).
- **FR-003**: System MUST provide a versioned, authenticated Media-Cron integration interface under the core API namespace reusing Media Harvester's existing `X-Api-Key` and RBAC role system: worker runtime endpoints (capability discovery/handshake, worker heartbeat registration, managed-download deconfliction snapshots, durable job claiming/leasing, lease renewal heartbeats, idempotent completion/failure callbacks, ad-hoc intake submissions, and external review escalations) MUST require `curator` or `admin` role scoped to the target media domain(s), while administrative management endpoints (delegation settings, push-trigger configuration, manual retry/fallback, and external review resolution) MUST require `admin` role (`readonly` and unauthenticated callers MUST be rejected).
- **FR-004**: When a managed download completes in a domain configured for `media_cron` execution, System MUST evaluate quality/upgrade decisions and resolve authoritative catalog metadata, external IDs, target relative destination paths, transfer mode, seeding preservation flags, and upgrade Recycle Bin targets, then persist a durable unified `import_download` `DelegatedImportJob` carrying all enabled post-processing, conversion, recycle-bin, and optional seeding-relocation directives rather than executing local file transfers (`post_process` and `relocate_seed` remain reserved forward-compatible job types in the contract and are not actively scheduled in v1).
- **FR-005**: Every `DelegatedImportJob` payload MUST explicitly include authoritative metadata, resolved target paths, upgrade recycle-bin instructions, and a directive instructing Media-Cron to suppress duplicate downstream media-server rescans so Media Harvester remains the single source of truth for metadata, naming, and notifications.
- **FR-006**: System MUST enforce atomic, single-owner job leasing with configurable lease durations, unique fencing lease tokens, and monotonic attempt numbers; dry-run claim requests MUST preview pending jobs without mutating job state or acquiring leases.
- **FR-007**: System MUST validate lease tokens on every job heartbeat, completion, and failure callback, rejecting superseded lease tokens with a conflict error while handling repeated callbacks carrying the same idempotency key idempotently.
- **FR-008**: Upon receiving a valid job completion callback, System MUST verify that reported destination files (supplied in Media Harvester's canonical local path namespace) exist within authorized domain root folders (strictly read-only—never writing sidecars or modifying embedded tags itself), register the imported/converted library files, record immutable media history (including recycled upgrade files and transfer telemetry), transition the tracked download to `imported`, and dispatch Media Harvester's centralized media server and messaging notifications.
- **FR-009**: Upon receiving a job failure callback, System MUST either re-queue retryable failures with backoff (up to a configurable maximum attempt count) or—for terminal failures such as corrupt containers or exhausted retries—transition the tracked download to `import_blocked` or `manual_import_required`, record diagnostic and quarantine details, and emit a unified `on_manual_interaction_required` notification.
- **FR-010**: System MUST provide a background lease reaper that reclaims expired leases from crashed or stalled workers, and a health check that warns administrators when a domain is configured for `media_cron` delegation but no compatible worker has reported a healthy heartbeat within the configured staleness window.
- **FR-011**: System MUST support safe fallback to Media Harvester's built-in file transfer engine both via explicit administrator action on any pending/failed delegated job and via an opt-in per-domain timeout policy when Media-Cron workers remain offline beyond the configured threshold. Built-in fallback MUST execute Media Harvester's standard non-destructive import strictly obeying Principle II (zero format conversion, zero sidecar/tag writes, zero torrent seeding relocation) and MUST record an explicit immutable History note listing any skipped Media-Cron-only directives.
- **FR-012**: System MUST provide an optional built-in **Media-Cron Push Trigger** notification plugin conforming to Media Harvester's versioned plugin architecture (declarative schema, dynamic UI form generation, encrypted write-only signing secret, connectivity test, fault isolation, and shared declarative configuration sync support), supporting signed HTTP webhook wake-ups and an admin-only, opt-in co-located local CLI trigger.
- **FR-013**: Push triggers MUST act solely as lightweight wake-up signals; all authoritative job state, payload retrieval, and completion tracking MUST remain anchored in the durable job queue so missed push deliveries never cause lost or duplicated imports.
- **FR-014**: System MUST expose a domain-scoped managed-downloads deconfliction snapshot listing active Harvester-managed download categories, client profiles, tracked download hashes, and managed source root paths so Media-Cron can deterministically skip Harvester-owned downloads during standalone ingestion.
- **FR-015**: System MUST support accepting ad-hoc/unmanaged media submissions from authenticated Media-Cron workers for enabled domains in both `staged_for_import` (routed through Media Harvester's matching/import or manual-import pipeline) and `already_organized` (read-only verification, library registration, and centralized notification) dispositions, with idempotency protection and strict disabled-domain rejection. By default, untracked ad-hoc items that do not match an existing library entry MUST be routed to interactive Manual Import; an explicit per-domain opt-in setting MAY permit auto-creating high-confidence metadata matches (created unmonitored by default using the domain's default root folder and quality profile).
- **FR-016**: System MUST accept external review/quarantine escalation events from Media-Cron for unrecognized or corrupt ad-hoc items, persisting them for unified operator triage, dispatching `on_manual_interaction_required` notifications, and supporting status resolution/dismissal.
- **FR-017**: System MUST strictly preserve Media Harvester's composable instance isolation: disabled media domains MUST have zero integration footprint (no jobs created, claimed, queried, or accepted for disabled domains), and multi-instance fleet deployments MUST work cleanly with independent per-instance integration queues and shared configuration sync.
- **FR-018**: System MUST enforce security and observability standards across all integration flows: encrypted write-only storage and global log redaction for all API keys and webhook signing secrets, path-containment validation against traversal attacks, live event-stream updates for job lifecycle transitions, operational metric counters (when metrics are enabled), and updated operator documentation.

### Key Entities *(include if feature involves data)*

- **DelegatedImportJob**: Durable unit of post-download work delegated from Media Harvester to Media-Cron; captures job ID, job type (`import_download` emitted in v1 with embedded processing/conversion/relocation directives; `post_process` and `relocate_seed` reserved for forward compatibility), media domain, tracked download reference, status (`pending`, `leased`, `completed`, `failed`, `canceled`, `fallback_builtin`), attempt count, lease token, assigned worker ID, lease expiration, authoritative metadata & destination payload, processing directives, last progress snapshot, and terminal result/diagnostics.
- **RegisteredIntegrationWorker**: Represents a Media-Cron worker instance that has checked in; captures worker ID, hostname, software version, execution mode (`cron`, `listener`, `poll`), declared capabilities, supported media domains, active lease count, and last-seen heartbeat timestamp.
- **ManagedDownloadsSnapshot**: Point-in-time read-only view of Harvester-owned download categories, download client profiles, active tracked download hashes, and source root paths used by Media-Cron for conflict-free torrent/directory filtering.
- **AdHocIntakeSubmission**: Idempotent handoff record submitted by Media-Cron for unmanaged media discovered outside Media Harvester; captures intake ID, idempotency key, media domain, source type, disposition (`staged_for_import` or `already_organized`), file paths, detected metadata hints, and resulting Media Harvester import/match outcome.
- **ExternalReviewItem**: Triage record escalated by Media-Cron for an unrecognized or corrupt ad-hoc item; captures external review ID, worker ID, event type (`unrecognized` or `corrupt_container`), guessed media domain, source/review paths, detected hints, failure reason, status (`open`, `resolved`, `dismissed`), and timestamps.

---

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: When Media-Cron integration is disabled (default), 100% of existing Media Harvester automated download, import, upgrade, manual-import, and notification workflows succeed with zero behavioral regressions and zero errors referencing Media-Cron.
- **SC-002**: In an integrated deployment, 100% of delegated imports complete end-to-end with zero duplicate metadata provider API lookups by Media-Cron, zero duplicate media server library rescans, and accurate library file/history registration in Media Harvester.
- **SC-003**: When optional push triggers are enabled, a delegated job wakes a listening Media-Cron worker within 5 seconds of download completion; when push triggers are disabled or unreachable, 100% of pending jobs are still claimed and completed on the next scheduled poll with zero dropped items.
- **SC-004**: Across simulated concurrent worker claims, worker crashes mid-transfer, and replayed completion callbacks, 0% of delegated jobs result in duplicate library file records, corrupted upgrade targets, or split-brain state transitions.
- **SC-005**: 100% of Harvester-managed torrents reported in the deconfliction snapshot are excluded from conflicting standalone processing by Media-Cron while still permitting delegated execution and optional seeding relocation.
- **SC-006**: 100% of corrupt-container quarantines and unrecognized ad-hoc review escalations reported by Media-Cron appear in Media Harvester's triage queue and trigger configured manual-interaction notifications within 15 seconds of reporting.
- **SC-007**: In multi-instance fleet deployments with domain-isolated instances, 100% of cross-domain requests targeting disabled domains are rejected cleanly without loading or mutating disabled-domain state.

---

## Out of Scope

- Embedding file format conversion (such as Calibre e-book conversion), sidecar file generation, or embedded tag rewriting inside Media Harvester itself (these remain strictly outside Media Harvester's boundary and execute solely inside Media-Cron when delegated).
- Replacing Media Harvester's built-in file transfer engine or requiring Media-Cron as a mandatory runtime dependency.
- Bidirectional sync of full Media Harvester library catalogs into a local database inside Media-Cron (Media-Cron remains stateless aside from lightweight operational caches and an outbox journal).
- Remote filesystem streaming of media file bytes over HTTP between Media Harvester and Media-Cron (both applications operate over shared or mapped storage paths).

---

## Assumptions

- Both Media Harvester and Media-Cron have access to the relevant download, staging, recycle-bin, and media library storage volumes (either at identical paths or via configured path prefix mappings).
- Existing Media Harvester authentication (API keys and role-based access control), event stream, notification service, shared declarative configuration sync, health checks, and background task runner foundations are reused rather than duplicated.
- Media Harvester remains the authoritative owner of download client grabbing, quality profiles, upgrade decisions, naming templates, and downstream media server / chat notifications when integrated.
- Operators configure Media-Cron's local transfer strategy (`native`, `custom`, `builtin`), custom utilities (`rsync`, `rclone`, etc.), and Calibre installation inside Media-Cron's own runtime environment rather than passing arbitrary shell commands from Media Harvester.

---

## Clarifications

### Session 2026-12-23

- Q: When Media Harvester and Media-Cron run in separate containers with different storage mount paths (for example, `/media` versus `/data/library`), which side should handle translating filesystem paths in job payloads, callbacks, and ad-hoc submissions? → A: Option A — Media Harvester always exchanges paths in its own canonical local path namespace; Media-Cron owns translating between Media Harvester paths and Media-Cron's local container mounts.
- Q: When Media-Cron submits an ad-hoc item (via `staged_for_import` or `already_organized`) that is not yet tracked in Media Harvester's library, should Media Harvester auto-create the new library entry or hold it for manual approval? → A: Option A — Route untracked ad-hoc items to Manual Import by default, with an explicit per-domain opt-in setting to auto-create high-confidence metadata matches (created unmonitored by default using the domain's default root folder and quality profile).
- Q: What authentication credential and permission role model should Media-Cron workers use when calling Media Harvester's integration endpoints versus administrative management endpoints? → A: Option A — Reuse Media Harvester `X-Api-Key` / RBAC roles: worker runtime endpoints (handshake, heartbeat, deconfliction, claim, renew, callbacks, ad-hoc intake, review escalation) require `curator` or `admin` scoped to the target domain(s); settings, push triggers, manual retry/fallback, and review resolution require `admin`.
- Q: Should v1 emit only unified `import_download` jobs carrying embedded post-processing and seeding-relocation directives, or also generate separate standalone `post_process` and `relocate_seed` jobs? → A: Option A — Emit unified `import_download` jobs in v1 carrying embedded post-processing, conversion, recycle-bin, and optional seeding-relocation directives, while reserving `post_process` and `relocate_seed` as forward-compatible job types in the contract.
- Q: When a delegated job falls back to Media Harvester's built-in importer (either via the opt-in timeout or a manual admin action), how should Media Harvester handle Media-Cron-only directives like e-book conversion or torrent seeding relocation? → A: Option A — Execute Media Harvester's standard built-in import (zero conversion, zero tag/sidecar writes, zero torrent relocation) and record an explicit History note listing any skipped Media-Cron-only directives.
