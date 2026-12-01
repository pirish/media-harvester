# Python Interface Contract: `DownloadClientPlugin` & Orchestration Seams

**Feature**: `004-download-client-orchestration` | **Plugin API Version**: `1`

---

## 1. Public `DownloadClientPlugin` Contract (`media_harvester.core.plugins.contracts`)

All built-in clients (`qbittorrent`, `sabnzbd`) and third-party clients (e.g., Transmission, Deluge, NZBGet) implement the same delegation-only `DownloadClientPlugin[TConfig]` contract (Constitution Principles I & V):

```python
DownloadProtocol = Literal["torrent", "usenet"]
DownloadPriority = Literal["low", "normal", "high", "force"]

class DownloadClientCapabilities(BaseModel):
    supports_categories: bool = True
    supports_tags: bool = False
    supports_priority: bool = False
    supports_paused_start: bool = True
    supports_seed_limits: bool = False
    supports_remove_with_data: bool = True
    supports_history: bool = False

class DownloadClientPlugin(BasePlugin[TConfig], ABC):
    protocol: ClassVar[DownloadProtocol] = "torrent"
    client_capabilities: ClassVar[DownloadClientCapabilities] = DownloadClientCapabilities()

    async def get_categories(self, config: TConfig, ctx: PluginContext) -> list[str]: ...
    async def add_download(
        self,
        config: TConfig,
        ctx: PluginContext,
        payload: ReleasePayload,
        options: DownloadOptions,
    ) -> DownloadSubmissionResult: ...
    async def get_queue(
        self,
        config: TConfig,
        ctx: PluginContext,
        categories: Sequence[str] = (),
    ) -> list[DownloadQueueItem]: ...
    async def get_history(
        self,
        config: TConfig,
        ctx: PluginContext,
        categories: Sequence[str] = (),
    ) -> list[DownloadHistoryItem]: ...
    async def remove_download(
        self,
        config: TConfig,
        ctx: PluginContext,
        external_id: str,
        *,
        delete_files: bool = False,
    ) -> bool: ...
```

### Host-Boundary Invariants (Enforced by `DownloadOrchestrationService`)
1. Every external client call executes inside `PluginExecutionGuard.execute(...)` (timeouts, rate limits, DB-backed circuit breakers) with automatic failover to the next healthy client matching `(protocol, media_type)` in priority ascending order.
2. Media Harvester NEVER transfers BitTorrent or NNTP media payloads directly—only validated Feature `003` `ReleasePayload` descriptors are delegated to external clients.
3. Optional options (`tags`, `priority`, `ratio_limit`, `seeding_time_limit_minutes`) are applied gracefully based on `client_capabilities` so third-party plugins without seed limits or tags work without errors.

---

## 2. Downstream Seams for Feature `005` (Decision Engine & Import Pipeline)

- **Completion Handoff Event**: `EventBus.publish("download.completed", {...}, media_type=media_type)` + in-process async listener registration `DownloadOrchestrationService.register_completion_listener(callback)`.
- **Import State Transitions**:
  - `DownloadOrchestrationService.mark_importing(download_id)` (`completed_pending_import` → `importing`)
  - `DownloadOrchestrationService.mark_imported(download_id)` (`importing` / `completed_pending_import` → `imported`, triggering immediate opt-in removal for Usenet or deferring Torrent removal until `seeding_complete == True`).
- **Fallback Search Event**: `EventBus.publish("download.fallback_search_requested", {...}, media_type=media_type)` + `register_fallback_search_listener(callback)` emitted when a failed download is automatically or manually blocklisted with replacement search enabled.

---

## 3. Built-In & Reference Download Client Plugin IDs

| `plugin_id` | Source | Protocol | Purpose |
|---|---|---|---|
| `qbittorrent` | `builtin` | `torrent` | Built-in qBittorrent WebUI API v2 client with SID cookie re-auth, seed limits, duplicate hash attach & seeding-safe removal |
| `sabnzbd` | `builtin` | `usenet` | Built-in SABnzbd REST API client with version/category validation, priority mapping, queue+history polling & failure extraction |
| `custom-transmission-client` | `examples/plugins/custom_transmission_client.py` | `torrent` | Documented third-party capability-aware `DownloadClientPlugin` reference (`FR-010`) |
