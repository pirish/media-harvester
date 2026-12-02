"""Natural numeric & disc+track sorting and multi-file part numbering (`007-media-audiobooks`).

Ensures `2.mp3` precedes `10.mp3`, `CD01/Track 01.mp3` precedes `CD02/Track 01.mp3`,
and `{PartNumber:00}` auto-widens cleanly when an audiobook has 100+ parts (Clarification Q2).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

_NATURAL_CHUNK_RE = re.compile(r"(\d+)")
_DISC_DIR_RE = re.compile(
    r"^(?:cd|disc|disk|part|pt|vol(?:ume)?|side|tape)[\s._-]*(\d+)$",
    re.IGNORECASE,
)
_DISC_INLINE_RE = re.compile(
    r"(?:^|[\s._\-\(\[])(?:cd|disc|disk|vol(?:ume)?)[\s._-]*(\d+)\b",
    re.IGNORECASE,
)
_PART_MOD_RE = re.compile(r"\{([^}]*PartNumber[^}]*)\}", re.IGNORECASE)
_PART_ZERO_PAD_RE = re.compile(r":(0+)(\d*)d?", re.IGNORECASE)


def is_disc_or_part_directory(name: str) -> bool:
    """Return True if a directory name represents a multi-disc/part sub-folder (e.g., CD01)."""
    return bool(_DISC_DIR_RE.fullmatch(name.strip()))


def natural_key(text: str) -> tuple[tuple[int, int | str], ...]:
    """Produce a natural sort key where numeric tokens compare as integers."""
    parts = _NATURAL_CHUNK_RE.split(text.casefold())
    out: list[tuple[int, int | str]] = []
    for part in parts:
        if not part:
            continue
        if part.isdigit():
            out.append((0, int(part)))
        else:
            out.append((1, part))
    return tuple(out)


def _disc_number_from_parts(rel_parts: tuple[str, ...]) -> tuple[int, int]:
    """Extract (has_disc_dir, disc_number) from directory segments or filename."""
    for seg in rel_parts[:-1]:
        m = _DISC_DIR_RE.fullmatch(seg.strip())
        if m:
            return (0, int(m.group(1)))
    if rel_parts:
        m_inline = _DISC_INLINE_RE.search(rel_parts[-1])
        if m_inline:
            return (0, int(m_inline.group(1)))
    return (1, 0)


def audio_path_sort_key(
    path: Path,
    root: Path | None = None,
) -> tuple[tuple[int, int], tuple[tuple[tuple[int, int | str], ...], ...]]:
    """Deterministic sort key prioritizing disc order, then natural path segment ordering."""
    if root is not None:
        try:
            rel = path.relative_to(root)
            parts = rel.parts
        except ValueError:
            parts = path.parts
    else:
        parts = path.parts
    disc_key = _disc_number_from_parts(parts)
    seg_keys = tuple(natural_key(seg) for seg in parts)
    return (disc_key, seg_keys)


def natural_sort_audio_paths(paths: Sequence[Path], root: Path | None = None) -> list[Path]:
    """Sort audio files deterministically by disc+track and natural numeric order."""
    return sorted(paths, key=lambda p: audio_path_sort_key(p, root=root))


def compute_part_pad_width(total_parts: int, min_width: int = 2) -> int:
    """Auto-widen zero-padding width so 100+ parts format as 001..120 instead of 01..120."""
    return max(min_width, len(str(max(1, total_parts))))


def format_part_number(part_number: int, total_parts: int, min_width: int = 2) -> str:
    width = compute_part_pad_width(total_parts, min_width=min_width)
    return f"{part_number:0{width}d}"


def widen_part_number_template(template: str, total_parts: int) -> str:
    """Widen `{PartNumber:00}` modifiers in a naming template when `total_parts >= 100`."""
    needed = len(str(max(1, total_parts)))

    def _replace_block(match: re.Match[str]) -> str:
        inner = match.group(1)

        def _widen_mod(mod_match: re.Match[str]) -> str:
            zeros = mod_match.group(1)
            digits = mod_match.group(2)
            current_w = int(digits) if digits else len(zeros)
            target_w = max(current_w, needed)
            return f":{'0' * target_w}"

        if ":" in inner:
            updated = _PART_ZERO_PAD_RE.sub(_widen_mod, inner)
            return "{" + updated + "}"
        return "{" + inner + f":{'0' * max(2, needed)}" + "}"

    return _PART_MOD_RE.sub(_replace_block, template)
