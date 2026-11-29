# Feature Specification: Notifications & Media Server Refresh Hooks

**Feature Branch**: `011-notifications-and-media-server-hooks`  
**Milestone**: M2 — Core Media Expansion & Ecosystem Hooks  
**Status**: Ready for `/speckit.specify`  
**Dependencies**: `002-plugin-architecture-and-registry`, `005-decision-engine-and-import-pipeline`

---

## Overview

Implement an asynchronous, pluggable event-notification and media-server integration system using `NotificationPlugin` from `002`. Whenever key lifecycle events occur in any enabled media type (Grab, Import, Upgrade, Rename, Delete, Health Issue, Manual Interaction Required), Media Harvester dispatches structured notifications to configured targets—including media servers (**Plex**, **Jellyfin/Emby**, **Navidrome**, **Audiobookshelf**, **Kavita/Komga** targeted library scans) and messaging targets (**Webhook**, **Discord**, **Gotify/Ntfy/Pushover**, **Email/SMTP**, **Custom Script**)—scoped cleanly per media type.

---

## User Scenarios & Testing

### User Story 1 — Trigger Targeted Media Server Library Refreshes on Import/Upgrade (Priority: P1)
As a Homelab Curator, I want Media Harvester to notify Plex, Jellyfin/Emby, Navidrome, or Audiobookshelf immediately after importing or upgrading media—triggering a targeted path scan where supported rather than a full library rescan.

**Independent Test**: Configure mock Plex, Jellyfin, and Audiobookshelf notification plugins bound to `movies`, `tv`, and `audiobooks` respectively; emit an `on_import` event for a Movie; verify only the Plex Movies connection receives a targeted path refresh call, while Audiobookshelf is not called.

**Acceptance Scenarios**:
1. **Given** a Jellyfin notification plugin configured for `movies` with `on_import=true` and `on_upgrade=true`, **When** a Movie is imported, **Then** Media Harvester dispatches a targeted library update request to Jellyfin asynchronously without delaying the import transaction.
2. **Given** an Audiobookshelf notification plugin configured for `audiobooks`, **When** an Audiobook finishes importing, **Then** Audiobookshelf's library scan API is triggered for the configured Audiobooks library ID.
3. **Given** a media server is temporarily unreachable, **When** a notification fails, **Then** the failure is retried with bounded backoff, logged cleanly, and never rolls back or marks the completed media import as failed.

---

### User Story 2 — Send Human-Readable Alerts to Chat/Push/Webhooks with Per-Media-Type Routing (Priority: P1)
As an Administrator, I want to route Grab, Import, Upgrade, and System Health alerts to Discord, Ntfy, Generic Webhooks, or Email—with independent notification rules per media type and optional tag filtering.

**Independent Test**: Configure a Discord webhook for `movies` (`on_import`, `on_health_issue`) and a generic JSON Webhook for `tv` (`on_grab`, `on_import`); emit events across both media types and verify payload formatting, routing isolation, and "Test Notification" button execution.

**Acceptance Scenarios**:
1. **Given** a Discord notification configured for `movies` with `on_import=true`, **When** a Movie is imported, **Then** a rich formatted message (title, year, quality, custom formats, upgrade status, cover thumbnail) is posted to the webhook.
2. **Given** a notification target filtered by tag `4k-requests`, **When** a non-tagged movie is imported, **Then** that notification target is skipped cleanly.
3. **Given** a user clicks "Test" on any configured notification plugin in the UI, **Then** a test payload is dispatched and immediate pass/fail diagnostics are displayed.

---

### User Story 3 — Pluggable Third-Party Notifiers & Custom Webhook/Script Hooks (Priority: P2)
As a Plugin Developer or Power User, I want to either configure a generic HTTP Webhook (custom headers, method, JSON payload) or install a custom `NotificationPlugin` Python package (e.g., Telegram, Slack, Home Assistant) without changing core code.

**Independent Test**: Register a mock custom `NotificationPlugin` via `002`, configure its JSON Schema form in the UI, and verify it receives normalized lifecycle events for its subscribed triggers.

**Acceptance Scenarios**:
1. **Given** a custom `NotificationPlugin` installed via entry points, **When** configured and subscribed to `on_manual_interaction_required`, **Then** it receives the typed event payload whenever an import enters `manual_import_required` or `import_blocked`.

---

## Edge Cases

- **Event storms (e.g., importing a 24-episode Season Pack or 20-track Music Album)**: Media server refresh plugins coalesce/debounce rapid bursts (e.g., 5-second window per library/folder) so importing a 20-track album triggers ONE targeted album/library refresh rather than 20 concurrent scans!
- **Secret redaction in webhook URLs & tokens**: Discord webhook URLs, Plex tokens, Jellyfin API keys, and SMTP passwords are stored as secrets and masked in UI/logs.
- **Slow webhook endpoint**: Notification dispatch runs completely out-of-band in an async worker queue with strict timeout so slow endpoints never stall download polling or imports.

---

## Requirements

### Functional Requirements
- **FR-001**: System MUST define a typed `NotificationPlugin` contract supporting `test_connection()`, `supported_triggers`, and `send(NotificationEvent)`.
- **FR-002**: System MUST publish normalized internal lifecycle events on an async event bus for: `on_grab`, `on_import`, `on_upgrade`, `on_rename`, `on_delete`, `on_download_failed`, `on_manual_interaction_required`, `on_health_issue`, and `on_health_restored`.
- **FR-003**: System MUST ship built-in lightweight, read-only Media Server "trigger library scan" plugins: **Plex**, **Jellyfin / Emby**, **Navidrome (Subsonic scan)**, **Audiobookshelf**, and **Kavita / Komga** (never mutating library metadata or databases—only signaling the downstream server that new files are ready to scan).
- **FR-004**: System MUST ship built-in Messaging/Integration plugins: **Generic HTTP Webhook** (signed/custom headers, JSON schema), **Discord**, **Ntfy / Gotify**, and **SMTP Email**.
- **FR-005**: System MUST support per-media-type notification bindings, per-trigger toggles, optional tag filtering, and configurable remote path translation for media server refresh paths (e.g., Media Harvester path `/media/movies/...` -> Plex path `/movies/...`).
- **FR-006**: System MUST coalesce/debounce burst library-refresh notifications per target and media type to prevent overwhelming media servers during season pack or album imports.

### Key Entities
- **NotificationConfig**: Persisted `NotificationPlugin` instance (`id`, `plugin_id`, `name`, `enabled`, `media_types`, `triggers_json`, `tags`, `settings_json`).
- **NotificationEvent**: Immutable typed event envelope (`event_id`, `trigger`, `media_type`, `timestamp`, `item_summary`, `release_summary`, `file_paths`, `is_upgrade`, `tags`).

---

## Success Criteria

- **SC-001**: All built-in media server and messaging plugins pass contract tests against mocked HTTP servers with verified path mapping and secret masking.
- **SC-002**: Importing a 20-track album emits at most 1 coalesced library scan call to a configured Navidrome/Jellyfin target within the debounce window.
- **SC-003**: A failing notification endpoint never fails or delays an import job by more than 10ms.

---

## Out of Scope
- Two-way request management UI (Overseerr/Jellyseerr-style multi-user request approval workflows — external tools can integrate cleanly via Media Harvester's `/api/v1/` REST API).

---

## Technical Plan Hints (For `/speckit.plan`)

- **Event Bus**: In-process async pub/sub backed by a lightweight persisted retry queue (or DB `pending_notifications` table) so notifications survive brief transient outages without needing an external broker.
- **Debouncer**: Keyed async debounce map `(notification_instance_id, target_folder_or_library)` flushing after configurable `debounce_seconds` (default 5s).
