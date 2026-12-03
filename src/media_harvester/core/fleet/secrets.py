"""Allowlist-sandboxed `${ENV_VAR}` and `file://...` secret substitution for shared manifests."""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from media_harvester.core.logging import get_secret_registry

_ENV_TOKEN_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_FILE_PREFIX = "file://"


class SecretResolutionError(ValueError):
    """Raised when a manifest secret reference is missing, unreadable, or outside allowlist."""


class ManifestSecretResolver:
    """Resolves `${ENV_VAR}` and sandboxed `file://...` references atomically (`FR-005`, `Q4`)."""

    def __init__(self, allowed_dirs: Sequence[Path | str]) -> None:
        self._allowed_roots: tuple[Path, ...] = tuple(
            Path(d).resolve(strict=False) for d in allowed_dirs if str(d).strip()
        )

    def _resolve_file_secret(self, uri: str) -> str:
        raw_path = uri[len(_FILE_PREFIX) :].strip()
        if not raw_path:
            raise SecretResolutionError("Empty file:// secret path in manifest.")
        candidate = Path(raw_path)
        if not candidate.is_absolute():
            raise SecretResolutionError(
                f"Secret file reference must be an absolute path: '{raw_path}'"
            )
        if ".." in candidate.parts:
            raise SecretResolutionError(
                f"Path traversal ('..') is forbidden in secret file reference: '{raw_path}'"
            )

        resolved = candidate.resolve(strict=False)
        if not self._allowed_roots:
            raise SecretResolutionError(
                "No allowed secret directories configured for file:// references."
            )

        permitted = False
        for root in self._allowed_roots:
            try:
                resolved.relative_to(root)
                permitted = True
                break
            except ValueError:
                continue

        if not permitted:
            allowed_str = ", ".join(str(r) for r in self._allowed_roots)
            raise SecretResolutionError(
                f"Secret file '{raw_path}' is outside allowlisted secret directories "
                f"({allowed_str})."
            )

        if not resolved.exists() or not resolved.is_file():
            raise SecretResolutionError(
                f"Secret file does not exist or is not a file: '{raw_path}'"
            )

        value = resolved.read_text(encoding="utf-8").strip()
        if not value:
            raise SecretResolutionError(f"Secret file '{raw_path}' is empty.")
        get_secret_registry().register(value)
        return value

    def _resolve_string(self, text: str) -> str:
        if text.startswith(_FILE_PREFIX):
            return self._resolve_file_secret(text)

        if "${" not in text:
            return text

        registry = get_secret_registry()

        def _replace(match: re.Match[str]) -> str:
            var_name = match.group(1)
            val = os.environ.get(var_name)
            if val is None or val == "":
                raise SecretResolutionError(
                    f"Unresolved environment variable '${{{var_name}}}' in shared manifest."
                )
            registry.register(val)
            return val

        return _ENV_TOKEN_RE.sub(_replace, text)

    def resolve_data(self, payload: Any) -> Any:
        """Recursively substitute all secret placeholders in a parsed YAML/JSON payload."""
        if isinstance(payload, str):
            return self._resolve_string(payload)
        if isinstance(payload, list):
            return [self.resolve_data(item) for item in payload]
        if isinstance(payload, dict):
            return {key: self.resolve_data(val) for key, val in payload.items()}
        return payload
