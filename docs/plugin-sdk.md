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

See complete `< 100`-line reference implementations:
- [examples/plugins/sample_indexer.py](../examples/plugins/sample_indexer.py)
- [examples/plugins/sample_download_client.py](../examples/plugins/sample_download_client.py)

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
