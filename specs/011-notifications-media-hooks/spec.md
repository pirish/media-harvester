# Feature Specification: Notifications & Media Server Refresh Hooks

**Feature Branch**: `011-notifications-media-hooks`

**Created**: 2026-12-02

**Status**: Draft

**Input**: User description: "Work on 011 from the roadmap (docs/speckit/specs/011-notifications-and-media-server-hooks.md): Notifications & Media Server Refresh Hooks"

## Clarifications

### Session 2026-12-02

- Q: Should paired services (`Jellyfin/Emby`, `Kavita/Komga`, and `Ntfy/Gotify`) ship as separate built-in plugins or combined server-type plugins? → A: Ship 11 dedicated built-in plugins — splitting `Kavita` vs. `Komga` and `Ntfy` vs. `Gotify` into separate clean plugins where APIs differ while keeping `Jellyfin / Emby` as one shared plugin (`Plex`, `Jellyfin / Emby`, `Navidrome`, `Audiobookshelf`, `Kavita`, `Komga`, `Generic HTTP Webhook`, `Discord`, `Ntfy`, `Gotify`, and `SMTP Email`).
- Q: Should a built-in **Custom Script** notification target (executing a local script on lifecycle events) remain excluded for security, or ship as an admin-only opt-in feature? → A: Ship a built-in **Custom Script** notification plugin disabled by default behind an explicit boot-time opt-in setting, restricted exclusively to `admin` users, invoking the configured executable directly (no shell interpolation) with an enforced timeout and passing normalized event fields via environment variables.
- Q: During multi-file bursts (such as importing a 24-episode TV season pack or a 20-track Music album), how should burst coalescing apply to messaging and automation targets compared to media server refresh hooks? → A: Default to a 5-second coalescing debounce window for media server refresh hooks AND human-facing messaging targets (Discord, Ntfy, Gotify, SMTP Email — merging rapid bursts into a single summary alert), while defaulting Generic HTTP Webhooks and Custom Scripts to immediate per-event delivery (`debounce_seconds=0`, configurable if desired).
- Q: When an existing library item is upgraded to a better quality (for example, `720p -> 1080p` Movie or `PDF -> EPUB` Book), how should `on_import` and `on_upgrade` triggers behave for notification targets? → A: Treat `on_import` and `on_upgrade` as mutually exclusive per operation — first-time imports emit `on_import` (`is_upgrade=false`) and quality upgrades emit `on_upgrade` (`is_upgrade=true`), preventing duplicate notifications for targets subscribed to both while defaulting media server hooks to subscribe to both `on_import` and `on_upgrade`.
- Q: When a periodic System Health Check fails across multiple consecutive runs (for example, an indexer or download client stays offline for several hours), how should `on_health_issue` and `on_health_restored` notifications fire? → A: Use edge-triggered state transitions only — fire `on_health_issue` once when a health check transitions from healthy to `warning`/`error` (or escalates from `warning` to `error`), suppress repeats while the same check remains unhealthy, and fire `on_health_restored` once when it recovers to healthy.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Trigger Targeted Read-Only Media Server Library Refreshes on Import & Upgrade (Priority: P1)

As a Homelab Curator, I want Media Harvester to notify my downstream media servers (**Plex**, **Jellyfin / Emby**, **Navidrome**, **Audiobookshelf**, and **Kavita / Komga**) immediately after importing, upgrading, renaming, or deleting media—triggering a lightweight, read-only targeted path or library scan (with configurable remote path translation) so newly acquired media appears in my players within seconds without overwhelming servers with full library rescans or ever mutating external server metadata or databases.

**Why this priority**: Automatically telling downstream media servers when new files land is the final step that makes Media Harvester feel seamless end-to-end; targeted path refreshes and burst coalescing protect homelab servers from thrashing during season-pack or album imports.

**Independent Test**: Configure mocked Plex, Jellyfin, Navidrome, Audiobookshelf, and Kavita/Komga notification targets bound to `movies`, `tv`, `music`, `audiobooks`, and `books` respectively; emit an import event for a Movie and verify only the Plex Movies target receives a targeted path refresh call (with configured path translation applied), while unrelated media-type targets are never called and the import completes immediately even if a media server is unreachable.

**Acceptance Scenarios**:

1. **Given** a Jellyfin or Plex media-server hook configured for `movies` with Import and Upgrade triggers enabled and a path mapping from `/media/movies` to `/movies`, **When** a Movie finishes importing or upgrading, **Then** Media Harvester dispatches an asynchronous, read-only targeted library scan for the translated path without delaying the import transaction.
2. **Given** an Audiobookshelf hook configured for `audiobooks`, a Navidrome hook configured for `music`, and a Kavita/Komga hook configured for `books`, **When** an item finishes importing in its respective media domain, **Then** only the matching downstream server receives a read-only library scan ping for its configured library without modifying any metadata, artwork, or external database records.
3. **Given** a media server is temporarily unreachable or responds slowly, **When** a refresh notification fails or times out, **Then** the failure is captured cleanly, retried asynchronously with bounded exponential backoff, surfaced in delivery history/health diagnostics, and NEVER rolls back, delays, or marks the completed media import as failed.

---

### User Story 2 - Route Rich Human-Readable Alerts to Chat, Push, Email & Webhooks per Media Type (Priority: P1)

As an Administrator, I want to route lifecycle alerts—**Grab**, **Import**, **Upgrade**, **Rename**, **Delete**, **Download Failed**, **Manual Interaction Required**, **Health Issue**, and **Health Restored**—to **Discord**, **Ntfy / Gotify**, **Generic HTTP Webhooks**, and **SMTP Email** with independent per-media-type bindings, per-trigger toggles, optional tag filters, and a one-click **Test Notification** action with immediate pass/fail diagnostics.

**Why this priority**: Operators need timely visibility into acquisitions, quality upgrades, failed downloads, blocked imports needing manual review, and system health issues—routed cleanly by media domain and tags without noisy cross-media spam.

**Independent Test**: Configure a Discord notification target for `movies` (subscribed to Import and Health Issue, filtered by tag `4k-requests`) and a Generic HTTP Webhook for `tv` (subscribed to Grab and Import); trigger tagged and untagged events across both media domains and verify payload formatting, tag filtering, domain routing isolation, secret masking, and the Test Notification button.

**Acceptance Scenarios**:

1. **Given** a Discord notification configured for `movies` with Import enabled, **When** a Movie is imported or upgraded, **Then** a structured, human-readable alert (title, year, quality tier, custom formats, upgrade indicator, and media type) is delivered asynchronously to the configured webhook while keeping the webhook URL strictly masked in logs and settings responses.
2. **Given** a notification target scoped to `movies` and filtered by tag `4k-requests`, **When** an untagged Movie is imported, **Then** that target is skipped cleanly; when a Movie carrying tag `4k-requests` is imported, the notification is delivered.
3. **Given** an administrator configures a Generic HTTP Webhook (with optional custom headers and HMAC signature secret), an Ntfy/Gotify push target, or an SMTP Email target and clicks **Test**, **Then** Media Harvester dispatches a test notification payload and immediately displays pass/fail status, latency, and clear error diagnostics without exposing stored secrets.

---

### User Story 3 - Pluggable Third-Party Notification Targets, Burst Coalescing & Delivery Audit History (Priority: P2)

As a Plugin Developer or Homelab Operator, I want third-party notification integrations (such as Telegram, Slack, or Home Assistant) to install through the standard plugin system with dynamically rendered settings forms, rapid multi-file bursts (such as 24-episode season packs or 20-track music albums) to coalesce into a single media-server scan, and a transparent Notification Delivery History & Retry view to monitor recent deliveries and manually retry failed dispatches.

**Why this priority**: Extensibility without core forks, protection against scan storms during multi-file imports, and operational observability into failed/retried deliveries are essential for reliable unattended automation.

**Independent Test**: Register a mock custom third-party notification plugin subscribed to Manual Interaction Required, verify its dynamic settings form and event delivery when an import is blocked, import a 20-track music album or 24-episode season pack and verify only 1 coalesced scan call reaches the configured media server within the debounce window, and inspect delivery history showing succeeded, retried, and failed dispatches.

**Acceptance Scenarios**:

1. **Given** a third-party notification plugin installed via the standard plugin discovery mechanism and subscribed to **Manual Interaction Required**, **When** any enabled media domain blocks an import (for example, corrupt eBook, incomplete music album, or duration mismatch), **Then** the custom plugin receives the normalized lifecycle event envelope cleanly under fault isolation.
2. **Given** a 20-track music album or 24-episode TV season pack imports within a few seconds into a library monitored by Navidrome or Jellyfin, **When** the configured debounce window elapses (default 5 seconds per target and folder/library), **Then** the media server receives **at most 1 coalesced targeted scan request** covering the affected path/library rather than 20+ concurrent scans.
3. **Given** a delivery fails transiently and is queued for retry, **When** an operator views **Notification History / Deliveries** in Settings, **Then** they see timestamp, target name, trigger, media type, delivery status (`Pending`, `Delivered`, `Retrying`, `Failed`), attempt count, redacted error summary, and an option to retry failed deliveries.

---

### Edge Cases

- **Event Storms During Multi-File Imports (Season Packs, Multi-Disc Albums, Bulk Organizes)**: Media-server library refresh hooks AND human-facing messaging targets (Discord, Ntfy, Gotify, SMTP Email) coalesce rapid bursts keyed by target instance and logical parent/folder across a configurable debounce window (default 5 seconds, configurable to `0` to disable), flushing a single consolidated scan or summary alert once the burst settles so servers and chat channels are never flooded or rate-limited. Generic HTTP Webhooks and Custom Scripts default to immediate per-event delivery (`debounce_seconds=0`) so external automation receives every individual item event unless the operator explicitly opts into debouncing.
- **Strict Secret Redaction Across All Targets**: Discord webhook URLs (which embed sensitive tokens), Plex authentication tokens, Jellyfin/Emby/Kavita/Komga/Audiobookshelf API keys, Navidrome/Subsonic passwords, Gotify/Ntfy tokens, Webhook authorization/signing secrets, and SMTP passwords MUST be stored as encrypted write-only secrets and strictly redacted from logs, delivery history, health messages, and settings responses.
- **Slow, Unreachable, or Failing Notification Endpoints**: All notification dispatches run completely out-of-band in an asynchronous worker/delivery queue with enforced per-target HTTP timeouts and circuit-breaking; a slow or failing webhook or offline Plex server NEVER delays an import job beyond lightweight in-memory/queue enqueueing and NEVER causes an import rollback.
- **Transient Outage Recovery (Persisted Delivery Queue)**: Pending and failed deliveries persist across transient network outages or brief restarts, retrying with bounded exponential backoff up to a configurable maximum attempt limit before marking the delivery `Failed` with a non-fatal health warning.
- **Edge-Triggered Health Alert Deduplication**: Periodic System Health Checks emit `on_health_issue` strictly on edge transitions (when a check enters `warning`/`error` from healthy or escalates from `warning` to `error`), suppress duplicate alerts across consecutive failing runs while the check remains unhealthy, and emit `on_health_restored` once when the check returns to healthy—preventing alert fatigue during prolonged outages.
- **Disabled Media Types & Multi-Domain Isolation**: Notification settings only expose enabled media domains for binding; disabled media types never emit events or appear in UI binding selectors; notifications bound to `movies` NEVER fire for `tv`, `audiobooks`, `music`, or `books` events (system-wide Health Issue / Health Restored triggers route to targets subscribed to health events).
- **Remote Path Translation for Media Server Scans**: When Media Harvester runs in a container seeing `/media/movies/Dune (2021)` while Plex or Jellyfin sees `/data/movies/Dune (2021)`, configurable per-target path prefix mappings translate reported file/folder paths cleanly before calling the media server's targeted scan hook.
- **Strict Read-Only Media Server Boundary (Constitution Principle II)**: Built-in media server hooks ONLY invoke lightweight, read-only "trigger library/path scan" operations; they NEVER write metadata, artwork, watched/playback state, or database rows directly into Plex, Jellyfin, Emby, Navidrome, Audiobookshelf, Kavita, or Komga.
- **Access Control & Custom Script Security Boundaries**: When role-based access control is enabled, `readonly` users may view notification status and redacted delivery history (never secrets); `curator` users scoped to a media type may manage notification bindings/triggers scoped strictly to their permitted media types and run Test Notification; `admin` users manage global/cross-media targets, health-event bindings, system-wide delivery settings, and—only when explicitly enabled at boot time—**Custom Script** targets (which invoke executables directly without shell interpolation, validate script existence/executability, enforce execution timeouts, and pass event metadata strictly via environment variables).

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST extend and enforce the public **Notification Plugin** contract so built-in and third-party notification targets declare their configuration schema (including write-only secret fields), supported lifecycle triggers, whether they support library-scan coalescing, a live connectivity/dispatch test action, and a normalized event delivery handler protected by timeouts and circuit-breaking.
- **FR-002**: System MUST publish normalized, immutable internal **Lifecycle Events** across all enabled media modules (`movies`, `audiobooks`, `tv`, `music`, `books`) and core health monitoring for all nine canonical triggers: `on_grab`, `on_import`, `on_upgrade`, `on_rename`, `on_delete`, `on_download_failed`, `on_manual_interaction_required`, `on_health_issue`, and `on_health_restored`—treating `on_import` (first-time import, `is_upgrade=false`) and `on_upgrade` (quality upgrade replacing an existing file, `is_upgrade=true`) as mutually exclusive so targets subscribed to both receive a single notification per operation, and emitting `on_health_issue` / `on_health_restored` strictly on edge-triggered health state transitions (suppressing repeated failing runs)—carrying event ID, trigger, media type (or `core` for system health), timestamp, item summary, release summary, affected file/folder paths, upgrade flag, tags, and diagnostic details.
- **FR-003**: System MUST ship six built-in lightweight, strictly read-only **Media Server Refresh** notification plugins—**Plex**, **Jellyfin / Emby**, **Navidrome (Subsonic scan)**, **Audiobookshelf**, **Kavita**, and **Komga**—each supporting targeted path or library-ID scan triggers, configurable remote path prefix translation, connection testing, and strictly NEVER mutating downstream metadata, artwork, playback state, or external server databases.
- **FR-004**: System MUST ship six built-in **Messaging & Integration** notification plugins—**Generic HTTP Webhook** (configurable HTTP method, custom headers, optional HMAC payload signing secret, normalized JSON payload), **Discord** (rich embed formatting with masked webhook URL), **Ntfy** (topic URL, priority, tags, optional bearer/basic token), **Gotify** (server URL, application token, priority), **SMTP Email** (TLS/STARTTLS, subject/body summary, masked credentials), and **Custom Script** (disabled by default behind an explicit boot-time opt-in configuration setting, restricted exclusively to `admin` users, executing the configured local script directly without shell interpolation under an enforced timeout and passing event fields via `HARVESTER_*` environment variables).
- **FR-005**: System MUST allow configuring per-target **Routing & Filtering Rules**: enabled/disabled toggle, one or more bound enabled media types, per-trigger checkboxes (`on_grab`, `on_import`, `on_upgrade`, `on_rename`, `on_delete`, `on_download_failed`, `on_manual_interaction_required`, `on_health_issue`, `on_health_restored`—with media server refresh hooks defaulting to `on_import`, `on_upgrade`, `on_rename`, and `on_delete` enabled), optional item tag filters (matching when any configured tag is present on the media item, or matching all items when empty), and per-target path translation mappings.
- **FR-006**: System MUST dispatch all notifications completely **out-of-band and asynchronously** via a persisted delivery queue with bounded exponential-backoff retries on transient failures, ensuring slow or failing targets never delay or fail grab, download, or import operations.
- **FR-007**: System MUST **coalesce / debounce** burst notifications per target instance and logical parent/library folder across a configurable debounce window—defaulting to 5 seconds for all media server refresh hooks and human-facing messaging targets (Discord, Ntfy, Gotify, SMTP Email, consolidating rapid bursts into a single scan or summary alert), and defaulting to 0 seconds (immediate per-event delivery, optionally configurable) for Generic HTTP Webhooks and Custom Scripts—so importing a 20-track album or 24-episode season pack triggers at most 1 consolidated refresh or summary alert within the window.
- **FR-008**: System MUST provide a one-click **Test Notification** action for both unsaved drafts and saved notification targets, returning immediate pass/fail diagnostics and latency while redacting all stored secrets.
- **FR-009**: System MUST maintain a **Notification Delivery History** recording recent dispatches (target, trigger, media type, status, attempt count, latency, timestamp, and secret-redacted error message), supporting manual retry of failed deliveries and pruning old delivery records automatically.
- **FR-010**: System MUST expose **Notifications Management UI** integrated cleanly into Settings (both global Settings and per-domain Settings scoped to each enabled media type) using dynamically rendered plugin configuration forms—zero hardcoded per-plugin frontend forms—allowing operators to add, edit, toggle, test, delete, and inspect delivery history and retry failed notifications while strictly respecting role-based access control and hiding disabled media types.

### Key Entities

- **Notification Target**: A persisted, configured instance of a built-in or third-party notification plugin; holds unique identifier, plugin type, display name, enabled toggle, bound media types, subscribed trigger set, optional tag filter list, optional path-translation rules, debounce window seconds, and encrypted settings payload.
- **Notification Event**: An immutable lifecycle event envelope emitted by an enabled media module or core health engine; holds event ID, trigger type, media type (or `core`), timestamp, item summary (title, year, identifiers, status), release summary (quality, custom formats, indexer/client), affected library file/folder paths, upgrade indicator, item tags, and optional warning/health details.
- **Notification Delivery**: A persisted delivery job and audit record linking a Notification Event (or coalesced batch of paths) to a specific Notification Target; holds delivery ID, target ID, trigger, media type, coalesced target key, status (`pending`, `retrying`, `delivered`, `failed`), attempt count, next retry timestamp, HTTP/delivery latency, redacted error detail, and completion timestamp.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: All 12 built-in notification plugins (6 media server refresh hooks: Plex, Jellyfin/Emby, Navidrome, Audiobookshelf, Kavita, Komga; and 6 messaging/automation targets: Generic HTTP Webhook, Discord, Ntfy, Gotify, SMTP Email, and boot-opt-in Custom Script) pass mocked-server/sandboxed contract tests verifying payload formatting, remote path translation, test-connection behavior, boot-time Custom Script gating, and 100% secret masking across responses and logs.
- **SC-002**: Importing a 20-track Music album or 24-episode TV season pack emits **at most 1** coalesced library scan request to a configured Navidrome, Plex, or Jellyfin target within the configured debounce window.
- **SC-003**: A failing, timed-out, or unreachable notification endpoint causes **0** import failures and adds **< 10 ms** overhead to the originating import or grab operation.
- **SC-004**: Per-media-type routing and tag filtering achieve **100% isolation**: events from one media domain never trigger targets bound exclusively to another domain, and untagged items never trigger tag-restricted targets.
- **SC-005**: A custom third-party notification plugin discovered through the standard plugin registry renders its configuration form dynamically in the UI and receives normalized lifecycle events (including `on_manual_interaction_required`) without any core code modifications.
- **SC-006**: Persisted retry handling recovers 100% of transiently failing deliveries once the target endpoint comes back online within the retry window, and records clear redacted diagnostics for permanently failing deliveries.
- **SC-007**: Disabled media types produce **0** notification routing options, **0** lifecycle events, and **0** UI leakage in single-domain or subset deployments.

## Out of Scope

- **Two-Way Media Request Portals**: Multi-user request approval workflows (such as Overseerr or Jellyseerr) — external request apps can integrate cleanly through Media Harvester's existing public API.
- **External Media Server Metadata or Database Edits**: Modifying Plex/Jellyfin/Emby metadata fields, uploading artwork into media servers, syncing watched status, or mutating Calibre/Kavita/Komga/Audiobookshelf databases (prohibited by Constitution Principle II).

## Assumptions

- **Built-In Plugin Set**: The 12 built-in notification plugins (Plex, Jellyfin/Emby, Navidrome, Audiobookshelf, Kavita, Komga, Generic HTTP Webhook, Discord, Ntfy, Gotify, SMTP Email, plus boot-time opt-in Custom Script) cover all five Media Harvester media domains (`movies`, `tv`, `music`, `audiobooks`, `books`) plus universal alerting and local automation out of the box without requiring external plugins.
- **Default Debounce & Retry Policy**: Media-server library refresh plugins and human-facing messaging plugins (Discord, Ntfy, Gotify, SMTP Email) default to a `5 second` coalescing debounce window (configurable per target, including `0` to disable coalescing), while Generic HTTP Webhooks and Custom Scripts default to `0` (per-event delivery, opt-in debouncing supported); failed deliveries retry up to `3` attempts with bounded exponential backoff (`30s`, `120s`, `300s`) before transitioning to `Failed`.
- **Single-Target Multi-Media Binding**: A single configured notification target (for example, a shared Discord channel or Jellyfin server serving both Movies and TV) may be bound to one or multiple enabled media types, OR administrators may create independent per-domain targets; each media domain's Settings view filters to show targets bound to that domain.
- **Reuse of Existing Core Infrastructure**: Notification target storage, secret encryption-at-rest, plugin discovery, dynamically rendered plugin settings forms, fault-isolation circuit-breaking, and background task execution reuse the existing core platform (`001`–`005`) seamlessly.
