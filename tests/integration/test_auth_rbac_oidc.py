from __future__ import annotations

import base64
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from media_harvester.core.auth.providers import OIDCAuthProvider
from media_harvester.core.config import RoleMappingRule


@pytest.mark.integration
async def test_forms_default_first_run_setup_locks_permanently_and_api_key_rotation(
    app_factory: Any,
) -> None:
    _app, client = await app_factory(
        enabled_media_types=("movies", "audiobooks"),
        instance_id="auth-forms",
        auth_mode="forms",
    )

    # Fresh install requires first-run setup and rejects unauthenticated protected calls
    boot = (await client.get("/api/v1/system/bootstrap")).json()
    assert boot["setup_required"] is True
    assert boot["principal"]["authenticated"] is False
    assert (await client.get("/api/v1/system/status")).status_code == 401

    # Complete one-time setup
    setup_resp = await client.post(
        "/api/v1/auth/setup",
        json={"username": "admin", "password": "strongpassword123"},
    )
    assert setup_resp.status_code == 201
    assert setup_resp.json()["role"] == "admin"

    # Repeated setup attempt MUST be permanently rejected (403)
    repeat_resp = await client.post(
        "/api/v1/auth/setup",
        json={"username": "attacker", "password": "strongpassword123"},
    )
    assert repeat_resp.status_code == 403

    # Authenticated session now accesses protected status
    assert (await client.get("/api/v1/system/status")).status_code == 200

    # Create and rotate API key; verify old key fails immediately and new key succeeds
    created = (await client.post("/api/v1/auth/api-keys", json={"label": "Prowlarr"})).json()
    old_key = created["raw_key"]
    key_id = created["key_id"]

    await client.post("/api/v1/auth/logout")
    assert (await client.get("/api/v1/system/status")).status_code == 401
    assert (
        await client.get("/api/v1/system/status", headers={"X-Api-Key": old_key})
    ).status_code == 200

    # Rotate using the active admin API key
    rotated = (
        await client.post(
            f"/api/v1/auth/api-keys/{key_id}/rotate",
            headers={"X-Api-Key": old_key},
        )
    ).json()
    new_key = rotated["raw_key"]
    assert new_key != old_key
    assert (
        await client.get("/api/v1/system/status", headers={"X-Api-Key": old_key})
    ).status_code == 401
    assert (
        await client.get("/api/v1/system/status", headers={"X-Api-Key": new_key})
    ).status_code == 200


@pytest.mark.integration
async def test_multi_user_rbac_scoping_for_curator_and_readonly(app_factory: Any) -> None:
    _app, client = await app_factory(
        enabled_media_types=("movies", "audiobooks"),
        instance_id="auth-rbac",
        auth_mode="forms",
        auth_rbac_enabled=True,
        admin_username="rootadmin",
        admin_password="rootpassword123",
    )

    # Headless admin bootstrap already locked setup
    boot = (await client.get("/api/v1/system/bootstrap")).json()
    assert boot["setup_required"] is False

    # Sign in as admin and create scoped curator + readonly users
    login_admin = await client.post(
        "/api/v1/auth/login",
        json={"username": "rootadmin", "password": "rootpassword123"},
    )
    assert login_admin.status_code == 200

    assert (
        await client.post(
            "/api/v1/auth/users",
            json={
                "username": "moviecurator",
                "password": "curatorpassword123",
                "role": "curator",
                "allowed_media_types": ["movies"],
            },
        )
    ).status_code == 201
    assert (
        await client.post(
            "/api/v1/auth/users",
            json={
                "username": "movieviewer",
                "password": "viewerpassword123",
                "role": "readonly",
                "allowed_media_types": ["movies"],
            },
        )
    ).status_code == 201

    # Switch to curator scoped to movies only
    await client.post("/api/v1/auth/logout")
    assert (
        await client.post(
            "/api/v1/auth/login",
            json={"username": "moviecurator", "password": "curatorpassword123"},
        )
    ).status_code == 200

    curator_boot = (await client.get("/api/v1/system/bootstrap")).json()
    assert [w["media_type"] for w in curator_boot["workspaces"]] == ["movies"]

    # Curator succeeds on movies writes + media:movies settings (Clarification Q2)
    assert (await client.post("/api/v1/movies/ping")).status_code == 200
    assert (
        await client.put(
            "/api/v1/settings/media:movies",
            json=[{"key": "naming_style", "value": "clean"}],
        )
    ).status_code == 200

    # Curator denied (403) on audiobooks, core settings, users, API keys, and logs
    assert (await client.get("/api/v1/audiobooks/status")).status_code == 403
    assert (await client.post("/api/v1/audiobooks/ping")).status_code == 403
    assert (await client.get("/api/v1/settings/media:audiobooks")).status_code == 403
    assert (await client.get("/api/v1/settings/core")).status_code == 403
    assert (
        await client.put("/api/v1/settings/core", json=[{"key": "x", "value": "y"}])
    ).status_code == 403
    assert (await client.get("/api/v1/auth/users")).status_code == 403
    assert (await client.get("/api/v1/auth/api-keys")).status_code == 403
    assert (await client.get("/api/v1/system/logs")).status_code == 403

    # Switch to readonly scoped to movies
    await client.post("/api/v1/auth/logout")
    assert (
        await client.post(
            "/api/v1/auth/login",
            json={"username": "movieviewer", "password": "viewerpassword123"},
        )
    ).status_code == 200

    assert (await client.get("/api/v1/movies/status")).status_code == 200
    assert (await client.get("/api/v1/settings/media:movies")).status_code == 200
    assert (await client.post("/api/v1/movies/ping")).status_code == 403
    assert (
        await client.put(
            "/api/v1/settings/media:movies",
            json=[{"key": "naming_style", "value": "hacked"}],
        )
    ).status_code == 403
    assert (await client.get("/api/v1/audiobooks/status")).status_code == 403


@pytest.mark.integration
async def test_basic_and_external_auth_modes(app_factory: Any) -> None:
    _app_b, client_b = await app_factory(
        enabled_media_types=("movies",),
        instance_id="auth-basic",
        auth_mode="basic",
        admin_username="basicadmin",
        admin_password="basicpassword123",
    )
    unauth = await client_b.get("/api/v1/system/status")
    assert unauth.status_code == 401
    assert "Basic" in unauth.headers.get("WWW-Authenticate", "")

    encoded = base64.b64encode(b"basicadmin:basicpassword123").decode("ascii")
    ok = await client_b.get(
        "/api/v1/system/status",
        headers={"Authorization": f"Basic {encoded}"},
    )
    assert ok.status_code == 200

    _app_e, client_e = await app_factory(
        enabled_media_types=("movies",),
        instance_id="auth-ext",
        auth_mode="external",
        auth_external_header="X-Forwarded-User",
    )
    assert (await client_e.get("/api/v1/system/status")).status_code == 401
    assert (
        await client_e.get("/api/v1/system/status", headers={"X-Forwarded-User": "proxy-admin"})
    ).status_code == 200


@pytest.mark.integration
async def test_oidc_pkce_group_mapping_and_local_break_glass_admin_fallback(
    app_factory: Any,
) -> None:
    app, client = await app_factory(
        enabled_media_types=("movies", "audiobooks"),
        instance_id="auth-oidc",
        auth_mode="oidc",
        auth_rbac_enabled=True,
        auth_oidc_issuer_url="https://idp.example.test",
        auth_oidc_client_id="harvester-client",
        auth_oidc_client_secret="oidc-top-secret-value",
        auth_oidc_role_mappings={
            "media-curators": RoleMappingRule(role="curator", allowed_media_types=["audiobooks"])
        },
        auth_oidc_allow_local_admin_fallback=True,
        admin_username="breakglass",
        admin_password="emergencyPassword123",
    )

    # Wire mocked HTTP transport onto OIDCAuthProvider for deterministic PKCE exchange
    def mock_idp(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(
                200,
                json={
                    "authorization_endpoint": "https://idp.example.test/authorize",
                    "token_endpoint": "https://idp.example.test/token",
                    "userinfo_endpoint": "https://idp.example.test/userinfo",
                },
            )
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "mock-access-token"})
        if request.url.path.endswith("/userinfo"):
            return httpx.Response(
                200,
                json={
                    "sub": "oidc-sub-42",
                    "preferred_username": "alice",
                    "groups": ["media-curators"],
                },
            )
        return httpx.Response(404)

    provider = app.state.auth_provider
    assert isinstance(provider, OIDCAuthProvider)
    mock_http = httpx.AsyncClient(transport=httpx.MockTransport(mock_idp))
    provider._http_client = mock_http

    try:
        # 1. Initiate OIDC PKCE login
        login_redirect = await client.get("/api/v1/auth/oidc/login", follow_redirects=False)
        assert login_redirect.status_code == 302
        parsed = urlparse(login_redirect.headers["location"])
        qs = parse_qs(parsed.query)
        state = qs["state"][0]
        assert qs["code_challenge_method"] == ["S256"]

        # 2. Complete OIDC callback -> mapped to curator for audiobooks only
        cb = await client.get(
            f"/api/v1/auth/oidc/callback?code=authcode123&state={state}",
            follow_redirects=False,
        )
        assert cb.status_code == 302

        me = (await client.get("/api/v1/auth/me")).json()
        assert me["username"] == "alice"
        assert me["role"] == "curator"
        assert me["allowed_media_types"] == ["audiobooks"]
        assert (await client.post("/api/v1/audiobooks/ping")).status_code == 200
        assert (await client.get("/api/v1/movies/status")).status_code == 403

        # 3. Simulate OIDC outage -> break-glass local admin login still recovers access!
        await client.post("/api/v1/auth/logout")
        bg = await client.post(
            "/api/v1/auth/login",
            json={"username": "breakglass", "password": "emergencyPassword123"},
        )
        assert bg.status_code == 200
        assert bg.json()["role"] == "admin"
        assert (await client.get("/api/v1/movies/status")).status_code == 200
    finally:
        await mock_http.aclose()
