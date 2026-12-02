# Phase 0 Research: Music Media Module (`009-media-music`)

**Feature**: Music Media Module (Lidarr Parity)  
**Branch**: `009-media-music`  
**Date**: 2026-12-02  
**Status**: Complete — all technical decisions resolved and verified against codebase and Constitution v1.0.0.

---

## 1. Zero-Key MusicBrainz WS/2 & Cover Art Archive Metadata Provider

- **Decision**: Implement a self-contained built-in `MusicBrainzMetadataProviderPlugin` (`plugin_id = "musicbrainz"`) inside `src/media_harvester/media/music/metadata_providers.py`, exposed exclusively via `MusicMediaModule.get_builtin_plugins()` (so it does not exist when `music` is disabled), conforming strictly to `MetadataProviderPlugin` and executed via `PluginExecutionGuard`.
- **Rationale**:
  - MusicBrainz WS/2 JSON API (`?fmt=json`) and Cover Art Archive (`https://coverartarchive.org`) require zero API keys out of the box, matching Constitution Technical Standards (zero-key open defaults where available).
  - MusicBrainz strictly mandates a descriptive `User-Agent` header (`MediaHarvester/<version> (<contact_url>)`) and a public rate limit of `1 req/sec`. An async monotonic interval rate limiter (`asyncio.Lock` + `time.monotonic()` spacing `1.0 / rate_limit_per_second`) guarantees polite compliance under concurrent search/refresh loads, while allowing self-hosted mirror operators to configure both `base_url` (e.g., `http://musicbrainz-mirror:5000/ws/2`) and a higher `rate_limit_per_second` (e.g., `25.0`) via Music Settings without code changes (`FR-002`, `SC-003`).
  - Cover artwork bytes fetched from `{cover_art_base_url}/release-group/{mbid}/front-500` are cached strictly under `<data_dir>/cache/music/artwork/{kind}/{safe_id}.{ext}` and served via authenticated `/api/v1/music/artwork/{kind}/{key}` — zero files are ever written into user Music Root Folders (Constitution Principle II).
  - Canonical `Various Artists` artist identity uses the universal MusicBrainz UUID `89ad4ac3-39f7-470e-963a-56509c546377` so compilations and soundtracks unify deterministically.
  - On first startup with `music` enabled, an active zero-key `musicbrainz` plugin instance is auto-seeded idempotently if no Music metadata provider instance exists yet, guaranteeing zero-config usability.
- **Alternatives Considered**:
  - *Discogs or Last.fm as default*: Both require user API keys/OAuth tokens and have inferior release-group vs. edition modeling compared to MusicBrainz's canonical Artist → Release Group → Release → Medium → Track hierarchy.
  - *Writing `cover.jpg` into album folders*: Rejected as a hard Constitution Principle II violation.

---

## 2. Strictly Read-Only Audio Tag & Technical Stream Probing

- **Decision**: Build a self-contained `src/media_harvester/media/music/audio_probe.py` wrapping `mutagen` (already installed in `pyproject.toml`, `mutagen>=1.47,<2`) strictly read-only inside `asyncio.to_thread()` behind a bounded concurrency semaphore (`asyncio.Semaphore(4)`).
- **Rationale**:
  - Keeping `audio_probe.py` inside `media/music/` guarantees zero cross-domain imports from `media/audiobooks/` (Constitution Principle III).
  - `mutagen.File(path, easy=False)` inspects FLAC, MP3 (ID3v1/v2 + LAME/Xing VBR headers), MP4/M4A (distinguishing `alac` lossless vs `mp4a` AAC lossy via `info.codec`), OGG Vorbis, Opus, APEv2/Monkey's Audio, WAV, and AIFF completely read-only — `.save()` is never called, preserving byte-identical file SHA-256 hashes and active torrent hardlinks (Constitution Principles II & VI).
  - Probed stream attributes (`codec`, `is_lossless`, `bitrate_kbps`, `bitrate_mode`, `sample_rate_hz`, `bit_depth`, `channels`, `duration_ms`) map deterministically to canonical Music quality IDs:
    - `flac` with `bit_depth >= 24` → `flac_24bit`; else `flac_16bit`
    - `alac` → `alac`; `ape` → `ape`; `wav` / `aiff` → `wav`
    - `mp3`: `VBR` with `bitrate >= 220` → `mp3_v0`; `VBR` with `165 <= bitrate < 220` → `mp3_v2`; `CBR` with `bitrate >= 280` → `mp3_320`; otherwise → `mp3_192`
    - `aac` / `m4a` (non-ALAC) → `aac_256`
    - `ogg_vorbis` / `opus` → `ogg_vorbis`
  - Extracts read-only tags across ID3 (`TPE1`, `TPE2`, `TALB`, `TIT2`, `TRCK`, `TPOS`, `TDRC`/`TYER`, `TCMP`, `TXXX:MusicBrainz *`, `UFID:http://musicbrainz.org`), Vorbis/FLAC (`ARTIST`, `ALBUMARTIST`, `ALBUM`, `TITLE`, `TRACKNUMBER`, `DISCNUMBER`, `DATE`, `COMPILATION`, `MUSICBRAINZ_*`), and MP4 (`©ART`, `aART`, `©alb`, `©nam`, `trkn`, `disk`, `©day`, `cpil`, `----:com.apple.iTunes:MusicBrainz *`).
  - Any corrupt/unreadable audio file (empty header, `MutagenError`, `mutagen.File(...) is None`, or non-positive duration) produces a structured `UnreadableAudioError` blocking automatic import cleanly (`Edge Cases`).
- **Alternatives Considered**:
  - *External `ffprobe` / `mediainfo` CLI binaries*: Adds external OS binary dependencies and subprocess overhead; `mutagen` is already a pure-Python runtime dependency with exact FLAC/MP3/MP4/Vorbis/APEv2/WAV support.
  - *Importing `media/audiobooks/audio_probe.py`*: Rejected to preserve strict zero cross-domain coupling (Principle III).

---

## 3. Weighted Album Release Edition Matching, Quality Verification & Partial Override

- **Decision**: Implement a pure, deterministic `src/media_harvester/media/music/matcher.py` scoring all candidate `AlbumRelease` editions under an `Album` and enforcing Clarification Q1 (`Quality Mismatch`) and Clarification Q2 (`Incomplete Album` + `Import Partial Album` override).
- **Rationale**:
  - **Weighted Edition Scoring** (pure-Python `difflib.SequenceMatcher` + Unicode/punctuation normalization — zero new dependencies):
    - Embedded `musicbrainz_release_id` exact match: `+50.0`
    - Track count match: `+30.0` exact, penalized `-5.0` per missing/extra track (clamped `>= 0`)
    - Medium/disc count match: `+15.0` exact
    - Track title similarity (average best-aligned per-disc/per-track normalized similarity): up to `+30.0`
    - Track duration similarity (within `<= 3000ms` full credit, linearly decaying to `15000ms`): up to `+15.0`
  - **Real Probed Quality Verification (Clarification Q1)**:
    - Album's effective probed quality tier is the minimum-rank probed tier across all tracks (so even a single fake lossy track inside an advertised lossless album is caught).
    - Automatic import blocks with `Quality Mismatch` if:
      1. Advertised release tier is lossless (`flac_16bit`, `flac_24bit`, `alac`, `ape`, `wav`) AND effective real probed tier is lossy (`mp3_*`, `aac_256`, `ogg_vorbis`) — catches fake/transcoded releases; OR
      2. Effective real probed tier is disallowed by the Artist's Music Quality Profile OR is a strict rank downgrade below existing owned `TrackFile`s on the Album.
    - Otherwise (e.g., advertised `FLAC-24bit` probes as `FLAC` 16-bit while `FLAC` is allowed by the Artist's Quality Profile and not a downgrade), automatic import proceeds and persists the true probed `flac_16bit` quality.
  - **Completeness & Manual Partial Override (Clarification Q2)**:
    - Automatic import blocks with `Incomplete Album` whenever `mapped_tracks < selected_release.track_count` or any file fails track mapping.
    - Manual Import (`POST /api/v1/music/manual-import`) supports (a) switching `album_release_id` to an edition matching the downloaded files, or (b) setting `allow_partial_import=True`, which imports the mapped tracks, leaves unmapped tracks with `track_file_id = None`, and records `partial_import_override=True` in Music History.
  - **Atomic All-or-Nothing Upgrades**:
    - Before replacing any existing `TrackFile`s on an upgraded album, all incoming tracks (and optional allowlisted companion files `.lrc`, `.cue`, `.log` already present in the download) are staged and verified at destination paths. Only after every incoming file succeeds are superseded old files moved to the configured Music recycle bin and deleted from `music_track_files`. Any failure rolls back all staged files, leaving existing owned tracks 100% untouched (zero hybrid mixed-format folders).
- **Alternatives Considered**:
  - *Importing tracks one-by-one incrementally*: Rejected because partial failure leaves hybrid mixed-quality album folders (`MP3` + `FLAC`).
  - *Adding `rapidfuzz` dependency*: Unnecessary for album-sized tracklists (typically 5–40 tracks per album), where stdlib `difflib.SequenceMatcher` runs in `< 1 ms`.

---

## 4. Music Release Parser, Quality Definitions & Indexer Integration

- **Decision**:
  - Implement `MusicMediaParser` in `src/media_harvester/media/music/parser.py` conforming to `core.decisions.parser.MediaParser`.
  - Expand `STARTER_QUALITY_DEFINITIONS["music"]` in `src/media_harvester/core/decisions/defaults.py` to all 11 tiers (preserving existing IDs `mp3_192`, `mp3_320`, `flac_16bit`, `flac_24bit` and adding `ogg_vorbis`, `mp3_v2`, `aac_256`, `mp3_v0`, `alac`, `ape`, `wav` with `mb_per_minute` sizing and 45-minute fallback duration).
  - Expand `STARTER_QUALITY_PROFILES["music"]` to 3 starter profiles: `Lossless` (default: `flac_16bit`, `flac_24bit`, `alac`, `ape`, `wav`; cutoff `flac_16bit`), `Standard MP3` (`mp3_192`, `mp3_v2`, `mp3_v0`, `mp3_320`; cutoff `mp3_320`), and `Any` (all 11 tiers; cutoff `flac_16bit`).
  - Update `DEFAULT_MEDIA_CATEGORIES["music"]` in `src/media_harvester/core/indexers/models.py` to `["3000", "3010", "3040"]` (Audio, Audio/MP3, Audio/Lossless — verified zero regressions on existing indexer tests).
  - Enhance `core/indexers/nab.py` music query builder to also pass MusicBrainz IDs if an indexer advertises `mbid`/`musicbrainz` in its `music` caps while keeping `artist`, `album`, `year`, and `q` fallback intact.
- **Rationale**:
  - Covers all 11 audio tiers from `FR-004` and `SC-001` (`>= 120` corpus, `>= 96%` accuracy), including scene hyphenated releases (`Artist-Album-WEB-FLAC-2023-GROUP`), private tracker bracketed releases (`Artist - Album (2023) [24Bit-96kHz FLAC WEB]`), multi-disc indicators (`2CD`, `3xCD`, `2xLP`), sources (`WEB`, `CD`, `Vinyl`, `SACD`, `DAT`), editions (`Deluxe`, `Remaster`, `Bonus Tracks`, `Japanese Edition`, `Anniversary`, `Expanded`), and `VA` / `Various Artists` prefixes.
- **Alternatives Considered**:
  - *Keeping only 4 starter music quality tiers*: Rejected as insufficient for `FR-004` (`MP3-V0`, `MP3-V2`, `AAC-256`, `OGG-Vorbis`, `ALAC`, `APE`, `WAV`) and real-world private tracker grading.

---

## 5. Music Naming Templates & Multi-Disc / Various Artists Precedence (Clarification Q4)

- **Decision**: Store Music's 5 domain-specific templates (`artist_folder_format`, `album_folder_format`, `standard_track_format`, `multi_disc_track_format`, `various_artists_track_format`, plus `colon_replacement` and `companion_file_extensions_json`) in a dedicated `music_settings` singleton table inside the Music module's Alembic migration, rendered via `src/media_harvester/media/music/naming.py` reusing `render_template_string` and `sanitize_segment` from `core/importing/naming.py`.
- **Rationale**:
  - Keeps Music-specific naming fields (`multi_disc_track_format`, `various_artists_track_format`, companion allowlist `.lrc`/`.cue`/`.log`) completely isolated from core `naming_configs` and other domains (Constitution Principle IV).
  - Enforces Clarification Q4 deterministically:
    - Single-disc non-VA (`medium_count == 1`, not VA) → `standard_track_format` (default: `{Track:00} - {Track Title}`)
    - Multi-disc non-VA (`medium_count > 1`, not VA) → `multi_disc_track_format` (default: `Disc {Medium:00}/{Track:00} - {Track Title}`)
    - Single-disc VA (`medium_count == 1`, VA) → `various_artists_track_format` (default: `{Track:00} - {Track Artist} - {Track Title}`)
    - Multi-disc VA (`medium_count > 1`, VA) → extracts the disc folder prefix from `multi_disc_track_format` if it contains `/` (e.g., `Disc {Medium:00}/`) — or prefixes `{Medium}-` when flat — and joins it with `various_artists_track_format` (`Disc {Medium:00}/{Track:00} - {Track Artist} - {Track Title}`), guaranteeing zero cross-disc collisions on multi-disc soundtracks and compilations.
- **Alternatives Considered**:
  - *Overloading core `naming_configs.file_format` with Music-only columns*: Rejected because it leaks Music concepts into Movies/Audiobooks/TV/Books schemas.

---

## 6. Metadata Profile Retroactivity & Nullable MBIDs (Clarifications Q3 & Q5)

- **Decision**:
  - Store `music_metadata_profiles` with JSON arrays `primary_types_json` (`Album`, `EP`, `Single`, `Broadcast`, `Other`), `allowed_secondary_types_json` (`Studio`, `Live`, `Compilation`, `Soundtrack`, `Remix`, `Demo`, `DJ-mix`), and `excluded_secondary_types_json`, seeded strictly when `music` is enabled with `Standard (Album + EP)` (default), `Studio Albums Only`, and `All Releases`.
  - Provide a central `reevaluate_unowned_albums_for_artist(session, artist)` helper called whenever (a) an artist's `metadata_profile_id` changes (single edit or atomic Bulk Edit) or (b) a Metadata Profile's rules are edited (iterating linked artists). Albums with `owned_track_file_count == 0` have `monitored` updated to match the profile; albums with `>= 1` owned `TrackFile` remain untouched (Clarification Q3).
  - Make `musicbrainz_artist_id`, `musicbrainz_release_group_id`, `musicbrainz_release_id`, and `musicbrainz_recording_id` nullable (`String(36), nullable=True, unique=True` on artist/release-group/release) and add `is_local_unlinked: bool = False`. Both SQLite and PostgreSQL permit multiple `NULL` values in `UNIQUE` columns natively. Library Import Step 1 flags unmatched folders with `status = "unmatched"` (allowing manual MusicBrainz search/assignment), while Step 2 and Manual Import accept `import_as_local=True` to register cleanly tagged unmatched albums as local tag-derived records skipped by `music.metadata_refresh` until linked (Clarification Q5).
- **Alternatives Considered**:
  - *Non-null synthetic fake UUIDs for unmatched local records*: Rejected because synthetic UUIDs could accidentally be sent to MusicBrainz during refresh or indexer searches; explicit `NULL` + `is_local_unlinked` is clean, queryable, and safe.

---

## 7. Lazy-Loaded Music Frontend Workspace (`frontend/src/workspaces/music/`)

- **Decision**: Replace the scaffold `frontend/src/workspaces/music/index.tsx` with a full, lazy-loaded Music React/TypeScript workspace (emerald `#10b981` accent, zero imports from `movies/`, `audiobooks/`, or `tv/` workspaces), reusing only shared core shell/primitives (`api/client.ts`).
- **Rationale**:
  - `WORKSPACE_LOADERS["music"]` in `frontend/src/workspaces/registry.ts` already dynamically imports `./music/index`, so Vite emits a completely isolated `music-*.js` chunk that is never downloaded when `music` is disabled (Constitution Principles III & IV).
  - Mirrors the proven tab/subview structure of `tv/` with music-native terminology: Artist Library (Poster Grid / Table + atomic Bulk Edit & Bulk Delete), Artist Detail (discography grouped by Albums / EPs / Singles / Compilations / Live / Soundtracks), Album Detail (per-disc tracklist, Album Release edition selector, probed audio quality badges, Interactive Search, History), Add Artist / Album, Music Release Calendar (with `.ics` feed link), Wanted (Missing & Cutoff Unmet with batch search), Library Import Scanner (2-step read-only preview + unmatched MusicBrainz picker / opt-in local tag-derived import), Music Queue (with Manual Import modal supporting edition switching and `Import Partial Album` override), Music History, Music Blocklist, and Isolated Music Settings (Root Folders, Metadata Profiles, Quality Definitions/Profiles, 5 Naming Templates with live dry-run preview across Single-Disc / Multi-Disc / Various Artists, Companion File Allowlist, and MusicBrainz Mirror & Rate-Limit Settings).
- **Alternatives Considered**:
  - *Shared generic media library table across domains*: Rejected under Constitution Principle IV (no lowest-common-denominator UX).
