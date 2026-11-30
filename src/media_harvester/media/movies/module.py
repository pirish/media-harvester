from __future__ import annotations

from media_harvester.media._scaffold import FoundationalMediaModule


def create_module() -> FoundationalMediaModule:
    return FoundationalMediaModule(
        media_type="movies",
        display_name="Movies",
        icon="film",
        accent_color="#f59e0b",
        accent_name="amber",
    )
