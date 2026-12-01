# Quickstart Validation Guide: Decision Engine, Quality Profiles & File Import Pipeline

**Feature**: `005-decision-engine-import-pipeline`  
**Contract Reference**: [openapi-decisions-import.yaml](contracts/openapi-decisions-import.yaml)  
**Data Model Reference**: [data-model.md](data-model.md)

## Prerequisites

- Backend environment synced via `uv sync`
- Frontend dependencies installed and built (`cd frontend && npm run build`)

## 1. Boot a Scoped Multi-Domain Instance

Launch Media Harvester with only `movies` and `audiobooks` enabled (`tv`, `music`, `books` disabled):

```bash
TMP_DATA=$(mktemp -d)
HARVESTER_ENABLED_MEDIA_TYPES="movies,audiobooks" \
HARVESTER_AUTH_MODE="none" \
HARVESTER_DATA_DIR="$TMP_DATA" \
HARVESTER_DATABASE_URL="sqlite+aiosqlite:///$TMP_DATA/harvester.db" \
HARVESTER_SECRET_KEY="quickstart-005-secret" \
  uv run media-harvester serve --host 127.0.0.1 --port 18995
```

## 2. Verify Starter Quality Definitions, Profiles & Disabled Domain Isolation

1. Fetch seeded starter definitions & profiles for `movies` and `audiobooks`:
   - `GET http://127.0.0.1:18995/api/v1/movies/quality-definitions` → `200` (`mb_per_minute` tiers such as `bluray_1080p`, `webdl_1080p`, `remux_2160p`)
   - `GET http://127.0.0.1:18995/api/v1/audiobooks/quality-definitions` → `200` (distinct audio tiers such as `m4b_hq`, `mp3_320`, `flac_audiobook`)
   - `GET http://127.0.0.1:18995/api/v1/movies/quality-profiles` → `200` (includes default profile)
2. Confirm disabled domain `tv` returns `404 Not Found` across every Feature 005 endpoint:
   - `GET /api/v1/tv/quality-profiles` → `404`
   - `POST /api/v1/tv/decisions/evaluate` → `404`
   - `GET /api/v1/tv/naming` → `404`
   - `GET /api/v1/tv/import-settings` → `404`
   - `GET /api/v1/tv/history` → `404`

## 3. Validate Deterministic Decision Engine Evaluation

1. Create a Custom Format (`HDR`, `+100`) and a Release Profile (`must_not_contain: ["CAM", "KORSUB"]`) under `/api/v1/movies/custom-formats` and `/api/v1/movies/release-profiles`.
2. Attach the Custom Format score to the Movies Quality Profile (`PUT /api/v1/movies/quality-profiles/{id}`).
3. Submit a mixed candidate batch to `POST /api/v1/movies/decisions/evaluate`:
   - Verify rejected candidates list explicit human-readable reasons (e.g., rejected term, size out of bounds, below cutoff, blocklisted).
   - Verify approved candidates are deterministically ordered by Quality → Custom Format score → Protocol → Proper/Repack → Seeders/Age → Size.

## 4. Validate Naming Preview, Safe Hardlink Import & Library Rename

1. Configure `root_folder` and `recycle_bin_path` on a temporary directory via `PUT /api/v1/movies/import-settings`.
2. Preview illegal-character sanitization & optional blocks via `POST /api/v1/movies/naming/preview` with `title="Mission: Impossible / Part 1?"`, `year=2023`, `edition=""` → verify clean sanitized folder/file paths with empty `[Edition]` block collapsed.
3. Place a mock `.mkv` file in a temporary download folder, scan via `POST /api/v1/movies/manual-import/scan`, and import via `POST /api/v1/movies/manual-import` with `transfer_mode="hardlink"`:
   - Verify destination path matches the dry-run Naming Preview 100% (`SC-003`).
   - Verify source and destination share the exact same underlying file inode (`os.stat(src).st_ino == os.stat(dst).st_ino`, `SC-002`).
   - Verify zero sidecar files (`.nfo`, `.json`, artwork) exist in the destination directory (`SC-005`).
   - Verify `GET /api/v1/movies/history` records an immutable `imported` event.
4. Change `file_format` via `PUT /api/v1/movies/naming`, preview via `POST /api/v1/movies/library/rename/preview`, and apply via `POST /api/v1/movies/library/rename` → verify safe rename and `renamed` History event.

## 5. Automated Test & Quality Gates

```bash
uv run ruff check src tests examples
uv run mypy src tests examples
uv run pytest -q
cd frontend && npx tsc --noEmit && npm test -- --run && npm run build
```
