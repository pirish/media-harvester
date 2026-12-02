from __future__ import annotations

import json
import logging
import re
import threading
from contextlib import suppress
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

import structlog

from media_harvester.core.config import InstanceConfig

REDACTED = "***REDACTED***"

_SENSITIVE_KEY_FRAGMENTS = (
    "password",
    "secret",
    "token",
    "api_key",
    "apikey",
    "x-api-key",
    "authorization",
    "cookie",
    "dsn",
    "database_url",
    "client_secret",
    "private_key",
)

_URL_CREDENTIAL_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://[^:/@\s]+:)([^@\s]+)(@)")
_QUERY_SECRET_RE = re.compile(
    r"([?&](?:apikey|api_key|token|access_token)=)([^&\s\"']+)",
    re.IGNORECASE,
)


class SecretRegistry:
    """Thread-safe registry of live secret strings to scrub from logs and diagnostics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._secrets: set[str] = set()

    def register(self, value: str | None) -> None:
        if value and len(value) >= 4:
            with self._lock:
                self._secrets.add(value)

    def clear(self) -> None:
        with self._lock:
            self._secrets.clear()

    def snapshot(self) -> tuple[str, ...]:
        with self._lock:
            # Redact longer strings first to avoid partial matches
            return tuple(sorted(self._secrets, key=len, reverse=True))


_GLOBAL_SECRET_REGISTRY = SecretRegistry()


def get_secret_registry() -> SecretRegistry:
    return _GLOBAL_SECRET_REGISTRY


def register_config_secrets(config: InstanceConfig) -> None:
    if config.secret_key is not None:
        _GLOBAL_SECRET_REGISTRY.register(config.secret_key.get_secret_value())
    if config.auth_oidc_client_secret is not None:
        _GLOBAL_SECRET_REGISTRY.register(config.auth_oidc_client_secret.get_secret_value())
    if config.admin_password is not None:
        _GLOBAL_SECRET_REGISTRY.register(config.admin_password.get_secret_value())
    if config.database_url is not None:
        raw_url = config.database_url.get_secret_value()
        match = _URL_CREDENTIAL_RE.search(raw_url)
        if match:
            _GLOBAL_SECRET_REGISTRY.register(match.group(2))
    if config.plugin_http_proxy_url is not None:
        raw_proxy = config.plugin_http_proxy_url.get_secret_value()
        _GLOBAL_SECRET_REGISTRY.register(raw_proxy)
        match = _URL_CREDENTIAL_RE.search(raw_proxy)
        if match:
            _GLOBAL_SECRET_REGISTRY.register(match.group(2))


def redact_string(text: str, registry: SecretRegistry | None = None) -> str:
    reg = registry or _GLOBAL_SECRET_REGISTRY
    result = _URL_CREDENTIAL_RE.sub(rf"\1{REDACTED}\3", text)
    result = _QUERY_SECRET_RE.sub(rf"\1{REDACTED}", result)
    for secret in reg.snapshot():
        if secret in result:
            result = result.replace(secret, REDACTED)
    return result


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(fragment in lowered for fragment in _SENSITIVE_KEY_FRAGMENTS)


def redact_value(value: Any, registry: SecretRegistry | None = None) -> Any:
    if isinstance(value, str):
        return redact_string(value, registry)
    if isinstance(value, dict):
        cleaned: dict[Any, Any] = {}
        for k, v in value.items():
            if isinstance(k, str) and _is_sensitive_key(k):
                cleaned[k] = REDACTED
            else:
                cleaned[k] = redact_value(v, registry)
        return cleaned
    if isinstance(value, list):
        return [redact_value(item, registry) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_value(item, registry) for item in value)
    return value


def _redact_processor(
    _logger: Any,
    _method_name: str,
    event_dict: structlog.typing.EventDict,
) -> structlog.typing.EventDict:
    cleaned = redact_value(dict(event_dict))
    return cleaned  # type: ignore[no-any-return]


def get_log_file_path(data_dir: Path) -> Path:
    return data_dir / "logs" / "harvester.log"


def configure_logging(config: InstanceConfig) -> Path:
    """Configure structlog + rotating JSONL file handler with correlation IDs and redaction."""
    register_config_secrets(config)
    log_path = get_log_file_path(config.data_dir)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    level_num = getattr(logging, config.log_level.upper(), logging.INFO)

    shared_processors: list[structlog.typing.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        _redact_processor,
    ]

    console_renderer: structlog.typing.Processor = (
        structlog.processors.JSONRenderer()
        if config.log_format == "json"
        else structlog.dev.ConsoleRenderer(colors=False)
    )
    console_extra: list[structlog.typing.Processor] = (
        [structlog.processors.format_exc_info] if config.log_format == "json" else []
    )

    console_formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            *console_extra,
            console_renderer,
        ],
    )
    file_formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
    )

    root_logger = logging.getLogger()
    for existing in list(root_logger.handlers):
        root_logger.removeHandler(existing)
        with suppress(Exception):
            existing.close()

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(console_formatter)

    file_handler = RotatingFileHandler(
        log_path,
        maxBytes=config.log_max_bytes,
        backupCount=config.log_backup_count,
        encoding="utf-8",
    )
    file_handler.setFormatter(file_formatter)

    root_logger.addHandler(stream_handler)
    root_logger.addHandler(file_handler)
    root_logger.setLevel(level_num)

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )

    structlog.contextvars.bind_contextvars(instance_id=config.instance_id)
    return log_path


def read_recent_logs(
    log_path: Path,
    *,
    limit: int = 200,
    level: str | None = None,
) -> list[dict[str, Any]]:
    if not log_path.exists():
        return []
    raw_lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    entries: list[dict[str, Any]] = []
    target_level = level.lower() if level else None
    for line in raw_lines:
        if not line.strip():
            continue
        scrubbed = redact_string(line)
        try:
            parsed = json.loads(scrubbed)
            if not isinstance(parsed, dict):
                parsed = {"event": scrubbed, "level": "info"}
        except json.JSONDecodeError:
            parsed = {"event": scrubbed, "level": "info"}
        if target_level and str(parsed.get("level", "")).lower() != target_level:
            continue
        entries.append(parsed)
    return entries[-limit:]
