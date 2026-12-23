# Feature Specification: Telegram, WhatsApp & IRC Interactive Notification Plugins

**Feature Branch**: `013-telegram-whatsapp-chatops`

**Created**: 2026-12-17

**Status**: Draft

**Input**: User description: "*Problem*: Interacting with media-harvester can be cumbersome off network. *Solution*: Create plugins for telegram and Whatsapp. Platforms should be used for notifications and also support slash commands for common tasks."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Receive Off-Network Lifecycle Notifications on Telegram, WhatsApp, and IRC (Priority: P1)

As a homelab operator away from my home network, I want to configure Telegram, WhatsApp, and IRC plugins to receive timely, clearly formatted notifications whenever media is grabbed, imported, upgraded, fails to download, requires manual intervention, or experiences a system health issue, so I stay informed without opening the web interface or connecting to a VPN.

**Why this priority**: Outbound alerting over everyday mobile and self-hosted chat mediums immediately solves passive off-network awareness and builds directly on Media Harvester's existing notification routing, burst coalescing, retry, and secret-protection capabilities.

**Independent Test**: Can be fully tested by configuring Telegram, WhatsApp, and IRC plugin instances, running connectivity tests, triggering import, failure, and health lifecycle events across enabled media domains, and verifying formatted, coalesced messages arrive on each platform with zero exposed credentials.

**Acceptance Scenarios**:

1. **Given** an administrator configures a Telegram notification plugin with valid bot credentials and a target chat identifier, **When** they trigger a connectivity test, **Then** a confirmation test message is delivered to the configured Telegram chat and the system reports a successful connection check.
2. **Given** an administrator configures a WhatsApp notification plugin with valid provider credentials and recipient number/chat, **When** they trigger a connectivity test, **Then** a confirmation test message is delivered to the configured WhatsApp recipient and the system reports a successful connection check.
3. **Given** an administrator configures an IRC notification plugin with valid server, channel/nick target, and optional authentication credentials, **When** they trigger a connectivity test, **Then** a confirmation test notice/message is delivered to the configured IRC channel or user and the system reports a successful connection check.
4. **Given** an instance with Telegram, WhatsApp, and/or IRC targets subscribed to import, upgrade, failure, and health triggers, **When** a multi-file media import (such as a full TV season or music album) completes within the burst window, **Then** each subscribed target delivers a single coalesced summary message containing the media domain, item title, quality summary, and item count rather than flooding the chat.
5. **Given** a Telegram, WhatsApp, or IRC server/provider is temporarily unreachable, **When** a notification event fires, **Then** the failed delivery is recorded in the delivery audit log with redacted error details and automatically retried according to the retry policy without blocking media automation.
6. **Given** a multi-instance fleet using shared declarative configuration sync, **When** Telegram, WhatsApp, or IRC notification targets are defined in the shared manifest with secret references, **Then** each instance reconciles the target while honoring enabled media-type scoping and masking all credentials.

---

### User Story 2 - Execute Off-Network Monitoring & Library Commands via Telegram Slash Commands (Priority: P1)

As a user away from my home network, I want to send slash commands (such as checking system status, viewing active downloads, checking upcoming releases, searching for media, and adding wanted items) directly to my Telegram bot and receive concise, actionable replies—without needing to open inbound firewall ports or expose the Media Harvester web UI to the public internet.

**Why this priority**: Telegram bots natively support outbound-initiated message retrieval (working cleanly behind NAT/home firewalls with zero port forwarding) and structured slash-command menus, making Telegram the primary zero-exposure off-network control channel.

**Independent Test**: Can be fully tested by enabling interactive slash commands on a Telegram plugin instance with an authorized sender, sending supported slash commands (status, queue, health, wanted, search, add, help) from both an authorized chat and an unauthorized chat, and verifying accurate domain-scoped responses for authorized users and silent/safe rejection for unauthorized senders.

**Acceptance Scenarios**:

1. **Given** a Telegram plugin configured with interactive commands enabled and an authorized sender allowlist, **When** an authorized user sends `/help`, **Then** the bot replies with the list of available slash commands filtered to only the media domains enabled on that instance.
2. **Given** an authorized user on Telegram, **When** they send `/status`, `/health`, or `/queue`, **Then** the bot replies within seconds with a concise summary of instance health, active download progress/ETAs, or pending manual-import alerts.
3. **Given** an instance with only Movies and Music enabled, **When** an authorized user runs a search command for a movie or music artist and confirms adding an item, **Then** Media Harvester searches the configured metadata provider, lets the user pick the matching result, adds and monitors it in the appropriate domain library using default profile/root-folder settings, queues an immediate background indexer search (unless auto-search is opted out), and confirms the action in chat.
4. **Given** an instance where Books is disabled, **When** an authorized user attempts to run a Books search or add command, **Then** the bot rejects the command cleanly, stating that the Books domain is not enabled on this instance, without exposing or invoking any disabled-domain capability.
5. **Given** an unauthorized Telegram user or group chat not on the allowlist, **When** they send any slash command to the bot, **Then** the command is silently ignored with zero outbound reply and zero library or system data disclosed, and the rejected attempt is recorded in the audit log.

---

### User Story 3 - Execute Off-Network Tasks via WhatsApp Slash Commands (Priority: P2)

As a user who primarily communicates on WhatsApp, I want to send the same common slash commands (`/help`, `/status`, `/health`, `/queue`, `/wanted`, `/calendar`, `/search`, `/add`) in a WhatsApp chat and receive consistent, readable replies so I can manage my media library off-network from WhatsApp with parity to Telegram.

**Why this priority**: Delivering shared command semantics across both Telegram and WhatsApp ensures users get a consistent experience regardless of preferred messaging platform while keeping WhatsApp-specific transport details isolated inside its plugin.

**Independent Test**: Can be fully tested by configuring the WhatsApp plugin with interactive commands enabled and an authorized sender phone number, delivering inbound slash command messages, and verifying identical command parsing, authorization, domain scoping, and formatted text replies compared to Telegram.

**Acceptance Scenarios**:

1. **Given** a WhatsApp plugin configured with interactive commands enabled and an authorized phone number, **When** that user sends `/queue` or `/status` in WhatsApp, **Then** Media Harvester verifies sender authenticity, executes the shared command dispatcher, and replies in the WhatsApp thread with the formatted queue or system status summary.
2. **Given** an authorized WhatsApp user searching for a title with `/search`, **When** multiple matches are returned, **Then** the bot replies with a concise numbered list and accepts `/add <number>` from that sender within the 10-minute selection window to add and monitor the item.
3. **Given** an inbound WhatsApp message with an invalid cryptographic signature or from an unallowlisted phone number, **When** Media Harvester receives the message, **Then** the message is rejected immediately without executing any command or leaking instance state.

---

### User Story 4 - Execute Off-Network Tasks via IRC Bot Commands (Priority: P2)

As an operator or power user who connects to a private or public IRC network (directly or via an IRC bouncer/web client), I want to send interactive commands (`!help`, `!status`, `!health`, `!queue`, `!wanted`, `!calendar`, `!search`, `!add`, `!rss`, `!missing`, `!sync`, `!retry`, or `<bot_nick>: <command>`) in an IRC channel or private message and receive paced, readable replies with full parity to Telegram and WhatsApp—without exposing the Media Harvester web UI publicly.

**Why this priority**: IRC uses outbound-initiated connections (zero inbound firewall ports required on the Media Harvester host) and is widely used in self-hosted media communities, making it a natural third chat medium sharing the exact same command engine.

**Independent Test**: Can be fully tested by configuring an IRC plugin instance with interactive commands enabled and an authorized IRC sender, sending `!help`, `!status`, `!search`, and `!add` in both a channel and a private message, verifying multi-line responses are cleanly split/paced for IRC line limits, non-command channel chatter is ignored, and unauthorized nicks are denied.

**Acceptance Scenarios**:

1. **Given** an IRC plugin configured with interactive commands enabled and an authorized sender, **When** that sender posts `!status` or `harvester: queue` in a joined channel or private message, **Then** Media Harvester executes the shared command engine and replies cleanly within IRC line-length limits.
2. **Given** an authorized IRC sender searching with `!search Dune`, **When** multiple matches are returned, **Then** the bot replies with numbered results and accepts `!add 1` (or `harvester: add 1`) from that same sender to add, monitor, and queue a search for the chosen item.
3. **Given** an unallowlisted user posts `!status` or ordinary non-command conversation in a shared IRC channel, **When** the bot receives the messages, **Then** ordinary chatter is silently ignored and unauthorized commands are silently dropped (zero outbound reply, audit log recorded) without disclosing library or system state.

---

### User Story 5 - Multi-Instance Fleet Awareness & Command Safety Controls (Priority: P3)

As an operator running multiple dedicated Media Harvester instances (for example, separate Movies, TV, and Music instances) or shared household access, I want clear instance identification in chat replies, configurable per-instance command controls, and protection against accidental destructive operations or spam/abuse so off-network chat control remains safe and predictable.

**Why this priority**: Homelab operators frequently run dedicated per-domain instances or share request access with household members; safe role boundaries, rate limiting, and clear instance labeling prevent confusion and unintended administrative changes from chat.

**Independent Test**: Can be fully tested by enabling interactive commands with distinct permission levels and per-sender rate limits across two dedicated instances, verifying instance names appear in messages, restricted commands are blocked for lower-privilege senders, and rapid message bursts are throttled safely.

**Acceptance Scenarios**:

1. **Given** an instance with a custom display name (such as "Movies 4K"), **When** it sends notifications or replies to slash commands, **Then** messages clearly identify the originating instance name so users operating multiple instances know which library responded.
2. **Given** a non-admin authorized sender (such as a household curator or read-only user) sends a restricted administrative command (such as triggering a manual system sync or modifying system state), **When** the command is evaluated, **Then** Media Harvester denies execution based on the sender's mapped permission level and informs the user that higher privileges are required.
3. **Given** a sender issues a rapid burst of slash commands exceeding the configured command rate limit, **When** additional commands arrive within the cooldown window, **Then** Media Harvester throttles excess commands gracefully without degrading normal media automation or tripping unrelated plugins.

---

### Edge Cases

- **Long messages / Platform length limits**: When a search result list, download queue, or health summary exceeds a platform's single-message character limit (e.g., Telegram 4,096 characters, WhatsApp 4,096 characters, IRC ~400-byte single-line safe payload limit), the plugin MUST split/pace multi-line IRC replies cleanly without triggering server flood kicks and paginate or truncate overly long summaries with a count of remaining items rather than failing delivery.
- **Ambiguous or expired interactive selections**: Pending search selections expire after 10 minutes. When a user initiates `/search` and submits `/add <number>` (or taps a Telegram inline result button) after the 10-minute window expires, or supplies an out-of-range index, the bot MUST respond with a friendly prompt to re-run the search instead of failing silently or adding the wrong item.
- **Duplicate message delivery**: When Telegram, WhatsApp, or an IRC bouncer/relay retries delivering the same inbound message/update ID, Media Harvester MUST deduplicate processed message identifiers so commands like `/add` or task triggers are never executed twice.
- **Duplicate library item**: When a user attempts to `/add` a movie, series, artist, audiobook, or book that already exists in the library, the bot MUST report its existing status (monitored/downloaded) rather than creating a duplicate entry.
- **Worker-only or split-process deployments**: When Media Harvester runs in split web/worker topologies, inbound command handling (Telegram long-polling and persistent IRC bot connections) and outbound notification delivery MUST avoid duplicate connections/polling loops or duplicate replies across replicas.
- **Disabled commands mode**: When an operator enables a Telegram, WhatsApp, or IRC plugin strictly for outbound notifications (leaving interactive commands disabled), Media Harvester MUST NOT poll for updates, maintain an interactive command listener, or accept inbound commands for that plugin instance.
- **Unconfigured defaults during `/add`**: If a domain has no default root folder or quality profile configured yet, `/add` MUST reply with a clear message instructing the administrator to configure a root folder and quality profile in the web UI first.
- **Network disconnect / platform outage**: If Telegram, WhatsApp, or IRC servers become unreachable (or an IRC nick collision occurs), command listeners MUST back off exponentially, recover nick collisions safely, and automatically reconnect when connectivity returns without crashing the host server or blocking other plugins.
- **Non-destructive boundaries**: No slash command may download media directly (must delegate to configured external download clients), write sidecar metadata files, modify embedded audio/book tags, or touch downstream media server databases.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST provide built-in **Telegram**, **WhatsApp**, and **IRC** plugins that follow Media Harvester's versioned plugin architecture, expose declarative configuration schemas for dynamic UI form generation, support connectivity testing, and store all tokens/passwords/secrets write-only and encrypted at rest with global log redaction.
- **FR-002**: Telegram, WhatsApp, and IRC plugins MUST support outbound lifecycle notifications across all canonical Media Harvester triggers (`on_grab`, `on_import`, `on_upgrade`, `on_rename`, `on_delete`, `on_download_failed`, `on_manual_interaction_required`, `on_health_issue`, `on_health_restored`), respecting media-type filtering, tag filtering, burst coalescing/debounce, delivery audit history, and automatic persisted retries.
- **FR-003**: System MUST provide a shared, platform-agnostic **Chat Command Engine** so Telegram, WhatsApp, and IRC plugins parse and execute the same common command suite consistently while each plugin adapts only platform-specific transport, trigger prefix, formatting, and interactive selection presentation. Search result selection MUST use explicit `/add <number>` (or `!add <number>` on IRC) across all platforms, with Telegram additionally providing tappable inline keyboard buttons that enforce the exact same per-sender allowlist and role authorization on button taps; pending selections MUST expire after 10 minutes. On IRC, interactive commands MUST accept a configurable command prefix defaulting to `!` (e.g., `!status`, `!search`), bot-nick addressing (`<bot_nick>: status`), and raw `/` commands when sent via bouncer/script, normalizing all three to the canonical slash-command grammar.
- **FR-004**: WhatsApp integration MUST support **dual-mode connectivity** selectable via plugin configuration: (1) official **Meta WhatsApp Cloud API** (for Business Cloud accounts using authenticated webhooks and official outbound delivery, with optional pre-approved Meta Message Template configuration — template name, language, and parameter mapping — for unsolicited outbound lifecycle notifications outside Meta's 24-hour customer service window, while using free-form text for interactive command replies within the active window), and (2) **Self-Hosted HTTP Bridge** mode with built-in selectable gateway presets for **WAHA**, **Evolution API**, and a **Generic JSON Bridge** contract (using free-form text for both notifications and interactive replies on personal WhatsApp numbers and custom homelab bridges without Meta Business verification).
- **FR-005**: Telegram interactive command ingestion MUST support outbound long-polling by default (enabling full off-network two-way control behind home NAT/firewalls with zero exposed inbound ports) and optionally support authenticated inbound webhook mode for operators who already expose HTTPS endpoints.
- **FR-006**: System MUST enforce strict sender authorization on every inbound slash/bot command using a **role-mapped sender allowlist**: explicitly allowlisted Telegram individual user IDs (and optional allowed chat IDs), normalized WhatsApp E.164 phone numbers, and IRC verified identities — supporting authenticated IRC account names (`account:<name>` via SASL/NickServ account verification) and `nick!user@host` hostmask patterns (with an explicit opt-in plugin setting for bare nick matching strictly on trusted private IRC servers) — mapped to Media Harvester roles (`admin`, `curator`, `readonly`) with optional per-domain media-type restrictions (`allowed_media_types`). Even inside a shared group chat or IRC channel, commands MUST be authorized strictly against the individual sender's allowlisted identity and role, non-command chatter MUST be silently ignored, and commands from unlisted senders MUST be silently dropped (zero outbound reply, recorded in the audit log); allowlisted senders who lack the required role or media-type permission for a command MUST receive a clear "insufficient permissions" reply.
- **FR-007**: Interactive commands MUST support the **Full Common Ops Suite** across Telegram, WhatsApp, and IRC, scoped strictly to enabled domains and the sender's mapped role:
  - **Monitoring (`readonly`+)**: `/help`, `/status`, `/health`, `/queue`, `/wanted`, `/calendar`
  - **Discovery & Library (`curator`+)**: `/search <domain?> <query>` and interactive `/add` selection (when `<domain>` is omitted on a multi-domain instance, fans out across all enabled domains allowed for the sender, capped to the top 3 matches per domain and grouped by domain label; `/add` applies domain-natural granularity and monitoring defaults — Movies monitors the selected movie, TV adds the series using the domain's default monitoring policy [all seasons by default], Music adds the parent artist and monitors the selected album or full artist when matched as an artist, and Books/Audiobooks add the parent author if needed while monitoring only the selected book or audiobook — using the domain's default quality profile and root folder, and immediately queues an automatic background indexer search by default unless the plugin's auto-search setting is disabled or the user passes a monitor-only flag)
  - **Operational Triggers (`admin` only)**: `/rss` (trigger RSS sync), `/missing` (trigger missing-items search), `/sync` (trigger Shared Infrastructure Config Sync), and `/retry` (bare `/retry` lists retryable failed queue items and failed notification deliveries with short IDs; `/retry queue <id|all>` retries failed imports or blocklists failed releases and queues a replacement indexer search delegating to external download clients; `/retry notifications <id|all>` re-queues failed notification deliveries)
  - **Safety Boundary**: Destructive operations (deleting library media files, purging libraries, modifying credentials, or changing system authentication) MUST NOT be exposed via chat slash commands.
- **FR-008**: Every slash command MUST strictly respect the instance's enabled media types: disabled media domains MUST never appear in `/help`, MUST never be queried or mutated, and MUST return a clear "domain not enabled" response if explicitly targeted.
- **FR-009**: Interactive slash commands MUST be opt-in per plugin instance (disabled by default for newly added notification-only targets, or explicitly toggleable during setup) so notification-only configurations have zero inbound command attack surface.
- **FR-010**: System MUST verify authenticity on all inbound webhook deliveries (secret token / cryptographic signature validation) before parsing or dispatching any command, rejecting unsigned or tampered requests immediately.
- **FR-011**: System MUST deduplicate inbound platform message/update identifiers and enforce per-sender command rate limiting to prevent duplicate execution from provider retries and protect against chat flooding.
- **FR-012**: System MUST record an immutable audit trail of executed and rejected slash commands (timestamp, platform, redacted/normalized sender identifier, command name, outcome, and latency) without logging raw secrets or private message content outside command arguments.
- **FR-013**: Telegram, WhatsApp, and IRC plugins MUST be compatible with Media Harvester's Shared Infrastructure Config Sync manifests (supporting environment variable and allowlist-sandboxed file secret substitution) and follow standard fault isolation (timeouts, rate-limit backoff, circuit breakers).
- **FR-014**: Outbound notifications and command responses MUST format output cleanly for mobile and IRC clients, handle platform message length limits via clean truncation, pagination, or paced multi-line splitting, and include the originating instance name when helpful for multi-instance clarity.
- **FR-015**: IRC integration MUST support direct TLS-by-default outbound IRC connections (zero open inbound ports required) with configurable server host/port, optional server password, SASL PLAIN and/or NickServ authentication, auto-joined channels (with optional channel keys), automatic reconnect backoff, outbound line-rate flood pacing, and persistent bot sessions when interactive commands are enabled (or on-demand delivery for notification-only targets).

### Key Entities *(include if feature involves data)*

- **Chat Plugin Instance**: A configured Telegram, WhatsApp, or IRC integration instance storing encrypted credentials, notification routing preferences, optional interactive command settings, authorized sender definitions, and fault-isolation health state.
- **Authorized Chat Sender**: A mapping between a platform-specific sender/chat identifier (Telegram user/chat ID, normalized WhatsApp E.164 phone number/JID, or IRC verified account name / `nick!user@host` hostmask) and its allowed permission scope and optional media-type restrictions.
- **Pending Command Interaction**: A short-lived, expiring conversational state (such as numbered search results awaiting a user's selection to add an item) scoped to a specific platform, chat/channel, sender, and plugin instance.
- **Chat Command Audit Entry**: An immutable record of each inbound command invocation (authorized or denied), capturing platform, sender identifier, command, target media domain, execution status, and response summary.
- **Processed Update Receipt**: A short-lived deduplication record of platform message/update IDs already handled, preventing duplicate command execution when providers retry webhooks, polling offsets, or IRC replays.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: An administrator can configure a Telegram, WhatsApp, or IRC plugin, validate connectivity, and receive a live lifecycle notification in under 3 minutes without modifying code or restarting the server.
- **SC-002**: 100% of authorized off-network commands for status, health, download queue, and media search return a clear, readable response in under 5 seconds under normal network conditions.
- **SC-003**: Telegram and IRC two-way interactive commands operate reliably from outside the home network with zero inbound firewall ports opened and zero public exposure of the Media Harvester web UI.
- **SC-004**: 100% of unauthorized sender commands and invalid/unsigned webhook payloads are rejected with zero library mutations, zero system information disclosure, and full audit logging.
- **SC-005**: 100% of retried/duplicate platform webhook or update deliveries for the same message ID produce zero duplicate library additions or duplicate action executions.
- **SC-006**: 0 disabled media domains are exposed in `/help`, searchable, or mutable via any chat command across single-domain and multi-domain configurations.
- **SC-007**: 0 raw bot tokens, access tokens, server/NickServ/SASL passwords, webhook secrets, or signing keys appear in chat responses, application logs, delivery audit records, or plugin API responses.

## Assumptions

- Operators using Telegram have created a bot token via Telegram's BotFather and obtained their personal chat/user ID.
- Operators using WhatsApp have access to either a Meta WhatsApp Business Cloud API account or a self-hosted WhatsApp HTTP gateway/bridge (such as WAHA or Evolution API), selected via the plugin's connection mode.
- Operators using IRC have access to a public or self-hosted IRC network (or bouncer such as ZNC/Soju) and optional SASL/NickServ credentials for their bot account.
- Media Harvester's existing Notification routing engine (triggers, media-type filters, tags, debounce/coalescing, persisted retry queue, and delivery audit logs) will be reused for outbound notifications rather than duplicated.
- Interactive `/add` workflows will use the domain's configured default quality profile and default root folder (with optional command-level override if specified), avoiding multi-page configuration flows inside chat.
- Media Harvester's existing strict boundaries apply equally to chat-triggered actions: grabs delegate strictly to external download clients (Principle I), and imports/scans remain strictly non-destructive with zero sidecars or tag mutations (Principle II).

## Clarifications

### Session 2026-12-17

- **Q1 (WhatsApp Provider Model — `FR-004`)**: Selected **Option A (Dual-mode)** — Support both official Meta WhatsApp Cloud API and a Self-Hosted HTTP Bridge mode (WAHA / Evolution API compatible) selectable via plugin settings.
- **Q2 (Chat Sender Authorization — `FR-006`)**: Selected **Option A (Role-mapped Sender Allowlist)** — Explicitly allowlisted Telegram chat/user IDs and WhatsApp E.164 phone numbers mapped to Media Harvester roles (`admin`, `curator`, `readonly`) with optional per-domain scoping (`allowed_media_types`).
- **Q3 (v1 Slash Command Scope — `FR-007`)**: Selected **Option A (Full Common Ops Suite)** — Monitoring (`/help`, `/status`, `/health`, `/queue`, `/wanted`, `/calendar` for `readonly`+), Discovery & Library (`/search`, interactive `/add` for `curator`+), and Operational Triggers (`/rss`, `/missing`, `/sync`, `/retry` for `admin` only); destructive deletions remain excluded from chat.
- Q: When a user confirms adding an item via chat (`/add`), should Media Harvester immediately trigger an indexer search to grab it right away, or only add it to the library as monitored for the next scheduled scan? → A: Option A — Add, monitor, and immediately queue an automatic background search by default, with an opt-out plugin setting or monitor-only flag.
- Q: On an instance with multiple media types enabled, what should happen when a user runs `/search <query>` without specifying a media type (for example, `/search Dune`)? → A: Option A — Search all enabled and sender-allowed domains in parallel, returning up to 3 top matches per domain grouped by domain label, while still supporting explicit `/search <domain> <query>` filtering.
- Q: How should sender authorization behave when a Telegram bot or WhatsApp integration is placed in a shared group chat rather than a direct one-on-one chat? → A: Option A — Per-sender authorization everywhere: evaluate slash commands strictly against each individual sender's allowlisted ID/phone number and role even inside group chats, and silently ignore non-command group chatter.
- Q: For the Self-Hosted HTTP Bridge mode of the WhatsApp plugin, which bridge integration presets should be supported out of the box? → A: Option A — Built-in selectable presets for WAHA, Evolution API, and a Generic JSON Bridge format.
- Q: Because IRC clients intercept messages starting with `/` as local client commands, what command trigger syntax should Media Harvester use for interactive commands on IRC? → A: Option A — Configurable prefix defaulting to `!` (e.g., `!status`, `!search`) plus bot-nick addressing (`<bot_nick>: status`) and raw `/` commands, all normalized to the shared slash command suite.
- Q: Because IRC nicknames can be spoofed on shared networks unless verified, how should Media Harvester verify IRC sender identities against the role-mapped allowlist? → A: Option A — Match verified IRC account names (`account:<name>`) or `nick!user@host` hostmask patterns, plus an explicit opt-in setting allowing bare nick matching strictly on trusted private IRC servers.
- Q: How should the IRC plugin connect and authenticate to IRC networks for outbound notifications and interactive commands? → A: Option A — Direct TLS-by-default outbound IRC connection supporting optional server password, SASL PLAIN and/or NickServ authentication, auto-join channels (with optional channel keys), reconnect backoff, and outbound line-rate flood pacing.

### Session 2026-12-23

- Q: Because Meta's official WhatsApp Cloud API blocks unsolicited free-form messages unless the recipient messaged the bot within the past 24 hours, how should the WhatsApp plugin deliver outbound lifecycle notifications when running in Meta Cloud API mode? → A: Option A — Support optional Meta pre-approved message templates (configured template name, language, and parameter mapping) for Cloud API outbound notifications, while using free-form text for interactive replies and Self-Hosted Bridge mode.
- Q: When a user searches and confirms `/add` for hierarchical media types (TV series, Music, Audiobooks, and Books), what item granularity and default monitoring scope should Media Harvester apply per domain? → A: Option A — Domain-natural granularity: Movies monitors the selected movie; TV adds the series using the domain's default monitoring policy (all seasons by default); Music adds the parent artist and monitors the selected album (or full artist when matched as an artist); Books and Audiobooks add the parent author if needed and monitor only the selected book/audiobook.
- Q: After running `/search`, how should users pick a result to add across Telegram, WhatsApp, and IRC, and how long should pending search selections remain valid? → A: Option A — Explicit `/add <number>` (or `!add <number>` on IRC) on all platforms plus tappable inline keyboard buttons on Telegram (with identical per-sender authorization on button taps); pending selections expire after 10 minutes.
- Q: When someone who is not on the sender allowlist sends a slash or bot command, should Media Harvester stay completely silent or send back a generic denial reply? → A: Option A — Silently ignore commands from unlisted senders (zero reply, audit log only), while allowlisted senders who lack the required role for a command still receive an "insufficient permissions" reply.
- Q: How should the admin-only `/retry` command work when retrying failed download queue items versus failed notification deliveries? → A: Option A — Bare `/retry` lists retryable failed queue items and failed notifications with short IDs; `/retry queue <id|all>` retries failed imports or blocklists failed releases and queues a replacement indexer search; `/retry notifications <id|all>` re-queues failed notification deliveries.
