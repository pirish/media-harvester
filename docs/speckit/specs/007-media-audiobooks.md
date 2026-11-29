# Feature Specification: Audiobooks Media Module (M1 Priority)

**Feature Branch**: `007-media-audiobooks`  
**Milestone**: M1 — Foundation & Dual-Media MVP (Movies + Audiobooks)  
**Status**: Ready for `/speckit.specify`  
**Dependencies**: `001`, `002`, `003`, `004`, `005`

---

## Overview

Deliver the dedicated **Audiobooks** module (`media_type="audiobooks"`) as a first-class, standalone media domain alongside Movies in **Milestone 1**—never shoehorned into Music or eBooks. Models **Author -> Audiobook -> Audiobook Edition (Narrator, Duration, Abridged vs. Unabridged, ASIN, Publisher)**, supports both **single-file chaptered `.m4b`** and **multi-file folder audiobooks (`.mp3`, `.m4a`, `.flac`, `.opus`)**, validates total audio duration & chapter integrity read-only during import, and organizes clean folders/files for downstream audiobook servers (e.g., Audiobookshelf, Plex/Prologue) without writing sidecar metadata files or mutating audio tags.

---

## User Scenarios & Testing

### User Story 1 — Search, Add & Monitor Audiobooks with Narrator & Abridgment Awareness (Priority: P1)
As an Audiobook Listener, I want a dedicated Audiobooks workspace (with its own distinct visual accent and isolated settings) where I can search by Title, Author, Narrator, or ASIN, see runtime duration, narrator(s), unabridged/abridged status, and series order, and select my preferred edition and audio quality profile.

**Independent Test**: Boot in `audiobooks`-only mode (`HARVESTER_ENABLED_MEDIA_TYPES=audiobooks`), search an audiobook via mocked Audnexus/OpenLibrary-Audio metadata plugin, view narrator/duration/series details, and add it monitored with Quality Profile `M4B Preferred (Unabridged)`.

**Acceptance Scenarios**:
1. **Given** a user searches for an audiobook by title, author, or ASIN, **When** metadata returns results, **Then** each result displays cover art (cached internally for the Media Harvester UI), author, narrator(s), duration (e.g., `21h 02m`), unabridged/abridged badge, series position, and release year.
2. **Given** an audiobook has multiple editions (e.g., different narrators, Full Cast Dramatization vs. Solo Narrator, Abridged vs. Unabridged), **When** viewing Audiobook Detail, **Then** the user can select a preferred edition (and optionally filter/boost releases matching the preferred narrator via Custom Formats).

---

### User Story 2 — Search, Grab & Duration-Verified Audiobook Import (M4B & Multi-File MP3) (Priority: P1)
As an Audiobook Listener, I want Media Harvester to search Torrent and Usenet indexers (audiobook categories `3030`) for monitored audiobooks, prefer chaptered `M4B` (or lossless/high-bitrate audio per my profile), verify actual total audio duration against expected edition runtime read-only to catch abridged/incomplete downloads, and hardlink/move files cleanly into my Audiobooks root folder.

**Independent Test**: Run end-to-end tests for TWO distinct audiobook layouts: (a) a single chaptered `.m4b` file, and (b) a multi-part 24-file `.mp3` audiobook folder; verify read-only duration/chapter verification, exact formatted destination paths, and zero sidecar or audio-tag mutations.

**Acceptance Scenarios**:
1. **Given** a monitored missing audiobook, **When** Automatic or Interactive Search runs, **Then** indexers are queried with audiobook categories (`3030`), candidates are parsed for audiobook format (`M4B`, `M4A`, `MP3`, `FLAC`, `OPUS`), bitrate, unabridged/abridged flags, narrator hints, and explicitly reject eBook-only releases (`EPUB`, `PDF`).
2. **Given** a completed download containing a single chaptered `.m4b` file, **When** the Audiobooks Importer runs, **Then** it probes real codec, bitrate, total duration, chapter count, and embedded tags **read-only**, verifies total duration is within configurable tolerance of expected edition duration (e.g., ±15%), and imports into `{Author}/{Series}/{SeriesPosition} - {Title} ({Year})/{Title}.m4b`.
3. **Given** a completed download containing a multi-file `.mp3` audiobook (`Part 01.mp3` .. `Part 24.mp3`), **When** imported, **Then** Media Harvester treats the entire ordered set as a single logical Audiobook unit, preserves deterministic natural part ordering, and imports all parts together into the audiobook's dedicated folder (never scattering individual parts across unrelated folders).
4. **Given** a downloaded file's probed total duration is 40% shorter than the expected unabridged edition duration (e.g., secretly an abridged rip or truncated download), **When** import validation runs, **Then** Media Harvester flags `Duration Mismatch / Possibly Abridged or Incomplete` and pauses for Manual Import or blocklist+retry instead of silently importing a broken audiobook.

---

### User Story 3 — Dedicated Audiobooks Settings & Existing Library Scan (Priority: P2)
As an Audiobook Listener with an existing audiobooks folder, I want isolated Audiobooks settings (Audiobooks root folders, audiobook quality profiles, narrator/abridgment rules, Audiobooks naming templates, Audiobooks download client categories) and an existing Library Scanner that recognizes both single-file M4B and multi-file folder audiobooks without altering any files or writing sidecar metadata.

**Independent Test**: Scan a fixture Audiobooks root folder containing mixed `.m4b` and multi-file `.mp3` folders, verify each folder is grouped as one Audiobook (not 30 separate tracks), verify total duration aggregation, and confirm zero files are modified or created during scan/import aside from the organized audio files themselves.

**Acceptance Scenarios**:
1. **Given** an existing Audiobooks folder containing 15 `.mp3` files for one book, **When** Library Import Scan runs, **Then** the scanner groups all 15 audio files under a single `Audiobook` entry with aggregated total duration and file count.
2. **Given** an audiobook finishes importing, **When** inspecting the target library folder, **Then** only the cleanly named audio file(s) exist—no `metadata.json`, `desc.txt`, or `cover.jpg` sidecar files are written, leaving downstream servers (Audiobookshelf/Plex) in full control of library metadata.

---

### User Story 4 — Audiobooks Calendar, Series Continuity & Dedicated UI Views (Priority: P2)
As a Listener following long audiobook series, I want an Audiobooks Calendar for upcoming releases, Wanted views (Missing & Cutoff Unmet), and Author/Series views that display narrator credits and listening runtime prominently.

**Independent Test**: Populate an author with a 5-book series (3 downloaded, 1 missing, 1 upcoming); verify Series progress view, total hours owned, and Calendar display.

**Acceptance Scenarios**:
1. **Given** monitored authors with upcoming audiobook releases, **When** viewing the Audiobooks Calendar, **Then** upcoming release dates show cover, title, author, narrator, and expected runtime.

---

## Edge Cases

- **Multi-file audiobook numbering chaos**: Files named `1.mp3`, `2.mp3`, ..., `10.mp3` or `CD01/Track 01.mp3` MUST use natural numeric sorting (so `2.mp3` precedes `10.mp3`) and disc+track ordering when preserving or renaming multi-file sets.
- **Unchaptered vs. Chaptered M4B**: Importer detects embedded MP4/M4B chapter atoms (`chpl`/`trak`) read-only and exposes `has_chapters` + `chapter_count` as metadata (allowing Custom Formats to prefer chaptered M4B over unchaptered M4B or multi-file MP3).
- **Missing duration in metadata provider**: If the external metadata provider lacks an expected runtime, duration-mismatch check gracefully degrades to a non-blocking informational check rather than falsely blocking valid imports.
- **Strict separation from eBooks & Music**: Audiobooks parser rejects pure eBook releases (`EPUB`, `AZW3`, `PDF`) and Music album indicators where distinguishable, and uses its own dedicated download client category (`harvester-audiobooks`) and root folder.

---

## Requirements

### Functional Requirements
- **FR-001**: System MUST implement `AudiobooksMediaModule` (`media_type="audiobooks"`) mounted under `/api/v1/audiobooks/*` and UI workspace `/audiobooks/*`, completely dormant when `audiobooks` is not enabled.
- **FR-002**: System MUST ship a built-in pluggable **Audiobook Metadata Provider** (zero-key Audnexus-compatible API + OpenLibrary fallback) returning title, author(s), narrator(s), series & sequence, ASIN/ISBN, publisher, runtime minutes, abridged/unabridged flag, language, description, and cover art (cached internally for UI display only).
- **FR-003**: System MUST ship an **Audiobooks Release Parser** recognizing formats (`M4B`, `M4A`, `MP3`, `FLAC`, `OPUS`, `AAC`, `OGG`), bitrate tiers (`64kbps`, `128kbps`, `192kbps`, `320kbps`, `Lossless`), chaptered indicators, abridged/unabridged tags, narrator tags, and rejecting eBook-only releases.
- **FR-004**: System MUST seed Audiobooks-specific Quality Definitions (sized in MB/hour of runtime) and starter Quality Profiles (`M4B Preferred`, `MP3/M4B Standard`, `High Quality / Lossless`, `Any Audiobook`).
- **FR-005**: System MUST support both single-file (`M4B`) and multi-file folder (`MP3`/`M4A`/`FLAC`) audiobooks as cohesive atomic units during import, upgrade replacement, deletion, and library scanning—with natural numeric ordering and read-only aggregated duration/codec/chapter inspection.
- **FR-006**: System MUST validate probed total duration against expected edition runtime (configurable tolerance %, default ±15%) to guard against abridged or truncated imports.
- **FR-007**: System MUST support Audiobooks Naming Templates with tokens (`{Author Name}`, `{Book Title}`, `{Series}`, `{Series Position}`, `{Release Year}`, `{Narrator}`, `{ASIN}`, `{PartNumber:00}`, `{Format}`) and MUST NOT write sidecar metadata files (`metadata.json`, `desc.txt`, `cover.jpg`) or rewrite audio tags into library folders.
- **FR-008**: System MUST provide a dedicated Audiobooks UI: Author/Audiobook Library (displaying narrator & duration), Audiobook Detail (editions/narrators, chapters/files summary, interactive search), Series View, Add Author/Audiobook/ASIN, Audiobooks Calendar, Wanted (Missing & Cutoff Unmet), Audiobooks Queue, Audiobooks History, Audiobooks Blocklist, and isolated Audiobooks Settings.

### Key Entities
- **AudiobookAuthor**: `id`, `external_ids_json`, `name`, `sort_name`, `monitored`, `quality_profile_id`, `metadata_profile_id`, `root_folder_id`, `folder_path`, `tags`.
- **Audiobook**: `id`, `author_id`, `series_name`, `series_position`, `title`, `release_date`, `monitored`, `selected_edition_id`.
- **AudiobookEdition**: `id`, `audiobook_id`, `asin`, `isbn`, `title`, `narrators_json`, `duration_minutes`, `is_abridged`, `language`, `publisher`.
- **AudiobookAsset (File Set)**: `id`, `audiobook_id`, `edition_id`, `folder_path`, `format`, `total_size_bytes`, `total_duration_seconds`, `avg_bitrate_kbps`, `file_count`, `has_chapters`, `chapter_count`, `quality`, `files_manifest_json`, `imported_at`.

---

## Success Criteria

- **SC-001**: Audiobooks Release Parser achieves >= 96% accuracy on a 120+ item golden corpus and 100% rejection of eBook-only releases.
- **SC-002**: End-to-end automated tests pass in dedicated `HARVESTER_ENABLED_MEDIA_TYPES=audiobooks` mode for both single-file `.m4b` (with chapter detection) and 10-file `.mp3` folder audiobooks—including duration-mismatch blocking on truncated files and zero sidecar/tag mutations.
- **SC-003**: Running `movies` and `audiobooks` together in combined mode AND as two separate dedicated instances both pass full settings/category/UI isolation integration tests.

---

## Out of Scope
- Merging multi-file MP3 audiobooks into M4B via FFmpeg or rewriting audio tags (downstream tools/plugins own transcoding/tagging).
- Writing Audiobookshelf/Plex sidecar metadata files (downstream servers own library metadata; read-only scan ping is handled in `011`).
- Direct audiobook playback/streaming.

---

## Technical Plan Hints (For `/speckit.plan`)

- **Audio & Chapter Inspection**: Use `mutagen.mp4.MP4` / `mutagen` strictly read-only for codecs, bitrates, and total durations; inspect MP4 chapter atoms or lightweight `ffprobe` wrapper (optional fallback) for chapter counts inside `asyncio.to_thread()`.
- **Atomic Folder Upgrades**: When upgrading a 20-file MP3 audiobook to a single M4B (or vice versa), stage the new asset and move the entire previous `files_manifest` into the recycle bin atomically so the folder never ends up with a hybrid mix of old MP3s and new M4B.
