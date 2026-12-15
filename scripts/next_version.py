#!/usr/bin/env python3
"""Compute the next semantic version tag from existing git tags and Conventional Commits.

Rules:
- If no `vMAJOR.MINOR.PATCH` tag exists yet, returns `v<pyproject.toml version>` (e.g., `v0.1.0`).
- Otherwise inspects commit messages since the latest `v*` tag:
  - Major bump if any commit has `BREAKING CHANGE:` / `BREAKING-CHANGE:` or `<type>(... )!:`
  - Minor bump if any commit starts with `feat:` or `feat(...):`
  - Patch bump otherwise (ensures every push/merge to `main` gets a unique version tag)
- Skips release (`should_release=false`) if HEAD already has a `v*` tag or commit message
  contains `[skip release]` / `[release skip]`.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

_SEMVER_TAG_RE = re.compile(
    r"^v(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)$"
)
_BREAKING_HEADER_RE = re.compile(r"^[a-z]+(\([^)]+\))?!:")
_FEAT_HEADER_RE = re.compile(r"^feat(\([^)]+\))?:")
_SKIP_RELEASE_RE = re.compile(r"\[(skip release|release skip)\]", re.IGNORECASE)
_PYPROJECT_VERSION_RE = re.compile(r'(?m)^version\s*=\s*"(?P<ver>[^"]+)"')
_INIT_VERSION_RE = re.compile(r'(?m)^__version__\s*=\s*"[^"]+"')
_CHART_VERSION_RE = re.compile(r"(?m)^version:\s*.*$")
_CHART_APP_VERSION_RE = re.compile(r"(?m)^appVersion:\s*.*$")
_UV_LOCK_PKG_VERSION_RE = re.compile(
    r'(?m)(^\[\[package\]\]\nname = "media-harvester"\nversion = ")[^"]+(")'
)


def apply_version_to_repo(version: str, repo_root: Path = Path(".")) -> list[Path]:
    """Update version fields in pyproject.toml, __init__.py, and Helm Chart.yaml."""
    clean_ver = version.lstrip("v").strip()
    updated: list[Path] = []

    pyproject_path = repo_root / "pyproject.toml"
    if pyproject_path.exists():
        txt = pyproject_path.read_text(encoding="utf-8")
        new_txt = _PYPROJECT_VERSION_RE.sub(f'version = "{clean_ver}"', txt, count=1)
        if new_txt != txt:
            pyproject_path.write_text(new_txt, encoding="utf-8")
            updated.append(pyproject_path)

    init_path = repo_root / "src" / "media_harvester" / "__init__.py"
    if init_path.exists():
        txt = init_path.read_text(encoding="utf-8")
        new_txt = _INIT_VERSION_RE.sub(f'__version__ = "{clean_ver}"', txt, count=1)
        if new_txt != txt:
            init_path.write_text(new_txt, encoding="utf-8")
            updated.append(init_path)

    chart_path = repo_root / "charts" / "media-harvester" / "Chart.yaml"
    if chart_path.exists():
        txt = chart_path.read_text(encoding="utf-8")
        new_txt = _CHART_VERSION_RE.sub(f"version: {clean_ver}", txt, count=1)
        new_txt = _CHART_APP_VERSION_RE.sub(f'appVersion: "{clean_ver}"', new_txt, count=1)
        if new_txt != txt:
            chart_path.write_text(new_txt, encoding="utf-8")
            updated.append(chart_path)

    uv_lock_path = repo_root / "uv.lock"
    if uv_lock_path.exists():
        txt = uv_lock_path.read_text(encoding="utf-8")
        new_txt = _UV_LOCK_PKG_VERSION_RE.sub(rf"\g<1>{clean_ver}\g<2>", txt, count=1)
        if new_txt != txt:
            uv_lock_path.write_text(new_txt, encoding="utf-8")
            updated.append(uv_lock_path)

    return updated


@dataclass(frozen=True, slots=True)
class VersionDecision:
    should_release: bool
    reason: str
    previous_tag: str | None
    next_version: str
    next_tag: str
    bump: str


def parse_semver_tag(tag: str) -> tuple[int, int, int] | None:
    m = _SEMVER_TAG_RE.match(tag.strip())
    if not m:
        return None
    return (int(m.group("major")), int(m.group("minor")), int(m.group("patch")))


def read_pyproject_version(pyproject_path: Path) -> str:
    text = pyproject_path.read_text(encoding="utf-8")
    m = _PYPROJECT_VERSION_RE.search(text)
    if not m:
        return "0.1.0"
    return m.group("ver").strip()


def detect_bump_level(commit_messages: list[str], forced_bump: str = "auto") -> str:
    if forced_bump in ("major", "minor", "patch"):
        return forced_bump
    bump = "patch"
    for msg in commit_messages:
        lines = [line.strip() for line in msg.splitlines() if line.strip()]
        if not lines:
            continue
        header = lines[0]
        if (
            _BREAKING_HEADER_RE.match(header)
            or "BREAKING CHANGE:" in msg
            or "BREAKING-CHANGE:" in msg
        ):
            return "major"
        if _FEAT_HEADER_RE.match(header):
            bump = "minor"
    return bump


def compute_next_version(
    *,
    existing_tags: list[str],
    head_tags: list[str],
    commit_messages: list[str],
    base_version: str = "0.1.0",
    forced_bump: str = "auto",
) -> VersionDecision:
    # 1. Skip if HEAD is already tagged with a semver tag
    for t in head_tags:
        parsed = parse_semver_tag(t)
        if parsed is not None:
            ver = f"{parsed[0]}.{parsed[1]}.{parsed[2]}"
            return VersionDecision(
                should_release=False,
                reason=f"HEAD is already tagged with {t}",
                previous_tag=t,
                next_version=ver,
                next_tag=t,
                bump="none",
            )

    # 2. Skip if latest commit explicitly opts out with [skip release]
    if forced_bump == "auto" and commit_messages and _SKIP_RELEASE_RE.search(commit_messages[0]):
        latest_existing = _latest_semver_tag(existing_tags)
        ver = latest_existing[1:].strip() if latest_existing else base_version
        return VersionDecision(
            should_release=False,
            reason="Commit message contains [skip release]",
            previous_tag=latest_existing,
            next_version=ver,
            next_tag=f"v{ver}",
            bump="none",
        )

    # 3. First release ever -> use base_version from pyproject.toml
    latest_tag = _latest_semver_tag(existing_tags)
    if latest_tag is None:
        clean_base = base_version.lstrip("v").strip()
        if parse_semver_tag(f"v{clean_base}") is None:
            clean_base = "0.1.0"
        return VersionDecision(
            should_release=True,
            reason=f"Initial release from pyproject.toml version {clean_base}",
            previous_tag=None,
            next_version=clean_base,
            next_tag=f"v{clean_base}",
            bump="initial",
        )

    parsed_latest = parse_semver_tag(latest_tag)
    assert parsed_latest is not None
    major, minor, patch = parsed_latest
    bump = detect_bump_level(commit_messages, forced_bump=forced_bump)

    if bump == "major":
        major, minor, patch = major + 1, 0, 0
    elif bump == "minor":
        minor, patch = minor + 1, 0
    else:
        patch += 1

    next_ver = f"{major}.{minor}.{patch}"
    return VersionDecision(
        should_release=True,
        reason=f"Computed {bump} bump from {latest_tag} -> v{next_ver}",
        previous_tag=latest_tag,
        next_version=next_ver,
        next_tag=f"v{next_ver}",
        bump=bump,
    )


def _latest_semver_tag(tags: list[str]) -> str | None:
    best: tuple[tuple[int, int, int], str] | None = None
    for tag in tags:
        parsed = parse_semver_tag(tag)
        if parsed is None:
            continue
        if best is None or parsed > best[0]:
            best = (parsed, tag.strip())
    return best[1] if best is not None else None


def _run_git(*args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _collect_git_state() -> tuple[list[str], list[str], list[str]]:
    raw_tags = _run_git("tag", "--list")
    existing_tags = [t.strip() for t in raw_tags.splitlines() if t.strip()]

    raw_head_tags = _run_git("tag", "--points-at", "HEAD")
    head_tags = [t.strip() for t in raw_head_tags.splitlines() if t.strip()]

    latest_tag = _latest_semver_tag(existing_tags)
    rev_range = f"{latest_tag}..HEAD" if latest_tag else "HEAD"
    raw_log = _run_git("log", rev_range, "--format=%B%x1e")
    commit_messages = [chunk.strip() for chunk in raw_log.split("\x1e") if chunk.strip()]
    return existing_tags, head_tags, commit_messages


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compute next SemVer release tag.")
    parser.add_argument(
        "--bump",
        choices=["auto", "patch", "minor", "major"],
        default="auto",
        help="Version bump strategy (default: auto via Conventional Commits).",
    )
    parser.add_argument(
        "--pyproject",
        type=Path,
        default=Path("pyproject.toml"),
        help="Path to pyproject.toml for initial version fallback.",
    )
    parser.add_argument(
        "--github-output",
        type=Path,
        default=None,
        help="Optional GITHUB_OUTPUT file path to write key=value outputs.",
    )
    parser.add_argument(
        "--apply-version",
        type=str,
        default=None,
        help="Update pyproject.toml, __init__.py, and Helm Chart.yaml to this version and exit.",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path("."),
        help="Repository root directory (used with --apply-version).",
    )
    args = parser.parse_args(argv)

    if args.apply_version is not None:
        changed = apply_version_to_repo(args.apply_version, repo_root=args.repo_root)
        for path in changed:
            print(f"updated {path}")
        return 0

    existing_tags, head_tags, commit_messages = _collect_git_state()
    base_version = (
        read_pyproject_version(args.pyproject) if args.pyproject.exists() else "0.1.0"
    )
    decision = compute_next_version(
        existing_tags=existing_tags,
        head_tags=head_tags,
        commit_messages=commit_messages,
        base_version=base_version,
        forced_bump=args.bump,
    )

    lines = [
        f"should_release={'true' if decision.should_release else 'false'}",
        f"tag={decision.next_tag}",
        f"version={decision.next_version}",
        f"previous_tag={decision.previous_tag or ''}",
        f"bump={decision.bump}",
        f"reason={decision.reason}",
    ]
    for line in lines:
        print(line)

    if args.github_output is not None:
        with args.github_output.open("a", encoding="utf-8") as fh:
            for line in lines:
                fh.write(line + "\n")

    return 0


if __name__ == "__main__":
    sys.exit(main())
