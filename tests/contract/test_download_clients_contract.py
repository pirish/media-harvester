"""Contract tests for built-in & third-party DownloadClientPlugins + OpenAPI 3.1 parity.

Covers T018, T036, and T038.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import structlog
import yaml
from pydantic import AnyHttpUrl, SecretStr, TypeAdapter

from media_harvester.core.app import create_app
from media_harvester.core.config import InstanceConfig
from media_harvester.core.downloads.qbittorrent import (
    QBittorrentClientPlugin,
    QBittorrentConfig,
    clear_qbittorrent_session_cache,
)
from media_harvester.core.downloads.sabnzbd import SabnzbdClientPlugin, SabnzbdConfig
from media_harvester.core.plugins.contracts import (
    DownloadClientPlugin,
    DownloadOptions,
    PluginContext,
    ReleasePayload,
)
from media_harvester.core.plugins.registry import PluginRegistry
from media_harvester.core.plugins.testing import assert_plugin_contract_compliance

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_HASH = "0123456789abcdef0123456789abcdef01234567"
_URL_ADAPTER = TypeAdapter(AnyHttpUrl)


def _http_url(raw: str) -> AnyHttpUrl:
    return _URL_ADAPTER.validate_python(raw)


def _build_qbt_transport(
    *,
    api_version: str = "2.9.3",
    fail_first_info_with_403: bool = False,
    existing_hashes: set[str] | None = None,
) -> tuple[httpx.MockTransport, dict[str, Any]]:
    state: dict[str, Any] = {
        "login_calls": 0,
        "add_calls": 0,
        "delete_calls": 0,
        "failed_once": False,
        "torrents": [
            {
                "hash": "9999999999999999999999999999999999999999",
                "name": "The.Matrix.1999.1080p",
                "state": "pausedUP",
                "progress": 1.0,
                "size": 4_200_000_000,
                "amount_left": 0,
                "eta": 8_640_000,
                "category": "harvester-movies",
                "content_path": "/downloads/movies/The.Matrix.1999.1080p",
                "save_path": "/downloads/movies",
                "ratio": 2.1,
            }
        ],
    }
    preexisting = set(existing_hashes or set())

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/api/v2/auth/login"):
            state["login_calls"] += 1
            return httpx.Response(
                200,
                text="Ok.",
                headers={"Set-Cookie": f"SID=sid-{state['login_calls']}; Path=/"},
            )
        if path.endswith("/api/v2/app/webapiVersion"):
            return httpx.Response(200, text=api_version)
        if path.endswith("/api/v2/torrents/categories"):
            return httpx.Response(
                200,
                json={
                    "harvester-movies": {"name": "harvester-movies", "savePath": "/dl/movies"},
                    "harvester-tv": {"name": "harvester-tv", "savePath": "/dl/tv"},
                },
            )
        if path.endswith("/api/v2/torrents/info"):
            if fail_first_info_with_403 and not state["failed_once"]:
                state["failed_once"] = True
                return httpx.Response(403, text="Forbidden")
            cat = request.url.params.get("category")
            hashes = request.url.params.get("hashes")
            items = list(state["torrents"])
            if cat:
                items = [t for t in items if t["category"] == cat]
            if hashes:
                if hashes in preexisting:
                    return httpx.Response(
                        200,
                        json=[
                            {
                                "hash": hashes,
                                "name": "Existing.Release",
                                "state": "downloading",
                                "progress": 0.4,
                                "size": 1000,
                                "amount_left": 600,
                                "eta": 120,
                                "category": "harvester-movies",
                                "content_path": "/downloads/movies/Existing.Release",
                                "ratio": 0.0,
                            }
                        ],
                    )
                items = [t for t in items if t["hash"] == hashes]
            return httpx.Response(200, json=items)
        if path.endswith("/api/v2/torrents/add"):
            state["add_calls"] += 1
            return httpx.Response(200, text="Ok.")
        if path.endswith("/api/v2/torrents/delete"):
            state["delete_calls"] += 1
            return httpx.Response(200, text="")
        return httpx.Response(404, text="not found")

    return httpx.MockTransport(handler), state


def _build_sab_transport(
    *,
    version: str = "4.2.1",
    reject_key: bool = False,
) -> tuple[httpx.MockTransport, dict[str, Any]]:
    state: dict[str, Any] = {
        "add_calls": 0,
        "last_priority": None,
        "delete_calls": 0,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        mode = request.url.params.get("mode", "")
        if reject_key:
            return httpx.Response(200, json={"status": False, "error": "API Key Incorrect"})
        if mode == "version":
            return httpx.Response(200, json={"version": version})
        if mode in ("get_cats", "get_config"):
            return httpx.Response(
                200,
                json={"categories": ["*", "harvester-movies", "harvester-audiobooks"]},
            )
        if mode in ("addfile", "addurl"):
            state["add_calls"] += 1
            state["last_priority"] = request.url.params.get("priority")
            return httpx.Response(200, json={"status": True, "nzo_ids": ["SABnzbd_nzo_abc123"]})
        if request.url.params.get("name") == "delete":
            state["delete_calls"] += 1
            return httpx.Response(200, json={"status": True})
        if mode == "queue":
            return httpx.Response(
                200,
                json={
                    "queue": {
                        "slots": [
                            {
                                "nzo_id": "SABnzbd_nzo_q1",
                                "filename": "Dune.Part.Two.2024.2160p",
                                "status": "Downloading",
                                "percentage": "42",
                                "mb": "1000.0",
                                "mbleft": "580.0",
                                "timeleft": "0:05:30",
                                "cat": "harvester-movies",
                            },
                            {
                                "nzo_id": "SABnzbd_nzo_other",
                                "filename": "Other.Category.Item",
                                "status": "Downloading",
                                "percentage": "10",
                                "mb": "500.0",
                                "mbleft": "450.0",
                                "timeleft": "0:10:00",
                                "cat": "other-app",
                            },
                        ]
                    }
                },
            )
        if mode == "history":
            return httpx.Response(
                200,
                json={
                    "history": {
                        "slots": [
                            {
                                "nzo_id": "SABnzbd_nzo_h_ok",
                                "name": "Arrival.2016.1080p",
                                "status": "Completed",
                                "bytes": 2_000_000_000,
                                "category": "harvester-movies",
                                "storage": "/downloads/complete/movies/Arrival.2016.1080p",
                                "fail_message": "",
                            },
                            {
                                "nzo_id": "SABnzbd_nzo_h_fail",
                                "name": "Corrupt.Release.2024",
                                "status": "Failed",
                                "bytes": 1_500_000_000,
                                "category": "harvester-movies",
                                "storage": "",
                                "fail_message": "Unpacking failed, CRC error in rar",
                            },
                        ]
                    }
                },
            )
        return httpx.Response(404, json={"status": False, "error": "unknown mode"})

    return httpx.MockTransport(handler), state


def _build_transmission_transport() -> tuple[httpx.MockTransport, dict[str, Any]]:
    state: dict[str, Any] = {"csrf_challenges": 0, "added_args": None}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("X-Transmission-Session-Id") != "tr-sid-1":
            state["csrf_challenges"] += 1
            return httpx.Response(409, headers={"X-Transmission-Session-Id": "tr-sid-1"})

        body = json.loads(request.content.decode("utf-8"))
        method = body.get("method")
        args = body.get("arguments", {})
        if method == "session-get":
            return httpx.Response(
                200,
                json={"result": "success", "arguments": {"version": "4.0.5"}},
            )
        if method == "torrent-add":
            state["added_args"] = args
            return httpx.Response(
                200,
                json={
                    "result": "success",
                    "arguments": {
                        "torrent-added": {
                            "id": 7,
                            "hashString": SAMPLE_HASH,
                            "name": "Compliance.Release",
                        }
                    },
                },
            )
        if method == "torrent-get":
            return httpx.Response(
                200,
                json={
                    "result": "success",
                    "arguments": {
                        "torrents": [
                            {
                                "id": 7,
                                "hashString": SAMPLE_HASH,
                                "name": "Compliance.Release",
                                "status": 6,
                                "percentDone": 1.0,
                                "totalSize": 1_000_000,
                                "leftUntilDone": 0,
                                "eta": -1,
                                "downloadDir": "/downloads/transmission",
                                "labels": ["harvester-movies"],
                                "error": 0,
                                "errorString": "",
                            }
                        ]
                    },
                },
            )
        if method == "torrent-remove":
            return httpx.Response(200, json={"result": "success", "arguments": {}})
        return httpx.Response(400, json={"result": "unknown method"})

    return httpx.MockTransport(handler), state


@pytest.mark.asyncio
async def test_qbittorrent_contract_compliance_and_reauth(tmp_path: Path) -> None:
    clear_qbittorrent_session_cache()
    transport, state = _build_qbt_transport(fail_first_info_with_403=True)

    await assert_plugin_contract_compliance(
        QBittorrentClientPlugin,
        valid_settings={
            "base_url": "http://qbittorrent.local:8080",
            "username": "admin",
            "password": "secret-password",
        },
        invalid_settings={"base_url": "not-a-url"},
        tmp_path=tmp_path,
        mock_transport=transport,
        verify_download_submission=True,
    )
    assert state["login_calls"] >= 2
    assert state["add_calls"] >= 1
    assert state["delete_calls"] >= 1


@pytest.mark.asyncio
async def test_qbittorrent_version_check_duplicate_and_seeding_complete() -> None:
    clear_qbittorrent_session_cache()
    plugin = QBittorrentClientPlugin()
    cfg = QBittorrentConfig(
        base_url=_http_url("http://qbt-old.local:8080"),
        username="admin",
        password=SecretStr("pw"),
    )

    # Reject Web API < 2.8.3
    old_transport, _ = _build_qbt_transport(api_version="2.6.0")
    async with httpx.AsyncClient(transport=old_transport) as client:
        ctx = PluginContext(
            instance_id="qbt-old",
            plugin_id="qbittorrent",
            http_client=client,
            logger=structlog.get_logger("test.qbt"),
        )
        res = await plugin.test_connection(cfg, ctx)
        assert res.ok is False
        assert "2.8.3" in res.message

    # Duplicate hash attaches cleanly & pausedUP marks seeding_complete=True
    clear_qbittorrent_session_cache()
    dup_hash = "fedcba9876543210fedcba9876543210fedcba98"
    dup_transport, dup_state = _build_qbt_transport(existing_hashes={dup_hash})
    async with httpx.AsyncClient(transport=dup_transport) as client:
        ctx = PluginContext(
            instance_id="qbt-dup",
            plugin_id="qbittorrent",
            http_client=client,
            logger=structlog.get_logger("test.qbt"),
        )
        sub = await plugin.add_download(
            cfg,
            ctx,
            ReleasePayload(
                kind="magnet_uri",
                magnet_uri=f"magnet:?xt=urn:btih:{dup_hash}",
                info_hash=dup_hash,
            ),
            DownloadOptions(title="Existing.Release", category="harvester-movies"),
        )
        assert sub.external_id == dup_hash
        assert dup_state["add_calls"] == 0

        queue = await plugin.get_queue(cfg, ctx, categories=("harvester-movies",))
        assert len(queue) == 1
        assert queue[0].seeding_complete is True


@pytest.mark.asyncio
async def test_qbittorrent_v52_204_login_port_cookie_and_401_reauth() -> None:
    clear_qbittorrent_session_cache()
    state: dict[str, Any] = {
        "login_calls": 0,
        "expired_once": False,
        "seen_cookies": [],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/api/v2/auth/login"):
            state["login_calls"] += 1
            body = request.content.decode("utf-8")
            if "password=wrong" in body:
                return httpx.Response(401, text="")
            return httpx.Response(
                204,
                headers={"Set-Cookie": f"QBT_SID_8080=v52-sid-{state['login_calls']}; Path=/"},
            )
        cookie_hdr = request.headers.get("cookie", "")
        state["seen_cookies"].append(cookie_hdr)
        if not cookie_hdr.startswith("QBT_SID_8080="):
            return httpx.Response(401, text="")
        if path.endswith("/api/v2/app/webapiVersion"):
            return httpx.Response(200, text="2.14.1")
        if path.endswith("/api/v2/torrents/categories"):
            return httpx.Response(200, json={"harvester-movies": {"name": "harvester-movies"}})
        if path.endswith("/api/v2/torrents/info"):
            if not state["expired_once"]:
                state["expired_once"] = True
                return httpx.Response(401, text="")
            return httpx.Response(200, json=[])
        if path.endswith("/api/v2/torrents/add"):
            return httpx.Response(204)
        if path.endswith("/api/v2/torrents/delete"):
            return httpx.Response(204)
        return httpx.Response(404)

    plugin = QBittorrentClientPlugin()
    cfg = QBittorrentConfig(
        base_url=_http_url("http://qbt-v52.local:8080"),
        username="admin",
        password=SecretStr("secret"),
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ctx = PluginContext(
            instance_id="qbt-v52",
            plugin_id="qbittorrent",
            http_client=client,
            logger=structlog.get_logger("test.qbt.v52"),
        )
        res = await plugin.test_connection(cfg, ctx)
        assert res.ok is True
        assert res.details["webapi_version"] == "2.14.1"
        assert res.details["auth_mode"] == "credentials"
        assert state["login_calls"] == 1

        # Trigger 401 on /torrents/info -> transparent re-login with refreshed QBT_SID_8080 cookie
        queue = await plugin.get_queue(cfg, ctx)
        assert queue == []
        assert state["login_calls"] == 2
        assert "QBT_SID_8080=v52-sid-2" in state["seen_cookies"][-1]

        # 204 responses on add and delete succeed cleanly
        sub = await plugin.add_download(
            cfg,
            ctx,
            ReleasePayload(
                kind="magnet_uri",
                magnet_uri=f"magnet:?xt=urn:btih:{SAMPLE_HASH}",
                info_hash=SAMPLE_HASH,
            ),
            DownloadOptions(title="V52.Release", category="harvester-movies"),
        )
        assert sub.external_id == SAMPLE_HASH
        assert await plugin.remove_download(cfg, ctx, SAMPLE_HASH) is True

        # Wrong credentials returning HTTP 401 fail cleanly
        bad_cfg = QBittorrentConfig(
            base_url=_http_url("http://qbt-v52.local:8080"),
            username="admin",
            password=SecretStr("wrong"),
        )
        bad_res = await plugin.test_connection(bad_cfg, ctx)
        assert bad_res.ok is False
        assert bad_res.details["code"] == "QBIT_AUTH_FAILED"


@pytest.mark.asyncio
async def test_qbittorrent_optional_auth_unauthenticated_local(tmp_path: Path) -> None:
    clear_qbittorrent_session_cache()
    state: dict[str, Any] = {
        "login_calls": 0,
        "auth_headers": [],
        "cookie_headers": [],
        "require_auth": False,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/api/v2/auth/login"):
            state["login_calls"] += 1
            return httpx.Response(403, text="Login should not be called without credentials")
        state["auth_headers"].append(request.headers.get("authorization"))
        state["cookie_headers"].append(request.headers.get("cookie"))
        if state["require_auth"]:
            return httpx.Response(403, text="Forbidden")
        if path.endswith("/api/v2/app/webapiVersion"):
            return httpx.Response(200, text="2.14.1")
        if path.endswith("/api/v2/torrents/categories"):
            return httpx.Response(200, json={"harvester-movies": {"name": "harvester-movies"}})
        if path.endswith("/api/v2/torrents/info"):
            return httpx.Response(200, json=[])
        if path.endswith("/api/v2/torrents/add"):
            return httpx.Response(204)
        if path.endswith("/api/v2/torrents/delete"):
            return httpx.Response(204)
        return httpx.Response(404)

    # Schema marks api_key, username, and password as optional
    registry = PluginRegistry.from_discovery(
        builtin_plugins=(QBittorrentClientPlugin,),
        plugins_local_enabled=False,
        entry_points_fn=lambda **_kw: (),
    )
    schema = registry.get_schema("qbittorrent")
    assert schema is not None
    fields_by_key = {f.key: f for f in schema.ui_fields}
    assert fields_by_key["base_url"].required is True
    assert fields_by_key["api_key"].required is False
    assert fields_by_key["api_key"].secret is True
    assert fields_by_key["username"].required is False
    assert fields_by_key["password"].required is False

    # Empty strings for optional secrets normalize to None
    cfg_empty = QBittorrentConfig.model_validate(
        {
            "base_url": "http://localhost:8080",
            "api_key": "",
            "username": "",
            "password": "",
        }
    )
    assert cfg_empty.api_key is None
    assert cfg_empty.password is None

    # Full contract compliance with only base_url (no auth configured)
    transport = httpx.MockTransport(handler)
    await assert_plugin_contract_compliance(
        QBittorrentClientPlugin,
        valid_settings={"base_url": "http://localhost:8080"},
        invalid_settings={"base_url": "not-a-url"},
        tmp_path=tmp_path,
        mock_transport=transport,
        verify_download_submission=True,
    )
    assert state["login_calls"] == 0
    assert all(h is None for h in state["auth_headers"])
    assert all(c is None for c in state["cookie_headers"])

    # When server requires auth and none is configured, return clear QBIT_AUTH_FAILED
    state["require_auth"] = True
    plugin = QBittorrentClientPlugin()
    async with httpx.AsyncClient(transport=transport) as client:
        ctx = PluginContext(
            instance_id="qbt-local-auth-req",
            plugin_id="qbittorrent",
            http_client=client,
            logger=structlog.get_logger("test.qbt.local"),
        )
        res = await plugin.test_connection(cfg_empty, ctx)
        assert res.ok is False
        assert res.details["code"] == "QBIT_AUTH_FAILED"
        assert "requires authentication" in res.message.lower()


@pytest.mark.asyncio
async def test_qbittorrent_api_key_authentication_and_precedence(tmp_path: Path) -> None:
    clear_qbittorrent_session_cache()
    expected_key = "qbt_1234567890abcdef1234567890ab"
    state: dict[str, Any] = {
        "login_calls": 0,
        "auth_headers": [],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/api/v2/auth/login"):
            state["login_calls"] += 1
            return httpx.Response(403, text="API keys must not call /auth/login")
        auth = request.headers.get("authorization")
        state["auth_headers"].append(auth)
        if auth != f"Bearer {expected_key}":
            return httpx.Response(401, text="Unauthorized")
        if path.endswith("/api/v2/app/webapiVersion"):
            return httpx.Response(200, text="2.14.1")
        if path.endswith("/api/v2/torrents/categories"):
            return httpx.Response(200, json={"harvester-movies": {"name": "harvester-movies"}})
        if path.endswith("/api/v2/torrents/info"):
            return httpx.Response(200, json=[])
        if path.endswith("/api/v2/torrents/add"):
            return httpx.Response(204)
        if path.endswith("/api/v2/torrents/delete"):
            return httpx.Response(204)
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    await assert_plugin_contract_compliance(
        QBittorrentClientPlugin,
        valid_settings={
            "base_url": "http://qbt-apikey.local:8080",
            "api_key": expected_key,
        },
        invalid_settings={"base_url": "not-a-url"},
        tmp_path=tmp_path,
        mock_transport=transport,
        verify_download_submission=True,
    )
    assert state["login_calls"] == 0
    assert state["auth_headers"]
    assert all(h == f"Bearer {expected_key}" for h in state["auth_headers"])

    # API key takes precedence over username/password and tolerates accidental "Bearer " prefix
    plugin = QBittorrentClientPlugin()
    async with httpx.AsyncClient(transport=transport) as client:
        ctx = PluginContext(
            instance_id="qbt-apikey-precedence",
            plugin_id="qbittorrent",
            http_client=client,
            logger=structlog.get_logger("test.qbt.apikey"),
        )
        cfg_with_both = QBittorrentConfig(
            base_url=_http_url("http://qbt-apikey.local:8080"),
            api_key=SecretStr(f"Bearer {expected_key}"),
            username="admin",
            password=SecretStr("unused-password"),
        )
        res = await plugin.test_connection(cfg_with_both, ctx)
        assert res.ok is True
        assert res.details["auth_mode"] == "api_key"
        assert state["login_calls"] == 0

        # Invalid API key returns QBIT_AUTH_FAILED without attempting /auth/login
        cfg_bad_key = QBittorrentConfig(
            base_url=_http_url("http://qbt-apikey.local:8080"),
            api_key=SecretStr("qbt_invalidkey"),
        )
        bad_res = await plugin.test_connection(cfg_bad_key, ctx)
        assert bad_res.ok is False
        assert bad_res.details["code"] == "QBIT_AUTH_FAILED"
        assert state["login_calls"] == 0


@pytest.mark.asyncio
async def test_sabnzbd_contract_compliance_and_priority_mapping(tmp_path: Path) -> None:
    transport, state = _build_sab_transport()

    await assert_plugin_contract_compliance(
        SabnzbdClientPlugin,
        valid_settings={
            "base_url": "http://sabnzbd.local:8080",
            "api_key": "sab-secret-key",
        },
        invalid_settings={"base_url": "invalid"},
        tmp_path=tmp_path,
        mock_transport=transport,
        verify_download_submission=True,
    )
    assert state["add_calls"] >= 1
    assert state["last_priority"] == "0"

    plugin = SabnzbdClientPlugin()
    cfg = SabnzbdConfig(
        base_url=_http_url("http://sabnzbd.local:8080"),
        api_key=SecretStr("sab-secret-key"),
    )
    async with httpx.AsyncClient(transport=transport) as client:
        ctx = PluginContext(
            instance_id="sab-1",
            plugin_id="sabnzbd",
            http_client=client,
            logger=structlog.get_logger("test.sab"),
        )
        queue = await plugin.get_queue(cfg, ctx, categories=("harvester-movies",))
        assert len(queue) == 1
        assert queue[0].external_id == "SABnzbd_nzo_q1"
        assert queue[0].eta_seconds == 330

        history = await plugin.get_history(cfg, ctx, categories=("harvester-movies",))
        assert len(history) == 2
        failed_item = next(h for h in history if h.status == "failed")
        assert "CRC error" in (failed_item.failure_reason or "")

    old_sab, _ = _build_sab_transport(version="2.3.9")
    async with httpx.AsyncClient(transport=old_sab) as client:
        ctx = PluginContext(
            instance_id="sab-old",
            plugin_id="sabnzbd",
            http_client=client,
            logger=structlog.get_logger("test.sab"),
        )
        res = await plugin.test_connection(cfg, ctx)
        assert res.ok is False
        assert "3.0.0" in res.message


@pytest.mark.asyncio
async def test_custom_transmission_dropin_plugin_contract_compliance(tmp_path: Path) -> None:
    registry = PluginRegistry.from_discovery(
        builtin_plugins=(),
        plugins_dir=REPO_ROOT / "examples" / "plugins",
        plugins_local_enabled=True,
        entry_points_fn=lambda **_kw: (),
    )
    plugin_cls = registry.get_plugin_class("custom-transmission-client")
    assert plugin_cls is not None
    assert issubclass(plugin_cls, DownloadClientPlugin)
    assert plugin_cls.client_capabilities.supports_seed_limits is False

    transport, state = _build_transmission_transport()
    await assert_plugin_contract_compliance(
        plugin_cls,
        valid_settings={
            "base_url": "http://transmission.local:9091",
            "rpc_path": "/transmission/rpc",
            "username": "rpcuser",
            "password": "rpcpassword",
        },
        invalid_settings={"base_url": "not-valid-url"},
        tmp_path=tmp_path,
        mock_transport=transport,
        verify_download_submission=True,
    )
    assert state["csrf_challenges"] >= 1
    assert state["added_args"] is not None
    assert "seedRatioLimit" not in state["added_args"]


def test_openapi_download_contract_parity_and_disabled_domain_exclusion(tmp_path: Path) -> None:
    contract_path = (
        REPO_ROOT
        / "specs"
        / "004-download-client-orchestration"
        / "contracts"
        / "openapi-downloads.yaml"
    )
    spec = yaml.safe_load(contract_path.read_text(encoding="utf-8"))
    assert spec["openapi"] == "3.1.0"

    data_dir = tmp_path / "openapi-check"
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg = InstanceConfig(
        instance_id="openapi-parity",
        enabled_media_types=("movies", "audiobooks"),
        data_dir=data_dir,
        database_url=f"sqlite+aiosqlite:///{data_dir / 'harvester.db'}",
        secret_key="openapi-secret",
        auth_mode="none",
        plugins_local_enabled=False,
    )
    app = create_app(cfg)
    live_paths = app.openapi()["paths"]

    for raw_path, operations in spec["paths"].items():
        concrete_path = raw_path.replace("{media_type}", "movies")
        assert concrete_path in live_paths, f"Missing live OpenAPI path: {concrete_path}"
        for method in operations:
            if method.lower() in {"get", "post", "put", "patch", "delete"}:
                assert method.lower() in live_paths[concrete_path], (
                    f"Missing {method.upper()} on {concrete_path}"
                )

    for disabled in ("tv", "music", "books"):
        assert f"/api/v1/{disabled}/grab" not in live_paths
        assert f"/api/v1/{disabled}/queue" not in live_paths
        assert f"/api/v1/{disabled}/blocklist" not in live_paths
        assert f"/api/v1/{disabled}/delay-profiles" not in live_paths
