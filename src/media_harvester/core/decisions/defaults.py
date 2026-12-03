"""Starter Quality Definitions, default Quality Profiles, Naming Configs & Import Settings.

Seeded strictly for enabled media domains (Constitution Principle III & IV).
"""

from __future__ import annotations

from dataclasses import dataclass

from media_harvester.core.config import MediaType
from media_harvester.core.decisions.models import QualityProfileItemDTO, SizingMode
from media_harvester.core.importing.models import ColonReplacementMode


@dataclass(frozen=True, slots=True)
class QualityDefSeed:
    quality_id: str
    title: str
    rank: int
    sizing_mode: SizingMode
    fallback_runtime_minutes: float | None
    min_size: float
    preferred_size: float
    max_size: float


@dataclass(frozen=True, slots=True)
class QualityProfileSeed:
    name: str
    cutoff_quality_id: str
    allowed_quality_ids: tuple[str, ...]
    upgrade_allowed: bool = True
    preferred_protocol: str = "usenet"
    is_default: bool = False


@dataclass(frozen=True, slots=True)
class NamingSeed:
    folder_format: str
    file_format: str
    colon_replacement: ColonReplacementMode = "space_dash"


@dataclass(frozen=True, slots=True)
class ImportSettingsSeed:
    allowed_extensions: tuple[str, ...]
    min_free_space_mb: int = 500
    use_hardlinks: bool = True
    recycle_bin_cleanup_days: int = 0  # Disabled by default (Clarification Q4)
    ignore_samples: bool = True


STARTER_QUALITY_DEFINITIONS: dict[MediaType, tuple[QualityDefSeed, ...]] = {
    "movies": (
        QualityDefSeed("workprint", "Workprint", 5, "mb_per_minute", 110.0, 0.0, 0.0, 25.0),
        QualityDefSeed("cam", "CAM", 10, "mb_per_minute", 110.0, 0.0, 0.0, 30.0),
        QualityDefSeed("telesync", "Telesync", 15, "mb_per_minute", 110.0, 0.0, 0.0, 35.0),
        QualityDefSeed("telecine", "Telecine", 18, "mb_per_minute", 110.0, 0.0, 0.0, 40.0),
        QualityDefSeed("sdtv", "SDTV", 20, "mb_per_minute", 110.0, 2.0, 10.0, 35.0),
        QualityDefSeed("dvd", "DVD", 22, "mb_per_minute", 110.0, 3.0, 15.0, 50.0),
        QualityDefSeed("webrip_480p", "WEBRip-480p", 25, "mb_per_minute", 110.0, 3.0, 15.0, 50.0),
        QualityDefSeed("webdl_480p", "WEBDL-480p", 28, "mb_per_minute", 110.0, 3.0, 18.0, 55.0),
        QualityDefSeed("hdtv_720p", "HDTV-720p", 30, "mb_per_minute", 110.0, 5.0, 25.0, 75.0),
        QualityDefSeed("webrip_720p", "WEBRip-720p", 32, "mb_per_minute", 110.0, 5.0, 28.0, 80.0),
        QualityDefSeed("webdl_720p", "WEBDL-720p", 35, "mb_per_minute", 110.0, 5.0, 30.0, 80.0),
        QualityDefSeed("bluray_720p", "Bluray-720p", 40, "mb_per_minute", 110.0, 10.0, 50.0, 120.0),
        QualityDefSeed("hdtv_1080p", "HDTV-1080p", 45, "mb_per_minute", 110.0, 12.0, 55.0, 140.0),
        QualityDefSeed(
            "webrip_1080p", "WEBRip-1080p", 48, "mb_per_minute", 110.0, 14.0, 65.0, 160.0
        ),
        QualityDefSeed("webdl_1080p", "WEBDL-1080p", 50, "mb_per_minute", 110.0, 15.0, 70.0, 160.0),
        QualityDefSeed(
            "bluray_1080p", "Bluray-1080p", 60, "mb_per_minute", 110.0, 25.0, 110.0, 250.0
        ),
        QualityDefSeed(
            "remux_1080p", "Remux-1080p", 70, "mb_per_minute", 110.0, 120.0, 280.0, 450.0
        ),
        QualityDefSeed(
            "webrip_2160p", "WEBRip-2160p", 75, "mb_per_minute", 110.0, 45.0, 170.0, 350.0
        ),
        QualityDefSeed(
            "webdl_2160p", "WEBDL-2160p", 80, "mb_per_minute", 110.0, 50.0, 180.0, 350.0
        ),
        QualityDefSeed(
            "bluray_2160p", "Bluray-2160p", 90, "mb_per_minute", 110.0, 80.0, 260.0, 500.0
        ),
        QualityDefSeed(
            "remux_2160p", "Remux-2160p", 100, "mb_per_minute", 110.0, 250.0, 600.0, 0.0
        ),
    ),
    "tv": (
        QualityDefSeed("sdtv", "SDTV", 10, "mb_per_minute", 45.0, 2.0, 10.0, 35.0),
        QualityDefSeed("dvd", "DVD", 12, "mb_per_minute", 45.0, 3.0, 15.0, 50.0),
        QualityDefSeed("webrip_480p", "WEBRip-480p", 15, "mb_per_minute", 45.0, 3.0, 15.0, 50.0),
        QualityDefSeed("webdl_480p", "WEBDL-480p", 18, "mb_per_minute", 45.0, 3.0, 18.0, 55.0),
        QualityDefSeed("hdtv_720p", "HDTV-720p", 20, "mb_per_minute", 45.0, 5.0, 22.0, 70.0),
        QualityDefSeed("webrip_720p", "WEBRip-720p", 22, "mb_per_minute", 45.0, 5.0, 24.0, 75.0),
        QualityDefSeed("webdl_720p", "WEBDL-720p", 25, "mb_per_minute", 45.0, 5.0, 25.0, 75.0),
        QualityDefSeed("bluray_720p", "Bluray-720p", 30, "mb_per_minute", 45.0, 10.0, 45.0, 110.0),
        QualityDefSeed("hdtv_1080p", "HDTV-1080p", 35, "mb_per_minute", 45.0, 10.0, 50.0, 130.0),
        QualityDefSeed(
            "webrip_1080p", "WEBRip-1080p", 38, "mb_per_minute", 45.0, 12.0, 60.0, 145.0
        ),
        QualityDefSeed("webdl_1080p", "WEBDL-1080p", 40, "mb_per_minute", 45.0, 15.0, 65.0, 150.0),
        QualityDefSeed(
            "bluray_1080p", "Bluray-1080p", 50, "mb_per_minute", 45.0, 25.0, 110.0, 250.0
        ),
        QualityDefSeed(
            "remux_1080p", "Remux-1080p", 55, "mb_per_minute", 45.0, 100.0, 250.0, 420.0
        ),
        QualityDefSeed("hdtv_2160p", "HDTV-2160p", 58, "mb_per_minute", 45.0, 40.0, 150.0, 320.0),
        QualityDefSeed(
            "webrip_2160p", "WEBRip-2160p", 59, "mb_per_minute", 45.0, 45.0, 170.0, 340.0
        ),
        QualityDefSeed("webdl_2160p", "WEBDL-2160p", 60, "mb_per_minute", 45.0, 50.0, 180.0, 350.0),
        QualityDefSeed(
            "bluray_2160p", "Bluray-2160p", 70, "mb_per_minute", 45.0, 80.0, 260.0, 500.0
        ),
        QualityDefSeed("remux_2160p", "Remux-2160p", 80, "mb_per_minute", 45.0, 220.0, 550.0, 0.0),
    ),
    "audiobooks": (
        QualityDefSeed("mp3_64", "MP3-64", 10, "mb_per_hour", 600.0, 12.0, 28.0, 60.0),
        QualityDefSeed("ogg_vorbis", "OGG-Vorbis", 15, "mb_per_hour", 600.0, 18.0, 42.0, 90.0),
        QualityDefSeed("mp3_128", "MP3-128", 20, "mb_per_hour", 600.0, 25.0, 58.0, 110.0),
        QualityDefSeed("aac_m4a", "AAC-M4A", 25, "mb_per_hour", 600.0, 22.0, 55.0, 120.0),
        QualityDefSeed("mp3_192", "MP3-192", 30, "mb_per_hour", 600.0, 40.0, 86.0, 160.0),
        QualityDefSeed("opus", "OPUS", 35, "mb_per_hour", 600.0, 14.0, 40.0, 120.0),
        QualityDefSeed("mp3_320", "MP3-320", 40, "mb_per_hour", 600.0, 60.0, 144.0, 250.0),
        QualityDefSeed("m4b_hq", "M4B", 50, "mb_per_hour", 600.0, 20.0, 64.0, 260.0),
        QualityDefSeed(
            "m4b_chaptered", "M4B-Chaptered", 60, "mb_per_hour", 600.0, 20.0, 68.0, 280.0
        ),
        QualityDefSeed(
            "flac_audiobook", "FLAC-Lossless", 70, "mb_per_hour", 600.0, 120.0, 320.0, 0.0
        ),
    ),
    "music": (
        QualityDefSeed("mp3_192", "MP3-192", 10, "mb_per_minute", 45.0, 0.8, 1.4, 2.5),
        QualityDefSeed("ogg_vorbis", "OGG-Vorbis", 15, "mb_per_minute", 45.0, 0.8, 1.6, 3.0),
        QualityDefSeed("mp3_v2", "MP3-V2", 20, "mb_per_minute", 45.0, 0.9, 1.5, 2.8),
        QualityDefSeed("aac_256", "AAC-256", 25, "mb_per_minute", 45.0, 1.2, 1.9, 3.2),
        QualityDefSeed("mp3_v0", "MP3-V0", 30, "mb_per_minute", 45.0, 1.2, 1.9, 3.5),
        QualityDefSeed("mp3_320", "MP3-320", 40, "mb_per_minute", 45.0, 1.5, 2.4, 4.5),
        QualityDefSeed("flac_16bit", "FLAC", 50, "mb_per_minute", 45.0, 4.0, 8.0, 18.0),
        QualityDefSeed("alac", "ALAC", 55, "mb_per_minute", 45.0, 4.0, 8.5, 19.0),
        QualityDefSeed("ape", "APE", 60, "mb_per_minute", 45.0, 4.0, 8.0, 18.0),
        QualityDefSeed("wav", "WAV", 65, "mb_per_minute", 45.0, 8.0, 10.6, 25.0),
        QualityDefSeed("flac_24bit", "FLAC-24bit", 70, "mb_per_minute", 45.0, 8.0, 22.0, 0.0),
    ),
    "books": (
        QualityDefSeed("txt_rtf", "TXT/RTF", 5, "total_mb", None, 0.01, 1.0, 25.0),
        QualityDefSeed("djvu", "DJVU", 8, "total_mb", None, 0.1, 15.0, 500.0),
        QualityDefSeed("pdf", "PDF", 10, "total_mb", None, 0.1, 15.0, 500.0),
        QualityDefSeed("fb2", "FB2", 15, "total_mb", None, 0.05, 4.0, 100.0),
        QualityDefSeed("mobi", "MOBI", 20, "total_mb", None, 0.05, 5.0, 100.0),
        QualityDefSeed("azw3", "AZW3", 30, "total_mb", None, 0.05, 5.0, 100.0),
        QualityDefSeed("kepub", "KEPUB", 35, "total_mb", None, 0.05, 5.0, 150.0),
        QualityDefSeed("epub", "EPUB", 40, "total_mb", None, 0.05, 5.0, 150.0),
        QualityDefSeed("cbr", "CBR", 45, "total_mb", None, 1.0, 80.0, 2000.0),
        QualityDefSeed("cbz", "CBZ", 50, "total_mb", None, 1.0, 80.0, 2000.0),
    ),
}

STARTER_DEFAULT_PROFILE: dict[MediaType, QualityProfileSeed] = {
    "movies": QualityProfileSeed(
        name="HD-720p/1080p",
        cutoff_quality_id="bluray_1080p",
        allowed_quality_ids=(
            "hdtv_720p",
            "webrip_720p",
            "webdl_720p",
            "bluray_720p",
            "hdtv_1080p",
            "webrip_1080p",
            "webdl_1080p",
            "bluray_1080p",
        ),
        is_default=True,
    ),
    "tv": QualityProfileSeed(
        name="HD-1080p",
        cutoff_quality_id="bluray_1080p",
        allowed_quality_ids=(
            "hdtv_1080p",
            "webrip_1080p",
            "webdl_1080p",
            "bluray_1080p",
        ),
        is_default=True,
    ),
    "audiobooks": QualityProfileSeed(
        name="M4B Preferred",
        cutoff_quality_id="m4b_chaptered",
        allowed_quality_ids=(
            "mp3_128",
            "aac_m4a",
            "mp3_192",
            "opus",
            "mp3_320",
            "m4b_hq",
            "m4b_chaptered",
        ),
        is_default=True,
    ),
    "music": QualityProfileSeed(
        name="Lossless",
        cutoff_quality_id="flac_16bit",
        allowed_quality_ids=("flac_16bit", "alac", "ape", "wav", "flac_24bit"),
        is_default=True,
    ),
    "books": QualityProfileSeed(
        name="eBook Preferred",
        cutoff_quality_id="epub",
        allowed_quality_ids=("pdf", "mobi", "azw3", "kepub", "epub"),
        is_default=True,
    ),
}

STARTER_QUALITY_PROFILES: dict[MediaType, tuple[QualityProfileSeed, ...]] = {
    "movies": (
        STARTER_DEFAULT_PROFILE["movies"],
        QualityProfileSeed(
            name="Any",
            cutoff_quality_id="bluray_1080p",
            allowed_quality_ids=(
                "sdtv",
                "dvd",
                "webrip_480p",
                "webdl_480p",
                "hdtv_720p",
                "webrip_720p",
                "webdl_720p",
                "bluray_720p",
                "hdtv_1080p",
                "webrip_1080p",
                "webdl_1080p",
                "bluray_1080p",
                "remux_1080p",
                "webrip_2160p",
                "webdl_2160p",
                "bluray_2160p",
                "remux_2160p",
            ),
            is_default=False,
        ),
        QualityProfileSeed(
            name="SD",
            cutoff_quality_id="dvd",
            allowed_quality_ids=("sdtv", "dvd", "webrip_480p", "webdl_480p"),
            is_default=False,
        ),
        QualityProfileSeed(
            name="Ultra-HD",
            cutoff_quality_id="bluray_2160p",
            allowed_quality_ids=("webrip_2160p", "webdl_2160p", "bluray_2160p", "remux_2160p"),
            is_default=False,
        ),
        QualityProfileSeed(
            name="HD-1080p Remux",
            cutoff_quality_id="remux_1080p",
            allowed_quality_ids=("webdl_1080p", "bluray_1080p", "remux_1080p"),
            is_default=False,
        ),
    ),
    "tv": (
        STARTER_DEFAULT_PROFILE["tv"],
        QualityProfileSeed(
            name="HD-720p/1080p",
            cutoff_quality_id="bluray_1080p",
            allowed_quality_ids=(
                "hdtv_720p",
                "webrip_720p",
                "webdl_720p",
                "bluray_720p",
                "hdtv_1080p",
                "webrip_1080p",
                "webdl_1080p",
                "bluray_1080p",
            ),
            is_default=False,
        ),
        QualityProfileSeed(
            name="Ultra-HD",
            cutoff_quality_id="bluray_2160p",
            allowed_quality_ids=(
                "hdtv_2160p",
                "webrip_2160p",
                "webdl_2160p",
                "bluray_2160p",
                "remux_2160p",
            ),
            is_default=False,
        ),
        QualityProfileSeed(
            name="SD",
            cutoff_quality_id="dvd",
            allowed_quality_ids=("sdtv", "dvd", "webrip_480p", "webdl_480p"),
            is_default=False,
        ),
        QualityProfileSeed(
            name="Any",
            cutoff_quality_id="bluray_1080p",
            allowed_quality_ids=(
                "sdtv",
                "dvd",
                "webrip_480p",
                "webdl_480p",
                "hdtv_720p",
                "webrip_720p",
                "webdl_720p",
                "bluray_720p",
                "hdtv_1080p",
                "webrip_1080p",
                "webdl_1080p",
                "bluray_1080p",
                "remux_1080p",
                "hdtv_2160p",
                "webrip_2160p",
                "webdl_2160p",
                "bluray_2160p",
                "remux_2160p",
            ),
            is_default=False,
        ),
    ),
    "audiobooks": (
        STARTER_DEFAULT_PROFILE["audiobooks"],
        QualityProfileSeed(
            name="MP3/M4B Standard",
            cutoff_quality_id="m4b_hq",
            allowed_quality_ids=(
                "mp3_64",
                "mp3_128",
                "aac_m4a",
                "mp3_192",
                "opus",
                "mp3_320",
                "m4b_hq",
                "m4b_chaptered",
            ),
            is_default=False,
        ),
        QualityProfileSeed(
            name="High Quality / Lossless",
            cutoff_quality_id="flac_audiobook",
            allowed_quality_ids=("mp3_320", "m4b_hq", "m4b_chaptered", "flac_audiobook"),
            is_default=False,
        ),
        QualityProfileSeed(
            name="Any Audiobook",
            cutoff_quality_id="m4b_chaptered",
            allowed_quality_ids=(
                "mp3_64",
                "ogg_vorbis",
                "mp3_128",
                "aac_m4a",
                "mp3_192",
                "opus",
                "mp3_320",
                "m4b_hq",
                "m4b_chaptered",
                "flac_audiobook",
            ),
            is_default=False,
        ),
    ),
    "music": (
        STARTER_DEFAULT_PROFILE["music"],
        QualityProfileSeed(
            name="Standard MP3",
            cutoff_quality_id="mp3_320",
            allowed_quality_ids=(
                "mp3_192",
                "ogg_vorbis",
                "mp3_v2",
                "aac_256",
                "mp3_v0",
                "mp3_320",
            ),
            is_default=False,
        ),
        QualityProfileSeed(
            name="Any",
            cutoff_quality_id="flac_16bit",
            allowed_quality_ids=(
                "mp3_192",
                "ogg_vorbis",
                "mp3_v2",
                "aac_256",
                "mp3_v0",
                "mp3_320",
                "flac_16bit",
                "alac",
                "ape",
                "wav",
                "flac_24bit",
            ),
            is_default=False,
        ),
    ),
    "books": (
        STARTER_DEFAULT_PROFILE["books"],
        QualityProfileSeed(
            name="Kindle Preferred",
            cutoff_quality_id="azw3",
            allowed_quality_ids=("pdf", "mobi", "epub", "azw3"),
            is_default=False,
        ),
        QualityProfileSeed(
            name="Comics/Graphic Novels",
            cutoff_quality_id="cbz",
            allowed_quality_ids=("pdf", "cbr", "cbz"),
            is_default=False,
        ),
        QualityProfileSeed(
            name="Any eBook",
            cutoff_quality_id="epub",
            allowed_quality_ids=(
                "txt_rtf",
                "djvu",
                "pdf",
                "fb2",
                "mobi",
                "azw3",
                "kepub",
                "epub",
                "cbr",
                "cbz",
            ),
            is_default=False,
        ),
    ),
}

STARTER_NAMING_CONFIGS: dict[MediaType, NamingSeed] = {
    "movies": NamingSeed(
        folder_format="{Movie Title} ({Release Year})",
        file_format=(
            "{Movie Title} ({Release Year}) {[Edition Tags]} [{Quality Full}]"
            "{ [MediaInfo VideoDynamicRange]}{ [MediaInfo VideoCodec]}"
            "{ [MediaInfo AudioCodec]}{ - Release Group}"
        ),
    ),
    "tv": NamingSeed(
        folder_format="{Series Title} ({Series Year})/Season {Season:00}",
        file_format="{Series Title} - S{Season:00}E{Episode:00} - {Episode Title} [{Quality Full}]",
    ),
    "audiobooks": NamingSeed(
        folder_format="{Author Name}/{Series}/{Series Position - }{Book Title} ({Release Year})",
        file_format="{Book Title}",
    ),
    "music": NamingSeed(
        folder_format="{Artist}/{Album} ({Year})",
        file_format="{Track:02d} - {Title}",
    ),
    "books": NamingSeed(
        folder_format=(
            "{Author Name}/{Book Series}/{Book SeriesPosition} - {Book Title} ({Release Year})"
        ),
        file_format="{Book Title} - {Author Name}",
    ),
}

STARTER_IMPORT_SETTINGS: dict[MediaType, ImportSettingsSeed] = {
    "movies": ImportSettingsSeed(
        allowed_extensions=(".mkv", ".mp4", ".m4v", ".avi", ".mov", ".ts", ".m2ts", ".webm"),
        min_free_space_mb=1024,
    ),
    "tv": ImportSettingsSeed(
        allowed_extensions=(".mkv", ".mp4", ".m4v", ".avi", ".mov", ".ts", ".webm"),
        min_free_space_mb=512,
    ),
    "audiobooks": ImportSettingsSeed(
        allowed_extensions=(".m4b", ".m4a", ".mp3", ".flac", ".ogg", ".opus", ".aac"),
        min_free_space_mb=256,
    ),
    "music": ImportSettingsSeed(
        allowed_extensions=(
            ".flac",
            ".mp3",
            ".m4a",
            ".aac",
            ".ogg",
            ".opus",
            ".wav",
            ".alac",
            ".ape",
            ".aiff",
        ),
        min_free_space_mb=256,
    ),
    "books": ImportSettingsSeed(
        allowed_extensions=(
            ".epub",
            ".kepub",
            ".azw3",
            ".mobi",
            ".pdf",
            ".cbz",
            ".cbr",
            ".djvu",
            ".fb2",
            ".txt",
            ".rtf",
        ),
        min_free_space_mb=128,
    ),
}


def build_profile_items(
    media_type: MediaType,
    profile_seed: QualityProfileSeed,
) -> list[QualityProfileItemDTO]:
    defs = STARTER_QUALITY_DEFINITIONS[media_type]
    allowed = set(profile_seed.allowed_quality_ids)
    return [
        QualityProfileItemDTO(
            id=qd.quality_id,
            name=qd.title,
            allowed=qd.quality_id in allowed,
            quality_ids=[qd.quality_id],
        )
        for qd in defs
    ]


def build_default_profile_items(media_type: MediaType) -> list[QualityProfileItemDTO]:
    return build_profile_items(media_type, STARTER_DEFAULT_PROFILE[media_type])
