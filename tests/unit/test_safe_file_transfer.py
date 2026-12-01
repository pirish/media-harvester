"""Unit tests for SafeFileTransferEngine & BaselineImportStrategy (SC-002, SC-004, SC-005, Q4)."""

from __future__ import annotations

import errno
import os
import shutil
from pathlib import Path

import pytest

from media_harvester.core.importing.models import ImportBlockedError, ImportSettingsDTO
from media_harvester.core.importing.strategy import BaselineImportStrategy
from media_harvester.core.importing.transfer import SafeFileTransferEngine


def _settings(tmp_path: Path, **overrides: object) -> ImportSettingsDTO:
    data: dict[str, object] = {
        "media_type": "movies",
        "root_folder": str(tmp_path / "library"),
        "use_hardlinks": True,
        "min_free_space_mb": 1,
        "recycle_bin_path": str(tmp_path / "recycle"),
        "recycle_bin_cleanup_days": 0,
        "allowed_extensions": [".mkv", ".mp4"],
        "ignore_samples": True,
    }
    data.update(overrides)
    return ImportSettingsDTO.model_validate(data)


@pytest.mark.asyncio
async def test_torrent_hardlink_preserves_inode_and_zero_sidecars_sc002_sc005(
    tmp_path: Path,
) -> None:
    src = tmp_path / "downloads" / "The.Matrix.1999.mkv"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_bytes(b"movie-payload-bytes-123456")
    dst = tmp_path / "library" / "The Matrix (1999)" / "The Matrix (1999) [Bluray-1080p].mkv"

    engine = SafeFileTransferEngine(stability_check_ms=0)
    outcome = await engine.transfer_file(
        source=src,
        destination=dst,
        relative_path="The Matrix (1999)/The Matrix (1999) [Bluray-1080p].mkv",
        requested_mode="hardlink",
        settings=_settings(tmp_path),
    )

    assert outcome.transfer_mode == "hardlink"
    assert src.exists()
    assert dst.exists()
    # Exact inode equality guarantees zero duplicated bytes and intact torrent seeding
    assert os.stat(src).st_ino == os.stat(dst).st_ino
    # Principle II: ZERO sidecar files written
    assert [p.name for p in dst.parent.iterdir()] == [dst.name]


@pytest.mark.asyncio
async def test_cross_filesystem_exdev_staged_copy_and_mid_copy_failure_cleanup(
    tmp_path: Path,
) -> None:
    src = tmp_path / "dl" / "Movie.mkv"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_bytes(b"x" * 4096)
    dst = tmp_path / "library" / "Movie (2024)" / "Movie.mkv"

    def _raise_exdev(_s: Path, _d: Path) -> None:
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    # 1. Cross-FS fallback copies cleanly via .mh_partial_* and leaves source intact
    engine = SafeFileTransferEngine(stability_check_ms=0, link_fn=_raise_exdev)
    outcome = await engine.transfer_file(
        source=src,
        destination=dst,
        relative_path="Movie (2024)/Movie.mkv",
        requested_mode="hardlink",
        settings=_settings(tmp_path),
    )
    assert outcome.transfer_mode == "copy"
    assert src.exists()
    assert dst.exists()
    assert dst.read_bytes() == src.read_bytes()
    assert not any(".mh_partial_" in p.name for p in dst.parent.iterdir())

    # 2. Simulated mid-copy failure deletes temporary .mh_partial_* leaving zero partial files
    dst2 = tmp_path / "library" / "Broken (2024)" / "Broken.mkv"

    def _truncated_copy(_s: Path, partial: Path) -> None:
        partial.write_bytes(b"half-written")

    broken_engine = SafeFileTransferEngine(
        stability_check_ms=0, link_fn=_raise_exdev, copy_fn=_truncated_copy
    )
    with pytest.raises(ImportBlockedError) as exc_info:
        await broken_engine.transfer_file(
            source=src,
            destination=dst2,
            relative_path="Broken (2024)/Broken.mkv",
            requested_mode="copy",
            settings=_settings(tmp_path),
        )
    assert exc_info.value.code == "COPY_VERIFY_FAILED"
    assert not dst2.exists()
    assert list(dst2.parent.iterdir()) == []


@pytest.mark.asyncio
async def test_usenet_move_cleanup_upgrade_recycle_bin_and_safety_guards(tmp_path: Path) -> None:
    dl_root = tmp_path / "usenet_dl"
    src = dl_root / "SubJob" / "Arrival.2016.mkv"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_bytes(b"new-upgrade-bytes")

    old_lib = tmp_path / "library" / "Arrival (2016)" / "Arrival (2016) [WEBDL-1080p].mkv"
    old_lib.parent.mkdir(parents=True, exist_ok=True)
    old_lib.write_bytes(b"old-quality-bytes")

    # Pre-seed a collision in recycle bin to prove Q4 timestamp suffix handling
    recycle_existing = tmp_path / "recycle" / "Arrival (2016)" / "Arrival (2016) [WEBDL-1080p].mkv"
    recycle_existing.parent.mkdir(parents=True, exist_ok=True)
    recycle_existing.write_bytes(b"earlier-recycled")

    new_lib = tmp_path / "library" / "Arrival (2016)" / "Arrival (2016) [Bluray-1080p].mkv"
    engine = SafeFileTransferEngine(stability_check_ms=0)
    outcome = await engine.transfer_file(
        source=src,
        destination=new_lib,
        relative_path="Arrival (2016)/Arrival (2016) [Bluray-1080p].mkv",
        requested_mode="move",
        settings=_settings(tmp_path),
        replaces_path=old_lib,
        replaces_relative_path="Arrival (2016)/Arrival (2016) [WEBDL-1080p].mkv",
        cleanup_root=dl_root,
    )
    assert outcome.transfer_mode == "move"
    assert not src.exists()
    assert not src.parent.exists()  # empty leftover subfolder pruned
    assert new_lib.read_bytes() == b"new-upgrade-bytes"
    assert not old_lib.exists()
    assert outcome.recycle_bin_path is not None
    assert outcome.recycle_bin_path != recycle_existing
    assert outcome.recycle_bin_path.read_bytes() == b"old-quality-bytes"

    # Destination conflict guard refuses to clobber untracked file
    other_src = tmp_path / "usenet_dl" / "Other.mkv"
    other_src.parent.mkdir(parents=True, exist_ok=True)
    other_src.write_bytes(b"should-not-overwrite")
    with pytest.raises(ImportBlockedError) as conflict_exc:
        await engine.transfer_file(
            source=other_src,
            destination=new_lib,
            relative_path="Arrival (2016)/Arrival (2016) [Bluray-1080p].mkv",
            requested_mode="copy",
            settings=_settings(tmp_path),
        )
    assert conflict_exc.value.code == "DESTINATION_CONFLICT"
    assert new_lib.read_bytes() == b"new-upgrade-bytes"

    # Low free disk space guard blocks transfer cleanly
    low_disk_engine = SafeFileTransferEngine(
        stability_check_ms=0,
        disk_usage_fn=lambda _p: shutil._ntuple_diskusage(10_000, 9_900, 100),
    )
    with pytest.raises(ImportBlockedError) as disk_exc:
        await low_disk_engine.transfer_file(
            source=other_src,
            destination=tmp_path / "library" / "NoSpace" / "Other.mkv",
            relative_path="NoSpace/Other.mkv",
            requested_mode="copy",
            settings=_settings(tmp_path, min_free_space_mb=500),
        )
    assert disk_exc.value.code == "INSUFFICIENT_DISK_SPACE"


def test_import_strategy_classifies_samples_archives_suspicious_and_junk(tmp_path: Path) -> None:
    strat = BaselineImportStrategy("movies")
    exts = [".mkv", ".mp4"]
    assert strat.classify_file(
        tmp_path / "Movie.mkv", size_bytes=2_000_000_000, allowed_extensions=exts
    ).kind == "media"
    assert strat.classify_file(
        tmp_path / "Movie.sample.mkv", size_bytes=20_000_000, allowed_extensions=exts
    ).kind == "sample"
    assert strat.classify_file(
        tmp_path / "packed.rar", size_bytes=500_000_000, allowed_extensions=exts
    ).kind == "archive"
    assert strat.classify_file(
        tmp_path / "codec_installer.exe", size_bytes=500_000, allowed_extensions=exts
    ).kind == "suspicious"
    assert strat.classify_file(
        tmp_path / "release.nfo", size_bytes=2_000, allowed_extensions=exts
    ).kind == "junk"
