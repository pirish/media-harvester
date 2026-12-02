"""Unit tests for strictly read-only mutagen audio & tag probing (`FR-007`, Principle II)."""

from __future__ import annotations

import hashlib
import struct
import wave
from pathlib import Path
from typing import Any

import pytest
from mutagen import flac as mutagen_flac
from mutagen import id3 as mutagen_id3
from mutagen import mp3 as mutagen_mp3

from media_harvester.media.music.audio_probe import (
    UnreadableAudioError,
    probe_audio_file,
)


def write_test_flac(
    path: Path,
    *,
    artist: str = "Daft Punk",
    album_artist: str = "Daft Punk",
    album: str = "Discovery",
    title: str = "One More Time",
    track_number: int = 1,
    track_total: int = 12,
    disc_number: int = 1,
    bits: int = 16,
    sample_rate: int = 44100,
    duration_sec: int = 180,
    release_mbid: str | None = None,
    compilation: bool = False,
) -> Path:
    total_samples = sample_rate * duration_sec
    packed = (sample_rate << 44) | ((2 - 1) << 41) | ((bits - 1) << 36) | total_samples
    si = (
        struct.pack(">HH", 4096, 4096)
        + b"\x00\x00\x00"
        + b"\x00\x00\x00"
        + packed.to_bytes(8, "big")
        + (b"\x00" * 16)
    )
    hdr = b"fLaC" + bytes([0x80, 0x00, 0x00, 34]) + si + b"\xff\xf8\x69\x04\x00\x00"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(hdr)
    flac_cls: Any = mutagen_flac.FLAC
    f: Any = flac_cls(str(path))
    f["artist"] = artist
    f["albumartist"] = album_artist
    f["album"] = album
    f["title"] = title
    f["tracknumber"] = f"{track_number}/{track_total}"
    f["discnumber"] = str(disc_number)
    f["date"] = "2001"
    if compilation:
        f["compilation"] = "1"
    if release_mbid:
        f["musicbrainz_albumid"] = release_mbid
    f.save()
    return path


def write_test_mp3(
    path: Path,
    *,
    artist: str = "Daft Punk",
    album_artist: str = "Daft Punk",
    album: str = "Discovery",
    title: str = "One More Time",
    track_number: int = 1,
    track_total: int = 12,
    disc_number: int = 1,
    bitrate_kbps: int = 320,
    frames: int = 120,
    release_mbid: str | None = None,
    compilation: bool = False,
) -> Path:
    br_idx = {128: 9, 192: 11, 320: 14}[bitrate_kbps]
    frame_size = int(144 * bitrate_kbps * 1000 / 44100)
    frame_hdr = bytes([0xFF, 0xFB, (br_idx << 4) | 0x00, 0x00])
    frame = frame_hdr + (b"\x00" * (frame_size - 4))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(frame * frames)
    mp3_cls: Any = mutagen_mp3.MP3
    id3_mod: Any = mutagen_id3
    audio: Any = mp3_cls(str(path))
    tags: Any = id3_mod.ID3()
    tags.add(id3_mod.TPE1(encoding=3, text=artist))
    tags.add(id3_mod.TPE2(encoding=3, text=album_artist))
    tags.add(id3_mod.TALB(encoding=3, text=album))
    tags.add(id3_mod.TIT2(encoding=3, text=title))
    tags.add(id3_mod.TRCK(encoding=3, text=f"{track_number}/{track_total}"))
    tags.add(id3_mod.TPOS(encoding=3, text=f"{disc_number}/1"))
    if compilation:
        tags.add(id3_mod.TCMP(encoding=3, text="1"))
    if release_mbid:
        tags.add(id3_mod.TXXX(encoding=3, desc="MusicBrainz Album Id", text=release_mbid))
    audio.tags = tags
    audio.save()
    return path


@pytest.mark.unit
async def test_audio_probe_strictly_readonly_and_accurate(tmp_path: Path) -> None:
    f16 = write_test_flac(
        tmp_path / "01.flac",
        bits=16,
        sample_rate=44100,
        release_mbid="rel-uuid-1234",
    )
    f24 = write_test_flac(tmp_path / "02.flac", bits=24, sample_rate=96000)
    m320 = write_test_mp3(tmp_path / "03.mp3", bitrate_kbps=320, compilation=True)
    m128 = write_test_mp3(tmp_path / "04.mp3", bitrate_kbps=128)

    wav_path = tmp_path / "05.wav"
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(b"\x00" * (44100 * 4))

    before_hashes = {
        p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (f16, f24, m320, m128, wav_path)
    }

    p16 = await probe_audio_file(f16)
    p24 = await probe_audio_file(f24)
    p320 = await probe_audio_file(m320)
    p128 = await probe_audio_file(m128)
    pwav = await probe_audio_file(wav_path)

    assert p16.quality_id == "flac_16bit"
    assert p16.is_lossless is True
    assert p16.bit_depth == 16
    assert p16.sample_rate_hz == 44100
    assert p16.musicbrainz_release_id == "rel-uuid-1234"
    assert p16.file_sha256 == before_hashes[f16]

    assert p24.quality_id == "flac_24bit"
    assert p24.bit_depth == 24
    assert p24.sample_rate_hz == 96000

    assert p320.quality_id == "mp3_320"
    assert p320.is_lossless is False
    assert p320.bitrate_kbps == 320
    assert p320.is_compilation is True

    assert p128.quality_id == "mp3_192"
    assert p128.bitrate_kbps == 128

    assert pwav.quality_id == "wav"
    assert pwav.is_lossless is True

    # Strictly read-only: every file hash must remain byte-identical!
    for p, expected_hash in before_hashes.items():
        assert hashlib.sha256(p.read_bytes()).hexdigest() == expected_hash


@pytest.mark.unit
async def test_audio_probe_rejects_corrupt_and_empty_files(tmp_path: Path) -> None:
    empty = tmp_path / "empty.flac"
    empty.write_bytes(b"")
    corrupt = tmp_path / "corrupt.flac"
    corrupt.write_bytes(b"NOT_A_VALID_AUDIO_FILE_HEADER_1234567890")

    with pytest.raises(UnreadableAudioError):
        await probe_audio_file(empty)

    with pytest.raises(UnreadableAudioError):
        await probe_audio_file(corrupt)
