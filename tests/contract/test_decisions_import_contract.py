"""Contract tests for MediaParser/ImportStrategy hooks & OpenAPI 3.1 parity (T033)."""

from __future__ import annotations

from pathlib import Path

import yaml

from media_harvester.core.app import create_app
from media_harvester.core.config import VALID_MEDIA_TYPES, InstanceConfig
from media_harvester.core.decisions.parser import BaselineMediaParser, MediaParser
from media_harvester.core.importing.strategy import BaselineImportStrategy, ImportStrategy

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_baseline_parser_and_import_strategy_satisfy_protocols() -> None:
    for mt in VALID_MEDIA_TYPES:
        parser = BaselineMediaParser(mt)
        strategy = BaselineImportStrategy(mt)
        assert isinstance(parser, MediaParser)
        assert isinstance(strategy, ImportStrategy)

        parsed = parser.parse_release("Sample.Title.2024.1080p.BluRay.FLAC.EPUB-GRP")
        assert parsed.media_type == mt
        tokens = strategy.build_naming_tokens(parsed=parsed, title="Sample Title", year=2024)
        assert tokens["Title"] == "Sample Title"
        assert tokens["Year"] == 2024


def test_openapi_decisions_import_parity_and_disabled_domain_exclusion(tmp_path: Path) -> None:
    contract_path = (
        REPO_ROOT
        / "specs"
        / "005-decision-engine-import-pipeline"
        / "contracts"
        / "openapi-decisions-import.yaml"
    )
    spec = yaml.safe_load(contract_path.read_text(encoding="utf-8"))
    assert spec["openapi"] == "3.1.0"

    data_dir = tmp_path / "openapi-005"
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg = InstanceConfig(
        instance_id="openapi-005",
        enabled_media_types=("movies", "audiobooks"),
        data_dir=data_dir,
        database_url=f"sqlite+aiosqlite:///{data_dir / 'harvester.db'}",
        secret_key="openapi-005-secret",
        auth_mode="none",
        plugins_local_enabled=False,
    )
    app = create_app(cfg)
    live_paths = app.openapi()["paths"]

    for raw_path, operations in spec["paths"].items():
        concrete = raw_path.replace("{media_type}", "movies")
        assert concrete in live_paths, f"Missing live OpenAPI path: {concrete}"
        for method in operations:
            if method.lower() in {"get", "post", "put", "patch", "delete"}:
                assert method.lower() in live_paths[concrete], (
                    f"Missing {method.upper()} on {concrete}"
                )

    # Disabled media domains MUST NOT appear in OpenAPI schema (Principle III)
    for disabled in ("tv", "music", "books"):
        assert f"/api/v1/{disabled}/quality-profiles" not in live_paths
        assert f"/api/v1/{disabled}/decisions/evaluate" not in live_paths
        assert f"/api/v1/{disabled}/naming" not in live_paths
        assert f"/api/v1/{disabled}/import-settings" not in live_paths
        assert f"/api/v1/{disabled}/manual-import" not in live_paths
        assert f"/api/v1/{disabled}/library/rename" not in live_paths
        assert f"/api/v1/{disabled}/history" not in live_paths
