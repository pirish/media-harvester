# IRC Notification & Interactive Bot Plugin

> **Plugin ID**: `notifications.irc` · **Category**: `notifications` · **API Version**: `1`

The built-in **IRC** plugin connects directly over async TCP/TLS (zero external bridge required, zero open inbound ports) to public networks (Libera.Chat, OFTC) or private homelab IRC servers/bouncers (Ergo, InspIRCd, ZNC). It supports outbound lifecycle notifications (`PRIVMSG` or `NOTICE`) AND optional persistent bot sessions responding to interactive commands (`!status`, `!search Dune`, `!add 1`, `HarvesterBot: queue`, or raw `/queue`) with automatic line-rate flood pacing and UTF-8 400-byte line splitting.

---

## Capabilities & Routing Defaults

| Property | Value |
| :--- | :--- |
| Transport | Direct async TCP/TLS (`use_tls=true`, port `6697` default; zero inbound ports) |
| Authentication | Server `PASS`, IRCv3 **SASL PLAIN** (`CAP REQ :sasl account-tag message-tags`), and/or **NickServ `IDENTIFY`** |
| Interactive Commands | **Yes** (opt-in persistent worker-leased bot via `enable_commands=true`) |
| Command Triggers | Configurable prefix (default `!`), bot-nick addressing (`<nick>: <cmd>`), and raw `/` |
| Sender Verification | Verified IRC accounts (`account:<name>`), `nick!user@host` glob hostmasks, and opt-in private-network bare nick |
| Default Triggers | `on_import`, `on_upgrade`, `on_download_failed`, `on_manual_interaction_required`, `on_health_issue`, `on_health_restored` |
| Default Debounce | `5.0` seconds |

---

## Configuration Reference

### Plugin Settings (`settings`)

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `server_host` | IRC Server Host | `string` | **Required** | 1–255 chars (no CR/LF) | No | Hostname or IP of the IRC server (e.g., `irc.libera.chat`). |
| `server_port` | IRC Server Port | `integer` | `6697` | `1`–`65535` | No | Server port (`6697` for TLS, `6667` for plaintext). |
| `use_tls` | Use TLS | `boolean` | `true` | — | No | Connect over TLS (strongly recommended). |
| `verify_ssl` | Verify TLS Certificate | `boolean` | `true` | — | No | Verify server TLS certificate when `use_tls=true`. |
| `nickname` | Bot Nickname | `string` | `"MediaHarvester"` | 1–64 chars | No | Primary IRC nickname (auto-falls back to `<nick>_1` on `433` collision). |
| `username` | IRC Username (Ident) | `string` | `"harvester"` | 1–64 chars | No | IRC `USER` ident username. |
| `realname` | IRC Realname (GECOS) | `string` | `"Media Harvester Bot"` | 1–128 chars | No | IRC `USER` realname field. |
| `server_password` | Server Password (Optional PASS) | `string \| null` (`SecretStr`) | `null` | Write-only | **Yes** | Optional server `PASS` secret (e.g., for private IRC servers or ZNC bouncers). |
| `auth_method` | Authentication Method | `enum` | `"none"` | `none`, `sasl_plain`, `nickserv` | No | Account authentication protocol. |
| `sasl_username` | SASL Account Username | `string` | `""` | Required when `auth_method="sasl_plain"` | No | SASL PLAIN account name. |
| `sasl_password` | SASL Password | `string \| null` (`SecretStr`) | `null` | Required when `auth_method="sasl_plain"` | **Yes** | Write-only SASL PLAIN password. Encrypted at rest and never logged. |
| `nickserv_password` | NickServ Password | `string \| null` (`SecretStr`) | `null` | Required when `auth_method="nickserv"` | **Yes** | Write-only password sent via `PRIVMSG NickServ :IDENTIFY <pw>`. |
| `default_target` | Default Notification Target | `string` | **Required** | 1–128 chars | No | Default channel (`#homelab-media`) or nick for outbound alerts. |
| `channels` | Auto-Join Channels (Optional) | `list[string]` | `[]` | `#chan` or `#chan:key` | No | Additional channels joined on connect (supports optional channel keys). |
| `use_notice_for_notifications` | Use NOTICE for Notifications | `boolean` | `false` | — | No | Send outbound alerts using IRC `NOTICE` instead of `PRIVMSG`. |
| `enable_commands` | Enable Interactive Bot Commands (Opt-In) | `boolean` | `false` | — | No | Runs a persistent lease-guarded IRC bot listening for authorized commands. |
| `command_prefix` | Command Prefix | `string` | `"!"` | 1–4 chars | No | Prefix for channel/DM commands (`!status`, `!search`). |
| `allow_nick_only_auth` | Allow Bare Nick Auth (Private Networks Only) | `boolean` | `false` | — | No | Explicit opt-in allowing bare nick allowlist entries on trusted LAN/ZNC networks without SASL/NickServ accounts. |
| `auto_search_on_add` | Auto-Search on `!add` | `boolean` | `true` | — | No | Immediately queues a background search when adding media via IRC. |
| `flood_delay_seconds` | Outbound Flood Pacing (Seconds) | `number` | `0.7` | `0.0`–`5.0` | No | Pacing delay between burst lines to prevent `Excess Flood` disconnects. |
| `include_instance_name` | Include Instance Name | `boolean` | `true` | — | No | Prefixes alerts and replies with `[<instance_name>]`. |

---

## Setup Examples

### 1. Shared Infrastructure Config Sync (`shared-infra.yaml`)

```yaml
version: 1
on_missing: disable

notifications:
  - sync_id: irc-ops
    plugin_id: notifications.irc
    display_name: "Libera IRC Bot"
    triggers: ["on_import", "on_upgrade", "on_download_failed", "on_health_issue"]
    settings:
      server_host: "irc.libera.chat"
      server_port: 6697
      use_tls: true
      nickname: "HarvesterBot"
      auth_method: "sasl_plain"
      sasl_username: "${IRC_SASL_USER}"
      sasl_password: "file:///run/secrets/irc_sasl_password"
      default_target: "#homelab-media"
      channels: ["#homelab-media"]
      enable_commands: true
      command_prefix: "!"
```

### 2. Authorizing IRC Senders (`POST /api/v1/chatops/senders`)

Use `account:<name>` (verified via IRCv3 `account-tag` / SASL) or a `nick!user@host` glob mask:

```bash
curl -X POST http://localhost:8989/api/v1/chatops/senders \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_ADMIN_API_KEY" \
  -d '{
    "instance_id": "<irc-target-instance-id>",
    "external_user_id": "account:alice",
    "allowed_chat_id": "#homelab-media",
    "display_label": "Alice (Libera SASL)",
    "role": "admin"
  }'
```

---

## Operational Notes & Troubleshooting

- **Silent Unlisted-Sender Policy & Scoped Commands**: Ordinary channel chatter is ignored, and commands from unallowlisted senders are silently dropped across both channels and private messages (zero outbound reply, recorded in the audit log); allowlisted users lacking a required role or domain permission receive a clear `"Permission denied"` reply. Search selections require explicit `!add <number>` within 10 minutes (domain-natural monitoring granularity), and admin `!retry` lists retryable failures with short IDs before running `!retry queue <id|all>` or `!retry notifications <id|all>`.
- **CRLF Injection Hardening**: All outbound IRC lines strip `\r`, `\n`, and `\x00` bytes and split cleanly at `<= 400` UTF-8 bytes so crafted release titles can never inject raw IRC commands or get truncated mid-character.
- **Persistent Connection Reuse**: When `enable_commands=true`, outbound notifications reuse the bot's active TLS connection automatically instead of reconnecting per alert.
- **Multi-Worker Scale-Out**: Like Telegram polling, `IrcBotService` acquires a distributed SQL lease in `chat_poller_states` so multiple worker replicas never open duplicate bot connections with nick collisions.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
