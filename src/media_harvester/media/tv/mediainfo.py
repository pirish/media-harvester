"""Self-contained strictly read-only video technical metadata prober for TV Series (`FR-008`).

Uses host `ffprobe` via `asyncio.create_subprocess_exec` with bounded concurrency,
zero imports from `media.movies` (Constitution Principle III), strictly zero file
mutations (Principle II), and clean graceful degradation when `ffprobe` is absent.
"""

from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path
from typing import Any

from media_harvester.media.tv.schemas import TvVideoMediaInfo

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


def parse_tv_ffprobe_json(payload: dict[str, Any]) -> TvVideoMediaInfo:
    """Parse raw `ffprobe -print_format json` output into `TvVideoMediaInfo`."""
    streams = payload.get("streams") or []
    fmt_raw = payload.get("format")
    fmt: dict[str, Any] = fmt_raw if isinstance(fmt_raw, dict) else {}

    video_stream: dict[str, Any] | None = None
    audio_streams: list[dict[str, Any]] = []
    subtitle_langs: list[str] = []

    for st in streams:
        if not isinstance(st, dict):
            continue
        ct = str(st.get("codec_type") or "").lower()
        if ct == "video" and video_stream is None:
            video_stream = st
        elif ct == "audio":
            audio_streams.append(st)
        elif ct == "subtitle":
            tags_raw = st.get("tags")
            tags: dict[str, Any] = tags_raw if isinstance(tags_raw, dict) else {}
            lang = str(tags.get("language") or "").strip()
            if lang and lang not in subtitle_langs:
                subtitle_langs.append(lang)

    width = int(video_stream["width"]) if video_stream and video_stream.get("width") else None
    height = int(video_stream["height"]) if video_stream and video_stream.get("height") else None
    vcodec_raw = str(video_stream.get("codec_name") or "").lower() if video_stream else ""
    video_codec = (
        _VIDEO_CODEC_MAP.get(vcodec_raw, vcodec_raw.upper() or None) if vcodec_raw else None
    )
    dynamic_range = _detect_stream_hdr(video_stream) if video_stream else None

    bit_depth: int | None = None
    if video_stream:
        raw_bits = video_stream.get("bits_per_raw_sample")
        if raw_bits and str(raw_bits).isdigit():
            bit_depth = int(raw_bits)
        elif "10" in str(video_stream.get("pix_fmt") or ""):
            bit_depth = 10

    audio_codec: str | None = None
    audio_channels: str | None = None
    audio_langs: list[str] = []
    if audio_streams:
        first_a = audio_streams[0]
        ac_raw = str(first_a.get("codec_name") or "").lower()
        audio_codec = _AUDIO_CODEC_MAP.get(ac_raw, ac_raw.upper() or None) if ac_raw else None
        audio_channels = _channels_label(
            int(first_a["channels"]) if first_a.get("channels") else None,
            str(first_a.get("channel_layout") or "") or None,
        )
        for ast in audio_streams:
            ast_tags_raw = ast.get("tags")
            ast_tags: dict[str, Any] = ast_tags_raw if isinstance(ast_tags_raw, dict) else {}
            lang = str(ast_tags.get("language") or "").strip()
            if lang and lang not in audio_langs:
                audio_langs.append(lang)

    runtime_minutes: int | None = None
    dur = fmt.get("duration")
    if dur is not None:
        try:
            sec = float(dur)
            if sec > 0:
                runtime_minutes = max(1, round(sec / 60.0))
        except (TypeError, ValueError):
            pass

    return TvVideoMediaInfo(
        probed=True,
        resolution=_height_to_resolution(width, height),
        width=width,
        height=height,
        video_codec=video_codec,
        audio_codec=audio_codec,
        audio_channels=audio_channels,
        audio_languages=audio_langs,
        subtitle_languages=subtitle_langs,
        dynamic_range=dynamic_range,
        bit_depth=bit_depth,
        runtime_minutes=runtime_minutes,
        container_format=str(fmt.get("format_name") or "") or None,
    )


class TvVideoMediaInfoProber:
    """Bounded-concurrency, strictly read-only `ffprobe` runner for TV episode files."""

    def __init__(self, *, max_concurrency: int = 4, timeout_seconds: float = 10.0) -> None:
        self._sem = asyncio.Semaphore(max_concurrency)
        self._timeout = timeout_seconds

    @staticmethod
    def is_available() -> bool:
        return shutil.which("ffprobe") is not None

    async def probe(self, path: Path) -> TvVideoMediaInfo:
        ffprobe_bin = shutil.which("ffprobe")
        if ffprobe_bin is None:
            return TvVideoMediaInfo(
                probed=False,
                probe_error="ffprobe not installed; using filename-parsed metadata",
            )
        if not await asyncio.to_thread(path.is_file):
            return TvVideoMediaInfo(probed=False, probe_error="File does not exist")

        async with self._sem:
            try:
                proc = await asyncio.create_subprocess_exec(
                    ffprobe_bin,
                    "-v",
                    "quiet",
                    "-print_format",
                    "json",
                    "-show_format",
                    "-show_streams",
                    str(path),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, _stderr = await asyncio.wait_for(proc.communicate(), timeout=self._timeout)
                if proc.returncode != 0 or not stdout:
                    return TvVideoMediaInfo(
                        probed=False,
                        probe_error=f"ffprobe exited with code {proc.returncode}",
                    )
                payload = json.loads(stdout.decode("utf-8", errors="replace"))
                if not isinstance(payload, dict):
                    return TvVideoMediaInfo(probed=False, probe_error="Invalid ffprobe output")
                return parse_tv_ffprobe_json(payload)
            except TimeoutError:
                return TvVideoMediaInfo(probed=False, probe_error="ffprobe timed out")
            except Exception as exc:
                return TvVideoMediaInfo(probed=False, probe_error=str(exc))
