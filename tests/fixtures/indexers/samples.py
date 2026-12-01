"""Recorded Torznab, Newznab, RSS, and descriptor fixtures spanning all 5 media domains."""

from __future__ import annotations

import hashlib
from pathlib import Path

FIXTURES_DIR = Path(__file__).resolve().parent


def load_fixture_text(name: str) -> str:
    return (FIXTURES_DIR / name).read_text(encoding="utf-8")


def load_fixture_bytes(name: str) -> bytes:
    return (FIXTURES_DIR / name).read_bytes()


def _bencode_bytes(data: bytes) -> bytes:
    return f"{len(data)}:".encode("ascii") + data


def _bencode_int(value: int) -> bytes:
    return f"i{value}e".encode("ascii")


def make_valid_torrent_v1(
    name: str = "The.Matrix.1999.2160p.BluRay.x265",
    length: int = 12_345_678_901,
) -> tuple[bytes, str]:
    """Build a valid BitTorrent v1 .torrent descriptor and return (bytes, sha1_hex)."""
    pieces = b"\xab" * 20
    info_dict = (
        b"d"
        + _bencode_bytes(b"length")
        + _bencode_int(length)
        + _bencode_bytes(b"name")
        + _bencode_bytes(name.encode("utf-8"))
        + _bencode_bytes(b"piece length")
        + _bencode_int(262144)
        + _bencode_bytes(b"pieces")
        + _bencode_bytes(pieces)
        + b"e"
    )
    info_hash = hashlib.sha1(info_dict).hexdigest()
    torrent = (
        b"d"
        + _bencode_bytes(b"announce")
        + _bencode_bytes(b"https://tracker.example.test/announce")
        + _bencode_bytes(b"info")
        + info_dict
        + b"e"
    )
    return torrent, info_hash


def make_valid_torrent_v2(
    name: str = "Dune.Part.Two.2024.REMUX",
) -> tuple[bytes, str]:
    """Build a valid BitTorrent v2-only .torrent descriptor and return (bytes, sha256_hex)."""
    file_tree = (
        b"d"
        + _bencode_bytes(b"movie.mkv")
        + b"d"
        + _bencode_bytes(b"")
        + b"d"
        + _bencode_bytes(b"length")
        + _bencode_int(4096)
        + _bencode_bytes(b"pieces root")
        + _bencode_bytes(b"\xcd" * 32)
        + b"eee"
    )
    info_dict = (
        b"d"
        + _bencode_bytes(b"file tree")
        + file_tree
        + _bencode_bytes(b"meta version")
        + _bencode_int(2)
        + _bencode_bytes(b"name")
        + _bencode_bytes(name.encode("utf-8"))
        + _bencode_bytes(b"piece length")
        + _bencode_int(16384)
        + b"e"
    )
    info_hash_v2 = hashlib.sha256(info_dict).hexdigest()
    torrent = (
        b"d"
        + _bencode_bytes(b"announce")
        + _bencode_bytes(b"https://tracker.example.test/announce")
        + _bencode_bytes(b"info")
        + info_dict
        + b"e"
    )
    return torrent, info_hash_v2


def make_valid_torrent_hybrid(
    name: str = "Andor.S01E01.1080p.WEB-DL",
) -> tuple[bytes, str, str]:
    """Build a hybrid BitTorrent v1+v2 .torrent and return (bytes, sha1_hex, sha256_hex)."""
    file_tree = (
        b"d"
        + _bencode_bytes(b"ep01.mkv")
        + b"d"
        + _bencode_bytes(b"")
        + b"d"
        + _bencode_bytes(b"length")
        + _bencode_int(8192)
        + _bencode_bytes(b"pieces root")
        + _bencode_bytes(b"\xef" * 32)
        + b"eee"
    )
    info_dict = (
        b"d"
        + _bencode_bytes(b"file tree")
        + file_tree
        + _bencode_bytes(b"length")
        + _bencode_int(8192)
        + _bencode_bytes(b"meta version")
        + _bencode_int(2)
        + _bencode_bytes(b"name")
        + _bencode_bytes(name.encode("utf-8"))
        + _bencode_bytes(b"piece length")
        + _bencode_int(16384)
        + _bencode_bytes(b"pieces")
        + _bencode_bytes(b"\x12" * 20)
        + b"e"
    )
    sha1_hex = hashlib.sha1(info_dict).hexdigest()
    sha256_hex = hashlib.sha256(info_dict).hexdigest()
    torrent = (
        b"d"
        + _bencode_bytes(b"announce")
        + _bencode_bytes(b"https://tracker.example.test/announce")
        + _bencode_bytes(b"info")
        + info_dict
        + b"e"
    )
    return torrent, sha1_hex, sha256_hex
