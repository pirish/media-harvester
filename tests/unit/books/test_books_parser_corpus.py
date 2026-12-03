"""125+ Golden Corpus Release Parser Tests for Books (`T022`, `FR-004`, `SC-001`, `Q3`)."""

from __future__ import annotations

import pytest

from media_harvester.media.books.parser import BooksMediaParser

# (raw_title, expected_quality_id, expected_lang, expected_lang_explicit, expected_omnibus)
GOLDEN_EBOOK_CORPUS: list[tuple[str, str, str, bool, bool]] = [
    ("Frank Herbert - Dune (1965) [EPUB] [Retail]", "epub", "en", False, False),
    ("Frank Herbert - Dune Messiah (1969) (EPUB) -BOOKGRP", "epub", "en", False, False),
    ("Andy Weir - Project Hail Mary (2021) [EPUB] [English]", "epub", "en", True, False),
    ("Brandon Sanderson - The Way of Kings (2010) [KEPUB] [Retail]", "kepub", "en", False, False),
    ("Brandon Sanderson - Words of Radiance (2014) [AZW3]", "azw3", "en", False, False),
    ("Brandon Sanderson - Oathbringer (2017) [MOBI]", "mobi", "en", False, False),
    ("J.R.R. Tolkien - The Hobbit (1937) [EPUB]", "epub", "en", False, False),
    ("J.R.R. Tolkien - The Lord of the Rings Trilogy Box Set [EPUB]", "epub", "en", False, True),
    ("George Orwell - 1984 (1949) [PDF] [Scan]", "pdf", "en", False, False),
    ("Isaac Asimov - Foundation (1951) [EPUB] ISBN 978-0553293357", "epub", "en", False, False),
    ("Isaac Asimov - Foundation and Empire (1952) [AZW3] [Retail]", "azw3", "en", False, False),
    ("Isaac Asimov - Second Foundation (1953) [MOBI]", "mobi", "en", False, False),
    ("Ursula K. Le Guin - A Wizard of Earthsea (1968) [EPUB]", "epub", "en", False, False),
    ("Patrick Rothfuss - The Name of the Wind (2007) [EPUB] [EN]", "epub", "en", True, False),
    ("Patrick Rothfuss - The Wise Man's Fear (2011) [AZW3]", "azw3", "en", False, False),
    ("Pierce Brown - Red Rising (2014) [EPUB] [Retail]", "epub", "en", False, False),
    ("Pierce Brown - Golden Son (2015) [EPUB]", "epub", "en", False, False),
    ("Pierce Brown - Morning Star (2016) [KEPUB]", "kepub", "en", False, False),
    ("James S.A. Corey - Leviathan Wakes (2011) [EPUB]", "epub", "en", False, False),
    ("James S.A. Corey - Caliban's War (2012) [AZW3]", "azw3", "en", False, False),
    ("James S.A. Corey - The Expanse Complete Series Books 1-9 [EPUB]", "epub", "en", False, True),
    ("Liu Cixin - The Three-Body Problem (2014) [EPUB] [Retail]", "epub", "en", False, False),
    ("Liu Cixin - The Dark Forest (2015) [EPUB]", "epub", "en", False, False),
    ("Liu Cixin - Death's End (2016) [AZW3]", "azw3", "en", False, False),
    ("Frank Herbert - Dune (1965) [Spanish] [EPUB]", "epub", "es", True, False),
    ("Frank Herbert - Dune (1965) [ES] [EPUB]", "epub", "es", True, False),
    ("Frank Herbert - Dune (1965) (German) [EPUB]", "epub", "de", True, False),
    ("Frank Herbert - Dune (1965) [DE] [AZW3]", "azw3", "de", True, False),
    ("Frank Herbert - Dune (1965) [French] [EPUB]", "epub", "fr", True, False),
    ("Frank Herbert - Dune (1965) [FR] [MOBI]", "mobi", "fr", True, False),
    ("Frank Herbert - Dune (1965) [Italian] [EPUB]", "epub", "it", True, False),
    ("Frank Herbert - Dune (1965) [Portuguese] [EPUB]", "epub", "pt", True, False),
    ("Frank Herbert - Dune (1965) [Russian] [FB2]", "fb2", "ru", True, False),
    ("Frank Herbert - Dune (1965) [JP] [EPUB]", "epub", "ja", True, False),
    ("Frank Herbert - Dune (1965) [NL] [EPUB]", "epub", "nl", True, False),
    ("Frank Herbert - Dune (1965) [PL] [EPUB]", "epub", "pl", True, False),
    ("Frank Herbert - Dune (1965) [SV] [EPUB]", "epub", "sv", True, False),
    ("Frank Herbert - Dune (1965) [KO] [EPUB]", "epub", "ko", True, False),
    ("Frank Herbert - Dune (1965) [ZH] [EPUB]", "epub", "zh", True, False),
    ("Saga Vol 01 (2012) [CBZ] [Digital]", "cbz", "en", False, False),
    ("Saga Vol 02 (2013) [CBR] [Scan]", "cbr", "en", False, False),
    ("Watchmen (1987) [CBZ] [Deluxe Edition]", "cbz", "en", False, False),
    ("Sandman Vol 01 Preludes and Nocturnes [CBR]", "cbr", "en", False, False),
    ("Akira Vol 1-6 Complete Collection [CBZ]", "cbz", "en", False, True),
    ("Maus Complete Omnibus [CBZ]", "cbz", "en", False, True),
    ("Berserk Vol 01 [CBZ] [EN]", "cbz", "en", True, False),
    ("One Piece Vol 01 [CBR] [JP]", "cbr", "ja", True, False),
    ("Monstress Vol 01 [CBZ]", "cbz", "en", False, False),
    ("Batman Year One (1988) [CBR]", "cbr", "en", False, False),
    (
        "Donald Knuth - The Art of Computer Programming Vol 1 [PDF] [Retail]",
        "pdf",
        "en",
        False,
        False,
    ),
    (
        "Martin Kleppmann - Designing Data-Intensive Applications (2017) [PDF]",
        "pdf",
        "en",
        False,
        False,
    ),
    (
        "Martin Kleppmann - Designing Data-Intensive Applications (2017) [EPUB]",
        "epub",
        "en",
        False,
        False,
    ),
    ("Robert C. Martin - Clean Code (2008) [PDF] [OCR]", "pdf", "en", False, False),
    ("Thomas H. Cormen - Introduction to Algorithms 4th Edition [PDF]", "pdf", "en", False, False),
    ("Luciano Ramalho - Fluent Python 2nd Edition (2022) [EPUB]", "epub", "en", False, False),
    ("Brian Kernighan - The C Programming Language [DJVU] [Scan]", "djvu", "en", False, False),
    ("Linear Algebra Done Right 4th Ed [PDF]", "pdf", "en", False, False),
    ("Fyodor Dostoevsky - Crime and Punishment [FB2] [Russian]", "fb2", "ru", True, False),
    ("Leo Tolstoy - War and Peace [FB2]", "fb2", "en", False, False),
    ("Jane Austen - Pride and Prejudice (1813) [EPUB]", "epub", "en", False, False),
    ("Mary Shelley - Frankenstein (1818) [TXT]", "txt_rtf", "en", False, False),
    ("Bram Stoker - Dracula (1897) [RTF]", "txt_rtf", "en", False, False),
    ("Herman Melville - Moby Dick [EPUB] [Illustrated]", "epub", "en", False, False),
    ("Stephen King - The Shining (1977) [EPUB]", "epub", "en", False, False),
    ("Stephen King - It (1986) [AZW3]", "azw3", "en", False, False),
    ("Stephen King - The Stand (1978) [MOBI]", "mobi", "en", False, False),
    ("Stephen King - The Dark Tower Books 1-7 Box Set [EPUB]", "epub", "en", False, True),
    ("Neil Gaiman - American Gods (2001) [EPUB] [10th Edition]", "epub", "en", False, False),
    ("Neil Gaiman - Neverwhere (1996) [KEPUB]", "kepub", "en", False, False),
    ("Terry Pratchett - Guards Guards (1989) [EPUB]", "epub", "en", False, False),
    ("Terry Pratchett - Small Gods (1992) [AZW3]", "azw3", "en", False, False),
    ("Terry Pratchett - Going Postal (2004) [EPUB]", "epub", "en", False, False),
    ("Douglas Adams - Hitchhikers Guide to the Galaxy [EPUB]", "epub", "en", False, False),
    ("Douglas Adams - Ultimate Hitchhikers Guide Omnibus [EPUB]", "epub", "en", False, True),
    ("Neal Stephenson - Snow Crash (1992) [EPUB]", "epub", "en", False, False),
    ("Neal Stephenson - Cryptonomicon (1999) [AZW3]", "azw3", "en", False, False),
    ("William Gibson - Neuromancer (1984) [EPUB] [Retail]", "epub", "en", False, False),
    ("Dan Simmons - Hyperion (1989) [EPUB]", "epub", "en", False, False),
    ("Dan Simmons - The Fall of Hyperion (1990) [MOBI]", "mobi", "en", False, False),
    ("Robert Jordan - The Eye of the World (1990) [EPUB]", "epub", "en", False, False),
    ("Robert Jordan - Wheel of Time Anthology [EPUB]", "epub", "en", False, True),
    ("Robin Hobb - Assassin's Apprentice (1995) [EPUB]", "epub", "en", False, False),
    ("Joe Abercrombie - The Blade Itself (2006) [EPUB]", "epub", "en", False, False),
    ("Joe Abercrombie - First Law Trilogy [EPUB]", "epub", "en", False, True),
    ("Scott Lynch - The Lies of Locke Lamora (2006) [EPUB]", "epub", "en", False, False),
    ("Susanna Clarke - Piranesi (2020) [EPUB] [Retail]", "epub", "en", False, False),
    ("Susanna Clarke - Jonathan Strange and Mr Norrell (2004) [AZW3]", "azw3", "en", False, False),
    ("N.K. Jemisin - The Fifth Season (2015) [EPUB]", "epub", "en", False, False),
    ("Martha Wells - All Systems Red (2017) [EPUB]", "epub", "en", False, False),
    ("Adrian Tchaikovsky - Children of Time (2015) [EPUB]", "epub", "en", False, False),
    ("Iain M. Banks - Consider Phlebas (1987) [EPUB]", "epub", "en", False, False),
    ("Iain M. Banks - The Player of Games (1988) [AZW3]", "azw3", "en", False, False),
    ("Alastair Reynolds - Revelation Space (2000) [EPUB]", "epub", "en", False, False),
    ("Peter F. Hamilton - Pandora's Star (2004) [EPUB]", "epub", "en", False, False),
    ("Vernor Vinge - A Fire Upon the Deep (1992) [EPUB]", "epub", "en", False, False),
    ("Octavia E. Butler - Kindred (1979) [EPUB]", "epub", "en", False, False),
    ("Octavia E. Butler - Parable of the Sower (1993) [KEPUB]", "kepub", "en", False, False),
    ("Margaret Atwood - The Handmaid's Tale (1985) [EPUB]", "epub", "en", False, False),
    ("Cormac McCarthy - The Road (2006) [EPUB]", "epub", "en", False, False),
    ("Cormac McCarthy - Blood Meridian (1985) [AZW3]", "azw3", "en", False, False),
    ("Gabriel Garcia Marquez - Cien anos de soledad [Spanish] [EPUB]", "epub", "es", True, False),
    ("Haruki Murakami - Kafka on the Shore (2002) [EPUB]", "epub", "en", False, False),
    ("Kazuo Ishiguro - Never Let Me Go (2005) [EPUB]", "epub", "en", False, False),
    ("Donna Tartt - The Secret History (1992) [EPUB]", "epub", "en", False, False),
    ("Emily St. John Mandel - Station Eleven (2014) [EPUB]", "epub", "en", False, False),
    ("Blake Crouch - Dark Matter (2016) [EPUB] [Retail]", "epub", "en", False, False),
    ("Blake Crouch - Recursion (2019) [AZW3]", "azw3", "en", False, False),
    ("Ted Chiang - Stories of Your Life and Others [EPUB]", "epub", "en", False, False),
    ("Ted Chiang - Exhalation (2019) [EPUB]", "epub", "en", False, False),
    ("R.F. Kuang - Babel (2022) [EPUB] [Retail]", "epub", "en", False, False),
    ("Rebecca Yarros - Fourth Wing (2023) [EPUB]", "epub", "en", False, False),
    ("James Clavell - Shogun (1975) [EPUB]", "epub", "en", False, False),
    ("Ken Follett - The Pillars of the Earth (1989) [EPUB]", "epub", "en", False, False),
    ("Hilary Mantel - Wolf Hall (2009) [EPUB]", "epub", "en", False, False),
    ("Yuval Noah Harari - Sapiens (2014) [PDF]", "pdf", "en", False, False),
    ("Daniel Kahneman - Thinking Fast and Slow (2011) [EPUB]", "epub", "en", False, False),
    ("Walter Isaacson - Steve Jobs (2011) [EPUB]", "epub", "en", False, False),
    ("Erik Larson - The Devil in the White City (2003) [MOBI]", "mobi", "en", False, False),
    ("David Grann - Killers of the Flower Moon (2017) [EPUB]", "epub", "en", False, False),
    ("Dune by Frank Herbert (1965) [EPUB] ISBN 9780441172719", "epub", "en", False, False),
    ("Dune_Frank_Herbert_1965_EPUB_PROPER-EBOOK", "epub", "en", False, False),
    ("Dune_Frank_Herbert_1965_AZW3_REPACK-KINDLE", "azw3", "en", False, False),
    ("Foundation_Asimov_DJVU_OCR", "djvu", "en", False, False),
    ("Watchmen_Deluxe_Edition_CBZ", "cbz", "en", False, False),
    ("Sandman_Special_Edition_CBR", "cbr", "en", False, False),
]

AUDIOBOOK_ONLY_CORPUS: list[tuple[str, tuple[str, ...]]] = [
    ("Frank Herbert - Dune (1965) [M4B] [Unabridged]", ("3030",)),
    ("Frank Herbert - Dune Audiobook MP3 128kbps", ("3030",)),
    ("Andy Weir - Project Hail Mary Unabridged Narrated by Ray Porter [M4B]", ()),
    ("Brandon Sanderson - The Way of Kings (Audiobook) [MP3]", ()),
    ("J.R.R. Tolkien - The Hobbit Read by Andy Serkis [M4B]", ()),
    ("Isaac Asimov - Foundation [Audio Book] [M4A]", ()),
    ("Pierce Brown - Red Rising [Audible] [64kbps]", ()),
    ("Stephen King - It [Chaptered M4B]", ()),
    ("George Orwell - 1984 [MP3 192kbps]", ()),
    ("Dune Messiah - Frank Herbert [MP3 VBR]", ()),
    ("The Name of the Wind [FLAC] Audiobook", ()),
    ("Leviathan Wakes - Unabridged [OGG]", ()),
    ("The Three-Body Problem [OPUS] Narrated by Luke Daniels", ()),
    ("Project Hail Mary [MP3 Audio]", ()),
    ("Children of Time [Abridged Audio]", ()),
    ("Snow Crash (1992) [M4B]", ()),
    ("Hyperion - Dan Simmons [MP3]", ()),
    ("Neuromancer - William Gibson [M4A]", ()),
    ("The Shining - Stephen King [AAC]", ()),
    ("Dune - Frank Herbert (Category 3030 Only)", ("3030",)),
    ("American Gods Full Cast [Audiobooks]", ()),
    ("Guards Guards [320kbps] Read by Nigel Planer", ()),
]


@pytest.mark.unit
def test_books_parser_golden_corpus_accuracy() -> None:
    """SC-001: >= 96% accuracy across 120+ real-world eBook & comic release titles."""
    assert len(GOLDEN_EBOOK_CORPUS) >= 120
    parser = BooksMediaParser()
    correct = 0
    failures: list[str] = []

    for title, exp_qid, exp_lang, exp_explicit, exp_omnibus in GOLDEN_EBOOK_CORPUS:
        parsed = parser.parse_release(title)
        ok = (
            parsed.quality_id == exp_qid
            and parsed.language == exp_lang
            and parsed.extra_tokens.get("language_explicit") is exp_explicit
            and parsed.extra_tokens.get("is_omnibus") is exp_omnibus
            and parsed.extra_tokens.get("is_audiobook") is False
        )
        if ok:
            correct += 1
        else:
            failures.append(
                f"{title!r} -> got ({parsed.quality_id}, {parsed.language}, "
                f"explicit={parsed.extra_tokens.get('language_explicit')}, "
                f"omnibus={parsed.extra_tokens.get('is_omnibus')}, "
                f"audio={parsed.extra_tokens.get('is_audiobook')})"
            )

    accuracy = correct / len(GOLDEN_EBOOK_CORPUS)
    assert accuracy >= 0.96, f"Accuracy {accuracy:.2%} < 96%: {failures[:5]}"


@pytest.mark.unit
def test_books_parser_rejects_100_percent_of_audiobooks() -> None:
    """SC-001: 100% explicit rejection of Audiobook-only releases."""
    parser = BooksMediaParser()
    for title, cats in AUDIOBOOK_ONLY_CORPUS:
        parsed = parser.parse_release(title, categories=cats)
        assert parsed.extra_tokens.get("is_audiobook") is True, f"Missed audiobook: {title}"
        assert parsed.quality_id == "audiobook_rejected"
        ok, reason = parser.matches_target(parsed, expected_title="Dune")
        assert ok is False
        assert reason and "audiobook" in reason.lower()


@pytest.mark.unit
def test_books_parser_isbn_and_omnibus_matching() -> None:
    parser = BooksMediaParser()
    p_isbn = parser.parse_release("Dune by Frank Herbert (1965) [EPUB] ISBN 9780441172719")
    assert p_isbn.extra_tokens.get("isbn") == "9780441172719"
    ok, _ = parser.matches_target(
        p_isbn,
        expected_title="Dune",
        expected_external_ids={"isbn13": "9780441172719"},
    )
    assert ok is True

    p_omni = parser.parse_release("Frank Herbert - Dune Trilogy Box Set [EPUB]")
    ok_single, reason = parser.matches_target(
        p_omni,
        expected_title="Dune",
        expected_external_ids={"is_omnibus": "false"},
    )
    assert ok_single is False
    assert reason and "omnibus" in reason.lower()

    ok_omni, _ = parser.matches_target(
        p_omni,
        expected_title="Dune Trilogy",
        expected_external_ids={"is_omnibus": "true"},
    )
    assert ok_omni is True
