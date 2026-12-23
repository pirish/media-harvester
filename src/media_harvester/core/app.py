from __future__ import annotations

import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import structlog
from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from media_harvester import __version__
from media_harvester.core.api.router import build_core_api_router
from media_harvester.core.auth.contracts import AuthorizationService
from media_harvester.core.auth.providers import build_auth_provider
from media_harvester.core.auth.service import AuthService
from media_harvester.core.chatops.adapters import build_enabled_domain_adapters
from media_harvester.core.chatops.commands import ChatCommandService
from media_harvester.core.chatops.irc_bot import IrcBotService
from media_harvester.core.chatops.poller import TelegramPollingService
from media_harvester.core.chatops.service import ChatOpsManagementService
from media_harvester.core.config import InstanceConfig, MediaType
from media_harvester.core.crypto import SecretCipher
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.migrate import check_and_migrate
from media_harvester.core.decisions.service import DecisionProfileService
from media_harvester.core.downloads.health import DownloadPathsHealthCheck
from media_harvester.core.downloads.models import TrackedDownloadDTO
from media_harvester.core.downloads.service import DownloadOrchestrationService
from media_harvester.core.events import EventBus
from media_harvester.core.fleet.peers import PeerHealthService
from media_harvester.core.fleet.sync import (
    SharedConfigSyncHealthCheck,
    SharedConfigSyncService,
)
from media_harvester.core.health.service import (
    AuthProviderHealthCheck,
    DatabaseConnectivityCheck,
    DataDirWritableCheck,
    HealthService,
    TaskQueueReadinessCheck,
)
from media_harvester.core.importing.health import ImportPipelineHealthCheck
from media_harvester.core.importing.service import ImportPipelineService
from media_harvester.core.indexers.quotas import IndexerQuotaService
from media_harvester.core.indexers.rss import IndexerRssSyncService
from media_harvester.core.indexers.service import IndexerOrchestrationService
from media_harvester.core.integrations.media_cron.adapters import (
    build_enabled_media_cron_adapters,
)
from media_harvester.core.integrations.media_cron.health import (
    MediaCronWorkerHealthCheck,
)
from media_harvester.core.integrations.media_cron.service import (
    MediaCronIntegrationService,
)
from media_harvester.core.logging import configure_logging, redact_string
from media_harvester.core.modules.contracts import MediaModule
from media_harvester.core.modules.registry import MediaModuleRegistry
from media_harvester.core.notifications.plugins.chatops import IrcNotificationPlugin
from media_harvester.core.notifications.service import NotificationService
from media_harvester.core.observability import MetricsService, build_observability_router
from media_harvester.core.plugins.builtins import BUILTIN_PLUGINS
from media_harvester.core.plugins.contracts import (
    ApiCompatPlugin,
    BasePlugin,
    TaskQueueBackendPlugin,
)
from media_harvester.core.plugins.guard import PluginExecutionGuard
from media_harvester.core.plugins.health import (
    PluginDiscoveryHealthCheck,
    PluginInstancesHealthCheck,
)
from media_harvester.core.plugins.registry import PluginRegistry
from media_harvester.core.plugins.service import PluginInstanceService
from media_harvester.core.settings.service import ScopedSettingService
from media_harvester.core.tasks.contracts import ScheduledTaskDefinition, TaskQueueBackend
from media_harvester.core.tasks.registry import get_task_queue_registry
from media_harvester.core.tasks.runner import TaskRunner

logger = structlog.get_logger(__name__)


def _default_frontend_dist() -> Path:
    return Path(__file__).resolve().parents[3] / "frontend" / "dist"


def mount_compat_router(app: FastAPI, router: APIRouter, *, prefix: str) -> None:
    """Extension hook for post-MVP compatibility shims (e.g. *arr v3) without touching /api/v1."""
    if prefix.startswith("/api/v1"):
        raise ValueError("Compatibility shim routers MUST NOT mount inside /api/v1")
    before = len(app.router.routes)
    app.include_router(router, prefix=prefix)
    # Keep newly added compat routes ahead of any catch-all API/SPA fallback route
    added = app.router.routes[before:]
    fallback_names = {"api_not_found", "spa_fallback"}
    if added and any(getattr(r, "name", "") in fallback_names for r in app.router.routes[:before]):
        del app.router.routes[before:]
        insert_idx = next(
            i for i, r in enumerate(app.router.routes) if getattr(r, "name", "") in fallback_names
        )
        for offset, route in enumerate(added):
            app.router.routes.insert(insert_idx + offset, route)
    compat_prefixes: list[str] = getattr(app.state, "compat_router_prefixes", [])
    compat_prefixes.append(prefix)
    app.state.compat_router_prefixes = compat_prefixes


def create_app(
    config: InstanceConfig,
    *,
    custom_modules: dict[MediaType, MediaModule] | None = None,
    task_queue_backend: TaskQueueBackend | None = None,
    builtin_plugins: tuple[type[BasePlugin[Any]], ...] = (),
    plugin_registry: PluginRegistry | None = None,
) -> FastAPI:
    """Build a fully isolated Media Harvester FastAPI instance for the configured media domains."""
    configure_logging(config)

    module_registry = MediaModuleRegistry(
        config.enabled_media_types_tuple,
        custom_modules=custom_modules,
    )
    merged_builtins: list[type[BasePlugin[Any]]] = list(BUILTIN_PLUGINS)
    for module in module_registry.all_modules():
        get_domain_plugins = getattr(module, "get_builtin_plugins", None)
        if callable(get_domain_plugins):
            for domain_plugin_cls in get_domain_plugins():
                if domain_plugin_cls not in merged_builtins:
                    merged_builtins.append(domain_plugin_cls)
    for extra_cls in builtin_plugins:
        if extra_cls not in merged_builtins:
            merged_builtins.append(extra_cls)

    resolved_plugin_registry = plugin_registry or PluginRegistry.from_discovery(
        builtin_plugins=tuple(merged_builtins),
        plugins_dir=config.effective_plugins_dir,
        plugins_local_enabled=config.plugins_local_enabled,
    )
    db = DatabaseManager(config)
    cipher = SecretCipher(config.secret_key.get_secret_value() if config.secret_key else None)
    settings_service = ScopedSettingService(
        enabled_media_types=config.enabled_media_types_tuple,
        cipher=cipher,
    )
    auth_service = AuthService(config)
    auth_provider = build_auth_provider(config, db, auth_service)
    authz = AuthorizationService(
        enabled_media_types=config.enabled_media_types_tuple,
        rbac_enabled=config.auth_rbac_enabled,
    )
    event_bus = EventBus()

    # Register discovered TaskQueueBackendPlugin factories into TaskQueueRegistry
    tq_registry = get_task_queue_registry()
    for _desc, tq_cls in resolved_plugin_registry.list_available_by_category("task_queues"):
        if issubclass(tq_cls, TaskQueueBackendPlugin):
            backend_key = getattr(tq_cls, "backend_name", _desc.plugin_id)

            def _make_backend_factory(
                plugin_type: type[TaskQueueBackendPlugin[Any]],
            ) -> Callable[[InstanceConfig, DatabaseManager], TaskQueueBackend]:
                def _factory(app_cfg: InstanceConfig, app_db: DatabaseManager) -> TaskQueueBackend:
                    return plugin_type().create_backend(
                        plugin_type.config_schema(), app_cfg, app_db
                    )

                return _factory

            tq_registry.register(backend_key, _make_backend_factory(tq_cls))

    backend = task_queue_backend or tq_registry.create(config, db)
    task_runner = TaskRunner(config=config, backend=backend, event_bus=event_bus)

    plugin_guard = PluginExecutionGuard(config=config, db=db, event_bus=event_bus)
    plugin_service = PluginInstanceService(
        config=config,
        db=db,
        registry=resolved_plugin_registry,
        cipher=cipher,
        authz=authz,
    )
    indexer_quota_service = IndexerQuotaService(db)
    indexer_service = IndexerOrchestrationService(
        config=config,
        db=db,
        registry=resolved_plugin_registry,
        plugin_service=plugin_service,
        plugin_guard=plugin_guard,
        quota_service=indexer_quota_service,
    )
    indexer_rss_service = IndexerRssSyncService(
        config=config,
        db=db,
        plugin_service=plugin_service,
        plugin_guard=plugin_guard,
        quota_service=indexer_quota_service,
        indexer_service=indexer_service,
        event_bus=event_bus,
    )
    download_service = DownloadOrchestrationService(
        config=config,
        db=db,
        registry=resolved_plugin_registry,
        plugin_service=plugin_service,
        plugin_guard=plugin_guard,
        indexer_service=indexer_service,
        event_bus=event_bus,
    )
    domain_parsers = {
        m.descriptor.media_type: m.get_media_parser() for m in module_registry.all_modules()
    }
    domain_strategies = {
        m.descriptor.media_type: m.get_import_strategy() for m in module_registry.all_modules()
    }
    decision_service = DecisionProfileService(
        db=db,
        download_service=download_service,
        parsers=domain_parsers,
    )
    import_service = ImportPipelineService(
        config=config,
        db=db,
        event_bus=event_bus,
        download_service=download_service,
        parsers=domain_parsers,
        strategies=domain_strategies,
    )

    async def _on_download_completed(tracked: TrackedDownloadDTO) -> None:
        await import_service.handle_completed_download(tracked)

    async def _on_download_failed(mt: MediaType, failed: TrackedDownloadDTO) -> None:
        await import_service.handle_failed_download_event(
            {
                "media_type": mt,
                "release_title": failed.release_title,
                "media_item_id": failed.media_item_id,
                "indexer_id": failed.indexer_id,
                "client_instance_id": failed.client_instance_id,
                "failure_reason": failed.failure_reason,
            }
        )

    download_service.register_completion_listener(_on_download_completed)
    download_service.register_fallback_search_listener(_on_download_failed)

    notification_service = NotificationService(
        config=config,
        db=db,
        registry=resolved_plugin_registry,
        plugin_service=plugin_service,
        plugin_guard=plugin_guard,
        authz=authz,
        transport_provider=lambda: getattr(app.state, "plugin_http_transport", None),
    )
    event_bus.add_listener(notification_service.handle_system_event)

    shared_sync_service = SharedConfigSyncService(
        config=config,
        db=db,
        registry=resolved_plugin_registry,
        plugin_service=plugin_service,
        event_bus=event_bus,
        transport_provider=lambda: getattr(app.state, "plugin_http_transport", None),
    )
    peer_health_service = PeerHealthService(
        config=config,
        transport_provider=lambda: getattr(app.state, "plugin_http_transport", None),
    )
    metrics_service = MetricsService(
        config=config,
        db=db,
        peer_health_service=peer_health_service,
    )
    event_bus.add_listener(metrics_service.handle_system_event)

    movies_service: Any = None
    if module_registry.is_enabled("movies"):
        from media_harvester.media.movies.health import MoviesHealthCheck
        from media_harvester.media.movies.parser import MoviesMediaParser
        from media_harvester.media.movies.service import MoviesService
        from media_harvester.media.movies.strategy import MoviesImportStrategy

        movies_parser = domain_parsers.get("movies")
        movies_strategy = domain_strategies.get("movies")
        movies_service = MoviesService(
            config=config,
            db=db,
            settings_service=settings_service,
            plugin_service=plugin_service,
            plugin_guard=plugin_guard,
            indexer_service=indexer_service,
            download_service=download_service,
            decision_service=decision_service,
            import_service=import_service,
            event_bus=event_bus,
            parser=movies_parser if isinstance(movies_parser, MoviesMediaParser) else None,
            strategy=(
                movies_strategy if isinstance(movies_strategy, MoviesImportStrategy) else None
            ),
        )
        import_service.register_import_context_resolver(
            "movies", movies_service.resolve_import_context
        )
        import_service.register_post_import_listener("movies", movies_service.on_post_import)
        import_service.register_post_rename_listener("movies", movies_service.on_post_rename)

        async def _on_movies_failed_download(mt: MediaType, failed: TrackedDownloadDTO) -> None:
            if mt == "movies":
                transport = getattr(app.state, "plugin_http_transport", None)
                await movies_service.handle_failed_download_fallback(
                    mt, failed, transport=transport
                )

        download_service.register_fallback_search_listener(_on_movies_failed_download)

    audiobooks_service: Any = None
    audiobooks_health: Any = None
    if module_registry.is_enabled("audiobooks"):
        from media_harvester.media.audiobooks.health import AudiobooksHealthCheck
        from media_harvester.media.audiobooks.parser import AudiobooksMediaParser
        from media_harvester.media.audiobooks.service import AudiobooksService
        from media_harvester.media.audiobooks.strategy import AudiobooksImportStrategy

        audiobooks_health = AudiobooksHealthCheck(db=db)
        ab_parser = domain_parsers.get("audiobooks")
        ab_strategy = domain_strategies.get("audiobooks")
        audiobooks_service = AudiobooksService(
            config=config,
            db=db,
            plugin_service=plugin_service,
            plugin_guard=plugin_guard,
            indexer_service=indexer_service,
            download_service=download_service,
            decision_service=decision_service,
            import_service=import_service,
            event_bus=event_bus,
            parser=ab_parser if isinstance(ab_parser, AudiobooksMediaParser) else None,
            strategy=ab_strategy if isinstance(ab_strategy, AudiobooksImportStrategy) else None,
            health_check=audiobooks_health,
        )
        import_service.register_domain_importer(
            "audiobooks", audiobooks_service.import_completed_download
        )

        async def _on_audiobooks_failed_download(mt: MediaType, failed: TrackedDownloadDTO) -> None:
            if mt == "audiobooks":
                transport = getattr(app.state, "plugin_http_transport", None)
                await audiobooks_service.handle_failed_download_fallback(
                    mt, failed, transport=transport
                )

        download_service.register_fallback_search_listener(_on_audiobooks_failed_download)

    tv_service: Any = None
    tv_health: Any = None
    if module_registry.is_enabled("tv"):
        from media_harvester.media.tv.health import TvHealthCheck
        from media_harvester.media.tv.parser import TvMediaParser
        from media_harvester.media.tv.service import TvService
        from media_harvester.media.tv.strategy import TvImportStrategy

        tv_health = TvHealthCheck(db=db)
        tv_parser = domain_parsers.get("tv")
        tv_strategy = domain_strategies.get("tv")
        tv_service = TvService(
            config=config,
            db=db,
            plugin_service=plugin_service,
            plugin_guard=plugin_guard,
            indexer_service=indexer_service,
            download_service=download_service,
            decision_service=decision_service,
            import_service=import_service,
            event_bus=event_bus,
            parser=tv_parser if isinstance(tv_parser, TvMediaParser) else None,
            strategy=tv_strategy if isinstance(tv_strategy, TvImportStrategy) else None,
            health_check=tv_health,
        )
        import_service.register_domain_importer("tv", tv_service.import_completed_download)

        async def _on_tv_failed_download(mt: MediaType, failed: TrackedDownloadDTO) -> None:
            if mt == "tv":
                transport = getattr(app.state, "plugin_http_transport", None)
                await tv_service.handle_failed_download_fallback(mt, failed, transport=transport)

        download_service.register_fallback_search_listener(_on_tv_failed_download)

    music_service: Any = None
    music_health: Any = None
    if module_registry.is_enabled("music"):
        from media_harvester.media.music.health import MusicHealthCheck
        from media_harvester.media.music.parser import MusicMediaParser
        from media_harvester.media.music.service import MusicService
        from media_harvester.media.music.strategy import MusicImportStrategy

        music_health = MusicHealthCheck(db=db)
        music_parser = domain_parsers.get("music")
        music_strategy = domain_strategies.get("music")
        music_service = MusicService(
            config=config,
            db=db,
            plugin_service=plugin_service,
            plugin_guard=plugin_guard,
            indexer_service=indexer_service,
            download_service=download_service,
            decision_service=decision_service,
            import_service=import_service,
            event_bus=event_bus,
            parser=music_parser if isinstance(music_parser, MusicMediaParser) else None,
            strategy=music_strategy if isinstance(music_strategy, MusicImportStrategy) else None,
            health_check=music_health,
        )
        import_service.register_domain_importer("music", music_service.import_completed_download)

        async def _on_music_failed_download(mt: MediaType, failed: TrackedDownloadDTO) -> None:
            if mt == "music":
                transport = getattr(app.state, "plugin_http_transport", None)
                await music_service.handle_failed_download_fallback(mt, failed, transport=transport)

        download_service.register_fallback_search_listener(_on_music_failed_download)

    books_service: Any = None
    books_health: Any = None
    if module_registry.is_enabled("books"):
        from media_harvester.media.books.health import BooksHealthCheck
        from media_harvester.media.books.parser import BooksMediaParser
        from media_harvester.media.books.service import BooksService
        from media_harvester.media.books.strategy import BooksImportStrategy

        books_health = BooksHealthCheck(db=db)
        books_parser = domain_parsers.get("books")
        books_strategy = domain_strategies.get("books")
        books_service = BooksService(
            config=config,
            db=db,
            plugin_service=plugin_service,
            plugin_guard=plugin_guard,
            indexer_service=indexer_service,
            download_service=download_service,
            decision_service=decision_service,
            import_service=import_service,
            event_bus=event_bus,
            parser=books_parser if isinstance(books_parser, BooksMediaParser) else None,
            strategy=books_strategy if isinstance(books_strategy, BooksImportStrategy) else None,
            health_check=books_health,
        )
        import_service.register_domain_importer("books", books_service.import_completed_download)

        async def _on_books_failed_download(mt: MediaType, failed: TrackedDownloadDTO) -> None:
            if mt == "books":
                transport = getattr(app.state, "plugin_http_transport", None)
                await books_service.handle_failed_download_fallback(mt, failed, transport=transport)

        download_service.register_fallback_search_listener(_on_books_failed_download)

    health_service = HealthService(
        db=db,
        event_bus=event_bus,
        checks=[
            DataDirWritableCheck(config),
            DatabaseConnectivityCheck(db),
            TaskQueueReadinessCheck(backend),
            AuthProviderHealthCheck(auth_provider),
            PluginDiscoveryHealthCheck(resolved_plugin_registry),
            PluginInstancesHealthCheck(db=db, service=plugin_service),
            DownloadPathsHealthCheck(db=db),
            ImportPipelineHealthCheck(db=db),
            SharedConfigSyncHealthCheck(config=config, db=db),
        ],
    )
    if module_registry.is_enabled("movies"):
        from media_harvester.media.movies.health import MoviesHealthCheck

        health_service.register(MoviesHealthCheck(db=db))
    if audiobooks_health is not None:
        health_service.register(audiobooks_health)
    if tv_health is not None:
        health_service.register(tv_health)
    if music_health is not None:
        health_service.register(music_health)
    if books_health is not None:
        health_service.register(books_health)
    for module in module_registry.all_modules():
        for check in module.get_health_checks():
            health_service.register(check)

    # Feature 013: Telegram, WhatsApp & IRC ChatOps engine & listeners
    _domain_service_map: dict[MediaType, Any] = {
        "movies": movies_service,
        "audiobooks": audiobooks_service,
        "tv": tv_service,
        "music": music_service,
        "books": books_service,
    }
    chatops_domain_adapters = build_enabled_domain_adapters(
        db=db,
        enabled_media_types=config.enabled_media_types_tuple,
        service_lookup=lambda mt: _domain_service_map.get(mt),
    )
    chatops_command_service = ChatCommandService(
        config=config,
        db=db,
        event_bus=event_bus,
        health_service=health_service,
        download_service=download_service,
        notification_service=notification_service,
        task_runner=task_runner,
        shared_sync_service=shared_sync_service,
        domain_adapters=chatops_domain_adapters,
        transport_provider=lambda: getattr(app.state, "plugin_http_transport", None),
    )
    telegram_poller = TelegramPollingService(
        config=config,
        db=db,
        plugin_service=plugin_service,
        command_service=chatops_command_service,
        transport_provider=lambda: getattr(app.state, "plugin_http_transport", None),
    )
    irc_bot_service = IrcBotService(
        config=config,
        db=db,
        plugin_service=plugin_service,
        command_service=chatops_command_service,
        stream_factory_provider=lambda: getattr(app.state, "irc_stream_factory", None),
    )
    chatops_service = ChatOpsManagementService(
        config=config,
        db=db,
        plugin_service=plugin_service,
        command_service=chatops_command_service,
        transport_provider=lambda: getattr(app.state, "plugin_http_transport", None),
        listener_active_check=lambda iid: (
            telegram_poller.is_instance_active(iid) or irc_bot_service.is_instance_active(iid)
        ),
    )

    # Feature 014: Media-Cron Delegated Processing, Deconfliction & Ad-Hoc Integration
    media_cron_domain_adapters = build_enabled_media_cron_adapters(
        db=db,
        enabled_media_types=config.enabled_media_types_tuple,
        service_lookup=lambda mt: _domain_service_map.get(mt),
    )
    media_cron_service = MediaCronIntegrationService(
        config=config,
        db=db,
        event_bus=event_bus,
        import_service=import_service,
        download_service=download_service,
        plugin_service=plugin_service,
        domain_adapters=media_cron_domain_adapters,
        transport_provider=lambda: getattr(app.state, "plugin_http_transport", None),
    )
    import_service.set_delegation_hook(media_cron_service.enqueue_delegated_import)
    health_service.register(MediaCronWorkerHealthCheck(config=config, db=db))

    async def _cancel_delegated_on_download_removed(evt: Any) -> None:
        if evt.event == "download.removed" and isinstance(evt.payload, dict):
            dl_id = evt.payload.get("download_id")
            if dl_id:
                await media_cron_service.cancel_jobs_for_download(
                    str(dl_id), reason="Tracked download removed."
                )

    event_bus.add_listener(_cancel_delegated_on_download_removed)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async def _irc_stream_proxy(host: str, port: int, ssl_ctx: Any) -> Any:
            custom_sf = getattr(app.state, "irc_stream_factory", None)
            if custom_sf is not None:
                return await custom_sf(host, port, ssl_ctx)
            import asyncio as _asyncio

            return await _asyncio.open_connection(host=host, port=port, ssl=ssl_ctx)

        IrcNotificationPlugin.configure_runtime_hooks(
            session_resolver=irc_bot_service.get_active_client,
            stream_factory=_irc_stream_proxy,
        )
        app.state.started_at = time.monotonic()
        await check_and_migrate(
            config,
            db,
            extra_version_locations=module_registry.migration_paths(),
        )
        async with db.session() as session:
            await settings_service.verify_encrypted_rows_readable(session)
            await plugin_service.verify_encrypted_plugin_settings_readable(session)
            initial_api_key = await auth_service.ensure_bootstrap_credentials(session)
            app.state.initial_api_key_generated = initial_api_key is not None
            # Seed starter Quality Definitions, Profiles, Naming & Import Settings ONLY for enabled
            for module in module_registry.all_modules():
                mt = module.descriptor.media_type
                await decision_service.seed_defaults_for_media_type(session, mt)
                await import_service.seed_defaults_for_media_type(session, mt)
            if music_service is not None:
                await music_service.seed_defaults(session)
            if books_service is not None:
                await books_service.seed_defaults(session)

        # Register core scheduled tasks
        async def _run_health_task() -> None:
            await health_service.run_all()

        async def _run_retention_task() -> None:
            cutoff = utcnow() - timedelta(days=config.task_run_retention_days)
            await backend.prune_old_runs(cutoff)
            await notification_service.prune_old_deliveries()

        async def _run_notification_retries() -> None:
            await notification_service.process_due_retries()

        await task_runner.register(
            ScheduledTaskDefinition(
                task_key="core.notification_retry_dispatch",
                display_name="Notification Retry Dispatcher",
                handler=_run_notification_retries,
                media_type="core",
                interval_seconds=30,
                singleton=True,
                enabled=True,
                max_attempts=config.task_default_max_attempts,
            )
        )
        if shared_sync_service.enabled:

            async def _run_shared_config_sync() -> None:
                await shared_sync_service.run_sync(trigger="scheduled")

            await task_runner.register(
                ScheduledTaskDefinition(
                    task_key="core.shared_config_sync",
                    display_name="Shared Infrastructure Config Sync",
                    handler=_run_shared_config_sync,
                    media_type="core",
                    interval_seconds=config.shared_config_sync_interval_seconds,
                    singleton=True,
                    enabled=True,
                    max_attempts=1,
                )
            )
            await shared_sync_service.run_sync(trigger="startup")

        await peer_health_service.start()

        await task_runner.register(
            ScheduledTaskDefinition(
                task_key="core.health_check",
                display_name="System Health Check",
                handler=_run_health_task,
                media_type="core",
                interval_seconds=config.health_check_interval_seconds,
                singleton=True,
                enabled=True,
                max_attempts=config.task_default_max_attempts,
            )
        )
        await task_runner.register(
            ScheduledTaskDefinition(
                task_key="core.task_retention_cleanup",
                display_name="Task Run History Cleanup",
                handler=_run_retention_task,
                media_type="core",
                interval_seconds=86400,
                singleton=True,
                enabled=True,
                max_attempts=config.task_default_max_attempts,
            )
        )
        for module in module_registry.all_modules():
            for task_def in module.get_scheduled_tasks():
                await task_runner.register(task_def)

            # Register per-enabled-media RSS Sync strictly for enabled domains (Principle III)
            domain_media = module.descriptor.media_type

            def _make_rss_handler(mt: MediaType) -> Callable[[], Awaitable[None]]:
                async def _run_rss_sync() -> None:
                    transport = getattr(app.state, "plugin_http_transport", None)
                    sync_result = await indexer_rss_service.sync_media_type(mt, transport=transport)
                    if mt == "movies" and movies_service is not None and sync_result.new_candidates:
                        await movies_service.process_rss_candidates(
                            sync_result.new_candidates, transport=transport
                        )
                    if (
                        mt == "audiobooks"
                        and audiobooks_service is not None
                        and sync_result.new_candidates
                    ):
                        await audiobooks_service.process_rss_candidates(
                            sync_result.new_candidates, transport=transport
                        )
                    if mt == "tv" and tv_service is not None and sync_result.new_candidates:
                        await tv_service.process_rss_candidates(
                            sync_result.new_candidates, transport=transport
                        )
                    if mt == "music" and music_service is not None and sync_result.new_candidates:
                        await music_service.process_rss_candidates(
                            sync_result.new_candidates, transport=transport
                        )
                    if mt == "books" and books_service is not None and sync_result.new_candidates:
                        await books_service.process_rss_candidates(
                            sync_result.new_candidates, transport=transport
                        )

                return _run_rss_sync

            await task_runner.register(
                ScheduledTaskDefinition(
                    task_key=f"{domain_media}.rss_sync",
                    display_name=f"{module.descriptor.display_name} RSS Sync",
                    handler=_make_rss_handler(domain_media),
                    media_type=domain_media,
                    interval_seconds=config.indexer_rss_sync_interval_seconds,
                    singleton=True,
                    enabled=True,
                    max_attempts=config.task_default_max_attempts,
                )
            )

            # Register per-enabled-media adaptive Queue Sync strictly for enabled domains
            def _make_queue_sync_handler(mt: MediaType) -> Callable[[], Awaitable[None]]:
                async def _run_queue_sync() -> None:
                    transport = getattr(app.state, "plugin_http_transport", None)
                    await download_service.sync_queue(mt, force=False, transport=transport)

                return _run_queue_sync

            await task_runner.register(
                ScheduledTaskDefinition(
                    task_key=f"{domain_media}.queue_sync",
                    display_name=f"{module.descriptor.display_name} Download Queue Sync",
                    handler=_make_queue_sync_handler(domain_media),
                    media_type=domain_media,
                    interval_seconds=config.download_queue_active_poll_seconds,
                    singleton=True,
                    enabled=True,
                    max_attempts=config.task_default_max_attempts,
                )
            )

            # Register per-enabled-media opt-in recycle bin cleanup (no-op when cleanup_days=0)
            def _make_recycle_handler(mt: MediaType) -> Callable[[], Awaitable[None]]:
                async def _run_recycle_cleanup() -> None:
                    await import_service.cleanup_recycle_bin(mt)

                return _run_recycle_cleanup

            await task_runner.register(
                ScheduledTaskDefinition(
                    task_key=f"{domain_media}.recycle_bin_cleanup",
                    display_name=f"{module.descriptor.display_name} Recycle Bin Cleanup",
                    handler=_make_recycle_handler(domain_media),
                    media_type=domain_media,
                    interval_seconds=86400,
                    singleton=True,
                    enabled=True,
                    max_attempts=config.task_default_max_attempts,
                )
            )

        if movies_service is not None:

            async def _run_movies_metadata_refresh() -> None:
                transport = getattr(app.state, "plugin_http_transport", None)
                await movies_service.run_metadata_and_collections_refresh(transport=transport)

            async def _run_movies_disk_sync() -> None:
                await movies_service.run_disk_sync()

            await task_runner.register(
                ScheduledTaskDefinition(
                    task_key="movies.metadata_refresh",
                    display_name="Movies Metadata & Collections Refresh",
                    handler=_run_movies_metadata_refresh,
                    media_type="movies",
                    interval_seconds=21600,
                    singleton=True,
                    enabled=True,
                    max_attempts=config.task_default_max_attempts,
                )
            )
            await task_runner.register(
                ScheduledTaskDefinition(
                    task_key="movies.disk_sync",
                    display_name="Movies Disk & Library Sync",
                    handler=_run_movies_disk_sync,
                    media_type="movies",
                    interval_seconds=43200,
                    singleton=True,
                    enabled=True,
                    max_attempts=config.task_default_max_attempts,
                )
            )

        if audiobooks_service is not None:

            async def _run_audiobooks_metadata_refresh() -> None:
                transport = getattr(app.state, "plugin_http_transport", None)
                await audiobooks_service.run_metadata_refresh(transport=transport)

            async def _run_audiobooks_disk_sync() -> None:
                await audiobooks_service.run_disk_sync()

            await task_runner.register(
                ScheduledTaskDefinition(
                    task_key="audiobooks.metadata_refresh",
                    display_name="Audiobooks Metadata Refresh",
                    handler=_run_audiobooks_metadata_refresh,
                    media_type="audiobooks",
                    interval_seconds=86400,
                    singleton=True,
                    enabled=True,
                    max_attempts=config.task_default_max_attempts,
                )
            )
            await task_runner.register(
                ScheduledTaskDefinition(
                    task_key="audiobooks.disk_sync",
                    display_name="Audiobooks Disk & Library Sync",
                    handler=_run_audiobooks_disk_sync,
                    media_type="audiobooks",
                    interval_seconds=21600,
                    singleton=True,
                    enabled=True,
                    max_attempts=config.task_default_max_attempts,
                )
            )

        if tv_service is not None:

            async def _run_tv_metadata_refresh() -> None:
                transport = getattr(app.state, "plugin_http_transport", None)
                await tv_service.run_metadata_refresh(transport=transport)

            async def _run_tv_disk_sync() -> None:
                await tv_service.run_disk_sync()

            await task_runner.register(
                ScheduledTaskDefinition(
                    task_key="tv.metadata_refresh",
                    display_name="TV Series Metadata Refresh",
                    handler=_run_tv_metadata_refresh,
                    media_type="tv",
                    interval_seconds=86400,
                    singleton=True,
                    enabled=True,
                    max_attempts=config.task_default_max_attempts,
                )
            )
            await task_runner.register(
                ScheduledTaskDefinition(
                    task_key="tv.disk_sync",
                    display_name="TV Series Disk & Library Sync",
                    handler=_run_tv_disk_sync,
                    media_type="tv",
                    interval_seconds=21600,
                    singleton=True,
                    enabled=True,
                    max_attempts=config.task_default_max_attempts,
                )
            )

        if music_service is not None:

            async def _run_music_metadata_refresh() -> None:
                transport = getattr(app.state, "plugin_http_transport", None)
                await music_service.run_metadata_refresh(transport=transport)

            async def _run_music_disk_sync() -> None:
                await music_service.run_disk_sync()

            await task_runner.register(
                ScheduledTaskDefinition(
                    task_key="music.metadata_refresh",
                    display_name="Music Metadata Refresh",
                    handler=_run_music_metadata_refresh,
                    media_type="music",
                    interval_seconds=86400,
                    singleton=True,
                    enabled=True,
                    max_attempts=config.task_default_max_attempts,
                )
            )
            await task_runner.register(
                ScheduledTaskDefinition(
                    task_key="music.disk_sync",
                    display_name="Music Disk & Library Sync",
                    handler=_run_music_disk_sync,
                    media_type="music",
                    interval_seconds=21600,
                    singleton=True,
                    enabled=True,
                    max_attempts=config.task_default_max_attempts,
                )
            )

        if books_service is not None:

            async def _run_books_metadata_refresh() -> None:
                transport = getattr(app.state, "plugin_http_transport", None)
                await books_service.run_metadata_refresh(transport=transport)

            async def _run_books_disk_sync() -> None:
                await books_service.run_disk_sync()

            await task_runner.register(
                ScheduledTaskDefinition(
                    task_key="books.metadata_refresh",
                    display_name="Books Metadata Refresh",
                    handler=_run_books_metadata_refresh,
                    media_type="books",
                    interval_seconds=86400,
                    singleton=True,
                    enabled=True,
                    max_attempts=config.task_default_max_attempts,
                )
            )
            await task_runner.register(
                ScheduledTaskDefinition(
                    task_key="books.disk_sync",
                    display_name="Books Disk & Library Sync",
                    handler=_run_books_disk_sync,
                    media_type="books",
                    interval_seconds=21600,
                    singleton=True,
                    enabled=True,
                    max_attempts=config.task_default_max_attempts,
                )
            )

        # Register ChatOps retention cleanup task
        async def _run_chatops_cleanup() -> None:
            await chatops_command_service.prune_expired_state()

        await task_runner.register(
            ScheduledTaskDefinition(
                task_key="core.chatops_cleanup",
                display_name="ChatOps State & Audit Retention Cleanup",
                handler=_run_chatops_cleanup,
                media_type="core",
                interval_seconds=3600,
                singleton=True,
                enabled=True,
                max_attempts=1,
            )
        )

        # Register Media-Cron lease reaper, opt-in timeout fallback & retention cleanup task
        async def _run_media_cron_reaper() -> None:
            await media_cron_service.reap_expired_leases_and_timeouts()

        await task_runner.register(
            ScheduledTaskDefinition(
                task_key="core.media_cron_lease_reaper",
                display_name="Media-Cron Lease Reaper & Retention Cleanup",
                handler=_run_media_cron_reaper,
                media_type="core",
                interval_seconds=config.media_cron_reaper_interval_seconds,
                singleton=True,
                enabled=(config.process_role in {"all", "worker"}),
                max_attempts=1,
            )
        )

        # Verify task queue readiness & start runner (surfaces clear health error if unreachable)
        try:
            await task_runner.start()
        except Exception as exc:
            logger.error(
                "task_queue_startup_failed",
                backend=backend.backend_name,
                error=redact_string(str(exc)),
            )
            await health_service.run_all()
            if config.task_queue_backend != "database":
                app.state.task_queue_startup_error = redact_string(str(exc))
            else:
                raise
        else:
            app.state.task_queue_startup_error = None
            await health_service.run_all()

        await telegram_poller.start()
        await irc_bot_service.start()

        logger.info(
            "instance_started",
            instance_id=config.instance_id,
            instance_mode=config.instance_mode,
            enabled_media_types=list(config.enabled_media_types_tuple),
            dialect=config.database_dialect,
            db_schema=config.effective_db_schema,
        )
        try:
            yield
        finally:
            await irc_bot_service.stop()
            await telegram_poller.stop()
            await peer_health_service.stop()
            await notification_service.shutdown()
            await task_runner.stop()
            await db.dispose()
            logger.info("instance_stopped", instance_id=config.instance_id)

    app = FastAPI(
        title=f"{config.instance_name} API",
        version=__version__,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs",
        redoc_url="/api/v1/redoc",
        lifespan=lifespan,
    )

    app.state.config = config
    app.state.db = db
    app.state.cipher = cipher
    app.state.module_registry = module_registry
    app.state.settings_service = settings_service
    app.state.auth_service = auth_service
    app.state.auth_provider = auth_provider
    app.state.authz = authz
    app.state.event_bus = event_bus
    app.state.task_runner = task_runner
    app.state.health_service = health_service
    app.state.plugin_registry = resolved_plugin_registry
    app.state.plugin_guard = plugin_guard
    app.state.plugin_service = plugin_service
    app.state.indexer_quota_service = indexer_quota_service
    app.state.indexer_service = indexer_service
    app.state.indexer_rss_service = indexer_rss_service
    app.state.download_service = download_service
    app.state.decision_service = decision_service
    app.state.import_service = import_service
    app.state.notification_service = notification_service
    app.state.shared_sync_service = shared_sync_service
    app.state.peer_health_service = peer_health_service
    app.state.metrics_service = metrics_service
    app.state.chatops_command_service = chatops_command_service
    app.state.chatops_service = chatops_service
    app.state.media_cron_service = media_cron_service
    app.state.telegram_poller = telegram_poller
    app.state.irc_bot_service = irc_bot_service
    app.state.irc_stream_factory = None
    if movies_service is not None:
        app.state.movies_service = movies_service
    if audiobooks_service is not None:
        app.state.audiobooks_service = audiobooks_service
    if tv_service is not None:
        app.state.tv_service = tv_service
    if music_service is not None:
        app.state.music_service = music_service
    if books_service is not None:
        app.state.books_service = books_service
    app.state.compat_router_prefixes = []
    app.state.started_at = time.monotonic()

    @app.middleware("http")
    async def request_context_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        req_id = request.headers.get("X-Request-Id") or str(uuid4())
        request.state.request_id = req_id
        structlog.contextvars.bind_contextvars(
            request_id=req_id,
            instance_id=config.instance_id,
        )
        req_started = time.monotonic()
        try:
            response = await call_next(request)
        except Exception as exc:
            if config.metrics_enabled:
                metrics_service.record_http_request(
                    method=request.method,
                    path=request.url.path,
                    status_code=500,
                    duration_seconds=time.monotonic() - req_started,
                )
            logger.exception(
                "unhandled_request_error",
                path=redact_string(str(request.url)),
                error=redact_string(str(exc)),
            )
            return JSONResponse(
                status_code=500,
                content={"detail": "Internal server error", "code": "INTERNAL_ERROR"},
                headers={
                    "X-Request-Id": req_id,
                    "X-Harvester-Instance-Id": config.instance_id,
                },
            )
        finally:
            structlog.contextvars.unbind_contextvars("request_id")

        if config.metrics_enabled and request.url.path != "/metrics":
            metrics_service.record_http_request(
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                duration_seconds=time.monotonic() - req_started,
            )

        if request.url.path.startswith("/api/v1/") and request.url.query:
            logger.info(
                "http_request",
                method=request.method,
                url=redact_string(str(request.url)),
                status_code=response.status_code,
            )

        response.headers["X-Request-Id"] = req_id
        response.headers["X-Harvester-Instance-Id"] = config.instance_id
        return response

    # Mount root production probes (/healthz, /readyz) & opt-in /metrics before SPA fallback
    app.include_router(build_observability_router())

    # Mount core /api/v1 routes
    app.include_router(build_core_api_router())

    # Mount ONLY enabled media domain routers
    for module in module_registry.all_modules():
        app.include_router(module.build_router(), prefix=module.descriptor.route_prefix)

    # Mount discovered ApiCompatPlugin routers strictly outside /api/v1
    for _desc, compat_cls in resolved_plugin_registry.list_available_by_category("api_compat"):
        if issubclass(compat_cls, ApiCompatPlugin):
            try:
                compat_instance = compat_cls()
                mount_compat_router(
                    app,
                    compat_instance.build_router(compat_cls.config_schema()),
                    prefix=compat_cls.prefix,
                )
            except Exception as exc:
                logger.warning(
                    "api_compat_plugin_mount_failed",
                    plugin_id=_desc.plugin_id,
                    error=redact_string(str(exc)),
                )

    # Mount built React/TypeScript SPA if present (never intercepting /api/*)
    dist_dir = config.frontend_dist_dir or _default_frontend_dist()
    index_html = dist_dir / "index.html"
    if dist_dir.exists() and index_html.exists():
        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="spa-assets")

        @app.api_route(
            "/api/{api_path:path}",
            methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            include_in_schema=False,
        )
        async def api_not_found(api_path: str) -> Response:
            return JSONResponse(status_code=404, content={"detail": "Not Found"})

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa_fallback(full_path: str) -> Response:
            if full_path.startswith("api/") or full_path == "api":
                return JSONResponse(status_code=404, content={"detail": "Not Found"})
            candidate = (dist_dir / full_path).resolve()
            if (
                full_path
                and candidate.is_file()
                and str(candidate).startswith(str(dist_dir.resolve()))
            ):
                return FileResponse(candidate)
            return FileResponse(index_html)

    return app
