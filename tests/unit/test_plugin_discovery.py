from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

import pytest

from media_harvester.core.plugins.contracts import (
    PLUGIN_API_VERSION,
    ConnectionTestResult,
    DownloadClientPlugin,
    DownloadQueueItem,
    DownloadSubmissionResult,
    DownloadSubmitRequest,
    PluginConfigSchema,
    PluginContext,
    PluginMetadata,
)
from media_harvester.core.plugins.registry import PluginRegistry


class _MinimalCfg(PluginConfigSchema):
    endpoint: str = "http://localhost"


class _BuiltinClient(DownloadClientPlugin[_MinimalCfg]):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="shared-client",
        name="Built-in Shared Client",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="download_clients",
        author="Core",
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = _MinimalCfg

    async def test_connection(
        self, config: _MinimalCfg, ctx: PluginContext
    ) -> ConnectionTestResult:
        return ConnectionTestResult(ok=True, message="ok")

    async def submit_grab(
        self, config: _MinimalCfg, ctx: PluginContext, request: DownloadSubmitRequest
    ) -> DownloadSubmissionResult:
        return DownloadSubmissionResult(external_id="1")

    async def list_queue(
        self, config: _MinimalCfg, ctx: PluginContext, category: str | None = None
    ) -> list[DownloadQueueItem]:
        return []

    async def remove_item(
        self,
        config: _MinimalCfg,
        ctx: PluginContext,
        external_id: str,
        *,
        delete_files: bool = False,
    ) -> bool:
        return True


class _PackageClient(_BuiltinClient):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="pkg-client",
        name="Package Download Client",
        version="1.2.0",
        api_version=PLUGIN_API_VERSION,
        category="download_clients",
        author="Community",
    )


class _CollidingPackageClient(_BuiltinClient):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="shared-client",
        name="Colliding Package Client",
        version="2.0.0",
        api_version=PLUGIN_API_VERSION,
        category="download_clients",
        author="Community",
    )


class _IncompatiblePlugin(_BuiltinClient):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="future-client",
        name="Future API v2 Client",
        version="3.0.0",
        api_version=2,
        category="download_clients",
        author="Future",
    )


@dataclass
class _FakeEntryPoint:
    name: str
    value: str
    target: Any

    def load(self) -> Any:
        return self.target


@pytest.mark.unit
def test_discovery_entry_points_local_dropin_incompatible_corrupt_and_collision(
    tmp_path: Path,
) -> None:
    plugins_dir = tmp_path / "plugins"
    plugins_dir.mkdir()

    # Valid local drop-in plugin
    (plugins_dir / "local_valid.py").write_text(
        """
from typing import ClassVar
from media_harvester.core.plugins import (
    PLUGIN_API_VERSION, ConnectionTestResult, NotificationPlugin,
    PluginConfigSchema, PluginContext, PluginMetadata,
)

class LocalNotifyCfg(PluginConfigSchema):
    webhook_url: str

class LocalNotifyPlugin(NotificationPlugin[LocalNotifyCfg]):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="local-notify",
        name="Local Notify",
        version="0.1.0",
        api_version=PLUGIN_API_VERSION,
        category="notifications",
        author="Local",
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = LocalNotifyCfg

    async def test_connection(self, config, ctx):
        return ConnectionTestResult(ok=True, message="ok")

    async def send(self, config, ctx, event_name, payload):
        return None

PLUGIN_CLASSES = [LocalNotifyPlugin]
""",
        encoding="utf-8",
    )

    # Corrupt syntax-error local drop-in file
    (plugins_dir / "broken_syntax.py").write_text("def oops(:\n    pass\n", encoding="utf-8")

    def fake_eps(*, group: str) -> list[_FakeEntryPoint]:
        if group == "media_harvester.plugins.download_clients":
            return [
                _FakeEntryPoint("pkg", "pkg:Client", _PackageClient),
                _FakeEntryPoint("dup", "dup:Client", _CollidingPackageClient),
                _FakeEntryPoint("fut", "fut:Client", _IncompatiblePlugin),
            ]
        return []

    reg = PluginRegistry.from_discovery(
        builtin_plugins=(_BuiltinClient,),
        plugins_dir=plugins_dir,
        plugins_local_enabled=True,
        entry_points_fn=fake_eps,
    )

    # Builtin, package, and local valid plugins are available
    assert reg.is_available("shared-client")
    assert reg.is_available("pkg-client")
    assert reg.is_available("local-notify")
    assert not reg.is_available("future-client")

    # Builtin won collision over package
    winner = reg.get_descriptor("shared-client")
    assert winner is not None
    assert winner.source == "builtin"
    assert winner.name == "Built-in Shared Client"

    # Diagnostics captured incompatible, corrupt syntax, and collision
    diag_statuses = {d.load_status for d in reg.diagnostics()}
    assert {"incompatible", "error", "collision"} <= diag_statuses


@pytest.mark.unit
def test_local_dropin_ignored_when_disabled(tmp_path: Path) -> None:
    plugins_dir = tmp_path / "plugins"
    plugins_dir.mkdir()
    (plugins_dir / "broken.py").write_text("syntax error !!!", encoding="utf-8")

    reg = PluginRegistry.from_discovery(
        plugins_dir=plugins_dir,
        plugins_local_enabled=False,
        entry_points_fn=lambda **_kw: (),
    )
    assert reg.list_descriptors(include_failed=True) == []
