"""Deterministic Remote Path Mapping translation (case-insensitive host, cross-platform)."""

from __future__ import annotations

import re
from collections.abc import Sequence

from media_harvester.core.downloads.models import RemotePathMappingDTO

_MULTI_SLASH_RE = re.compile(r"/{2,}")


def normalize_path_separators(raw: str) -> str:
    """Normalize backslashes to forward slashes and collapse repeated slashes."""
    replaced = raw.strip().replace("\\", "/")
    if not replaced:
        return ""
    return _MULTI_SLASH_RE.sub("/", replaced)


def _normalize_prefix(raw: str) -> str:
    norm = normalize_path_separators(raw)
    if not norm:
        return ""
    if norm == "/":
        return "/"
    return norm.rstrip("/") + "/"


def _is_windows_drive_path(norm: str) -> bool:
    return len(norm) >= 2 and norm[1] == ":" and norm[0].isalpha()


class RemotePathMapper:
    """Translates external client paths into local host paths via longest-prefix matching."""

    @staticmethod
    def translate(
        *,
        client_host: str,
        remote_path: str | None,
        mappings: Sequence[RemotePathMappingDTO],
    ) -> str | None:
        if not remote_path or not remote_path.strip():
            return None

        target_host = client_host.strip().lower()
        norm_reported = normalize_path_separators(remote_path)
        if not norm_reported:
            return None

        reported_for_match = norm_reported.rstrip("/")
        best_mapping: RemotePathMappingDTO | None = None
        best_prefix_len = -1
        best_suffix = ""

        for mapping in mappings:
            if mapping.host.strip().lower() != target_host:
                continue
            prefix_with_slash = _normalize_prefix(mapping.remote_path)
            if not prefix_with_slash:
                continue
            prefix_no_slash = (
                "/" if prefix_with_slash == "/" else prefix_with_slash.rstrip("/")
            )

            case_insensitive = _is_windows_drive_path(prefix_with_slash)
            cmp_reported = reported_for_match.lower() if case_insensitive else reported_for_match
            cmp_prefix_slash = prefix_with_slash.lower() if case_insensitive else prefix_with_slash
            cmp_prefix_no_slash = prefix_no_slash.lower() if case_insensitive else prefix_no_slash

            matched = False
            suffix = ""
            if cmp_reported == cmp_prefix_no_slash:
                matched = True
                suffix = ""
            elif cmp_reported.startswith(cmp_prefix_slash):
                matched = True
                suffix = reported_for_match[len(prefix_with_slash) :]
            elif prefix_with_slash == "/" and reported_for_match.startswith("/"):
                matched = True
                suffix = reported_for_match[1:]

            if matched and len(prefix_with_slash) > best_prefix_len:
                best_mapping = mapping
                best_prefix_len = len(prefix_with_slash)
                best_suffix = suffix

        if best_mapping is None:
            return norm_reported

        local_base = normalize_path_separators(best_mapping.local_path)
        if not best_suffix:
            return local_base.rstrip("/") if local_base != "/" else "/"
        if local_base == "/":
            return f"/{best_suffix.lstrip('/')}"
        return f"{local_base.rstrip('/')}/{best_suffix.lstrip('/')}"
