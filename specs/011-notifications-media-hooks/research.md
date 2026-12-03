# Phase 0 Research: Notifications & Media Server Refresh Hooks (`011-notifications-media-hooks`)

**Date**: 2026-12-02
**Branch**: `011-notifications-media-hooks`
**Spec**: [spec.md](spec.md)

## 1. Notification Plugin Contract & Built-In Inventory (`Q1`, `Q2`)

- **Decision**: Upgrade `NotificationPlugin` in `src/media_harvester/core/plugins/contracts.py` (preserving backward compatibility with Feature `002`'s `send(config, ctx, event_name, payload)` signature) to support:
  - `supported_triggers: ClassVar[tuple[NotificationTrigger, ...]]`
  - `default_triggers: ClassVar[tuple[NotificationTrigger, ...]]`
  - `default_debounce_seconds: ClassVar[float]` (`5.0` for media server refresh & human messaging targets; `0.0` for Webhooks & Custom Scripts per `Q3`)
  - `supports_path_mapping: ClassVar[bool]` (`True` for media server plugins)
  - `requires_admin: ClassVar[bool]` (`True` for `CustomScriptNotificationPlugin`, `Q2`)
  - `send_event(config, ctx, event: NotificationEvent) -> NotificationDispatchResult` (defaulting to calling legacy `send(config, ctx, event.trigger, event.model_dump(mode="json"))` so any existing Feature `002` third-party plugin keeps working automatically!).
- **12 Built-In Plugins** registered in `BUILTIN_PLUGINS` (with `CustomScriptNotificationPlugin` gated on `config.allow_custom_scripts` at registration/instantiation/execution time):
  - **6 Media Server Refresh Plugins** (`default_debounce_seconds=5.0`, `supports_path_mapping=True`, default triggers `on_import`, `on_upgrade`, `on_rename`, `on_delete`):
    1. `notifications.plex`: `GET /library/sections` -> `GET /library/sections/{key}/refresh?path={mapped_dir}` with `X-Plex-Token` (secret).
    2. `notifications.jellyfin_emby`: `POST /Library/Media/Updated` (`Updates: [{Path, UpdateType}]`) with `X-Emby-Token` (secret) and `server_flavor` (`jellyfin` | `emby`).
    3. `notifications.navidrome`: Subsonic `GET /rest/startScan.view` with salted MD5 token (`u`, `t`, `s`, `v=1.16.1`, `c=MediaHarvester`, `f=json`), password stored as secret.
    4. `notifications.audiobookshelf`: `POST /api/libraries/{library_id}/scan` with Bearer `api_token` (secret).
    5. `notifications.kavita`: Authenticate via `POST /api/Plugin/authenticate?apiKey={key}&pluginName=MediaHarvester` (secret `api_key`) -> `POST /api/Library/scan-folder` (or `/api/Library/scan?libraryId={id}`).
    6. `notifications.komga`: `POST /api/v1/libraries/{library_id}/scan` with `X-API-Key` (secret) or Basic Auth (`username`/`password` secrets).
  - **6 Messaging & Automation Plugins**:
    7. `notifications.webhook` (`default_debounce_seconds=0.0`): HTTP `POST`/`PUT`, custom headers, optional HMAC-SHA256 signature header (`X-Harvester-Signature`), normalized JSON envelope.
    8. `notifications.discord` (`default_debounce_seconds=5.0`): Masked `webhook_url` (`secret=True`), rich color-coded Discord embed (single event or coalesced summary).
    9. `notifications.ntfy` (`default_debounce_seconds=5.0`): `POST {server_url}/{topic}` with `Title`, `Priority`, `Tags`, optional `Authorization: Bearer {access_token}` (`secret=True`).
    10. `notifications.gotify` (`default_debounce_seconds=5.0`): `POST {server_url}/message` with `X-Gotify-Key` (`app_token`, `secret=True`), title, message, priority.
    11. `notifications.smtp` (`default_debounce_seconds=5.0`): Stdlib `smtplib.SMTP` / `smtplib.SMTP_SSL` with STARTTLS/TLS inside `asyncio.to_thread()` (zero new runtime dependencies), masked `password` (`secret=True`).
    12. `notifications.custom_script` (`default_debounce_seconds=0.0`, `requires_admin=True`): Disabled by default behind `HARVESTER_ALLOW_CUSTOM_SCRIPTS=true` (`InstanceConfig.allow_custom_scripts: bool = False`). Invokes executable directly via `asyncio.create_subprocess_exec` (`shell=False`, zero shell interpolation), validates executable exists and is runnable, enforces `timeout_seconds`, passes normalized `HARVESTER_*` environment variables.
- **Rationale**: Zero new external Python dependencies, clean single-responsibility plugin schemas for `DynamicPluginForm`, strict security defaults for local execution (`Q2`), and 100% compatibility with Feature `002`'s plugin architecture.

## 2. Non-Blocking Event Emission, Debouncing & Persisted Delivery Queue (`Q3`, `Q4`, `Q5`, `SC-002`, `SC-003`)

- **Decision**:
  - **Event Emission Hook Points (Zero Cross-Domain Duplication)**:
    - Extend `EventBus` (`core/events.py`) with lightweight async listener registration (`add_listener(fn)`).
    - Hook `ImportPipelineService.record_history_event(...)` to emit canonical `NotificationEvent` envelopes onto `NotificationService.enqueue_event(...)` via non-blocking `asyncio.create_task` / in-memory queue (`< 1ms` overhead, well under `SC-003`'s `< 10ms` ceiling):
      - `event_type="grabbed"` -> `on_grab`
      - `event_type="imported"` -> `on_import` (`is_upgrade=False`)
      - `event_type="upgraded"` -> `on_upgrade` (`is_upgrade=True`, mutually exclusive with `on_import` per `Q4`)
      - `event_type="renamed"` -> `on_rename`
      - `event_type="deleted"` -> `on_delete`
      - `event_type="download_failed"` -> `on_download_failed`
    - Hook `ImportPipelineService.set_download_blocked_status(...)` to emit `on_manual_interaction_required` whenever any domain blocks a download for Manual Import review.
    - Hook `HealthService.run_all()` to compare each check's previous persisted severity against its new severity (`Q5`):
      - `ok` (or None) -> `warning`/`error`, OR `warning` -> `error`: emit `on_health_issue`.
      - `warning`/`error` -> `ok`: emit `on_health_restored`.
      - Same unhealthy severity across consecutive runs: suppress (zero alert fatigue).
  - **Keyed Coalescing Debouncer (`Q3`, `SC-002`)**:
    - For targets with `debounce_seconds > 0`: buffer matching events in an in-memory map keyed by `(target_instance_id, media_type, coalesce_group_key)` where `coalesce_group_key` is the parent album/series/show folder (for media servers & import bursts) or `(media_type, trigger)` (for general messaging bursts).
    - Schedule a flush timer for `debounce_seconds`; additional events within the window merge their `file_paths` and `items` into the pending coalesced batch without resetting infinitely (bounded max-wait cap `min(debounce_seconds * 3, 30s)`).
    - When the timer fires (or immediately when `debounce_seconds == 0`), persist a `NotificationDeliveryRow` (`status="pending"`) and dispatch asynchronously through `PluginExecutionGuard`.
  - **Persisted Retry Queue (`FR-006`, `SC-006`)**:
    - On delivery failure or timeout: increment `attempt_count`, record `redact_string(error)`, compute exponential backoff (`30s`, `120s`, `300s`), set `status="retrying"` + `next_retry_at` if `attempt_count < max_attempts` (default 3), else `status="failed"`.
    - Register periodic core task `core.notification_retry_dispatch` (every 30s) to pick up due `pending`/`retrying` deliveries and prune deliveries older than `notification_delivery_retention_days` (default 30d).
    - Expose explicit `flush_pending()` and `process_due_retries()` methods for deterministic async integration testing without arbitrary sleeps!
- **Rationale**: Guarantees `< 10ms` overhead on imports (`SC-003`), `<= 1` coalesced scan per 20-track album or 24-episode season pack (`SC-002`), persistence across transient outages (`SC-006`), and zero external broker requirement.

## 3. Remote Path Translation & Secret Redaction

- **Decision**:
  - Store per-target `path_mappings: list[{from_prefix: str, to_prefix: str}]` on `NotificationTargetConfigRow`. Longest matching `from_prefix` wins cleanly (normalizing POSIX trailing slashes).
  - Register every secret field value (`webhook_url`, `api_key`, `api_token`, `app_token`, `access_token`, `hmac_secret`, `password`, `plex_token`) in `core.logging.get_secret_registry()` via `PluginInstanceService`, and pass all delivery error messages and payload previews through `redact_string(...)` before DB persistence or API response.
- **Rationale**: Prevents accidental token leakage in Discord webhook URLs or Plex/Jellyfin error traces.
