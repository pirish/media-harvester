# Python Interface Contract: `IndexerPlugin` & Orchestration Seams

**Feature**: `003-indexer-framework` | **Plugin API Version**: `1`

---

## 1. Public `IndexerPlugin` Contract (`media_harvester.core.plugins.contracts`)

All built-in indexers (`torznab`, `newznab`) and third-party/custom website indexers implement the exact same `IndexerPlugin[TConfig]` contract:

```python
IndexerProtocol = Literal["torrent", "usenet"]

class IndexerPlugin(BasePlugin[TConfig], ABC):
    protocol: ClassVar[IndexerProtocol] = "torrent"

    def get_protocol(self, config: TConfig) -> IndexerProtocol:
        """Return effective protocol for this instance (override for dual-protocol plugins)."""
        return self.protocol

    async def get_capabilities(
        self,
        config: TConfig,
        ctx: PluginContext,
    ) -> IndexerCapabilities:
        """Discover search modes, supported params, pagination limits, and categories."""

    @abstractmethod
    async def search(
        self,
        config: TConfig,
        ctx: PluginContext,
        query: SearchQuery,
        *,
        capabilities: IndexerCapabilities | None = None,
    ) -> list[ReleaseCandidate]: ...

    @abstractmethod
    async def fetch_rss(
        self,
        config: TConfig,
        ctx: PluginContext,
        query: RssQuery,
    ) -> list[ReleaseCandidate]: ...

    async def fetch_release_payload(
        self,
        config: TConfig,
        ctx: PluginContext,
        candidate: ReleaseCandidate,
        *,
        max_descriptor_bytes: int = 10_485_760,
    ) -> ReleasePayload:
        """Retrieve & validate ONLY a size-capped .torrent, magnet:, or .nzb descriptor."""
```

### Host-Boundary Invariants (Enforced by `IndexerOrchestrationService`)
1. Every `get_capabilities`, `search`, `fetch_rss`, and `fetch_release_payload` call executes inside `PluginExecutionGuard.execute(...)` with per-instance timeout, rate-limit backoff, and DB-backed circuit breaking.
2. Every `ReleasePayload` returned by `fetch_release_payload` (including custom site overrides) is re-validated at the host boundary:
   - `torrent_bytes`: `<= max_descriptor_bytes`, valid bencode dict with `info`, non-empty `info_hash`.
   - `nzb_bytes`: `<= max_descriptor_bytes`, `defusedxml`-safe `<nzb>` root containing valid `<file>` entries.
   - `magnet_uri`: valid `magnet:?` syntax with `xt=urn:btih:` or `xt=urn:btmh:`.
   - `remote_url`: `http://` or `https://` scheme; built-in `torznab`/`newznab` never emit `remote_url` (Clarification Q2).
3. All exceptions and logged payloads pass through `redact_string(...)` so indexer API keys, cookies, and auth tokens never leak.

---

## 2. Internal Downstream Seams (Features `004` & `005`)

### 2.1 Feature `004` (Download Client Orchestration) Grab Handoff
`IndexerOrchestrationService.fetch_release_payload(instance_id, candidate) -> ReleasePayload`:
- Enforces `max_daily_grabs` quota (auto-resetting at UTC midnight; incrementing `grabs_today` on success).
- Runs plugin `fetch_release_payload` under `PluginExecutionGuard` + host-boundary descriptor validation.
- Returns validated `ReleasePayload` ready to hand to `DownloadClientPlugin.submit_grab(...)`.

### 2.2 Feature `005` (Decision Engine) RSS Discovery Seam
- **EventBus event**: `indexer.rss.discovered` (scoped with `media_type=<media_type>`) carrying:
  ```json
  {
    "media_type": "movies",
    "indexer_id": "<instance_id>",
    "indexer_name": "Prowlarr Movies",
    "candidate_count": 12,
    "candidates": ["<ReleaseCandidate JSON items>"]
  }
  ```
- **In-process async hook**: `IndexerRssSyncService.register_listener(callback: Callable[[MediaType, list[ReleaseCandidate]], Awaitable[None]])` so Feature `005`'s Decision Engine can subscribe directly without polling the event bus.

---

## 3. Built-In & Reference Plugin IDs

| `plugin_id` | Source | Protocol | Purpose |
|---|---|---|---|
| `torznab` | `builtin` | `torrent` | Built-in Torznab XML indexer (Prowlarr/Jackett/tracker compatible) |
| `newznab` | `builtin` | `usenet` | Built-in Newznab XML indexer (NZBgeek/DrunkenSlug/etc. compatible) |
| `custom-site-indexer` | `examples/plugins/custom_site_indexer.py` | `torrent` | Documented reference custom website indexer with cookie/token session auth & authenticated `.torrent` descriptor fetch (`FR-010`) |
