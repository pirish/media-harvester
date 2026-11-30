from __future__ import annotations

from media_harvester.media._scaffold import FoundationalMediaModule


def create_module() -> FoundationalMediaModule:
    return FoundationalMediaModule(
        media_type="music",
        display_name="Music",
        icon="music",
        accent_color="#10b981",
        accent_name="emerald",
    )
