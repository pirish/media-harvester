"""Canonical Harvester local path validation & containment guards (`014`, `FR-008`, `FR-018`)."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from pathlib import Path


class PathContainmentError(ValueError):
    """Raised when a reported path contains traversal, is non-absolute, or escapes roots."""


def validate_canonical_path(raw_path: str, *, field_name: str = "path") -> Path:
    """Validate that `raw_path` is a safe absolute canonical local path (no `..`, no NUL)."""
    cleaned = raw_path.strip()
    if not cleaned:
        raise PathContainmentError(f"{field_name} must not be empty.")
    if "\x00" in cleaned or "\r" in cleaned or "\n" in cleaned:
        raise PathContainmentError(f"{field_name} contains forbidden control characters.")
    p = Path(cleaned)
    if not p.is_absolute():
        raise PathContainmentError(f"{field_name} must be an absolute canonical path: '{cleaned}'.")
    if ".." in p.parts:
        raise PathContainmentError(f"{field_name} must not contain traversal segments ('..').")
    return p


def _verify_file_within_roots_sync(
    candidate: Path,
    allowed_roots: Sequence[Path],
    *,
    require_exists: bool = True,
) -> tuple[Path, Path, int]:
    """Resolve symlinks and verify `candidate` resides strictly inside one of `allowed_roots`."""
    resolved_roots = [r.resolve(strict=False) for r in allowed_roots if str(r).strip()]
    if not resolved_roots:
        raise PathContainmentError("No authorized root folders are configured for this domain.")

    resolved_candidate = candidate.resolve(strict=False)
    matched_root: Path | None = None
    for root in resolved_roots:
        if resolved_candidate == root or resolved_candidate.is_relative_to(root):
            matched_root = root
            break
    if matched_root is None:
        raise PathContainmentError(
            f"Path '{candidate}' escapes authorized domain root folders."
        )

    size_bytes = 0
    if require_exists:
        if not resolved_candidate.exists() or not resolved_candidate.is_file():
            raise PathContainmentError(
                f"Reported destination file does not exist or is not a readable file: '{candidate}'"
            )
        size_bytes = int(resolved_candidate.stat().st_size)
    return resolved_candidate, matched_root, size_bytes


async def verify_path_within_roots(
    raw_path: str,
    allowed_roots: Sequence[Path],
    *,
    field_name: str = "destination_path",
    require_exists: bool = True,
) -> tuple[Path, Path, int]:
    """Async read-only check that `raw_path` is canonical, inside `allowed_roots`, and exists."""
    candidate = validate_canonical_path(raw_path, field_name=field_name)
    return await asyncio.to_thread(
        _verify_file_within_roots_sync,
        candidate,
        list(allowed_roots),
        require_exists=require_exists,
    )


def _verify_existing_file_sync(candidate: Path) -> tuple[Path, int]:
    resolved = candidate.resolve(strict=False)
    if not resolved.exists() or not resolved.is_file():
        raise PathContainmentError(
            f"Reported source/staged file does not exist or is not a file: '{candidate}'"
        )
    return resolved, int(resolved.stat().st_size)


async def verify_existing_canonical_file(
    raw_path: str, *, field_name: str = "path"
) -> tuple[Path, int]:
    """Validate canonical path and verify file exists on disk (read-only)."""
    candidate = validate_canonical_path(raw_path, field_name=field_name)
    return await asyncio.to_thread(_verify_existing_file_sync, candidate)
