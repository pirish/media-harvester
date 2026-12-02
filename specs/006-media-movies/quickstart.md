# Quickstart Validation Guide: Movies Media Module (`006-media-movies`)

This guide validates Feature `006` end-to-end across single-instance Movies mode, combined-mode isolation, disabled-domain zero-footprint, golden release parsing accuracy, and live HTTP smoke checks.

---

## 1. Prerequisites

- Python `3.12+` with `uv` (`uv sync --extra dev`)
- Node `20+` with `frontend/node_modules` installed (`cd frontend && npm ci`)
- Optional `ffprobe` on `PATH` (for live video technical probing; tests also verify graceful degradation when absent)
- Optional PostgreSQL 16+ URL in `HARVESTER_TEST_POSTGRES_URL` for PostgreSQL migration branch tests

---

## 2. Automated Verification Gates

Run all backend static analysis, parser golden corpus, plugin contract, and end-to-end integration tests:

```bash
uv run ruff check src tests examples
uv run mypy src tests examples
uv run pytest -q
```

Targeted Feature `006` suites:

```bash
# SC-001: >= 98% accuracy across 150+ real-world movie release names + availability + calendar ICS
uv run pytest tests/unit/test_movies_parser.py tests/unit/test_movies_availability_calendar.py -q

# TMDB MetadataProviderPlugin + Movies OpenAPI 3.1 live schema parity
uv run pytest tests/contract/test_movies_contract.py -q

# SC-002 / SC-003 / SC-004 / SC-005: End-to-end vertical slice, Library Import Scanner, Collections, Bulk Edit & Isolation
uv run pytest tests/integration/test_movies_vertical_slice.py tests/integration/test_movies_library_collections_calendar.py -q
```

Frontend typecheck, Movies workspace unit/component tests, and lazy-chunk production build:

```bash
cd frontend && npx tsc --noEmit && npm test -- --run && npm run build
```

---

## 3. Live Single-Instance Smoke Walkthrough (`movies`-Only Mode)

Start Media Harvester with only `movies` enabled on an isolated temporary data directory:

```bash
export HARVESTER_DATA_DIR="$(mktemp -d)"
export HARVESTER_ENABLED_MEDIA_TYPES="movies"
export HARVESTER_AUTH_MODE="none"
uv run media-harvester serve --host 127.0.0.1 --port 18996
```

In a second terminal, verify:

1. **Movies-only isolation (`SC-003`)**:
   - `GET /api/v1/system/bootstrap` lists only `["movies"]` in `enabled_media_types`.
   - `GET /api/v1/movies/quality-profiles` returns the 5 seeded Movies starter profiles (`HD-720p/1080p` default, `Any`, `SD`, `Ultra-HD`, `HD-1080p Remux`).
   - `GET /api/v1/audiobooks/quality-profiles` and `GET /api/v1/tv/quality-profiles` return `404`.
   - `GET /api/v1/system/tasks` includes `movies.rss_sync`, `movies.metadata_refresh`, `movies.disk_sync`, and `movies.recycle_bin_cleanup`, and zero jobs for any disabled domain.
2. **Movies Root Folder & Preferences**:
   - `POST /api/v1/movies/root-folders` with a temporary directory returns `201`, `accessible: true`, and live `free_space_bytes`.
   - `GET /api/v1/movies/settings/preferences` returns `release_delay_days: 90`, `import_extra_subtitles: true`, `download_client_category: "harvester-movies"`.
3. **Read-Only Library Import Scanner (`SC-004`)**:
   - Create a mock folder `<root>/Inception (2010)/Inception.2010.1080p.BluRay.x264-GROUP.mkv` plus `<root>/Inception (2010)/Featurettes/making_of.mkv`.
   - `POST /api/v1/movies/library-import/scan` previews `Inception (2010)`, ignores `Featurettes/`, and writes zero files to disk or database.
4. **Calendar `.ics` Feed & Log Redaction (`FR-011`)**:
   - `GET /api/v1/movies/calendar.ics?apikey=<api_key>` returns `200 text/calendar` with `BEGIN:VCALENDAR` / `END:VCALENDAR` while structured server logs contain `[REDACTED]` instead of the raw API key.
5. **Disabled-Domain Zero-Footprint Check**:
   - Restart with `HARVESTER_ENABLED_MEDIA_TYPES="audiobooks"` on a fresh `HARVESTER_DATA_DIR`: confirm `GET /api/v1/movies/library` returns `404`, zero Movies tables exist in SQLite, and zero `movies.*` tasks are registered.

---

## 4. Reference Contracts

- API Contract: [contracts/openapi-movies.yaml](contracts/openapi-movies.yaml)
- Plugin & Domain Hook Contracts: [contracts/tmdb-and-movies-hooks.md](contracts/tmdb-and-movies-hooks.md)
- Data Model & Seeds: [data-model.md](data-model.md)
