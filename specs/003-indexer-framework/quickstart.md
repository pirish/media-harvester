# Quickstart Validation Guide: Feature 003 (Indexer Framework)

**Feature**: `003-indexer-framework` | **Contracts**: [openapi-indexers.yaml](contracts/openapi-indexers.yaml), [indexer-plugin-contract.md](contracts/indexer-plugin-contract.md) | **Schema**: [data-model.md](data-model.md)

---

## 1. Prerequisites & Setup

```bash
# Sync Python dependencies (includes defusedxml)
uv sync --extra dev

# Install frontend dependencies and verify build
cd frontend && npm ci && npm run build && cd ..
```

---

## 2. Automated Verification Gate

Run the full quality gate covering unit tests (bencode, descriptor validation, Nab XML parsing, quota/cache logic), plugin contract tests (Torznab, Newznab, and reference custom site plugin against recorded fixtures spanning all 5 media domains), integration tests (concurrent fan-out latency `< slowest + 150ms`, RSS Sync cursor pagination, disabled-media isolation, RBAC, SQLite + optional PostgreSQL migrations), and frontend tests:

```bash
# Backend static analysis & strict typing
uv run ruff check src tests examples
uv run mypy src tests examples

# Backend unit, contract & integration suites
uv run pytest -q

# Optional PostgreSQL migration & persistence validation
# HARVESTER_TEST_POSTGRES_URL=postgresql+asyncpg://... uv run pytest -m postgres -q

# Frontend strict TypeScript, Vitest & production bundle
cd frontend
npx tsc --noEmit
npm test
npm run build
cd ..
```

**Expected outcomes**:
- `ruff` and `mypy --strict`: 0 errors.
- `pytest`: 100% passing with 0 warnings; contract fixtures verify Movies, Audiobooks, TV, Music, and Books across Torznab (including Prowlarr/Jackett output), Newznab, and `examples/plugins/custom_site_indexer.py`.
- `SC-002` benchmark test confirms 10-indexer concurrent search overhead `< 150ms` above slowest healthy indexer while isolating slow/failing indexers.
- `SC-003` security suite confirms 100% rejection of HTML login pages, corrupt bytes, XXE/entity-expansion payloads, and `>10 MB` streams, plus seamless `302 → magnet:` conversion.
- `SC-004` RSS Sync suite confirms 1-page initial sync, multi-page catch-up stopping at `last_seen_guid` with `0` duplicate emissions, and `0` RSS Sync tasks registered for disabled media types.

---

## 3. Live End-to-End Smoke Scenarios

Boot an isolated instance enabling `movies` and `audiobooks` (keeping `tv`, `music`, `books` disabled):

```bash
HARVESTER_ENABLED_MEDIA_TYPES="movies,audiobooks" \
HARVESTER_AUTH_MODE="none" \
HARVESTER_DATA_DIR="/tmp/mh-003-smoke" \
uv run media-harvester serve --port 8989
```

### Scenario A — Verify Built-In Indexers & Declarative Schema (US1)
```bash
# Confirm built-in torznab and newznab appear under category=indexers
curl -s "http://127.0.0.1:8989/api/v1/plugins?category=indexers" | jq '.[].plugin_id'
# Expected: "newznab", "torznab"

# Inspect dynamic schema hints rendered by DynamicPluginForm.tsx
curl -s "http://127.0.0.1:8989/api/v1/plugins/torznab/schema" | jq '.ui_fields[].key'
```

### Scenario B — Create Indexer, Refresh Capabilities & Inspect Quota/Sync State (US1)
1. Open `http://127.0.0.1:8989/plugins` in a browser (or `POST /api/v1/plugins/instances` with `plugin_id="torznab"` and your Prowlarr/Jackett or mock endpoint URL + API key).
2. Click **Test Connection** or call `POST /api/v1/indexers/{instance_id}/refresh-capabilities`.
3. Verify `GET /api/v1/indexers` returns cached `capabilities` (supported search modes, params, category tree), `quota` (`queries_today`, `grabs_today`, UTC midnight `quota_reset_at`), and `sync_states`.

### Scenario C — Media-Scoped Concurrent Search & Domain Isolation (US2)
```bash
# Enabled domain: returns normalized Torrent & Usenet candidates + any per-indexer warnings
curl -s -X POST "http://127.0.0.1:8989/api/v1/movies/search" \
  -H "Content-Type: application/json" \
  -d '{"mode":"interactive","query_text":"The Matrix","external_ids":{"imdb":"tt0133093"},"year":1999}' | jq

# Disabled domain: strictly returns 404 Not Found (Constitution Principle III)
curl -i -s -X POST "http://127.0.0.1:8989/api/v1/tv/search" \
  -H "Content-Type: application/json" \
  -d '{"mode":"interactive","query_text":"Andor"}' | head -n 1
# Expected: HTTP/1.1 404 Not Found
```

### Scenario D — Per-Media RSS Sync Task Isolation (US3)
```bash
# Verify movies.rss_sync and audiobooks.rss_sync exist, while tv.rss_sync does NOT exist
curl -s "http://127.0.0.1:8989/api/v1/tasks" | jq '[.[].task_key]'
# Expected: includes "movies.rss_sync" and "audiobooks.rss_sync"; excludes tv/music/books rss_sync

# Trigger manual RSS sync for movies
curl -s -X POST "http://127.0.0.1:8989/api/v1/tasks/movies.rss_sync/trigger" | jq
```

### Scenario E — Custom Site Plugin Drop-In & UI Interactive Search (US4)
1. Copy `examples/plugins/custom_site_indexer.py` into `/tmp/mh-003-smoke/plugins/` and restart the server.
2. Confirm `custom-site-indexer` appears in `GET /api/v1/plugins?category=indexers` and can be configured dynamically in `/plugins`.
3. Open `http://127.0.0.1:8989/movies` and execute a search in the **Interactive Release Search** panel to confirm built-in and custom-site candidates render side by side with protocol badges, swarm/grab metrics, and non-destructive flags.
