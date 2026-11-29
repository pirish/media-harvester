# Feature Specification: Music Media Module (Lidarr Parity)

**Feature Branch**: `009-media-music`  
**Milestone**: M2 — Core Media Expansion & Notifications  
**Status**: Ready for `/speckit.specify`  
**Dependencies**: `001`, `002`, `003`, `004`, `005`

---

## Overview

Deliver the dedicated **Music** module (`media_type="music"`) supporting the **Artist -> Release Group (Album) -> Release (Edition/Disc) -> Track** domain hierarchy, powered by a built-in zero-key **MusicBrainz** metadata provider plugin, audio-specific quality definitions & profiles (MP3, AAC, OGG, FLAC, 24-bit FLAC, ALAC), **read-only** audio tag & duration verification during import, disc/track naming templates, and a dedicated Music UI and isolated settings scope—without mutating embedded audio tags or managing downstream music server libraries.

---

## User Scenarios & Testing

### User Story 1 — Search, Add & Monitor Artists with Metadata Profiles (Priority: P1)
As a Music Collector, I want to search MusicBrainz for artists or albums, configure a **Metadata Profile** (e.g., Studio Albums + EPs only, excluding Singles/Compilations/Live/Bootlegs), and add an artist to my dedicated Music workspace.

**Independent Test**: Boot with `music` enabled, search an artist via mocked MusicBrainz plugin, add with Metadata Profile `Standard (Album + EP)` and Quality Profile `Lossless (FLAC)`, and verify only Studio Albums and EPs are monitored while Singles and Live compilations remain unmonitored.

**Acceptance Scenarios**:
1. **Given** a user searches for an artist or album in the Music UI, **When** MusicBrainz returns candidates, **Then** results display artist name, disambiguation, genres, cover art (cached internally for UI), and existing-library status.
2. **Given** a Metadata Profile selecting `primary_types=["Album", "EP"]` and excluding `secondary_types=["Compilation", "Live", "Remix"]`, **When** an artist is added or refreshed, **Then** matching albums are automatically monitored and excluded release types stay unmonitored.

---

### User Story 2 — Search, Grab & Read-Only Tag-Verified Album Import (Priority: P1)
As a Music Collector, I want Media Harvester to search Torrent and Usenet indexers for missing/upgradeable albums, grab preferred audio quality (e.g., `FLAC` or `MP3-320`), verify downloaded audio tracks against MusicBrainz tracklists using embedded audio tags and track durations **read-only**, and hardlink/move them cleanly into `Artist/Album (Year)/01 - Track Title.flac`.

**Independent Test**: Search a missing album across mocked Torznab/Newznab indexers, grab a `FLAC` release into mock qBittorrent/SABnzbd, place tagged fixture `.flac` tracks in the completed download folder, run import, and verify track-by-track mapping, real audio format/bitrate probing, formatted placement, and unchanged file hashes (confirming zero tag mutation).

**Acceptance Scenarios**:
1. **Given** a monitored missing album, **When** Automatic or Interactive Search runs, **Then** indexers are queried using artist + album (and MusicBrainz ID where supported), and candidates are parsed for audio format (`FLAC`, `FLAC 24bit`, `ALAC`, `MP3-320`, `MP3-V0`, `AAC`, `OGG`), source (`WEB`, `CD`, `Vinyl`), and edition.
2. **Given** a completed album download containing 10 `.flac` files, **When** the Music Importer runs, **Then** it reads embedded tags (Vorbis/ID3/MP4) + track durations **read-only**, matches tracks to the closest MusicBrainz Release edition (e.g., 10-track Standard vs. 12-track Deluxe), and hardlinks/moves tracks to the formatted Music root folder without rewriting tags or generating sidecars.
3. **Given** a downloaded release has missing tracks or mismatched audio format (e.g., advertised FLAC turns out to be 128kbps MP3), **When** import validation runs, **Then** the importer blocks automatic import with a clear warning (`Incomplete Album` or `Quality Mismatch`) for manual review or blocklist+retry.

---

### User Story 3 — Multi-Disc Albums & Existing Music Library Scan (Priority: P2)
As a User with a large existing music collection, I want to scan existing artist/album folders accurately and handle multi-disc releases (`Disc 1`, `Disc 2` or `1-01`) cleanly while leaving tagging and playback metadata management to dedicated tools (Beets/Picard/Navidrome).

**Independent Test**: Scan a fixture music root folder containing single-disc and 2-disc albums with messy filenames but valid tags; verify accurate album/track matching and zero file mutation during scan.

**Acceptance Scenarios**:
1. **Given** a 2-disc album release, **When** imported with multi-disc naming template configured, **Then** tracks are organized with disc numbers/subfolders cleanly (`{Medium Format} {medium:00}/{track:00} - {Track Title}`).
2. **Given** an existing Music root folder, **When** Library Import Scan runs, **Then** audio files are inspected read-only via embedded tags + folder structure, mapped to MusicBrainz artists/albums, and reported with unmatched items available in Manual Import.

---

### User Story 4 — Dedicated Music Calendar, Wanted & Isolated Settings (Priority: P2)
As a User, I want a Music Release Calendar for upcoming albums by monitored artists, Wanted views (Missing Albums & Cutoff Unmet), and completely isolated Music settings (audio quality profiles, metadata profiles, track/album naming templates, Music download client categories, Music indexer categories).

**Independent Test**: Verify Music settings store completely independently from other media types and Music Calendar displays upcoming album release dates.

**Acceptance Scenarios**:
1. **Given** monitored artists with upcoming album releases, **When** viewing the Music Calendar, **Then** release dates appear with album cover, type (Album/EP/Single), and monitoring status.

---

## Edge Cases

- **Various Artists / Compilations / Soundtracks**: Properly supports the special `Various Artists` artist entity without splitting a soundtrack across 15 single-track artists.
- **Multiple Release Editions (Regional / Deluxe / Remaster / Vinyl vs CD)**: Importer scores candidate MusicBrainz Releases under the Release Group by track count, duration similarity, and media format to select the best matching edition automatically.
- **Fake / Transcoded Quality Detection**: Importer probes real codec, sample rate, bit depth, and bitrate from actual audio headers (not trusting release title alone) when recording `TrackFile.quality`.
- **MusicBrainz API Rate Limiting**: Built-in strict 1 req/sec rate limiter (configurable custom MusicBrainz mirror URL supported for operators running a local MB mirror).
- **Optional companion files already present in download**: Configurable allowlist for preserving existing `.lrc`/`.cue`/`.log` files that came with the release (never fabricating new metadata sidecars).

---

## Requirements

### Functional Requirements
- **FR-001**: System MUST implement `MusicMediaModule` (`media_type="music"`) mounted under `/api/v1/music/*` and UI workspace `/music/*`, completely dormant when `music` is not enabled.
- **FR-002**: System MUST ship a built-in zero-key **MusicBrainz Metadata Provider** plugin (plus Cover Art Archive support for internal UI display and configurable mirror URL for local/private MusicBrainz instances).
- **FR-003**: System MUST provide **Metadata Profiles** scoped to Music to control which Release Group primary types (`Album`, `EP`, `Single`, `Broadcast`, `Other`) and secondary types (`Studio`, `Live`, `Compilation`, `Soundtrack`, `Remix`, `Demo`, `DJ-mix`) are monitored.
- **FR-004**: System MUST ship a **Music Release Parser** and audio-specific Quality Definitions (`MP3-192`, `MP3-V2`, `MP3-V0`, `MP3-320`, `AAC-256`, `OGG-Vorbis`, `FLAC`, `FLAC 24bit`, `ALAC`, `APE`, `WAV`) with starter Quality Profiles (`Lossless`, `Standard MP3`, `Any`).
- **FR-005**: System MUST inspect actual audio file technical metadata and embedded tags **read-only** (Artist, Album, Track Number, Disc Number, Track Title, MBID, Codec, Bitrate, Sample Rate, Bit Depth, Duration) during import and library scanning—and MUST NOT modify embedded audio tags or write sidecar metadata files.
- **FR-006**: System MUST support Music Naming Templates for Artist folder, Album folder, Standard Track, Multi-Disc Track, and Various Artists Track.
- **FR-007**: System MUST provide a dedicated Music UI: Artist Library, Artist Detail (discography grouped by type), Album Detail (tracklist, release edition selector, files, interactive search), Add Artist/Album, Music Calendar, Wanted (Missing & Cutoff Unmet), Music Queue, Music History, Music Blocklist, and isolated Music Settings.

### Key Entities
- **Artist**: `id`, `mbid`, `name`, `sort_name`, `disambiguation`, `monitored`, `quality_profile_id`, `metadata_profile_id`, `root_folder_id`, `folder_path`, `tags`.
- **Album (ReleaseGroup)**: `id`, `artist_id`, `mbid`, `title`, `album_type`, `secondary_types`, `release_date`, `monitored`, `selected_release_id`.
- **AlbumRelease**: `id`, `album_id`, `mbid`, `title`, `country`, `format`, `medium_count`, `track_count`.
- **Track**: `id`, `album_release_id`, `mbid`, `medium_number`, `track_number`, `title`, `duration_ms`, `track_file_id`.
- **TrackFile**: `id`, `artist_id`, `album_id`, `relative_path`, `size_bytes`, `quality`, `audio_info_json`, `imported_at`.

---

## Success Criteria

- **SC-001**: Music Release Parser achieves >= 96% accuracy on a 120+ item golden corpus covering lossless/lossy formats, 24-bit Hi-Res, multi-disc, vinyl rips, and scene/private tracker naming conventions.
- **SC-002**: Audio importer accurately matches and imports a 12-track FLAC album and a 2-disc MP3 album with real audio metadata probing and byte-identical file hashes (verifying zero tag mutation, preserving torrent hardlinks).
- **SC-003**: MusicBrainz client respects configurable rate limits (default 1 req/sec) and supports pointing to a self-hosted MusicBrainz mirror via Music Settings.

---

## Out of Scope
- Audio tag rewriting / retagging (handled by downstream tools like Beets/MusicBrainz Picard, and avoids breaking torrent hardlinks).
- Audio fingerprinting via external AcoustID/Chromaprint binary (optional future plugin).
- Music streaming server functionality (handled by Navidrome/Plexamp/Jellyfin).

---

## Technical Plan Hints (For `/speckit.plan`)

- **Audio Inspection**: Use `mutagen` (pure Python, strictly read-only calls) for reading FLAC/MP3/M4A/ALAC/OGG/Opus tags, duration, bitrate, sample rate, and bit depth inside `asyncio.to_thread()`.
- **Release Matching Algorithm**: Compute weighted matching between candidate folder files and each `AlbumRelease`'s tracklist using (track count delta, normalized title fuzzy match via `rapidfuzz`, duration delta in seconds, embedded MBID bonus).
