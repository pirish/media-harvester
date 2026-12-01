from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from fastapi import APIRouter
from pydantic import BaseModel

from media_harvester.core.config import MediaType
from media_harvester.core.health.contracts import HealthCheck
from media_harvester.core.tasks.contracts import ScheduledTaskDefinition

if TYPE_CHECKING:
    from media_harvester.core.decisions.parser import MediaParser
    from media_harvester.core.importing.strategy import ImportStrategy


class MediaModuleDescriptor(BaseModel):
    media_type: MediaType
    display_name: str
    icon: str
    accent_color: str
    accent_name: str
    route_prefix: str
    settings_scope: str
    workspace_path: str


@runtime_checkable
class MediaModule(Protocol):
    @property
    def descriptor(self) -> MediaModuleDescriptor: ...

    def build_router(self) -> APIRouter:
        """Return FastAPI router mounted at /api/v1/{media_type}."""
        ...

    def get_scheduled_tasks(self) -> Sequence[ScheduledTaskDefinition]:
        """Return recurring/manual task definitions owned by this domain."""
        ...

    def get_health_checks(self) -> Sequence[HealthCheck]:
        """Return optional domain health checks."""
        ...

    def get_migrations_path(self) -> Path | None:
        """Return optional Alembic version directory for domain tables."""
        ...

    def get_media_parser(self) -> MediaParser:
        """Return domain-specific release parser hook (Feature 005)."""
        ...

    def get_import_strategy(self) -> ImportStrategy:
        """Return domain-specific read-only import strategy hook (Feature 005)."""
        ...
