# Media Harvester Plugin Development Guide (SDK v1)

Media Harvester is built **plugin-first**: every built-in integration (25 plugins across Download Clients, Indexers, Metadata Providers, Notifications, Media Server Refresh Hooks, and Task Queue Backends) implements the exact same versioned Python contract (`PLUGIN_API_VERSION = 1`) exposed to third-party developers.

This guide covers the overall plugin architecture, universal requirements, category-specific contracts and design patterns, packaging, and automated contract compliance testing.

---

## Table of Contents

1. [Overall Architecture](#1-overall-architecture)
   - [Execution & Discovery Pipeline](#execution--discovery-pipeline)
   - [Extension Categories & Entry-Point Groups](#extension-categories--entry-point-groups)
   - [Discovery Precedence & Load States](#discovery-precedence--load-states)
2. [Universal Requirements (All Plugins)](#2-universal-requirements-all-plugins)
   - [Non-Negotiable Platform Invariants](#non-negotiable-platform-invariants)
   - [Metadata Manifest (`PluginMetadata`)](#metadata-manifest-pluginmetadata)
   - [Declarative Configuration Schema (`PluginConfigSchema` & `x-ui`)](#declarative-configuration-schema-pluginconfigschema--x-ui)
   - [Secret Handling, Encryption & Global Redaction](#secret-handling-encryption--global-redaction)
   - [Shared Async HTTP Client (`ctx.http_client`)](#shared-async-http-client-ctxhttp_client)
   - [Fault Isolation, Rate Limits & Circuit Breakers](#fault-isolation-rate-limits--circuit-breakers)
   - [Connectivity Testing (`test_connection`)](#connectivity-testing-test_connection)
   - [Shared Infrastructure Config Sync Compatibility](#shared-infrastructure-config-sync-compatibility)
3. [Plugin Type-Specific Requirements & Patterns](#3-plugin-type-specific-requirements--patterns)
   - [3.1 Indexer Plugins (`IndexerPlugin`)](#31-indexer-plugins-indexerplugin)
   - [3.2 Download Client Plugins (`DownloadClientPlugin`)](#32-download-client-plugins-downloadclientplugin)
   - [3.3 Metadata Provider Plugins (`MetadataProviderPlugin`)](#33-metadata-provider-plugins-metadataproviderplugin)
   - [3.4 Notification & Media Server Refresh Plugins (`NotificationPlugin`)](#34-notification--media-server-refresh-plugins-notificationplugin)
   - [3.5 Task Queue Backend Plugins (`TaskQueueBackendPlugin`)](#35-task-queue-backend-plugins-taskqueuebackendplugin)
   - [3.6 Media Type Module Plugins (`MediaModulePlugin` & `MediaModule`)](#36-media-type-module-plugins-mediamoduleplugin--mediamodule)
   - [3.7 API Compatibility Shim Plugins (`ApiCompatPlugin`)](#37-api-compatibility-shim-plugins-apicompatplugin)
4. [Packaging, Installation & Drop-In Loading](#4-packaging-installation--drop-in-loading)
5. [Testing & Contract Compliance Verification](#5-testing--contract-compliance-verification)
6. [Pre-Release Developer Checklist](#6-pre-release-developer-checklist)

---

## 1. Overall Architecture

### Execution & Discovery Pipeline

Media Harvester discovers plugins **strictly at process startup**, validates their metadata/API version/config schema, generates JSON Schema + React UI form descriptors automatically, encrypts saved credentials, and wraps every runtime invocation in a fault-isolation guard:

```mermaid
flowchart TD
    subgraph Startup["1. Startup Discovery (builtin > package > local)"]
        B["Built-in Catalog<br/>(core + enabled domains)"]
        EP["Python Entry Points<br/>(media_harvester.plugins.*)"]
        LD["Local Drop-In Dir<br/>(HARVESTER_PLUGINS_DIR)"]
    end

    REG["PluginRegistry<br/>(validates api_version, base class, schema)"]
    SCHEMA["extract_plugin_schema()<br/>(JSON Schema + UiFieldHints)"]
    UI["React DynamicPluginForm<br/>(zero frontend code required)"]
    SVC["PluginInstanceService<br/>(Fernet encryption, secret masking, 409 sync locks)"]
    GUARD["PluginExecutionGuard<br/>(timeout, token bucket, 429 backoff, DB circuit breaker)"]
    CTX["PluginContext<br/>(shared httpx.AsyncClient + redacting logger)"]
    PLUGIN["Your Plugin Instance<br/>(stateless async methods)"]

    B --> REG
    EP --> REG
    LD --> REG
    REG --> SCHEMA --> UI
    REG --> SVC --> GUARD --> CTX --> PLUGIN
```

Key architectural characteristics:

- **Stateless Plugin Classes**: Media Harvester instantiates plugin classes per invocation (or caches lightweight stateless adapters). All durable per-instance configuration is stored in SQL (`plugin_instances` table) and passed to each method as a validated Pydantic `config` object. Do **not** rely on mutable in-memory class globals for state that must survive restarts or multi-worker deployments.
- **Zero Frontend Code Required**: Because `PluginConfigSchema` compiles directly to JSON Schema plus ordered `UiFieldHint` metadata (`x-ui`), any plugin installed in Python automatically appears in **Settings → Plugins** with full form rendering, validation error display, masked secret inputs, conditional field visibility, and **Test Connection**.
- **Async-First I/O**: Every runtime plugin method is `async def`. Never perform blocking network I/O (`requests`, `urllib`) or long-running synchronous disk I/O directly on the event loop; use `ctx.http_client` (`httpx.AsyncClient`) or offload unavoidable blocking calls with `asyncio.to_thread(...)`.

### Extension Categories & Entry-Point Groups

All seven plugin categories share `BasePlugin[TConfig]` and are registered under dedicated entry-point groups:

| Category (`metadata.category`) | Entry-Point Group | Required Base Class | Purpose |
| :--- | :--- | :--- | :--- |
| `indexers` | `media_harvester.plugins.indexers` | `IndexerPlugin` | Torrent, Usenet, and custom website release discovery |
| `download_clients` | `media_harvester.plugins.download_clients` | `DownloadClientPlugin` | Delegation-only external Torrent / Usenet download daemons |
| `metadata` | `media_harvester.plugins.metadata` | `MetadataProviderPlugin` | External catalog search, ID cross-referencing, and metadata |
| `notifications` | `media_harvester.plugins.notifications` | `NotificationPlugin` | Messaging alerts, scripts, and read-only media server scans |
| `media_types` | `media_harvester.plugins.media_types` | `MediaModulePlugin` | Pluggable `MediaModule` definitions within canonical domains |
| `task_queues` | `media_harvester.plugins.task_queues` | `TaskQueueBackendPlugin` | External horizontal task queue brokers (e.g., Redis, RabbitMQ) |
| `api_compat` | `media_harvester.plugins.api_compat` | `ApiCompatPlugin` | Optional legacy API compatibility routers outside `/api/v1` |

### Discovery Precedence & Load States

Discovery executes strictly at startup in fixed precedence order:

1. **`builtin`** — Core built-in plugins plus domain built-in plugins exposed via `MediaModule.get_builtin_plugins()` (only for enabled domains).
2. **`package`** — Installed Python packages advertising `media_harvester.plugins.<category>` entry points.
3. **`local`** — `.py` files and package directories (`<name>/__init__.py`) inside `HARVESTER_PLUGINS_DIR` (defaults to `<data_dir>/plugins/`, controlled by `HARVESTER_PLUGINS_LOCAL_ENABLED=true`).

Every discovered candidate receives one of four load statuses exposed via `GET /api/v1/plugins/catalog`:

| `load_status` | Meaning |
| :--- | :--- |
| `available` | Validated and ready for instance creation. |
| `incompatible` | `metadata.api_version != PLUGIN_API_VERSION` (host refuses to load incompatible versions safely). |
| `collision` | Another plugin with higher precedence already claimed the same `plugin_id`. |
| `error` | Import failure, missing `PluginMetadata`, wrong base class for declared category, or invalid `config_schema`. Never crashes host startup. |

---

## 2. Universal Requirements (All Plugins)

### Non-Negotiable Platform Invariants

Every plugin—built-in or third-party—must uphold Media Harvester's architectural boundaries:

1. **Strict Download Delegation (No Embedded Transfers)**: Never implement BitTorrent, DHT, peer-wire, or NNTP bulk file downloading inside a plugin. Indexers fetch **only** small, validated `.torrent`, `magnet:`, or `.nzb` descriptors; Download Clients delegate grabs strictly to external daemons over RPC/HTTP.
2. **Strictly Non-Destructive Media & Downstream Boundaries**: Never write `.nfo`, `metadata.opf`, `metadata.json`, or `cover.jpg` sidecar files into user media folders; never rewrite embedded audio/eBook tags; never directly access or mutate downstream media server databases (Plex, Jellyfin, Audiobookshelf, Kavita, Komga, Navidrome).
3. **Zero Disabled-Domain Footprint**: Domain-scoped metadata/module plugins must never activate or register routes/tasks when their media domain is disabled in `HARVESTER_ENABLED_MEDIA_TYPES`.
4. **Secret Redaction Everywhere**: Never log raw credentials, tokens, or signed URLs. Mark all sensitive fields as `SecretStr` and scrub any dynamic secret values using `get_secret_registry()`.
5. **Strict Typing & Validation**: Use Python 3.12+ type annotations (`mypy --strict` clean) and Pydantic v2 models (`PluginConfigSchema` enforces `extra="forbid"`).

### Metadata Manifest (`PluginMetadata`)

Every plugin class must declare an immutable `metadata: ClassVar[PluginMetadata]` and `config_schema: ClassVar[type[PluginConfigSchema]]`:

```python
from typing import ClassVar
from media_harvester.core.plugins.contracts import (
    PLUGIN_API_VERSION,
    PluginMetadata,
)

metadata: ClassVar[PluginMetadata] = PluginMetadata(
    plugin_id="acme.my_integration",       # Must match ^[a-z0-9][a-z0-9._-]{1,63}$
    name="Acme Integration",               # 1-128 chars (displayed in UI catalog)
    version="1.0.0",                       # SemVer string
    api_version=PLUGIN_API_VERSION,        # Currently 1
    category="indexers",                   # Must match entry-point group & base class
    author="Acme Maintainers",             # 1-128 chars
    description="Concise description shown in the plugin catalog.",
    capabilities={"supports_caps": True},  # Freeform JSON-serializable capability hints
)
```

> **Naming Convention**: Namespace third-party `plugin_id` values with your organization or plugin category (e.g., `community.transmission`, `acme.custom_tracker`) to avoid `collision` errors with built-in plugins.

### Declarative Configuration Schema (`PluginConfigSchema` & `x-ui`)

Subclass `PluginConfigSchema` (which sets `model_config = ConfigDict(extra="forbid")`) so unknown keys are rejected cleanly with structured per-field errors.

The schema extractor (`media_harvester.core.plugins.schema.extract_plugin_schema`) infers UI field types directly from Python/Pydantic annotations:

| Python / Pydantic Type | Inferred `UiFieldType` | UI Control |
| :--- | :--- | :--- |
| `SecretStr` or `x-ui.secret=True` | `secret` | Write-only masked password input (`writeOnly: true`) |
| `Literal[...]` / `Enum` | `enum` | Dropdown select populated from `options` |
| `bool` | `boolean` | Toggle checkbox |
| `int` | `integer` | Integer numeric input |
| `float` | `number` | Decimal numeric input |
| `list[str]` | `string_list` | Comma/tag string list input |
| `str`, `AnyHttpUrl`, etc. | `string` | Text input |

Attach `json_schema_extra={"x-ui": {...}}` on `Field(...)` to refine form presentation:

| `x-ui` Key | Type | Effect |
| :--- | :--- | :--- |
| `order` | `int` | Controls vertical display order (ascending; ties break by field key). |
| `label` | `str` | Overrides the Pydantic `title` as the UI field label. |
| `secret` | `bool` | Forces write-only secret masking/encryption (automatically `True` for `SecretStr`). |
| `placeholder` | `str` | Placeholder text inside the input control. |
| `help_text` | `str` | Inline guidance below the field (falls back to `Field(description=...)`). |
| `visible_when` | `dict[str, Any]` | Conditionally renders the field only when `{"field": "<other_key>", "equals": <value>}` matches. |

Example config schema using conditional visibility and write-only secrets:

```python
from typing import Literal
from pydantic import AnyHttpUrl, Field, SecretStr
from media_harvester.core.plugins.contracts import PluginConfigSchema

class MyClientConfig(PluginConfigSchema):
    base_url: AnyHttpUrl = Field(
        title="Server URL",
        description="Base HTTP(S) URL of your external service.",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "http://service:8080"}},
    )
    auth_mode: Literal["token", "basic"] = Field(
        default="token",
        title="Authentication Mode",
        json_schema_extra={"x-ui": {"order": 2}},
    )
    api_token: SecretStr | None = Field(
        default=None,
        title="API Token",
        json_schema_extra={
            "x-ui": {
                "order": 3,
                "secret": True,
                "visible_when": {"field": "auth_mode", "equals": "token"},
            }
        },
    )
    username: str = Field(
        default="",
        title="Username",
        json_schema_extra={
            "x-ui": {
                "order": 4,
                "visible_when": {"field": "auth_mode", "equals": "basic"},
            }
        },
    )
    password: SecretStr | None = Field(
        default=None,
        title="Password",
        json_schema_extra={
            "x-ui": {
                "order": 5,
                "secret": True,
                "visible_when": {"field": "auth_mode", "equals": "basic"},
            }
        },
    )
```

### Secret Handling, Encryption & Global Redaction

- **Always use `SecretStr`** (or `SecretStr | None`) for API keys, passwords, Bearer tokens, HMAC keys, and webhook URLs containing embedded secrets (like Discord webhooks).
- **Automatic Masking & Partial Updates**: `PluginInstanceService` encrypts secret fields at rest with Fernet (`HARVESTER_SECRET_KEY`), returns `"********"` (`SECRET_MASK`) in API responses, and preserves the existing stored secret whenever an update submits `"********"` or omits the unchanged secret field.
- **Extracting Secrets Safely Inside Plugins**: Call `config.api_key.get_secret_value()` only at the moment you build the outbound request header or auth tuple. Never include secret values in exception messages, `ConnectionTestResult.message`, or `ctx.logger` kwargs.
- **Dynamic Runtime Secrets**: If your plugin exchanges an API key for a short-lived JWT or session cookie, register that runtime token with `media_harvester.core.logging.get_secret_registry().register(token)` so structured logs scrub it automatically.

### Shared Async HTTP Client (`ctx.http_client`)

Every plugin method receives `ctx: PluginContext`:

```python
class PluginContext(BaseModel):
    instance_id: str
    plugin_id: str
    http_client: httpx.AsyncClient
    logger: Any  # structlog logger bound with instance_id & secret redaction
```

**Always use `ctx.http_client`** instead of constructing raw `httpx.AsyncClient()` instances:

- Honors operator-wide proxy (`HARVESTER_PLUGIN_HTTP_PROXY_URL`), TLS verification (`HARVESTER_PLUGIN_HTTP_VERIFY_TLS`), custom `User-Agent` (`HARVESTER_PLUGIN_HTTP_USER_AGENT`), and default timeout (`HARVESTER_PLUGIN_DEFAULT_TIMEOUT_SECONDS`).
- Installs an automatic response hook that converts HTTP `429 Too Many Requests` (parsing both numeric seconds and HTTP-date `Retry-After` headers) into `PluginRateLimitError`, which `PluginExecutionGuard` persists as a rate-limit backoff window.
- Enables seamless deterministic unit and contract testing via `httpx.MockTransport` without monkeypatching sockets.

> **Per-instance TLS override**: If your plugin exposes an explicit `verify_ssl: bool` field and needs a custom TLS setting, only build a sub-client when `verify_ssl` differs from `ctx.http_client`, and ensure you preserve proxy/headers and close it with `async with`.

### Fault Isolation, Rate Limits & Circuit Breakers

The host wraps plugin invocations in `PluginExecutionGuard`:

- **Timeouts**: Operations exceeding the effective timeout (`HARVESTER_PLUGIN_DEFAULT_TIMEOUT_SECONDS` or `PluginExecutionPolicy.timeout_seconds`) are cancelled via `asyncio.wait_for` and converted to `PluginExecutionError(code="PLUGIN_TIMEOUT")`.
- **Rate Limiting (`429`)**: Raising `PluginRateLimitError(retry_after_seconds=...)` (automatically raised by `ctx.http_client` on HTTP `429`, or raised manually when an upstream API returns a JSON/XML rate-limit error body) persists `rate_limited_until` in SQL without unnecessarily tripping the circuit breaker.
- **Circuit Breaker (`closed -> open -> half_open`)**: After `circuit_failure_threshold` consecutive failures (default `5`), the instance transitions to `open` with exponential cooldown (`circuit_base_cooldown_seconds` up to `circuit_max_cooldown_seconds`), rejecting calls fast with `PluginCircuitOpenError` until cooldown expires and a `half_open` probe succeeds (or an admin resets the circuit).
- **Graceful Error Messages**: Raise clear, concise exceptions without raw secrets—`PluginExecutionGuard` passes every error string through `redact_string(...)` before persisting `last_error` in `plugin_health_states`.

### Connectivity Testing (`test_connection`)

Every `BasePlugin` subclass **must** implement:

```python
async def test_connection(
    self,
    config: TConfig,
    ctx: PluginContext,
) -> ConnectionTestResult:
```

Guidelines for a great `test_connection` implementation:

- Perform a **lightweight, read-only** authenticated probe (e.g., `/api/v2/app/version`, `?t=caps`, `/library/sections`)—never trigger destructive actions or expensive full-library scans during a connection test.
- Return `ConnectionTestResult(ok=True, message="...", details={...})` on success and `ConnectionTestResult(ok=False, message="Actionable reason...")` on expected auth/version/config errors rather than unhandled tracebacks.
- Include useful non-secret diagnostics in `details` (e.g., `{"server_version": "4.6.5", "categories_found": 5}`).
- Support **draft testing**: `test_connection` runs both on unsaved UI drafts (`POST /api/v1/plugins/test`) and saved instances (`POST /api/v1/plugins/instances/{id}/test`), so never assume the instance already exists in the database.

### Shared Infrastructure Config Sync Compatibility

When operators deploy multi-instance fleets using `shared-infra.yaml` (`HARVESTER_SHARED_CONFIG_SOURCE`), `SharedConfigSyncService` reconciles Download Clients, Indexers, Remote Path Mappings, and Notification Targets across instances:

- Central connection fields (e.g., `base_url`, `api_key`, `username`, `password`) are locked (`409 Conflict` on local edits) and updated centrally whenever the manifest or referenced `${ENV_VAR}` / `file://` secrets rotate.
- Per-instance override keys matching `category`, `categories`, `categories_by_media`, `category_*`, `*_category`, `default_category`, `remove_completed`, and `remove_failed` remain **locally editable** and are preserved across re-syncs.
- Follow these naming conventions in your `PluginConfigSchema` (or inherit `BaseDownloadClientConfig` / `BaseIndexerConfig`) so your plugin works seamlessly with Shared Config Sync out of the box!

---

## 3. Plugin Type-Specific Requirements & Patterns

### 3.1 Indexer Plugins (`IndexerPlugin`)

**Base class**: `media_harvester.core.plugins.contracts.IndexerPlugin`
**Recommended config base**: `media_harvester.core.indexers.models.BaseIndexerConfig`
**Entry-point group**: `media_harvester.plugins.indexers`

#### Why Inherit `BaseIndexerConfig`?

Subclassing `BaseIndexerConfig` automatically equips your plugin with standardized operational fields and UI ordering with zero boilerplate:
- Search mode switches: `enable_rss`, `enable_automatic_search`, `enable_interactive_search`
- Per-domain categories: `categories_movies`, `categories_audiobooks`, `categories_tv`, `categories_music`, `categories_books`
- Torrent/Usenet rules: `minimum_seeders`, `seed_ratio`, `seed_time_minutes`, `retention_days`
- Daily UTC quota caps: `max_daily_queries`, `max_daily_grabs`

#### Required & Optional Methods

| Member | Required | Signature / Notes |
| :--- | :---: | :--- |
| `protocol` | Yes | `ClassVar[Literal["torrent", "usenet"]]` (or override `get_protocol(config)`) |
| `test_connection` | **Yes** | `async def test_connection(self, config, ctx) -> ConnectionTestResult` |
| `search` | **Yes** | `async def search(self, config, ctx, query: SearchQuery, *, capabilities: IndexerCapabilities \| None = None) -> list[ReleaseCandidate]` |
| `get_capabilities` | Recommended | `async def get_capabilities(self, config, ctx) -> IndexerCapabilities` (cached in SQL by host) |
| `fetch_rss` | Optional | `async def fetch_rss(self, config, ctx, query: RssQuery) -> list[ReleaseCandidate]` (defaults to `search(mode="rss")`) |
| `fetch_release_payload` | Optional | `async def fetch_release_payload(self, config, ctx, candidate: ReleaseCandidate, *, max_descriptor_bytes: int = 10_485_760) -> ReleasePayload` |

#### Type-Specific Requirements & Patterns

- **Strict Descriptor Validation**: The default `fetch_release_payload` calls `fetch_and_validate_descriptor(...)` from `media_harvester.core.indexers.payload`. If you override `fetch_release_payload` (e.g., to attach custom session cookies or auth headers for a private tracker), **always** delegate the downloaded bytes/URL through `fetch_and_validate_descriptor(...)` or `validate_release_payload(...)`:
  - Enforces `max_descriptor_bytes` (default 10 MiB) to prevent memory exhaustion.
  - Validates `.torrent` bencode structure and computes v1/v2 `info_hash`.
  - Handles HTTP `3xx -> magnet:` redirects transparently.
  - Validates `.nzb` XML safely via `defusedxml` (preventing XXE attacks).
  - Rejects HTML login pages, error pages, and corrupt blobs before they ever reach a download client.
- **Populating `ReleaseCandidate`**:
  - Always set a stable, unique `guid`, `title`, and `protocol`.
  - Populate `info_hash` / `magnet_uri` / `download_url`, `size_bytes`, `published_at` (timezone-aware UTC), `categories`, and torrent swarm metrics (`seeders`, `leechers`, `download_volume_factor` where `0.0` = freeleech) whenever available so the Decision Engine can score releases accurately.
  - Emit structured `flags` (e.g., `"freeleech"`, `"internal"`, `"password_protected"`) when advertised by the indexer.
- **Structured ID Search Fallback**: Check `query.external_ids` (`imdb`, `tmdb`, `tvdb`, `isbn`, `asin`, `musicbrainz`) first when `capabilities.supported_params` indicates support; fall back cleanly to `query.query_text` / `title` / `author` / `artist` + `album` when IDs are absent or unsupported.

**Reference Examples**:
- [`examples/plugins/sample_indexer.py`](../examples/plugins/sample_indexer.py) — Minimal `< 100`-line JSON indexer
- [`examples/plugins/custom_site_indexer.py`](../examples/plugins/custom_site_indexer.py) — Authenticated custom website indexer with `.torrent` descriptor fetching
- Built-in references: `src/media_harvester/core/indexers/torznab.py`, `src/media_harvester/core/indexers/newznab.py`

---

### 3.2 Download Client Plugins (`DownloadClientPlugin`)

**Base class**: `media_harvester.core.plugins.contracts.DownloadClientPlugin`
**Recommended config base**: `media_harvester.core.downloads.models.BaseDownloadClientConfig`
**Entry-point group**: `media_harvester.plugins.download_clients`

#### Why Inherit `BaseDownloadClientConfig`?

Subclassing `BaseDownloadClientConfig` automatically provides:
- Isolated per-media categories (`category_movies`, `category_audiobooks`, `category_tv`, `category_music`, `category_books`)
- Submission defaults (`default_priority`, `add_paused`)
- Explicit opt-in cleanup flags (`remove_completed=False`, `remove_failed=False`, `remove_data=True`)

#### Capability Declaration (`client_capabilities`)

Declare a `ClassVar[DownloadClientCapabilities]` accurately reflecting what the external daemon supports:

```python
client_capabilities: ClassVar[DownloadClientCapabilities] = DownloadClientCapabilities(
    supports_categories=True,
    supports_tags=True,
    supports_priority=False,
    supports_paused_start=True,
    supports_seed_limits=True,
    supports_remove_with_data=True,
    supports_history=False,
)
```

Core reads `client_capabilities` to degrade gracefully—never failing a grab if a client lacks tags, priority, or seed-limit support.

#### Required & Optional Methods

| Member | Required | Signature / Notes |
| :--- | :---: | :--- |
| `protocol` | Yes | `ClassVar[Literal["torrent", "usenet"]]` |
| `client_capabilities` | Yes | `ClassVar[DownloadClientCapabilities]` |
| `test_connection` | **Yes** | Verify RPC auth, daemon version, and reachability |
| `get_categories` | Recommended | `async def get_categories(self, config, ctx) -> list[str]` |
| `add_download` | **Yes** | `async def add_download(self, config, ctx, payload: ReleasePayload, options: DownloadOptions) -> DownloadSubmissionResult` |
| `get_queue` | **Yes** | `async def get_queue(self, config, ctx, categories: Sequence[str] = ()) -> list[DownloadQueueItem]` |
| `get_history` | If `supports_history=True` | `async def get_history(self, config, ctx, categories: Sequence[str] = ()) -> list[DownloadHistoryItem]` |
| `remove_download` | **Yes** | `async def remove_download(self, config, ctx, external_id: str, *, delete_files: bool = False) -> bool` |

#### Type-Specific Requirements & Patterns

- **Category Isolation**: Always filter `get_queue` and `get_history` strictly to the requested `categories` when non-empty so Media Harvester never interferes with unrelated downloads or sibling fleet instances sharing the same daemon.
- **Seeding-Safe Opt-In Removal**:
  - For Torrent clients, set `DownloadQueueItem.seeding_complete = True` **strictly** when the external client confirms seeding ratio/time limits are satisfied (e.g., paused/stopped after upload goal). Set `seeding_complete = False` while actively seeding (`uploading`/`stalledUP`).
  - Core will hardlink completed torrents immediately upon import while leaving them seeding, and will only call `remove_download(...)` if the operator opted into `remove_completed=True` **and** `seeding_complete is True`.
- **Transparent Session / CSRF Re-Authentication**: External clients like qBittorrent (`SID` cookie) and Transmission (`X-Transmission-Session-Id` HTTP `409` handshake) expire session tokens across daemon restarts. Implement a small helper that transparently acquires/refreshes the session token and retries once on `401`/`403`/`409`.
- **Payload Handling**: Support all `ReleasePayload.kind` values appropriate to your protocol (`torrent_bytes` and `magnet_uri` for Torrent; `nzb_bytes` for Usenet; optionally `remote_url` if the daemon fetches URLs itself).
- **Failure Extraction**: Map daemon error states (corrupt archive, encrypted RAR, missing articles, disk full) to `status="failed"` with a human-readable `failure_reason` so Media Harvester's automatic blocklisting and fallback search trigger reliably.

**Reference Examples**:
- [`examples/plugins/sample_download_client.py`](../examples/plugins/sample_download_client.py) — Minimal `< 100`-line download client
- [`examples/plugins/custom_transmission_client.py`](../examples/plugins/custom_transmission_client.py) — Transmission JSON-RPC drop-in client with CSRF `409` handshake and graceful capability degradation
- Built-in references: `src/media_harvester/core/downloads/qbittorrent.py`, `src/media_harvester/core/downloads/sabnzbd.py`

---

### 3.3 Metadata Provider Plugins (`MetadataProviderPlugin`)

**Base class**: `media_harvester.core.plugins.contracts.MetadataProviderPlugin`
**Entry-point group**: `media_harvester.plugins.metadata`

#### Required Methods

| Method | Signature |
| :--- | :--- |
| `test_connection` | `async def test_connection(self, config, ctx) -> ConnectionTestResult` |
| `search` | `async def search(self, config, ctx, query: str, media_type: MediaType) -> list[MetadataSearchResult]` |
| `get_by_id` | `async def get_by_id(self, config, ctx, external_id: str, media_type: MediaType) -> dict[str, Any] \| None` |

#### Type-Specific Requirements & Patterns

- **Declare Supported Media Types**: Include `"media_types": ["movies"]` (or `"audiobooks"`, `"tv"`, `"music"`, `"books"`) and `"zero_key": True/False` in `metadata.capabilities`. Return `[]` / `None` cleanly if invoked with an unsupported `media_type`.
- **Zero-Key & Mirror-Friendly Defaults**: Where open APIs exist (e.g., MusicBrainz, OpenLibrary, Audnexus), make credentials optional (`zero_key=True`), expose a configurable `base_url` (supporting self-hosted mirrors/proxies), and expose a polite `rate_limit_per_second` knob plus descriptive `user_agent`.
- **Rich Cross-Provider External IDs**: Populate `MetadataSearchResult.extra` and `get_by_id` dicts with cross-referenced IDs (`imdb_id`, `tmdb_id`, `tvdb_id`, `asin`, `isbn_10`, `isbn_13`, `musicbrainz_id`) to maximize indexer search match accuracy.
- **Internal Artwork Caching Only**: Return artwork URLs or store downloaded cover bytes exclusively inside Media Harvester's internal cache (`<data_dir>/cache/...`). **Never** write poster/cover files or `.nfo` files into user media directories.
- **Conditional Domain Registration**: Built-in domain metadata providers register via `MediaModule.get_builtin_plugins()` so they are loaded only when their domain is enabled.

---

### 3.4 Notification & Media Server Refresh Plugins (`NotificationPlugin`)

**Base class**: `media_harvester.core.plugins.contracts.NotificationPlugin`
**Entry-point group**: `media_harvester.plugins.notifications`

#### Declarative Class Metadata

Override these `ClassVar` attributes on your `NotificationPlugin` subclass to control default UI behavior and security enforcement:

| Class Variable | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `supported_triggers` | `tuple[NotificationTrigger, ...]` | All 9 triggers | Triggers this plugin can handle. |
| `default_triggers` | `tuple[NotificationTrigger, ...]` | `("on_import", "on_upgrade", "on_health_issue")` | Pre-selected triggers when creating a target in the UI. |
| `default_debounce_seconds` | `float` | `5.0` | Default burst-coalescing window (`0.0` for immediate webhooks/scripts; `5.0`+ for media server scans & chat embeds). |
| `supports_path_mapping` | `bool` | `False` | Set `True` for media servers & scripts that consume library file/folder paths so the UI exposes the Path Mapping editor. |
| `requires_admin` | `bool` | `False` | Set `True` for privileged host-level plugins (like local scripts) to restrict creation/editing strictly to `admin` users. |

All 9 canonical `NotificationTrigger` values:
`on_grab`, `on_import`, `on_upgrade`, `on_rename`, `on_delete`, `on_download_failed`, `on_manual_interaction_required`, `on_health_issue`, `on_health_restored`.

#### Required & Optional Methods

| Method | Required | Signature / Notes |
| :--- | :---: | :--- |
| `test_connection` | **Yes** | Verify endpoint reachability & auth (send a clear test ping/message for alerting channels, or perform a read-only `/library` probe for media servers). |
| `send` | **Yes** | `async def send(self, config, ctx, event_name: str, payload: dict[str, Any]) -> None` |
| `send_event` | Recommended | `async def send_event(self, config, ctx, event: NotificationEvent) -> dict[str, Any]` (receives the typed `NotificationEvent` envelope with `item_summary`, `release_summary`, `file_paths`, `folder_paths`, `coalesced_count`, `coalesced_titles`; default delegates to `send()`). |

#### Patterns by Notification Subtype

1. **Media Server Library Refresh Plugins** (e.g., Plex, Jellyfin/Emby, Navidrome, Audiobookshelf, Kavita, Komga):
   - Set `default_triggers = ("on_import", "on_upgrade", "on_rename", "on_delete")`, `supports_path_mapping = True`, `default_debounce_seconds = 5.0`.
   - Declare `capabilities={"read_only_scan": True, "targeted_path_refresh": True/False}`.
   - **Targeted Path Refresh**: Prefer surgical folder/section refresh endpoints over full-library scans whenever the server API supports it. Use `event.folder_paths` / `event.file_paths` (already translated through the target's `path_mappings` by `NotificationService`).
   - **Strictly Read-Only**: Only invoke official HTTP scan/refresh endpoints—never touch the server's database or write sidecar files.
2. **Alerting & Webhook Plugins** (e.g., Webhook, Discord, Ntfy, Gotify, SMTP):
   - Use header-based authentication (`Authorization`, `X-Gotify-Key`, `X-API-Key`) rather than URL query parameters so secrets never leak into reverse-proxy access logs.
   - Support coalesced bursts gracefully: inspect `event.coalesced_count` and `event.coalesced_titles` so importing a 12-episode season renders one crisp summary message instead of spamming 12 notifications.
   - For custom webhooks, consider supporting HMAC-SHA256 signing (`X-Harvester-Signature: sha256=<hex>`).
3. **Host-Execution / Script Plugins**:
   - Set `requires_admin = True`, require an explicit boot-time opt-in flag (`InstanceConfig`), and **always** execute via `asyncio.create_subprocess_exec(..., shell=False)` with strict timeouts and secret-scrubbed environment variables.

---

### 3.5 Task Queue Backend Plugins (`TaskQueueBackendPlugin`)

**Base class**: `media_harvester.core.plugins.contracts.TaskQueueBackendPlugin`
**Backend protocol**: `media_harvester.core.tasks.contracts.TaskQueueBackend`
**Entry-point group**: `media_harvester.plugins.task_queues`

Task queue backend plugins enable external brokers (e.g., built-in `redis`, or custom RabbitMQ / NATS / SQS adapters) for horizontal `web` + `worker` scaling.

#### Required Members

```python
class MyBrokerTaskQueuePlugin(TaskQueueBackendPlugin[MyBrokerConfig]):
    backend_name: ClassVar[str] = "my_broker"  # Matched by HARVESTER_TASK_QUEUE_BACKEND=my_broker
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="task_queues.my_broker",
        name="My Broker Task Queue",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="task_queues",
        author="Acme",
        description="Horizontal task queue backed by MyBroker.",
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = MyBrokerConfig

    def create_backend(
        self,
        config: MyBrokerConfig,
        app_config: InstanceConfig,
        db: DatabaseManager,
    ) -> TaskQueueBackend:
        return MyBrokerTaskQueueBackend(config=app_config, db=db, broker_config=config)

    async def test_connection(
        self, config: MyBrokerConfig, ctx: PluginContext
    ) -> ConnectionTestResult:
        # Ping broker and return ConnectionTestResult(ok=True/False, ...)
        ...
```

#### Type-Specific Requirements & Patterns

Your returned `TaskQueueBackend` must implement the full async `TaskQueueBackend` protocol (`startup`, `shutdown`, `health_check`, `register_task`, `list_tasks`, `enqueue`, `schedule_due_tasks`, `claim`, `heartbeat`, `ack`, `nack`, `cancel`, `reap_stale_leases`, `get_status`, `list_runs`, `prune_old_runs`) and uphold these guarantees:

- **Durable SQL Audit Visibility**: Delegate `ScheduledTask` and `TaskRun` persistence to `DatabaseTaskQueue` (or update the same SQL tables) so System Tasks UI, run history, singleton conflict detection (`SingletonTaskConflictError`), and retention pruning work identically across every backend.
- **Zero-Duplicate Atomic Claims**: Combine broker delivery with an atomic lease lock (e.g., Redis `SET NX EX`) **and** a SQL compare-and-swap (`UPDATE task_runs SET status='running' WHERE run_id=? AND status='queued'`) so two concurrent workers can never execute the same `run_id` twice.
- **Instance Namespace Isolation**: Prefix all broker queues, exchanges, and lease keys with `app_config.instance_id` (e.g., `harvester:<instance_id>:...`) so a single broker cluster can safely serve a multi-instance fleet.
- **Lease Renewal & Crash Recovery**: Implement `heartbeat(run_id, worker_id, lease_seconds)` and `reap_stale_leases(now)` so tasks held by crashed workers are marked `interrupted` and re-enqueued up to `max_attempts`.
- **Readiness Probe Integration**: `health_check()` is invoked by `/readyz`—return `HealthCheckOutcome(severity="error", ...)` on broker disconnect so Kubernetes/Docker marks the replica unready immediately.

**Built-in Reference**: `src/media_harvester/core/tasks/redis_queue.py`

---

### 3.6 Media Type Module Plugins (`MediaModulePlugin` & `MediaModule`)

**Base class**: `media_harvester.core.plugins.contracts.MediaModulePlugin`
**Module protocol**: `media_harvester.core.modules.contracts.MediaModule`
**Entry-point group**: `media_harvester.plugins.media_types`

Media modules power domain-specific libraries, metadata workflows, release parsing, and file organization:

- **`build_media_module(config) -> MediaModule`**: Returns an object satisfying `MediaModule`:
  - `descriptor: MediaModuleDescriptor` (`media_type`, `display_name`, `icon`, `accent_color`, `route_prefix`, `settings_scope`, `workspace_path`)
  - `build_router() -> APIRouter` (mounted strictly at `/api/v1/{media_type}` only when enabled)
  - `get_scheduled_tasks() -> Sequence[ScheduledTaskDefinition]`
  - `get_health_checks() -> Sequence[HealthCheck]`
  - `get_migrations_path() -> Path | None` (independent Alembic branch directory — never alters core tables)
  - `get_media_parser() -> MediaParser`:
    - `parse_release(title, *, categories=()) -> ParsedReleaseInfo` (deterministic quality tier, source, codec, resolution, edition, Proper/Repack parsing)
    - `matches_target(parsed, *, expected_title=None, expected_year=None, expected_external_ids=None) -> tuple[bool, str | None]`
  - `get_import_strategy() -> ImportStrategy`:
    - `classify_file(path, *, size_bytes, allowed_extensions, ignore_samples=True) -> FileClassification` (read-only classification of media files vs. samples, non-media junk, packed archives, or executables)
    - `build_naming_tokens(*, parsed, title, year=None, custom_formats=(), extra_tokens=None) -> dict[str, Any]`
- **Import Pipeline Domain Hooks (`ImportPipelineService`)**:
  - `register_import_context_resolver(media_type, resolver)` — resolves per-item root folders, read-only probed technical metadata (e.g., `ffprobe`, `mutagen`, `pypdf`), and optional companion files (`.srt`/`.ass` subtitles).
  - `register_post_import_listener(media_type, listener)` — updates domain library tables after `TrackedLibraryFile` and `MediaHistoryEvent` commit.
  - `register_post_rename_listener(media_type, listener)` — updates domain file paths after library-wide renames.
- **Strict Read-Only File Inspection**: `ImportStrategy` and context resolvers MUST never modify media file bytes, rewrite embedded tags, or create sidecar metadata/artwork files.

---

### 3.7 API Compatibility Shim Plugins (`ApiCompatPlugin`)

**Base class**: `media_harvester.core.plugins.contracts.ApiCompatPlugin`
**Entry-point group**: `media_harvester.plugins.api_compat`

For optional third-party integrations requiring legacy endpoint shapes (e.g., external dashboards or companion mobile apps):

- Declare `prefix: ClassVar[str]` (MUST mount outside `/api/v1`, e.g., `"/compat/v3"`).
- Implement `build_router(self, config: TConfig) -> APIRouter` and `test_connection(self, config, ctx) -> ConnectionTestResult`.
- Respect Media Harvester authentication dependencies (`X-Api-Key` / session RBAC) and never expose raw secrets or disabled-domain resources.

---

## 4. Packaging, Installation & Drop-In Loading

### Option A: Distributable Python Package (Recommended)

Declare your plugin class under the matching `media_harvester.plugins.<category>` entry-point group in `pyproject.toml`:

```toml
[build-system]
requires = ["hatchling>=1.25"]
build-backend = "hatchling.build"

[project]
name = "media-harvester-plugin-transmission"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["media-harvester>=0.1.0"]

[project.entry-points."media_harvester.plugins.download_clients"]
transmission = "harvester_transmission.plugin:TransmissionClientPlugin"
```

Install into the same Python environment as Media Harvester (`pip install .` or `uv pip install .`) and restart Media Harvester.

### Option B: Local Drop-In Directory (Rapid Prototyping & Homelab Scripts)

Drop a `.py` file or package directory (`my_plugin/__init__.py`) into `<data_dir>/plugins/` (or set `HARVESTER_PLUGINS_DIR=/plugins`). Export your plugin classes using one of three supported conventions (checked in order):

1. `def register_plugins() -> list[type[BasePlugin[Any]]]: return [MyPlugin]`
2. `PLUGIN_CLASSES = [MyPlugin]`
3. Any non-abstract `BasePlugin` subclass defined directly inside the module (auto-discovered).

Files/directories starting with `_` or `.` are ignored. Restart Media Harvester and verify discovery via:

```bash
curl -H "X-Api-Key: $HARVESTER_API_KEY" http://localhost:8989/api/v1/plugins/catalog
```

Any load, version, or collision error appears under `load_status` and `load_error` without disrupting the rest of the application.

---

## 5. Testing & Contract Compliance Verification

Media Harvester ships a reusable async compliance test harness (`media_harvester.core.plugins.testing.assert_plugin_contract_compliance`) that verifies:

1. Immutable `PluginMetadata` and `api_version == PLUGIN_API_VERSION`.
2. Registry discovery and `extract_plugin_schema()` JSON Schema + `UiFieldHint` extraction.
3. Invalid configuration rejection with structured per-field errors (`PluginConfigValidationError`).
4. Instance persistence, Fernet encryption, `SECRET_MASK` write-only API masking, and partial-update secret preservation.
5. Both **draft** (`test_draft`) and **saved** (`test_saved_instance`) `test_connection` calls.
6. `PluginExecutionGuard` timeout cancellation (`PLUGIN_TIMEOUT`), circuit-breaker opening (`PluginCircuitOpenError`), manual reset, and `PluginRateLimitError` backoff persistence.
7. Category-specific contract checks (for `IndexerPlugin`: protocol, capabilities, search, RSS, and optional `verify_indexer_payload=True`; for `DownloadClientPlugin`: protocol, categories, queue, history, and optional `verify_download_submission=True`).

### Complete `pytest` Example

```python
from pathlib import Path
import httpx
import pytest
from media_harvester.core.plugins.contracts import ReleasePayload
from media_harvester.core.plugins.testing import assert_plugin_contract_compliance
from my_pkg.plugin import MyDownloadClientPlugin


@pytest.mark.asyncio
async def test_my_download_client_contract_compliance(tmp_path: Path) -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/version"):
            return httpx.Response(200, json={"version": "4.6.0"})
        if request.url.path.endswith("/add"):
            return httpx.Response(200, json={"id": "job-123"})
        if request.url.path.endswith("/queue"):
            return httpx.Response(200, json={"items": []})
        return httpx.Response(404)

    await assert_plugin_contract_compliance(
        MyDownloadClientPlugin,
        valid_settings={
            "base_url": "https://client.example.com",
            "api_key": "super-secret-token",
        },
        invalid_settings={
            "base_url": "not-a-valid-url",
        },
        tmp_path=tmp_path,
        mock_transport=httpx.MockTransport(_handler),
        verify_download_submission=True,
        sample_download_payload=ReleasePayload(
            kind="magnet_uri",
            magnet_uri="magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
        ),
    )
```

Also write targeted unit tests for your plugin's edge cases:
- Upstream HTTP `401` / `403` / `429` (with `Retry-After`) / `500` handling.
- Session/CSRF token expiration and transparent re-authentication.
- Secret redaction (assert your secret never appears in logs, error messages, or `ConnectionTestResult`).
- For Download Clients: seeding-safe `seeding_complete` transitions and category isolation.
- For Indexers: malformed XML/HTML login pages rejected by `fetch_and_validate_descriptor`.

---

## 6. Pre-Release Developer Checklist

- [ ] `metadata.plugin_id` is namespaced, lowercase, and matches `^[a-z0-9][a-z0-9._-]{1,63}$`.
- [ ] `metadata.api_version == PLUGIN_API_VERSION` (`1`) and `metadata.category` matches both base class and entry-point group.
- [ ] `config_schema` subclasses `PluginConfigSchema` (or `BaseIndexerConfig` / `BaseDownloadClientConfig`), uses `SecretStr` for all credentials, and provides clean `x-ui` ordering/placeholders/help text.
- [ ] All network calls use `ctx.http_client` (zero blocking I/O on the event loop).
- [ ] `test_connection` is fast, read-only, works on unsaved drafts, and never leaks secrets.
- [ ] Passes `assert_plugin_contract_compliance(...)`, `ruff check`, and `mypy --strict`.
- [ ] Respects all platform invariants: strict download delegation, strictly read-only media/server access, zero sidecar/tag writes, and zero disabled-domain footprint.
- [ ] Accompanied by a dedicated plugin README documenting every configuration field, default, secret requirement, and `shared-infra.yaml` example (see [`docs/plugins/README.md`](plugins/README.md) for templates).

---

[← Back to Plugin Catalog](plugins/README.md) · [← Back to Main README](../README.md)
