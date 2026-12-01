from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import TypeVar, cast

import structlog
from pydantic import BaseModel

from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import PluginHealthState
from media_harvester.core.events import EventBus
from media_harvester.core.logging import redact_string
from media_harvester.core.plugins.contracts import CircuitState, PluginExecutionPolicy
from media_harvester.core.plugins.http import PluginRateLimitError

logger = structlog.get_logger(__name__)

TResult = TypeVar("TResult")


class PluginExecutionError(RuntimeError):
    """Normalized, secret-redacted exception raised when a plugin call fails or times out."""

    def __init__(self, instance_id: str, message: str, *, code: str = "PLUGIN_ERROR") -> None:
        super().__init__(redact_string(message))
        self.instance_id = instance_id
        self.code = code


class PluginCircuitOpenError(PluginExecutionError):
    """Raised when a plugin instance's circuit breaker is open and still within cooldown."""

    def __init__(self, instance_id: str, cooldown_until: datetime) -> None:
        self.cooldown_until = cooldown_until
        super().__init__(
            instance_id,
            f"Plugin instance '{instance_id}' circuit is open until {cooldown_until.isoformat()}",
            code="PLUGIN_CIRCUIT_OPEN",
        )


class PluginHealthStateDTO(BaseModel):
    instance_id: str
    circuit_state: CircuitState = "closed"
    consecutive_failures: int = 0
    total_invocations: int = 0
    total_failures: int = 0
    cooldown_until: datetime | None = None
    rate_limited_until: datetime | None = None
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None
    last_error: str | None = None
    last_latency_ms: int | None = None


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=utcnow().tzinfo)
    return dt


def health_row_to_dto(row: PluginHealthState | None, instance_id: str) -> PluginHealthStateDTO:
    if row is None:
        return PluginHealthStateDTO(instance_id=instance_id)
    return PluginHealthStateDTO(
        instance_id=row.instance_id,
        circuit_state=cast(CircuitState, row.circuit_state),
        consecutive_failures=row.consecutive_failures,
        total_invocations=row.total_invocations,
        total_failures=row.total_failures,
        cooldown_until=_ensure_utc(row.cooldown_until),
        rate_limited_until=_ensure_utc(row.rate_limited_until),
        last_success_at=_ensure_utc(row.last_success_at),
        last_failure_at=_ensure_utc(row.last_failure_at),
        last_error=row.last_error,
        last_latency_ms=row.last_latency_ms,
    )


def is_circuit_currently_open(health: PluginHealthStateDTO, now: datetime | None = None) -> bool:
    current = now or utcnow()
    if health.circuit_state != "open":
        return False
    if health.cooldown_until is None:
        return True
    return current < health.cooldown_until


class PluginExecutionGuard:
    """Fault-isolation wrapper: timeouts, rate limits, and DB-backed circuit breakers."""

    def __init__(
        self,
        *,
        config: InstanceConfig,
        db: DatabaseManager,
        event_bus: EventBus,
    ) -> None:
        self._config = config
        self._db = db
        self._event_bus = event_bus
        self._rate_windows: dict[str, deque[float]] = {}

    def _effective_policy(
        self, policy: PluginExecutionPolicy | None
    ) -> tuple[float, int | None, float | None, int, int, int]:
        timeout = (
            policy.timeout_seconds
            if policy and policy.timeout_seconds is not None
            else self._config.plugin_default_timeout_seconds
        )
        rl_reqs = policy.rate_limit_requests if policy else None
        rl_period = policy.rate_limit_period_seconds if policy else None
        threshold = (
            policy.circuit_failure_threshold
            if policy and policy.circuit_failure_threshold is not None
            else self._config.plugin_circuit_failure_threshold
        )
        base_cd = (
            policy.circuit_base_cooldown_seconds
            if policy and policy.circuit_base_cooldown_seconds is not None
            else self._config.plugin_circuit_base_cooldown_seconds
        )
        max_cd = (
            policy.circuit_max_cooldown_seconds
            if policy and policy.circuit_max_cooldown_seconds is not None
            else self._config.plugin_circuit_max_cooldown_seconds
        )
        return timeout, rl_reqs, rl_period, threshold, base_cd, max(max_cd, base_cd)

    def _check_token_bucket(
        self, instance_id: str, max_requests: int | None, period_seconds: float | None
    ) -> None:
        if not max_requests or not period_seconds:
            return
        now_mono = time.monotonic()
        window = self._rate_windows.setdefault(instance_id, deque())
        while window and (now_mono - window[0]) >= period_seconds:
            window.popleft()
        if len(window) >= max_requests:
            retry_after = max(1.0, period_seconds - (now_mono - window[0]))
            raise PluginRateLimitError(
                retry_after_seconds=retry_after,
                message=f"Local token-bucket rate limit exceeded for instance '{instance_id}'",
            )
        window.append(now_mono)

    async def get_health(self, instance_id: str) -> PluginHealthStateDTO:
        async with self._db.session() as session:
            row = await session.get(PluginHealthState, instance_id)
            return health_row_to_dto(row, instance_id)

    async def reset_circuit(
        self, instance_id: str, *, media_type: str = "core"
    ) -> PluginHealthStateDTO:
        now = utcnow()
        async with self._db.session() as session:
            row = await session.get(PluginHealthState, instance_id)
            if row is None:
                row = PluginHealthState(instance_id=instance_id, updated_at=now)
                session.add(row)
            row.circuit_state = "closed"
            row.consecutive_failures = 0
            row.cooldown_until = None
            row.rate_limited_until = None
            row.last_error = None
            row.updated_at = now
            await session.commit()
            dto = health_row_to_dto(row, instance_id)

        self._rate_windows.pop(instance_id, None)
        await self._event_bus.publish(
            "plugin.health.updated",
            dto.model_dump(mode="json"),
            media_type=media_type,
        )
        return dto

    async def execute(
        self,
        *,
        instance_id: str,
        operation: Callable[[], Awaitable[TResult]],
        policy: PluginExecutionPolicy | None = None,
        media_type: str = "core",
    ) -> TResult:
        timeout, rl_reqs, rl_period, threshold, base_cd, max_cd = self._effective_policy(policy)
        now = utcnow()

        # 1. Check persisted circuit & rate-limit state before invoking plugin
        async with self._db.session() as session:
            row = await session.get(PluginHealthState, instance_id)
            if row is None:
                row = PluginHealthState(instance_id=instance_id, updated_at=now)
                session.add(row)
                await session.commit()

            cooldown = _ensure_utc(row.cooldown_until)
            rate_until = _ensure_utc(row.rate_limited_until)

            if row.circuit_state == "open":
                if cooldown is not None and now < cooldown:
                    raise PluginCircuitOpenError(instance_id, cooldown)
                row.circuit_state = "half_open"
                row.updated_at = now
                await session.commit()

            if rate_until is not None and now < rate_until:
                remaining = max(1.0, (rate_until - now).total_seconds())
                raise PluginRateLimitError(
                    retry_after_seconds=remaining,
                    message=f"Plugin instance '{instance_id}' is rate-limited for {remaining:.0f}s",
                )

        # 2. Enforce optional local token-bucket rate limiter
        self._check_token_bucket(instance_id, rl_reqs, rl_period)

        # 3. Execute plugin operation under strict timeout
        started = time.monotonic()
        try:
            result = await asyncio.wait_for(operation(), timeout=timeout)
        except PluginRateLimitError as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            await self._record_rate_limit(
                instance_id,
                retry_after=exc.retry_after_seconds,
                error_msg=str(exc),
                latency_ms=elapsed_ms,
                media_type=media_type,
            )
            raise
        except TimeoutError as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            msg = f"Plugin execution timed out after {timeout:.2f}s"
            await self._record_failure(
                instance_id,
                error_msg=msg,
                latency_ms=elapsed_ms,
                threshold=threshold,
                base_cd=base_cd,
                max_cd=max_cd,
                media_type=media_type,
            )
            raise PluginExecutionError(instance_id, msg, code="PLUGIN_TIMEOUT") from exc
        except Exception as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            safe_err = redact_string(f"{type(exc).__name__}: {exc}")
            await self._record_failure(
                instance_id,
                error_msg=safe_err,
                latency_ms=elapsed_ms,
                threshold=threshold,
                base_cd=base_cd,
                max_cd=max_cd,
                media_type=media_type,
            )
            raise PluginExecutionError(instance_id, safe_err, code="PLUGIN_RUNTIME_ERROR") from exc

        elapsed_ms = int((time.monotonic() - started) * 1000)
        await self._record_success(instance_id, latency_ms=elapsed_ms, media_type=media_type)
        return result

    async def _record_success(self, instance_id: str, *, latency_ms: int, media_type: str) -> None:
        now = utcnow()
        async with self._db.session() as session:
            row = await session.get(PluginHealthState, instance_id)
            if row is None:
                row = PluginHealthState(instance_id=instance_id, updated_at=now)
                session.add(row)
            prev_state = row.circuit_state
            row.circuit_state = "closed"
            row.consecutive_failures = 0
            row.total_invocations += 1
            row.cooldown_until = None
            row.rate_limited_until = None
            row.last_success_at = now
            row.last_error = None
            row.last_latency_ms = max(0, latency_ms)
            row.updated_at = now
            await session.commit()
            dto = health_row_to_dto(row, instance_id)

        if prev_state != "closed":
            await self._event_bus.publish(
                "plugin.health.updated",
                dto.model_dump(mode="json"),
                media_type=media_type,
            )

    async def _record_rate_limit(
        self,
        instance_id: str,
        *,
        retry_after: float,
        error_msg: str,
        latency_ms: int,
        media_type: str,
    ) -> None:
        now = utcnow()
        safe_err = redact_string(error_msg)
        until = now + timedelta(seconds=retry_after)
        async with self._db.session() as session:
            row = await session.get(PluginHealthState, instance_id)
            if row is None:
                row = PluginHealthState(instance_id=instance_id, updated_at=now)
                session.add(row)
            row.total_invocations += 1
            row.rate_limited_until = until
            row.last_failure_at = now
            row.last_error = safe_err
            row.last_latency_ms = max(0, latency_ms)
            row.updated_at = now
            await session.commit()
            dto = health_row_to_dto(row, instance_id)

        logger.warning(
            "plugin_rate_limited",
            instance_id=instance_id,
            retry_after_seconds=retry_after,
            error=safe_err,
        )
        await self._event_bus.publish(
            "plugin.health.updated",
            dto.model_dump(mode="json"),
            media_type=media_type,
        )

    async def _record_failure(
        self,
        instance_id: str,
        *,
        error_msg: str,
        latency_ms: int,
        threshold: int,
        base_cd: int,
        max_cd: int,
        media_type: str,
    ) -> None:
        now = utcnow()
        safe_err = redact_string(error_msg)
        async with self._db.session() as session:
            row = await session.get(PluginHealthState, instance_id)
            if row is None:
                row = PluginHealthState(instance_id=instance_id, updated_at=now)
                session.add(row)
            was_half_open = row.circuit_state == "half_open"
            row.consecutive_failures += 1
            row.total_invocations += 1
            row.total_failures += 1
            row.last_failure_at = now
            row.last_error = safe_err
            row.last_latency_ms = max(0, latency_ms)
            row.updated_at = now

            if was_half_open or row.consecutive_failures >= threshold:
                exponent = max(0, row.consecutive_failures - threshold)
                cooldown_s = min(base_cd * (2**exponent), max_cd)
                row.circuit_state = "open"
                row.cooldown_until = now + timedelta(seconds=cooldown_s)

            await session.commit()
            dto = health_row_to_dto(row, instance_id)

        logger.warning(
            "plugin_invocation_failed",
            instance_id=instance_id,
            circuit_state=dto.circuit_state,
            consecutive_failures=dto.consecutive_failures,
            error=safe_err,
        )
        await self._event_bus.publish(
            "plugin.health.updated",
            dto.model_dump(mode="json"),
            media_type=media_type,
        )
