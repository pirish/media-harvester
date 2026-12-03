"""Strictly Read-Only eBook & Comic Structural & Embedded Metadata Probe (`FR-008`, Principle II).

NEVER opens files in write mode, NEVER rewrites embedded tags, NEVER creates sidecar files.
All filesystem and parsing work runs inside `asyncio.to_thread()` (Principle VII).

Supported formats:
- EPUB / KEPUB (`.epub`, `.kepub`): `zipfile` + `defusedxml` on `mimetype`, `container.xml`, OPF
- PDF (`.pdf`): `%PDF-` header + `pypdf.PdfReader` structural & `/Info`/XMP inspection
- MOBI / AZW3 (`.mobi`, `.azw3`, `.prc`): PalmDB + MOBI + EXTH read-only binary header parser
- CBZ (`.cbz`): `zipfile` image-entry verification + optional `ComicInfo.xml` via `defusedxml`
- CBR (`.cbr`): RAR4 / RAR5 magic-header & non-empty structural check
- FB2 (`.fb2`): `defusedxml` `<title-info>` extraction
- DJVU (`.djvu`), RTF (`.rtf`), TXT (`.txt`): structural header & readability checks
"""

from __future__ import annotations

import asyncio
import re
import struct
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from defusedxml import ElementTree as DefusedET
from pypdf import PdfReader

from media_harvester.core.decisions.specifications import canonicalize_language
from media_harvester.media.books.monitoring import normalize_isbn10, normalize_isbn13

_IMAGE_EXTS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"})
_ISBN_IN_TEXT_RE = re.compile(r"\b(97[89][-\s]?\d[-\s]?\d{2,7}[-\s]?\d{1,6}[-\s]?\d)\b")

# MOBI primary language ID -> ISO-639-1 map (subset of Palm/MOBI spec)
_MOBI_LANG_MAP: dict[int, str] = {
    0x09: "en",
    0x0A: "es",
    0x07: "de",
    0x0C: "fr",
    0x10: "it",
    0x16: "pt",
    0x19: "ru",
    0x11: "ja",
    0x04: "zh",
    0x13: "nl",
    0x15: "pl",
    0x1D: "sv",
    0x12: "ko",
}


@dataclass(slots=True)
class EbookProbeResult:
    """Strictly read-only structural validation & embedded metadata snapshot."""

    path: str
    format: str
    size_bytes: int
    valid: bool
    error: str | None = None
    title: str | None = None
    author: str | None = None
    isbn10: str | None = None
    isbn13: str | None = None
    asin: str | None = None
    language: str | None = None
    publisher: str | None = None
    series_title: str | None = None
    series_position: str | None = None
    page_count: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_metadata_dict(self) -> dict[str, Any]:
        return {
            "format": self.format,
            "size_bytes": self.size_bytes,
            "valid": self.valid,
            "error": self.error,
            "title": self.title,
            "author": self.author,
            "isbn10": self.isbn10,
            "isbn13": self.isbn13,
            "asin": self.asin,
            "language": self.language,
            "publisher": self.publisher,
            "series_title": self.series_title,
            "series_position": self.series_position,
            "page_count": self.page_count,
        }


def _detect_format(path: Path) -> str:
    lower_name = path.name.lower()
    if lower_name.endswith(".kepub.epub"):
        return "kepub"
    ext = path.suffix.lower().lstrip(".")
    if ext == "prc":
        return "mobi"
    return ext


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if "}" in tag else tag.lower()


def _extract_isbn_fields(values: list[str]) -> tuple[str | None, str | None]:
    i10: str | None = None
    i13: str | None = None
    for raw in values:
        if not raw:
            continue
        if i13 is None:
            cand13 = normalize_isbn13(raw)
            if cand13:
                i13 = cand13
        if i10 is None:
            cand10 = normalize_isbn10(raw)
            if cand10:
                i10 = cand10
        if i13 is None:
            m = _ISBN_IN_TEXT_RE.search(raw)
            if m:
                i13 = normalize_isbn13(m.group(1))
    return (i10, i13)


def _probe_epub(path: Path, fmt: str, size_bytes: int) -> EbookProbeResult:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = set(zf.namelist())
            if "mimetype" not in names or "META-INF/container.xml" not in names:
                return EbookProbeResult(
                    path=str(path),
                    format=fmt,
                    size_bytes=size_bytes,
                    valid=False,
                    error="EPUB missing required 'mimetype' or 'META-INF/container.xml'.",
                )
            mimetype_bytes = zf.read("mimetype").decode("ascii", errors="ignore").strip()
            if "epub" not in mimetype_bytes.lower():
                return EbookProbeResult(
                    path=str(path),
                    format=fmt,
                    size_bytes=size_bytes,
                    valid=False,
                    error=f"Invalid EPUB mimetype declaration: '{mimetype_bytes}'.",
                )
            container_xml = zf.read("META-INF/container.xml")
            c_root = DefusedET.fromstring(container_xml)
            opf_path: str | None = None
            for elem in c_root.iter():
                if _local_tag(elem.tag) == "rootfile":
                    opf_path = elem.attrib.get("full-path")
                    if opf_path:
                        break
            if not opf_path or opf_path not in names:
                return EbookProbeResult(
                    path=str(path),
                    format=fmt,
                    size_bytes=size_bytes,
                    valid=False,
                    error="EPUB container.xml does not reference a valid OPF package.",
                )
            opf_xml = zf.read(opf_path)
            opf_root = DefusedET.fromstring(opf_xml)

            title: str | None = None
            author: str | None = None
            language: str | None = None
            publisher: str | None = None
            series_title: str | None = None
            series_pos: str | None = None
            ident_values: list[str] = []

            for elem in opf_root.iter():
                tag = _local_tag(elem.tag)
                text = (elem.text or "").strip()
                if tag == "title" and text and not title:
                    title = text
                elif tag == "creator" and text and not author:
                    author = text
                elif tag == "language" and text and not language:
                    language = canonicalize_language(text)[0]
                elif tag == "publisher" and text and not publisher:
                    publisher = text
                elif tag == "identifier" and text:
                    ident_values.append(text)
                elif tag == "meta":
                    m_name = (elem.attrib.get("name") or elem.attrib.get("property") or "").lower()
                    m_content = (elem.attrib.get("content") or text).strip()
                    if m_name in ("calibre:series", "belongs-to-collection") and m_content:
                        series_title = m_content
                    elif m_name in ("calibre:series_index", "group-position") and m_content:
                        series_pos = m_content

            i10, i13 = _extract_isbn_fields(ident_values)
            return EbookProbeResult(
                path=str(path),
                format=fmt,
                size_bytes=size_bytes,
                valid=True,
                title=title,
                author=author,
                isbn10=i10,
                isbn13=i13,
                language=language,
                publisher=publisher,
                series_title=series_title,
                series_position=series_pos,
            )
    except (zipfile.BadZipFile, KeyError, DefusedET.ParseError, OSError, ValueError) as exc:
        return EbookProbeResult(
            path=str(path),
            format=fmt,
            size_bytes=size_bytes,
            valid=False,
            error=f"Corrupt or unreadable EPUB archive: {exc}",
        )


def _probe_pdf(path: Path, size_bytes: int) -> EbookProbeResult:
    try:
        with path.open("rb") as fh:
            header = fh.read(8)
        if not header.startswith(b"%PDF-"):
            return EbookProbeResult(
                path=str(path),
                format="pdf",
                size_bytes=size_bytes,
                valid=False,
                error="Invalid PDF file header (missing %PDF- signature).",
            )
        reader = PdfReader(str(path), strict=False)
        if reader.is_encrypted:
            return EbookProbeResult(
                path=str(path),
                format="pdf",
                size_bytes=size_bytes,
                valid=False,
                error="Encrypted/password-protected PDF cannot be verified.",
            )
        num_pages = len(reader.pages)
        if num_pages <= 0:
            return EbookProbeResult(
                path=str(path),
                format="pdf",
                size_bytes=size_bytes,
                valid=False,
                error="PDF contains zero readable pages.",
            )
        meta = reader.metadata
        title = str(meta.title).strip() if meta and meta.title else None
        author = str(meta.author).strip() if meta and meta.author else None
        subject = str(meta.subject).strip() if meta and meta.subject else ""
        lang: str | None = None
        if meta and "/Lang" in meta:
            raw_lang = str(meta.get("/Lang") or "").strip()
            if raw_lang:
                lang = canonicalize_language(raw_lang)[0]
        i10, i13 = _extract_isbn_fields([title or "", subject])
        return EbookProbeResult(
            path=str(path),
            format="pdf",
            size_bytes=size_bytes,
            valid=True,
            title=title or None,
            author=author or None,
            isbn10=i10,
            isbn13=i13,
            language=lang,
            page_count=num_pages,
        )
    except Exception as exc:
        return EbookProbeResult(
            path=str(path),
            format="pdf",
            size_bytes=size_bytes,
            valid=False,
            error=f"Corrupt or unreadable PDF document: {exc}",
        )


def _probe_mobi_azw3(path: Path, fmt: str, size_bytes: int) -> EbookProbeResult:
    """Strictly read-only PalmDB + MOBI + EXTH header parser."""
    try:
        with path.open("rb") as fh:
            data = fh.read(min(size_bytes, 262_144))
        if len(data) < 86:
            return EbookProbeResult(
                path=str(path),
                format=fmt,
                size_bytes=size_bytes,
                valid=False,
                error="MOBI/AZW3 file too small to contain PalmDB header.",
            )
        ident = data[60:68]
        if ident not in (b"BOOKMOBI", b"TEXtREAd"):
            return EbookProbeResult(
                path=str(path),
                format=fmt,
                size_bytes=size_bytes,
                valid=False,
                error=f"Invalid MOBI/AZW3 PalmDB signature: {ident!r}.",
            )
        pdb_name = data[0:32].split(b"\x00", 1)[0].decode("utf-8", errors="ignore").strip()
        num_records = struct.unpack(">H", data[76:78])[0]
        if num_records < 1 or len(data) < 78 + 8:
            return EbookProbeResult(
                path=str(path),
                format=fmt,
                size_bytes=size_bytes,
                valid=False,
                error="MOBI/AZW3 missing PalmDB record table.",
            )
        rec0_offset = struct.unpack(">I", data[78:82])[0]
        if rec0_offset >= len(data) or rec0_offset + 32 > len(data):
            return EbookProbeResult(
                path=str(path),
                format=fmt,
                size_bytes=size_bytes,
                valid=False,
                error="MOBI/AZW3 record 0 offset out of bounds.",
            )
        rec0 = data[rec0_offset:]
        title: str | None = pdb_name or None
        author: str | None = None
        publisher: str | None = None
        language: str | None = None
        asin: str | None = None
        isbn_candidates: list[str] = []

        if len(rec0) >= 132 and rec0[16:20] == b"MOBI":
            mobi_header_len = struct.unpack(">I", rec0[20:24])[0]
            full_name_off = struct.unpack(">I", rec0[84:88])[0]
            full_name_len = struct.unpack(">I", rec0[88:92])[0]
            if full_name_len > 0 and full_name_off + full_name_len <= len(rec0):
                parsed_full = (
                    rec0[full_name_off : full_name_off + full_name_len]
                    .decode("utf-8", errors="ignore")
                    .strip()
                )
                if parsed_full:
                    title = parsed_full
            locale = struct.unpack(">I", rec0[92:96])[0]
            primary_lang = locale & 0xFF
            if primary_lang in _MOBI_LANG_MAP:
                language = _MOBI_LANG_MAP[primary_lang]

            exth_flags = struct.unpack(">I", rec0[128:132])[0]
            exth_off = 16 + mobi_header_len
            if (
                (exth_flags & 0x40)
                and exth_off + 12 <= len(rec0)
                and rec0[exth_off : exth_off + 4] == b"EXTH"
            ):
                exth_count = struct.unpack(">I", rec0[exth_off + 8 : exth_off + 12])[0]
                cursor = exth_off + 12
                for _ in range(min(exth_count, 256)):
                    if cursor + 8 > len(rec0):
                        break
                    rec_type, rec_len = struct.unpack(">II", rec0[cursor : cursor + 8])
                    if rec_len < 8 or cursor + rec_len > len(rec0):
                        break
                    val = (
                        rec0[cursor + 8 : cursor + rec_len].decode("utf-8", errors="ignore").strip()
                    )
                    cursor += rec_len
                    if rec_type == 100 and val:
                        author = val
                    elif rec_type == 101 and val:
                        publisher = val
                    elif rec_type == 104 and val:
                        isbn_candidates.append(val)
                    elif rec_type in (113, 504) and val and not asin:
                        asin = val.upper()
                    elif rec_type == 503 and val:
                        title = val
                    elif rec_type == 524 and val:
                        language = canonicalize_language(val)[0]

        i10, i13 = _extract_isbn_fields(isbn_candidates)
        return EbookProbeResult(
            path=str(path),
            format=fmt,
            size_bytes=size_bytes,
            valid=True,
            title=title,
            author=author,
            isbn10=i10,
            isbn13=i13,
            asin=asin,
            language=language,
            publisher=publisher,
        )
    except Exception as exc:
        return EbookProbeResult(
            path=str(path),
            format=fmt,
            size_bytes=size_bytes,
            valid=False,
            error=f"Corrupt or unreadable MOBI/AZW3 file: {exc}",
        )


def _probe_cbz(path: Path, size_bytes: int) -> EbookProbeResult:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = zf.namelist()
            images = [n for n in names if Path(n).suffix.lower() in _IMAGE_EXTS]
            if not images:
                return EbookProbeResult(
                    path=str(path),
                    format="cbz",
                    size_bytes=size_bytes,
                    valid=False,
                    error="CBZ archive contains no readable image entries.",
                )
            title: str | None = None
            author: str | None = None
            series_title: str | None = None
            series_pos: str | None = None
            language: str | None = None
            comic_info_name = next(
                (n for n in names if Path(n).name.lower() == "comicinfo.xml"), None
            )
            if comic_info_name:
                try:
                    ci_root = DefusedET.fromstring(zf.read(comic_info_name))
                    for elem in ci_root:
                        tag = _local_tag(elem.tag)
                        text = (elem.text or "").strip()
                        if tag == "title" and text:
                            title = text
                        elif tag == "writer" and text:
                            author = text
                        elif tag == "series" and text:
                            series_title = text
                        elif tag == "number" and text:
                            series_pos = text
                        elif tag == "languageiso" and text:
                            language = canonicalize_language(text)[0]
                except DefusedET.ParseError:
                    pass
            return EbookProbeResult(
                path=str(path),
                format="cbz",
                size_bytes=size_bytes,
                valid=True,
                title=title,
                author=author,
                series_title=series_title,
                series_position=series_pos,
                language=language,
                page_count=len(images),
            )
    except (zipfile.BadZipFile, OSError) as exc:
        return EbookProbeResult(
            path=str(path),
            format="cbz",
            size_bytes=size_bytes,
            valid=False,
            error=f"Corrupt CBZ archive: {exc}",
        )


def _probe_cbr(path: Path, size_bytes: int) -> EbookProbeResult:
    try:
        with path.open("rb") as fh:
            header = fh.read(8)
        if header.startswith(b"Rar!\x1a\x07\x00") or header.startswith(b"Rar!\x1a\x07\x01\x00"):
            return EbookProbeResult(path=str(path), format="cbr", size_bytes=size_bytes, valid=True)
        return EbookProbeResult(
            path=str(path),
            format="cbr",
            size_bytes=size_bytes,
            valid=False,
            error="Invalid CBR/RAR archive signature.",
        )
    except OSError as exc:
        return EbookProbeResult(
            path=str(path),
            format="cbr",
            size_bytes=size_bytes,
            valid=False,
            error=f"Unreadable CBR file: {exc}",
        )


def _probe_fb2(path: Path, size_bytes: int) -> EbookProbeResult:
    try:
        raw = path.read_bytes()
        root = DefusedET.fromstring(raw)
        title: str | None = None
        author_parts: list[str] = []
        language: str | None = None
        isbn_vals: list[str] = []
        for elem in root.iter():
            tag = _local_tag(elem.tag)
            text = (elem.text or "").strip()
            if tag == "book-title" and text and not title:
                title = text
            elif tag in ("first-name", "last-name") and text and len(author_parts) < 2:
                author_parts.append(text)
            elif tag == "lang" and text and not language:
                language = canonicalize_language(text)[0]
            elif tag == "isbn" and text:
                isbn_vals.append(text)
        i10, i13 = _extract_isbn_fields(isbn_vals)
        return EbookProbeResult(
            path=str(path),
            format="fb2",
            size_bytes=size_bytes,
            valid=True,
            title=title,
            author=" ".join(author_parts) if author_parts else None,
            isbn10=i10,
            isbn13=i13,
            language=language,
        )
    except Exception as exc:
        return EbookProbeResult(
            path=str(path),
            format="fb2",
            size_bytes=size_bytes,
            valid=False,
            error=f"Invalid FB2 XML document: {exc}",
        )


def probe_ebook_file_sync(path: Path) -> EbookProbeResult:
    """Synchronously inspect an eBook or comic file strictly read-only."""
    fmt = _detect_format(path)
    if not path.exists() or not path.is_file():
        return EbookProbeResult(
            path=str(path),
            format=fmt,
            size_bytes=0,
            valid=False,
            error="File does not exist.",
        )
    size_bytes = path.stat().st_size
    if size_bytes == 0:
        return EbookProbeResult(
            path=str(path),
            format=fmt,
            size_bytes=0,
            valid=False,
            error="Empty (0-byte) eBook file rejected.",
        )

    if fmt in ("epub", "kepub"):
        return _probe_epub(path, fmt, size_bytes)
    if fmt == "pdf":
        return _probe_pdf(path, size_bytes)
    if fmt in ("mobi", "azw3"):
        return _probe_mobi_azw3(path, fmt, size_bytes)
    if fmt == "cbz":
        return _probe_cbz(path, size_bytes)
    if fmt == "cbr":
        return _probe_cbr(path, size_bytes)
    if fmt == "fb2":
        return _probe_fb2(path, size_bytes)
    if fmt == "djvu":
        with path.open("rb") as fh:
            hdr = fh.read(8)
        ok = hdr.startswith(b"AT&TFORM")
        return EbookProbeResult(
            path=str(path),
            format="djvu",
            size_bytes=size_bytes,
            valid=ok,
            error=None if ok else "Invalid DJVU magic header.",
        )
    if fmt == "rtf":
        with path.open("rb") as fh:
            hdr = fh.read(6)
        ok = hdr.startswith(b"{\\rtf")
        return EbookProbeResult(
            path=str(path),
            format="rtf",
            size_bytes=size_bytes,
            valid=ok,
            error=None if ok else "Invalid RTF header.",
        )
    if fmt == "txt":
        return EbookProbeResult(path=str(path), format="txt", size_bytes=size_bytes, valid=True)

    return EbookProbeResult(
        path=str(path),
        format=fmt,
        size_bytes=size_bytes,
        valid=False,
        error=f"Unsupported eBook format '.{fmt}'.",
    )


async def probe_ebook_file(path: Path) -> EbookProbeResult:
    """Async read-only eBook & comic probe executed inside `asyncio.to_thread()`."""
    return await asyncio.to_thread(probe_ebook_file_sync, path)
