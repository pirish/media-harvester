"""Unit tests for strictly read-only AudioInspector (`007-media-audiobooks`, T021).

Generates real valid MP3 frames and real MP4/M4B container atoms (including Nero `chpl`
chapter atom) so Mutagen parses genuine binary audio headers without mocking, and asserts
byte-for-byte SHA-256 immutability (Constitution Principle II).
"""

from __future__ import annotations

import hashlib
import struct
from pathlib import Path

import pytest

from media_harvester.media.audiobooks.audioinfo import AudioInspector, AudioProbeError


def make_synthetic_mp3(path: Path, *, seconds: int = 30, bitrate_kbps: int = 128) -> Path:
    """Create a valid MPEG1 Layer3 CBR MP3 file readable by Mutagen without external tools."""
    # MPEG1 (0xFB -> sync 11 bits + ver MPEG1 + Layer III + no CRC)
    # Bitrate table for MPEG1 Layer III: 64=5, 128=9, 192=11, 320=14
    br_idx_map = {64: 5, 128: 9, 192: 11, 320: 14}
    br_idx = br_idx_map.get(bitrate_kbps, 9)
    # Sample rate 44100 Hz -> index 0, padding=0, private=0
    byte2 = (br_idx << 4) | 0x00
    header = bytes([0xFF, 0xFB, byte2, 0x00])
    # Frame size = floor(144 * bitrate / sample_rate)
    frame_size = (144 * bitrate_kbps * 1000) // 44100
    frame_duration = 1152 / 44100.0
    frame_count = max(1, round(seconds / frame_duration))
    frame = header + b"\x00" * (frame_size - 4)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(frame * frame_count)
    return path


def _mp4_atom(atom_type: bytes, payload: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(payload), atom_type) + payload


def make_synthetic_m4b(
    path: Path,
    *,
    seconds: int = 600,
    bitrate_bps: int = 128_000,
    chapters: list[tuple[int, str]] | None = None,
) -> Path:
    """Create a valid MP4/M4B file with mvhd/trak/mdia/stbl/mp4a & optional Nero `chpl` atom."""
    ftyp = _mp4_atom(b"ftyp", b"M4B " + struct.pack(">I", 0) + b"M4B mp42isom")

    timescale = 1000
    duration = seconds * timescale
    # mvhd version 0: 100 bytes payload
    mvhd_payload = (
        struct.pack(">I", 0)  # version+flags
        + struct.pack(">IIII", 0, 0, timescale, duration)
        + struct.pack(">I", 0x00010000)  # rate 1.0
        + struct.pack(">H", 0x0100)  # volume 1.0
        + b"\x00" * 10
        + struct.pack(">9I", 0x00010000, 0, 0, 0, 0x00010000, 0, 0, 0, 0x40000000)
        + b"\x00" * 24
        + struct.pack(">I", 2)  # next track id
    )
    mvhd = _mp4_atom(b"mvhd", mvhd_payload)

    # mdhd version 0
    mdhd_payload = struct.pack(">IIIIIHH", 0, 0, 0, timescale, duration, 0x55C4, 0)
    mdhd = _mp4_atom(b"mdhd", mdhd_payload)
    hdlr = _mp4_atom(b"hdlr", struct.pack(">II4sIII", 0, 0, b"soun", 0, 0, 0) + b"SoundHandler\x00")

    # esds carrying AAC audio bitrate
    esds_body = (
        struct.pack(">I", 0)  # version+flags
        + bytes([0x03, 25, 0x00, 0x01, 0x00])  # ES_DescrTag
        + bytes([0x04, 17, 0x40, 0x15, 0x00, 0x00, 0x00])  # DecoderConfigDescrTag (MPEG4 audio)
        + struct.pack(">II", bitrate_bps, bitrate_bps)
        + bytes([0x05, 2, 0x12, 0x10])  # AudioSpecificConfig: AAC-LC 44100Hz stereo
        + bytes([0x06, 1, 0x02])
    )
    esds = _mp4_atom(b"esds", esds_body)
    mp4a_payload = (
        b"\x00" * 6
        + struct.pack(">H", 1)  # data_ref_index
        + b"\x00" * 8
        + struct.pack(">HH", 2, 16)  # channels=2, sample_size=16
        + b"\x00" * 4
        + struct.pack(">I", 44100 << 16)  # sample_rate 16.16 fixed
        + esds
    )
    mp4a = _mp4_atom(b"mp4a", mp4a_payload)
    stsd = _mp4_atom(b"stsd", struct.pack(">II", 0, 1) + mp4a)
    stbl = _mp4_atom(b"stbl", stsd)
    minf = _mp4_atom(b"minf", stbl)
    mdia = _mp4_atom(b"mdia", mdhd + hdlr + minf)
    trak = _mp4_atom(b"trak", mdia)

    udta_children = b""
    if chapters:
        # Nero `chpl` atom: version=1 (4 bytes), unknown=0 (4 bytes), count (1 byte),
        # entries: start_100ns (uint64) + len (uint8) + utf8 title
        chpl_entries = bytearray()
        for start_sec, title in chapters:
            t_bytes = title.encode("utf-8")[:250]
            chpl_entries.extend(struct.pack(">QB", start_sec * 10_000_000, len(t_bytes)))
            chpl_entries.extend(t_bytes)
        chpl_payload = struct.pack(">IIB", 0x01000000, 0, len(chapters)) + bytes(chpl_entries)
        udta_children += _mp4_atom(b"chpl", chpl_payload)

    udta = _mp4_atom(b"udta", udta_children) if udta_children else b""
    moov = _mp4_atom(b"moov", mvhd + trak + udta)
    mdat = _mp4_atom(b"mdat", b"\x00" * 64)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(ftyp + moov + mdat)
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_audio_inspector_reads_chaptered_m4b_without_mutation(tmp_path: Path) -> None:
    m4b = make_synthetic_m4b(
        tmp_path / "Book.m4b",
        seconds=720,
        bitrate_bps=128_000,
        chapters=[(0, "Prologue"), (120, "Chapter 1"), (420, "Chapter 2")],
    )
    before_hash = _sha256(m4b)

    inspector = AudioInspector(enable_ffprobe_fallback=False)
    probe = await inspector.probe_file(m4b)

    assert probe.format == "M4B"
    assert abs(probe.duration_seconds - 720.0) < 2.0
    assert probe.bitrate_kbps >= 64
    assert probe.has_chapters is True
    assert probe.chapter_count == 3
    # Constitution Principle II: zero mutation
    assert _sha256(m4b) == before_hash


@pytest.mark.unit
@pytest.mark.asyncio
async def test_audio_inspector_aggregates_multifile_mp3_set(tmp_path: Path) -> None:
    parts = [
        make_synthetic_mp3(tmp_path / f"Part {i:02d}.mp3", seconds=60, bitrate_kbps=128)
        for i in range(1, 6)
    ]
    hashes_before = {p.name: _sha256(p) for p in parts}

    inspector = AudioInspector(enable_ffprobe_fallback=False)
    set_probe = await inspector.probe_set(parts)

    assert set_probe.format == "MP3"
    assert set_probe.file_count == 5
    assert abs(set_probe.total_duration_seconds - 300.0) < 5.0
    assert 120 <= set_probe.avg_bitrate_kbps <= 136
    assert set_probe.has_chapters is False
    for p in parts:
        assert _sha256(p) == hashes_before[p.name]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_audio_inspector_raises_on_corrupt_or_empty_file(tmp_path: Path) -> None:
    corrupt = tmp_path / "broken.mp3"
    corrupt.write_bytes(b"not an audio file at all")

    inspector = AudioInspector(enable_ffprobe_fallback=False)
    with pytest.raises(AudioProbeError):
        await inspector.probe_file(corrupt)
