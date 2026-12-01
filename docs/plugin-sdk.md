# Media Harvester Plugin Developer SDK

Media Harvester loads both built-in integrations and community plugins through the same versioned Python contract (`PLUGIN_API_VERSION = 1`).

## 1. Extension Categories & Entry-Point Groups

Publish a plugin package by declaring an entry point in `pyproject.toml`:

```toml
[project.entry-points."media_harvester.plugins.indexers"]
my-indexer = "my_pkg.plugin:MyIndexerPlugin"
```

| Category | Entry-Point Group | Base Class |
|---|---|---|
| Indexers | `media_harvester.plugins.indexers` | `IndexerPlugin` |
| Download Clients *(delegation-only)* | `media_harvester.plugins.download_clients` | `DownloadClientPlugin` |
| Metadata Providers | `media_harvester.plugins.metadata` | `MetadataProviderPlugin` |
| Notifications & Scan Hooks | `media_harvester.plugins.notifications` | `NotificationPlugin` |
| Media Type Modules | `media_harvester.plugins.media_types` | `MediaModulePlugin` |
| Task Queue Backends | `media_harvester.plugins.task_queues` | `TaskQueueBackendPlugin` |
| API Compatibility Shims | `media_harvester.plugins.api_compat` | `ApiCompatPlugin` |

### Local Drop-In Directory

Alternatively, drop a `.py` file (or package directory) exporting `PLUGIN_CLASSES = [MyPlugin]` or `def register_plugins(): ...` into `<data_dir>/plugins/` (or `HARVESTER_PLUGINS_DIR`) and restart Media Harvester. Discovery runs strictly at startup (`builtin > package > local`).

## 2. Writing a Plugin & Declarative UI Schema

Subclass `PluginConfigSchema` (Pydantic v2) and attach optional `x-ui` display hints so the web UI renders forms automatically with zero frontend code:

- `order`: integer display order
- `secret: true` (or `SecretStr` type): write-only masked field encrypted at rest when `HARVESTER_SECRET_KEY` is configured and preserved across partial updates
- `placeholder`, `help_text`: inline form guidance
- `visible_when: {"field": "<key>", "equals": <value>}`: conditional field visibility

See complete reference implementations:
- [examples/plugins/sample_indexer.py](../examples/plugins/sample_indexer.py) (`< 100`-line minimal indexer)
- [examples/plugins/custom_site_indexer.py](../examples/plugins/custom_site_indexer.py) (custom authenticated website indexer with `.torrent` descriptor fetching)
- [examples/plugins/sample_download_client.py](../examples/plugins/sample_download_client.py)

## 2.1 Indexer Plugins (`IndexerPlugin` & `BaseIndexerConfig`)

Built-in indexers (`torznab`, `newznab`) and custom website indexers share the same `IndexerPlugin` contract and `BaseIndexerConfig` schema:

- **Operational Fields via `BaseIndexerConfig`**: Inheriting `BaseIndexerConfig` automatically exposes `enable_rss`, `enable_automatic_search`, `enable_interactive_search`, isolated per-media category mappings (`categories_movies`, `categories_audiobooks`, `categories_tv`, `categories_music`, `categories_books`), seeding rules (`minimum_seeders`, `seed_ratio`, `seed_time_minutes`), Usenet `retention_days`, and daily quota caps (`max_daily_queries`, `max_daily_grabs`) in `DynamicPluginForm` without custom UI code.
- **Required & Optional Methods**:
  - `protocol: ClassVar[Literal["torrent", "usenet"]]` (or override `get_protocol(config)`)
  - `get_capabilities(config, ctx) -> IndexerCapabilities`
  - `test_connection(config, ctx) -> ConnectionTestResult`
  - `search(config, ctx, query: SearchQuery, *, capabilities=None) -> list[ReleaseCandidate]`
  - `fetch_rss(config, ctx, query: RssQuery) -> list[ReleaseCandidate]`
  - `fetch_release_payload(config, ctx, candidate: ReleaseCandidate, *, max_descriptor_bytes=10_485_760) -> ReleasePayload`
- **Strict Descriptor Safety (Constitution Principle I)**: Use `fetch_and_validate_descriptor(...)` from `media_harvester.core.indexers` to download ONLY small, validated `.torrent` files (bencode + v1/v2 `info_hash`), `magnet:` URIs (including automatic `3xx → magnet:` redirects), or `defusedxml`-validated `.nzb` files within the configurable size cap (default 10 MB). The host runtime re-validates every `ReleasePayload` at the boundary and rejects HTML login pages, corrupt payloads, or oversized responses.

## 3. Shared HTTP Client & Fault Isolation

Every method receives `ctx: PluginContext` containing `ctx.http_client` (an `httpx.AsyncClient` pre-configured with operator proxy settings, TLS verification, custom `User-Agent`, timeout, and automatic HTTP `429 Retry-After` translation) and a secret-redacting `ctx.logger`.

Runtime calls are automatically wrapped in `PluginExecutionGuard` (timeout cancellation, per-instance token bucket + persisted `429 Retry-After` backoff, and DB-persisted `closed -> open -> half_open` circuit breakers).

## 4. Contract Compliance Verification

Validate any custom or built-in plugin with the shared compliance harness:

```python
from media_harvester.core.plugins.testing import assert_plugin_contract_compliance

await assert_plugin_contract_compliance(
    MyIndexerPlugin,
    valid_settings={"base_url": "https://indexer.example.com", "api_key": "secret"},
    invalid_settings={"base_url": "not-a-url"},
    tmp_path=tmp_path,
    mock_transport=mock_transport,
)
```
