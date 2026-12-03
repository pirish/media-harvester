"""Strictly Read-Only eBook & Comic Probe Unit Tests (`T023`, `FR-008`, `SC-004`, Principle II)."""

from __future__ import annotations

import hashlib
import struct
import zipfile
from pathlib import Path

import pytest
from pypdf import PdfWriter

from media_harvester.media.books.ebook_probe import probe_ebook_file


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def create_valid_epub(
    target: Path,
    *,
    title: str = "Dune",
    author: str = "Frank Herbert",
    isbn: str = "9780441172719",
    language: str = "en",
    series: str | None = "Dune Chronicles",
    series_index: str | None = "1",
) -> Path:
    container_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        "<rootfiles>"
        '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
        "</rootfiles></container>"
    )
    series_meta = ""
    if series:
        series_meta += f'<meta name="calibre:series" content="{series}"/>'
    if series_index:
        series_meta += f'<meta name="calibre:series_index" content="{series_index}"/>'
    opf_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:title>{title}</dc:title>"
        f"<dc:creator>{author}</dc:creator>"
        f"<dc:language>{language}</dc:language>"
        f"<dc:identifier>urn:isbn:{isbn}</dc:identifier>"
        "<dc:publisher>Ace Books</dc:publisher>"
        f"{series_meta}"
        "</metadata><manifest/><spine/></package>"
    )
    with zipfile.ZipFile(target, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr("META-INF/container.xml", container_xml)
        zf.writestr("OEBPS/content.opf", opf_xml)
    return target


def create_valid_pdf(
    target: Path,
    *,
    title: str | None = "Designing Data-Intensive Applications",
    author: str | None = "Martin Kleppmann",
) -> Path:
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.add_blank_page(width=612, height=792)
    meta: dict[str, str] = {}
    if title:
        meta["/Title"] = title
    if author:
        meta["/Author"] = author
    if meta:
        writer.add_metadata(meta)
    with target.open("wb") as fh:
        writer.write(fh)
    return target


def create_valid_mobi(
    target: Path,
    *,
    title: str = "Foundation",
    author: str = "Isaac Asimov",
    isbn: str = "9780553293357",
    language: str = "en",
) -> Path:
    exth_entries = [
        (100, author.encode("utf-8")),
        (104, isbn.encode("utf-8")),
        (503, title.encode("utf-8")),
        (524, language.encode("utf-8")),
    ]
    exth_body = b"".join(struct.pack(">II", t, 8 + len(v)) + v for t, v in exth_entries)
    exth = b"EXTH" + struct.pack(">II", 12 + len(exth_body), len(exth_entries)) + exth_body

    mobi_len = 232
    full_name = title.encode("utf-8")
    rec0 = bytearray(16 + mobi_len + len(exth) + len(full_name))
    rec0[16:20] = b"MOBI"
    struct.pack_into(">I", rec0, 20, mobi_len)
    full_off = 16 + mobi_len + len(exth)
    struct.pack_into(">I", rec0, 84, full_off)
    struct.pack_into(">I", rec0, 88, len(full_name))
    struct.pack_into(">I", rec0, 92, 0x09)
    struct.pack_into(">I", rec0, 128, 0x40)  # EXTH flag
    rec0[16 + mobi_len : full_off] = exth
    rec0[full_off:] = full_name

    # PalmDB header (78 bytes) + 1 record entry (8 bytes)
    rec0_offset = 86
    hdr = bytearray(rec0_offset)
    hdr[0 : len(full_name[:31])] = full_name[:31]
    hdr[60:68] = b"BOOKMOBI"
    struct.pack_into(">H", hdr, 76, 1)
    struct.pack_into(">I", hdr, 78, rec0_offset)
    target.write_bytes(bytes(hdr) + bytes(rec0))
    return target


@pytest.mark.unit
@pytest.mark.asyncio
async def test_probe_valid_formats_and_sha256_immutability(tmp_path: Path) -> None:
    epub_path = create_valid_epub(tmp_path / "dune.epub")
    before_epub = _sha256(epub_path)
    res_epub = await probe_ebook_file(epub_path)
    assert res_epub.valid is True
    assert res_epub.format == "epub"
    assert res_epub.title == "Dune"
    assert res_epub.author == "Frank Herbert"
    assert res_epub.isbn13 == "9780441172719"
    assert res_epub.language == "en"
    assert res_epub.series_title == "Dune Chronicles"
    assert res_epub.series_position == "1"
    assert _sha256(epub_path) == before_epub

    pdf_path = create_valid_pdf(tmp_path / "ddia.pdf")
    before_pdf = _sha256(pdf_path)
    res_pdf = await probe_ebook_file(pdf_path)
    assert res_pdf.valid is True
    assert res_pdf.format == "pdf"
    assert res_pdf.title == "Designing Data-Intensive Applications"
    assert res_pdf.author == "Martin Kleppmann"
    assert res_pdf.page_count == 2
    assert _sha256(pdf_path) == before_pdf

    mobi_path = create_valid_mobi(tmp_path / "foundation.azw3")
    before_mobi = _sha256(mobi_path)
    res_mobi = await probe_ebook_file(mobi_path)
    assert res_mobi.valid is True
    assert res_mobi.format == "azw3"
    assert res_mobi.title == "Foundation"
    assert res_mobi.author == "Isaac Asimov"
    assert res_mobi.isbn13 == "9780553293357"
    assert res_mobi.language == "en"
    assert _sha256(mobi_path) == before_mobi

    cbz_path = tmp_path / "saga_01.cbz"
    with zipfile.ZipFile(cbz_path, "w") as zf:
        zf.writestr("001.jpg", b"\xff\xd8\xff\xe0fakejpeg")
        zf.writestr(
            "ComicInfo.xml",
            "<ComicInfo><Title>Saga #1</Title><Writer>Brian K. Vaughan</Writer>"
            "<Series>Saga</Series><Number>1</Number><LanguageISO>en</LanguageISO></ComicInfo>",
        )
    res_cbz = await probe_ebook_file(cbz_path)
    assert res_cbz.valid is True
    assert res_cbz.format == "cbz"
    assert res_cbz.title == "Saga #1"
    assert res_cbz.author == "Brian K. Vaughan"
    assert res_cbz.page_count == 1

    fb2_path = tmp_path / "crime.fb2"
    fb2_path.write_text(
        "<FictionBook><description><title-info>"
        "<book-title>Crime and Punishment</book-title>"
        "<author><first-name>Fyodor</first-name><last-name>Dostoevsky</last-name></author>"
        "<lang>ru</lang></title-info></description></FictionBook>",
        encoding="utf-8",
    )
    res_fb2 = await probe_ebook_file(fb2_path)
    assert res_fb2.valid is True
    assert res_fb2.title == "Crime and Punishment"
    assert res_fb2.language == "ru"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_probe_blocks_100_percent_of_corrupt_fixtures(tmp_path: Path) -> None:
    """SC-004: block malformed EPUBs, invalid PDF headers, empty archives & 0-byte files."""
    empty_file = tmp_path / "empty.epub"
    empty_file.write_bytes(b"")
    assert (await probe_ebook_file(empty_file)).valid is False

    bad_zip_epub = tmp_path / "corrupt.epub"
    bad_zip_epub.write_bytes(b"not a zip file at all")
    assert (await probe_ebook_file(bad_zip_epub)).valid is False

    missing_container = tmp_path / "no_container.epub"
    with zipfile.ZipFile(missing_container, "w") as zf:
        zf.writestr("hello.txt", "hi")
    assert (await probe_ebook_file(missing_container)).valid is False

    fake_pdf = tmp_path / "fake.pdf"
    fake_pdf.write_bytes(b"HTML<html>not a pdf</html>")
    assert (await probe_ebook_file(fake_pdf)).valid is False

    bad_mobi = tmp_path / "bad.azw3"
    bad_mobi.write_bytes(b"\x00" * 100)
    assert (await probe_ebook_file(bad_mobi)).valid is False

    empty_cbz = tmp_path / "no_images.cbz"
    with zipfile.ZipFile(empty_cbz, "w") as zf:
        zf.writestr("notes.txt", "no images here")
    assert (await probe_ebook_file(empty_cbz)).valid is False
