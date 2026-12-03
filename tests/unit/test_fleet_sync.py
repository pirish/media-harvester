"""Unit tests for Shared Infrastructure Config Sync and secret sandboxing (`T007`, `Q3`, `Q4`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from media_harvester.core.auth.contracts import AuthorizationService
from media_harvester.core.config import InstanceConfig
from media_harvester.core.crypto import SecretCipher
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.migrate import check_and_migrate
from media_harvester.core.events import EventBus
from media_harvester.core.fleet.models import SharedInfraManifest
from media_harvester.core.fleet.secrets import ManifestSecretResolver, SecretResolutionError
from media_harvester.core.fleet.sync import SharedConfigSyncService
from media_harvester.core.logging import redact_string
from media_harvester.core.plugins.builtins import BUILTIN_PLUGINS
from media_harvester.core.plugins.registry import PluginRegistry
from media_harvester.core.plugins.service import ManagedResourceConflictError, PluginInstanceService


def test_secret_resolver_env_and_allowlisted_file_q4(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secrets_dir = tmp_path / "secrets"
    secrets_dir.mkdir()
    secret_file = secrets_dir / "qbit_pass"
    secret_file.write_text("file-secret-value-42\n", encoding="utf-8")

    outside_file = tmp_path / "etc_passwd_fake"
    outside_file.write_text("do-not-read-me", encoding="utf-8")

    symlink_escape = secrets_dir / "escape_link"
    symlink_escape.symlink_to(outside_file)

    monkeypatch.setenv("TEST_SAB_KEY", "env-secret-value-99")

    resolver = ManifestSecretResolver([secrets_dir])
    resolved = resolver.resolve_data(
        {
            "nested": {
                "pw": f"file://{secret_file}",
                "api_key": "${TEST_SAB_KEY}",
                "plain": "http://localhost:8080",
            }
        }
    )
    assert resolved["nested"]["pw"] == "file-secret-value-42"
    assert resolved["nested"]["api_key"] == "env-secret-value-99"
    # Secrets registered for automatic log redaction
    assert "file-secret-value-42" not in redact_string("err: file-secret-value-42")
    assert "env-secret-value-99" not in redact_string("err: env-secret-value-99")

    # Outside allowlist rejected
    with pytest.raises(SecretResolutionError, match="outside allowlisted"):
        resolver.resolve_data({"pw": f"file://{outside_file}"})

    # Path traversal rejected
    with pytest.raises(SecretResolutionError, match="Path traversal"):
        resolver.resolve_data({"pw": f"file://{secrets_dir}/../etc_passwd_fake"})

    # Symlink escape rejected
    with pytest.raises(SecretResolutionError, match="outside allowlisted"):
        resolver.resolve_data({"pw": f"file://{symlink_escape}"})

    # Missing env var rejected
    with pytest.raises(SecretResolutionError, match="Unresolved environment variable"):
        resolver.resolve_data({"k": "${DEFINITELY_MISSING_VAR_12345}"})


def test_manifest_rejects_duplicate_sync_id() -> None:
    with pytest.raises(ValueError, match="Duplicate sync_id"):
        SharedInfraManifest.model_validate(
            {
                "version": 1,
                "indexers": [
                    {
                        "sync_id": "dup-idx",
                        "plugin_id": "torznab",
                        "display_name": "Idx 1",
                        "settings": {},
                    },
                    {
                        "sync_id": "dup-idx",
                        "plugin_id": "torznab",
                        "display_name": "Idx 2",
                        "settings": {},
                    },
                ],
            }
        )


@pytest.mark.asyncio
async def test_shared_sync_override_preservation_disabled_skip_and_on_missing_q3(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UNIT_SAB_KEY", "sab-key-v1")
    manifest_path = tmp_path / "shared-infra.yaml"
    manifest_path.write_text(
        """
version: 1
on_missing: disable
download_clients:
  - sync_id: sab-main
    plugin_id: sabnzbd
    display_name: "Primary SABnzbd"
    priority: 15
    settings:
      base_url: "http://sab.local:8080"
      api_key: "${UNIT_SAB_KEY}"
      category_movies: "movies-default"
indexers:
  - sync_id: books-only-idx
    plugin_id: torznab
    display_name: "Books Indexer"
    media_types: ["books"]
    settings:
      base_url: "http://books-idx.local/api"
      api_key: "books-key"
remote_path_mappings:
  - sync_id: sab-dl
    host: "sab.local"
    remote_path: "/downloads"
    local_path: "/data/downloads"
""",
        encoding="utf-8",
    )

    cfg = InstanceConfig(
        data_dir=tmp_path / "data",
        enabled_media_types="movies",
        auth_mode="none",
        shared_config_source=str(manifest_path),
    )
    db = DatabaseManager(cfg)
    await check_and_migrate(cfg, db)
    registry = PluginRegistry.from_discovery(
        builtin_plugins=BUILTIN_PLUGINS, plugins_local_enabled=False
    )
    authz = AuthorizationService(
        enabled_media_types=cfg.enabled_media_types_tuple, rbac_enabled=False
    )
    plugin_svc = PluginInstanceService(
        config=cfg, db=db, registry=registry, cipher=SecretCipher("unit-key"), authz=authz
    )
    sync_svc = SharedConfigSyncService(
        config=cfg,
        db=db,
        registry=registry,
        plugin_service=plugin_svc,
        event_bus=EventBus(),
    )

    # 1. Initial sync creates sab-main & mapping, skips disabled-domain books-only-idx
    run1 = await sync_svc.run_sync(trigger="startup")
    assert run1.status == "succeeded"
    assert run1.created_count == 2
    assert run1.skipped_count == 1

    async with db.session() as session:
        instances = await plugin_svc.list_instances(session, category="download_clients")
        assert len(instances) == 1
        sab = instances[0]
        assert sab.managed_by == "shared_sync"
        assert sab.sync_id == "sab-main"
        assert "settings.base_url" in sab.locked_fields

        # Mutating locked base_url fails with ManagedResourceConflictError
        with pytest.raises(ManagedResourceConflictError):
            await plugin_svc.update_instance(
                session,
                sab.instance_id,
                settings={"base_url": "http://hijacked:8080"},
            )

        # Mutating local category override + priority succeeds
        updated = await plugin_svc.update_instance(
            session,
            sab.instance_id,
            priority=5,
            settings={**sab.settings, "category_movies": "movies-4k"},
        )
        assert updated is not None
        assert updated.priority == 5
        assert updated.settings["category_movies"] == "movies-4k"

    # 2. Rotate API key in manifest -> local category & priority preserved!
    monkeypatch.setenv("UNIT_SAB_KEY", "sab-key-v2-rotated")
    run2 = await sync_svc.run_sync(trigger="scheduled")
    assert run2.status == "succeeded"
    assert run2.updated_count == 1

    async with db.session() as session:
        sab_after = await plugin_svc.get_instance(session, sab.instance_id)
        assert sab_after is not None
        assert sab_after.priority == 5
        assert sab_after.settings["category_movies"] == "movies-4k"

    # 3. Remove sab-main under on_missing=disable -> disabled, not deleted (Q3)
    manifest_path.write_text("version: 1\non_missing: disable\n", encoding="utf-8")
    run3 = await sync_svc.run_sync(trigger="manual")
    assert run3.status == "succeeded"
    assert run3.disabled_count == 2

    async with db.session() as session:
        sab_disabled = await plugin_svc.get_instance(session, sab.instance_id)
        assert sab_disabled is not None
        assert sab_disabled.enabled is False

    # 4. Detach policy unlocks the binding cleanly
    manifest_path.write_text(
        """
version: 1
on_missing: detach
download_clients:
  - sync_id: sab-main
    plugin_id: sabnzbd
    display_name: "Primary SABnzbd"
    settings:
      base_url: "http://sab.local:8080"
      api_key: "${UNIT_SAB_KEY}"
""",
        encoding="utf-8",
    )
    run4 = await sync_svc.run_sync(trigger="manual")
    assert run4.status == "succeeded"

    manifest_path.write_text("version: 1\non_missing: detach\n", encoding="utf-8")
    run5 = await sync_svc.run_sync(trigger="manual")
    assert run5.detached_count == 1

    async with db.session() as session:
        sab_detached = await plugin_svc.get_instance(session, sab.instance_id)
        assert sab_detached is not None
        assert sab_detached.managed_by is None
        assert sab_detached.enabled is True

    await db.dispose()


def test_sync_manifest_schema_accepts_notifications() -> None:
    data: dict[str, Any] = {
        "version": 1,
        "notifications": [
            {
                "sync_id": "plex-main",
                "plugin_id": "notifications.plex",
                "display_name": "Living Room Plex",
                "media_types": ["movies"],
                "settings": {"base_url": "http://plex:32400", "plex_token": "tok"},
            }
        ],
    }
    parsed = SharedInfraManifest.model_validate(data)
    assert len(parsed.notifications) == 1
