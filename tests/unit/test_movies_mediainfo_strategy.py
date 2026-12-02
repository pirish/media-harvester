"""Unit tests for VideoMediaInfoProber & MoviesImportStrategy (FR-005, FR-007, FR-008)."""

from __future__ import annotations

from pathlib import Path

import pytest

from media_harvester.core.importing.models import NamingConfigDTO
from media_harvester.core.importing.naming import NamingTemplateEngine
from media_harvester.media.movies.mediainfo import VideoMediaInfoProber, parse_ffprobe_json
from media_harvester.media.movies.parser import MoviesMediaParser
from media_harvester.media.movies.strategy import (
    MoviesImportStrategy,
    find_companion_subtitles,
)


@pytest.mark.unit
def test_parse_ffprobe_json_hdr_and_audio_streams() -> None:
    sample_json = {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "hevc",
                "width": 3840,
                "height": 2160,
                "pix_fmt": "yuv420p10le",
                "color_transfer": "smpte2084",
                "side_data_list": [{"side_data_type": "DOVI configuration record"}],
            },
            {
                "codec_type": "audio",
                "codec_name": "truehd",
                "profile": "Dolby TrueHD + Dolby Atmos",
                "channels": 8,
                "channel_layout": "7.1",
                "tags": {"language": "eng"},
            },
            {
                "codec_type": "subtitle",
                "codec_name": "subrip",
                "tags": {"language": "spa"},
            },
        ],
        "format": {"duration": "8162.5", "format_name": "matroska,webm"},
    }
    mi = parse_ffprobe_json(sample_json)
    assert mi.probe_status == "ok"
    assert mi.resolution == "2160p"
    assert mi.video_codec == "x265"
    assert mi.video_bit_depth == 10
    assert mi.video_dynamic_range == "DV HDR10"
    assert mi.audio_codec == "TrueHD Atmos"
    assert mi.audio_channels == "7.1"
    assert mi.audio_languages == ["eng"]
    assert mi.subtitle_languages == ["spa"]
    assert mi.runtime_seconds == 8162.5
    assert mi.container == "matroska"


@pytest.mark.unit
async def test_video_prober_graceful_degradation_when_unavailable(tmp_path: Path) -> None:
    fake_video = tmp_path / "movie.mkv"
    fake_video.write_bytes(b"not-a-real-mkv")

    prober_missing = VideoMediaInfoProber(ffprobe_path="")
    assert not prober_missing.is_available()
    res = await prober_missing.probe(fake_video)
    assert res.probe_status == "unavailable"


@pytest.mark.unit
def test_movies_import_strategy_excludes_extras_and_finds_subtitles(tmp_path: Path) -> None:
    strategy = MoviesImportStrategy()
    dl_dir = tmp_path / "Inception.2010.1080p.BluRay"
    dl_dir.mkdir()
    main_vid = dl_dir / "Inception.2010.1080p.BluRay.x264-GRP.mkv"
    main_vid.write_bytes(b"v" * 2048)
    sample_vid = dl_dir / "Inception.2010-sample.mkv"
    sample_vid.write_bytes(b"s" * 1024)
    feat_dir = dl_dir / "Featurettes"
    feat_dir.mkdir()
    feat_vid = feat_dir / "making_of.mkv"
    feat_vid.write_bytes(b"f" * 1024)

    sub_en = dl_dir / "Inception.2010.1080p.BluRay.x264-GRP.en.srt"
    sub_en.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n", encoding="utf-8")
    sub_forced = dl_dir / "Inception.2010.1080p.BluRay.x264-GRP.en.forced.srt"
    sub_forced.write_text("1\n00:00:01,000 --> 00:00:02,000\nSign\n", encoding="utf-8")
    feat_sub = feat_dir / "making_of.en.srt"
    feat_sub.write_text("ignored", encoding="utf-8")

    assert (
        strategy.classify_file(main_vid, size_bytes=2048, allowed_extensions=[".mkv"]).kind
        == "media"
    )
    assert (
        strategy.classify_file(sample_vid, size_bytes=1024, allowed_extensions=[".mkv"]).kind
        == "sample"
    )
    assert (
        strategy.classify_file(feat_vid, size_bytes=1024, allowed_extensions=[".mkv"]).kind
        == "sample"
    )

    subs = find_companion_subtitles(dl_dir, main_vid, [".srt", ".ass", ".sub", ".idx"])
    tags = sorted(tag for _, tag in subs)
    assert tags == [".en.forced.srt", ".en.srt"]


@pytest.mark.unit
def test_movies_naming_tokens_all_fr005_tokens() -> None:
    parser = MoviesMediaParser()
    strategy = MoviesImportStrategy()
    parsed = parser.parse_release(
        "Blade.Runner.1982.Final.Cut.2160p.UHD.BluRay.x265.DV.HDR10.TrueHD.7.1.Atmos-SWTYBLZ"
    )
    tokens = strategy.build_naming_tokens(
        parsed=parsed,
        title="Blade Runner: The Final Cut",
        year=1982,
        extra_tokens={"ImdbId": "tt0083658", "TmdbId": "78"},
    )
    cfg = NamingConfigDTO(
        media_type="movies",
        folder_format="{Movie Title} ({Release Year}) {imdb-{ImdbId}}",
        file_format=(
            "{Movie CleanTitle} ({Release Year}) {[Edition Tags]} [{Quality Full}]"
            "{ [MediaInfo VideoDynamicRange]}{ [MediaInfo VideoCodec]}"
            "{ [MediaInfo AudioCodec]}{ - Release Group}"
        ),
    )
    preview = NamingTemplateEngine.format_relative_path(cfg, tokens, extension=".mkv")
    assert "Blade Runner - The Final Cut (1982)" in preview.folder_name
    assert "imdb-tt0083658" in preview.folder_name
    assert "Blade Runner The Final Cut (1982)" in preview.file_name
    assert "[Final Cut]" in preview.file_name
    assert "[Bluray-2160p]" in preview.file_name
    assert "[DV HDR10]" in preview.file_name
    assert "[x265]" in preview.file_name
    assert "[TrueHD Atmos]" in preview.file_name
    assert "- SWTYBLZ.mkv" in preview.file_name
