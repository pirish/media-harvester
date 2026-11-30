from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from media_harvester.core.config import InstanceConfig, load_config


@pytest.mark.unit
def test_config_precedence_cli_gt_env_gt_yaml_gt_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_file = tmp_path / "harvester.yaml"
    cfg_file.write_text(
        """
instance_id: from-yaml
instance_name: From YAML
enabled_media_types: [movies, tv]
port: 8100
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("HARVESTER_INSTANCE_ID", "from-env")
    monkeypatch.setenv("HARVESTER_PORT", "8200")

    cfg = load_config(
        config_file=cfg_file,
        cli_overrides={"port": 8300},
    )
    assert cfg.port == 8300  # CLI wins over env and YAML
    assert cfg.instance_id == "from-env"  # Env wins over YAML
    assert cfg.instance_name == "From YAML"  # YAML wins over default
    assert cfg.enabled_media_types_tuple == ("movies", "tv")
    assert cfg.instance_mode == "multi"


@pytest.mark.unit
def test_config_loads_toml_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HARVESTER_ENABLED_MEDIA_TYPES", raising=False)
    cfg_file = tmp_path / "harvester.toml"
    cfg_file.write_text(
        'instance_id = "books-toml"\nenabled_media_types = ["books"]\n',
        encoding="utf-8",
    )
    cfg = load_config(config_file=cfg_file)
    assert cfg.instance_id == "books-toml"
    assert cfg.enabled_media_types_tuple == ("books",)
    assert cfg.instance_mode == "single"


@pytest.mark.unit
def test_config_accepts_csv_env_media_types(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HARVESTER_ENABLED_MEDIA_TYPES", "audiobooks, movies, audiobooks")
    cfg = load_config()
    assert cfg.enabled_media_types_tuple == ("audiobooks", "movies")
    assert cfg.instance_mode == "multi"


@pytest.mark.unit
@pytest.mark.parametrize("bad_value", ["", "   ", [], "podcasts", "movies,comics"])
def test_invalid_or_empty_media_types_fail_fast(bad_value: object) -> None:
    with pytest.raises(ValidationError) as exc_info:
        InstanceConfig(enabled_media_types=bad_value)
    msg = str(exc_info.value)
    assert "movies" in msg and "audiobooks" in msg and "books" in msg


@pytest.mark.unit
def test_invalid_db_schema_identifier_rejected() -> None:
    with pytest.raises(ValidationError):
        InstanceConfig(enabled_media_types=("movies",), db_schema="bad;DROP TABLE")


@pytest.mark.unit
def test_oidc_requires_issuer_and_client_id() -> None:
    with pytest.raises(ValidationError):
        InstanceConfig(enabled_media_types=("movies",), auth_mode="oidc")
