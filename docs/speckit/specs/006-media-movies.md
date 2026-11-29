# Feature Specification: Movies Media Module (Radarr Parity — MVP Vertical Slice)

**Feature Branch**: `006-media-movies`  
**Milestone**: M1 — Foundation & Dual-Media MVP (Movies + Audiobooks)  
**Status**: Ready for `/speckit.specify`  
**Dependencies**: `001`, `002`, `003`, `004`, `005`

---

## Overview

Deliver the complete, dedicated **Movies** module (`media_type="movies"`), bringing Media Harvester to a full end-to-end **MVP vertical slice** (Search -> Add -> Monitor -> RSS/Auto/Interactive Search -> Grab via qBittorrent/SABnzbd -> Import & Organize). Movies operates as a fully independent domain with its own dedicated UI workspace, isolated Movies settings, TMDB/IMDB metadata provider plugin, movie release parser, video quality definitions, collections tracking, release calendar, and disk library scanner.

---

## User Scenarios & Testing

### User Story 1 — Search Metadata, Add & Monitor Movies in Dedicated Movies UI (Priority: P1)
As a Homelab Curator, I want a dedicated Movies workspace where I can search TMDB/IMDB for movies, view posters/overview/runtime/certification/cast, choose a Movies Root Folder, Quality Profile, and Minimum Availability, and optionally trigger an immediate search upon adding.

**Independent Test**: Boot Media Harvester in single-instance mode (`HARVESTER_ENABLED_MEDIA_TYPES=movies`), search for a movie via mocked TMDB metadata plugin, add it monitored with `minimum_availability="released"`, and verify it appears in the Movies poster grid and detail page with status `Missing`.

**Acceptance Scenarios**:
1. **Given** a configured TMDB metadata plugin, **When** a user searches `"The Matrix"` in the Movies UI, **Then** matching movies display title, year, poster, overview, IMDB/TMDB IDs, and indicator if already in the library.
2. **Given** the user adds a movie with `monitored=true`, `root_folder=/media/movies`, `quality_profile=HD-1080p`, `minimum_availability=released`, and `search_on_add=true`, **Then** the movie is persisted, its folder path is computed from Movies naming settings, and an automatic search job is queued immediately.
3. **Given** a movie whose `minimum_availability` is `released` but only has a theatrical release date so far, **When** RSS Sync or Wanted Search runs, **Then** the movie is skipped until it meets its availability state (`announced` | `in_cinemas` | `released`).

---

### User Story 2 — End-to-End Automatic & Interactive Release Acquisition (Priority: P1)
As a User, I want Media Harvester to automatically grab the best approved Torrent or Usenet release for monitored missing/cutoff-unmet movies—and let me inspect all candidates with quality/custom-format/rejection explanations in Movies Interactive Search.

**Independent Test**: With mocked Torznab + Newznab indexers and mocked qBittorrent + SABnzbd clients, trigger an automatic search for a missing movie, verify grab delegation, simulate download completion, and verify hardlink/move import into `/media/movies/Movie Title (Year)/Movie Title (Year) [Bluray-1080p].mkv` with status updated to `Downloaded`.

**Acceptance Scenarios**:
1. **Given** a monitored movie missing a file, **When** Automatic Search runs, **Then** indexers are queried by `imdbid`/`tmdbid` (with title+year fallback), the Movies parser extracts resolution, source, video/audio codecs, HDR/DV, edition, and release group, and the highest-scoring approved release is sent to qBittorrent or SABnzbd under the Movies category.
2. **Given** a user opens the **Interactive Search** tab on a movie's detail page, **Then** a Movies-specific table displays Source/Protocol, Indexer, Title, Quality, Size, Seeders/Peers (or Age), Custom Formats & Score, and Approval/Rejection icons with one-click Grab.
3. **Given** the grabbed release finishes downloading, **When** Queue Sync triggers the Import Pipeline, **Then** video files (and optional external `.srt`/`.ass` subtitles) are imported using Movies naming templates, media info (resolution, video codec, audio codec, channels, HDR) is probed and stored, and movie status updates to `Downloaded` (or `Upgraded`).

---

### User Story 3 — Dedicated Movies Settings, Existing Library Scan & Collections (Priority: P2)
As a Homelab Curator migrating an existing movies folder, I want dedicated Movies settings (root folders, video quality definitions, custom formats, naming templates, client categories, indexer categories) and a Library Import Scanner that matches existing movie folders/files cleanly, plus Movie Collections management.

**Independent Test**: Point Movies Root Folder at a directory containing 5 sample movie files (`Inception (2010)/Inception.2010.1080p.BluRay.x264.mkv`, etc.), run Library Import Scan, verify TMDB matching and MediaInfo extraction, and verify a Collection (e.g., *The Matrix Collection*) can monitor missing sequels.

**Acceptance Scenarios**:
1. **Given** the Movies Settings area, **When** opened, **Then** it displays Movies-only configuration tabs: Media Management (root folders, movie/folder naming templates, extra files like subtitles), Profiles (video quality & custom formats), Quality Definitions (size MB/min), Indexers (movie category bindings), Download Clients (movies category), and Metadata Provider (TMDB API key & caching).
2. **Given** an existing root folder containing movie files, **When** the user runs Library Import, **Then** existing files are matched against TMDB, probed for quality/codecs, and imported into the Movies database without moving files unless the user explicitly invokes Organize/Rename.
3. **Given** movies belonging to a TMDB Collection, **When** the user views the **Collections** tab and toggles monitoring on a collection, **Then** missing movies in that collection can be added automatically.

---

### User Story 4 — Movies Calendar, Wanted (Missing & Cutoff Unmet) & Bulk Management (Priority: P2)
As a User with hundreds of movies, I want a Movies Calendar (cinema/digital/physical release dates), dedicated Wanted views (Missing and Cutoff Unmet), and bulk editing (change quality profile, root folder, monitor status, tags) in the Movies UI.

**Independent Test**: Populate 10 movies with mixed statuses (announced, upcoming digital release, missing, below cutoff, at cutoff); verify Calendar renders release milestones, Wanted filters accurately, and bulk edit updates 5 selected movies atomically.

**Acceptance Scenarios**:
1. **Given** upcoming movies with cinema, digital, and physical dates, **When** viewing the Movies Calendar (month/week/agenda + iCal feed export), **Then** release milestones are displayed and color-coded by status.
2. **Given** the Wanted -> Missing and Wanted -> Cutoff Unmet pages, **When** the user clicks "Search Selected", **Then** automatic searches execute with rate-limit awareness for only those movies.

---

## Edge Cases

- **Movie Editions & Cuts**: Releases tagged `Director's Cut`, `Extended`, `IMAX`, `Unrated`, `Remastered`, `Theatrical` are parsed into `{Edition Tags}` and preserved in naming/custom formats without causing title-match failure.
- **Same-title movies across years / international titles**: Matching uses `imdb_id`/`tmdb_id` first, then normalized title + release year (±1 year tolerance for festival vs. theatrical dates) + alternative/original titles from TMDB.
- **Multi-part / CD1-CD2 files & Extras**: Sample clips (`*-sample.mkv`) and extras (`Featurettes/`, `Trailers/`) are ignored during main movie detection.
- **External subtitles**: Associated `.srt`, `.sub`, `.idx`, `.ass` files matching language tags are optionally imported alongside the movie file with matching base filename.
- **3D / Hardcoded Subs / CAM / Telesync**: Properly categorized into video quality tiers so profiles can cleanly exclude low-quality theatrical rips.

---

## Requirements

### Functional Requirements
- **FR-001**: System MUST implement `MoviesMediaModule` (`media_type="movies"`) mounted under `/api/v1/movies/*` and UI workspace `/movies/*`, completely dormant when `movies` is not in `enabled_media_types`.
- **FR-002**: System MUST ship a built-in **TMDB Metadata Provider** plugin (`MetadataProviderPlugin`) supporting movie search, detailed metadata refresh (title, original/alternate titles, year, runtime, cinema/digital/physical release dates, overview, genres, certification, ratings, poster/fanart URLs, IMDB ID, collection ID), and local metadata caching.
- **FR-003**: System MUST ship a **Movies Release Parser** extracting title, year, IMDB/TMDB ID tags, quality/source (`CAM`, `TELESYNC`, `WORKPRINT`, `DVD`, `SDTV`, `WEBDL`, `WEBRip`, `HDTV`, `Bluray`, `Remux` × `480p`/`576p`/`720p`/`1080p`/`2160p`), video/audio codecs, HDR/Dolby Vision flags, edition tags, language, proper/repack, and release group.
- **FR-004**: System MUST seed Movies-specific Quality Definitions (sized in MB/minute of runtime) and starter Quality Profiles (`Any`, `SD`, `HD-720p/1080p`, `Ultra-HD`, `HD-1080p Remux`).
- **FR-005**: System MUST support Movies-specific Naming Templates with tokens (`{Movie Title}`, `{Movie CleanTitle}`, `{Release Year}`, `{Quality Full}`, `{Edition Tags}`, `{MediaInfo VideoCodec}`, `{MediaInfo AudioCodec}`, `{MediaInfo VideoDynamicRange}`, `{Release Group}`, `{ImdbId}`, `{TmdbId}`) for both movie folder and movie filename.
- **FR-006**: System MUST probe imported/existing video files for real technical metadata (resolution, codec, audio channels, HDR, languages, runtime) and store it on `MovieFile`.
- **FR-007**: System MUST provide a dedicated Movies UI comprising: Library (Poster Grid / Table / Overview views with filters & sort), Movie Detail (files, history, interactive search, edit, refresh), Add Movie, Collections, Wanted (Missing & Cutoff Unmet), Movies Calendar (+ iCal), Movies Queue/Activity, Movies History, Movies Blocklist, and isolated Movies Settings.
- **FR-008**: System MUST support Movies Library Import Scanning (existing folders, strictly read-only until explicit organize/rename) and MUST NOT write `.nfo` or artwork sidecar files into user media library folders (downstream media servers such as Plex/Jellyfin/Emby own library metadata).

### Key Entities
- **Movie**: `id`, `tmdb_id`, `imdb_id`, `title`, `sort_title`, `original_title`, `year`, `runtime_minutes`, `status`, `minimum_availability`, `monitored`, `quality_profile_id`, `root_folder_id`, `folder_path`, `collection_id`, `in_cinemas_at`, `digital_release_at`, `physical_release_at`, `tags`.
- **MovieFile**: `id`, `movie_id`, `relative_path`, `size_bytes`, `quality`, `edition`, `release_group`, `media_info_json`, `imported_at`.
- **MovieCollection**: `id`, `tmdb_collection_id`, `title`, `monitored`, `root_folder_id`, `quality_profile_id`, `minimum_availability`.

---

## Success Criteria

- **SC-001**: Movies Release Parser achieves >= 98% accuracy across a golden regression corpus of 150+ real-world movie release names (including editions, international titles, 4K HDR/DV, REMUX, anime movies, proper/repack).
- **SC-002**: Full end-to-end automated integration test passes in single-instance `movies` mode: Add Movie -> RSS/Auto Search -> Grab to mock qBittorrent & mock SABnzbd -> Download Complete -> Hardlink/Move Import -> MediaInfo stored -> History recorded.
- **SC-003**: Dedicated Movies settings operate with 100% isolation from other media types when running in combined mode.

---

## Out of Scope
- External list syncing (Trakt/MDBList/Letterboxd import lists — great post-v1 plugin extension).
- Built-in video transcoding or streaming playback (handled by Plex/Jellyfin/Emby).

---

## Technical Plan Hints (For `/speckit.plan`)

- **Video MediaInfo**: Use `pymediainfo` (wrapping `libmediainfo`) or `ffprobe` subprocess wrapper executed via `asyncio.to_thread()` with clean graceful degradation if binary absent in unit tests.
- **Release Parsing**: Build a clean, testable Python parser module (optionally leveraging/extending `guessit` or purpose-built regex grammar tuned to *arr conventions) backed by a JSON golden fixture suite.
- **Artwork Caching**: Cache downloaded TMDB poster/fanart thumbnails under `<data_dir>/media_cover/movies/` served via authenticated/cached static route so the UI loads instantaneously without hitting TMDB on every page view.
