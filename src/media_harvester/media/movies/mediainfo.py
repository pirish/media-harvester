"""Read-only video technical metadata prober using ffprobe via asyncio.to_thread (`FR-007`).

Strictly read-only (Constitution Principle II) with bounded concurrency and clean graceful
degradation when `ffprobe` is absent or encounters unreadable/synthetic files.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import structlog

from media_harvester.core.logging import redact_string
from media_harvester.media.movies.schemas import VideoMediaInfo

logger = structlog.get_logger(__name__)

_VIDEO_CODEC_MAP: dict[str, str] = {
    "hevc": "x265",
    "h265": "x265",
    "h264": "x264",
    "avc": "x264",
    "av1": "AV1",
    "vc1": "VC-1",
    "mpeg2video": "MPEG2",
    "mpeg4": "XviD",
    "vp9": "VP9",
}

_AUDIO_CODEC_MAP: dict[str, str] = {
    "truehd": "TrueHD",
    "eac3": "EAC3",
    "ac3": "AC3",
    "dts": "DTS",
    "aac": "AAC",
    "flac": "FLAC",
    "opus": "Opus",
    "pcm_s16le": "PCM",
    "pcm_s24le": "PCM",
    "mp3": "MP3",
}


def _height_to_resolution(width: int | None, height: int | None) -> str | None:
    if height is None and width is None:
        return None
    h = height or 0
    w = width or 0
    if h >= 1800 or w >= 3200:
        return "2160p"
    if h >= 900 or w >= 1600:
        return "1080p"
    if h >= 600 or w >= 1100:
        return "720p"
    if h >= 500:
        return "576p"
    return "480p"


def _channels_label(channels: int | None, layout: str | None) -> str | None:
    if layout:
        low = layout.lower()
        for candidate in ("7.1", "5.1", "2.0", "1.0"):
            if candidate in low:
                return candidate
        if "stereo" in low:
            return "2.0"
        if "mono" in low:
            return "1.0"
    if channels is None:
        return None
    if channels >= 8:
        return "7.1"
    if channels >= 6:
        return "5.1"
    if channels == 2:
        return "2.0"
    if channels == 1:
        return "1.0"
    return f"{channels}.0"


def _detect_stream_hdr(video_stream: dict[str, Any]) -> str:
    side_data = video_stream.get("side_data_list")
    has_dv = False
    has_hdr10plus = False
    if isinstance(side_data, list):
        for item in side_data:
            if not isinstance(item, dict):
                continue
            sdt = str(item.get("side_data_type") or "").lower()
            if "dovi" in sdt or "dolby vision" in sdt:
                has_dv = True
            if "hdr10+" in sdt or "dynamic hdr" in sdt:
                has_hdr10plus = True

    transfer = str(video_stream.get("color_transfer") or "").lower()
    if has_dv and has_hdr10plus:
        return "DV HDR10+"
    if has_dv and transfer == "smpte2084":
        return "DV HDR10"
    if has_dv:
        return "DV"
    if has_hdr10plus:
        return "HDR10+"
    if transfer == "smpte2084":
        return "HDR10"
    if transfer == "arib-std-b67":
        return "HLG"
    return "SDR"


def parse_ffprobe_json(payload: dict[str, Any]) -> VideoMediaInfo:
    """Convert raw `ffprobe -print_format json` dict into structured VideoMediaInfo."""
    streams = payload.get("streams", [])
    fmt = payload.get("format", {}) if isinstance(payload.get("format"), dict) else {}

    video_stream: dict[str, Any] | None = None
    audio_streams: list[dict[str, Any]] = []
    sub_streams: list[dict[str, Any]] = []

    if isinstance(streams, list):
        for st in streams:
            if not isinstance(st, dict):
                continue
            ctype = str(st.get("codec_type") or "").lower()
            if ctype == "video" and video_stream is None:
                video_stream = st
            elif ctype == "audio":
                audio_streams.append(st)
            elif ctype == "subtitle":
                sub_streams.append(st)

    width: int | None = None
    height: int | None = None
    video_codec: str | None = None
    bit_depth: int | None = None
    dynamic_range: str | None = None
    if video_stream is not None:
        w_raw = video_stream.get("width")
        h_raw = video_stream.get("height")
        width = int(w_raw) if isinstance(w_raw, int) else None
        height = int(h_raw) if isinstance(h_raw, int) else None
        raw_vcodec = str(video_stream.get("codec_name") or "").lower()
        video_codec = _VIDEO_CODEC_MAP.get(raw_vcodec, raw_vcodec.upper() or None)
        pix_fmt = str(video_stream.get("pix_fmt") or "").lower()
        if "10le" in pix_fmt or "10be" in pix_fmt or "p010" in pix_fmt:
            bit_depth = 10
        elif "12le" in pix_fmt or "12be" in pix_fmt:
            bit_depth = 12
        elif pix_fmt:
            bit_depth = 8
        dynamic_range = _detect_stream_hdr(video_stream)

    audio_codec: str | None = None
    audio_channels: str | None = None
    audio_langs: list[str] = []
    for idx, ast in enumerate(audio_streams):
        if idx == 0:
            raw_acodec = str(ast.get("codec_name") or "").lower()
            profile = str(ast.get("profile") or "").lower()
            if raw_acodec == "dts" and "ma" in profile:
                audio_codec = "DTS-HD MA"
            elif raw_acodec == "dts" and "dts:x" in profile:
                audio_codec = "DTS-X"
            elif raw_acodec == "truehd" and "atmos" in profile:
                audio_codec = "TrueHD Atmos"
            else:
                audio_codec = _AUDIO_CODEC_MAP.get(raw_acodec, raw_acodec.upper() or None)
            ch_raw = ast.get("channels")
            audio_channels = _channels_label(
                int(ch_raw) if isinstance(ch_raw, int) else None,
                str(ast.get("channel_layout") or "") or None,
            )
        tags_raw = ast.get("tags")
        tags = tags_raw if isinstance(tags_raw, dict) else {}
        lang = str(tags.get("language") or "").strip().lower()
        if lang and lang != "und" and lang not in audio_langs:
            audio_langs.append(lang)

    sub_langs: list[str] = []
    for sst in sub_streams:
        stags_raw = sst.get("tags")
        stags = stags_raw if isinstance(stags_raw, dict) else {}
        lang = str(stags.get("language") or "").strip().lower()
        if lang and lang != "und" and lang not in sub_langs:
            sub_langs.append(lang)

    runtime_seconds: float | None = None
    dur_raw = fmt.get("duration")
    if dur_raw is not None:
        try:
            val = float(dur_raw)
            if val > 0:
                runtime_seconds = val
        except (TypeError, ValueError):
            runtime_seconds = None

    container = str(fmt.get("format_name") or "").split(",")[0].strip() or None

    return VideoMediaInfo(
        probe_status="ok",
        resolution=_height_to_resolution(width, height),
        width=width,
        height=height,
        video_codec=video_codec,
        video_bit_depth=bit_depth,
        video_dynamic_range=dynamic_range,
        audio_codec=audio_codec,
        audio_channels=audio_channels,
        audio_languages=audio_langs,
        subtitle_languages=sub_langs,
        runtime_seconds=runtime_seconds,
        container=container,
    )


def _run_ffprobe_sync(ffprobe_bin: str, path: Path, timeout_seconds: float) -> VideoMediaInfo:
    cmd = [
        ffprobe_bin,
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning(
            "ffprobe_execution_failed",
            path=str(path),
            error=redact_string(str(exc)),
        )
        return VideoMediaInfo(probe_status="failed")

    if proc.returncode != 0 or not proc.stdout.strip():
        return VideoMediaInfo(probe_status="failed")

    try:
        parsed = json.loads(proc.stdout)
        if not isinstance(parsed, dict):
            return VideoMediaInfo(probe_status="failed")
    except json.JSONDecodeError:
        return VideoMediaInfo(probe_status="failed")

    return parse_ffprobe_json(parsed)


class VideoMediaInfoProber:
    """Bounded async read-only video technical prober with graceful fallback."""

    def __init__(
        self,
        *,
        concurrency: int = 4,
        timeout_seconds: float = 15.0,
        ffprobe_path: str | None = None,
        probe_fn: Callable[[Path], VideoMediaInfo] | None = None,
    ) -> None:
        self._sem = asyncio.Semaphore(max(1, concurrency))
        self._timeout = timeout_seconds
        self._ffprobe_override = ffprobe_path
        self._probe_fn = probe_fn

    def is_available(self) -> bool:
        if self._probe_fn is not None:
            return True
        if self._ffprobe_override is not None:
            return bool(self._ffprobe_override) and Path(self._ffprobe_override).exists()
        return shutil.which("ffprobe") is not None

    async def probe(self, path: Path) -> VideoMediaInfo:
        async with self._sem:
            if self._probe_fn is not None:
                return await asyncio.to_thread(self._probe_fn, path)
            ffprobe_bin = (
                self._ffprobe_override
                if self._ffprobe_override is not None
                else shutil.which("ffprobe")
            )
            if not ffprobe_bin:
                return VideoMediaInfo(probe_status="unavailable")
            return await asyncio.to_thread(_run_ffprobe_sync, ffprobe_bin, path, self._timeout)
