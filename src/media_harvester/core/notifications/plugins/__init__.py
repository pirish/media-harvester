"""Built-in Media Harvester notification and media server refresh hook plugins."""

from __future__ import annotations

from media_harvester.core.notifications.plugins.media_servers import (
    AudiobookshelfNotificationPlugin,
    JellyfinEmbyNotificationPlugin,
    KavitaNotificationPlugin,
    KomgaNotificationPlugin,
    NavidromeNotificationPlugin,
    PlexNotificationPlugin,
)
from media_harvester.core.notifications.plugins.messaging import (
    CustomScriptNotificationPlugin,
    DiscordNotificationPlugin,
    GotifyNotificationPlugin,
    NtfyNotificationPlugin,
    SmtpEmailNotificationPlugin,
    WebhookNotificationPlugin,
)

__all__ = [
    "AudiobookshelfNotificationPlugin",
    "CustomScriptNotificationPlugin",
    "DiscordNotificationPlugin",
    "GotifyNotificationPlugin",
    "JellyfinEmbyNotificationPlugin",
    "KavitaNotificationPlugin",
    "KomgaNotificationPlugin",
    "NavidromeNotificationPlugin",
    "NtfyNotificationPlugin",
    "PlexNotificationPlugin",
    "SmtpEmailNotificationPlugin",
    "WebhookNotificationPlugin",
]
