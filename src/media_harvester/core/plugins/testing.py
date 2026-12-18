from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx

from media_harvester.core.auth.contracts import AuthorizationService
from media_harvester.core.config import InstanceConfig
from media_harvester.core.crypto import SecretCipher
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.migrate import check_and_migrate
from media_harvester.core.events import EventBus
from media_harvester.core.plugins.contracts import (
    PLUGIN_API_VERSION,
    BasePlugin,
    DownloadClientCapabilities,
    DownloadClientPlugin,
    DownloadHistoryItem,
    DownloadOptions,
    DownloadQueueItem,
    DownloadSubmissionResult,
    IndexerCapabilities,
    IndexerPlugin,
    PluginContext,
    PluginExecutionPolicy,
    PluginMetadata,
    ReleaseCandidate,
    ReleasePayload,
    RssQuery,
    SearchQuery,
)
from media_harvester.core.plugins.guard import (
    PluginCircuitOpenError,
    PluginExecutionError,
    PluginExecutionGuard,
)
from media_harvester.core.plugins.http import PluginRateLimitError, create_plugin_http_client
from media_harvester.core.plugins.registry import PluginRegistry
from media_harvester.core.plugins.schema import SECRET_MASK, get_secret_field_names
from media_harvester.core.plugins.service import (
    PluginConfigValidationError,
    PluginInstanceService,
)


async def assert_plugin_contract_compliance(
    plugin_cls: type[BasePlugin[Any]],
    *,
    valid_settings: dict[str, Any],
    invalid_settings: dict[str, Any],
    tmp_path: Path,
    mock_transport: httpx.AsyncBaseTransport | None = None,
    verify_indexer_payload: bool = False,
    verify_download_submission: bool = False,
    sample_download_payload: ReleasePayload | None = None,
) -> None:
    """Shared contract compliance harness for Feature 002 and all subsequent plugins (003-011)."""
    # 1. Immutable metadata & API version
    meta = plugin_cls.metadata
    assert isinstance(meta, PluginMetadata)
    assert meta.api_version == PLUGIN_API_VERSION

    # 2. Registry discovery & schema extraction
    registry = PluginRegistry.from_discovery(
        builtin_plugins=(plugin_cls,),
        plugins_local_enabled=False,
        entry_points_fn=lambda **_kw: (),
    )
    assert registry.is_available(meta.plugin_id)
    schema = registry.get_schema(meta.plugin_id)
    assert schema is not None
    assert schema.plugin_id == meta.plugin_id
    assert schema.api_version == PLUGIN_API_VERSION
    assert isinstance(schema.json_schema, dict)
    assert len(schema.ui_fields) >= 1

    # 3. Persistence, validation error formatting, secret masking & partial-update preservation
    safe_id = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in meta.plugin_id.lower())
    data_dir = tmp_path / f"compliance-{safe_id}"
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg = InstanceConfig(
        instance_id=f"cmp-{safe_id[:20]}",
        enabled_media_types=("movies", "audiobooks"),
        data_dir=data_dir,
        database_url=f"sqlite+aiosqlite:///{data_dir / 'harvester.db'}",
        secret_key="compliance-master-key",
        auth_mode="none",
        plugins_local_enabled=False,
    )
    db = DatabaseManager(cfg)
    await check_and_migrate(cfg, db)
    event_bus = EventBus()
    cipher = SecretCipher("compliance-master-key")
    authz = AuthorizationService(
        enabled_media_types=cfg.enabled_media_types_tuple,
        rbac_enabled=False,
    )
    service = PluginInstanceService(
        config=cfg,
        db=db,
        registry=registry,
        cipher=cipher,
        authz=authz,
    )
    guard = PluginExecutionGuard(config=cfg, db=db, event_bus=event_bus)

    try:
        # Invalid settings MUST fail with structured per-field errors
        async with db.session() as session:
            try:
                await service.create_instance(
                    session,
                    plugin_id=meta.plugin_id,
                    display_name="Invalid Attempt",
                    settings=invalid_settings,
                )
            except PluginConfigValidationError as exc:
                assert exc.field_errors
            else:
                raise AssertionError("Expected PluginConfigValidationError for invalid_settings")

            # Valid creation + secret masking check
            created = await service.create_instance(
                session,
                plugin_id=meta.plugin_id,
                display_name="Compliance Instance",
                settings=valid_settings,
            )
            secret_fields = get_secret_field_names(plugin_cls.config_schema)
            for sf in secret_fields:
                if valid_settings.get(sf):
                    assert created.settings[sf] == SECRET_MASK
                    assert sf in created.secret_fields_set

            # Partial update with masked secret preserves stored secret
            partial = {
                k: (SECRET_MASK if k in secret_fields else v) for k, v in valid_settings.items()
            }
            updated = await service.update_instance(
                session,
                created.instance_id,
                display_name="Compliance Instance Updated",
                settings=partial,
            )
            assert updated is not None
            assert updated.display_name == "Compliance Instance Updated"

            # Draft + saved connection test
            draft_res = await service.test_draft(
                session,
                plugin_id=meta.plugin_id,
                settings=partial,
                existing_instance_id=created.instance_id,
                transport=mock_transport,
            )
            assert draft_res.ok is True

            saved_res = await service.test_saved_instance(
                session,
                created.instance_id,
                transport=mock_transport,
            )
            assert saved_res.ok is True

        # 4. Guard timeout cancellation, 429 rate limiting, and circuit breaker transitions
        policy = PluginExecutionPolicy(
            timeout_seconds=0.05,
            circuit_failure_threshold=2,
            circuit_base_cooldown_seconds=60,
            circuit_max_cooldown_seconds=120,
        )

        async def _hang() -> None:
            await asyncio.sleep(5.0)

        for _ in range(2):
            try:
                await guard.execute(
                    instance_id=created.instance_id,
                    operation=_hang,
                    policy=policy,
                )
            except PluginExecutionError as exc:
                assert exc.code == "PLUGIN_TIMEOUT"
            else:
                raise AssertionError("Expected PLUGIN_TIMEOUT")

        # Circuit MUST now be open
        try:
            await guard.execute(
                instance_id=created.instance_id,
                operation=_hang,
                policy=policy,
            )
        except PluginCircuitOpenError:
            pass
        else:
            raise AssertionError("Expected PluginCircuitOpenError after threshold failures")

        # Manual reset transitions back to closed; rate limit signal persists backoff
        reset = await guard.reset_circuit(created.instance_id)
        assert reset.circuit_state == "closed"

        async def _rate_limited() -> None:
            raise PluginRateLimitError(retry_after_seconds=30.0)

        try:
            await guard.execute(
                instance_id=created.instance_id,
                operation=_rate_limited,
                policy=policy,
            )
        except PluginRateLimitError:
            pass
        else:
            raise AssertionError("Expected PluginRateLimitError")

        health_after_rl = await guard.get_health(created.instance_id)
        assert health_after_rl.rate_limited_until is not None

        # 5. IndexerPlugin-specific contract assertions (Feature 003)
        if issubclass(plugin_cls, IndexerPlugin):
            import structlog

            from media_harvester.core.indexers.payload import validate_release_payload

            plugin_inst = plugin_cls()
            validated_cfg = plugin_cls.config_schema.model_validate(valid_settings)
            proto = plugin_inst.get_protocol(validated_cfg)
            assert proto in ("torrent", "usenet")

            async with create_plugin_http_client(
                cfg, timeout_seconds=10.0, transport=mock_transport
            ) as http_client:
                ctx = PluginContext(
                    instance_id=created.instance_id,
                    plugin_id=meta.plugin_id,
                    http_client=http_client,
                    logger=structlog.get_logger(f"plugin.{meta.plugin_id}"),
                )
                caps = await plugin_inst.get_capabilities(validated_cfg, ctx)
                assert isinstance(caps, IndexerCapabilities)
                search_results = await plugin_inst.search(
                    validated_cfg,
                    ctx,
                    SearchQuery(media_type="movies", query_text="The Matrix"),
                    capabilities=caps,
                )
                assert isinstance(search_results, list)
                assert all(isinstance(r, ReleaseCandidate) for r in search_results)
                rss_results = await plugin_inst.fetch_rss(
                    validated_cfg,
                    ctx,
                    RssQuery(media_type="movies"),
                )
                assert isinstance(rss_results, list)
                assert all(isinstance(r, ReleaseCandidate) for r in rss_results)

                if verify_indexer_payload and search_results:
                    payload = await plugin_inst.fetch_release_payload(
                        validated_cfg,
                        ctx,
                        search_results[0],
                        max_descriptor_bytes=cfg.indexer_max_descriptor_bytes,
                    )
                    assert isinstance(payload, ReleasePayload)
                    validate_release_payload(
                        payload,
                        expected_protocol=proto,
                        max_descriptor_bytes=cfg.indexer_max_descriptor_bytes,
                    )

        # 6. DownloadClientPlugin-specific contract assertions (Feature 004)
        if issubclass(plugin_cls, DownloadClientPlugin):
            import structlog

            dl_plugin = plugin_cls()
            validated_dl_cfg = plugin_cls.config_schema.model_validate(valid_settings)
            assert isinstance(dl_plugin.client_capabilities, DownloadClientCapabilities)
            dl_proto = dl_plugin.get_protocol(validated_dl_cfg)
            assert dl_proto in ("torrent", "usenet")

            async with create_plugin_http_client(
                cfg, timeout_seconds=10.0, transport=mock_transport
            ) as http_client:
                ctx = PluginContext(
                    instance_id=created.instance_id,
                    plugin_id=meta.plugin_id,
                    http_client=http_client,
                    logger=structlog.get_logger(f"plugin.{meta.plugin_id}"),
                )
                categories = await dl_plugin.get_categories(validated_dl_cfg, ctx)
                assert isinstance(categories, list)
                assert all(isinstance(c, str) for c in categories)

                queue_items = await dl_plugin.get_queue(validated_dl_cfg, ctx)
                assert isinstance(queue_items, list)
                assert all(isinstance(q, DownloadQueueItem) for q in queue_items)

                history_items = await dl_plugin.get_history(validated_dl_cfg, ctx)
                assert isinstance(history_items, list)
                assert all(isinstance(h, DownloadHistoryItem) for h in history_items)

                if verify_download_submission:
                    dl_payload = sample_download_payload
                    if dl_payload is None:
                        if dl_proto == "torrent":
                            dl_payload = ReleasePayload(
                                kind="magnet_uri",
                                magnet_uri=(
                                    "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567"
                                    "&dn=Compliance.Release"
                                ),
                                info_hash="0123456789abcdef0123456789abcdef01234567",
                            )
                        else:
                            nzb_bytes = b"<nzb><file subject='Compliance'/></nzb>"
                            dl_payload = ReleasePayload(
                                kind="nzb_bytes",
                                content_bytes=nzb_bytes,
                                filename="compliance.nzb",
                                size_bytes=len(nzb_bytes),
                            )
                    sub = await dl_plugin.add_download(
                        validated_dl_cfg,
                        ctx,
                        dl_payload,
                        DownloadOptions(
                            category="harvester-movies",
                            title="Compliance.Release",
                            priority="normal",
                            ratio_limit=1.5,
                            seeding_time_limit_minutes=120,
                        ),
                    )
                    assert isinstance(sub, DownloadSubmissionResult)
                    assert sub.external_id
                    removed = await dl_plugin.remove_download(
                        validated_dl_cfg,
                        ctx,
                        sub.external_id,
                        delete_files=False,
                    )
                    assert isinstance(removed, bool)
    finally:
        await db.dispose()
