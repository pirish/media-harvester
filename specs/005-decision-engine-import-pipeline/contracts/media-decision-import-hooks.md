# Media Domain Extension Hooks: `MediaParser` & `ImportStrategy`

**Feature**: `005-decision-engine-import-pipeline`  
**Scope**: Public Python Protocols exposed on `MediaModule` so domain modules `006` (Movies), `007` (Audiobooks), `008` (TV), `009` (Music), and `010` (Books) plug cleanly into the shared Decision Engine and Safe File Import Pipeline without modifying core code (Constitution Principles IV & V).

---

## 1. `MediaParser` Protocol

```python
class ParsedReleaseInfo(BaseModel):
    media_type: MediaType
    raw_title: str
    normalized_title: str
    quality_id: str                 # Matches a QualityDefinition.quality_id or "unknown"
    quality_title: str
    source: str | None = None       # e.g., "bluray", "webdl", "flac", "m4b", "epub"
    resolution: str | None = None   # e.g., "2160p", "1080p", "720p"
    codec: str | None = None        # e.g., "x265", "x264", "av1", "flac", "mp3", "aac"
    edition: str | None = None      # e.g., "Director's Cut", "IMAX", "Unabridged"
    release_group: str | None = None
    language: str = "english"
    year: int | None = None
    is_proper: bool = False
    is_repack: bool = False
    quality_modifier: str | None = None  # e.g., "remux", "cam", "ts", "24bit"
    extra_tokens: dict[str, Any] = Field(default_factory=dict)

@runtime_checkable
class MediaParser(Protocol):
    media_type: MediaType

    def parse_release(self, title: str, *, categories: Sequence[str] = ()) -> ParsedReleaseInfo:
        """Deterministically parse a release title into canonical quality and trait tokens."""
        ...

    def matches_target(
        self,
        parsed: ParsedReleaseInfo,
        *,
        expected_title: str | None = None,
        expected_year: int | None = None,
        expected_external_ids: Mapping[str, str] | None = None,
    ) -> tuple[bool, str | None]:
        """Return (is_match, mismatch_reason) for EntityMatchSpecification."""
        ...
```

### Baseline Behavior (Feature 005)
- `BaselineMediaParser` implements `MediaParser` for all 5 domains with clean, deterministic regex/token rules so Feature `005` works out-of-the-box for Movies, Audiobooks, TV, Music, and Books.
- Domain modules `006`–`010` MAY override `MediaModule.get_media_parser()` to supply domain-specialized parsers (e.g., S01E02 multi-episode parsing, ISBN/ASIN matching, audio bitrate/channel parsing).

---

## 2. `ImportStrategy` Protocol

```python
class FileClassification(BaseModel):
    source_path: Path
    kind: Literal["media", "sample", "junk", "archive", "suspicious", "unsupported"]
    reason: str | None = None
    size_bytes: int

@runtime_checkable
class ImportStrategy(Protocol):
    media_type: MediaType

    def classify_file(
        self,
        path: Path,
        *,
        size_bytes: int,
        allowed_extensions: Sequence[str],
        ignore_samples: bool = True,
    ) -> FileClassification:
        """Classify a local file read-only without mutating bytes or writing sidecars."""
        ...

    def build_naming_tokens(
        self,
        *,
        parsed: ParsedReleaseInfo,
        title: str,
        year: int | None = None,
        custom_formats: Sequence[str] = (),
        extra_tokens: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Build the flat token dictionary consumed by NamingTemplateEngine."""
        ...
```

### Mandatory Constitutional Guarantees (Principles I, II, VI)
1. Implementations MUST inspect files **read-only** (filename, extension, size, basic header checks only) and MUST NEVER write sidecar metadata files (`.nfo`, `.opf`, `.json`, artwork) or rewrite embedded tags.
2. Suspicious executable/script extensions (`.exe`, `.bat`, `.cmd`, `.sh`, `.lnk`, `.scr`, `.msi`, `.vbs`, `.ps1`, `.dll`) MUST always be classified as `"suspicious"` and never imported.
3. Archive extensions (`.rar`, `.r00`, `.zip`, `.7z`, `.tar`, `.gz`) MUST be classified as `"archive"` so the importer triggers `manual_import_required` rather than silently ignoring or unpacking them.
4. Sample files (e.g., path containing `/sample/` or filename matching `sample` below domain size threshold) MUST be classified as `"sample"` when `ignore_samples=True`.
