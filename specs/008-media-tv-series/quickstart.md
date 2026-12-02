# Quickstart Validation Guide: TV Series Media Module (`008-media-tv-series`)

**Branch**: `008-media-tv-series` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

Use this guide to validate Feature `008` end-to-end across dedicated TV-only (`tv`), disabled-TV (`movies`), and combined (`movies,audiobooks,tv`) topologies.

---

## 1. Prerequisites

- Python `3.12+` with `uv` installed (`uv sync --extra dev`) — zero new external Python dependencies required
- Node.js `20+` with frontend dependencies installed (`cd frontend && npm install`)
- Optional: `ffprobe` on `PATH` (enables read-only video/audio/HDR/subtitle stream inspection; all core parsing, import, and scanning flows operate gracefully with informational health notice if `ffprobe` is absent)

---

## 2. Automated Verification Gates

### Backend Linting, Strict Typing & Full Test Suite
```bash
uv run ruff check src tests examples
uv run mypy src tests examples
uv run pytest -q
```

### Targeted Feature `008` Suites
```bash
# Golden-corpus TV Release Parser (>=200 releases, >=97% accuracy across Standard, Multi-Ep, Daily, Anime, Season/Full-Series Packs)
uv run pytest tests/unit/test_tv_parser.py -v

# TV Naming Templates (Standard, Daily, Anime + all 5 Multi-Episode styles), Monitoring Policies & Scene Mappings
uv run pytest tests/unit/test_tv_naming_and_monitoring.py -v

# Mocked-HTTP contract tests for TMDB TV + TVDB v4 providers (priority failover + cross-ID dedup) & OpenAPI 3.1 parity
uv run pytest tests/contract/test_tv_metadata_providers_contract.py tests/contract/test_tv_openapi_contract.py -v

# End-to-end vertical-slice integration tests:
# - Add Series (all 8 monitoring policies + monitor_new_seasons + Season 0 Specials unmonitored)
# - Season Pack (10+ episodes) eligibility & per-episode atomic import + partial-pack Manual Import Required
# - Multi-episode partial upgrade reference-counted retention (S01E01E02 stays intact until zero refs)
# - Daily air-date matching & Anime dual numbering (absolute + SxxExx + SceneNumberingMapping + Anime categories)
# - 2-step read-only Library Import Scanner, Organize/Rename, Calendar (.ics), Wanted, Bulk Edit/Delete, RBAC, zero sidecars
uv run pytest tests/integration/test_tv_vertical_slice.py tests/integration/test_tv_isolation.py -v
```

### Optional PostgreSQL Multi-Branch Migration Verification
```bash
HARVESTER_TEST_POSTGRES_URL="postgresql+asyncpg://postgres:postgres@localhost:5432/harvester_test" \
  uv run pytest tests/integration/test_tv_isolation.py -m postgres -v
```

### Frontend Type Check, Tests & Isolated Chunk Build
```bash
cd frontend
npx tsc --noEmit
npm test -- --run
npm run build
ls -lh dist/assets/tv-*.js
```
**Expected**: Zero TypeScript errors, all Vitest tests pass (including `TvWorkspace` tests), and Vite emits an isolated lazy-loaded `dist/assets/tv-*.js` chunk.

---

## 3. Live Smoke Validation Scenarios

### Scenario A — Dedicated TV-Only Instance (`HARVESTER_ENABLED_MEDIA_TYPES=tv`)
```bash
TMP_DATA=$(mktemp -d)
HARVESTER_DATA_DIR="$TMP_DATA" \
HARVESTER_ENABLED_MEDIA_TYPES=tv \
HARVESTER_AUTH_MODE=none \
uv run media-harvester serve --host 127.0.0.1 --port 8770
```

Verify in another terminal:
1. **Bootstrap & Zero Cross-Domain Footprint**:
   - `GET http://127.0.0.1:8770/api/v1/system/bootstrap` → `enabled_media_types: ["tv"]`, cyan `#06b6d4` TV Series workspace descriptor present.
   - `GET http://127.0.0.1:8770/api/v1/movies/library` → `404 Not Found`.
   - `GET http://127.0.0.1:8770/api/v1/audiobooks/library` → `404 Not Found`.
2. **Starter TV Quality Definitions (`mb_per_minute`) & Profiles**:
   - `GET http://127.0.0.1:8770/api/v1/tv/quality-definitions` → 18 TV quality tiers (`sdtv` through `remux_2160p`) with `sizing_mode: "mb_per_minute"`.
   - `GET http://127.0.0.1:8770/api/v1/tv/quality-profiles` → 5 starter profiles (`HD-1080p` default, `HD-720p/1080p`, `Ultra-HD`, `SD`, `Any`).
3. **TV Root Folder, Preferences, Multi-Style Naming Preview & Calendar `.ics` Feed**:
   - Create a TV Root Folder via `POST /api/v1/tv/root-folders`.
   - Confirm `GET /api/v1/tv/preferences` returns `multi_episode_style: "extend"`, `season_pack_min_eligibility_percent: 75`, `import_unmonitored_in_season_pack: false`, `tv_indexer_categories: ["5000"]`, and `anime_indexer_categories: ["5070"]`.
   - Call `POST /api/v1/tv/preferences/naming-preview` across all five multi-episode styles (`extend`, `duplicate`, `repeat`, `scene`, `range`) and verify Standard, Daily, Anime, Series Folder, Season Folder, and Specials Folder examples render deterministically.
   - Generate an API key via `POST /api/v1/auth/api-keys` (`{"label": "tv-calendar"}`) and verify `GET /api/v1/tv/calendar.ics?apikey=<raw_key>` returns `200 OK` with `Content-Type: text/calendar` and `BEGIN:VCALENDAR`.
4. **Zero-Sidecar Verification**:
   - After importing or scanning a series into the TV root folder, list all files inside the series and season directories and confirm **only** episode video files (and optional pre-existing companion subtitles if enabled) exist — zero `tvshow.nfo`, `episode.nfo`, `poster.jpg`, `banner.jpg`, or `fanart.jpg` sidecar files.

### Scenario B — Disabled TV Zero-Footprint Check (`HARVESTER_ENABLED_MEDIA_TYPES=movies`)
```bash
TMP_DATA_M=$(mktemp -d)
HARVESTER_DATA_DIR="$TMP_DATA_M" \
HARVESTER_ENABLED_MEDIA_TYPES=movies \
HARVESTER_AUTH_MODE=none \
uv run media-harvester serve --host 127.0.0.1 --port 8771
```
Verify:
- `GET http://127.0.0.1:8771/api/v1/tv/series` → `404 Not Found`.
- `GET http://127.0.0.1:8771/api/v1/plugins/available` → neither `builtin.metadata.tmdb_tv` nor `builtin.metadata.tvdb_v4` is listed.
- `GET http://127.0.0.1:8771/api/v1/tasks` → zero `tv.*` scheduled tasks exist.

### Scenario C — Combined Tri-Media Instance (`HARVESTER_ENABLED_MEDIA_TYPES=movies,audiobooks,tv`)
```bash
TMP_DATA_ALL=$(mktemp -d)
HARVESTER_DATA_DIR="$TMP_DATA_ALL" \
HARVESTER_ENABLED_MEDIA_TYPES=movies,audiobooks,tv \
HARVESTER_AUTH_MODE=none \
uv run media-harvester serve --host 127.0.0.1 --port 8772
```
Verify:
- All three workspaces (`/movies/*` amber `#f59e0b`, `/audiobooks/*` violet `#8b5cf6`, `/tv/*` cyan `#06b6d4`) load independently in the SPA.
- Editing TV Root Folders, TV/Anime Indexer Categories, Naming Templates, Season Pack Eligibility, or TV Quality Profiles produces zero changes in Movies or Audiobooks settings (and vice versa).
