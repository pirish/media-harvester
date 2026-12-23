from __future__ import annotations

import json
import os
import re
import tomllib
from pathlib import Path
from typing import Any, Literal, cast

import yaml
from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

MediaType = Literal["movies", "audiobooks", "tv", "music", "books"]
VALID_MEDIA_TYPES: tuple[MediaType, ...] = ("movies", "audiobooks", "tv", "music", "books")
VALID_MEDIA_TYPE_SET: frozenset[str] = frozenset(VALID_MEDIA_TYPES)

AuthMode = Literal["forms", "basic", "external", "none", "oidc"]
ProcessRole = Literal["all", "web", "worker"]
InstanceMode = Literal["single", "multi"]
Role = Literal["admin", "curator", "readonly"]
LogFormat = Literal["json", "console"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]

_INSTANCE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_SCHEMA_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,62}$")
_PENDING_FILE_DATA: dict[str, Any] = {}


class RoleMappingRule(BaseModel):
    role: Role
    allowed_media_types: list[MediaType] | None = None


class _ConfigFileSettingsSource(PydanticBaseSettingsSource):
    """Load YAML or TOML configuration file as lowest non-default priority source."""

    def __init__(self, settings_cls: type[BaseSettings], file_data: dict[str, Any]) -> None:
        super().__init__(settings_cls)
        self._file_data = file_data

    def get_field_value(self, field: Any, field_name: str) -> tuple[Any, str, bool]:
        val = self._file_data.get(field_name)
        return val, field_name, False

    def __call__(self) -> dict[str, Any]:
        return dict(self._file_data)


def _read_config_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Configuration file not found: {path}")
    suffix = path.suffix.lower()
    raw = path.read_bytes()
    if suffix == ".toml":
        parsed = tomllib.loads(raw.decode("utf-8"))
    elif suffix in {".yaml", ".yml"}:
        loaded = yaml.safe_load(raw.decode("utf-8"))
        parsed = {} if loaded is None else loaded
    else:
        raise ValueError(
            f"Unsupported configuration file format '{suffix}' (use .yaml, .yml, or .toml)"
        )
    if not isinstance(parsed, dict):
        raise ValueError(f"Configuration file {path} must contain a top-level mapping")
    return dict(parsed)


def _parse_media_types(raw: Any) -> tuple[MediaType, ...]:
    if raw is None:
        items: list[str] = []
    elif isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            items = []
        elif stripped.startswith("["):
            loaded = json.loads(stripped)
            if not isinstance(loaded, list):
                raise ValueError("enabled_media_types JSON value must be a list")
            items = [str(x).strip().lower() for x in loaded]
        else:
            items = [part.strip().lower() for part in stripped.split(",") if part.strip()]
    elif isinstance(raw, (list, tuple, set)):
        items = [str(x).strip().lower() for x in raw if str(x).strip()]
    else:
        raise ValueError(
            "enabled_media_types must be a comma-separated string or list of media types"
        )

    if not items:
        valid_list = ", ".join(VALID_MEDIA_TYPES)
        raise ValueError(
            "enabled_media_types cannot be empty. "
            f"Specify one or more valid media types: {valid_list}"
        )

    deduped: list[MediaType] = []
    invalid: list[str] = []
    for item in items:
        if item not in VALID_MEDIA_TYPE_SET:
            invalid.append(item)
        elif item not in deduped:
            deduped.append(cast(MediaType, item))

    if invalid:
        valid_list = ", ".join(VALID_MEDIA_TYPES)
        raise ValueError(
            f"Invalid media type(s): {', '.join(invalid)}. Valid media types are: {valid_list}"
        )
    return tuple(deduped)


class InstanceConfig(BaseSettings):
    """Runtime configuration with strict precedence: CLI > Environment > Config File > Defaults."""

    model_config = SettingsConfigDict(
        env_prefix="HARVESTER_",
        env_nested_delimiter="__",
        case_sensitive=False,
        extra="forbid",
    )

    instance_id: str = Field(default="default")
    instance_name: str = Field(default="Media Harvester", min_length=1, max_length=100)
    enabled_media_types: Any = Field(default=None)
    process_role: ProcessRole = Field(default="all")

    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8989, ge=1, le=65535)
    base_url: str = Field(default="")

    data_dir: Path = Field(default=Path("./data"))
    database_url: SecretStr | None = Field(default=None)
    db_schema: str | None = Field(default=None)
    db_auto_migrate: bool = Field(default=True)

    secret_key: SecretStr | None = Field(default=None)

    task_queue_backend: str = Field(default="database")
    task_lease_seconds: int = Field(default=60, ge=10)
    task_heartbeat_seconds: int = Field(default=15, ge=5)
    task_default_max_attempts: int = Field(default=3, ge=1)
    task_poll_interval_seconds: float = Field(default=0.5, gt=0.0)
    task_run_retention_days: int = Field(default=30, ge=1)

    auth_mode: AuthMode = Field(default="forms")
    auth_rbac_enabled: bool = Field(default=False)
    auth_session_ttl_hours: int = Field(default=168, ge=1)
    auth_cookie_secure: bool = Field(default=False)
    auth_external_header: str = Field(default="Remote-User")
    auth_external_groups_header: str | None = Field(default=None)
    auth_oidc_issuer_url: str | None = Field(default=None)
    auth_oidc_client_id: str | None = Field(default=None)
    auth_oidc_client_secret: SecretStr | None = Field(default=None)
    auth_oidc_group_claim: str = Field(default="groups")
    auth_oidc_role_mappings: dict[str, RoleMappingRule] = Field(default_factory=dict)
    auth_oidc_allow_local_admin_fallback: bool = Field(default=True)

    admin_username: str | None = Field(default=None)
    admin_password: SecretStr | None = Field(default=None)

    log_format: LogFormat = Field(default="console")
    log_level: LogLevel = Field(default="INFO")
    log_max_bytes: int = Field(default=10_485_760, ge=1024)
    log_backup_count: int = Field(default=5, ge=1)

    health_check_interval_seconds: int = Field(default=300, ge=10)
    frontend_dist_dir: Path | None = Field(default=None)

    plugins_dir: Path | None = Field(default=None)
    plugins_local_enabled: bool = Field(default=True)
    plugin_default_timeout_seconds: float = Field(default=30.0, gt=0.0)
    plugin_circuit_failure_threshold: int = Field(default=5, ge=1)
    plugin_circuit_base_cooldown_seconds: int = Field(default=30, ge=1)
    plugin_circuit_max_cooldown_seconds: int = Field(default=900, ge=1)
    plugin_http_proxy_url: SecretStr | None = Field(default=None)
    plugin_http_verify_tls: bool = Field(default=True)
    plugin_http_user_agent: str = Field(default="MediaHarvester/0.1.0", min_length=1)

    indexer_max_descriptor_bytes: int = Field(default=10_485_760, ge=1024)
    indexer_search_cache_ttl_seconds: int = Field(default=300, ge=0)
    indexer_search_cache_max_entries: int = Field(default=256, ge=1)
    indexer_max_concurrency: int = Field(default=10, ge=1, le=64)
    indexer_rss_sync_interval_seconds: int = Field(default=900, ge=30)
    indexer_rss_max_pages: int = Field(default=5, ge=1, le=25)

    download_queue_active_poll_seconds: int = Field(default=30, ge=5)
    download_queue_idle_poll_seconds: int = Field(default=90, ge=10)
    download_auto_fallback_search: bool = Field(default=True)

    import_io_concurrency: int = Field(default=4, ge=1, le=32)
    import_stability_check_ms: int = Field(default=50, ge=0, le=5000)

    allow_custom_scripts: bool = Field(default=False)
    notification_default_debounce_seconds: float = Field(default=5.0, ge=0.0, le=300.0)
    notification_max_retry_attempts: int = Field(default=3, ge=1, le=10)
    notification_delivery_retention_days: int = Field(default=30, ge=1, le=365)

    # Feature 012: Multi-Instance Fleet Federation, Shared Config Sync, Redis Queue & Metrics
    shared_config_source: str | None = Field(default=None)
    shared_config_sync_interval_seconds: int = Field(default=300, ge=15, le=86400)
    sync_secret_allowed_dirs: list[str] = Field(default_factory=lambda: ["/run/secrets"])

    peer_instances: list[dict[str, Any]] = Field(default_factory=list)
    peer_health_poll_interval_seconds: float = Field(default=30.0, ge=2.0, le=600.0)
    peer_health_timeout_seconds: float = Field(default=2.0, gt=0.1, le=30.0)

    task_queue_redis_url: SecretStr | None = Field(default=None)

    metrics_enabled: bool = Field(default=False)
    metrics_public: bool = Field(default=False)

    # Feature 013: Telegram, WhatsApp & IRC Interactive ChatOps
    chatops_rate_limit_requests: int = Field(default=10, ge=1, le=120)
    chatops_rate_limit_window_seconds: int = Field(default=60, ge=5, le=3600)
    chatops_interaction_ttl_seconds: int = Field(default=600, ge=60, le=3600)
    chatops_telegram_poll_timeout_seconds: int = Field(default=25, ge=1, le=50)
    chatops_audit_retention_days: int = Field(default=30, ge=1, le=365)

    # Feature 014: Media-Cron Delegated Processing & Ad-Hoc Integration
    media_cron_worker_stale_seconds: int = Field(default=300, ge=30, le=86400)
    media_cron_default_lease_seconds: int = Field(default=900, ge=60, le=7200)
    media_cron_reaper_interval_seconds: int = Field(default=60, ge=15, le=3600)
    media_cron_job_retention_days: int = Field(default=30, ge=1, le=365)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # Exact precedence: CLI (init_settings) > Environment > Config File > Defaults
        file_source = _ConfigFileSettingsSource(settings_cls, dict(_PENDING_FILE_DATA))
        return (init_settings, env_settings, file_source)

    @field_validator("instance_id")
    @classmethod
    def _validate_instance_id(cls, value: str) -> str:
        if not _INSTANCE_ID_RE.match(value):
            raise ValueError(
                "instance_id must match ^[a-z0-9][a-z0-9_-]{0,63}$ (lowercase alphanumeric, -, _)"
            )
        return value

    @field_validator("enabled_media_types", mode="before")
    @classmethod
    def _validate_enabled_media_types(cls, value: Any) -> tuple[MediaType, ...]:
        return _parse_media_types(value)

    @field_validator("sync_secret_allowed_dirs", mode="before")
    @classmethod
    def _validate_sync_secret_allowed_dirs(cls, value: Any) -> list[str]:
        if value is None or value == "":
            return ["/run/secrets"]
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("["):
                loaded = json.loads(stripped)
                if not isinstance(loaded, list):
                    raise ValueError("sync_secret_allowed_dirs JSON value must be a list")
                return [str(x).strip() for x in loaded if str(x).strip()]
            return [p.strip() for p in stripped.split(",") if p.strip()]
        if isinstance(value, (list, tuple, set)):
            return [str(x).strip() for x in value if str(x).strip()]
        raise ValueError("sync_secret_allowed_dirs must be a list or comma-separated paths")

    @field_validator("peer_instances", mode="before")
    @classmethod
    def _validate_peer_instances(cls, value: Any) -> list[dict[str, Any]]:
        if value is None or value == "":
            return []
        if isinstance(value, str):
            loaded = json.loads(value.strip())
            if not isinstance(loaded, list):
                raise ValueError("peer_instances JSON string must decode to a list")
            return [dict(item) for item in loaded if isinstance(item, dict)]
        if isinstance(value, list):
            return [
                item.model_dump(mode="json") if hasattr(item, "model_dump") else dict(item)
                for item in value
                if isinstance(item, dict) or hasattr(item, "model_dump")
            ]
        raise ValueError("peer_instances must be a list of peer configuration objects")

    @property
    def effective_sync_secret_allowed_dirs(self) -> tuple[Path, ...]:
        dirs = [Path(p) for p in self.sync_secret_allowed_dirs if p.strip()]
        local_secrets = self.data_dir / "secrets"
        if local_secrets not in dirs:
            dirs.append(local_secrets)
        return tuple(dirs)

    @field_validator("base_url")
    @classmethod
    def _normalize_base_url(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped or stripped == "/":
            return ""
        if not stripped.startswith("/"):
            stripped = f"/{stripped}"
        return stripped.rstrip("/")

    @field_validator("db_schema")
    @classmethod
    def _validate_db_schema(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        cleaned = value.strip()
        if not _SCHEMA_NAME_RE.match(cleaned):
            raise ValueError(
                "db_schema must be a valid SQL identifier matching ^[a-zA-Z_][a-zA-Z0-9_]{0,62}$"
            )
        return cleaned

    @model_validator(mode="after")
    def _validate_cross_fields(self) -> InstanceConfig:
        if not isinstance(self.enabled_media_types, tuple) or not self.enabled_media_types:
            self.enabled_media_types = _parse_media_types(self.enabled_media_types)

        if self.task_heartbeat_seconds >= self.task_lease_seconds:
            raise ValueError("task_heartbeat_seconds must be strictly less than task_lease_seconds")

        if self.auth_mode == "oidc" and (
            not self.auth_oidc_issuer_url or not self.auth_oidc_client_id
        ):
            raise ValueError(
                "auth_oidc_issuer_url and auth_oidc_client_id are required when auth_mode='oidc'"
            )

        if (self.admin_username is None) != (self.admin_password is None):
            raise ValueError(
                "admin_username and admin_password must both be provided "
                "for headless admin bootstrap"
            )

        if self.plugin_circuit_max_cooldown_seconds < self.plugin_circuit_base_cooldown_seconds:
            raise ValueError(
                "plugin_circuit_max_cooldown_seconds must be >= "
                "plugin_circuit_base_cooldown_seconds"
            )

        return self

    @property
    def effective_plugins_dir(self) -> Path:
        if self.plugins_dir is not None:
            return self.plugins_dir
        return self.data_dir / "plugins"

    @property
    def enabled_media_types_tuple(self) -> tuple[MediaType, ...]:
        return cast(tuple[MediaType, ...], self.enabled_media_types)

    @property
    def instance_mode(self) -> InstanceMode:
        return "single" if len(self.enabled_media_types_tuple) == 1 else "multi"

    @property
    def effective_database_url(self) -> str:
        if self.database_url is not None and self.database_url.get_secret_value().strip():
            return self.database_url.get_secret_value().strip()
        db_path = (self.data_dir / "harvester.db").resolve()
        return f"sqlite+aiosqlite:///{db_path}"

    @property
    def database_dialect(self) -> Literal["sqlite", "postgresql"]:
        url = self.effective_database_url.lower()
        if url.startswith("postgresql"):
            return "postgresql"
        return "sqlite"

    @property
    def effective_db_schema(self) -> str | None:
        if self.database_dialect == "postgresql":
            return self.db_schema
        return None


def load_config(
    *,
    cli_overrides: dict[str, Any] | None = None,
    config_file: Path | str | None = None,
) -> InstanceConfig:
    """Load InstanceConfig enforcing CLI > Environment > Config File > Defaults."""
    resolved_file: Path | None = None
    if config_file is not None:
        resolved_file = Path(config_file)
    elif env_file := os.environ.get("HARVESTER_CONFIG_FILE"):
        resolved_file = Path(env_file)

    file_data: dict[str, Any] = (
        _read_config_file(resolved_file) if resolved_file is not None else {}
    )
    filtered_cli = {k: v for k, v in (cli_overrides or {}).items() if v is not None}

    global _PENDING_FILE_DATA
    _PENDING_FILE_DATA = file_data
    try:
        return InstanceConfig(**filtered_cli)
    finally:
        _PENDING_FILE_DATA = {}
