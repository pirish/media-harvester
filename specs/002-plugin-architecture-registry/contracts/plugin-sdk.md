# Plugin Developer SDK & Python Contracts

**Feature**: `002-plugin-architecture-registry`  
**Host Plugin API Version**: `PLUGIN_API_VERSION = 1`

---

## 1. Entry-Point Groups (`pyproject.toml`)

Third-party Python packages register plugin classes under standard `importlib.metadata` entry-point groups:

| Category | Entry-Point Group | Base Contract |
|----------|-------------------|---------------|
| Indexers | `media_harvester.plugins.indexers` | `IndexerPlugin` |
| Download Clients | `media_harvester.plugins.download_clients` | `DownloadClientPlugin` |
| Metadata Providers | `media_harvester.plugins.metadata` | `MetadataProviderPlugin` |
| Notifications & Scan Hooks | `media_harvester.plugins.notifications` | `NotificationPlugin` |
| Media Type Modules | `media_harvester.plugins.media_types` | `MediaModulePlugin` |
| Task Queue Backends | `media_harvester.plugins.task_queues` | `TaskQueueBackendPlugin` |
| API Compatibility Shims | `media_harvester.plugins.api_compat` | `ApiCompatPlugin` |

Local drop-in plugins placed in `<data_dir>/plugins/*.py` (or `<data_dir>/plugins/<pkg>/__init__.py`) expose either `PLUGIN_CLASSES: list[type[BasePlugin]]` or `def register_plugins() -> Sequence[type[BasePlugin]]`.

---

## 2. Base Contract & Context (`media_harvester.core.plugins.contracts`)

```python
PLUGIN_API_VERSION = 1

class PluginContext(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)
    instance_id: str
    plugin_id: str
    http_client: httpx.AsyncClient
    logger: BoundLogger

class BasePlugin(ABC, Generic[TConfig]):
    metadata: ClassVar[PluginMetadata]
    config_schema: ClassVar[type[TConfig]]

    @abstractmethod
    async def test_connection(
        self, config: TConfig, ctx: PluginContext
    ) -> ConnectionTestResult: ...
```

### Category Method Signatures

- **`IndexerPlugin`**:
  - `async def search(self, config, ctx, query: IndexerSearchQuery) -> list[IndexerRelease]`
  - `async def rss_sync(self, config, ctx, categories: Sequence[str] = ()) -> list[IndexerRelease]`
- **`DownloadClientPlugin`** *(strictly delegation-only — zero embedded BitTorrent/NNTP transfers)*:
  - `async def submit_grab(self, config, ctx, request: DownloadSubmitRequest) -> DownloadSubmissionResult`
  - `async def list_queue(self, config, ctx, category: str | None = None) -> list[DownloadQueueItem]`
  - `async def remove_item(self, config, ctx, external_id: str, *, delete_files: bool = False) -> bool`
- **`MetadataProviderPlugin`**:
  - `async def search(self, config, ctx, query: str, media_type: MediaType) -> list[MetadataSearchResult]`
  - `async def get_by_id(self, config, ctx, external_id: str, media_type: MediaType) -> dict[str, Any] | None`
- **`NotificationPlugin`**:
  - `async def send(self, config, ctx, event_name: str, payload: dict[str, Any]) -> None`
- **`MediaModulePlugin`**:
  - `def build_media_module(self, config) -> MediaModule`
- **`TaskQueueBackendPlugin`**:
  - `def create_backend(self, config, app_config: InstanceConfig, db: DatabaseManager) -> TaskQueueBackend`
- **`ApiCompatPlugin`**:
  - `prefix: ClassVar[str]`
  - `def build_router(self, config) -> APIRouter`

---

## 3. Declarative UI Hints (`x-ui` in Pydantic v2 `Field`)

```python
class SampleIndexerConfig(PluginConfigSchema):
    base_url: AnyHttpUrl = Field(
        title="Indexer URL",
        description="Base URL of the tracker or indexer API.",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "https://indexer.example.com"}},
    )
    api_key: SecretStr = Field(
        title="API Key",
        description="Write-only credential stored encrypted when HARVESTER_SECRET_KEY is set.",
        json_schema_extra={"x-ui": {"order": 2, "secret": True}},
    )
    use_custom_timeout: bool = Field(default=False, json_schema_extra={"x-ui": {"order": 3}})
    timeout_seconds: int = Field(
        default=15,
        ge=1,
        le=120,
        json_schema_extra={
            "x-ui": {
                "order": 4,
                "visible_when": {"field": "use_custom_timeout", "equals": True},
            }
        },
    )
```

---

## 4. Shared Contract Compliance Suite (`media_harvester.core.plugins.testing`)

Reusable async helper `assert_plugin_contract_compliance(plugin_cls, valid_settings, invalid_settings, mock_transport=...)` validates:
1. Immutable `PluginMetadata` & `api_version == PLUGIN_API_VERSION`.
2. `ConfigSchema` JSON Schema + `UiFieldHint` extraction & secret field identification.
3. Invalid settings produce structured per-field errors.
4. Secret masking & partial-update preservation across save/read/update/draft-test.
5. `test_connection()` pass/fail handling under `PluginExecutionGuard`.
6. Timeout cancellation, unhandled exception isolation, `429 Retry-After` throttling, and circuit breaker `closed -> open -> half_open -> closed` transitions.
