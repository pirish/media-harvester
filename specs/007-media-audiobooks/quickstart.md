# Quickstart Validation Guide: Audiobooks Media Module (`007-media-audiobooks`)

**Branch**: `007-media-audiobooks` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

Use this guide to validate Feature `007` end-to-end across single-domain (`audiobooks`-only), combined (`movies,audiobooks`), and disabled-audiobooks (`movies`-only) topologies.

---

## 1. Prerequisites

- Python `3.12+` with `uv` installed (`uv sync --extra dev`)
- Node.js `20+` with frontend dependencies installed (`cd frontend && npm install`)
- Optional: `ffprobe` on `PATH` (enhances QuickTime text-track chapter counts; core inspection works strictly read-only via `mutagen` even without `ffprobe`)

---

## 2. Automated Verification Gates

### Backend Linting, Strict Typing & Test Suite
```bash
uv run ruff check src tests examples
uv run mypy src tests examples
uv run pytest -q
```

### Targeted Feature `007` Suites
```bash
# Golden-corpus Audiobooks Release Parser (>=120 releases, >=96% accuracy, 100% eBook rejection)
uv run pytest tests/unit/test_audiobooks_parser.py -v

# Read-only audio header/chapter inspection, natural disc+track ordering & naming templates
uv run pytest tests/unit/test_audiobooks_audioinfo.py tests/unit/test_audiobooks_ordering.py -v

# Mocked-HTTP contract tests for Audnexus + Audible catalog + OpenLibrary fallback & OpenAPI schema
uv run pytest tests/contract/test_audnexus_provider_contract.py tests/contract/test_audiobooks_openapi_contract.py -v

# End-to-end integration tests:
# - Single-file chaptered .m4b import + 10-part .mp3 folder import + atomic upgrade + duration-mismatch block & override
# - Library Import Scanner (single .m4b, 15-file .mp3 folder, CD01/CD02 collapse, side-by-side .m4b separation)
# - Series, Calendar (.ics), Wanted, Bulk Edit, RBAC, and Movies+Audiobooks isolation
uv run pytest tests/integration/test_audiobooks_vertical_slice.py tests/integration/test_audiobooks_isolation.py -v
```

### Optional PostgreSQL Multi-Branch Migration Verification
```bash
HARVESTER_TEST_POSTGRES_URL="postgresql+asyncpg://postgres:postgres@localhost:5432/harvester_test" \
  uv run pytest tests/integration/test_audiobooks_isolation.py -m postgres -v
```

### Frontend Type Check, Tests & Isolated Chunk Build
```bash
cd frontend
npx tsc --noEmit
npm test -- --run
npm run build
ls -lh dist/assets/audiobooks-*.js
```
**Expected**: Zero TypeScript errors, all Vitest tests pass (including `AudiobooksWorkspace` tests), and Vite emits an isolated lazy-loaded `dist/assets/audiobooks-*.js` chunk.

---

## 3. Live Smoke Validation Scenarios

### Scenario A — Dedicated Audiobooks-Only Instance (`HARVESTER_ENABLED_MEDIA_TYPES=audiobooks`)
```bash
TMP_DATA=$(mktemp -d)
HARVESTER_DATA_DIR="$TMP_DATA" \
HARVESTER_ENABLED_MEDIA_TYPES=audiobooks \
HARVESTER_AUTH_MODE=none \
uv run media-harvester serve --host 127.0.0.1 --port 8767
```

Verify in another terminal:
1. **Bootstrap & Zero-Movies Footprint**:
   - `GET http://127.0.0.1:8767/api/v1/system/bootstrap` → `enabled_media_types: ["audiobooks"]`, violet `#8b5cf6` workspace descriptor present.
   - `GET http://127.0.0.1:8767/api/v1/movies/library` → `404 Not Found`.
2. **Starter Quality Definitions (`mb_per_hour`) & Profiles**:
   - `GET http://127.0.0.1:8767/api/v1/audiobooks/quality-definitions` → 10 audiobook tiers with `sizing_mode: "mb_per_hour"`.
   - `GET http://127.0.0.1:8767/api/v1/audiobooks/quality-profiles` → 4 profiles (`M4B Preferred`, `MP3/M4B Standard`, `High Quality / Lossless`, `Any Audiobook`).
3. **Root Folder, Preferences & Calendar `.ics` Feed**:
   - Create an Audiobooks Root Folder via `POST /api/v1/audiobooks/root-folders`.
   - Confirm `GET /api/v1/audiobooks/preferences` returns `duration_tolerance_percent: 15.0` and `multi_file_format: "{Book Title} - Part {PartNumber:00}"`.
   - Generate an API key via `POST /api/v1/auth/api-keys` and verify `GET /api/v1/audiobooks/calendar.ics?apikey=<key>` returns `200 OK` with `Content-Type: text/calendar` and `BEGIN:VCALENDAR`.
4. **Zero-Sidecar Verification**:
   - After importing or scanning an audiobook into the root folder, list all files inside the target audiobook directory and confirm **only** the audio file(s) exist (zero `metadata.json`, `metadata.opf`, `desc.txt`, `.nfo`, or `cover.jpg` files).

### Scenario B — Disabled Audiobooks Zero-Footprint Check (`HARVESTER_ENABLED_MEDIA_TYPES=movies`)
```bash
TMP_DATA_M=$(mktemp -d)
HARVESTER_DATA_DIR="$TMP_DATA_M" \
HARVESTER_ENABLED_MEDIA_TYPES=movies \
HARVESTER_AUTH_MODE=none \
uv run media-harvester serve --host 127.0.0.1 --port 8768
```
Verify:
- `GET http://127.0.0.1:8768/api/v1/audiobooks/library` → `404 Not Found`.
- `GET http://127.0.0.1:8768/api/v1/plugins/available` → `builtin.metadata.audnexus` is NOT listed.
- `GET http://127.0.0.1:8768/api/v1/tasks` → zero `audiobooks.*` scheduled tasks exist.

### Scenario C — Combined Dual-Media MVP (`HARVESTER_ENABLED_MEDIA_TYPES=movies,audiobooks`)
```bash
TMP_DATA_BOTH=$(mktemp -d)
HARVESTER_DATA_DIR="$TMP_DATA_BOTH" \
HARVESTER_ENABLED_MEDIA_TYPES=movies,audiobooks \
HARVESTER_AUTH_MODE=none \
uv run media-harvester serve --host 127.0.0.1 --port 8769
```
Verify:
- Both `/movies/*` (amber `#f59e0b`) and `/audiobooks/*` (violet `#8b5cf6`) workspaces load independently in the SPA.
- Editing Audiobooks Root Folders, Quality Profiles, Naming Templates, or Duration Tolerance produces zero changes in Movies settings (and vice versa).
