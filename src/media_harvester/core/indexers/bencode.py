"""Strict pure-Python bencode parser, raw-slice torrent info_hash extractor & magnet validator."""

from __future__ import annotations

import base64
import hashlib
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlsplit

from media_harvester.core.indexers.models import DescriptorValidationError

_MAX_BENCODE_DEPTH = 64
_HEX40_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_BASE32_32_RE = re.compile(r"^[A-Z2-7]{32}$")
_BTMH_V2_RE = re.compile(r"^1220([0-9a-fA-F]{64})$")


@dataclass(frozen=True, slots=True)
class TorrentMetadataSummary:
    name: str | None
    info_hash: str
    info_hash_v2: str | None
    meta_version: int


class _BencodeDecoder:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self._len = len(data)
        self._pos = 0
        self.info_slice: tuple[int, int] | None = None

    def decode_root_dict(self) -> dict[bytes, Any]:
        if self._len == 0 or self._data[0:1] != b"d":
            raise DescriptorValidationError(
                "DESCRIPTOR_INVALID_TORRENT",
                "Torrent payload is not a valid bencoded dictionary.",
            )
        root = self._parse_value(depth=0, is_root=True)
        if self._pos != self._len:
            raise DescriptorValidationError(
                "DESCRIPTOR_INVALID_TORRENT",
                "Torrent payload contains unexpected trailing bytes.",
            )
        if not isinstance(root, dict):
            raise DescriptorValidationError(
                "DESCRIPTOR_INVALID_TORRENT",
                "Torrent payload root must be a bencoded dictionary.",
            )
        return root

    def _parse_value(self, *, depth: int, is_root: bool = False) -> Any:
        if depth > _MAX_BENCODE_DEPTH:
            raise DescriptorValidationError(
                "DESCRIPTOR_INVALID_TORRENT",
                "Torrent bencode nesting depth exceeds safety limit.",
            )
        if self._pos >= self._len:
            raise DescriptorValidationError(
                "DESCRIPTOR_INVALID_TORRENT",
                "Unexpected end of torrent bencode stream.",
            )
        token = self._data[self._pos : self._pos + 1]
        if token == b"i":
            return self._parse_int()
        if token == b"l":
            return self._parse_list(depth + 1)
        if token == b"d":
            return self._parse_dict(depth + 1, capture_info=is_root)
        if b"0" <= token <= b"9":
            return self._parse_bytes()
        raise DescriptorValidationError(
            "DESCRIPTOR_INVALID_TORRENT",
            "Invalid bencode token encountered in torrent payload.",
        )

    def _parse_int(self) -> int:
        self._pos += 1  # consume 'i'
        end = self._data.find(b"e", self._pos)
        if end == -1:
            raise DescriptorValidationError(
                "DESCRIPTOR_INVALID_TORRENT", "Unterminated bencode integer."
            )
        raw = self._data[self._pos : end]
        if (
            not raw
            or raw == b"-0"
            or (len(raw) > 1 and raw.startswith(b"0"))
            or raw.startswith(b"-0")
        ):
            raise DescriptorValidationError(
                "DESCRIPTOR_INVALID_TORRENT", "Malformed bencode integer encoding."
            )
        try:
            val = int(raw.decode("ascii"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise DescriptorValidationError(
                "DESCRIPTOR_INVALID_TORRENT", "Non-numeric bencode integer."
            ) from exc
        self._pos = end + 1
        return val

    def _parse_bytes(self) -> bytes:
        colon = self._data.find(b":", self._pos)
        if colon == -1:
            raise DescriptorValidationError(
                "DESCRIPTOR_INVALID_TORRENT", "Unterminated bencode byte-string length."
            )
        length_raw = self._data[self._pos : colon]
        if not length_raw or (len(length_raw) > 1 and length_raw.startswith(b"0")):
            raise DescriptorValidationError(
                "DESCRIPTOR_INVALID_TORRENT", "Malformed bencode byte-string length."
            )
        try:
            length = int(length_raw.decode("ascii"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise DescriptorValidationError(
                "DESCRIPTOR_INVALID_TORRENT", "Invalid bencode byte-string length."
            ) from exc
        if length < 0:
            raise DescriptorValidationError(
                "DESCRIPTOR_INVALID_TORRENT", "Negative bencode byte-string length."
            )
        start = colon + 1
        end = start + length
        if end > self._len:
            raise DescriptorValidationError(
                "DESCRIPTOR_INVALID_TORRENT", "Truncated bencode byte string."
            )
        self._pos = end
        return self._data[start:end]

    def _parse_list(self, depth: int) -> list[Any]:
        self._pos += 1  # consume 'l'
        items: list[Any] = []
        while self._pos < self._len and self._data[self._pos : self._pos + 1] != b"e":
            items.append(self._parse_value(depth=depth))
        if self._pos >= self._len:
            raise DescriptorValidationError(
                "DESCRIPTOR_INVALID_TORRENT", "Unterminated bencode list."
            )
        self._pos += 1
        return items

    def _parse_dict(self, depth: int, *, capture_info: bool = False) -> dict[bytes, Any]:
        self._pos += 1  # consume 'd'
        out: dict[bytes, Any] = {}
        while self._pos < self._len and self._data[self._pos : self._pos + 1] != b"e":
            if not (b"0" <= self._data[self._pos : self._pos + 1] <= b"9"):
                raise DescriptorValidationError(
                    "DESCRIPTOR_INVALID_TORRENT", "Bencode dictionary keys must be byte strings."
                )
            key = self._parse_bytes()
            val_start = self._pos
            val = self._parse_value(depth=depth)
            val_end = self._pos
            if capture_info and key == b"info":
                self.info_slice = (val_start, val_end)
            out[key] = val
        if self._pos >= self._len:
            raise DescriptorValidationError(
                "DESCRIPTOR_INVALID_TORRENT", "Unterminated bencode dictionary."
            )
        self._pos += 1
        return out


def parse_torrent_metadata(content: bytes) -> TorrentMetadataSummary:
    """Validate .torrent bytes and extract BitTorrent v1 SHA-1 and/or v2 SHA-256 info_hash."""
    decoder = _BencodeDecoder(content)
    root = decoder.decode_root_dict()

    info = root.get(b"info")
    if not isinstance(info, dict) or decoder.info_slice is None:
        raise DescriptorValidationError(
            "DESCRIPTOR_INVALID_TORRENT",
            "Torrent payload is missing a valid 'info' dictionary.",
        )

    has_v1_pieces = isinstance(info.get(b"pieces"), bytes) and len(info[b"pieces"]) > 0
    meta_version_raw = info.get(b"meta version")
    has_v2_tree = meta_version_raw == 2 and isinstance(info.get(b"file tree"), dict)
    if not has_v1_pieces and not has_v2_tree:
        raise DescriptorValidationError(
            "DESCRIPTOR_INVALID_TORRENT",
            "Torrent 'info' dictionary contains neither v1 pieces nor v2 file tree.",
        )

    raw_info_bytes = content[decoder.info_slice[0] : decoder.info_slice[1]]
    sha1_hex = hashlib.sha1(raw_info_bytes).hexdigest()
    sha256_hex = hashlib.sha256(raw_info_bytes).hexdigest()

    if has_v2_tree and not has_v1_pieces:
        info_hash = sha256_hex[:40]
        info_hash_v2: str | None = sha256_hex
        meta_version = 2
    elif has_v2_tree and has_v1_pieces:
        info_hash = sha1_hex
        info_hash_v2 = sha256_hex
        meta_version = 2
    else:
        info_hash = sha1_hex
        info_hash_v2 = None
        meta_version = 1

    raw_name = info.get(b"name.utf-8") or info.get(b"name")
    name = raw_name.decode("utf-8", errors="replace") if isinstance(raw_name, bytes) else None
    return TorrentMetadataSummary(
        name=name,
        info_hash=info_hash.lower(),
        info_hash_v2=info_hash_v2.lower() if info_hash_v2 else None,
        meta_version=meta_version,
    )


def normalize_info_hash(value: str | None) -> str | None:
    """Normalize a 40-char hex, 32-char base32, or 64-char v2 hex info hash to lowercase."""
    if not value or not value.strip():
        return None
    cleaned = value.strip()
    if _HEX40_RE.match(cleaned):
        return cleaned.lower()
    if len(cleaned) == 64 and all(c in "0123456789abcdefABCDEF" for c in cleaned):
        return cleaned.lower()
    upper = cleaned.upper()
    if _BASE32_32_RE.match(upper):
        try:
            decoded = base64.b32decode(upper)
            if len(decoded) == 20:
                return decoded.hex().lower()
        except ValueError:
            return None
    return None


def validate_magnet_uri(uri: str) -> tuple[str, str | None, str | None]:
    """Validate magnet:? URI and return (uri, info_hash_v1_or_trunc, info_hash_v2)."""
    cleaned = uri.strip()
    if not cleaned.lower().startswith("magnet:?"):
        raise DescriptorValidationError(
            "DESCRIPTOR_INVALID_MAGNET",
            "Magnet URI must begin with 'magnet:?'.",
        )
    parts = urlsplit(cleaned)
    params = parse_qs(parts.query, keep_blank_values=False)
    xt_values = params.get("xt", [])
    info_hash: str | None = None
    info_hash_v2: str | None = None

    for xt in xt_values:
        lower = xt.lower()
        if lower.startswith("urn:btih:"):
            candidate = xt[len("urn:btih:") :]
            normalized = normalize_info_hash(candidate)
            if normalized is None or len(normalized) != 40:
                raise DescriptorValidationError(
                    "DESCRIPTOR_INVALID_MAGNET",
                    "Magnet URI contains an invalid urn:btih info hash.",
                )
            info_hash = normalized
        elif lower.startswith("urn:btmh:"):
            candidate = xt[len("urn:btmh:") :]
            m = _BTMH_V2_RE.match(candidate)
            if m is None:
                raise DescriptorValidationError(
                    "DESCRIPTOR_INVALID_MAGNET",
                    "Magnet URI contains an invalid urn:btmh multihash.",
                )
            info_hash_v2 = m.group(1).lower()

    if info_hash is None and info_hash_v2 is None:
        raise DescriptorValidationError(
            "DESCRIPTOR_INVALID_MAGNET",
            "Magnet URI must contain a valid xt=urn:btih or xt=urn:btmh parameter.",
        )

    effective_hash = info_hash or (info_hash_v2[:40] if info_hash_v2 else None)
    return cleaned, effective_hash, info_hash_v2
