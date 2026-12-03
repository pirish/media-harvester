"""Books Naming Engine & Forbidden Sidecar Guardrails (`FR-009`, Principle II).

Supports:
- Hierarchical Author / Series / Book folder templates with automatic series-block collapsing
- Flat drop-in mode (`flat_folder_mode=True`) for Calibre auto-add, Kavita, and Komga
- Tokens: `{Author Name}`, `{Author SortName}`, `{Book Title}`, `{Book Series}`,
  `{Book SeriesPosition}`, `{Release Year}`, `{Edition}`, `{ISBN}`, `{Format}`, `{Language}`
- Strictly forbids `.opf`, `.nfo`, `.json`, and cover image sidecar extensions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from media_harvester.media.books.schemas import BooksNamingConfigDTO, BooksNamingPreviewResponse

FORBIDDEN_SIDECAR_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".opf",
        ".nfo",
        ".json",
        ".xml",
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
        ".gif",
        ".bmp",
        ".tbn",
        ".db",
    }
)

_ILLEGAL_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_MULTI_SPACE_RE = re.compile(r"\s{2,}")
_EMPTY_PARENS_RE = re.compile(r"\(\s*\)|\[\s*\]")
_LEADING_TRAILING_SEP_RE = re.compile(r"^[\s\-_.]+|[\s\-_.]+$")
_TOKEN_RE = re.compile(r"\{([^{}]+)\}")


def compute_author_sort_name(name: str) -> str:
    """Convert 'Frank Herbert' -> 'Herbert, Frank' cleanly."""
    cleaned = name.strip()
    if not cleaned or "," in cleaned:
        return cleaned
    parts = cleaned.split()
    if len(parts) < 2:
        return cleaned
    return f"{parts[-1]}, {' '.join(parts[:-1])}"


def sanitize_path_segment(segment: str, replacement: str = "-") -> str:
    """Sanitize a single path segment for safe cross-platform filesystem usage."""
    rep = replacement if replacement not in ("/", "\\") else "-"
    out = _ILLEGAL_CHARS_RE.sub(rep, segment)
    out = _EMPTY_PARENS_RE.sub("", out)
    out = _MULTI_SPACE_RE.sub(" ", out)
    out = _LEADING_TRAILING_SEP_RE.sub("", out)
    # Collapse dangling separator artifacts like " -  - " or "Messiah- (1969)"
    out = re.sub(r"\s*-\s*-\s*", " - ", out)
    out = re.sub(r"[-_.]+\s+\(", " (", out).strip(" .-")
    return out


def format_series_position(position: str | None) -> str:
    """Zero-pad integer series positions ('1' -> '01', '1.5' -> '01.5', '12' -> '12')."""
    if not position:
        return ""
    raw = position.strip().lstrip("#")
    if not raw:
        return ""
    if "." in raw:
        left, right = raw.split(".", 1)
        if left.isdigit():
            return f"{int(left):02d}.{right}"
        return raw
    if raw.isdigit():
        return f"{int(raw):02d}"
    return raw


@dataclass(frozen=True, slots=True)
class BookNamingContext:
    author_name: str
    book_title: str
    book_format: str
    author_sort_name: str | None = None
    book_series: str | None = None
    book_series_position: str | None = None
    release_year: int | None = None
    edition: str | None = None
    isbn: str | None = None
    language: str | None = None


def _build_token_map(ctx: BookNamingContext) -> dict[str, str]:
    sort_name = ctx.author_sort_name or compute_author_sort_name(ctx.author_name)
    pos_padded = format_series_position(ctx.book_series_position)
    fmt = ctx.book_format.lstrip(".").upper()
    lang = (ctx.language or "").strip().upper()
    return {
        "Author Name": ctx.author_name.strip(),
        "Author": ctx.author_name.strip(),
        "Author SortName": sort_name,
        "Book Title": ctx.book_title.strip(),
        "Title": ctx.book_title.strip(),
        "Book Series": (ctx.book_series or "").strip(),
        "Series": (ctx.book_series or "").strip(),
        "Book SeriesPosition": pos_padded,
        "SeriesPosition": pos_padded,
        "Release Year": str(ctx.release_year) if ctx.release_year else "",
        "Year": str(ctx.release_year) if ctx.release_year else "",
        "Edition": (ctx.edition or "").strip(),
        "ISBN": (ctx.isbn or "").strip(),
        "Format": fmt,
        "Quality Title": fmt,
        "Language": lang,
    }


def _render_template_segment(template: str, tokens: dict[str, str], replacement: str) -> str:
    def _sub(match: re.Match[str]) -> str:
        key = match.group(1).strip()
        if ":" in key:
            base_key, fmt_spec = key.split(":", 1)
            val = tokens.get(base_key.strip(), "")
            if not val:
                return ""
            if fmt_spec.strip().isdigit() and val.isdigit():
                return val.zfill(len(fmt_spec.strip()))
            return val
        return tokens.get(key, "")

    rendered = _TOKEN_RE.sub(_sub, template)
    return sanitize_path_segment(rendered, replacement=replacement)


def render_author_folder(
    config: BooksNamingConfigDTO,
    *,
    author_name: str,
    author_sort_name: str | None = None,
) -> str:
    if config.flat_folder_mode or not config.author_folder_format.strip():
        return ""
    ctx = BookNamingContext(
        author_name=author_name,
        author_sort_name=author_sort_name,
        book_title="",
        book_format="epub",
    )
    tokens = _build_token_map(ctx)
    parts: list[str] = []
    for raw_part in config.author_folder_format.replace("\\", "/").split("/"):
        cleaned = _render_template_segment(raw_part, tokens, config.illegal_char_replacement)
        if cleaned:
            parts.append(cleaned)
    return "/".join(parts)


def render_book_relative_path(
    config: BooksNamingConfigDTO,
    ctx: BookNamingContext,
) -> str:
    """Render relative destination path under the Books Root Folder."""
    ext = ctx.book_format.lstrip(".").lower()
    if f".{ext}" in FORBIDDEN_SIDECAR_EXTENSIONS:
        raise ValueError(f"Forbidden sidecar extension '.{ext}' cannot be rendered (Principle II).")

    tokens = _build_token_map(ctx)
    folder_segments: list[str] = []

    if not config.flat_folder_mode:
        if config.author_folder_format.strip():
            for part in config.author_folder_format.replace("\\", "/").split("/"):
                seg = _render_template_segment(part, tokens, config.illegal_char_replacement)
                if seg:
                    folder_segments.append(seg)
        if config.book_folder_format.strip():
            for part in config.book_folder_format.replace("\\", "/").split("/"):
                seg = _render_template_segment(part, tokens, config.illegal_char_replacement)
                if seg:
                    folder_segments.append(seg)

    stem = _render_template_segment(
        config.book_file_format or "{Book Title} - {Author Name}",
        tokens,
        config.illegal_char_replacement,
    )
    if not stem:
        stem = sanitize_path_segment(ctx.book_title, config.illegal_char_replacement) or "book"
    filename = f"{stem}.{ext}"
    return str(PurePosixPath(*folder_segments, filename))


def preview_books_naming(config: BooksNamingConfigDTO) -> BooksNamingPreviewResponse:
    """Generate live dry-run examples for standalone, series, and flat drop-in books."""
    warnings: list[str] = []
    if "{Book Title}" not in config.book_file_format and "{Title}" not in config.book_file_format:
        warnings.append("Book filename template omits {Book Title}; filenames may collide.")

    standalone = BookNamingContext(
        author_name="Andy Weir",
        book_title="Project Hail Mary",
        release_year=2021,
        edition="1st Edition",
        isbn="9780593135204",
        book_format="epub",
        language="en",
    )
    series_book = BookNamingContext(
        author_name="Frank Herbert",
        book_title="Dune Messiah",
        book_series="Dune Chronicles",
        book_series_position="2",
        release_year=1969,
        edition="Deluxe",
        isbn="9780441172696",
        book_format="epub",
        language="en",
    )
    flat_cfg = config.model_copy(update={"flat_folder_mode": True})

    return BooksNamingPreviewResponse(
        standalone_book_path=render_book_relative_path(config, standalone),
        series_book_path=render_book_relative_path(config, series_book),
        flat_dropin_path=render_book_relative_path(flat_cfg, series_book),
        warnings=warnings,
    )
