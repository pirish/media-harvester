# Quickstart Validation Guide: Feature 004 (Download Client Orchestration)

**Feature**: `004-download-client-orchestration` | **Contracts**: [openapi-downloads.yaml](contracts/openapi-downloads.yaml), [download-client-plugin-contract.md](contracts/download-client-plugin-contract.md) | **Schema**: [data-model.md](data-model.md)

---

## 1. Prerequisites & Setup

```bash
uv sync --extra dev
cd frontend && npm ci && npm run build && cd ..
```

---

## 2. Automated Verification Gate

```bash
# Backend lint, strict typing & full test suites
uv run ruff check src tests examples
uv run mypy src tests examples
uv run pytest -q

# Optional PostgreSQL migration & persistence validation
# HARVESTER_TEST_POSTGRES_URL=postgresql+asyncpg://... uv run pytest -m postgres -q

# Frontend strict TypeScript, Vitest & production bundle
cd frontend
npx tsc --noEmit
npm test -- --run
npm run build
cd ..
```

**Expected outcomes**:
- `ruff` and `mypy --strict`: 0 errors.
- `pytest`: 100% passing with 0 warnings:
  - `SC-001`: qBittorrent (auth, version >=2.8.3, categories, add `.torrent`/magnet, duplicate hash attach, queue/seeding states, `403` SID re-auth, delete) and SABnzbd (version >=3.0.0, categories, add `.nzb`, queue+history polling, unpack failure extraction, delete) pass full contract compliance.
  - `SC-002`: Shared qBittorrent/SABnzbd multi-media isolation confirms `movies` Queue Sync never touches `tv` items and disabled domains register `0` Queue Sync tasks and return `404`.
  - `SC-003`: Failed SABnzbd download automatically transitions to `failed`, writes `DownloadFailed` history + Blocklist entry, optionally removes from client (when opted in), and emits `download.fallback_search_requested` within one poll cycle.
  - `SC-004`: Remote Path Mapping translates Linux/Docker/Windows remote paths deterministically and marks unreachable local paths `import_blocked` with `DOWNLOAD_PATH_UNMAPPED` Health warning.
  - `SC-005`: Drop-in `examples/plugins/custom_transmission_client.py` delegates grabs, polls queue, maps paths, and emits `download.completed` with zero core changes.

---

## 3. Live End-to-End Smoke Scenarios

Boot an isolated instance enabling `movies` and `audiobooks` (keeping `tv`, `music`, `books` disabled):

```bash
HARVESTER_ENABLED_MEDIA_TYPES="movies,audiobooks" \
HARVESTER_AUTH_MODE="none" \
HARVESTER_DATA_DIR="/tmp/mh-004-smoke" \
uv run media-harvester serve --port 8989
```

### Scenario A — Built-In Download Clients & Dynamic Schema (US1)
```bash
curl -s "http://127.0.0.1:8989/api/v1/plugins?category=download_clients" | jq '.[].plugin_id'
# Expected: "qbittorrent", "sabnzbd"

curl -s "http://127.0.0.1:8989/api/v1/plugins/qbittorrent/schema" | jq '.ui_fields[].key'
```

### Scenario B — Remote Path Mapping & Per-Media Queue/Blocklist/Delay Isolation (US3 & US4)
```bash
# Create Remote Path Mapping
curl -s -X POST "http://127.0.0.1:8989/api/v1/remote-path-mappings" \
  -H "Content-Type: application/json" \
  -d '{"host":"sabnzbd","remote_path":"/data/usenet/complete/","local_path":"/tmp/mh-004-smoke/complete/"}' | jq

# Enabled domain endpoints succeed (including seeded default Delay Profile)
curl -s "http://127.0.0.1:8989/api/v1/movies/queue" | jq
curl -s "http://127.0.0.1:8989/api/v1/movies/delay-profiles" | jq
curl -s "http://127.0.0.1:8989/api/v1/movies/blocklist" | jq

# Disabled domain strictly returns 404 Not Found
curl -i -s "http://127.0.0.1:8989/api/v1/tv/queue" | head -n 1
# Expected: HTTP/1.1 404 Not Found

# Scheduled tasks include movies.queue_sync & audiobooks.queue_sync only
curl -s "http://127.0.0.1:8989/api/v1/tasks" | jq '[.[].task_key]'
```

### Scenario C — Drop-In Third-Party Download Client & Workspace UI (US5)
1. Copy `examples/plugins/custom_transmission_client.py` into `/tmp/mh-004-smoke/plugins/` and restart.
2. Confirm `custom-transmission-client` appears under `GET /api/v1/plugins?category=download_clients` and renders dynamically in `http://127.0.0.1:8989/plugins`.
3. Open `http://127.0.0.1:8989/movies` to inspect the **Interactive Release Search** (with Grab buttons) and **Download Activity** (Queue, Blocklist, Delay Profiles) panels.
