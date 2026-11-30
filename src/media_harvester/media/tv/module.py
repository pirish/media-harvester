from __future__ import annotations

from media_harvester.media._scaffold import FoundationalMediaModule


def create_module() -> FoundationalMediaModule:
    return FoundationalMediaModule(
        media_type="tv",
        display_name="TV Series",
        icon="tv",
        accent_color="#06b6d4",
        accent_name="cyan",
    )
