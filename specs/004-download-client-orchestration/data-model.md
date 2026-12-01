# Data Model: Download Client Orchestration (qBittorrent, SABnzbd & Pluggable Clients)

**Feature**: `004-download-client-orchestration` | **Migration**: `0004_download_clients.py` (extends `0003_indexer_framework.py`)

---

## 1. Persistent Database Tables (SQLite WAL & PostgreSQL 16+)

All five tables support both SQLite (WAL) and PostgreSQL 16+ (honoring `InstanceConfig.effective_db_schema`).

### 1.1 `remote_path_mappings`

Maps remote download client paths to local host paths (Clarification Q2: matched case-insensitively on client hostname, normalized `\` → `/`, longest-prefix match).

| Column | Type | Nullable | Constraints / Default | Description |
|---|---|---|---|---|
| `mapping_id` | `String(36)` | No | PK (UUID) | Unique mapping identifier |
| `host` | `String(255)` | No | Indexed, normalized lowercase | External download client hostname (e.g., `sabnzbd`, `192.168.1.50`) |
| `remote_path` | `String(1024)` | No | Non-empty | Path prefix reported by remote download client |
| `local_path` | `String(1024)` | No | Non-empty | Corresponding local host filesystem path prefix |
| `created_at` | `DateTime(timezone=True)` | No | Default `utcnow` | Creation timestamp |
| `updated_at` | `DateTime(timezone=True)` | No | Default `utcnow`, `onupdate=utcnow` | Last update timestamp |

**Indexes**: `ix_remote_path_mappings_host` on `(host)`

### 1.2 `tracked_downloads`

Persists every Media Harvester-managed download (including `pending_delay` holds and discovered category orphans) across its lifecycle.

| Column | Type | Nullable | Constraints / Default | Description |
|---|---|---|---|---|
| `download_id` | `String(36)` | No | PK (UUID) | Internal tracked download identifier |
| `media_type` | `String(32)` | No | Indexed | Canonical media domain (`movies`, `audiobooks`, `tv`, `music`, `books`) |
| `media_item_id` | `String(128)` | Yes | Indexed | Optional domain entity ID (populated by Features `005`–`010` or grab caller) |
| `client_instance_id` | `String(36)` | Yes | FK → `plugin_instances.instance_id` (`ON DELETE SET NULL`) | Target download client instance (`NULL` while in `pending_delay`) |
| `client_name` | `String(128)` | No | Default `""` | Snapshot display name of target client |
| `external_download_id` | `String(255)` | Yes | Indexed | Client-assigned ID (torrent `info_hash` or SABnzbd `nzo_id`) |
| `protocol` | `String(16)` | No | `"torrent"` or `"usenet"` | Release transport protocol |
| `indexer_id` | `String(36)` | Yes | Default `NULL` | Source indexer `instance_id` |
| `release_guid` | `String(512)` | Yes | Default `NULL` | Source release GUID |
| `info_hash` | `String(64)` | Yes | Indexed | Lowercase torrent v1/v2 info hash when available |
| `release_title` | `String(512)` | No | Non-empty | Human-readable release name |
| `category` | `String(128)` | No | Default `""` | Per-media client category assigned on submission |
| `size_bytes` | `Integer` (BigInt-safe via `sa.BigInteger`) | Yes | `CHECK (size_bytes IS NULL OR size_bytes >= 0)` | Total release size in bytes |
| `remaining_bytes` | `BigInteger` | Yes | `CHECK (remaining_bytes IS NULL OR remaining_bytes >= 0)` | Remaining bytes to download |
| `progress_percent` | `Float` | No | Default `0.0` | Download progress `0.0..100.0` |
| `eta_seconds` | `Integer` | Yes | Default `NULL` | Estimated seconds remaining |
| `status` | `String(32)` | No | Indexed | Lifecycle state (see §3.1) |
| `remote_output_path` | `String(1024)` | Yes | Default `NULL` | Raw output path reported by external client |
| `mapped_local_path` | `String(1024)` | Yes | Default `NULL` | Local host path after Remote Path Mapping |
| `seeding_complete` | `Boolean` | No | Default `False` | `True` once client confirms torrent seeding goals met |
| `is_orphan` | `Boolean` | No | Default `False` | `True` for untracked downloads discovered in a managed category |
| `delay_until` | `DateTime(timezone=True)` | Yes | Default `NULL` | UTC timestamp when `pending_delay` item becomes eligible for submission |
| `pending_payload_json` | `Text` | Yes | Default `NULL` | Serialized candidate/options metadata held while in `pending_delay` |
| `warnings_json` | `Text` | No | Default `"[]"` | JSON array of structured diagnostic warnings |
| `failure_reason` | `Text` | Yes | Default `NULL` | Secret-redacted failure diagnostic from client |
| `created_at` | `DateTime(timezone=True)` | No | Default `utcnow` | Creation timestamp |
| `updated_at` | `DateTime(timezone=True)` | No | Default `utcnow`, `onupdate=utcnow` | Last update timestamp |

**Indexes**:
- `ix_tracked_downloads_media_status` on `(media_type, status)`
- `ix_tracked_downloads_client_ext` on `(client_instance_id, external_download_id)`
- `ix_tracked_downloads_media_item` on `(media_type, media_item_id)`

### 1.3 `delay_profiles`

Per-media-type protocol preference and wait-window rules (Clarification Q3).

| Column | Type | Nullable | Constraints / Default | Description |
|---|---|---|---|---|
| `profile_id` | `String(36)` | No | PK (UUID) | Unique Delay Profile identifier |
| `media_type` | `String(32)` | No | Indexed | Canonical media domain |
| `name` | `String(128)` | No | Non-empty | Human-readable profile name |
| `order_index` | `Integer` | No | Default `100`, `CHECK (order_index >= 1)` | Evaluation priority (ascending) |
| `preferred_protocol` | `String(16)` | No | Default `"usenet"` | `"usenet"` or `"torrent"` |
| `usenet_delay_minutes` | `Integer` | No | Default `0`, `CHECK (usenet_delay_minutes >= 0)` | Wait window for Usenet releases |
| `torrent_delay_minutes` | `Integer` | No | Default `0`, `CHECK (torrent_delay_minutes >= 0)` | Wait window for Torrent releases |
| `bypass_if_highest_quality` | `Boolean` | No | Default `True` | Skip delay when release reaches cutoff quality |
| `bypass_if_above_custom_format_score` | `Integer` | Yes | Default `NULL` | Skip delay when release CF score `>=` threshold |
| `tags_json` | `Text` | No | Default `"[]"` | Tag targeting list (`[]` = default fallback profile) |
| `enabled` | `Boolean` | No | Default `True` | Toggle rule active/inactive |
| `created_at` | `DateTime(timezone=True)` | No | Default `utcnow` | Creation timestamp |
| `updated_at` | `DateTime(timezone=True)` | No | Default `utcnow`, `onupdate=utcnow` | Last update timestamp |

**Indexes**: `ix_delay_profiles_media_order` on `(media_type, order_index)`

### 1.4 `blocklist_entries`

Per-media-type rejected/failed release blocklist (Clarification Q4 multi-key matching).

| Column | Type | Nullable | Constraints / Default | Description |
|---|---|---|---|---|
| `entry_id` | `String(36)` | No | PK (UUID) | Unique blocklist entry ID |
| `media_type` | `String(32)` | No | Indexed | Canonical media domain |
| `indexer_id` | `String(36)` | Yes | Default `NULL` | Source indexer `instance_id` |
| `release_guid` | `String(512)` | Yes | Default `NULL` | Source release GUID |
| `info_hash` | `String(64)` | Yes | Indexed | Normalized lowercase torrent info hash |
| `release_title` | `String(512)` | No | Non-empty | Original release title |
| `normalized_title` | `String(512)` | No | Indexed | Lowercase whitespace-collapsed title for deterministic matching |
| `size_bytes` | `BigInteger` | Yes | Default `NULL` | Release byte size for cross-indexer `(title, protocol, size)` matching |
| `protocol` | `String(16)` | No | `"torrent"` or `"usenet"` | Release protocol |
| `reason` | `Text` | No | Default `""` | Human-readable failure or operator reason |
| `source` | `String(32)` | No | Default `"automatic"` | `"automatic"` (client failure) or `"manual"` (operator removal) |
| `created_at` | `DateTime(timezone=True)` | No | Default `utcnow` | Block timestamp |

**Indexes**:
- `ix_blocklist_media_guid` on `(media_type, indexer_id, release_guid)`
- `ix_blocklist_media_hash` on `(media_type, info_hash)`
- `ix_blocklist_media_title_proto` on `(media_type, normalized_title, protocol)`

### 1.5 `download_history_events`

Immutable per-media audit trail of download orchestration events.

| Column | Type | Nullable | Constraints / Default | Description |
|---|---|---|---|---|
| `event_id` | `String(36)` | No | PK (UUID) | Unique event ID |
| `media_type` | `String(32)` | No | Indexed | Canonical media domain |
| `download_id` | `String(36)` | Yes | Indexed | Associated `tracked_downloads.download_id` |
| `client_instance_id` | `String(36)` | Yes | Default `NULL` | External client `instance_id` |
| `event_type` | `String(32)` | No | Indexed | `grabbed`, `completed`, `failed`, `removed`, `blocklisted` |
| `release_title` | `String(512)` | No | Non-empty | Release title snapshot |
| `protocol` | `String(16)` | No | `"torrent"` or `"usenet"` | Release protocol |
| `details_json` | `Text` | No | Default `"{}"` | Redacted JSON metadata (client name, error reason, hash, etc.) |
| `created_at` | `DateTime(timezone=True)` | No | Default `utcnow`, indexed | Event timestamp |

---

## 2. Declarative Download Client Config (`BaseDownloadClientConfig`)

Inherited by `QBittorrentConfig`, `SabnzbdConfig`, and custom `DownloadClientPlugin` configs so Feature `002`'s `DynamicPluginForm.tsx` renders all settings cleanly:

- Per-media isolated category mappings:
  - `category_movies: str = "harvester-movies"`
  - `category_audiobooks: str = "harvester-audiobooks"`
  - `category_tv: str = "harvester-tv"`
  - `category_music: str = "harvester-music"`
  - `category_books: str = "harvester-books"`
- Operational defaults:
  - `default_priority: Literal["low", "normal", "high", "force"] = "normal"`
  - `add_paused: bool = False`
  - `remove_completed: bool = False` *(Clarification Q1 — explicit opt-in)*
  - `remove_failed: bool = False` *(Clarification Q1 — explicit opt-in)*
  - `remove_data: bool = True` *(applies when removal is opted in)*
- Helper `category_for_media_type(media_type: MediaType) -> str` and `configured_host() -> str` (extracts lowercase hostname from `base_url`/`host_url` for Remote Path Mapping matching per Clarification Q2).

---

## 3. State Machines & Matching Rules

### 3.1 `TrackedDownload` Lifecycle State Machine

```text
[pending_delay] ──(preferred or manual grab arrives)──▶ [removed] (cancelled)
       │
       └──(delay_until elapsed)──▶ [queued] ──▶ [downloading] ⇄ [paused]
                                                    │
                  ┌──(client reports failure)───────┤
                  ▼                                 ▼ (client reports complete)
              [failed]                  [Remote Path Mapping + local exists?]
                  │                         ├── No  ──▶ [import_blocked] (+ Health Warning)
                  │                         └── Yes ──▶ [completed_pending_import] (+ emit download.completed)
                  │                                           │
                  │                                    (Feature 005 import)
                  │                                           ▼
                  │                                      [importing] ──▶ [imported]
                  │                                                          │
                  └──(if remove_failed=True)──▶ [removed]                    ├──(Usenet & remove_completed=True)──▶ [removed]
                                                                             └──(Torrent & remove_completed=True & seeding_complete=True)──▶ [removed]
```

### 3.2 Delay Profile Evaluation (Clarification Q3)

1. If `is_interactive=True` → **bypass** Delay Profiles immediately.
2. Load enabled `delay_profiles` for `media_type` ordered by `order_index ASC`.
3. Select the first profile whose `tags` intersect the request's `tags`; if none match, fall back to the first enabled untagged profile (`tags == []`).
4. Compute delay window: `0` if `bypass_if_highest_quality and is_highest_quality` or `(bypass_if_above_custom_format_score is not None and custom_format_score is not None and custom_format_score >= bypass_if_above_custom_format_score)`. Otherwise use `usenet_delay_minutes` (for Usenet) or `torrent_delay_minutes` (for Torrent) — or `0` when protocol matches `preferred_protocol` and its delay is `0`.
5. If delay > 0 → persist `TrackedDownload(status="pending_delay", delay_until=now + timedelta(minutes=delay))`.
6. Whenever a preferred-protocol or manual grab succeeds for `(media_type, media_item_id)`, transition any existing `pending_delay` rows for that `(media_type, media_item_id)` to `removed` with reason `"Superseded by preferred/manual grab"`.

### 3.3 Blocklist Matching (Clarification Q4)

A candidate is blocklisted within `media_type` if ANY row in `blocklist_entries` with the same `media_type` matches:
1. `indexer_id` and `release_guid` both non-empty and equal; OR
2. `info_hash` non-empty and lowercase-equal; OR
3. `normalized_title` equal AND `protocol` equal AND `size_bytes` non-null and equal.
