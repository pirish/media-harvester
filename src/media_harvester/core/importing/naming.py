"""Safe zero-eval Naming Template Engine with live preview parity (FR-006, SC-003)."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import Any

from media_harvester.core.importing.models import (
    ColonReplacementMode,
    NamingConfigDTO,
    NamingPreviewResultDTO,
)

# Matches `{prefix + TokenName[:modifier] + suffix}` without allowing eval or attribute traversal.
_BLOCK_RE = re.compile(
    r"\{(?P<prefix>[^A-Za-z0-9{}]*?)(?P<token>[A-Za-z][A-Za-z0-9 _-]*?)"
    r"(?::(?P<mod>[A-Za-z0-9_]+))?(?P<suffix>[^A-Za-z0-9{}]*?)\}"
)
_ILLEGAL_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_MULTI_SPACE_RE = re.compile(r"\s{2,}")
_CLEAN_RE = re.compile(r"[^A-Za-z0-9 ]+")
_SMART_COLON_RE = re.compile(r"\s*:\s*")
_MAX_SEGMENT_BYTES = 240


def _apply_colon_replacement(text: str, mode: ColonReplacementMode) -> str:
    if ":" not in text:
        return text
    if mode == "delete":
        return text.replace(":", "")
    if mode == "dash":
        return text.replace(":", "-")
    if mode == "space_dash":
        return _SMART_COLON_RE.sub(" - ", text)
    if mode == "space_dash_space":
        return text.replace(":", " - ")
    # smart: "Title: Subtitle" -> "Title - Subtitle", trailing colon deleted
    cleaned = _SMART_COLON_RE.sub(" - ", text)
    return cleaned.rstrip(" -")


def sanitize_segment(
    raw: str,
    *,
    replace_illegal_characters: bool = True,
    colon_replacement: ColonReplacementMode = "space_dash",
    max_bytes: int = _MAX_SEGMENT_BYTES,
) -> str:
    """Sanitize a single path segment deterministically across OSes."""
    text = unicodedata.normalize("NFC", raw)
    if replace_illegal_characters:
        text = _apply_colon_replacement(text, colon_replacement)
        text = _ILLEGAL_CHARS_RE.sub("", text)
    text = _MULTI_SPACE_RE.sub(" ", text).strip(" .")
    if not text:
        return "Untitled"

    encoded = text.encode("utf-8")
    if len(encoded) > max_bytes:
        # Truncate cleanly on UTF-8 byte boundary
        truncated = encoded[:max_bytes]
        while True:
            try:
                text = truncated.decode("utf-8").strip(" .")
                break
            except UnicodeDecodeError:
                truncated = truncated[:-1]
    return text or "Untitled"


def _format_token_value(value: Any, modifier: str | None) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        text = " ".join(str(x).strip() for x in value if str(x).strip())
    else:
        text = str(value).strip()
    if not text:
        return ""
    if not modifier:
        return text

    mod_lower = modifier.lower()
    if mod_lower == "upper":
        return text.upper()
    if mod_lower == "lower":
        return text.lower()
    if mod_lower == "clean":
        return _MULTI_SPACE_RE.sub(" ", _CLEAN_RE.sub(" ", text)).strip()

    # Numeric zero-padding like `00`, `000`, `02d`, or `03d`
    if set(mod_lower) == {"0"} and len(mod_lower) >= 2:
        width = len(mod_lower)
        try:
            return f"{int(float(text)):0{width}d}"
        except ValueError:
            return text
    pad_match = re.fullmatch(r"0([1-9]\d*)d?", mod_lower)
    if pad_match:
        width = int(pad_match.group(1))
        try:
            return f"{int(float(text)):0{width}d}"
        except ValueError:
            return text
    return text


def render_template_string(template: str, tokens: Mapping[str, Any]) -> str:
    """Render a safe token template; optional blocks collapse cleanly when value is empty."""
    lower_lookup: dict[str, Any] = {k.lower(): v for k, v in tokens.items()}

    def _replace(match: re.Match[str]) -> str:
        prefix = match.group("prefix") or ""
        token_name = (match.group("token") or "").strip()
        mod = match.group("mod")
        suffix = match.group("suffix") or ""

        raw_val = lower_lookup.get(token_name.lower())
        formatted = _format_token_value(raw_val, mod)
        if not formatted:
            return ""
        return f"{prefix}{formatted}{suffix}"

    rendered = _BLOCK_RE.sub(_replace, template)
    # Collapse leftover empty wrapper brackets/parens like `[]` or `()`
    rendered = re.sub(r"\(\s*\)|\[\s*\]", "", rendered)
    rendered = _MULTI_SPACE_RE.sub(" ", rendered).strip()
    return rendered


class NamingTemplateEngine:
    """Formats deterministic folder and file paths matching 100% between preview and disk."""

    @staticmethod
    def format_relative_path(
        config: NamingConfigDTO,
        tokens: Mapping[str, Any],
        *,
        extension: str,
    ) -> NamingPreviewResultDTO:
        ext = extension.strip().lower()
        if ext and not ext.startswith("."):
            ext = f".{ext}"

        folder_segments: list[str] = []
        # Split template segments BEFORE token substitution so `/` inside token values
        # (e.g., "Mission: Impossible / Part 1?" or "../") cannot inject subdirectories.
        for raw_seg_template in config.folder_format.replace("\\", "/").split("/"):
            stripped_tpl = raw_seg_template.strip()
            if not stripped_tpl or stripped_tpl in (".", ".."):
                continue
            rendered_seg = render_template_string(stripped_tpl, tokens)
            if not rendered_seg:
                continue
            folder_segments.append(
                sanitize_segment(
                    rendered_seg,
                    replace_illegal_characters=config.replace_illegal_characters,
                    colon_replacement=config.colon_replacement,
                )
            )
        folder_name = "/".join(folder_segments) if folder_segments else "Library"

        raw_file = render_template_string(config.file_format, tokens)
        # Ensure file name stays a single path segment (slashes sanitized as illegal chars)
        max_stem_bytes = max(32, _MAX_SEGMENT_BYTES - len(ext.encode("utf-8")))
        stem = sanitize_segment(
            raw_file,
            replace_illegal_characters=config.replace_illegal_characters,
            colon_replacement=config.colon_replacement,
            max_bytes=max_stem_bytes,
        )
        file_name = f"{stem}{ext}"
        rel_path = str(PurePosixPath(folder_name) / file_name)
        return NamingPreviewResultDTO(
            folder_name=folder_name,
            file_name=file_name,
            relative_path=rel_path,
        )
