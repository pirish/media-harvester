from __future__ import annotations

from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.health.contracts import HealthCheckOutcome
from media_harvester.core.plugins.guard import is_circuit_currently_open
from media_harvester.core.plugins.registry import PluginRegistry
from media_harvester.core.plugins.service import PluginInstanceService


class PluginDiscoveryHealthCheck:
    """Surfaces incompatible, corrupt, or colliding plugins discovered at startup."""

    check_key = "core.plugins.discovery"
    source = "core.plugins.discovery"
    media_type = "core"

    def __init__(self, registry: PluginRegistry) -> None:
        self._registry = registry

    async def run(self) -> HealthCheckOutcome:
        issues = self._registry.diagnostics()
        if not issues:
            available_count = len(self._registry.list_descriptors(include_failed=False))
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="ok",
                code="PLUGINS_DISCOVERY_OK",
                message=f"Discovered {available_count} plugin(s) cleanly with zero load errors.",
                remediation="",
            )

        summary_parts = [f"{d.plugin_id} ({d.load_status}): {d.load_error}" for d in issues]
        codes = {d.load_status for d in issues}
        if "collision" in codes:
            code = "PLUGIN_ID_COLLISION"
        elif "incompatible" in codes:
            code = "PLUGIN_API_INCOMPATIBLE"
        else:
            code = "PLUGIN_LOAD_ERROR"

        return HealthCheckOutcome(
            check_key=self.check_key,
            source=self.source,
            media_type=self.media_type,
            severity="warning",
            code=code,
            message=f"{len(issues)} plugin discovery issue(s): " + "; ".join(summary_parts),
            remediation=(
                "Update incompatible plugins, fix syntax/import errors in the plugins directory, "
                "or remove duplicate plugin packages and restart Media Harvester."
            ),
        )


class PluginInstancesHealthCheck:
    """Reports open circuit breakers, missing_plugin instances, and unencrypted secret warnings."""

    check_key = "core.plugins.instances"
    source = "core.plugins.instances"
    media_type = "core"

    def __init__(
        self,
        *,
        db: DatabaseManager,
        service: PluginInstanceService,
    ) -> None:
        self._db = db
        self._service = service

    async def run(self) -> HealthCheckOutcome:
        now = utcnow()
        async with self._db.session() as session:
            instances = await self._service.list_instances(session)
            unencrypted = await self._service.has_unencrypted_secrets(session)

        missing = [i for i in instances if i.status == "missing_plugin"]
        open_circuits = [i for i in instances if is_circuit_currently_open(i.health, now)]
        rate_limited = [
            i
            for i in instances
            if i.health.rate_limited_until is not None and now < i.health.rate_limited_until
        ]

        warnings: list[str] = []
        code = "PLUGIN_INSTANCES_OK"
        if missing:
            code = "PLUGIN_MISSING"
            warnings.append(
                f"{len(missing)} configured instance(s) reference missing plugin(s): "
                + ", ".join(f"{i.display_name} ({i.plugin_id})" for i in missing)
            )
        if open_circuits:
            code = "PLUGIN_CIRCUIT_OPEN"
            warnings.append(
                f"{len(open_circuits)} plugin instance circuit breaker(s) open: "
                + ", ".join(i.display_name for i in open_circuits)
            )
        if rate_limited:
            if code == "PLUGIN_INSTANCES_OK":
                code = "PLUGIN_RATE_LIMITED"
            warnings.append(
                f"{len(rate_limited)} plugin instance(s) currently rate-limited: "
                + ", ".join(i.display_name for i in rate_limited)
            )
        if unencrypted:
            if code == "PLUGIN_INSTANCES_OK":
                code = "PLUGIN_SECRETS_UNENCRYPTED"
            warnings.append(
                "One or more plugin secrets are stored without encryption at rest "
                "(HARVESTER_SECRET_KEY is not set)."
            )

        if warnings:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="warning",
                code=code,
                message=" | ".join(warnings),
                remediation=(
                    "Inspect Plugins settings to reinstall or remove missing plugins, "
                    "reset recovered circuit breakers, or configure HARVESTER_SECRET_KEY."
                ),
            )

        return HealthCheckOutcome(
            check_key=self.check_key,
            source=self.source,
            media_type=self.media_type,
            severity="ok",
            code="PLUGIN_INSTANCES_OK",
            message=f"All {len(instances)} configured plugin instance(s) are healthy.",
            remediation="",
        )
