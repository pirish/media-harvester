"""Unit tests for automated SemVer version tag computation (`scripts/next_version.py`)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType


def _load_next_version_module() -> ModuleType:
    script_path = Path(__file__).resolve().parents[2] / "scripts" / "next_version.py"
    spec = importlib.util.spec_from_file_location("next_version", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_initial_release_uses_pyproject_base_version() -> None:
    mod = _load_next_version_module()
    decision = mod.compute_next_version(
        existing_tags=[],
        head_tags=[],
        commit_messages=["feat(core): initial platform"],
        base_version="0.1.0",
    )
    assert decision.should_release is True
    assert decision.next_tag == "v0.1.0"
    assert decision.next_version == "0.1.0"
    assert decision.bump == "initial"


def test_conventional_commit_patch_minor_major_bumps() -> None:
    mod = _load_next_version_module()

    patch = mod.compute_next_version(
        existing_tags=["v0.1.0", "v0.2.3", "chart-v0.9.0"],
        head_tags=[],
        commit_messages=["fix(movies): resolve rename edge case"],
    )
    assert patch.should_release is True
    assert patch.previous_tag == "v0.2.3"
    assert patch.next_tag == "v0.2.4"
    assert patch.bump == "patch"

    minor = mod.compute_next_version(
        existing_tags=["v0.2.3"],
        head_tags=[],
        commit_messages=["chore: tidy", "feat(notifications): add plex hook"],
    )
    assert minor.next_tag == "v0.3.0"
    assert minor.bump == "minor"

    major_bang = mod.compute_next_version(
        existing_tags=["v0.3.0"],
        head_tags=[],
        commit_messages=["feat(api)!: change v2 response envelope"],
    )
    assert major_bang.next_tag == "v1.0.0"
    assert major_bang.bump == "major"

    major_footer = mod.compute_next_version(
        existing_tags=["v1.2.4"],
        head_tags=[],
        commit_messages=["refactor(db): drop legacy col\n\nBREAKING CHANGE: removed column"],
    )
    assert major_footer.next_tag == "v2.0.0"
    assert major_footer.bump == "major"


def test_skips_when_head_already_tagged_or_skip_release_marker() -> None:
    mod = _load_next_version_module()

    already_tagged = mod.compute_next_version(
        existing_tags=["v0.4.0"],
        head_tags=["v0.4.0"],
        commit_messages=["feat: something"],
    )
    assert already_tagged.should_release is False
    assert already_tagged.next_tag == "v0.4.0"

    skipped = mod.compute_next_version(
        existing_tags=["v0.4.0"],
        head_tags=[],
        commit_messages=["docs: update typo [skip release]"],
    )
    assert skipped.should_release is False

    # Manual forced bump overrides [skip release]
    forced = mod.compute_next_version(
        existing_tags=["v0.4.0"],
        head_tags=[],
        commit_messages=["docs: update typo [skip release]"],
        forced_bump="minor",
    )
    assert forced.should_release is True
    assert forced.next_tag == "v0.5.0"


def test_apply_version_to_repo_updates_chart_and_python_files(tmp_path: Path) -> None:
    mod = _load_next_version_module()

    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "media-harvester"\nversion = "0.1.0"\n',
        encoding="utf-8",
    )
    init_file = tmp_path / "src" / "media_harvester" / "__init__.py"
    init_file.parent.mkdir(parents=True)
    init_file.write_text(
        'from __future__ import annotations\n\n__version__ = "0.1.0"\n',
        encoding="utf-8",
    )

    chart_file = tmp_path / "charts" / "media-harvester" / "Chart.yaml"
    chart_file.parent.mkdir(parents=True)
    chart_file.write_text(
        'apiVersion: v2\nname: media-harvester\nversion: 0.1.0\nappVersion: "0.1.0"\n',
        encoding="utf-8",
    )

    uv_lock_file = tmp_path / "uv.lock"
    uv_lock_file.write_text(
        '[[package]]\nname = "media-harvester"\nversion = "0.1.0"\nsource = { editable = "." }\n',
        encoding="utf-8",
    )

    updated = mod.apply_version_to_repo("v0.2.2", repo_root=tmp_path)
    assert len(updated) == 4
    assert 'version = "0.2.2"' in (tmp_path / "pyproject.toml").read_text(encoding="utf-8")
    assert '__version__ = "0.2.2"' in init_file.read_text(encoding="utf-8")
    chart_text = chart_file.read_text(encoding="utf-8")
    assert "version: 0.2.2\n" in chart_text
    assert 'appVersion: "0.2.2"\n' in chart_text
    assert 'version = "0.2.2"' in uv_lock_file.read_text(encoding="utf-8")

    # Idempotent when already at target version
    assert mod.apply_version_to_repo("0.2.2", repo_root=tmp_path) == []
