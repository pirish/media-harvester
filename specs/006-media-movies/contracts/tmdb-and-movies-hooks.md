# Movies Plugin & Domain Hook Contracts (`006-media-movies`)

**Date**: 2026-12-01  
**Spec**: [spec.md](spec.md)

---

## 1. Built-In `TmdbMetadataProviderPlugin` (`MetadataProviderPlugin`)

Dogfoods the public `MetadataProviderPlugin` contract from Feature `002` (`src/media_harvester/core/plugins/contracts.py`) with zero special-case privileges.

- **Plugin ID**: `core.metadata.tmdb`
- **Category**: `metadata`
- **Supported Media Types**: `("movies",)`
- **Configuration Schema (`TmdbConfig`)**:
  - `api_key: SecretStr | None = None` (TMDB v3 API key, write-only masked in API/UI)
  - `read_access_token: SecretStr | None = None` (TMDB v4 Bearer token, write-only masked in API/UI; at least one of `api_key` or `read_access_token` required)
  - `language: str = "en-US"`
  - `region: str = "US"`
  - `include_adult: bool = False`
  - `cache_ttl_hours: int = Field(default=24, ge=1, le=720)`
  - `base_url: str = "https://api.themoviedb.org/3"`
  - `image_base_url: str = "https://image.tmdb.org/t/p"`
- **Methods**:
  - `test_connection(config, ctx) -> PluginTestResult`: Calls `GET /configuration`; returns `ok=True` on HTTP 200 or structured error on 401/429/network error.
  - `search(config, ctx, query, media_type="movies") -> list[MetadataSearchResult]`:
    - Supports direct ID syntax: `tmdb:<id>` (fetches `/movie/{id}`) and `imdb:tt<digits>` (fetches `/find/{imdb_id}?external_source=imdb_id`).
    - Otherwise calls `GET /search/movie` with `query`, `language`, `include_adult`, optional `year` extracted when query ends with `(YYYY)` or `YYYY`.
    - Returns normalized `MetadataSearchResult` entries with `external_id=str(tmdb_id)` and `extra` containing `tmdb_id`, `original_title`, `poster_url`, `backdrop_url`, `release_date`, `vote_average`, `vote_count`, `popularity`.
  - `get_by_id(config, ctx, external_id, media_type="movies") -> dict[str, Any] | None`:
    - Calls `GET /movie/{tmdb_id}?append_to_response=release_dates,alternative_titles,external_ids`.
    - Extracts normalized dict: `tmdb_id`, `imdb_id`, `title`, `original_title`, `alternate_titles`, `year`, `overview`, `runtime_minutes`, `certification`, `genres`, `ratings`, `tmdb_status`, `in_cinemas_at`, `digital_release_at`, `physical_release_at`, `collection` (`tmdb_collection_id`, `title`, `poster_url`, `backdrop_url`), `poster_url`, `backdrop_url`.
  - `get_collection(config, ctx, tmdb_collection_id: int) -> dict[str, Any] | None`:
    - Calls `GET /collection/{tmdb_collection_id}` and returns collection metadata + ordered `parts`.

---

## 2. `MoviesMediaParser` (`MediaParser` Hook)

Implements `media_harvester.core.decisions.parser.MediaParser` and is returned by `MoviesMediaModule.get_media_parser()`.

- **`parse_release(release_title: str) -> ParsedReleaseInfo`**:
  - Extracts into `ParsedReleaseInfo`:
    - `raw_title`: original release string
    - `normalized_title`: clean normalized movie title (stripping year, quality, codecs, edition, group, bracketed IDs)
    - `year`: 4-digit release year (`1900..2100`) distinguishing title-embedded years (`2001 A Space Odyssey (1968)`, `Blade Runner 2049 (2017)`, `1917 (2019)`) from release year
    - `quality_id` & `quality_title`: exact match to one of the 21 Movies Quality Definitions (`remux_2160p` .. `workprint`)
    - `source`: canonical source (`Remux`, `Bluray`, `WEBDL`, `WEBRip`, `HDTV`, `DVD`, `SDTV`, `CAM`, `Telesync`, `Telecine`, `Workprint`)
    - `resolution`: `2160p` | `1080p` | `720p` | `576p` | `480p` | `None`
    - `codec`: canonical video codec (`x265`, `x264`, `AV1`, `VC-1`, `MPEG2`, `XviD`, etc.)
    - `edition`: canonical edition tag string (e.g., `"Director's Cut"`, `"Extended"`, `"IMAX"`, `"Unrated"`, `"Remastered"`, `"Theatrical"`, `"Criterion"`, `"Special Edition"`, `"Final Cut"`, `"Open Matte"`)
    - `is_proper` / `is_repack`: boolean revision flags
    - `languages`: detected ISO/display languages (default `["English"]`, supports `MULTI`, `DUAL`, `French`, `German`, `Spanish`, `Japanese`, `Korean`, `Italian`, etc.)
    - `release_group`: parsed group name (trailing `-GROUP` or anime `[Group]` prefix, never colliding with codecs/tags)
    - `extra_tokens`: structured Movies extras:
      - `imdb_id`: `tt\d{7,9}` if embedded in title/folder
      - `tmdb_id`: integer if `{tmdb-123}` / `[tmdbid-123]` embedded
      - `audio_codec`: e.g., `TrueHD Atmos`, `DTS-HD MA`, `DTS-X`, `EAC3`, `AC3`, `AAC`, `FLAC`
      - `audio_channels`: e.g., `7.1`, `5.1`, `2.0`
      - `dynamic_range`: e.g., `DV HDR10+`, `DV HDR10`, `DV`, `HDR10+`, `HDR10`, `HDR`, `HLG`, `SDR`
      - `is_3d`: `bool`
      - `is_hardcoded_subs`: `bool`
      - `multi_part`: e.g., `"CD1"`, `"CD2"`, `"Part 1"` or `None`
- **Accuracy Gate (`SC-001`)**: `>= 98%` exact pass rate across `tests/fixtures/movies_parser_golden.json` (`>= 150` real-world movie release titles).

---

## 3. `MoviesImportStrategy` (`ImportStrategy` Hook)

Implements `media_harvester.core.importing.strategy.ImportStrategy` and is returned by `MoviesMediaModule.get_import_strategy()`.

- **`classify_file(path, *, size_bytes, allowed_extensions, ignore_samples=True) -> FileClassification`**:
  - Strictly read-only (Constitution Principle II).
  - Excludes Movies bonus/extra directories (`Featurettes`, `Trailers`, `Extras`, `Deleted Scenes`, `Behind The Scenes`, `Interviews`, `Shorts`, `Other`, `Sample`, `Samples`) and sample/trailer filename patterns (`*-sample`, `*-trailer`) as `sample`/`junk`.
  - Classifies `.exe`/`.bat`/`.sh`/etc. as `suspicious` and `.rar`/`.zip`/`.7z`/etc. as `archive`.
  - Recognizes Movies companion subtitle extensions (`.srt`, `.ass`, `.sub`, `.idx`) via helper `find_companion_subtitles(source_root, video_file, allowed_subtitle_extensions)` returning `(subtitle_path, language_modifier_suffix)` (e.g., `.en.srt`, `.en.forced.srt`, `.es.sdh.ass`).
- **`build_naming_tokens(*, parsed, title, year=None, custom_formats=(), extra_tokens=None) -> dict[str, Any]`**:
  - Produces all `FR-005` tokens alongside Feature `005` baseline aliases:
    - `Movie Title`, `Title`
    - `Movie CleanTitle` (ASCII/alphanumeric cleaned title without punctuation)
    - `Release Year`, `Year`
    - `Quality Title`, `Quality Full`
    - `Edition Tags`
    - `MediaInfo VideoCodec` (prefers probed video codec, falls back to parsed codec)
    - `MediaInfo AudioCodec` (prefers probed audio codec, falls back to parsed audio codec)
    - `MediaInfo AudioChannels` (prefers probed channels, falls back to parsed channels)
    - `MediaInfo VideoDynamicRange` (prefers probed HDR/DV, falls back to parsed dynamic range; empty for plain SDR so optional `{ [MediaInfo VideoDynamicRange]}` collapses cleanly!)
    - `Release Group`
    - `ImdbId`, `TmdbId`
    - `Custom Formats`

---

## 4. `ImportPipelineService` Domain Hooks (Core Extension)

Added to `src/media_harvester/core/importing/service.py` so `MoviesService` (and future `007`–`010` domains) integrates seamlessly with Feature `005`'s `SafeFileTransferEngine`:

```python
@dataclass(slots=True)
class CompanionFileSpec:
    source_path: Path
    suffix_tag: str  # e.g. ".en.srt", ".en.forced.srt", ".srt"

@dataclass(slots=True)
class DomainImportContext:
    root_folder: Path | None = None
    title: str | None = None
    year: int | None = None
    extra_tokens: dict[str, Any] = field(default_factory=dict)
    companion_files: list[CompanionFileSpec] = field(default_factory=list)
    domain_metadata: dict[str, Any] = field(default_factory=dict)
```

- `ImportPipelineService.register_import_context_resolver(media_type, resolver)`:
  - For `movies`, resolves the `Movie` record by `tracked.media_item_id` (or parsed title/year/ID fallback), determines its `MoviesRootFolder.path`, runs `VideoMediaInfoProber.probe(source_video_path)` read-only to enrich naming tokens, and discovers companion subtitles when `movies:subtitles.import_extra_files` is enabled.
- `ImportPipelineService.register_post_import_listener(media_type, listener)`:
  - For `movies`, creates/replaces `MovieFile` (storing `tracked_library_file_id`, `media_info_json`, `subtitle_paths_json`, `quality_id`, `edition`, `release_group`) and updates `Movie.status` to `"downloaded"` or `"upgraded"`.
- `ImportPipelineService.register_post_rename_listener(media_type, listener)`:
  - Invoked whenever Feature `005` domain-wide `POST /api/v1/{media_type}/library/rename` moves tracked library files; for `movies`, updates matching `MovieFile.relative_path`, `MovieFile.absolute_path`, and `Movie.folder_path` atomically so `MovieFile` never drifts from `TrackedLibraryFile`.
- `DownloadOrchestrationService.register_fallback_search_listener(...)`:
  - For `movies`, when a download fails (`download.failed`), `MoviesAcquisitionService` triggers an automatic fallback search for `failed.media_item_id` (excluding the newly blocklisted release) and delegates the next highest-ranked approved candidate if available.
