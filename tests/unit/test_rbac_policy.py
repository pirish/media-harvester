from __future__ import annotations

import pytest

from media_harvester.core.auth.contracts import (
    AuthorizationService,
    ForbiddenError,
    Principal,
    UnauthorizedError,
)


@pytest.mark.unit
def test_admin_has_full_access_to_enabled_domains_and_core() -> None:
    authz = AuthorizationService(
        enabled_media_types=("movies", "audiobooks"),
        rbac_enabled=True,
    )
    admin = Principal(
        authenticated=True,
        user_id="u1",
        username="root",
        auth_source="local",
        role="admin",
        allowed_media_types=("movies", "audiobooks"),
    )
    assert authz.can_access_admin(admin) is True
    assert authz.can_access_settings(admin, "core", write=True) is True
    assert authz.can_access_media(admin, "movies", write=True) is True
    assert authz.can_access_media(admin, "audiobooks", write=True) is True
    assert authz.can_access_media(admin, "tv", write=False) is False  # disabled


@pytest.mark.unit
def test_curator_can_manage_allowed_media_and_settings_but_not_core_or_other_media() -> None:
    authz = AuthorizationService(
        enabled_media_types=("movies", "audiobooks"),
        rbac_enabled=True,
    )
    curator = Principal(
        authenticated=True,
        user_id="u2",
        username="movie-curator",
        auth_source="local",
        role="curator",
        allowed_media_types=("movies",),
    )
    assert authz.can_access_admin(curator) is False
    assert authz.can_access_media(curator, "movies", write=True) is True
    assert authz.can_access_settings(curator, "media:movies", write=True) is True
    assert authz.can_access_media(curator, "audiobooks", write=False) is False
    assert authz.can_access_settings(curator, "media:audiobooks", write=False) is False
    assert authz.can_access_settings(curator, "core", write=False) is False
    assert authz.can_view_event(curator, "movies") is True
    assert authz.can_view_event(curator, "audiobooks") is False

    with pytest.raises(ForbiddenError):
        authz.require_admin(curator)
    with pytest.raises(ForbiddenError):
        authz.require_settings(curator, "core", write=True)


@pytest.mark.unit
def test_readonly_can_only_read_allowed_media_and_never_write() -> None:
    authz = AuthorizationService(
        enabled_media_types=("movies", "audiobooks"),
        rbac_enabled=True,
    )
    viewer = Principal(
        authenticated=True,
        user_id="u3",
        username="viewer",
        auth_source="local",
        role="readonly",
        allowed_media_types=("movies",),
    )
    assert authz.can_access_media(viewer, "movies", write=False) is True
    assert authz.can_access_media(viewer, "movies", write=True) is False
    assert authz.can_access_settings(viewer, "media:movies", write=False) is True
    assert authz.can_access_settings(viewer, "media:movies", write=True) is False
    assert authz.can_access_media(viewer, "audiobooks", write=False) is False


@pytest.mark.unit
def test_unauthenticated_and_zero_permitted_media_principals() -> None:
    authz = AuthorizationService(enabled_media_types=("audiobooks",), rbac_enabled=True)
    anon = Principal(authenticated=False)
    with pytest.raises(UnauthorizedError):
        authz.require_media(anon, "audiobooks")

    orphan = Principal(
        authenticated=True,
        user_id="u4",
        username="movies-only-user",
        auth_source="local",
        role="curator",
        allowed_media_types=("movies",),
    )
    assert authz.effective_media_types(orphan) == ()
    assert authz.can_access_media(orphan, "audiobooks", write=False) is False
