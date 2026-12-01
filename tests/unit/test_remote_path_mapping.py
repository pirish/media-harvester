"""Unit tests for Remote Path Mapping (FR-008, Clarification Q2, T026)."""

from __future__ import annotations

from datetime import UTC, datetime

from media_harvester.core.downloads.models import RemotePathMappingDTO
from media_harvester.core.downloads.paths import RemotePathMapper, normalize_path_separators


def _mapping(
    mapping_id: str,
    host: str,
    remote_path: str,
    local_path: str,
) -> RemotePathMappingDTO:
    now = datetime.now(UTC)
    return RemotePathMappingDTO(
        mapping_id=mapping_id,
        host=host,
        remote_path=remote_path,
        local_path=local_path,
        created_at=now,
        updated_at=now,
    )


def test_normalize_path_separators_handles_windows_and_repeated_slashes() -> None:
    assert normalize_path_separators(r"C:\Downloads\Movies\\") == "C:/Downloads/Movies/"
    assert normalize_path_separators("/data//completed/") == "/data/completed/"
    assert normalize_path_separators("/") == "/"
    assert normalize_path_separators("   ") == ""


def test_case_insensitive_host_and_longest_prefix_precedence() -> None:
    mappings = [
        _mapping("m1", "QBITTORRENT.LOCAL", "/downloads/", "/mnt/nas/downloads/"),
        _mapping("m2", "qbittorrent.local", "/downloads/movies/", "/mnt/fast-nvme/movies/"),
        _mapping("m3", "sabnzbd.local", "/downloads/movies/", "/mnt/sab/movies/"),
    ]

    # Longest prefix wins on matching host (case-insensitive)
    translated = RemotePathMapper.translate(
        client_host="qbittorrent.local",
        remote_path="/downloads/movies/The.Matrix.1999/movie.mkv",
        mappings=mappings,
    )
    assert translated == "/mnt/fast-nvme/movies/The.Matrix.1999/movie.mkv"

    # General prefix matches sibling folder
    translated_tv = RemotePathMapper.translate(
        client_host="QBITTORRENT.local",
        remote_path="/downloads/tv/Show.S01E01.mkv",
        mappings=mappings,
    )
    assert translated_tv == "/mnt/nas/downloads/tv/Show.S01E01.mkv"

    # Exact prefix match
    translated_exact = RemotePathMapper.translate(
        client_host="qbittorrent.local",
        remote_path="/downloads/movies",
        mappings=mappings,
    )
    assert translated_exact == "/mnt/fast-nvme/movies"

    # Different host uses its own mapping
    translated_sab = RemotePathMapper.translate(
        client_host="SABNZBD.LOCAL",
        remote_path="/downloads/movies/Release",
        mappings=mappings,
    )
    assert translated_sab == "/mnt/sab/movies/Release"


def test_boundary_safety_and_windows_remote_paths() -> None:
    mappings = [
        _mapping("m1", "win-box", r"D:\Complete\Movies", "/mnt/win-movies"),
        _mapping("m2", "docker-host", "/downloads", "/mnt/local-dl"),
    ]

    # Windows backslash path normalized and remapped cleanly
    assert (
        RemotePathMapper.translate(
            client_host="WIN-BOX",
            remote_path=r"D:\Complete\Movies\Dune.2021\Dune.mkv",
            mappings=mappings,
        )
        == "/mnt/win-movies/Dune.2021/Dune.mkv"
    )

    # Prefix boundary check: /downloads must NOT rewrite /downloads2
    assert (
        RemotePathMapper.translate(
            client_host="docker-host",
            remote_path="/downloads2/other.mkv",
            mappings=mappings,
        )
        == "/downloads2/other.mkv"
    )
    assert (
        RemotePathMapper.translate(
            client_host="unknown-host",
            remote_path="/downloads/other.mkv",
            mappings=mappings,
        )
        == "/downloads/other.mkv"
    )
    assert (
        RemotePathMapper.translate(
            client_host="docker-host",
            remote_path=None,
            mappings=mappings,
        )
        is None
    )
