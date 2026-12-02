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
- [examples/plugins/sample_download_client.py](../examples/plugins/sample_download_client.py) (`< 100`-line minimal download client)
- [examples/plugins/custom_transmission_client.py](../examples/plugins/custom_transmission_client.py) (Transmission JSON-RPC drop-in download client with CSRF handshake and capability degradation)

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

## 2.2 Download Client Plugins (`DownloadClientPlugin` & `BaseDownloadClientConfig`)

Built-in download clients (`qbittorrent`, `sabnzbd`) and third-party community download clients share the same `DownloadClientPlugin` contract and `BaseDownloadClientConfig` schema:

- **Strict Delegation Only (Constitution Principle I)**: Download client plugins submit validated `.torrent`, `magnet:`, or `.nzb` payloads to an external download daemon and poll its queue/history over HTTP(S). Plugins MUST NOT implement BitTorrent, DHT, or NNTP media-file downloading inside Media Harvester.
- **Operational Fields via `BaseDownloadClientConfig`**: Inheriting `BaseDownloadClientConfig` automatically exposes `default_priority`, `add_paused`, per-media category fields (`category_movies`, `category_audiobooks`, `category_tv`, `category_music`, `category_books`), and explicit opt-in cleanup flags (`remove_completed=False`, `remove_failed=False`, `remove_data=True`) in `DynamicPluginForm` with zero frontend code.
- **Capability Declaration (`client_capabilities`)**: Declare a `ClassVar[DownloadClientCapabilities]` specifying `supports_categories`, `supports_tags`, `supports_priority`, `supports_paused_start`, `supports_seed_limits`, `supports_remove_with_data`, and `supports_history`. Core automatically omits unsupported parameters (such as seed ratio/time limits on clients where `supports_seed_limits=False`) without failing grabs.
- **Required Methods**:
  - `protocol: ClassVar[Literal["torrent", "usenet"]]` (or override `get_protocol(config)`)
  - `test_connection(config, ctx) -> ConnectionTestResult`
  - `get_categories(config, ctx) -> list[str]`
  - `add_download(config, ctx, payload: ReleasePayload, options: DownloadOptions) -> DownloadSubmissionResult`
  - `get_queue(config, ctx, categories: Sequence[str] = ()) -> list[DownloadQueueItem]`
  - `get_history(config, ctx, categories: Sequence[str] = ()) -> list[DownloadHistoryItem]`
  - `remove_download(config, ctx, external_id: str, *, delete_files: bool = False) -> bool`
- **Seeding-Safe Opt-In Cleanup (Principle VI)**: Media Harvester never removes completed or failed jobs from external clients unless the operator explicitly opts in (`remove_completed=True` / `remove_failed=True`). For BitTorrent clients, plugins MUST populate `DownloadQueueItem.seeding_complete = True` ONLY when the external client confirms seeding goals are satisfied (e.g., qBittorrent `pausedUP`/`stoppedUP`); core never deletes a seeding torrent early.

## 2.3 Media Domain Extension Hooks (`MediaParser` & `ImportStrategy`)

Dedicated media modules (`006` Movies, `007` Audiobooks, `008` TV, `009` Music, `010` Books) plug domain-specific intelligence into the shared Decision Engine and Safe File Import Pipeline by overriding two hooks on `MediaModule`:

- **`get_media_parser() -> MediaParser`**:
  - `parse_release(title, *, categories=()) -> ParsedReleaseInfo`: Deterministically parses quality tier, codec/source/resolution/edition/release-group traits, Proper/Repack flags, and domain metadata tokens.
  - `matches_target(parsed, *, expected_title=None, expected_year=None, expected_external_ids=None) -> tuple[bool, str | None]`: Verifies whether a candidate release matches the target media item.
- **`get_import_strategy() -> ImportStrategy`**:
  - `classify_file(path, *, size_bytes, allowed_extensions, ignore_samples=True) -> FileClassification`: Inspects files **read-only** to classify media files vs sample clips, non-media junk, packed archives (triggering `manual_import_required`), and suspicious executables.
  - `build_naming_tokens(*, parsed, title, year=None, custom_formats=(), extra_tokens=None) -> dict[str, Any]`: Produces the flat token dictionary consumed by `NamingTemplateEngine`.
- **Strict File-Organization Boundary (Constitution Principle II)**: `ImportStrategy` implementations MUST remain strictly read-only on media bytes and MUST NEVER generate sidecar metadata files (`.nfo`, `metadata.opf`, `metadata.json`, artwork exports) or rewrite embedded audio/ebook tags.

### 2.4 Built-In Metadata Providers & Domain Import Pipeline Hooks (`006`+)

- **Conditional Built-In Domain Plugins**: Domain-specific built-in plugins (such as `core.metadata.tmdb` — `TmdbMetadataProviderPlugin` in `media_harvester.media.movies.tmdb`) are exposed via `MediaModule.get_builtin_plugins()` ONLY when their owning media domain is enabled in `HARVESTER_ENABLED_MEDIA_TYPES` (Constitution Principle III). They dogfood the public `MetadataProviderPlugin` contract with `SecretStr` masked credentials and `PluginExecutionGuard` fault isolation.
- **Import Pipeline Domain Hooks (`ImportPipelineService`)**:
  - `register_import_context_resolver(media_type, resolver)`: Resolves per-item multi-root-folder destinations, canonical title/year/IDs, read-only probed technical tokens (e.g., `ffprobe` MediaInfo), and optional companion files (`CompanionFileSpec`, such as `.srt`/`.ass` subtitles) prior to transfer through `SafeFileTransferEngine`.
  - `register_post_import_listener(media_type, listener)`: Updates domain file tables and entity statuses (`downloaded` / `upgraded`) after `TrackedLibraryFile` and `MediaHistoryEvent` commit.
  - `register_post_rename_listener(media_type, listener)`: Keeps domain file tables synchronized when domain-wide Library Rename moves tracked library files.

## 3. Shared HTTP Client & Fault Isolation

Every method receives `ctx: PluginContext` containing `ctx.http_client` (an `httpx.AsyncClient` pre-configured with operator proxy settings, TLS verification, custom `User-Agent`, timeout, and automatic HTTP `429 Retry-After` translation) and a secret-redacting `ctx.logger`.

Runtime calls are automatically wrapped in `PluginExecutionGuard` (timeout cancellation, per-instance token bucket + persisted `429 Retry-After` backoff, and DB-persisted `closed -> open -> half_open` circuit breakers).

## 4. Contract Compliance Verification

Validate any custom or built-in plugin with the shared compliance harness:

```python
from media_harvester.core.plugins.testing import assert_plugin_contract_compliance

await assert_plugin_contract_compliance(
    MyPlugin,
    valid_settings={"url": "https://client.example.com", "api_key": "secret"},
    invalid_settings={"url": "not-a-url"},
    tmp_path=tmp_path,
    mock_transport=mock_transport,
    verify_download_submission=True,  # For DownloadClientPlugin subclasses
)
```
