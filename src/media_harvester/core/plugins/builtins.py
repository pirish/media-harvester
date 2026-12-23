"""Catalog of built-in Media Harvester plugins dogfooding the public plugin API."""

from __future__ import annotations

from typing import Any

from media_harvester.core.downloads.qbittorrent import QBittorrentClientPlugin
from media_harvester.core.downloads.sabnzbd import SabnzbdClientPlugin
from media_harvester.core.indexers.newznab import NewznabIndexerPlugin
from media_harvester.core.indexers.torznab import TorznabIndexerPlugin
from media_harvester.core.notifications.plugins import (
    AudiobookshelfNotificationPlugin,
    CustomScriptNotificationPlugin,
    DiscordNotificationPlugin,
    GotifyNotificationPlugin,
    IrcNotificationPlugin,
    JellyfinEmbyNotificationPlugin,
    KavitaNotificationPlugin,
    KomgaNotificationPlugin,
    MediaCronPushNotificationPlugin,
    NavidromeNotificationPlugin,
    NtfyNotificationPlugin,
    PlexNotificationPlugin,
    SmtpEmailNotificationPlugin,
    TelegramNotificationPlugin,
    WebhookNotificationPlugin,
    WhatsAppNotificationPlugin,
)
from media_harvester.core.plugins.contracts import BasePlugin
from media_harvester.core.tasks.redis_queue import RedisTaskQueuePlugin

BUILTIN_PLUGINS: tuple[type[BasePlugin[Any]], ...] = (
    TorznabIndexerPlugin,
    NewznabIndexerPlugin,
    QBittorrentClientPlugin,
    SabnzbdClientPlugin,
    PlexNotificationPlugin,
    JellyfinEmbyNotificationPlugin,
    NavidromeNotificationPlugin,
    AudiobookshelfNotificationPlugin,
    KavitaNotificationPlugin,
    KomgaNotificationPlugin,
    WebhookNotificationPlugin,
    DiscordNotificationPlugin,
    NtfyNotificationPlugin,
    GotifyNotificationPlugin,
    SmtpEmailNotificationPlugin,
    CustomScriptNotificationPlugin,
    TelegramNotificationPlugin,
    WhatsAppNotificationPlugin,
    IrcNotificationPlugin,
    MediaCronPushNotificationPlugin,
    RedisTaskQueuePlugin,
)

BUILTIN_NOTIFICATION_PLUGIN_IDS: frozenset[str] = frozenset(
    {
        PlexNotificationPlugin.metadata.plugin_id,
        JellyfinEmbyNotificationPlugin.metadata.plugin_id,
        NavidromeNotificationPlugin.metadata.plugin_id,
        AudiobookshelfNotificationPlugin.metadata.plugin_id,
        KavitaNotificationPlugin.metadata.plugin_id,
        KomgaNotificationPlugin.metadata.plugin_id,
        WebhookNotificationPlugin.metadata.plugin_id,
        DiscordNotificationPlugin.metadata.plugin_id,
        NtfyNotificationPlugin.metadata.plugin_id,
        GotifyNotificationPlugin.metadata.plugin_id,
        SmtpEmailNotificationPlugin.metadata.plugin_id,
        CustomScriptNotificationPlugin.metadata.plugin_id,
        TelegramNotificationPlugin.metadata.plugin_id,
        WhatsAppNotificationPlugin.metadata.plugin_id,
        IrcNotificationPlugin.metadata.plugin_id,
        MediaCronPushNotificationPlugin.metadata.plugin_id,
    }
)

BUILTIN_INDEXER_PLUGIN_IDS: frozenset[str] = frozenset(
    {
        TorznabIndexerPlugin.metadata.plugin_id,
        NewznabIndexerPlugin.metadata.plugin_id,
    }
)
