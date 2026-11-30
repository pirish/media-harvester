from __future__ import annotations

from media_harvester.media._scaffold import FoundationalMediaModule


def create_module() -> FoundationalMediaModule:
    return FoundationalMediaModule(
        media_type="books",
        display_name="Books",
        icon="book-open",
        accent_color="#ea580c",
        accent_name="terracotta",
    )
