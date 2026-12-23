# Media Harvester Plugin Documentation

Every built-in Media Harvester plugin dogfoods the public, typed, versioned **Plugin SDK** ([`docs/plugin-sdk.md`](../plugin-sdk.md))—providing Pydantic v2 configuration schemas, automatic React UI form generation, encrypted write-only secret storage, circuit-breaker health isolation, and optional Shared Infrastructure Config Sync across multi-instance fleets.

---

## Download Clients (`download_clients`)

| Plugin | Plugin ID | Protocol | Highlights | Documentation |
| :--- | :--- | :--- | :--- | :--- |
| **qBittorrent** | `qbittorrent` | Torrent | WebUI API v2, per-domain categories, tags, seed limits, seeding-safe removal | [Configuration Guide](download-clients/qbittorrent.md) |
| **SABnzbd** | `sabnzbd` | Usenet | Version/category validation, NZB upload, priority mapping, queue + history polling | [Configuration Guide](download-clients/sabnzbd.md) |

---

## Indexers (`indexers`)

| Plugin | Plugin ID | Protocol | Highlights | Documentation |
| :--- | :--- | :--- | :--- | :--- |
| **Torznab** | `torznab` | Torrent | Prowlarr / Jackett / tracker XML API, `?t=caps` discovery, swarm & freeleech stats, quotas | [Configuration Guide](indexers/torznab.md) |
| **Newznab** | `newznab` | Usenet | Usenet XML API, capability discovery, retention & password flags, daily query/grab caps | [Configuration Guide](indexers/newznab.md) |

---

## Metadata Providers (`metadata`)

| Plugin | Plugin ID | Media Domain | Zero-Key? | Documentation |
| :--- | :--- | :--- | :---: | :--- |
| **TMDB (Movies)** | `core.metadata.tmdb` | `movies` | No (v3 key / v4 token) | [Configuration Guide](metadata/tmdb-movies.md) |
| **Audnexus + OpenLibrary** | `builtin.metadata.audnexus` | `audiobooks` | **Yes** | [Configuration Guide](metadata/audnexus.md) |
| **TMDB TV** | `builtin.metadata.tmdb_tv` | `tv` | No (v3 key / v4 token) | [Configuration Guide](metadata/tmdb-tv.md) |
| **TheTVDB v4** | `builtin.metadata.tvdb_v4` | `tv` (incl. Anime) | No (v4 key + opt. PIN) | [Configuration Guide](metadata/tvdb-v4.md) |
| **MusicBrainz** | `musicbrainz` | `music` | **Yes** (mirror-ready) | [Configuration Guide](metadata/musicbrainz.md) |
| **OpenLibrary** | `books.openlibrary` | `books` | **Yes** | [Configuration Guide](metadata/openlibrary.md) |
| **Google Books** | `books.googlebooks` | `books` | **Yes** (opt. key) | [Configuration Guide](metadata/google-books.md) |
| **Hardcover** | `books.hardcover` | `books` | No (Bearer token) | [Configuration Guide](metadata/hardcover.md) |

---

## Notifications & Media Server Refresh (`notifications`)

### Media Server Library Refresh Hooks (Read-Only)

| Plugin | Plugin ID | Target Media | Granularity | Documentation |
| :--- | :--- | :--- | :--- | :--- |
| **Plex Media Server** | `notifications.plex` | Movies, TV, Music | Targeted section/path scan | [Configuration Guide](notifications/plex.md) |
| **Jellyfin / Emby** | `notifications.jellyfin_emby` | Movies, TV, Music | Targeted `/Library/Media/Updated` | [Configuration Guide](notifications/jellyfin-emby.md) |
| **Navidrome** | `notifications.navidrome` | Music | Subsonic `startScan` | [Configuration Guide](notifications/navidrome.md) |
| **Audiobookshelf** | `notifications.audiobookshelf` | Audiobooks, Books | Library scan | [Configuration Guide](notifications/audiobookshelf.md) |
| **Kavita** | `notifications.kavita` | Books, Comics | Targeted folder / library scan | [Configuration Guide](notifications/kavita.md) |
| **Komga** | `notifications.komga` | Books, Manga, Comics | Library scan | [Configuration Guide](notifications/komga.md) |

### Alerting & Automation Hooks

| Plugin | Plugin ID | Transport | Highlights | Documentation |
| :--- | :--- | :--- | :--- | :--- |
| **Generic HTTP Webhook** | `notifications.webhook` | HTTP(S) `POST`/`PUT` | Structured JSON payloads + HMAC-SHA256 signing | [Configuration Guide](notifications/webhook.md) |
| **Discord** | `notifications.discord` | Discord Webhook | Rich color-coded embeds & coalesced burst summaries | [Configuration Guide](notifications/discord.md) |
| **Ntfy** | `notifications.ntfy` | HTTP(S) Push | Self-hosted or public topics, priorities, emoji tags | [Configuration Guide](notifications/ntfy.md) |
| **Gotify** | `notifications.gotify` | HTTP(S) Push | Header-based `X-Gotify-Key` auth, 0–10 priorities | [Configuration Guide](notifications/gotify.md) |
| **SMTP Email** | `notifications.smtp` | SMTP (STARTTLS/SSL) | Actionable failure/health email alerts | [Configuration Guide](notifications/smtp.md) |
| **Telegram** | `notifications.telegram` | Telegram Bot API | Alerts + zero-port-forwarding polling/webhook slash commands & inline buttons | [Configuration Guide](notifications/telegram.md) |
| **WhatsApp** | `notifications.whatsapp` | Meta Cloud API / Bridge | Alerts + slash commands via Cloud API or WAHA / Evolution / Generic Bridge | [Configuration Guide](notifications/whatsapp.md) |
| **IRC** | `notifications.irc` | Direct TCP/TLS IRCv3 | Alerts + persistent TLS/SASL/NickServ bot commands with flood pacing | [Configuration Guide](notifications/irc.md) |
| **Media-Cron Push Trigger** | `notifications.media_cron` | Signed Webhook / Local CLI | Lightweight HMAC-SHA256 wake-up signals for delegated Media-Cron workers | [Configuration Guide](notifications/media-cron.md) |
| **Custom Script** | `notifications.custom_script` | Local Exec (`shell=False`) | Admin-only, boot opt-in (`HARVESTER_ALLOW_CUSTOM_SCRIPTS=true`) | [Configuration Guide](notifications/custom-script.md) |

---

## Task Queue Backends (`task_queues`)

| Plugin | Plugin ID | Backend Name | Highlights | Documentation |
| :--- | :--- | :--- | :--- | :--- |
| **Redis Task Queue** | `task_queues.redis` | `redis` | Instance-namespaced Redis Lists + atomic `SET NX EX` leases for horizontal worker scaling | [Configuration Guide](task-queues/redis.md) |

---

## Writing Custom Plugins

Media Harvester discovers third-party plugins automatically via Python entry points (`media_harvester.plugins`) or local drop-in files in `HARVESTER_PLUGINS_DIR`. See the [Plugin SDK Guide](../plugin-sdk.md) and runnable examples under [`examples/plugins/`](../../examples/plugins/).

---

[← Back to Main README](../../README.md)
