from __future__ import annotations

from datetime import datetime
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from media_harvester.core.db.base import utcnow

HealthSeverity = Literal["ok", "warning", "error"]


class HealthCheckOutcome(BaseModel):
    check_key: str
    source: str
    media_type: str = "core"
    severity: HealthSeverity
    code: str
    message: str
    remediation: str = ""
    checked_at: datetime = Field(default_factory=utcnow)


@runtime_checkable
class HealthCheck(Protocol):
    check_key: str
    source: str
    media_type: str

    async def run(self) -> HealthCheckOutcome: ...
