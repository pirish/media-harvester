"""Zero-dependency async TCP/TLS IRC & IRCv3 protocol client (`013`, `FR-015`)."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import ssl
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal

from media_harvester.core.chatops.models import strip_crlf
from media_harvester.core.logging import get_secret_registry

IrcAuthMethod = Literal["none", "sasl_plain", "nickserv"]

IrcStreamFactory = Callable[
    [str, int, ssl.SSLContext | None],
    Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]],
]

MAX_IRC_LINE_BYTES = 400


class IrcProtocolError(RuntimeError):
    """Raised when IRC handshake, authentication, or transport fails."""


@dataclass(frozen=True)
class IrcConnectionConfig:
    host: str
    port: int = 6697
    use_tls: bool = True
    verify_ssl: bool = True
    nickname: str = "MediaHarvester"
    username: str = "harvester"
    realname: str = "Media Harvester Bot"
    server_password: str | None = None
    auth_method: IrcAuthMethod = "none"
    sasl_username: str = ""
    sasl_password: str | None = None
    nickserv_password: str | None = None
    channels: tuple[str, ...] = ()
    flood_delay_seconds: float = 0.7
    connect_timeout_seconds: float = 15.0


@dataclass(frozen=True)
class IrcMessage:
    """Parsed RFC 1459 / IRCv3 message line."""

    tags: dict[str, str] = field(default_factory=dict)
    prefix: str | None = None
    command: str = ""
    params: tuple[str, ...] = ()

    @property
    def nick(self) -> str | None:
        if not self.prefix:
            return None
        return self.prefix.split("!", 1)[0]

    @property
    def account(self) -> str | None:
        raw = self.tags.get("account")
        if raw and raw != "*":
            return raw
        return None


def parse_irc_line(raw_line: str) -> IrcMessage:
    """Parse a single RFC 1459 / IRCv3 line into an immutable IrcMessage."""
    line = raw_line.rstrip("\r\n")
    tags: dict[str, str] = {}
    prefix: str | None = None

    if line.startswith("@"):
        tag_part, _, line = line[1:].partition(" ")
        for item in tag_part.split(";"):
            if not item:
                continue
            k, sep, v = item.partition("=")
            tags[k] = v if sep else ""
        line = line.lstrip(" ")

    if line.startswith(":"):
        prefix, _, line = line[1:].partition(" ")
        line = line.lstrip(" ")

    if not line:
        return IrcMessage(tags=tags, prefix=prefix, command="", params=())

    trailing: str | None = None
    if " :" in line:
        head, trailing = line.split(" :", 1)
    elif line.startswith(":"):
        head = ""
        trailing = line[1:]
    else:
        head = line

    tokens = [tok for tok in head.split(" ") if tok]
    if not tokens:
        return IrcMessage(tags=tags, prefix=prefix, command="", params=())
    command = tokens[0].upper()
    params = list(tokens[1:])
    if trailing is not None:
        params.append(trailing)
    return IrcMessage(tags=tags, prefix=prefix, command=command, params=tuple(params))


def split_irc_text(text: str, *, max_bytes: int = MAX_IRC_LINE_BYTES) -> list[str]:
    """Split arbitrary multi-line text into CRLF-sanitized <= max_bytes UTF-8 IRC lines."""
    limit = max(64, max_bytes)
    lines: list[str] = []
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        cleaned = strip_crlf(raw_line).strip()
        if not cleaned:
            continue
        encoded = cleaned.encode("utf-8")
        if len(encoded) <= limit:
            lines.append(cleaned)
            continue
        words = cleaned.split(" ")
        buf = ""
        for word in words:
            candidate = f"{buf} {word}".strip() if buf else word
            if len(candidate.encode("utf-8")) <= limit:
                buf = candidate
                continue
            if buf:
                lines.append(buf)
                buf = ""
            if len(word.encode("utf-8")) <= limit:
                buf = word
            else:
                # Hard-slice very long unbroken tokens (e.g. URLs) cleanly on UTF-8 boundaries
                rem = word
                while rem:
                    chunk = rem
                    while len(chunk.encode("utf-8")) > limit and len(chunk) > 1:
                        chunk = chunk[:-1]
                    lines.append(chunk)
                    rem = rem[len(chunk) :]
        if buf:
            lines.append(buf)
    return lines


def parse_channel_spec(spec: str) -> tuple[str, str | None]:
    """Parse `#channel`, `#channel key`, or `#channel:key` into `(channel, key)`."""
    cleaned = strip_crlf(spec).strip()
    if not cleaned:
        raise ValueError("IRC channel cannot be empty")
    if " " in cleaned:
        chan, key = cleaned.split(" ", 1)
        return chan.strip(), key.strip() or None
    if ":" in cleaned and cleaned.startswith(("#", "&")):
        chan, key = cleaned.split(":", 1)
        return chan.strip(), key.strip() or None
    return cleaned, None


async def _default_stream_factory(
    host: str, port: int, ssl_context: ssl.SSLContext | None
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    return await asyncio.open_connection(host=host, port=port, ssl=ssl_context)


class IrcClient:
    """Async IRC/IRCv3 client with TLS, SASL PLAIN, NickServ, nick fallback & flood pacing."""

    def __init__(
        self,
        config: IrcConnectionConfig,
        *,
        stream_factory: IrcStreamFactory | None = None,
    ) -> None:
        self._config = config
        self._stream_factory = stream_factory or _default_stream_factory
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._write_lock = asyncio.Lock()
        self._last_message_sent_mono: float = 0.0
        self._burst_tokens: int = 4
        self.current_nick: str = strip_crlf(config.nickname)
        self.authenticated_caps: set[str] = set()
        self.connected: bool = False

        # Register secrets with global redactor
        reg = get_secret_registry()
        for sec in (config.server_password, config.sasl_password, config.nickserv_password):
            if sec:
                reg.register(sec)

    def _build_ssl_context(self) -> ssl.SSLContext | None:
        if not self._config.use_tls:
            return None
        ctx = ssl.create_default_context()
        if not self._config.verify_ssl:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        return ctx

    async def send_raw(self, line: str) -> None:
        """Send a single sanitized IRC protocol line terminated with CRLF."""
        if self._writer is None:
            raise IrcProtocolError("IRC client is not connected")
        safe = strip_crlf(line)
        async with self._write_lock:
            self._writer.write((safe + "\r\n").encode("utf-8"))
            await self._writer.drain()

    async def read_message(self) -> IrcMessage | None:
        """Read and parse the next IRC line, returning None on EOF."""
        if self._reader is None:
            return None
        raw = await self._reader.readline()
        if not raw:
            self.connected = False
            return None
        return parse_irc_line(raw.decode("utf-8", errors="replace"))

    async def connect(self) -> None:
        """Establish TCP/TLS connection, negotiate CAP/SASL, register nick/user, and join."""
        ssl_ctx = self._build_ssl_context()
        try:
            reader, writer = await asyncio.wait_for(
                self._stream_factory(self._config.host, self._config.port, ssl_ctx),
                timeout=self._config.connect_timeout_seconds,
            )
        except Exception as exc:
            raise IrcProtocolError(f"Failed to connect to IRC server: {exc}") from exc

        self._reader = reader
        self._writer = writer
        self.connected = True
        self.current_nick = strip_crlf(self._config.nickname)

        want_sasl = self._config.auth_method == "sasl_plain" and bool(self._config.sasl_password)
        req_caps = ["account-tag", "message-tags"]
        if want_sasl:
            req_caps.insert(0, "sasl")

        await self.send_raw("CAP LS 302")
        if self._config.server_password:
            await self.send_raw(f"PASS :{self._config.server_password}")
        await self.send_raw(f"NICK {self.current_nick}")
        await self.send_raw(
            f"USER {strip_crlf(self._config.username)} 0 * :{strip_crlf(self._config.realname)}"
        )

        deadline = time.monotonic() + self._config.connect_timeout_seconds
        cap_ended = False
        welcomed = False
        nick_attempts = 0

        while not welcomed:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                await self.close()
                raise IrcProtocolError("Timed out waiting for IRC server registration (001)")
            async with asyncio.timeout(remaining):
                msg = await self.read_message()
            if msg is None:
                await self.close()
                raise IrcProtocolError("IRC server closed connection during registration")

            if msg.command == "PING":
                token = msg.params[0] if msg.params else ""
                await self.send_raw(f"PONG :{token}")
                continue

            if msg.command == "CAP" and len(msg.params) >= 2:
                sub = msg.params[1].upper()
                if sub == "LS":
                    avail_raw = msg.params[-1]
                    avail = {tok.split("=", 1)[0] for tok in avail_raw.split() if tok}
                    to_req = [c for c in req_caps if c in avail]
                    if to_req:
                        await self.send_raw(f"CAP REQ :{' '.join(to_req)}")
                    else:
                        if want_sasl:
                            await self.close()
                            raise IrcProtocolError("IRC server does not advertise SASL capability")
                        await self.send_raw("CAP END")
                        cap_ended = True
                elif sub == "ACK":
                    acked = {tok for tok in msg.params[-1].split() if tok}
                    self.authenticated_caps.update(acked)
                    if want_sasl and "sasl" in acked:
                        await self.send_raw("AUTHENTICATE PLAIN")
                    else:
                        await self.send_raw("CAP END")
                        cap_ended = True
                elif sub == "NAK":
                    if want_sasl:
                        await self.close()
                        raise IrcProtocolError("IRC server rejected SASL capability request")
                    await self.send_raw("CAP END")
                    cap_ended = True
                continue

            if msg.command == "AUTHENTICATE" and msg.params and msg.params[0] == "+":
                user = strip_crlf(self._config.sasl_username or self.current_nick)
                pw = strip_crlf(self._config.sasl_password or "")
                payload = f"\x00{user}\x00{pw}".encode()
                b64 = base64.b64encode(payload).decode("ascii")
                await self.send_raw(f"AUTHENTICATE {b64}")
                continue

            if msg.command == "903":  # RPL_SASLSUCCESS
                await self.send_raw("CAP END")
                cap_ended = True
                continue

            if msg.command in {"904", "905", "906", "907"}:  # ERR_SASLFAIL / etc.
                await self.close()
                raise IrcProtocolError(f"IRC SASL authentication failed ({msg.command})")

            if msg.command == "433":  # ERR_NICKNAMEINUSE
                nick_attempts += 1
                if nick_attempts > 5:
                    await self.close()
                    raise IrcProtocolError("IRC nickname in use after fallback retries")
                self.current_nick = f"{strip_crlf(self._config.nickname)}_{nick_attempts}"
                await self.send_raw(f"NICK {self.current_nick}")
                continue

            if msg.command in {"464", "ERROR"}:
                detail = msg.params[-1] if msg.params else msg.command
                await self.close()
                raise IrcProtocolError(f"IRC server rejected connection: {detail}")

            if msg.command == "001":  # RPL_WELCOME
                welcomed = True
                if not cap_ended:
                    with contextlib.suppress(Exception):
                        await self.send_raw("CAP END")

        # Optional NickServ IDENTIFY after registration
        if self._config.auth_method == "nickserv" and self._config.nickserv_password:
            await self.send_raw(
                f"PRIVMSG NickServ :IDENTIFY {strip_crlf(self._config.nickserv_password)}"
            )

        # Auto-join configured channels
        for spec in self._config.channels:
            if not spec.strip():
                continue
            chan, key = parse_channel_spec(spec)
            await self.join(chan, key=key)

    async def join(self, channel: str, *, key: str | None = None) -> None:
        safe_chan = strip_crlf(channel).strip()
        if not safe_chan:
            return
        if key:
            await self.send_raw(f"JOIN {safe_chan} {strip_crlf(key)}")
        else:
            await self.send_raw(f"JOIN {safe_chan}")

    async def send_text(
        self,
        target: str,
        text: str,
        *,
        use_notice: bool = False,
    ) -> int:
        """Send multi-line text safely split at <= 400 UTF-8 bytes with flood pacing."""
        safe_target = strip_crlf(target).strip()
        if not safe_target:
            raise IrcProtocolError("IRC target cannot be empty")
        verb = "NOTICE" if use_notice else "PRIVMSG"
        lines = split_irc_text(text, max_bytes=MAX_IRC_LINE_BYTES)
        for line in lines:
            delay = self._config.flood_delay_seconds
            if delay > 0:
                now = time.monotonic()
                if self._burst_tokens > 0:
                    self._burst_tokens -= 1
                else:
                    wait_s = delay - (now - self._last_message_sent_mono)
                    if wait_s > 0:
                        await asyncio.sleep(wait_s)
                self._last_message_sent_mono = time.monotonic()
            await self.send_raw(f"{verb} {safe_target} :{line}")
        return len(lines)

    async def send_pong(self, token: str) -> None:
        await self.send_raw(f"PONG :{strip_crlf(token)}")

    async def close(self, *, quit_message: str = "Media Harvester disconnecting") -> None:
        writer = self._writer
        self._writer = None
        self._reader = None
        self.connected = False
        if writer is not None:
            with contextlib.suppress(Exception):
                writer.write(f"QUIT :{strip_crlf(quit_message)}\r\n".encode())
                await writer.drain()
            with contextlib.suppress(Exception):
                writer.close()
                await writer.wait_closed()
