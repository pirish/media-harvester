from __future__ import annotations

import pytest

from media_harvester.core.auth.contracts import AuthorizationService, Principal
from media_harvester.core.plugins.service import PluginAuthorizationHelper


@pytest.mark.unit
def test_plugin_rbac_matrix_admin_curator_readonly() -> None:
    authz = AuthorizationService(
        enabled_media_types=("movies", "audiobooks"),
        rbac_enabled=True,
    )
    rbac = PluginAuthorizationHelper(authz)

    admin = Principal(
        authenticated=True,
        user_id="u-admin",
        username="admin",
        auth_source="local",
        role="admin",
        allowed_media_types=("movies", "audiobooks"),
    )
    curator_movies = Principal(
        authenticated=True,
        user_id="u-cur",
        username="movie-curator",
        auth_source="local",
        role="curator",
        allowed_media_types=("movies",),
    )
    readonly_movies = Principal(
        authenticated=True,
        user_id="u-ro",
        username="movie-viewer",
        auth_source="local",
        role="readonly",
        allowed_media_types=("movies",),
    )

    # Admin can view & mutate global, single-media, and multi-media instances
    assert rbac.can_view_instance(admin, []) is True
    assert rbac.can_mutate_instance(admin, []) is True
    assert rbac.can_mutate_instance(admin, ["movies", "audiobooks"]) is True

    # Curator: read-only on global ([]), mutate own media only, 403 on global/other/multi
    assert rbac.can_view_instance(curator_movies, []) is True
    assert rbac.can_mutate_instance(curator_movies, []) is False
    assert rbac.can_view_instance(curator_movies, ["movies"]) is True
    assert rbac.can_mutate_instance(curator_movies, ["movies"]) is True
    assert rbac.can_view_instance(curator_movies, ["audiobooks"]) is False
    assert rbac.can_mutate_instance(curator_movies, ["audiobooks"]) is False
    assert rbac.can_mutate_instance(curator_movies, ["movies", "audiobooks"]) is False
    assert (
        rbac.can_test_draft(curator_movies, draft_media_types=["movies"], existing_media_types=None)
        is True
    )
    assert (
        rbac.can_test_draft(curator_movies, draft_media_types=[], existing_media_types=None)
        is False
    )

    # Readonly: read-only on global and own media, never mutate or test
    assert rbac.can_view_instance(readonly_movies, []) is True
    assert rbac.can_view_instance(readonly_movies, ["movies"]) is True
    assert rbac.can_view_instance(readonly_movies, ["audiobooks"]) is False
    assert rbac.can_mutate_instance(readonly_movies, ["movies"]) is False
    assert (
        rbac.can_test_draft(
            readonly_movies, draft_media_types=["movies"], existing_media_types=None
        )
        is False
    )
