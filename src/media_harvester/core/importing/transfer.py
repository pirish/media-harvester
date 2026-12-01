"""Safe non-destructive File Transfer Engine (FR-007, FR-008, SC-002, SC-004, SC-005).

Executes all blocking filesystem I/O inside `asyncio.to_thread` guarded by a bounded
`asyncio.Semaphore` so the event loop is never blocked and NAS I/O never thrashes.
Strictly transfers media files only — ZERO sidecar metadata files or tag writes (Principle II).
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import os
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from media_harvester.core.importing.models import (
    ImportBlockedError,
    ImportSettingsDTO,
    TransferMode,
)


@dataclass(frozen=True, slots=True)
class TransferOutcome:
    source_path: Path
    destination_path: Path
    transfer_mode: TransferMode
    size_bytes: int
    recycle_bin_path: Path | None = None


def _parse_octal_mode(raw: str) -> int | None:
    cleaned = raw.strip()
    if not cleaned:
        return None
    try:
        mode = int(cleaned, 8)
    except ValueError:
        return None
    return mode if 0 <= mode <= 0o7777 else None


def _apply_permissions(path: Path, mode_str: str) -> None:
    mode = _parse_octal_mode(mode_str)
    if mode is None or os.name != "posix":
        return
    with contextlib.suppress(OSError):
        os.chmod(path, mode)


def _same_device(a: Path, b: Path) -> bool:
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return False


def _move_to_recycle_bin(
    existing_file: Path,
    *,
    relative_path: str,
    recycle_bin_root: Path,
) -> Path:
    """Clarification Q4: preserve relative library subfolder path; timestamp suffix on collision."""
    rel = Path(relative_path)
    target = recycle_bin_root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        ts = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
        target = target.with_name(f"{target.stem}.{ts}{target.suffix}")
        counter = 1
        while target.exists():
            target = target.with_name(f"{rel.stem}.{ts}_{counter}{rel.suffix}")
            counter += 1

    try:
        os.replace(existing_file, target)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        staged = target.parent / f".{target.name}.mh_partial_{uuid4().hex[:8]}"
        try:
            shutil.copy2(existing_file, staged)
            if staged.stat().st_size != existing_file.stat().st_size:
                raise OSError("Recycle bin copy size mismatch")
            os.replace(staged, target)
            os.unlink(existing_file)
        finally:
            if staged.exists():
                staged.unlink(missing_ok=True)
    return target


def _prune_empty_dirs(start_dir: Path, *, stop_at: Path | None) -> None:
    """Prune empty leftover download subdirectories strictly below stop_at."""
    if stop_at is None:
        return
    try:
        stop_resolved = stop_at.resolve()
        current = start_dir.resolve()
    except OSError:
        return
    while current != stop_resolved and stop_resolved in current.parents:
        try:
            current.rmdir()
        except OSError:
            break
        current = current.parent


class SafeFileTransferEngine:
    """Bounded-concurrency async wrapper around atomic, seeding-safe filesystem transfers."""

    def __init__(
        self,
        *,
        concurrency: int = 4,
        stability_check_ms: int = 50,
        link_fn: Callable[[Path, Path], None] | None = None,
        copy_fn: Callable[[Path, Path], Any] | None = None,
        disk_usage_fn: Callable[[Path], shutil._ntuple_diskusage] | None = None,
    ) -> None:
        self._semaphore = asyncio.Semaphore(max(1, concurrency))
        self._stability_check_ms = max(0, stability_check_ms)
        self._link_fn = link_fn or os.link
        self._copy_fn = copy_fn or shutil.copy2
        self._disk_usage_fn = disk_usage_fn or shutil.disk_usage

    def _sync_transfer(
        self,
        *,
        source: Path,
        destination: Path,
        relative_path: str,
        requested_mode: TransferMode,
        settings: ImportSettingsDTO,
        replaces_path: Path | None = None,
        replaces_relative_path: str | None = None,
        cleanup_root: Path | None = None,
    ) -> TransferOutcome:
        if not source.exists() or not source.is_file():
            raise ImportBlockedError(
                f"Source file does not exist or is unreadable: {source}",
                code="SOURCE_UNREADABLE",
            )

        # 1. Active-write stability check (prevent importing half-written files)
        stat1 = source.stat()
        if stat1.st_size <= 0:
            raise ImportBlockedError(
                f"Source file '{source.name}' is empty (0 bytes).",
                code="SOURCE_EMPTY",
            )
        if self._stability_check_ms > 0:
            time.sleep(self._stability_check_ms / 1000.0)
            stat2 = source.stat()
            if stat2.st_size != stat1.st_size or stat2.st_mtime_ns != stat1.st_mtime_ns:
                raise ImportBlockedError(
                    f"Source file '{source.name}' is still being written; deferring import.",
                    code="SOURCE_ACTIVE_WRITE",
                )
        src_size = stat1.st_size

        # 2. Ensure destination directory exists
        destination.parent.mkdir(parents=True, exist_ok=True)
        if settings.folder_permissions:
            _apply_permissions(destination.parent, settings.folder_permissions)

        # 3. Collision protection: never blindly clobber an untracked destination file
        resolved_replaces = replaces_path.resolve() if replaces_path else None
        if destination.exists():
            is_same_as_upgrade_target = (
                resolved_replaces is not None and destination.resolve() == resolved_replaces
            )
            if not is_same_as_upgrade_target:
                raise ImportBlockedError(
                    f"Destination file already exists and is not the tracked upgrade target: "
                    f"{destination}",
                    code="DESTINATION_CONFLICT",
                )

        # 4. Pre-transfer free disk space safety check
        same_fs = _same_device(source, destination.parent)
        needs_copy_space = (
            requested_mode in ("copy", "manual_copy")
            or (requested_mode in ("hardlink", "manual_hardlink") and not settings.use_hardlinks)
            or not same_fs
        )
        required_bytes = settings.min_free_space_mb * 1024 * 1024 + (
            src_size if needs_copy_space else 0
        )
        usage = self._disk_usage_fn(destination.parent)
        if usage.free < required_bytes:
            free_mb = usage.free / 1_048_576.0
            req_mb = required_bytes / 1_048_576.0
            raise ImportBlockedError(
                f"Insufficient disk space at '{destination.parent}': "
                f"{free_mb:.1f} MB free, requires {req_mb:.1f} MB.",
                code="INSUFFICIENT_DISK_SPACE",
            )

        # 5. Handle upgrade replacement (preserve in recycle bin if configured, Q4)
        recycled_to: Path | None = None
        if replaces_path is not None and replaces_path.exists():
            if settings.recycle_bin_path.strip():
                recycled_to = _move_to_recycle_bin(
                    replaces_path,
                    relative_path=replaces_relative_path or replaces_path.name,
                    recycle_bin_root=Path(settings.recycle_bin_path.strip()),
                )
            else:
                replaces_path.unlink(missing_ok=True)

        # 6. Execute safe transfer
        actual_mode: TransferMode = requested_mode
        is_manual = requested_mode.startswith("manual_")
        base_mode = requested_mode.removeprefix("manual_")

        def _staged_copy() -> None:
            partial = destination.parent / f".{destination.name}.mh_partial_{uuid4().hex[:8]}"
            try:
                self._copy_fn(source, partial)
                if not partial.exists() or partial.stat().st_size != src_size:
                    raise ImportBlockedError(
                        f"Staged copy size verification failed for '{source.name}'.",
                        code="COPY_VERIFY_FAILED",
                    )
                os.replace(partial, destination)
            finally:
                if partial.exists():
                    partial.unlink(missing_ok=True)

        if base_mode == "hardlink":
            if settings.use_hardlinks:
                try:
                    self._link_fn(source, destination)
                    actual_mode = "manual_hardlink" if is_manual else "hardlink"
                except OSError:
                    # Cross-filesystem (EXDEV) or unsupported FS -> safe staged copy fallback
                    _staged_copy()
                    actual_mode = "manual_copy" if is_manual else "copy"
            else:
                _staged_copy()
                actual_mode = "manual_copy" if is_manual else "copy"
        elif base_mode == "copy":
            _staged_copy()
            actual_mode = "manual_copy" if is_manual else "copy"
        else:
            # Usenet / Move mode: atomic rename on same FS; staged copy+verify+delete cross-FS
            try:
                os.replace(source, destination)
                actual_mode = "manual_move" if is_manual else "move"
            except OSError as exc:
                if exc.errno != errno.EXDEV:
                    raise ImportBlockedError(
                        f"Atomic move failed for '{source.name}': {exc}",
                        code="MOVE_FAILED",
                    ) from exc
                _staged_copy()
                source.unlink(missing_ok=True)
                actual_mode = "manual_move" if is_manual else "move"
            _prune_empty_dirs(source.parent, stop_at=cleanup_root)

        if settings.file_permissions:
            _apply_permissions(destination, settings.file_permissions)

        return TransferOutcome(
            source_path=source,
            destination_path=destination,
            transfer_mode=actual_mode,
            size_bytes=src_size,
            recycle_bin_path=recycled_to,
        )

    async def transfer_file(
        self,
        *,
        source: Path,
        destination: Path,
        relative_path: str,
        requested_mode: TransferMode,
        settings: ImportSettingsDTO,
        replaces_path: Path | None = None,
        replaces_relative_path: str | None = None,
        cleanup_root: Path | None = None,
    ) -> TransferOutcome:
        async with self._semaphore:
            return await asyncio.to_thread(
                self._sync_transfer,
                source=source,
                destination=destination,
                relative_path=relative_path,
                requested_mode=requested_mode,
                settings=settings,
                replaces_path=replaces_path,
                replaces_relative_path=replaces_relative_path,
                cleanup_root=cleanup_root,
            )

    def _sync_rename_library_file(
        self,
        *,
        current_path: Path,
        target_path: Path,
        settings: ImportSettingsDTO,
        library_root: Path,
    ) -> None:
        if not current_path.exists():
            raise ImportBlockedError(
                f"Tracked library file missing on disk: {current_path}",
                code="SOURCE_UNREADABLE",
            )
        if current_path.resolve() == target_path.resolve():
            return
        if target_path.exists():
            raise ImportBlockedError(
                f"Target rename path already exists: {target_path}",
                code="DESTINATION_CONFLICT",
            )
        target_path.parent.mkdir(parents=True, exist_ok=True)
        if settings.folder_permissions:
            _apply_permissions(target_path.parent, settings.folder_permissions)
        os.replace(current_path, target_path)
        _prune_empty_dirs(current_path.parent, stop_at=library_root)

    async def rename_library_file(
        self,
        *,
        current_path: Path,
        target_path: Path,
        settings: ImportSettingsDTO,
        library_root: Path,
    ) -> None:
        async with self._semaphore:
            await asyncio.to_thread(
                self._sync_rename_library_file,
                current_path=current_path,
                target_path=target_path,
                settings=settings,
                library_root=library_root,
            )


# Keep `Any` imported for typing of optional copy_fn
from typing import Any  # noqa: E402
