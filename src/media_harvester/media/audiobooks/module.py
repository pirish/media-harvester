from __future__ import annotations

from media_harvester.media._scaffold import FoundationalMediaModule


def create_module() -> FoundationalMediaModule:
    return FoundationalMediaModule(
        media_type="audiobooks",
        display_name="Audiobooks",
        icon="headphones",
        accent_color="#8b5cf6",
        accent_name="violet",
    )
