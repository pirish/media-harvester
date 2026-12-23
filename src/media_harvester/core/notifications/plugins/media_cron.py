"""Built-in Media-Cron Push Trigger Notification Plugin (`014`, `FR-012`, `FR-013`)."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import re
import time
from pathlib import Path
from typing import Any, ClassVar, Literal
from uuid import uuid4

import httpx
from pydantic import Field, SecretStr, field_validator, model_validator

from media_harvester.core.db.base import utcnow
from media_harvester.core.logging import get_secret_registry, redact_string
from media_harvester.core.notifications.models import NotificationEvent
from media_harvester.core.plugins.contracts import (
    PLUGIN_API_VERSION,
    ConnectionTestResult,
    NotificationPlugin,
    NotificationTrigger,
    PluginConfigSchema,
    PluginContext,
    PluginMetadata,
)

MEDIA_CRON_PLUGIN_ID = "notifications.media_cron"
_HTTP_URL_RE = re.compile(r"^https?://[^\s/$.?#].[^\s]*$", re.IGNORECASE)


def _coerce_blank_secret(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    if isinstance(value, SecretStr) and not value.get_secret_value().strip():
        return None
    return value


def sign_media_cron_webhook(secret: str, timestamp: str, raw_body: bytes) -> str:
    """Compute canonical `sha256=<hex>` HMAC-SHA256 over `f'{timestamp}.{raw_body}'`."""
    message = timestamp.encode("utf-8") + b"." + raw_body
    digest = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


class MediaCronPushConfig(PluginConfigSchema):
    """Declarative configuration for optional Media-Cron wake-up push triggers."""

    transport: Literal["webhook", "local_cli"] = Field(
        default="webhook",
        title="Push Transport",
        description=(
            "Signed HTTP webhook (recommended) or admin-only co-located local CLI "
            "(requires HARVESTER_ALLOW_CUSTOM_SCRIPTS=true)."
        ),
        json_schema_extra={"x-ui": {"order": 1}},
    )
    webhook_url: str = Field(
        default="",
        title="Media-Cron Webhook URL",
        description="Endpoint receiving lightweight wake-up signals (e.g., http://media-cron:8990/hooks/harvester).",
        json_schema_extra={
            "x-ui": {
                "order": 10,
                "placeholder": "http://media-cron:8990/hooks/harvester",
                "visible_when": {"field": "transport", "equals": "webhook"},
            }
        },
    )
    webhook_secret: SecretStr | None = Field(
        default=None,
        title="Webhook Signing Secret",
        description="Write-only HMAC-SHA256 signing secret sent via X-Harvester-Signature.",
        json_schema_extra={
            "x-ui": {
                "order": 11,
                "secret": True,
                "visible_when": {"field": "transport", "equals": "webhook"},
            }
        },
    )
    timeout_seconds: int = Field(
        default=10,
        ge=1,
        le=60,
        title="Timeout (Seconds)",
        description="Maximum seconds to wait for webhook acknowledgement or local CLI trigger.",
        json_schema_extra={"x-ui": {"order": 12}},
    )
    verify_tls: bool = Field(
        default=True,
        title="Verify TLS Certificate",
        description="Verify HTTPS TLS certificates on the Media-Cron webhook endpoint.",
        json_schema_extra={
            "x-ui": {"order": 13, "visible_when": {"field": "transport", "equals": "webhook"}}
        },
    )
    local_cli_binary: str | None = Field(
        default=None,
        title="Local Media-Cron Binary Path",
        description=(
            "Absolute path to co-located media-cron executable (admin + allow_custom_scripts)."
        ),
        json_schema_extra={
            "x-ui": {
                "order": 20,
                "placeholder": "/usr/local/bin/media-cron",
                "visible_when": {"field": "transport", "equals": "local_cli"},
            }
        },
    )
    local_cli_args: list[str] = Field(
        default_factory=lambda: ["harvester", "sync"],
        title="Local CLI Arguments",
        description="Fixed argument list passed directly without a shell (shell=False).",
        json_schema_extra={
            "x-ui": {"order": 21, "visible_when": {"field": "transport", "equals": "local_cli"}}
        },
    )

    @field_validator("webhook_secret", mode="before")
    @classmethod
    def _clean_secret(cls, value: Any) -> Any:
        return _coerce_blank_secret(value)

    @field_validator("local_cli_binary", mode="before")
    @classmethod
    def _clean_binary(cls, value: Any) -> Any:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        return value

    @model_validator(mode="after")
    def _validate_transport_requirements(self) -> MediaCronPushConfig:
        if self.transport == "webhook":
            if not _HTTP_URL_RE.match(self.webhook_url.strip()):
                raise ValueError("webhook_url must be a valid HTTP(S) URL in webhook mode")
            if self.webhook_secret is None or not self.webhook_secret.get_secret_value().strip():
                raise ValueError("webhook_secret is required in webhook mode")
        else:
            binary = (self.local_cli_binary or "").strip()
            if not binary:
                raise ValueError("local_cli_binary is required in local_cli mode")
            if "\r" in binary or "\n" in binary or "\x00" in binary:
                raise ValueError("local_cli_binary must not contain control characters")
            if not Path(binary).is_absolute():
                raise ValueError("local_cli_binary must be an absolute executable path")
            for arg in self.local_cli_args:
                if "\r" in arg or "\n" in arg or "\x00" in arg:
                    raise ValueError("local_cli_args entries must not contain control characters")
            self.local_cli_binary = binary
        return self


class MediaCronPushNotificationPlugin(NotificationPlugin[MediaCronPushConfig]):
    """Built-in optional push wake-up trigger plugin for Media-Cron workers (`014`)."""

    supported_triggers: ClassVar[tuple[NotificationTrigger, ...]] = ("on_delegated_job_ready",)
    default_triggers: ClassVar[tuple[NotificationTrigger, ...]] = ("on_delegated_job_ready",)
    default_debounce_seconds: ClassVar[float] = 0.0
    supports_path_mapping: ClassVar[bool] = False
    requires_admin: ClassVar[bool] = True

    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id=MEDIA_CRON_PLUGIN_ID,
        name="Media-Cron Push Trigger",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="notifications",
        author="Media Harvester Core",
        description=(
            "Dispatches lightweight HMAC-SHA256 signed webhook wake-ups (or opt-in co-located "
            "CLI triggers) whenever a delegated Media-Cron job enters the durable queue."
        ),
        capabilities={
            "transports": ["webhook", "local_cli"],
            "protocol_version": "1",
        },
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = MediaCronPushConfig

    async def _send_webhook(
        self,
        config: MediaCronPushConfig,
        ctx: PluginContext,
        *,
        event_header: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        assert config.webhook_secret is not None
        secret = config.webhook_secret.get_secret_value().strip()
        get_secret_registry().register(secret)

        raw_body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        ts = str(int(time.time()))
        sig = sign_media_cron_webhook(secret, ts, raw_body)
        headers = {
            "Content-Type": "application/json",
            "X-Integration-Protocol": "1",
            "X-Harvester-Event": event_header,
            "X-Harvester-Delivery-Id": str(uuid4()),
            "X-Harvester-Timestamp": ts,
            "X-Harvester-Signature": sig,
        }
        if not config.verify_tls and isinstance(
            getattr(ctx.http_client, "_transport", None), httpx.AsyncHTTPTransport
        ):
            async with httpx.AsyncClient(
                verify=False,
                timeout=float(config.timeout_seconds),
            ) as insecure_client:
                resp = await insecure_client.post(
                    config.webhook_url.strip(),
                    content=raw_body,
                    headers=headers,
                )
        else:
            resp = await ctx.http_client.post(
                config.webhook_url.strip(),
                content=raw_body,
                headers=headers,
                timeout=float(config.timeout_seconds),
            )
        if resp.status_code >= 400:
            raise RuntimeError(
                redact_string(
                    f"Media-Cron push webhook failed ({resp.status_code}): {resp.text[:200]}"
                )
            )
        return {"ok": True, "transport": "webhook", "status_code": resp.status_code}

    async def _run_local_cli(
        self,
        config: MediaCronPushConfig,
        *,
        event_name: str,
        job_id: str | None,
    ) -> dict[str, Any]:
        assert config.local_cli_binary is not None
        binary = Path(config.local_cli_binary)
        exists_file = await asyncio.to_thread(lambda: binary.exists() and binary.is_file())
        if not exists_file:
            raise RuntimeError(f"Configured local_cli_binary does not exist: {binary}")
        env = {
            "HARVESTER_EVENT": event_name,
            "HARVESTER_JOB_ID": job_id or "",
            "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        }
        proc = await asyncio.create_subprocess_exec(
            str(binary),
            *config.local_cli_args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        try:
            async with asyncio.timeout(float(config.timeout_seconds)):
                _stdout, stderr = await proc.communicate()
        except TimeoutError as exc:
            proc.kill()
            await proc.wait()
            raise RuntimeError(
                f"Media-Cron local CLI timed out after {config.timeout_seconds}s"
            ) from exc
        if proc.returncode != 0:
            err_txt = redact_string(stderr.decode("utf-8", errors="replace").strip()[:200])
            raise RuntimeError(
                f"Media-Cron local CLI exited with code {proc.returncode}: {err_txt}"
            )
        return {"ok": True, "transport": "local_cli", "exit_code": 0}

    async def test_connection(
        self, config: MediaCronPushConfig, ctx: PluginContext
    ) -> ConnectionTestResult:
        try:
            if config.transport == "webhook":
                payload = {
                    "event": "media_cron.test",
                    "instance_id": ctx.instance_id,
                    "media_type": "core",
                    "job_id": None,
                    "timestamp": utcnow().isoformat(),
                }
                res = await self._send_webhook(
                    config, ctx, event_header="media_cron.test", payload=payload
                )
                return ConnectionTestResult(
                    ok=True,
                    message=f"Media-Cron webhook accepted test signal (HTTP {res['status_code']}).",
                    details={"transport": "webhook", "status_code": res["status_code"]},
                )
            assert config.local_cli_binary is not None
            binary = Path(config.local_cli_binary)
            exists_file = await asyncio.to_thread(lambda: binary.exists() and binary.is_file())
            if not exists_file:
                return ConnectionTestResult(
                    ok=False, message=f"Local CLI binary not found: {binary}"
                )
            return ConnectionTestResult(
                ok=True,
                message=f"Verified Media-Cron local CLI executable at {binary}.",
                details={"transport": "local_cli"},
            )
        except Exception as exc:
            return ConnectionTestResult(ok=False, message=redact_string(str(exc)))

    async def send(
        self,
        config: MediaCronPushConfig,
        ctx: PluginContext,
        event_name: str,
        payload: dict[str, Any],
    ) -> None:
        ev = (
            payload
            if isinstance(payload, NotificationEvent)
            else NotificationEvent.model_validate(
                {**payload, "trigger": payload.get("trigger", "on_delegated_job_ready")}
            )
        )
        await self.send_event(config, ctx, ev)

    async def send_event(
        self,
        config: MediaCronPushConfig,
        ctx: PluginContext,
        event: Any,
    ) -> dict[str, Any]:
        ev = (
            event
            if isinstance(event, NotificationEvent)
            else NotificationEvent.model_validate(
                {**dict(event), "trigger": dict(event).get("trigger", "on_delegated_job_ready")}
            )
        )
        job_id = str(ev.details.get("job_id") or "") or None
        instance_id = str(ev.details.get("instance_id") or ctx.instance_id)
        if config.transport == "webhook":
            body = {
                "event": "media_cron.job_available",
                "instance_id": instance_id,
                "media_type": ev.media_type,
                "job_id": job_id,
                "timestamp": ev.timestamp.isoformat(),
            }
            return await self._send_webhook(
                config, ctx, event_header="media_cron.job_available", payload=body
            )
        return await self._run_local_cli(
            config, event_name="media_cron.job_available", job_id=job_id
        )
