# Phase 0 Research: Download Client Orchestration (qBittorrent, SABnzbd & Pluggable Clients)

**Feature**: `004-download-client-orchestration` | **Date**: 2026-12-01

All technical decisions below resolve implementation choices for Feature `004` while strictly honoring the Media Harvester Constitution (Principles I–VII), Clarifications Q1–Q5, and Features `001`–`003`.

---

## 1. Backward-Compatible `DownloadClientPlugin` Contract Evolution

- **Decision**: Expand `DownloadClientPlugin` in `src/media_harvester/core/plugins/contracts.py` (within `PLUGIN_API_VERSION = 1`) with:
  - `protocol: ClassVar[DownloadProtocol]` (`"torrent"` or `"usenet"`) and `client_capabilities: ClassVar[DownloadClientCapabilities]` (`supports_categories`, `supports_tags`, `supports_priority`, `supports_paused_start`, `supports_seed_limits`, `supports_remove_with_data`, `supports_history`).
  - Typed `DownloadOptions` (category, tags, priority, paused, sequential, first_last_piece_prio, ratio_limit, seeding_time_limit_minutes, title) and `DownloadHistoryItem` models, plus enriched `DownloadQueueItem` fields (`size_bytes`, `remaining_bytes`, `eta_seconds`, `seeding_complete`, `failure_reason`, `warnings`, `raw_state`).
  - Methods `get_categories()`, `add_download(payload: ReleasePayload, options: DownloadOptions)`, `get_queue(categories)`, `get_history(categories)`, and `remove_download(external_id, delete_files=False)`, each providing a clean default bridge to Feature `002`'s legacy `submit_grab`/`list_queue`/`remove_item` methods so `examples/plugins/sample_download_client.py` remains `<100` lines and 100% passing.
  - `BaseDownloadClientConfig(PluginConfigSchema)` in `src/media_harvester/core/downloads/models.py` declaring per-media category fields (`category_movies`..`category_books` defaulting to `harvester-{media_type}`), `default_priority`, `add_paused=False`, opt-in cleanup defaults (`remove_completed=False`, `remove_failed=False` per Clarification Q1), and `remove_data=True`.
- **Rationale**: Reuses Feature `002`'s `PluginRegistry`, `PluginInstanceService`, `SecretCipher`, and `DynamicPluginForm.tsx` with zero hardcoded frontend forms (Constitution Principle V).
- **Alternatives considered**:
  - Separate non-plugin download client settings table: Would duplicate encrypted secret storage, RBAC, circuit breaking, and frontend form rendering.

---

## 2. Built-In qBittorrent WebUI API v2 Client (`plugin_id="qbittorrent"`)

- **Decision**: Implement `QBittorrentClientPlugin` in `src/media_harvester/core/downloads/qbittorrent.py` using `ctx.http_client` (`httpx.AsyncClient`):
  - **Session Auth & Auto-Reauth**: Authenticates via `POST /api/v2/auth/login` (`username`, `password`), caches the `SID` cookie per `instance_id` in memory, attaches it to subsequent requests, and automatically re-authenticates and retries once on HTTP `403 Forbidden` (Edge Case: session cookie expiry).
  - **Version & Category Verification**: `GET /api/v2/app/webapiVersion` enforces minimum supported WebUI API version `2.8.3` (qBittorrent 4.4+); `GET /api/v2/torrents/categories` discovers existing categories.
  - **Delegated Submission & Duplicate Handling**: Submits `.torrent` bytes via multipart `POST /api/v2/torrents/add` (`files={"torrents": ...}`) or `magnet:` URI via form field `urls`, passing `category`, `tags`, `paused`, `sequentialDownload`, `firstLastPiecePrio`, `ratioLimit`, and `seedingTimeLimit`. Uses `payload.info_hash` (computed by Feature `003`'s bencode/magnet validator) for deterministic `external_id` tracking and queries `GET /api/v2/torrents/info?hashes={info_hash}` to attach cleanly if the torrent already exists in qBittorrent.
  - **State & Seeding Completion Mapping**: Maps `downloading`/`metaDL`/`forcedDL`/`allocating`/`checkingDL`/`queuedDL`/`stalledDL` → `downloading` (adding a stall warning on `stalledDL`), `pausedDL`/`stoppedDL` → `paused`, `uploading`/`forcedUP`/`stalledUP`/`queuedUP`/`checkingUP` → `completed` (`seeding_complete=False`), `pausedUP`/`stoppedUP` (at `progress >= 1.0`) → `completed` (`seeding_complete=True`), and `error`/`missingFiles` → `failed`. Uses `content_path` (falling back to `save_path`).
  - **Removal**: `POST /api/v2/torrents/delete` with `hashes={external_id}` and `deleteFiles="true"|"false"`.
- **Rationale**: Zero external qBittorrent wrapper dependency, 100% async + `mypy --strict`, transparent session-expiry recovery, and exact seeding-safe completion detection (Constitution Principle VI).
- **Alternatives considered**:
  - `qbittorrent-api` PyPI package: Synchronous `requests`-based (violates Principle VII async-first) and bypasses Feature `002`'s shared `httpx` proxy/TLS/redaction client.

---

## 3. Built-In SABnzbd REST API Client (`plugin_id="sabnzbd"`)

- **Decision**: Implement `SabnzbdClientPlugin` in `src/media_harvester/core/downloads/sabnzbd.py` using `ctx.http_client`:
  - **Auth, Version & Categories**: `GET /api?mode=version&output=json` (requires `>= 3.0.0`) and `GET /api?mode=get_config&section=categories&apikey={key}&output=json`; surfaces clear auth errors when SABnzbd returns `status: false` / `"API Key Incorrect"`.
  - **Delegated Submission**: Multipart `POST /api?mode=addfile&apikey={key}&output=json&cat={cat}&priority={pri}` uploading `.nzb` bytes (or `mode=addurl` when `remote_url` is explicitly provided), returning `nzo_ids[0]` as `external_id`. Priority mapping: `low=-1`, `normal=0`, `high=1`, `force=2`.
  - **Combined Queue + History Polling**: Polls `mode=queue` (active slots) and `mode=history&limit=100` (completed/failed slots) filtered strictly by requested media-type categories (case-insensitive) so fast Usenet extractions and unpack/CRC/encrypted-archive failures (`fail_message`) are never missed between polls.
  - **Removal**: Deletes from queue (`mode=queue&name=delete&value={nzo_id}&del_files={1|0}`) or history (`mode=history&name=delete&value={nzo_id}&del_files={1|0}`).
- **Rationale**: Captures both active downloads and rapid Usenet completions/failures deterministically while respecting strict per-media category isolation (`SC-002`).
- **Alternatives considered**:
  - Polling `mode=queue` alone: Misses fast Usenet completions and unpack failures that move immediately into SABnzbd history.

---

## 4. Deterministic Remote Path Mapping & Unmapped Path Health Alerts

- **Decision**: Implement `RemotePathMapper` (`src/media_harvester/core/downloads/paths.py`) and `DownloadPathsHealthCheck` (`src/media_harvester/core/downloads/health.py`):
  - Per Clarification Q2: match `RemotePathMapping.host` case-insensitively against the hostname parsed from the download client's configured URL (`urlsplit(url).hostname`).
  - Normalize all `\` to `/`, collapse redundant slashes, and enforce directory-boundary prefix matching (e.g., `/downloads/` never matches `/downloads2/`) choosing the **longest** matching `remote_path`.
  - On completion, verify local path existence via `await asyncio.to_thread(Path(mapped_path).exists)`; if unreachable, transition `TrackedDownload` to `import_blocked` with an actionable warning and surface `DOWNLOAD_PATH_UNMAPPED` via `DownloadPathsHealthCheck`.
- **Rationale**: Eliminates Docker/NAS/Windows cross-host path mismatches cleanly and surfaces misconfigured volume mounts proactively in System Health (`SC-004`).
- **Alternatives considered**:
  - String `str.replace()` without separator/boundary normalization: Fails on Windows backslashes and partial directory name collisions (`/data` matching `/data2`).

---

## 5. Persistence Schema, Adaptive Queue Sync, Delay Profiles & Blocklist

- **Decision**:
  - **Alembic migration `0004_download_clients.py`** (SQLite WAL & PostgreSQL schema-compatible) creates 5 tables:
    1. `remote_path_mappings`
    2. `tracked_downloads` (holding full lifecycle state, `payload_json`/`options_json` for promoting `pending_delay` items, warnings, orphan flag, mapped local path, seeding completion flag)
    3. `delay_profiles` (per-media ordered rules; auto-seeded with one untagged default profile per enabled media type when queried if none exist)
    4. `blocklist_entries` (per-media multi-key matching: `(indexer_id, release_guid)`, normalized `info_hash`, or normalized `(release_title, protocol, size_bytes)` per Clarification Q4)
    5. `download_history_events` (immutable audit trail: `grabbed`, `completed`, `failed`, `removed`, `blocklisted`)
  - **Adaptive Per-Enabled-Media Queue Sync**: Registered strictly for `config.enabled_media_types_tuple` (`task_key=f"{media_type}.queue_sync"`, interval `config.download_queue_active_poll_seconds` = `30s`). Tracks last poll time per media type; when no active or `pending_delay` items exist, skips external client polling until `config.download_queue_idle_poll_seconds` (`90s`) elapse, then promotes expired `pending_delay` items, syncs queue/history, detects orphans and failures, applies Remote Path Mappings, executes opt-in cleanup (`remove_completed` / `remove_failed`), and pushes `download.queue.updated`, `download.completed`, `download.failed`, and `download.fallback_search_requested` on `EventBus` (plus in-process listener hooks for Feature `005`).
- **Rationale**: Satisfies `SC-002` (zero jobs for disabled domains, zero cross-category interference), `SC-003` (<=60s failure-to-blocklist recovery), and Clarifications Q1–Q4.
- **Alternatives considered**:
  - Single global `core.queue_sync` task: Violates Constitution Principle III composable domain isolation.

---

## 6. Frontend Integration (Clarification Q5)

- **Decision**:
  - Extend [PluginsPage.tsx](file:///home/pirish/projects/media_apps/media-harvester/frontend/src/pages/PluginsPage.tsx) with:
    - Inline download client operational summary (`protocol`, discovered/configured per-media categories, opt-in cleanup badges) fetched from `GET /api/v1/download-clients`, routing saved download-client **Test** actions through `POST /api/v1/download-clients/{instance_id}/test`.
    - A **Remote Path Mappings** management card (`GET/POST/DELETE /api/v1/remote-path-mappings`) readable by all authenticated principals and editable strictly by `admin` (matching global host-setting RBAC from Features `001`/`002`).
  - Extend [InteractiveSearchPanel.tsx](file:///home/pirish/projects/media_apps/media-harvester/frontend/src/components/InteractiveSearchPanel.tsx) with a **Grab** button per candidate calling `POST /api/v1/{media_type}/grab` (manual interactive grab bypassing Delay Profiles).
  - Add [DownloadActivityPanel.tsx](file:///home/pirish/projects/media_apps/media-harvester/frontend/src/components/DownloadActivityPanel.tsx) inside [WorkspaceShell.tsx](file:///home/pirish/projects/media_apps/media-harvester/frontend/src/workspaces/WorkspaceShell.tsx) (strictly lazy-loaded for enabled domains) providing **Queue** (progress, ETA, warnings, Remove with Blocklist / Search / Delete-Data options), **Blocklist** (list & remove entries), and **Delay Profiles** (list, create/edit, delete).
- **Rationale**: Delivers the complete end-to-end Search → Grab → Queue → Blocklist → Delay Profile experience while strictly honoring Constitution Principles III, IV, and V.
- **Alternatives considered**:
  - Shared global Queue page across all media types: Violates Principle IV's dedicated domain workspace UX and mixes domain categories.
