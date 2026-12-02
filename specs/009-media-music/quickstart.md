# Quickstart Validation Guide: Music Media Module (`009-media-music`)

**Branch**: `009-media-music` | **Date**: 2026-12-02  
**References**: [spec.md](./spec.md) · [data-model.md](./data-model.md) · [music-api.md](./contracts/music-api.md) · [musicbrainz-provider.md](./contracts/musicbrainz-provider.md)

---

## Prerequisites

- Python 3.12+ with `uv` (`uv sync --extra dev` — includes `mutagen`, `pytest`, `mypy`, `ruff`)
- Node 20+ with npm (`cd frontend && npm ci`)
- Optional PostgreSQL 16+ instance via `HARVESTER_TEST_POSTGRES_URL` for PostgreSQL migration verification

---

## 1. Automated Verification Gates

Run all static, unit, contract, integration, and frontend gates from repository root:

```bash
# Backend lint & strict typecheck
uv run ruff check src tests examples
uv run mypy src tests examples

# Unit tests: 120+ golden parser corpus (>= 96%), read-only audio probe, edition matcher (Q1/Q2), naming/monitoring (Q3/Q4)
uv run pytest tests/unit/test_music_parser.py tests/unit/test_music_audio_probe.py tests/unit/test_music_matcher.py tests/unit/test_music_naming_monitoring.py -v

# Contract tests: MusicBrainz plugin contract, 1 req/sec rate limiter, mirror URL switch, internal-only cover art cache
uv run pytest tests/contract/test_musicbrainz_contract.py -v

# Integration tests: Music-only E2E + disabled 0% footprint + combined isolation + RBAC + migrations
uv run pytest tests/integration/test_music_e2e.py tests/integration/test_music_isolation.py -v

# Full regression suite across all features (001-009)
uv run pytest -q

# Frontend typecheck, unit tests & isolated lazy-chunk build
cd frontend && npx tsc --noEmit && npm test -- --run && npm run build
```

**Expected Outcomes**:
- `ruff`, `mypy`, and `tsc --noEmit`: `0` errors.
- `test_music_parser.py`: `>= 120` corpus cases, `>= 96%` accuracy (`SC-001`).
- `test_music_audio_probe.py`: byte-identical SHA-256 checksums before/after probing; zero `.nfo`/cover sidecars; corrupt audio files cleanly rejected.
- `test_musicbrainz_contract.py`: configurable rate limit enforced (`1.0 req/sec` default), live mirror switch verified without restart (`SC-003`).
- `frontend/dist/assets/`: emits an isolated lazy `music-*.js` chunk with zero imports from `movies`, `audiobooks`, or `tv` workspaces.

---

## 2. Live Smoke Scenario A — Dedicated Music-Only Instance (`HARVESTER_ENABLED_MEDIA_TYPES=music`)

Start a dedicated Music instance backed by a temporary data directory:

```bash
HARVESTER_ENABLED_MEDIA_TYPES=music \
HARVESTER_DATA_DIR=/tmp/mh-music-smoke \
HARVESTER_AUTH_MODE=none \
uv run media-harvester serve --port 8791
```

Validate end-to-end flows against `http://127.0.0.1:8791`:
1. **System & Seeds**: `GET /api/v1/system/bootstrap` reports `enabled_media_types == ["music"]`, single workspace `music` (`emerald` / `#10b981`); `/api/v1/music/metadata-profiles` returns `Standard (Album + EP)` (default), `Studio Albums Only`, `All Releases`; `/api/v1/music/quality-profiles` returns `Lossless`, `Standard MP3`, `Any`; `/api/v1/plugins/instances` includes an active zero-key `musicbrainz` instance.
2. **Root Folder & Artist Add**: Create a Music Root Folder (`POST /api/v1/music/root-folders`), search an artist (`GET /api/v1/music/search?q=...`), add with `Standard (Album + EP)` (`POST /api/v1/music/artists`), confirm Studio Albums & EPs are monitored while Singles/Live/Compilations remain unmonitored.
3. **Metadata Profile Retroactivity (Q3)**: Switch the artist's Metadata Profile to `Studio Albums Only` (`PATCH /api/v1/music/artists/{id}`) and verify existing unowned EPs flip to `monitored=false` while any owned album stays untouched.
4. **Naming Preview (Q4)**: `POST /api/v1/music/naming/preview` returns distinct rendered paths for Single-Disc (`Artist/Album (Year)/01 - Track.flac`), Multi-Disc (`.../Disc 01/01 - Track.flac`), Single-Disc `Various Artists` (`.../01 - Track Artist - Track.flac`), and Multi-Disc `Various Artists` (`.../Disc 01/01 - Track Artist - Track.flac`).
5. **Calendar & `.ics`**: `GET /api/v1/music/calendar` and `GET /api/v1/music/calendar.ics` return valid JSON and `text/calendar` RFC 5545 feeds.
6. **Two-Step Read-Only Library Scan (Q5)**: `POST /api/v1/music/library-import/scan` returns proposed matches + unmatched folders with zero disk mutations; `POST /api/v1/music/library-import/commit` registers confirmed matches (including explicit opt-in `import_as_local=true` albums) without altering files on disk.
7. **Zero Sidecars & Zero Tag Mutations**: Confirm zero `.nfo`, `metadata.json`, or `cover.jpg` files exist inside the Music Root Folder; cover art exists exclusively under `/tmp/mh-music-smoke/cache/music/artwork/`.

---

## 3. Live Smoke Scenario B — Zero Footprint When Music Is Disabled

Start a Movies-only instance (`HARVESTER_ENABLED_MEDIA_TYPES=movies`):
- `GET /api/v1/music/artists`, `GET /api/v1/music/metadata-profiles`, `GET /api/v1/music/calendar` all return `404 Not Found`.
- SQLite database contains **zero** `music_*` tables.
- `/api/v1/plugins` omits `musicbrainz`; `/api/v1/tasks` omits `music.metadata_refresh` and `music.disk_sync`.
- Frontend navigation shows zero Music workspace entries (`SC-004`).

---

## 4. Live Smoke Scenario C — Combined Multi-Media Isolation (`movies,audiobooks,tv,music`)

Start a combined instance (`HARVESTER_ENABLED_MEDIA_TYPES=movies,audiobooks,tv,music`):
- Edit Music Root Folders, Metadata Profiles, Quality Profiles, Naming Templates, and Companion Allowlist.
- Verify Movies, Audiobooks, and TV Series settings, root folders, quality profiles, naming templates, and libraries remain 100% unchanged (`SC-004`).
